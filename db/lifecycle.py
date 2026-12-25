"""Order lifecycle and dispatch: confirm orders, turn a plan into truck runs, follow them to delivery.

    PENDING -> CONFIRMED -> PLANNED -> DISPATCHED -> DELIVERED
                       \\-> UNSERVED (no farm could supply it)
                                             \\-> FAILED (the driver couldn't hand it over)
    UNSERVED and FAILED orders can be confirmed again. An order that is only partly supplied or
    delivered is split in two, so no box is ever counted as delivered when it wasn't. Boxes handed over at one
    stop are delivered at that moment, even when the rest of the order is still on another truck.
    Orders that haven't left yet can be CANCELLED, which also takes their boxes off the truck.
"""

from __future__ import annotations

import math
import secrets
from collections import defaultdict
from datetime import date, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from engine import plan, scenario_by_id
from engine.costs import trip_cost
from engine.data import Dataset
from engine.geo import road_km
from . import models as m
from .masterdata import fuel_price
from .store import load_from_db

# Status changes people may make by hand. PLANNED, DISPATCHED, DELIVERED and FAILED come from dispatching.
MANUAL = {
    "PENDING": {"CONFIRMED", "CANCELLED"},
    "CONFIRMED": {"PENDING", "CANCELLED"},
    "UNSERVED": {"CONFIRMED", "CANCELLED"},
    "FAILED": {"CONFIRMED", "CANCELLED"},
    "PLANNED": {"CANCELLED"},
    "CANCELLED": {"CONFIRMED"},  # undo a cancel made by mistake
}


class LifecycleError(ValueError):
    pass


def change_status(session: Session, order: m.Order, new: str) -> m.Order:
    if new not in m.ORDER_STATUSES:
        raise LifecycleError(f"Unknown status {new}.")
    if new not in MANUAL.get(order.status, set()):
        raise LifecycleError(f"An order that is {order.status.lower()} can't be set to {new.lower()}.")
    if order.status == "PLANNED":
        _take_off_truck(session, order)
    order.status = new
    if new == "CONFIRMED":
        order.note = None
    session.commit()
    return order


def edit_order(session: Session, order: m.Order, changes: dict) -> m.Order:
    """Change an order that isn't on a truck yet."""
    if order.status not in ("PENDING", "CONFIRMED", "UNSERVED", "FAILED"):
        raise LifecycleError("This order is already on a truck plan or closed, so it can't be changed.")
    for k, v in changes.items():
        setattr(order, k, v)
    session.commit()
    return order


def confirm_pending(session: Session) -> int:
    orders = session.scalars(select(m.Order).where(m.Order.status == "PENDING")).all()
    for o in orders:
        o.status = "CONFIRMED"
    session.commit()
    return len(orders)


def _split(session: Session, order: m.Order, keep: float, status: str, note: str | None,
           delivered_at: datetime | None = None) -> m.Order:
    """Leave `keep` boxes on the order and put the rest on a new order with its own status."""
    part = m.Order(
        customer_id=order.customer_id, sku_id=order.sku_id, boxes=order.boxes - keep, status=status, note=note,
        cold_storage_requested=order.cold_storage_requested, max_lead_time_h=order.max_lead_time_h,
        source=order.source, price_rm=order.price_rm, deliver_on=order.deliver_on, created_at=order.created_at,
        split_from=order.split_from or order.id, delivered_at=delivered_at)
    session.add(part)
    order.boxes = keep
    session.flush()
    return part


# ---------- Planning ----------

def _plan_runs(session: Session, plan_id: int) -> list[m.DispatchRun]:
    return list(session.scalars(select(m.DispatchRun).where(m.DispatchRun.plan_id == plan_id).order_by(m.DispatchRun.id)))


def committed(session: Session, day: date) -> dict:
    """Boxes already promised for a day, per (farm, product), so a second plan can't sell the same harvest twice."""
    used: dict = defaultdict(float)
    for r in session.scalars(select(m.DispatchRun).where(m.DispatchRun.for_day == day)):
        for p in r.pickups or []:
            for ln in p["lines"]:
                used[(p["farm_id"], ln["sku_id"])] += ln["boxes"]
    return used


def promised(session: Session, farm_id: str, sku_id: str) -> dict:
    """Boxes of one product a farm still has to load, per day, from today on."""
    out: dict = defaultdict(float)
    for r in session.scalars(select(m.DispatchRun).where(m.DispatchRun.status == "PLANNED", m.DispatchRun.for_day >= m.today())):
        for p in r.pickups or []:
            if p["farm_id"] == farm_id:
                out[r.for_day] += sum(ln["boxes"] for ln in p["lines"] if ln["sku_id"] == sku_id)
    return {day: boxes for day, boxes in out.items() if boxes}


