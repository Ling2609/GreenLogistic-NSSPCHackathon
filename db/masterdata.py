"""Farms, products, hubs, vehicle types and settings edited in the app, so a workbook is never required."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.data import region_key
from engine.scenarios import SCENARIOS
from . import models as m


class _Row(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)


class _Place(_Row):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    state: str = Field(default="", max_length=60)


class FarmIn(_Place):
    farm_name: str = Field(min_length=1, max_length=120, pattern=r"\S")


class HubIn(_Place):
    hub_name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    capacity_boxes: float = Field(gt=0, le=1_000_000)
    fixed_cost_rm: float = Field(ge=0, le=1_000_000)
    handling_rm_per_box: float = Field(ge=0, le=1000)
    cold: bool = True
    dwell_h: float = Field(default=3, ge=0, le=72)
    kind: str = Field(default="distribution", pattern="^(collection|distribution)$")


class ProductIn(_Row):
    sku_name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    cold_required: bool = False
    shelf_life_cold_h: float = Field(gt=0, le=10_000)
    shelf_life_ambient_h: float = Field(gt=0, le=10_000)
    spoilage_rate_per_h_after_limit: float = Field(default=0.02, ge=0, le=1)
    price_rm: Optional[float] = Field(default=None, ge=0, le=100_000, allow_inf_nan=False)


class VehicleTypeIn(_Row):
    """Vehicle types themselves are fixed, because the planner needs exactly a van, a lorry and a refrigerated truck."""
    vehicle_name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    capacity_boxes: float = Field(ge=1, le=100_000)
    avg_speed_kmph: float = Field(gt=0, le=200)
    fuel_l_per_km: float = Field(gt=0, le=10)
    fixed_cost_per_trip_rm: float = Field(ge=0, le=100_000)
    maintenance_rm_per_km: float = Field(ge=0, le=1000)


# kind -> (table, what people send, id column, id prefix; no prefix means rows can only be edited)
KINDS = {
    "farms": (m.Farm, FarmIn, "farm_id", "F"),
    "products": (m.Product, ProductIn, "sku_id", "SKU_"),
    "hubs": (m.Hub, HubIn, "hub_id", "H"),
    "vehicle-types": (m.VehicleType, VehicleTypeIn, "vehicle_type_id", None),
}


def as_dict(row) -> dict:
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def list_rows(session: Session, kind: str) -> list[dict]:
    model, _, key, _ = KINDS[kind]
    return [as_dict(r) for r in session.scalars(select(model).order_by(getattr(model, key)))]


def tidy_state(session: Session, state: Optional[str]) -> Optional[str]:
    """The spelling already in use for a state, so "SELANGOR" and "Selangor" don't become two regions."""
    state = " ".join((state or "").split())
    if not state:
        return None
    for model in (m.Customer, m.Farm, m.Hub):
        for known in session.scalars(select(model.state).where(model.state.is_not(None)).distinct()):
            if region_key(known) == region_key(state):
                return known
    return state


def delete_row(session: Session, kind: str, row_id: str) -> Optional[str]:
    """Remove an entry nothing refers to. Returns its name, or None when there's no such entry."""
    model, name = {"farms": (m.Farm, "farm_name"), "products": (m.Product, "sku_name"), "hubs": (m.Hub, "hub_name"),
                   "customers": (m.Customer, "customer_name")}.get(kind, (None, None))
    row = model and session.get(model, row_id.upper())
    if row is None:
        return None
    row_id = row_id.upper()
    column = model.__table__.primary_key.columns.keys()[0]
    label = getattr(row, name) or row_id
    if kind in ("products", "customers"):
        for table, word in ((m.Order, "orders"), (m.RepeatOrder, "repeat orders")):
            if session.scalar(select(table.id).where(getattr(table, column) == row_id).limit(1)):
                raise ValueError(f"{label} has {word}, so it can't be removed.")
    else:
        for r in session.scalars(select(m.DispatchRun)):
            if row_id in {r.origin_id, *(p["farm_id"] for p in r.pickups or []), *(st["customer_id"] for st in r.stops)}:
                raise ValueError(f"Trucks have run to {label}, so it stays for the reports."
                                 + (" Set its supply to 0 to stop using it." if kind == "farms" else ""))
    if kind != "products":
        user = session.scalar(select(m.User).where(getattr(m.User, column) == row_id, m.User.active.is_(True)).limit(1))
        if user:
            raise ValueError(f"The account {user.email} belongs to {label}. Turn it off or link it elsewhere first.")
    session.delete(row)
    session.commit()
    return label


def save_row(session: Session, kind: str, body: dict, row_id: Optional[str] = None) -> Optional[dict]:
    """Add a row, or change the one with this id. Returns None when there's no such row (or it can't be added)."""
    model, schema, key, prefix = KINDS[kind]
    sent = schema(**body)
    values = sent.model_dump()
    if row_id and model is m.Product and "price_rm" not in sent.model_fields_set:
        del values["price_rm"]
    values = {k: (v.strip() if isinstance(v, str) else int(v) if isinstance(v, bool) else v) for k, v in values.items()}
    if "state" in values:
        values["state"] = tidy_state(session, values["state"])
    if row_id is None:
        if prefix is None:
            return None
        n = session.scalar(select(func.count()).select_from(model)) + 1
        while session.get(model, f"{prefix}{n:03d}"):
            n += 1
        row = model(**{key: f"{prefix}{n:03d}"})
        if model is m.Farm:
            row.location_id = row.farm_id
        session.add(row)
    else:
        row = session.get(model, row_id.upper())
        if row is None:
            return None
    for k, v in values.items():
        setattr(row, k, v)
    if model is m.Product:
        from .billing import fill_prices
        fill_prices(session)
    session.commit()
    return as_dict(row)


DEFAULT_FUEL_RM = SCENARIOS[0].fuel_price_rm


def fuel_price(session: Session) -> float:
    row = session.get(m.Setting, "fuel_price_rm")
    return float(row.value) if row else DEFAULT_FUEL_RM


def set_fuel_price(session: Session, price: float) -> None:
    session.merge(m.Setting(key="fuel_price_rm", value=price))
    session.commit()
