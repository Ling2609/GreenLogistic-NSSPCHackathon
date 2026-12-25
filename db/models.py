"""Tables. Column names match the competition workbook so imports are one-to-one."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def aware(dt: datetime | None) -> datetime | None:
    """SQLite gives back times without a zone; they were stored as UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


# Malaysia has one time zone and no daylight saving, so a fixed offset is enough
MYT = timezone(timedelta(hours=8))


def today() -> date:
    return datetime.now(MYT).date()


class Base(DeclarativeBase):
    pass


class Farm(Base):
    __tablename__ = "farms"
    farm_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    farm_name: Mapped[str | None] = mapped_column(String(120))
    location_id: Mapped[str] = mapped_column(String(40))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    state: Mapped[str | None] = mapped_column(String(60))


class Product(Base):
    __tablename__ = "products"
    sku_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    sku_name: Mapped[str | None] = mapped_column(String(120))
    cold_required: Mapped[int] = mapped_column(Integer, default=0)
    shelf_life_cold_h: Mapped[float] = mapped_column(Float)
    shelf_life_ambient_h: Mapped[float] = mapped_column(Float)
    spoilage_rate_per_h_after_limit: Mapped[float] = mapped_column(Float)
    price_rm: Mapped[float | None] = mapped_column(Float)  # what a shop pays for a box


class FarmProduct(Base):
    __tablename__ = "farm_products"
    __table_args__ = (UniqueConstraint("farm_id", "sku_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    farm_id: Mapped[str] = mapped_column(ForeignKey("farms.farm_id", ondelete="CASCADE"))
    sku_id: Mapped[str] = mapped_column(ForeignKey("products.sku_id", ondelete="CASCADE"))
    daily_capacity_boxes: Mapped[float] = mapped_column(Float)


class Customer(Base):
    __tablename__ = "customers"
    customer_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    customer_name: Mapped[str | None] = mapped_column(String(120))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    state: Mapped[str | None] = mapped_column(String(60))
    phone: Mapped[str | None] = mapped_column(String(20))


class Hub(Base):
    __tablename__ = "hubs"
    hub_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hub_name: Mapped[str | None] = mapped_column(String(120))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    state: Mapped[str | None] = mapped_column(String(60))
    capacity_boxes: Mapped[float] = mapped_column(Float)
    fixed_cost_rm: Mapped[float] = mapped_column(Float)
    handling_rm_per_box: Mapped[float] = mapped_column(Float)
    cold: Mapped[int] = mapped_column(Integer, default=1)
    dwell_h: Mapped[float] = mapped_column(Float, default=3.0)
    kind: Mapped[str] = mapped_column(String(20), default="distribution")


class VehicleType(Base):
    __tablename__ = "vehicle_types"
    vehicle_type_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    vehicle_name: Mapped[str | None] = mapped_column(String(120))
    cold: Mapped[int] = mapped_column(Integer, default=0)
    capacity_boxes: Mapped[float] = mapped_column(Float)
    avg_speed_kmph: Mapped[float] = mapped_column(Float)
    fuel_l_per_km: Mapped[float] = mapped_column(Float)
    fixed_cost_per_trip_rm: Mapped[float] = mapped_column(Float)
    maintenance_rm_per_km: Mapped[float] = mapped_column(Float)


class Order(Base):
    """One order line. Imported Demand rows have source 'import'; orders typed into the app have
    'manual', and those added from a repeat order 'repeat'."""
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id", ondelete="CASCADE"), index=True)
    sku_id: Mapped[str] = mapped_column(ForeignKey("products.sku_id", ondelete="CASCADE"))
    boxes: Mapped[float] = mapped_column(Float)
    cold_storage_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    max_lead_time_h: Mapped[float] = mapped_column(Float, default=48)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    note: Mapped[str | None] = mapped_column(String(255))  # why it wasn't supplied or delivered
    price_rm: Mapped[float | None] = mapped_column(Float)  # a box, when it was ordered
    deliver_on: Mapped[date | None] = mapped_column(Date)  # None: on the next plan
    request_id: Mapped[str | None] = mapped_column(String(40), index=True)  # the form that sent it, so a retry adds nothing
    split_from: Mapped[int | None] = mapped_column(Integer)  # the order these boxes were first part of
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RepeatOrder(Base):
    """A shop's usual order: the same boxes on the same weekdays, until someone pauses it."""
    __tablename__ = "repeat_orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id", ondelete="CASCADE"), index=True)
    sku_id: Mapped[str] = mapped_column(ForeignKey("products.sku_id", ondelete="CASCADE"))
    boxes: Mapped[float] = mapped_column(Float)
    cold: Mapped[bool] = mapped_column(Boolean, default=False)
    max_lead_time_h: Mapped[float] = mapped_column(Float, default=48)
    weekdays: Mapped[list] = mapped_column(JSON, default=list)  # 0 is Monday
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    request_id: Mapped[str | None] = mapped_column(String(40))
    added_until: Mapped[date | None] = mapped_column(Date)  # orders exist for its days up to and including this one
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ImportRun(Base):
    __tablename__ = "import_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(20))  # workbook or sample
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Setting(Base):
    """A value the dispatcher changes in the app, such as the diesel price."""
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[float | str | dict] = mapped_column(JSON)