def short_supply(session: Session, runs: list) -> list[dict]:
    """Farms that lowered their supply after planning, below what trucks still have to load there."""
    have = {(p.farm_id, p.sku_id): p.daily_capacity_boxes for p in session.scalars(select(m.FarmProduct))}
    out = []
    for day in sorted({r.for_day for r in runs if r.status == "PLANNED" and r.for_day}):
        waiting = {(p["farm_id"], ln["sku_id"]) for r in runs if r.status == "PLANNED" and r.for_day == day
                   for p in r.pickups or [] for ln in p["lines"]}
        for key, boxes in committed(session, day).items():
            if key in waiting and boxes > have.get(key, 0):
                out.append({"farm_id": key[0], "sku_id": key[1], "day": day.isoformat(), "planned": boxes, "has": have.get(key, 0)})
    return out


def due(session: Session, day: date) -> list[m.Order]:
    """Confirmed orders that belong on a plan for this day: wanted by then, or as soon as possible."""
    return list(session.scalars(select(m.Order).where(
        m.Order.status == "CONFIRMED", or_(m.Order.deliver_on.is_(None), m.Order.deliver_on <= day)).order_by(m.Order.id)))


def scenario_for(data: Dataset, scenario_id: str):
    """A scenario for one real delivery day, at the diesel price set in the app."""
    return scenario_by_id(scenario_id).with_overrides(deliveries_per_week=1, fuel_price_rm=data.fuel_price_rm)


def confirmed_dataset(session: Session, day: date) -> Dataset:
    """The confirmed orders due on a day, with that day's farm supply less what earlier plans already took."""
    data = load_from_db(session, statuses=("CONFIRMED",), day=day)
    used = committed(session, day)
    if used:
        fp = data.farm_products
        fp["daily_capacity_boxes"] = [max(0.0, c - used.get((f, s), 0.0)) for f, s, c in
                                      zip(fp["farm_id"], fp["sku_id"], fp["daily_capacity_boxes"])]
    return data


def _direct_baseline(data: Dataset, scenario) -> dict:
    """What direct shipping would have cost for the same orders, per customer. Reports measure savings against it."""
    out: dict = {}
    for r in plan(data, "A", scenario)["runs"]:
        c = out.setdefault(r["stops"][0]["customer_id"], {"cost_rm": 0.0, "km": 0.0, "co2_kg": 0.0})
        for k in c:
            c[k] = round(c[k] + r[k], 2)
    return out


def _deadlines(data: Dataset, runs: list[dict]) -> None:
    """Give each stop its deadline (lead time or shelf life, whichever ends first) and each run the hours it can
    wait before a stop would miss its deadline. Trucks into a hub are as urgent as the deliveries that wait for them."""
    prod = data.products.set_index("sku_id")
    for r in runs:
        shelf = "shelf_life_cold_h" if r["cold"] else "shelf_life_ambient_h"
        slack = math.inf
        for st in r["stops"]:
            st["drive_h"] = round(st["arrival_h"] - r["start_h"], 2)
            if r["leg"] == "linehaul":
                continue
            st["deadline_h"] = min([st["lead_time_h"] or math.inf, *(float(prod.at[ln["sku_id"], shelf]) for ln in st["lines"])])
            slack = min(slack, st["deadline_h"] - st["arrival_h"])
        r["leave_within_h"] = slack
    for r in runs:
        if r["leg"] == "linehaul":
            hub = r["stops"][-1]["customer_id"]
            r["leave_within_h"] = min((x["leave_within_h"] for x in runs if x["leg"] == "lastmile"
                                       and x["farm_id"] == hub and x["cold"] == r["cold"]), default=math.inf)


