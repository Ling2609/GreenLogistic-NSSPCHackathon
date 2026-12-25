"""What each shop received and owes. An order keeps the price of the day it was placed, so a new price never changes
what a shop already ordered. Only boxes that were handed over count."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import models as m
from .lifecycle import place_names

# What goes on printed papers: who the co-op is, and how to pay it
BUSINESS = ("business_name", "business_details", "payment_details")


def fill_prices(session: Session) -> None:
    """Give orders without a price the product's current one. The caller commits."""
    session.flush()
    price = select(m.Product.price_rm).where(m.Product.sku_id == m.Order.sku_id).scalar_subquery()
    session.execute(update(m.Order).where(m.Order.price_rm.is_(None)).values(price_rm=price)
                    .execution_options(synchronize_session=False))


def business(session: Session) -> dict:
    rows = {k: session.get(m.Setting, k) for k in BUSINESS}
    return {k: r.value if r else "" for k, r in rows.items()}


def _month(month: str) -> tuple[datetime, datetime]:
    """First moment of a month like 2026-12 in Malaysia, and of the next one, in UTC as stored."""
    y, n = map(int, month.split("-"))
    start, end = datetime(y, n, 1, tzinfo=m.MYT), datetime(y + n // 12, n % 12 + 1, 1, tzinfo=m.MYT)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _delivered(session: Session, month: str, customer_id: str | None = None) -> list[m.Order]:
    start, end = _month(month)
    q = select(m.Order).where(m.Order.status == "DELIVERED", m.Order.delivered_at >= start, m.Order.delivered_at < end)
    if customer_id:
        q = q.where(m.Order.customer_id == customer_id)
    return list(session.scalars(q.order_by(m.Order.delivered_at, m.Order.id)))


def _amount(o: m.Order) -> float | None:
    return None if o.price_rm is None else round(o.boxes * o.price_rm, 2)


def _totals(orders: list[m.Order]) -> dict:
    return {"boxes": sum(o.boxes for o in orders), "amount_rm": round(sum(_amount(o) or 0 for o in orders), 2),
            "unpriced_boxes": sum(o.boxes for o in orders if o.price_rm is None)}


def statements(session: Session, month: str) -> dict:
    """One line per customer who received something that month, the biggest first."""
    by = defaultdict(list)
    for o in _delivered(session, month):
        by[o.customer_id].append(o)
    names = place_names(session)
    rows = [{"customer_id": c, "name": names.get(c, c), **_totals(orders)} for c, orders in by.items()]
    return {"month": month, "customers": sorted(rows, key=lambda r: (-r["amount_rm"], r["name"])),
            "total": _totals([o for orders in by.values() for o in orders])}


def statement(session: Session, customer: m.Customer, month: str) -> dict:
    orders = _delivered(session, month, customer.customer_id)
    names = place_names(session)
    return {
        "month": month, "business": business(session),
        "customer": {"customer_id": customer.customer_id, "name": names.get(customer.customer_id, customer.customer_id),
                     "state": customer.state, "phone": customer.phone},
        "lines": [{"order_id": o.id, "day": m.aware(o.delivered_at).astimezone(m.MYT).date().isoformat(),
                   "product": names.get(o.sku_id, o.sku_id), "boxes": o.boxes, "price_rm": o.price_rm, "amount_rm": _amount(o)}
                  for o in orders],
        "total": _totals(orders),
    }


def statements_csv(session: Session, month: str) -> str:
    from .reports import _cell
    names = place_names(session)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Order", "Delivered", "Customer ID", "Customer", "Product", "Boxes", "Price a box (RM)", "Amount (RM)"])
    for o in _delivered(session, month):
        amount = _amount(o)
        w.writerow([_cell(v) for v in (
            o.id, m.aware(o.delivered_at).astimezone(m.MYT).date().isoformat(), o.customer_id, names.get(o.customer_id, o.customer_id),
            names.get(o.sku_id, o.sku_id), f"{o.boxes:g}", "" if amount is None else f"{o.price_rm:.2f}", "" if amount is None else f"{amount:.2f}")])
    return out.getvalue()
