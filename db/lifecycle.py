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
            cost_rm=r["cost_rm"], stops=stops, path=r["path"], truck_id=truck))
    for o in session.scalars(select(m.Order).where(m.Order.status == "CONFIRMED")):
        o.status = "PLANNED" if o.id in planned else "UNSERVED"
    session.commit()
    return dp


def change_run_status(session: Session, run: m.DispatchRun, new: str) -> m.DispatchRun:
    order = {"PLANNED": 0, "DISPATCHED": 1, "COMPLETED": 2}
    if new not in order or order[new] != order[run.status] + 1:
        raise LifecycleError(f"A {run.status.lower()} run can't be marked {new.lower()}.")
    run.status = new
    order_ids = [i for st in run.stops for i in st.get("order_ids", [])]
    if new == "COMPLETED":
        run.stops = [{**st, "delivered": True} for st in run.stops]
    orders = session.scalars(select(m.Order).where(m.Order.id.in_(order_ids))).all() if order_ids else []
    for o in orders:
        if o.status == "CANCELLED":
            continue
        if new == "DISPATCHED" and o.status == "PLANNED":
            o.status = "DISPATCHED"
        elif new == "COMPLETED" and o.status in ("PLANNED", "DISPATCHED"):
            # Delivered once every run carrying it in this plan is complete
            others = session.scalars(select(m.DispatchRun).where(
                m.DispatchRun.plan_id == run.plan_id, m.DispatchRun.id != run.id, m.DispatchRun.status != "COMPLETED")).all()
            if not any(o.id in st.get("order_ids", []) for r in others for st in r.stops):
                o.status = "DELIVERED"
    session.commit()
    return run


def run_dict(r: m.DispatchRun, trucks: dict | None = None) -> dict:
    t = (trucks or {}).get(r.truck_id)
    return {
        "id": r.id, "plan_id": r.plan_id, "run_code": r.run_code, "leg": r.leg, "origin_id": r.origin_id,
        "destination": r.destination, "vehicle_type_id": r.vehicle_type_id, "cold": r.cold, "boxes": r.boxes,
        "km": r.km, "hours": r.hours, "cost_rm": r.cost_rm, "stops": r.stops, "path": r.path,
        "truck_id": r.truck_id, "driver_id": t.driver_id if t else None, "status": r.status,
    }