def create_dispatch(session: Session, option: str, scenario_id: str, user_id: int | None,
                    day: date | None = None) -> m.DispatchPlan:
    """Route every confirmed order with one option, save the runs, give each run a truck, and move orders on.
    Runs are saved in the order they should leave: the ones whose produce or lead time runs out first go first."""
    day = day or m.today()
    if day < m.today():
        raise LifecycleError("That day has passed. Plan for today or later.")
    confirmed = due(session, day)
    if not confirmed:
        raise LifecycleError("There are no confirmed orders to dispatch for that day. Confirm some orders first.")
    data = confirmed_dataset(session, day)
    scenario = scenario_for(data, scenario_id)
    result = plan(data, option, scenario)
    if not result["runs"]:
        raise LifecycleError("No farm has supply left that day for these orders. Raise the farm's supply, or plan them for another day.")
    _deadlines(data, result["runs"])

    # Fill orders with the boxes that got a truck, oldest order first; what's left over has no supply
    got: dict = defaultdict(float)
    for r in result["runs"]:
        if r["leg"] != "linehaul":
            for st in r["stops"]:
                for ln in st["lines"]:
                    got[(st["customer_id"], ln["sku_id"])] += ln["boxes"]
    why = {(u["customer_id"], u["sku_id"]): u["reason"] for u in result["unserved"]}
    ids = defaultdict(list)  # (customer, sku) -> order ids on this plan
    for o in confirmed:
        key = (o.customer_id, o.sku_id)
        note = why.get(key, "Not enough supply")
        if got[key] <= 0:
            o.status, o.note = "UNSERVED", note
            continue
        if got[key] < o.boxes:
            _split(session, o, got[key], "UNSERVED", note)
        got[key] -= o.boxes
        o.status, o.note = "PLANNED", None
        ids[key].append(o.id)

    # Share runs between available trucks of the right type by driving hours, counting work they already have
    hours: dict = defaultdict(float)
    for r in session.scalars(select(m.DispatchRun).where(m.DispatchRun.status != "COMPLETED")):
        hours[r.truck_id] += r.hours
    trucks = session.scalars(select(m.Truck).where(m.Truck.status == "AVAILABLE").order_by(m.Truck.truck_id)).all()

    dp = m.DispatchPlan(option=result["option"], created_by=user_id, for_day=day,
                        summary={**result["summary"], "direct": _direct_baseline(data, scenario)})
    session.add(dp)
    session.flush()
    for r in sorted(result["runs"], key=lambda r: (r["leg"] == "lastmile", r["leave_within_h"])):
        # The key names a stop for good: a phone without signal reports it later, when the run may have changed
        stops = [{**st, "key": secrets.token_hex(6), "delivered": False, "order_ids": [] if r["leg"] == "linehaul" else sorted(
            {i for ln in st["lines"] for i in ids.get((st["customer_id"], ln["sku_id"]), [])})} for st in r["stops"]]
        fits = [t for t in trucks if t.vehicle_type_id == r["vehicle_type"]]
        truck = min(fits, key=lambda t: hours[t.truck_id]).truck_id if fits else None
        hours[truck] += r["hours"]
        session.add(m.DispatchRun(
            plan_id=dp.id, for_day=day, run_code=r["run_id"], leg=r["leg"], origin_id=r["farm_id"], destination=r["region"],
            vehicle_type_id=r["vehicle_type"], cold=r["cold"], boxes=r["boxes"], km=r["km"], hours=r["hours"],
            cost_rm=r["cost_rm"], co2_kg=r["co2_kg"], stops=stops, path=r["path"], pickups=r.get("pickups") or [],
            leave_within_h=None if math.isinf(r["leave_within_h"]) else round(r["leave_within_h"], 1), truck_id=truck))
        session.flush()  # keep ids in leaving order
    session.commit()
    return dp


def undo_dispatch(session: Session, dp: m.DispatchPlan) -> int:
    """Throw away a plan none of whose trucks has left; its orders go back to confirmed."""
    runs = _plan_runs(session, dp.id)
    if any(r.status != "PLANNED" for r in runs):
        raise LifecycleError("A truck on this plan has already left, so the plan can't be undone. Change the runs that are still here instead.")
    ids = {i for r in runs for st in r.stops for i in st.get("order_ids", [])}
    n = 0
    for o in session.scalars(select(m.Order).where(m.Order.id.in_(ids), m.Order.status == "PLANNED")):
        o.status = "CONFIRMED"
        n += 1
    for r in runs:
        session.delete(r)
    session.flush()
    session.delete(dp)
    session.commit()
    return n


# ---------- Changing a plan before trucks leave ----------

def _less(lines: list, sku: str, boxes: float) -> tuple[list, float]:
    """Take up to `boxes` of a product off some lines. Returns (lines left, boxes taken)."""
    out, taken = [], 0.0
    for ln in lines:
        cut = min(ln["boxes"], boxes - taken) if ln["sku_id"] == sku else 0
        taken += cut
        if ln["boxes"] > cut:
            out.append({**ln, "boxes": ln["boxes"] - cut} if cut else ln)
    return out, taken


def _reroute(session: Session, run: m.DispatchRun) -> None:
    """Distance, times and cost again after a stop was dropped, at the run's own speed and cost per km."""
    vehicle = session.get(m.VehicleType, run.vehicle_type_id)
    fixed = min(vehicle.fixed_cost_per_trip_rm, run.cost_rm) if vehicle else 0.0
    old_km = run.km or 1.0
    home = len(run.path) > 1 and run.path[0] == run.path[-1]
    here, km, stops, path = run.path[0], 0.0, [], [run.path[0]]
    for st in run.stops:
        km += road_km(here[0], here[1], st["lat"], st["lon"])
        here = [st["lat"], st["lon"]]
        path.append(here)
        drive = round(km * run.hours / old_km, 2)
        waited = st["arrival_h"] - st.get("drive_h", st["arrival_h"])
        stops.append({**st, "drive_h": drive, "arrival_h": round(waited + drive, 2)})
    if home:
        km += road_km(here[0], here[1], *path[0])
        path.append(path[0])
    share = km / old_km
    run.stops, run.path, run.km = stops, path, round(km, 2)
    run.hours, run.cost_rm = round(run.hours * share, 2), round(fixed + (run.cost_rm - fixed) * share, 2)
    if run.co2_kg is not None:
        run.co2_kg = round(run.co2_kg * share, 2)
    slack = [st["deadline_h"] - st["arrival_h"] for st in stops if st.get("deadline_h")]
    if slack:
        run.leave_within_h = round(min(slack), 1)


