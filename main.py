"""GreenLogistics API: plans farm-to-customer deliveries and compares distribution options."""

import os
import tempfile
from dataclasses import asdict
from typing import Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from engine import OPTIONS, SCENARIOS, compare, load_dataset, plan, scenario_by_id
from engine.data import DataError
from engine.routing import solver_name
from engine import geo
from engine.hubs import candidate_hubs
from db import models
from db.session import database_url, make_engine, make_sessionmaker, migrate
from db import store
from db import auth
from db import lifecycle

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WORKBOOK_PATH = os.getenv(
    "GREENLOGISTICS_DATASET",
    os.path.join(BASE_DIR, "Dataset_Preliminary_Presentation_v10 (1).xlsx"),
)
SAMPLE_DIR = os.path.join(BASE_DIR, "data", "sample")
ALLOWED_ORIGINS = os.getenv(
    "GREENLOGISTICS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")

app = FastAPI(title="GreenLogistics API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in ALLOWED_ORIGINS if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024

DATA = None
DATA_ERROR = None
Session = None


def reload_data():
    """Rebuild the planner's dataset from the database after any change."""
    global DATA, DATA_ERROR
    with Session() as session:
        DATA = store.load_from_db(session)
    geo.prefetch(geo.dataset_points(DATA))  # road distances from OSRM when GREENLOGISTICS_OSRM_URL is set
    DATA_ERROR = None


def start():
    """Create or upgrade the database, fill it on first run, and load the planning data."""
    global Session, DATA_ERROR
    try:
        migrate()
        Session = make_sessionmaker(make_engine())
        with Session() as session:
            if store.is_empty(session):
                workbook = WORKBOOK_PATH if os.path.exists(WORKBOOK_PATH) else None
                data = load_dataset(workbook, SAMPLE_DIR)
                store.import_dataset(session, data, os.path.basename(workbook) if workbook else "sample data")
            if os.getenv("GREENLOGISTICS_DEMO_USERS", "1") != "0" and auth.ensure_demo_users(session):
                print("Added demo accounts (password 'greenlogistics'). Set GREENLOGISTICS_DEMO_USERS=0 before going live.")
        reload_data()
        print(f"GreenLogistics API ready, using {DATA.source} data from the database.")
    except Exception as e:  # keep the API up so /api/status can explain what went wrong
        DATA_ERROR = f"{type(e).__name__}: {e}"
        print(f"GreenLogistics API could not load data: {DATA_ERROR}")


start()


def require_data():
    if DATA is None:
        raise HTTPException(
            status_code=503,
            detail=f"Planning data could not be loaded ({DATA_ERROR}). Check the dataset path and restart the API.",
        )
    return DATA


PLANNERS = ("dispatcher", "farm_manager", "hub_operator")


def current_user(authorization: Optional[str] = Header(None)):
    """The signed-in user, from an 'Authorization: Bearer <token>' header."""
    if Session is None:
        raise HTTPException(status_code=503, detail=f"The database isn't available ({DATA_ERROR}).")
    token = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else None
    if not token:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    with Session() as session:
        user = auth.user_for_token(session, token)
    if user is None:
        raise HTTPException(status_code=401, detail="Your session has ended. Sign in again.")
    return user


def allow(*roles):
    def check(user=Depends(current_user)):
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Your account can't do this. Ask a dispatcher for access.")
        return user
    return check


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)


@app.post("/api/auth/login")
def login(body: Login):
    if Session is None:
        raise HTTPException(status_code=503, detail=f"The database isn't available ({DATA_ERROR}).")
    with Session() as session:
        result = auth.sign_in(session, body.email, body.password)
    if result is None:
        raise HTTPException(status_code=401, detail="That email and password don't match an account.")
    token, user = result
    return {"token": token, "user": auth.public(user)}


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(None)):
    if Session is not None and authorization and authorization.lower().startswith("bearer "):
        with Session() as session:
            auth.sign_out(session, authorization[7:].strip())
    return {"message": "Signed out."}


@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return auth.public(user)


