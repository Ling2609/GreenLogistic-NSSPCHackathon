"""Farms, products, hubs, vehicle types and settings edited in the app, so a workbook is never required."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.scenarios import SCENARIOS
from . import models as m


class _Place(BaseModel):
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


class ProductIn(BaseModel):
    sku_name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    cold_required: bool = False
    shelf_life_cold_h: float = Field(gt=0, le=10_000)
    shelf_life_ambient_h: float = Field(gt=0, le=10_000)
    spoilage_rate_per_h_after_limit: float = Field(default=0.02, ge=0, le=1)
    price_rm: Optional[float] = Field(default=None, ge=0, le=100_000, allow_inf_nan=False)


class VehicleTypeIn(BaseModel):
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


def save_row(session: Session, kind: str, body: dict, row_id: Optional[str] = None) -> Optional[dict]:
    """Add a row, or change the one with this id. Returns None when there's no such row (or it can't be added)."""
    model, schema, key, prefix = KINDS[kind]
    sent = schema(**body)
    values = sent.model_dump()
    if row_id and model is m.Product and "price_rm" not in sent.model_fields_set:
        del values["price_rm"]
    values = {k: (v.strip() if isinstance(v, str) else int(v) if isinstance(v, bool) else v) for k, v in values.items()}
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