def _set_load(session: Session, run: m.DispatchRun, stops: list, sku: str, off: float) -> None:
    """Give a run what is left of its stops after `off` boxes of a product came off."""
    if not stops:
        session.delete(run)
        return
    dropped = len(stops) < len(run.stops)
    run.stops = stops
    run.boxes -= off
    before = {p["farm_id"] for p in run.pickups or []}
    run.pickups = _less_pickups(run.pickups, sku, off)
    gone = before - {p["farm_id"] for p in run.pickups}
    if gone and run.leg == "linehaul":  # a farm with nothing left to load isn't visited
        stops = [st for st in stops if st["customer_id"] not in gone]
        path = list(run.path)
        if run.origin_id in gone:
            home, first = path[0] == path[-1], stops[0]
            stops, run.origin_id = stops[1:], first["customer_id"]
            path[0] = [first["lat"], first["lon"]]
            if home:
                path[-1] = path[0]
        run.stops, run.path, dropped = stops, path, True
    if dropped:
        _reroute(session, run)


def _take_off_truck(session: Session, order: m.Order) -> None:
    """A planned order was cancelled: its boxes come off the truck, and off the farm's packing list."""
    run = next((r for r in session.scalars(select(m.DispatchRun).where(m.DispatchRun.status == "PLANNED"))
                if any(order.id in st.get("order_ids", []) for st in r.stops)), None)
    if run is None:
        return
    runs = _plan_runs(session, run.plan_id)
    if any(stage_of(r, order, runs) for r in runs):
        raise LifecycleError("This order's boxes have already left the farm for the hub, so it can't be cancelled now.")
    left, via = order.boxes, defaultdict(float)  # via: boxes to take off the trucks into each hub
    for r in runs:
        if r.leg == "linehaul" or not any(order.id in st.get("order_ids", []) for st in r.stops):
            continue
        stops, off = [], 0.0
        for st in r.stops:
            if order.id in st.get("order_ids", []):
                lines, cut = _less(st["lines"], order.sku_id, left)
                left -= cut
                off += cut
                st = {**st, "lines": lines, "boxes": st["boxes"] - cut, "order_ids": [i for i in st["order_ids"] if i != order.id]}
                if not lines:
                    continue
            stops.append(st)
        if r.leg == "lastmile":
            via[(r.origin_id, r.cold)] += off
        _set_load(session, r, stops, order.sku_id, off)
    for (hub, cold), boxes in via.items():
        for r in runs:
            if boxes <= 0 or r.leg != "linehaul" or r.cold != cold or r.stops[-1]["customer_id"] != hub:
                continue
            lines, cut = _less(r.stops[-1]["lines"], order.sku_id, boxes)
            boxes -= cut
            if not lines:
                session.delete(r)
            elif cut:
                _set_load(session, r, [*r.stops[:-1], {**r.stops[-1], "lines": lines, "boxes": r.stops[-1]["boxes"] - cut}], order.sku_id, cut)
    # Direct shipping wouldn't have driven to a customer with nothing left on the plan either
    session.flush()
    dp = session.get(m.DispatchPlan, run.plan_id)
    rest = _plan_runs(session, run.plan_id)
    if not rest:
        session.delete(dp)
    elif "direct" in dp.summary:
        served = {st["customer_id"] for r in rest for st in r.stops}
        dp.summary = {**dp.summary, "direct": {c: v for c, v in dp.summary["direct"].items() if c in served}}


def _less_pickups(pickups: list | None, sku: str, boxes: float) -> list:
    out = []
    for p in pickups or []:
        lines, cut = _less(p["lines"], sku, boxes)
        boxes -= cut
        if lines:
            out.append({**p, "lines": lines})
    return out


def assign_truck(session: Session, run: m.DispatchRun, truck_id: str | None) -> m.DispatchRun:
    """Put a planned run on another truck, or on one at last when none was free at planning time."""
    if run.status != "PLANNED":
        raise LifecycleError("This run has already left, so its truck can't be changed.")
    if not truck_id:
        run.truck_id = None
        session.commit()
        return run
    t = session.get(m.Truck, truck_id.strip().upper())
    if t is None:
        raise LifecycleError(f"There's no truck {truck_id}.")
    if t.status != "AVAILABLE":
        raise LifecycleError(f"Truck {t.truck_id} isn't available. Change its status on the Fleet page first.")
    if t.vehicle_type_id != run.vehicle_type_id:
        new, old = session.get(m.VehicleType, t.vehicle_type_id), session.get(m.VehicleType, run.vehicle_type_id)
        if run.cold and not new.cold:
            raise LifecycleError(f"This load has to stay cold, and truck {t.truck_id} isn't refrigerated.")
        if new.capacity_boxes < run.boxes:
            raise LifecycleError(f"Truck {t.truck_id} takes {new.capacity_boxes:g} boxes, and this run has {run.boxes:g}.")
        trip = trip_cost({c.name: getattr(new, c.name) for c in m.VehicleType.__table__.columns}, run.km,
                         fuel_price_rm=fuel_price(session))
        pace = old.avg_speed_kmph / new.avg_speed_kmph if old else 1.0
        stops = []
        for st in run.stops:
            drive = st.get("drive_h", st["arrival_h"])
            stops.append({**st, "drive_h": round(drive * pace, 2), "arrival_h": round(st["arrival_h"] + drive * (pace - 1), 2)})
        run.stops, run.hours = stops, round(run.hours * pace, 2)
        run.vehicle_type_id, run.cost_rm, run.co2_kg = t.vehicle_type_id, round(trip.cost_rm, 2), round(trip.co2_kg, 2)
        slack = [st["deadline_h"] - st["arrival_h"] for st in stops if st.get("deadline_h")]
        if slack:
            run.leave_within_h = round(min(slack), 1)
    run.truck_id = t.truck_id
    session.commit()
    return run


