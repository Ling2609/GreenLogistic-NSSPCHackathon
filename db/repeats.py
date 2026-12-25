"""Orders that come back every week. There is no scheduler: a free host sleeps, so the next days are filled in
whenever someone looks at the orders."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .billing import fill_prices

DAYS_AHEAD = 2  # added this early, so a shop can still change one and the dispatcher can plan ahead


def _on_list(session: Session, r: m.RepeatOrder, day: date) -> bool:
    """Someone removed this repeat order and added it again: the orders of the first one are still there."""
    return session.scalar(select(m.Order.id).where(
        m.Order.source == "repeat", m.Order.customer_id == r.customer_id, m.Order.sku_id == r.sku_id,
        m.Order.deliver_on == day, m.Order.status != "CANCELLED").limit(1)) is not None


def same_days(session: Session, customer_id: str, sku_id: str, weekdays: list, but: int | None = None) -> list[int]:
    """Weekdays on which this product already repeats for this shop."""
    rows = session.scalars(select(m.RepeatOrder).where(m.RepeatOrder.customer_id == customer_id, m.RepeatOrder.sku_id == sku_id))
    return sorted({d for r in rows if r.id != but for d in r.weekdays} & set(weekdays))


def next_days(session: Session, r: m.RepeatOrder) -> list[str]:
    """The days whose orders are on the list already."""
    days = session.scalars(select(m.Order.deliver_on).where(
        m.Order.source == "repeat", m.Order.customer_id == r.customer_id, m.Order.sku_id == r.sku_id,
        m.Order.deliver_on >= m.today(), m.Order.status != "CANCELLED"))
    return sorted({d.isoformat() for d in days})


def add_due(session: Session, today: date | None = None) -> int:
    """Add the orders due from today to DAYS_AHEAD. Each day is added once; days nobody looked at are skipped,
    because yesterday's vegetables can't be delivered any more."""
    today = today or m.today()
    last = today + timedelta(days=DAYS_AHEAD)
    added = 0
    rows = session.scalars(select(m.RepeatOrder).where(m.RepeatOrder.active.is_(True)).order_by(m.RepeatOrder.id).with_for_update())
    for r in rows.all():
        day = max(today, r.added_until + timedelta(days=1)) if r.added_until else today
        while day <= last:
            if day.weekday() in r.weekdays and not (r.added_until is None and _on_list(session, r, day)):
                session.add(m.Order(customer_id=r.customer_id, sku_id=r.sku_id, boxes=r.boxes, cold_storage_requested=r.cold,
                                    max_lead_time_h=r.max_lead_time_h, deliver_on=day, source="repeat"))
                added += 1
            day += timedelta(days=1)
        if r.added_until is None or r.added_until < last:
            r.added_until = last
    if added:
        fill_prices(session)
    session.commit()
    return added


def change(session: Session, row: m.RepeatOrder, changes: dict) -> None:
    """New weekdays or a restart count from the first day not filled in yet, so no day gets a second order."""
    for k, v in changes.items():
        setattr(row, k, v)
    session.commit()


def as_dict(r: m.RepeatOrder, names: dict) -> dict:
    return {"id": r.id, "customer_id": r.customer_id, "customer_name": names.get(r.customer_id, r.customer_id),
            "sku_id": r.sku_id, "sku_name": names.get(r.sku_id, r.sku_id), "boxes": r.boxes, "cold": r.cold,
            "max_lead_time_h": r.max_lead_time_h, "weekdays": r.weekdays, "active": r.active}
