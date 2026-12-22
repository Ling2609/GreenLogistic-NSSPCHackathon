"""Order lifecycle and dispatch: confirm orders, turn a plan into truck runs, follow them to delivery.

    PENDING -> CONFIRMED -> PLANNED -> DISPATCHED -> DELIVERED
                       \\-> UNSERVED (no farm could supply it; can be confirmed again)
    Any open order can be CANCELLED.
"""

from __future__ import annotations

from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine import plan, scenario_by_id
from . import models as m
from .store import load_from_db

# Status changes people may make by hand. PLANNED, DISPATCHED and DELIVERED come from dispatching.
MANUAL = {
    "PENDING": {"CONFIRMED", "CANCELLED"},
    "CONFIRMED": {"PENDING", "CANCELLED"},
    "UNSERVED": {"CONFIRMED", "CANCELLED"},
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
    order.status = new
    session.commit()
    return order


def confirm_pending(session: Session) -> int:
    orders = session.scalars(select(m.Order).where(m.Order.status == "PENDING")).all()
    for o in orders:
        o.status = "CONFIRMED"
    session.commit()
    return len(orders)


def create_dispatch(session: Session, option: str, scenario_id: str, user_id: int | None) -> m.DispatchPlan:
    """Route every confirmed order with one option, save the runs, give each run a truck, and move orders on."""
    if not session.scalar(select(m.Order).where(m.Order.status == "CONFIRMED").limit(1)):
        raise LifecycleError("There are no confirmed orders to dispatch. Confirm some orders first.")
    data = load_from_db(session, statuses=("CONFIRMED",))
    result = plan(data, option, scenario_by_id(scenario_id).with_overrides(deliveries_per_week=1))

    ids = defaultdict(list)  # (customer, sku) -> confirmed order ids
    for row in data.demand.itertuples(index=False):
        ids[(row.customer_id, row.sku_id)].append(int(row.order_id))

    # Hand out available trucks of the right type in turn; a truck can do several runs
    pools = defaultdict(deque)
    for t in session.scalars(select(m.Truck).where(m.Truck.status == "AVAILABLE").order_by(m.Truck.truck_id)):
        pools[t.vehicle_type_id].append(t.truck_id)

    dp = m.DispatchPlan(option=result["option"], summary=result["summary"], created_by=user_id)
    session.add(dp)
    session.flush()
    planned = set()
    for r in result["runs"]:
        stops = []
        for st in r["stops"]:
            order_ids = sorted({i for ln in st["lines"] for i in ids.get((st["customer_id"], ln["sku_id"]), [])})
            if r["leg"] != "linehaul":
                planned.update(order_ids)
            stops.append({**st, "order_ids": order_ids if r["leg"] != "linehaul" else [], "delivered": False})
        truck = None
        if pools[r["vehicle_type"]]:
            truck = pools[r["vehicle_type"]][0]
            pools[r["vehicle_type"]].rotate(-1)
        session.add(m.DispatchRun(
            plan_id=dp.id, run_code=r["run_id"], leg=r["leg"], origin_id=r["farm_id"], destination=r["region"],
            vehicle_type_id=r["vehicle_type"], cold=r["cold"], boxes=r["boxes"], km=r["km"], hours=r["hours"],
            cost_rm=r["cost_rm"], stops=stops, path=r["path"], pickups=r.get("pickups") or [], truck_id=truck))
    for o in session.scalars(select(m.Order).where(m.Order.status == "CONFIRMED")):
        o.status = "PLANNED" if o.id in planned else "UNSERVED"
    session.commit()
    return dp


def _settle_orders(session: Session, run: m.DispatchRun, order_ids: list) -> None:
    """An order is delivered once every stop carrying it, on any run of this plan, is delivered."""
    if not order_ids:
        return
    runs = session.scalars(select(m.DispatchRun).where(m.DispatchRun.plan_id == run.plan_id)).all()
    waiting = {i for r in runs for st in r.stops if not st.get("delivered") for i in st.get("order_ids", [])}
    for o in session.scalars(select(m.Order).where(m.Order.id.in_(order_ids))).all():
        if o.status in ("PLANNED", "DISPATCHED") and o.id not in waiting:
            o.status = "DELIVERED"


def change_run_status(session: Session, run: m.DispatchRun, new: str) -> m.DispatchRun:
    order = {"PLANNED": 0, "DISPATCHED": 1, "COMPLETED": 2}
    if new not in order or order[new] != order[run.status] + 1:
        raise LifecycleError(f"A {run.status.lower()} run can't be marked {new.lower()}.")
    run.status = new
    order_ids = [i for st in run.stops for i in st.get("order_ids", [])]
    if new == "DISPATCHED" and order_ids:
        for o in session.scalars(select(m.Order).where(m.Order.id.in_(order_ids))).all():
            if o.status == "PLANNED":
                o.status = "DISPATCHED"
    if new == "COMPLETED":
        now = m.utcnow().isoformat()
        run.stops = [st if st.get("delivered") else {**st, "delivered": True, "delivered_at": now} for st in run.stops]
        session.flush()
        _settle_orders(session, run, order_ids)
    session.commit()
    return run


def deliver_stop(session: Session, run: m.DispatchRun, index: int) -> m.DispatchRun:
    """The driver hands over one stop. The run completes itself after its last stop."""
    if run.status != "DISPATCHED":
        raise LifecycleError("Start the run before marking stops delivered.")
    if not 0 <= index < len(run.stops):
        raise LifecycleError("That stop isn't on this run.")
    st = run.stops[index]
    if st.get("delivered"):
        return run
    stops = list(run.stops)
    stops[index] = {**st, "delivered": True, "delivered_at": m.utcnow().isoformat()}
    run.stops = stops
    if all(x.get("delivered") for x in stops):
        run.status = "COMPLETED"
    session.flush()
    _settle_orders(session, run, st.get("order_ids", []))
    session.commit()
    return run


def place_names(session: Session) -> dict:
    """Readable names for farm, hub, customer and product ids."""
    names = {f.farm_id: f.farm_name for f in session.scalars(select(m.Farm))}
    names.update({h.hub_id: h.hub_name for h in session.scalars(select(m.Hub))})
    names.update({c.customer_id: c.customer_name or (f"{c.customer_id}, {c.state}" if c.state else c.customer_id)
                  for c in session.scalars(select(m.Customer))})
    names.update({p.sku_id: p.sku_name for p in session.scalars(select(m.Product))})
    names.update({v.vehicle_type_id: v.vehicle_name for v in session.scalars(select(m.VehicleType))})
    return {k: v for k, v in names.items() if v}


def run_dict(r: m.DispatchRun, trucks: dict | None = None, names: dict | None = None) -> dict:
    t = (trucks or {}).get(r.truck_id)
    names = names or {}
    stops = [{**st, "name": names.get(st["customer_id"], st["customer_id"]),
              "lines": [{**ln, "name": names.get(ln["sku_id"], ln["sku_id"])} for ln in st.get("lines", [])]}
             for st in r.stops]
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
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        "truck_id": r.truck_id, "driver_id": t.driver_id if t else None, "status": r.status,
    }