# ---------- On the road ----------

def _done(stop: dict) -> bool:
    return bool(stop.get("delivered") or stop.get("failed"))


OPEN = ("PLANNED", "DISPATCHED")


def _orders(session: Session, ids: list, statuses: tuple = OPEN) -> list[m.Order]:
    return list(session.scalars(select(m.Order).where(m.Order.id.in_(ids), m.Order.status.in_(statuses)).order_by(m.Order.id)))


def _turn_away(session: Session, run: m.DispatchRun, stop: dict, statuses: tuple = OPEN) -> set:
    """A stop failed, or part of it: its boxes become FAILED orders straight away, so the dispatcher can act while the
    rest of a split order is still on another truck. The newest order gives up its boxes first. Returns the ids of orders that failed whole."""
    failed = set()
    orders = _orders(session, stop.get("order_ids", []), statuses)
    for ln in stop["lines"]:
        left = ln["boxes"]
        for o in reversed([o for o in orders if o.sku_id == ln["sku_id"] and o.status in statuses]):
            if left <= 0:
                break
            if o.boxes > left:
                _split(session, o, o.boxes - left, "FAILED", stop["reason"])
                break
            left -= o.boxes
            o.status, o.note, o.delivered_at = "FAILED", stop["reason"], None
            failed.add(o.id)
    # These orders may go on another plan next. This plan's trucks must not deliver them there.
    for r in _plan_runs(session, run.plan_id):
        if any(failed & set(st.get("order_ids", [])) for st in r.stops):
            r.stops = [{**st, "order_ids": [i for i in st.get("order_ids", []) if i not in failed]} for st in r.stops]
    session.flush()
    return failed


def _hand_over(session: Session, stop: dict, at: datetime) -> list[int]:
    """A stop's boxes were handed over. Returns the orders that are delivered with it, oldest first."""
    ids = []
    orders = _orders(session, stop.get("order_ids", []))
    for ln in stop["lines"]:
        left = ln["boxes"]
        for o in [o for o in orders if o.sku_id == ln["sku_id"] and o.status in OPEN]:
            if left <= 0:
                break
            if o.boxes > left:
                ids.append(_split(session, o, o.boxes - left, "DELIVERED", None, at).id)
                break
            left -= o.boxes
            o.status, o.note, o.delivered_at = "DELIVERED", None, at
            ids.append(o.id)
    return ids


def _settle_orders(session: Session, run: m.DispatchRun, order_ids: list, at: datetime) -> None:
    """Close orders with no boxes left on any truck of this plan. Plans from before deliveries were counted stop by
    stop can still have some."""
    if not order_ids:
        return
    waiting = {(st["customer_id"], ln["sku_id"]) for r in _plan_runs(session, run.plan_id) if r.leg != "linehaul"
               for st in r.stops if not _done(st) for ln in st["lines"]}
    for o in _orders(session, order_ids):
        if (o.customer_id, o.sku_id) not in waiting:
            o.status, o.note, o.delivered_at = "DELIVERED", None, at


def _hub_has(session: Session, run: m.DispatchRun) -> bool:
    """Whether the boxes for a hub delivery have reached the hub: received on this plan, less already sent on."""
    stock: dict = defaultdict(float)
    for r in _plan_runs(session, run.plan_id):
        if r.leg == "linehaul" and r.status == "COMPLETED" and r.stops[-1]["customer_id"] == run.origin_id and r.cold == run.cold:
            for ln in r.stops[-1]["lines"]:
                stock[ln["sku_id"]] += ln["boxes"]
        elif r.leg == "lastmile" and r.origin_id == run.origin_id and r.cold == run.cold and (r.status != "PLANNED" or r.id == run.id):
            for st in r.stops:
                for ln in st["lines"]:
                    stock[ln["sku_id"]] -= ln["boxes"]
    return all(v >= -1e-6 for v in stock.values())