ROLES = ("dispatcher", "farm_manager", "hub_operator", "buyer", "driver")


class User(Base):
    """A person who signs in. farm_id / hub_id / customer_id tie a role to what it may see."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(255))
    farm_id: Mapped[str | None] = mapped_column(String(40))
    hub_id: Mapped[str | None] = mapped_column(String(40))
    customer_id: Mapped[str | None] = mapped_column(String(40))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuthToken(Base):
    """A signed-in session. Only the SHA-256 of the token is stored."""
    __tablename__ = "auth_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


ORDER_STATUSES = ("PENDING", "CONFIRMED", "PLANNED", "DISPATCHED", "DELIVERED", "CANCELLED", "UNSERVED", "FAILED")
TRUCK_STATUSES = ("AVAILABLE", "MAINTENANCE", "OFF_DUTY")
RUN_STATUSES = ("PLANNED", "DISPATCHED", "COMPLETED")


class Truck(Base):
    """A real vehicle: one plate, one vehicle type, an optional regular driver."""
    __tablename__ = "trucks"
    truck_id: Mapped[str] = mapped_column(String(40), primary_key=True)  # plate number
    vehicle_type_id: Mapped[str] = mapped_column(ForeignKey("vehicle_types.vehicle_type_id", ondelete="CASCADE"))
    base: Mapped[str | None] = mapped_column(String(40))  # farm or hub where it parks
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), default="AVAILABLE")


class DispatchPlan(Base):
    """A plan that was put into action: the confirmed orders at that moment, routed with one option."""
    __tablename__ = "dispatch_plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    option: Mapped[str] = mapped_column(String(4))
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    for_day: Mapped[date | None] = mapped_column(Date)  # the day its trucks leave
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DispatchRun(Base):
    """One truck run inside a dispatch plan, with its stops frozen as planned."""
    __tablename__ = "dispatch_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("dispatch_plans.id", ondelete="CASCADE"), index=True)
    run_code: Mapped[str] = mapped_column(String(20))
    leg: Mapped[str] = mapped_column(String(20))
    origin_id: Mapped[str] = mapped_column(String(40))
    destination: Mapped[str] = mapped_column(String(120))
    vehicle_type_id: Mapped[str] = mapped_column(String(40))
    cold: Mapped[bool] = mapped_column(Boolean, default=False)
    boxes: Mapped[float] = mapped_column(Float)
    km: Mapped[float] = mapped_column(Float)
    hours: Mapped[float] = mapped_column(Float)
    cost_rm: Mapped[float] = mapped_column(Float)
    stops: Mapped[list] = mapped_column(JSON, default=list)
    path: Mapped[list] = mapped_column(JSON, default=list)
    pickups: Mapped[list | None] = mapped_column(JSON, default=list)  # [{farm_id, lines}] loaded at each farm
    truck_id: Mapped[str | None] = mapped_column(ForeignKey("trucks.truck_id", ondelete="SET NULL"))
    driver_id: Mapped[int | None] = mapped_column(Integer)  # who drives it, from the moment it left
    status: Mapped[str] = mapped_column(String(20), default="PLANNED")
    co2_kg: Mapped[float | None] = mapped_column(Float)
    for_day: Mapped[date | None] = mapped_column(Date)
    leave_within_h: Mapped[float | None] = mapped_column(Float)  # slack before a lead time or shelf life is missed
    departed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
