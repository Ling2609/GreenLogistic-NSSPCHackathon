"""Moving data between the database and the planning engine's Dataset."""

from __future__ import annotations

import math
from datetime import timedelta

import pandas as pd
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from engine.data import Dataset, DataError
from . import models as m
from .masterdata import fuel_price

# Dataset frame -> model. Only the model's columns are stored; extra workbook columns are ignored.
MASTER = [
    ("farms", m.Farm),
    ("products", m.Product),
    ("customers", m.Customer),
    ("vehicles", m.VehicleType),
    ("hubs", m.Hub),
    ("farm_products", m.FarmProduct),
]


def _columns(model) -> list[str]:
    return [c.name for c in model.__table__.columns if not (c.primary_key and c.autoincrement is True and c.name == "id")]


def _clean(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if hasattr(value, "item"):  # numpy scalar
        return value.item()
    return value


def _rows(df: pd.DataFrame | None, model) -> list[dict]:
    if df is None or df.empty:
        return []
    cols = [c for c in _columns(model) if c in df.columns]
    return [{c: _clean(r[c]) for c in cols} for _, r in df.iterrows()]


def is_empty(session: Session) -> bool:
    """Nothing was ever loaded. A co-op that cleared the sample data to start from scratch isn't empty."""
    return session.scalar(select(func.count()).select_from(m.VehicleType)) == 0


def _tidy(model, rows: list[dict], old: dict) -> list[dict]:
    """Phone numbers and prices are optional workbook columns. Without them, a shop or product that is clearly the
    same one as before keeps what was typed into the app."""
    for r in rows:
        if model is m.Customer:
            phone = str(r.get("phone") or "").strip()
            digits = "".join(ch for ch in phone.removesuffix(".0") if ch.isdigit())
            if digits and digits[0] != "0" and not digits.startswith("60"):
                digits = "0" + digits  # a spreadsheet drops the first zero of a number
            r["phone"] = digits if 7 <= len(digits) <= 15 else None
        elif model is m.Product:
            price = pd.to_numeric(r.get("price_rm"), errors="coerce")
            r["price_rm"] = float(price) if pd.notna(price) and 0 <= price <= 100_000 else None
        else:
            return rows
        key, name, extra = ("customer_id", "customer_name", "phone") if model is m.Customer else ("sku_id", "sku_name", "price_rm")
        before = old.get((model, r[key]))
        if r[extra] is None and before and r.get(name) and r[name] == before[0]:
            r[extra] = before[1]
    return rows


def import_dataset(session: Session, data: Dataset, filename: str) -> dict:
    """Replace farms, products, customers, vehicles, hubs, capacities and imported demand with the dataset's.
    Orders typed into the app, and orders already delivered, are kept (with their ids, which finished runs refer to),
    together with their customer and product if the new data doesn't have them. So are trucks and their types."""
    if session.scalar(select(m.DispatchRun).where(m.DispatchRun.status != "COMPLETED").limit(1)):
        raise DataError("Trucks are still planned or on the road. Finish those runs, or undo the plan, then import.")
    # SQLite hands out freed ids again; new orders must not take the id of an order on an old run
    last_id = session.scalar(select(func.max(m.Order.id))) or 0
    manual = [
        {c.name: getattr(o, c.name) for c in m.Order.__table__.columns}
        for o in session.scalars(select(m.Order).where(or_(m.Order.source != "import", m.Order.status == "DELIVERED")))
    ]
    repeats = [{c.name: getattr(r, c.name) for c in m.RepeatOrder.__table__.columns} for r in session.scalars(select(m.RepeatOrder))]

    def saved(model, key, ids):
        return {getattr(x, key): {k: getattr(x, k) for k in _columns(model)}
                for x in session.scalars(select(model).where(getattr(model, key).in_(ids)))}

    old_customers = saved(m.Customer, "customer_id", {o["customer_id"] for o in manual + repeats})
    old_products = saved(m.Product, "sku_id", {o["sku_id"] for o in manual + repeats})
    old = {(m.Customer, c.customer_id): (c.customer_name, c.phone) for c in session.scalars(select(m.Customer))}
    old.update({(m.Product, p.sku_id): (p.sku_name, p.price_rm) for p in session.scalars(select(m.Product))})
    trucks = [{c: getattr(t, c) for c in ("truck_id", "vehicle_type_id", "base", "driver_id", "status")}
              for t in session.scalars(select(m.Truck))]
    old_types = saved(m.VehicleType, "vehicle_type_id", {t["vehicle_type_id"] for t in trucks})
    drove = session.execute(select(m.DispatchRun.id, m.DispatchRun.truck_id).where(m.DispatchRun.truck_id.is_not(None))).all()
    session.execute(delete(m.Truck))
    for model in (m.Order, m.FarmProduct, m.Hub, m.VehicleType, m.Customer, m.Product, m.Farm):
        session.execute(delete(model))

    counts = {}
    for attr, model in MASTER:
        rows = _tidy(model, _rows(getattr(data, attr), model), old)
        if rows:
            session.execute(model.__table__.insert(), rows)
        counts[attr] = len(rows)

    customers = set(data.customers["customer_id"])
    products = set(data.products["sku_id"])
    demand, skipped = [], 0
    for _, r in data.demand.iterrows():
        if r["customer_id"] not in customers or r["sku_id"] not in products:
            skipped += 1
            continue
        boxes = math.ceil(float(r["weekly_demand_mean_boxes"]))  # trucks carry whole boxes
        if boxes <= 0:
            continue
        cold = r.get("cold_storage_requested", 0)
        lead = r.get("max_lead_time_h", 48)
        demand.append({
            "customer_id": r["customer_id"], "sku_id": r["sku_id"], "boxes": boxes,
            "cold_storage_requested": bool(int(_clean(cold) or 0)), "max_lead_time_h": float(_clean(lead) or 48),
            "status": "PENDING", "source": "import",
        })
    if session.get_bind().dialect.name == "sqlite":
        demand = [{**d, "id": last_id + i} for i, d in enumerate(demand, 1)]
    if demand:
        session.execute(m.Order.__table__.insert(), demand)
    counts["orders"], counts["orders_skipped"] = len(demand), skipped

    kept = 0
    for model, o in [(m.Order, o) for o in manual] + [(m.RepeatOrder, r) for r in repeats]:
        if o["sku_id"] not in products:
            session.add(m.Product(**old_products[o["sku_id"]]))
            products.add(o["sku_id"])
        if o["customer_id"] not in customers:
            session.add(m.Customer(**old_customers[o["customer_id"]]))
            customers.add(o["customer_id"])
        session.flush()
        session.add(model(**o))
        kept += model is m.Order and o["source"] != "import"
    counts["manual_orders_kept"] = kept

    vehicle_types = set(data.vehicles["vehicle_type_id"])
    session.add_all(m.VehicleType(**v) for k, v in old_types.items() if k not in vehicle_types)
    session.flush()
    session.add_all(m.Truck(**t) for t in trucks)
    session.flush()
    for run_id, truck_id in drove:
        session.execute(update(m.DispatchRun).where(m.DispatchRun.id == run_id).values(truck_id=truck_id, updated_at=m.DispatchRun.updated_at))
    counts["trucks_kept"] = len(trucks)

    from .billing import fill_prices  # billing uses this module's readers
    fill_prices(session)
    session.add(m.ImportRun(filename=filename, source=data.source, counts=counts))
    session.commit()
    return counts


def clear_all(session: Session) -> dict:
    """Remove every farm, product, customer, hub, order and finished plan, for a co-op entering its own. Vehicle types
    and trucks stay. Accounts tied to a farm, hub or shop are turned off, because that place no longer exists."""
    if session.scalar(select(m.DispatchRun).where(m.DispatchRun.status != "COMPLETED").limit(1)):
        raise DataError("Trucks are still planned or on the road. Finish those runs, or undo the plan, then clear the data.")
    data = load_from_db(session)
    none = {a: getattr(data, a).iloc[0:0] for a in ("farms", "products", "farm_products", "customers", "demand")}
    data = Dataset(**none, vehicles=data.vehicles, source="own")
    for model in (m.DispatchRun, m.DispatchPlan, m.Order, m.RepeatOrder):
        session.execute(delete(model))
    linked = [u.id for u in session.scalars(select(m.User).where(m.User.role.in_(("farm_manager", "hub_operator", "buyer"))))]
    session.execute(update(m.User).where(m.User.id.in_(linked)).values(active=False, farm_id=None, hub_id=None, customer_id=None))
    session.execute(delete(m.AuthToken).where(m.AuthToken.user_id.in_(linked)))
    return import_dataset(session, data, "your own data")


def _frame(session: Session, model) -> pd.DataFrame:
    rows = [{c: getattr(obj, c) for c in _columns(model)} for obj in session.scalars(select(model))]
    return pd.DataFrame(rows, columns=_columns(model))


def load_from_db(session: Session, statuses: tuple | None = None, day=None) -> Dataset:
    """Build the planner's Dataset from the database. By default this is the current week's picture for
    what-ifs: every open order, plus what was delivered in the last 7 days (and since the last import, which brings
    its own week of demand). Pass statuses to plan only, say, confirmed orders, and a
    day to leave out orders wanted later than that."""
    if is_empty(session):
        raise DataError("The database has no data yet. Import a workbook first.")
    last = session.scalars(select(m.ImportRun).order_by(m.ImportRun.id.desc())).first()
    if statuses:
        q = select(m.Order).where(m.Order.status.in_(statuses))
    else:
        since = m.utcnow() - timedelta(days=7)
        if last:
            since = max(since, m.aware(last.created_at))
        q = select(m.Order).where(or_(m.Order.status.not_in(("CANCELLED", "DELIVERED")),
                                      and_(m.Order.status == "DELIVERED", m.Order.delivered_at >= since)))
    # What-ifs look one week ahead
    q = q.where(or_(m.Order.deliver_on.is_(None), m.Order.deliver_on <= (day or m.today() + timedelta(days=6))))
    orders = session.scalars(q).all()
    demand = pd.DataFrame([{
        "order_id": o.id, "customer_id": o.customer_id, "sku_id": o.sku_id, "weekly_demand_mean_boxes": o.boxes,
        "cold_storage_requested": int(bool(o.cold_storage_requested)), "max_lead_time_h": o.max_lead_time_h,
    } for o in orders], columns=["order_id", "customer_id", "sku_id", "weekly_demand_mean_boxes",
                                  "cold_storage_requested", "max_lead_time_h"])
    hubs = _frame(session, m.Hub)
    return Dataset(
        farms=_frame(session, m.Farm), products=_frame(session, m.Product),
        farm_products=_frame(session, m.FarmProduct).drop(columns=["id"], errors="ignore"),
        customers=_frame(session, m.Customer), demand=demand, vehicles=_frame(session, m.VehicleType),
        source=last.source if last else "database", hubs=hubs if not hubs.empty else None,
        fuel_price_rm=fuel_price(session),
    )


def add_order(session: Session, *, customer_id: str, sku_id: str, boxes: int, lat: float, lon: float, state: str = "",
              cold: bool = False, max_lead_time_h: float = 48, deliver_on=None, request_id: str | None = None) -> m.Order:
    customer_id, sku_id = customer_id.strip().upper(), sku_id.strip().upper()
    if session.get(m.Product, sku_id) is None:
        raise DataError(f"Unknown product {sku_id}.")
    if session.get(m.Customer, customer_id) is None:
        session.add(m.Customer(customer_id=customer_id, lat=lat, lon=lon, state=state or None))
    order = m.Order(customer_id=customer_id, sku_id=sku_id, boxes=boxes, cold_storage_requested=cold,
                    max_lead_time_h=max_lead_time_h, deliver_on=deliver_on, source="manual", request_id=request_id)
    order.price_rm = session.get(m.Product, sku_id).price_rm
    session.add(order)
    session.commit()
    return order


def import_history(session: Session, limit: int = 20) -> list[dict]:
    runs = session.scalars(select(m.ImportRun).order_by(m.ImportRun.id.desc()).limit(limit))
    return [{"id": r.id, "filename": r.filename, "source": r.source, "counts": r.counts,
             "created_at": m.aware(r.created_at).isoformat()} for r in runs]