def _check_can_leave(session: Session, run: m.DispatchRun) -> None:
    if not run.truck_id:
        raise LifecycleError(f"Run {run.run_code} has no truck yet. Pick one first.")
    truck = session.get(m.Truck, run.truck_id)
    if truck.status != "AVAILABLE":
        raise LifecycleError(f"Truck {truck.truck_id} isn't available. Pick another truck for run {run.run_code}.")
    out = session.scalar(select(m.DispatchRun).where(
        m.DispatchRun.truck_id == run.truck_id, m.DispatchRun.status == "DISPATCHED", m.DispatchRun.id != run.id).limit(1))
    if out:
        raise LifecycleError(f"Truck {run.truck_id} is still out on run {out.run_code}. Wait until it's done, or pick another truck.")
    if run.leg == "lastmile" and not _hub_has(session, run):
        hub = session.get(m.Hub, run.origin_id)
        raise LifecycleError(f"The boxes for run {run.run_code} haven't reached {(hub and hub.hub_name) or run.origin_id} yet.")


def _when(run: m.DispatchRun, at: datetime | None) -> datetime:
    """The time something happened. A phone without signal reports it later; its clock is only trusted between the
    truck leaving (or the plan being made) and now."""
    now = m.utcnow()
    if at is None:
        return now
    at = at if at.tzinfo else at.replace(tzinfo=now.tzinfo)
    return min(now, max(at, m.aware(run.departed_at or run.updated_at)))


CHANGED = "The dispatcher changed this run after your phone last saw it, so this update wasn't saved. Tell the dispatcher what you delivered."


def change_run_status(session: Session, run: m.DispatchRun, new: str, at: datetime | None = None,
                      keys: list[str] | None = None, driver_id: int | None = None) -> m.DispatchRun:
    """Send a run out, or close it with every open stop delivered. `keys` are the stops the sender saw."""
    if keys and not set(keys) & {st.get("key") for st in run.stops}:
        raise LifecycleError(CHANGED)
    if new == run.status and new != "PLANNED":
        return run  # sent twice because the first answer got lost, or two people pressed the button
    arrived = new == "COMPLETED" and run.status == "PLANNED" and run.leg == "linehaul"  # nobody pressed Start
    if arrived:
        run.departed_at = m.utcnow()
    elif (run.status, new) not in (("PLANNED", "DISPATCHED"), ("DISPATCHED", "COMPLETED")):
        raise LifecycleError(f"A {run.status.lower()} run can't be marked {new.lower()}.")
    if new == "DISPATCHED":
        _check_can_leave(session, run)
        run.departed_at = _when(run, at)
        run.driver_id = driver_id or session.get(m.Truck, run.truck_id).driver_id
        ids = [i for st in run.stops for i in st.get("order_ids", [])]
        for o in _orders(session, ids, ("PLANNED",)):
            o.status = "DISPATCHED"
    run.status = new
    if new == "COMPLETED":
        run.finished_at = m.utcnow()
        now, ids, stops = run.finished_at.isoformat(), [], []
        for st in run.stops:
            if not _done(st):
                ids += st.get("order_ids", [])
                st = {**st, "delivered": True, "delivered_at": now, "order_ids": _hand_over(session, st, run.finished_at)}
            stops.append(st)
        run.stops = stops
        session.flush()
        _settle_orders(session, run, ids, run.finished_at)
    session.commit()
    return run


def short_arrival(session: Session, run: m.DispatchRun, missing: dict, why: str) -> m.DispatchRun:
    """A hub counted fewer boxes than a truck should have brought. The boxes come off the hub's last deliveries, and
    their orders show as not delivered, so the rest can go out."""
    if run.leg != "linehaul" or run.status != "COMPLETED":
        raise LifecycleError("Check the truck in first.")
    stop = run.stops[-1]
    if stop.get("missing"):
        raise LifecycleError("Missing boxes were already reported for this truck. Call the dispatcher to change that.")
    lines, reason = stop["lines"], f"Missing at the hub: {why}"
    out = [r for r in _plan_runs(session, run.plan_id) if r.leg == "lastmile" and r.origin_id == stop["customer_id"]
           and r.cold == run.cold and r.status == "PLANNED"]
    for sku, boxes in missing.items():
        lines, cut = _less(lines, sku, boxes)
        if cut < boxes:
            raise LifecycleError("More boxes are missing than this truck had. Check the numbers.")
        for r in reversed(out):
            taken, stops, failed = 0.0, [], set()
            for st in reversed(r.stops):
                rest, n = _less(st["lines"], sku, boxes)
                if n:
                    boxes -= n
                    taken += n
                    failed |= _turn_away(session, r, {**st, "lines": [{"sku_id": sku, "boxes": n}], "reason": reason})
                    st = {**st, "lines": rest, "boxes": st["boxes"] - n}
                if st["lines"]:
                    stops.insert(0, st)
            if taken:
                stops = [{**st, "order_ids": [i for i in st["order_ids"] if i not in failed]} for st in stops]
                _set_load(session, r, stops, sku, taken)
                if not stops:
                    out = [x for x in out if x is not r]
        if boxes > 0:
            raise LifecycleError("Some of these boxes already left the hub. Call the dispatcher.")
    run.stops = [*run.stops[:-1], {**stop, "lines": lines, "boxes": sum(ln["boxes"] for ln in lines), "missing_reason": why,
                                   "missing": [{"sku_id": k, "boxes": n} for k, n in missing.items()]}]
    session.commit()
    return run