class NewUser(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    name: str = Field(min_length=1, max_length=120)
    role: str
    password: str = Field(min_length=8, max_length=200)
    farm_id: Optional[str] = None
    hub_id: Optional[str] = None
    customer_id: Optional[str] = None


@app.get("/api/users")
def list_users(user=Depends(allow("dispatcher"))):
    with Session() as session:
        return [auth.public(u) for u in session.query(models.User).order_by(models.User.id)]


@app.post("/api/users")
def add_user(body: NewUser, user=Depends(allow("dispatcher"))):
    with Session() as session:
        try:
            created = auth.create_user(session, **body.model_dump())
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        return auth.public(created)


class UserUpdate(BaseModel):
    active: bool


@app.patch("/api/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, user=Depends(allow("dispatcher"))):
    if user_id == user.id and not body.active:
        raise HTTPException(status_code=422, detail="You can't turn off your own account.")
    with Session() as session:
        target = session.get(models.User, user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="No such account.")
        target.active = body.active
        if not body.active:
            session.query(models.AuthToken).filter(models.AuthToken.user_id == user_id).delete()
        session.commit()
        return auth.public(target)


def get_scenario(scenario: str, **overrides):
    try:
        base = scenario_by_id(scenario)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown scenario {scenario}.") from None
    for key in ("demand_mult", "time_mult", "yield_shock", "fuel_price_rm", "deliveries_per_week"):
        value = overrides.get(key)
        if value is not None and value <= 0:
            raise HTTPException(status_code=422, detail=f"{key} must be greater than 0.")
    return base.with_overrides(**overrides)


@app.get("/api/status")
def get_status():
    lines = len(DATA.demand_lines()) if DATA is not None else 0
    return {
        "ready": DATA is not None,
        "source": DATA.source if DATA is not None else None,
        "database": database_url().split(":", 1)[0].split("+", 1)[0],
        "error": DATA_ERROR,
        "order_lines": lines,
        "distances": geo.distance_source(),
        "solver": solver_name(),
    }


@app.get("/api/scenarios")
def get_scenarios():
    return {"scenarios": [asdict(s) for s in SCENARIOS], "options": OPTIONS}


@app.get("/api/catalog")
def get_catalog(user=Depends(current_user)):
    data = require_data()
    region = data.region_col
    return {
        "products": data.products.to_dict(orient="records"),
        "customers": data.customers[["customer_id", "lat", "lon", region]]
        .rename(columns={region: "state"}).to_dict(orient="records"),
        "regions": sorted(str(r) for r in data.customers[region].dropna().unique()),
        "farms": data.farms.to_dict(orient="records"),
        "vehicles": data.vehicles.to_dict(orient="records"),
        "hubs": [asdict(h) for h in candidate_hubs(data)],
    }


@app.get("/api/plan")
def get_plan(
    user=Depends(allow(*PLANNERS)),
    option: str = "B",
    scenario: str = "S0",
    demand_mult: Optional[float] = None,
    time_mult: Optional[float] = None,
    fuel_price_rm: Optional[float] = None,
    yield_shock: Optional[float] = None,
    deliveries_per_week: Optional[int] = Query(None, ge=1, le=14),
    hubs: Optional[str] = None,
):
    """hubs: for Option C, a comma-separated list of hub ids to open; leave out to let the planner choose,
    or pass an empty string to open none."""
    data = require_data()
    sc = get_scenario(scenario, demand_mult=demand_mult, time_mult=time_mult, fuel_price_rm=fuel_price_rm,
                      yield_shock=yield_shock, deliveries_per_week=deliveries_per_week)
    try:
        return plan(data, option, sc, hub_ids=hubs.split(",") if hubs is not None else None)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown option {option}. Use one of {', '.join(OPTIONS)}.") from None


@app.get("/api/compare")
def get_compare(
    user=Depends(allow(*PLANNERS)),
    scenario: str = "S0",
    demand_mult: Optional[float] = None,
    time_mult: Optional[float] = None,
    fuel_price_rm: Optional[float] = None,
    yield_shock: Optional[float] = None,
    deliveries_per_week: Optional[int] = Query(None, ge=1, le=14),
):
    data = require_data()
    sc = get_scenario(scenario, demand_mult=demand_mult, time_mult=time_mult, fuel_price_rm=fuel_price_rm,
                      yield_shock=yield_shock, deliveries_per_week=deliveries_per_week)
    return compare(data, sc)


SWEEPS = {
    "deliveries_per_week": [1, 2, 3, 4, 5, 6, 7],
    "demand_mult": [0.6, 0.8, 1.0, 1.2, 1.4, 1.6],
    "fuel_price_rm": [1.5, 2.05, 2.5, 3.0, 3.5, 4.0],
    "time_mult": [0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0],
}
_sweep_cache: dict = {}


@app.get("/api/sweep")
def get_sweep(param: str = "deliveries_per_week", scenario: str = "S0", user=Depends(allow(*PLANNERS))):
    """Cost, CO2 and trips for every option as one setting moves across its range."""
    data = require_data()
    if param not in SWEEPS:
        raise HTTPException(status_code=404, detail=f"Can't sweep {param}. Use one of {', '.join(SWEEPS)}.")
    key = (id(data), param, scenario.upper())
    if key not in _sweep_cache:
        points = []
        for v in SWEEPS[param]:
            c = compare(data, get_scenario(scenario, **{param: v}))
            points.append({
                "value": v,
                "options": {o: {k: s[k] for k in ("cost_rm", "co2_kg", "trucks", "km", "unserved_boxes", "on_time_pct")}
                            for o, s in c["options"].items()},
                "hubs_opened": c["hubs_opened"],
            })
        if len(_sweep_cache) > 64:
            _sweep_cache.clear()
        _sweep_cache[key] = {"param": param, "scenario": scenario.upper(), "points": points}
    return _sweep_cache[key]


@app.get("/api/compare/all")
def get_compare_all(user=Depends(allow(*PLANNERS))):
    data = require_data()
    return {"results": [compare(data, s) for s in SCENARIOS]}


@app.get("/api/orders")
def get_orders(user=Depends(current_user)):
    """Buyers see their own orders; everyone else sees all of them."""
    require_data()
    with Session() as session:
        q = session.query(models.Order, models.Customer.state).join(models.Customer)
        if user.role == "buyer":
            q = q.filter(models.Order.customer_id == user.customer_id)
        rows = q.order_by(models.Order.id).all()
        return [{
            "id": o.id, "customer_id": o.customer_id, "state": state, "sku_id": o.sku_id, "boxes": o.boxes,
            "cold_storage_requested": int(o.cold_storage_requested), "max_lead_time_h": o.max_lead_time_h,
            "status": o.status, "source": o.source, "created_at": o.created_at.isoformat(),
        } for o, state in rows]


class NewOrder(BaseModel):
    customer_id: str = Field(min_length=1, max_length=40)
    sku_id: str = Field(min_length=1, max_length=40)
    boxes: int = Field(gt=0, le=100000)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    state: str = Field(default="", max_length=60)
    cold: bool = False
    max_lead_time_h: float = Field(default=48, gt=0, le=720)


@app.post("/api/orders/new")
def create_new_order(order: NewOrder, user=Depends(allow("dispatcher", "buyer"))):
    require_data()
    with Session() as session:
        if user.role == "buyer":
            # A buyer orders for their own shop, at its saved location
            own = session.get(models.Customer, user.customer_id or "")
            if own is None:
                raise HTTPException(status_code=422, detail="Your account isn't linked to a customer yet. Ask a dispatcher.")
            order = order.model_copy(update={"customer_id": own.customer_id, "lat": own.lat, "lon": own.lon, "state": own.state or ""})
        try:
            saved = store.add_order(session, **order.model_dump())
        except DataError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
    reload_data()
    out = {"message": "Order saved. Plans now include it.", "id": saved.id}
    if user.role == "dispatcher":
        out["order_lines"] = len(DATA.demand_lines())
    return out


class StatusChange(BaseModel):
    status: str


@app.patch("/api/orders/{order_id}")
def change_order(order_id: int, body: StatusChange, user=Depends(allow("dispatcher", "buyer"))):
    """Confirm, cancel or reopen an order. Buyers can only cancel their own pending orders."""
    require_data()
    with Session() as session:
        order = session.get(models.Order, order_id)
        if order is None or (user.role == "buyer" and order.customer_id != user.customer_id):
            raise HTTPException(status_code=404, detail="No such order.")
        if user.role == "buyer" and not (order.status == "PENDING" and body.status == "CANCELLED"):
            raise HTTPException(status_code=403, detail="You can cancel an order until it's confirmed. After that, ask the dispatcher.")
        try:
            lifecycle.change_status(session, order, body.status.upper())
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        status = order.status
    reload_data()
    return {"id": order_id, "status": status}


@app.post("/api/orders/confirm-pending")
def confirm_pending(user=Depends(allow("dispatcher"))):
    require_data()
    with Session() as session:
        n = lifecycle.confirm_pending(session)
    return {"message": f"Confirmed {n} orders.", "confirmed": n}


class TruckIn(BaseModel):
    truck_id: str = Field(min_length=1, max_length=40)
    vehicle_type_id: str
    base: Optional[str] = None
    driver_id: Optional[int] = None


class TruckUpdate(BaseModel):
    status: Optional[str] = None
    driver_id: Optional[int] = None
    base: Optional[str] = None


def truck_dict(t):
    return {"truck_id": t.truck_id, "vehicle_type_id": t.vehicle_type_id, "base": t.base, "driver_id": t.driver_id, "status": t.status}


@app.get("/api/trucks")
def list_trucks(user=Depends(allow(*PLANNERS))):
    with Session() as session:
        return [truck_dict(t) for t in session.query(models.Truck).order_by(models.Truck.truck_id)]


def _check_driver(session, driver_id):
    if driver_id is None:
        return
    d = session.get(models.User, driver_id)
    if d is None or d.role != "driver":
        raise HTTPException(status_code=422, detail="Pick a driver account for the truck.")


@app.post("/api/trucks")
def add_truck(body: TruckIn, user=Depends(allow("dispatcher"))):
    with Session() as session:
        plate = body.truck_id.strip().upper()
        if session.get(models.Truck, plate):
            raise HTTPException(status_code=422, detail=f"Truck {plate} is already registered.")
        if session.get(models.VehicleType, body.vehicle_type_id) is None:
            raise HTTPException(status_code=422, detail=f"Unknown vehicle type {body.vehicle_type_id}.")
        _check_driver(session, body.driver_id)
        t = models.Truck(truck_id=plate, vehicle_type_id=body.vehicle_type_id, base=body.base, driver_id=body.driver_id)
        session.add(t)
        session.commit()
        return truck_dict(t)


@app.patch("/api/trucks/{truck_id}")
def update_truck(truck_id: str, body: TruckUpdate, user=Depends(allow("dispatcher"))):
    with Session() as session:
        t = session.get(models.Truck, truck_id.upper())
        if t is None:
            raise HTTPException(status_code=404, detail="No such truck.")
        changes = body.model_dump(exclude_unset=True)
        if "status" in changes and changes["status"] not in models.TRUCK_STATUSES:
            raise HTTPException(status_code=422, detail=f"Status must be one of {', '.join(models.TRUCK_STATUSES)}.")
        if "driver_id" in changes:
            _check_driver(session, changes["driver_id"])
        for k, v in changes.items():
            setattr(t, k, v)
        session.commit()
        return truck_dict(t)


class DispatchIn(BaseModel):
    option: str = "B"
    scenario: str = "S0"


@app.post("/api/dispatch")
def create_dispatch(body: DispatchIn, user=Depends(allow("dispatcher"))):
    """Route every confirmed order now, assign trucks, and mark the orders planned (or unserved)."""
    require_data()
    if body.option.upper() not in OPTIONS:
        raise HTTPException(status_code=404, detail=f"Unknown option {body.option}.")
    get_scenario(body.scenario)
    with Session() as session:
        try:
            dp = lifecycle.create_dispatch(session, body.option.upper(), body.scenario, user.id)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        plan_id = dp.id
    reload_data()
    return get_dispatch(plan_id, user)


@app.get("/api/dispatch/latest")
def latest_dispatch(user=Depends(allow(*PLANNERS))):
    with Session() as session:
        dp = session.query(models.DispatchPlan).order_by(models.DispatchPlan.id.desc()).first()
    if dp is None:
        return None
    return get_dispatch(dp.id, user)


@app.get("/api/dispatch/{plan_id}")
def get_dispatch(plan_id: int, user=Depends(allow(*PLANNERS))):
    with Session() as session:
        dp = session.get(models.DispatchPlan, plan_id)
        if dp is None:
            raise HTTPException(status_code=404, detail="No such dispatch plan.")
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        runs = session.query(models.DispatchRun).filter(models.DispatchRun.plan_id == plan_id).order_by(models.DispatchRun.id).all()
        names = lifecycle.place_names(session)
        return {"id": dp.id, "option": dp.option, "summary": dp.summary, "created_at": dp.created_at.isoformat(),
                "runs": [lifecycle.run_dict(r, trucks, names) for r in runs]}


@app.get("/api/runs/mine")
def my_runs(user=Depends(allow("driver"))):
    """Open runs on trucks this driver is assigned to."""
    with Session() as session:
        mine = {t.truck_id: t for t in session.query(models.Truck).filter(models.Truck.driver_id == user.id)}
        if not mine:
            return []
        runs = (session.query(models.DispatchRun).filter(models.DispatchRun.truck_id.in_(mine))
                .order_by(models.DispatchRun.id.desc()).limit(50).all())
        names = lifecycle.place_names(session)
        return [lifecycle.run_dict(r, mine, names) for r in runs]


@app.patch("/api/runs/{run_id}")
def change_run(run_id: int, body: StatusChange, user=Depends(allow("dispatcher", "driver"))):
    with Session() as session:
        run = _driver_run(session, run_id, user)
        try:
            lifecycle.change_run_status(session, run, body.status.upper())
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        out = lifecycle.run_dict(run, trucks, lifecycle.place_names(session))
    reload_data()
    return out


def _driver_run(session, run_id: int, user):
    run = session.get(models.DispatchRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="No such run.")
    if user.role == "driver":
        truck = session.get(models.Truck, run.truck_id) if run.truck_id else None
        if truck is None or truck.driver_id != user.id:
            raise HTTPException(status_code=404, detail="No such run.")
    return run


@app.post("/api/runs/{run_id}/stops/{index}/delivered")
def deliver_stop(run_id: int, index: int, user=Depends(allow("dispatcher", "driver"))):
    """Mark one stop handed over. The run completes itself after its last stop."""
    with Session() as session:
        run = _driver_run(session, run_id, user)
        try:
            lifecycle.deliver_stop(session, run, index)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        out = lifecycle.run_dict(run, trucks, lifecycle.place_names(session))
    reload_data()
    return out


@app.post("/api/import")
async def import_workbook(file: UploadFile = File(...), user=Depends(allow("dispatcher"))):
    """Replace the planning data with an uploaded competition workbook (.xlsx). Orders typed into the app are kept."""
    if Session is None:
        raise HTTPException(status_code=503, detail=f"The database isn't available ({DATA_ERROR}).")
    name = os.path.basename(file.filename or "workbook.xlsx")
    if not name.lower().endswith(".xlsx"):
        raise HTTPException(status_code=422, detail="Upload the workbook as an .xlsx file.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The workbook is over 20 MB.")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "upload.xlsx")
        with open(path, "wb") as f:
            f.write(content)
        try:
            data = load_dataset(path, SAMPLE_DIR)
        except DataError as e:
            raise HTTPException(status_code=422, detail=f"This workbook can't be used: {e}") from None
        except Exception as e:  # not a readable workbook at all
            raise HTTPException(status_code=422, detail=f"This file couldn't be read as a workbook ({type(e).__name__}).") from None
    with Session() as session:
        counts = store.import_dataset(session, data, name)
    reload_data()
    return {"message": f"Imported {name}.", "counts": counts}


@app.post("/api/import/sample")
def import_sample(user=Depends(allow("dispatcher"))):
    """Go back to the made-up sample data."""
    if Session is None:
        raise HTTPException(status_code=503, detail=f"The database isn't available ({DATA_ERROR}).")
    with Session() as session:
        counts = store.import_dataset(session, load_dataset(None, SAMPLE_DIR), "sample data")
    reload_data()
    return {"message": "Sample data loaded.", "counts": counts}


@app.get("/api/imports")
def get_imports(user=Depends(current_user)):
    if Session is None:
        return []
    with Session() as session:
        return store.import_history(session)