def send_ready(session: Session, dp: m.DispatchPlan) -> tuple[int, list[str]]:
    """Send out every planned run that can leave now. Returns (runs sent, why each other run stays)."""
    sent, held = 0, []
    for r in _plan_runs(session, dp.id):
        if r.status != "PLANNED":
            continue
        try:
            change_run_status(session, r, "DISPATCHED")
            sent += 1
        except LifecycleError as e:
            held.append(str(e))
    return sent, held


def _returned_lines(run: m.DispatchRun, stop: dict, returned: dict | None, why: str | None) -> list[dict]:
    """Check the boxes a shop sent back. The stop keeps the lines it was loaded with; these are kept beside them."""
    if not returned:
        return []
    if run.leg == "linehaul":
        raise LifecycleError("Trucks to a hub can't report returned boxes. Call the dispatcher.")
    if not why:
        raise LifecycleError("Say why the boxes came back.")
    loaded: dict = defaultdict(float)
    for ln in stop["lines"]:
        loaded[ln["sku_id"]] += ln["boxes"]
    for sku, boxes in returned.items():
        if not 0 < boxes <= loaded.get(sku, 0):
            raise LifecycleError("More boxes came back than this stop had. Check the numbers.")
    if sum(returned.values()) >= sum(loaded.values()):
        raise LifecycleError("Every box came back. Report the stop as not delivered instead.")
    return [{"sku_id": sku, "boxes": boxes} for sku, boxes in returned.items()]


def _late_return(session: Session, run: m.DispatchRun, index: int, returned: dict, why: str | None) -> m.DispatchRun:
    """Boxes came back from a stop that was already marked delivered."""
    st = run.stops[index]
    if saved := st.get("returned"):
        if {x["sku_id"]: x["boxes"] for x in saved} == returned:
            return run
        raise LifecycleError("Returned boxes are already saved for this stop. Call the dispatcher if they're wrong.")
    back = _returned_lines(run, st, returned, why)
    _turn_away(session, run, {**st, "lines": back, "reason": why}, ("DELIVERED",))
    stops = list(run.stops)
    stops[index] = {**stops[index], "returned": back, "returned_reason": why}
    run.stops = stops
    session.commit()
    return run


def finish_stop(session: Session, run: m.DispatchRun, index: int, *, received_by: str | None = None,
                reason: str | None = None, returned: dict | None = None, why: str | None = None,
                at: datetime | None = None, key: str | None = None) -> m.DispatchRun:
    """The driver hands over one stop, or says why they couldn't. The run completes itself after its last stop.
    `returned` holds the boxes of each product the shop sent back out of an accepted delivery, and `why` the reason.
    `key` is the stop the driver saw: it counts for more than the index, which shifts when an order is cancelled."""
    if key:
        index = next((i for i, st in enumerate(run.stops) if st.get("key") == key), -1)
        if index < 0:
            raise LifecycleError(CHANGED)
    if not 0 <= index < len(run.stops):
        raise LifecycleError("That stop isn't on this run.")
    st = run.stops[index]
    if _done(st):
        if bool(st.get("failed")) != bool(reason):
            raise LifecycleError(f"This stop is already marked as {'not delivered' if st.get('failed') else 'delivered'}. Call the dispatcher if that's wrong.")
        return _late_return(session, run, index, returned, why) if returned else run  # else the same tap sent twice
    if run.status != "DISPATCHED":
        raise LifecycleError("Start the run before marking stops delivered.")
    if reason and run.leg == "linehaul":
        raise LifecycleError("Trucks to a hub can't report a failed delivery. Call the dispatcher.")
    back = _returned_lines(run, st, returned, why)
    now = _when(run, at)
    before = st.get("order_ids", [])
    if reason or back:
        _turn_away(session, run, {**st, "lines": back or st["lines"], "reason": reason or why})
        st = run.stops[index]
    if reason:
        result = {"failed": True, "reason": reason, "failed_at": now.isoformat()}
    else:
        kept = st["lines"]
        for ln in back:
            kept, _ = _less(kept, ln["sku_id"], ln["boxes"])
        result = {"delivered": True, "delivered_at": now.isoformat(), "received_by": received_by,
                  "order_ids": _hand_over(session, {**st, "lines": kept}, now),
                  **({"returned": back, "returned_reason": why} if back else {})}
    stops = list(run.stops)
    stops[index] = {**st, **result}
    run.stops = stops
    if all(_done(x) for x in stops):
        run.status, run.finished_at = "COMPLETED", now
    session.flush()
    _settle_orders(session, run, before, now)
    session.commit()
    return run


# ---------- Reading ----------

def stage_of(linehaul: m.DispatchRun, order: m.Order, runs: list) -> str | None:
    """TO_HUB or AT_HUB when this truck into a hub has left with boxes for the order, else None."""
    if linehaul.leg != "linehaul" or linehaul.status == "PLANNED":
        return None
    if not any(ln["sku_id"] == order.sku_id for ln in linehaul.stops[-1]["lines"]):
        return None
    hub = linehaul.stops[-1]["customer_id"]
    if not any(r.leg == "lastmile" and r.origin_id == hub and r.cold == linehaul.cold
               and any(order.id in st.get("order_ids", []) for st in r.stops) for r in runs):
        return None
    return "AT_HUB" if linehaul.status == "COMPLETED" else "TO_HUB"


def tracking(session: Session, orders: list[m.Order]) -> dict:
    """Where each planned or moving order is: {order id: {run_code, truck_id, eta, stage}}."""
    wanted = {o.id: o for o in orders if o.status in ("PLANNED", "DISPATCHED")}
    if not wanted:
        return {}
    by_plan = defaultdict(list)
    for r in session.scalars(select(m.DispatchRun)
                             .where(m.DispatchRun.plan_id.in_(select(m.DispatchRun.plan_id).where(m.DispatchRun.status != "COMPLETED")))
                             .order_by(m.DispatchRun.id)):
        by_plan[r.plan_id].append(r)
    out = {}
    for runs in by_plan.values():
        into_hub = [r for r in runs if r.leg == "linehaul"]
        for r in runs:
            if r.leg == "linehaul":
                continue
            for st in r.stops:
                for i in st.get("order_ids", []):
                    if i not in wanted or _done(st) or i in out:
                        continue
                    left = m.aware(r.departed_at)
                    stages = {stage_of(h, wanted[i], runs) for h in into_hub} - {None} if r.status == "PLANNED" else set()
                    out[i] = {"run_code": r.run_code, "truck_id": r.truck_id,
                              "eta": datetime.fromtimestamp(left.timestamp() + 3600 * st.get("drive_h", st["arrival_h"]),
                                                            m.MYT).isoformat() if left else None,
                              "stage": "TO_HUB" if "TO_HUB" in stages else ("AT_HUB" if stages else None)}
    return out


def place_names(session: Session) -> dict:
    """Readable names for farm, hub, customer and product ids."""
    names = {f.farm_id: f.farm_name for f in session.scalars(select(m.Farm))}
    names.update({h.hub_id: h.hub_name for h in session.scalars(select(m.Hub))})
    names.update({c.customer_id: c.customer_name or (f"{c.customer_id}, {c.state}" if c.state else c.customer_id)
                  for c in session.scalars(select(m.Customer))})
    names.update({p.sku_id: p.sku_name for p in session.scalars(select(m.Product))})
    names.update({v.vehicle_type_id: v.vehicle_name for v in session.scalars(select(m.VehicleType))})
    return {k: v for k, v in names.items() if v}


def run_dict(r: m.DispatchRun, trucks: dict | None = None, names: dict | None = None,
             phones: dict | None = None) -> dict:
    t = (trucks or {}).get(r.truck_id)
    names = names or {}
    stops = [{**st, "name": names.get(st["customer_id"], st["customer_id"]),
              "lines": [{**ln, "name": names.get(ln["sku_id"], ln["sku_id"])} for ln in st.get("lines", [])]}
             for st in r.stops]
    for st in stops:
        for kind in ("returned", "missing"):
            if st.get(kind):
                st[kind] = [{**ln, "name": names.get(ln["sku_id"], ln["sku_id"])} for ln in st[kind]]
        if phones is not None:
            st["phone"] = phones.get(st["customer_id"])
    return {
        "id": r.id, "plan_id": r.plan_id, "run_code": r.run_code, "leg": r.leg, "origin_id": r.origin_id,
        "destination": r.destination, "vehicle_type_id": r.vehicle_type_id, "cold": r.cold, "boxes": r.boxes,
        "km": r.km, "hours": r.hours, "cost_rm": r.cost_rm, "stops": stops, "path": r.path,
        "origin_name": names.get(r.origin_id, r.origin_id),
        "destination_name": names.get(r.destination, r.destination),
        "vehicle_name": names.get(r.vehicle_type_id, r.vehicle_type_id),
        "pickups": [{**p, "name": names.get(p["farm_id"], p["farm_id"]),
                     "lines": [{**ln, "name": names.get(ln["sku_id"], ln["sku_id"])} for ln in p.get("lines", [])]}
                    for p in (r.pickups or [])],
        "updated_at": m.aware(r.updated_at).isoformat() if r.updated_at else None,
        "for_day": r.for_day.isoformat() if r.for_day else None,
        "leave_within_h": r.leave_within_h, "co2_kg": r.co2_kg,
        "departed_at": m.aware(r.departed_at).isoformat() if r.departed_at else None,
        "truck_id": r.truck_id, "driver_id": r.driver_id or (t.driver_id if t else None), "status": r.status,
    }
