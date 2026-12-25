"""GreenLogistics API: plans farm-to-customer deliveries and compares distribution options."""

import os
import secrets
import sys
import tempfile
import threading
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Annotated, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel as PydanticModel
from pydantic import ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy.exc import DataError as BadValue
from sqlalchemy.exc import IntegrityError

from engine import OPTIONS, SCENARIOS, compare, load_dataset, plan, scenario_by_id
from engine.data import DataError
from engine.routing import solver_name
from engine import geo
from engine.hubs import candidate_hubs
from db import models
from db.session import changing, database_url, make_engine, make_sessionmaker, migrate
from db import store
from db import auth
from db import lifecycle
from db import reports
from db import masterdata
from db import backup, billing, repeats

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


class BaseModel(PydanticModel):
    """What people send: spaces around it don't count, so a name of only spaces is empty, and NaN isn't a number."""
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)


Password = Annotated[str, StringConstraints(strip_whitespace=False)]


def _what_is_wrong(e: dict) -> str:
    field = next((str(x) for x in reversed(e["loc"]) if isinstance(x, str) and x not in ("body", "query", "path")), "")
    return f"Check the {field.replace('_', ' ')}: {e['msg'][:1].lower()}{e['msg'][1:]}." if field else f"{e['msg']}."


@app.exception_handler(RequestValidationError)
async def _bad_request(_request: Request, e: RequestValidationError):
    """One sentence instead of a list, because the pages show it as it is."""
    text = _what_is_wrong(e.errors()[0]).encode("utf-8", "replace").decode()
    return JSONResponse({"detail": text}, status_code=422)


async def _bad_value(_request: Request, _e: Exception):
    return JSONResponse({"detail": "One of these values can't be saved. Check them and try again."}, status_code=422)


for _error in (BadValue, OverflowError, UnicodeEncodeError):  # a number or a character the database can't hold
    app.add_exception_handler(_error, _bad_value)


@app.exception_handler(IntegrityError)
async def _just_changed(_request: Request, _e: IntegrityError):
    return JSONResponse({"detail": "Someone else changed this at the same moment. Refresh the page and try again."}, status_code=409)


MAX_UPLOAD_BYTES = 20 * 1024 * 1024

DATA = None
DATA_ERROR = None
Session = None


DATA_VERSION = 0  # goes up on every reload, so cached plans for older data are never reused
# Database changes and loads are counted. A load records the change count it started from, so a
# change made while a load is running is never lost, and a request arriving mid-load waits for it
# instead of reading the old dataset (a boolean flag cleared at the start of a load allowed both).
_db_changes = 0
_loaded_changes = 0
_changes_lock = threading.Lock()
_reload_lock = threading.Lock()
_snapshot = [(None, 0)]


def _load_data():
    global DATA, DATA_ERROR, DATA_VERSION, _loaded_changes
    seen = _db_changes
    with Session() as session:
        fresh = store.load_from_db(session)
    geo.prefetch(geo.dataset_points(fresh))  # road distances from OSRM when GREENLOGISTICS_OSRM_URL is set
    DATA_VERSION += 1
    DATA = fresh
    _snapshot[0] = (fresh, DATA_VERSION)  # one assignment, so readers never see a mismatched pair
    DATA_ERROR = None
    _loaded_changes = seen


def _stale():
    return _loaded_changes != _db_changes


def reload_data():
    """Call after any change to the database. The planner's dataset is rebuilt the next time someone
    needs it, so a burst of new orders costs one rebuild, not one each."""
    global _db_changes
    with _changes_lock:
        _db_changes += 1


# Shown in the server log while there is no dispatcher, so only whoever runs the server can claim the first account
SETUP_CODE = secrets.token_hex(4).upper()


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
            if os.getenv("GREENLOGISTICS_DEMO_USERS", "1") == "0":
                if n := auth.turn_off_demo_users(session):
                    print(f"Turned off {n} demo accounts.")
                if not auth.has_dispatcher(session):
                    print(f"No dispatcher account yet. Open the dashboard and create one with this setup code: {SETUP_CODE}", flush=True)
            elif auth.ensure_demo_users(session):
                print("Added demo accounts (password 'greenlogistics'). Set GREENLOGISTICS_DEMO_USERS=0 before going live.")
        _load_data()
        print(f"GreenLogistics API ready, using {DATA.source} data from the database.")
    except Exception as e:  # keep the API up so /api/status can explain what went wrong
        DATA_ERROR = f"{type(e).__name__}: {e}"
        print(f"GreenLogistics API could not load data: {DATA_ERROR}")


start()


def require_data():
    if _stale() and Session is not None:
        with _reload_lock:
            if _stale():
                _load_data()
    if DATA is None:
        raise HTTPException(
            status_code=503,
            detail=f"Planning data could not be loaded ({DATA_ERROR}). Check the dataset path and restart the API.",
        )
    return DATA


def data_and_version():
    """The current dataset and its version, read together, for caching results computed from it."""
    require_data()
    return _snapshot[0]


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
    password: Password = Field(min_length=1, max_length=200)


# Slow down password guessing: after LOGIN_MAX_FAILS wrong passwords for one email within
# LOGIN_WINDOW_S seconds, that email can't sign in until the window has passed.
LOGIN_MAX_FAILS = int(os.getenv("GREENLOGISTICS_LOGIN_MAX_FAILS", "8"))
LOGIN_WINDOW_S = 15 * 60
_failed_logins: dict = {}


@app.post("/api/auth/login")
def login(body: Login):
    import time
    if Session is None:
        raise HTTPException(status_code=503, detail=f"The database isn't available ({DATA_ERROR}).")
    key, now = body.email.strip().lower(), time.monotonic()
    recent = [t for t in _failed_logins.get(key, []) if now - t < LOGIN_WINDOW_S]
    if len(recent) >= LOGIN_MAX_FAILS:
        wait = int(LOGIN_WINDOW_S - (now - recent[0])) // 60 + 1
        raise HTTPException(status_code=429, detail=f"Too many wrong passwords for this email. Try again in {wait} minutes, or ask a dispatcher to reset it.")
    with Session() as session:
        result = auth.sign_in(session, body.email, body.password)
    if result is None:
        _failed_logins[key] = recent + [now]
        if len(_failed_logins) > 10000:
            _failed_logins.clear()
        raise HTTPException(status_code=401, detail="That email and password don't match an account.")
    _failed_logins.pop(key, None)
    token, user = result
    return {"token": token, "user": auth.public(user)}


class FirstAccount(BaseModel):
    code: str = Field(max_length=40)
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    password: Password = Field(min_length=8, max_length=200)


_setup_lock = threading.Lock()


@app.post("/api/auth/setup")
def set_up(body: FirstAccount):
    """Create the first dispatcher. Works only while there is none, and only with the code from the server log."""
    if Session is None:
        raise HTTPException(status_code=503, detail=f"The database isn't available ({DATA_ERROR}).")
    with _setup_lock, Session() as session:
        if auth.has_dispatcher(session):
            raise HTTPException(status_code=403, detail="This GreenLogistics is already set up. Sign in instead.")
        fails = _failed_logins.setdefault("setup", [])
        if len(fails) >= 20:
            raise HTTPException(status_code=429, detail="Too many wrong codes. Restart the server to get a new one.")
        if not secrets.compare_digest(body.code.strip().upper().encode(), SETUP_CODE.encode()):
            fails.append(0)
            raise HTTPException(status_code=403, detail="That isn't the setup code. Look for it in the server log.")
        try:
            auth.create_user(session, email=body.email, name=body.name, role="dispatcher", password=body.password)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        token, user = auth.sign_in(session, body.email, body.password)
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
    role: str = Field(max_length=20)
    password: Password = Field(min_length=8, max_length=200)
    farm_id: Optional[str] = None
    hub_id: Optional[str] = None
    customer_id: Optional[str] = None


@app.get("/api/users")
def list_users(user=Depends(allow("dispatcher"))):
    with Session() as session:
        return [auth.public(u) for u in session.query(models.User).order_by(models.User.id)]


@app.post("/api/users")
def add_user(body: NewUser, user=Depends(allow("dispatcher"))):
    with changing(Session) as session:
        try:
            created = auth.create_user(session, **body.model_dump())
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        return auth.public(created)


class UserUpdate(BaseModel):
    active: Optional[bool] = None
    password: Optional[Password] = Field(default=None, min_length=8, max_length=200)
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    role: Optional[str] = Field(default=None, max_length=20)
    farm_id: Optional[str] = None
    hub_id: Optional[str] = None
    customer_id: Optional[str] = None


@app.patch("/api/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, user=Depends(allow("dispatcher"))):
    """Turn an account on or off, correct its name, role or link, or set a new password for someone who forgot theirs."""
    if user_id == user.id and (body.active is False or body.role not in (None, user.role)):
        raise HTTPException(status_code=422, detail="You can't turn off your own account or change its role.")
    with changing(Session) as session:
        target = session.get(models.User, user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="No such account.")
        if body.active is not None:
            target.active = body.active
        if body.password:
            target.password_hash = auth.hash_password(body.password)
            _failed_logins.pop(target.email, None)
        if body.name:
            target.name = body.name
        sent = body.model_dump(include={"farm_id", "hub_id", "customer_id"}, exclude_unset=True)
        if body.role or sent:
            old = {k: getattr(target, k) for k in ("farm_id", "hub_id", "customer_id")}
            try:
                auth.link(session, target, body.role or target.role, **{**old, **sent})
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e)) from None
        if body.active is False or body.password:
            # Signed-in sessions end, so the old password (or a turned-off account) stops working everywhere
            session.query(models.AuthToken).filter(models.AuthToken.user_id == user_id).delete()
        session.commit()
        return auth.public(target)


class PasswordChange(BaseModel):
    current_password: Password = Field(min_length=1, max_length=200)
    new_password: Password = Field(min_length=8, max_length=200)


@app.post("/api/auth/password")
def change_password(body: PasswordChange, user=Depends(current_user)):
    with Session() as session:
        me_ = session.get(models.User, user.id)
        if not auth.verify_password(body.current_password, me_.password_hash):
            raise HTTPException(status_code=422, detail="Your current password isn't right.")
        me_.password_hash = auth.hash_password(body.new_password)
        session.commit()
    return {"message": "Password changed."}


def get_scenario(scenario: str, **overrides):
    try:
        base = scenario_by_id(scenario)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown scenario {scenario}.") from None
    for key in ("demand_mult", "time_mult", "yield_shock", "fuel_price_rm", "deliveries_per_week"):
        value = overrides.get(key)
        if value is not None and not 0 < value <= 1000:  # NaN fails this too
            raise HTTPException(status_code=422, detail=f"{key} must be greater than 0 and at most 1000.")
    return _todays(base).with_overrides(**overrides)


def _todays(sc):
    """A preset scenario at today's diesel price, naming the farms a supply shock hits instead of a location code."""
    if DATA is None:
        return sc
    name = None
    if sc.shock_location:
        hit = DATA.farms[DATA.farms["location_id"] == sc.shock_location]
        if len(hit):
            first = hit["farm_name"].fillna(hit["farm_id"]).iloc[0]
            name = f"Supply shock at {first}" + (f" and {len(hit) - 1} more" if len(hit) > 1 else "")
    return sc.with_overrides(fuel_price_rm=DATA.fuel_price_rm, name=name)


def _presets() -> list:
    """The preset scenarios that mean something for the loaded farms."""
    here = set(DATA.farms["location_id"]) if DATA is not None else set()
    return [_todays(s) for s in SCENARIOS if DATA is None or not s.shock_location or s.shock_location in here]


def _needs_setup() -> bool:
    if Session is None or os.getenv("GREENLOGISTICS_DEMO_USERS", "1") != "0":
        return False
    with Session() as session:
        return not auth.has_dispatcher(session)


def _demo_accounts_on() -> bool:
    if Session is None or os.getenv("GREENLOGISTICS_DEMO_USERS", "1") == "0":
        return False
    with Session() as session:
        return session.query(models.User).filter(models.User.email.like("%@demo.local"), models.User.active.is_(True)).count() > 0


@app.get("/api/health")
def health():
    """For the host's health check. It never touches the database, so a free database can sleep."""
    if Session is None:
        raise HTTPException(status_code=503, detail="The database isn't available.")
    return {"ok": True}


@app.get("/api/status")
def get_status():
    if DATA is not None:
        require_data()
    lines = len(DATA.demand_lines()) if DATA is not None else 0
    return {
        "ready": DATA is not None,
        "source": DATA.source if DATA is not None else None,
        "database": database_url().split(":", 1)[0].split("+", 1)[0],
        "error": DATA_ERROR,
        "order_lines": lines,
        "distances": geo.distance_source(),
        "solver": solver_name(),
        "demo_accounts": _demo_accounts_on(),
        "needs_setup": _needs_setup(),
    }


@app.get("/api/scenarios")
def get_scenarios():
    if DATA is not None:
        require_data()
    return {"scenarios": [asdict(s) for s in _presets()], "options": OPTIONS}


def _records(df) -> list[dict]:
    return [{k: None if v != v else v for k, v in row.items()} for row in df.to_dict(orient="records")]


@app.get("/api/catalog")
def get_catalog(user=Depends(current_user)):
    """What forms and lists choose from. Shops see the products and their own address, not each other's."""
    data = require_data()
    region = data.region_col
    planner = user.role in PLANNERS
    customers = data.customers if planner else data.customers[data.customers["customer_id"] == (user.customer_id or "")]
    return {
        "products": [{k: None if v != v else v for k, v in p.items() if k != "price_rm" or user.role in ("dispatcher", "buyer")}
                     for p in data.products.to_dict(orient="records")],
        "customers": [{**c, "customer_name": c.get("customer_name") or c["customer_id"]} for c in
                      customers.reindex(columns=["customer_id", "customer_name", "lat", "lon", region])
                      .rename(columns={region: "state"}).astype(object).where(lambda df: df.notna(), None)
                      .to_dict(orient="records")],
        "regions": sorted(str(r) for r in customers[region].dropna().unique()),
        "farms": _records(data.farms) if planner else [],
        "vehicles": _records(data.vehicles) if planner else [],
        "hubs": [asdict(h) for h in candidate_hubs(data)] if planner else [],
    }


# Plans depend only on the loaded data and the settings, and the data object is replaced after every
# change, so results can be reused until then. One lock per key: a burst of identical requests
# computes once instead of many times over.
_plan_cache: dict = {}
_plan_locks: dict = {}
_plan_guard = threading.Lock()


# Planning is heavy work in one Python process. Plans take turns, and the interpreter switches threads ten times as
# often as usual, so taking an order stays quick while someone compares scenarios.
_planning = threading.Lock()
sys.setswitchinterval(0.0005)


def _cached(key, compute):
    if (found := _plan_cache.get(key)) is not None:
        return found
    with _plan_guard:
        lock = _plan_locks.setdefault(key, threading.Lock())
    with lock:
        if (found := _plan_cache.get(key)) is None:
            with _planning:
                found = compute()
            if len(_plan_cache) > 128:
                _plan_cache.clear()
                _plan_locks.clear()
            _plan_cache[key] = found
    return found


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
    data, version = data_and_version()
    sc = get_scenario(scenario, demand_mult=demand_mult, time_mult=time_mult, fuel_price_rm=fuel_price_rm,
                      yield_shock=yield_shock, deliveries_per_week=deliveries_per_week)
    key = ("plan", version, option.upper(), repr(sc), hubs)
    try:
        return _cached(key, lambda: plan(data, option, sc, hub_ids=hubs.split(",") if hubs is not None else None))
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
    data, version = data_and_version()
    sc = get_scenario(scenario, demand_mult=demand_mult, time_mult=time_mult, fuel_price_rm=fuel_price_rm,
                      yield_shock=yield_shock, deliveries_per_week=deliveries_per_week)
    return _compare(data, version, sc)


def _compare(data, version, sc):
    return _cached(("compare", version, repr(sc)), lambda: compare(data, sc))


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
    data, version = data_and_version()
    if param not in SWEEPS:
        raise HTTPException(status_code=404, detail=f"Can't sweep {param}. Use one of {', '.join(SWEEPS)}.")
    key = (version, param, scenario.upper())
    if key not in _sweep_cache:
        points = []
        for v in SWEEPS[param]:
            c = _compare(data, version, get_scenario(scenario, **{param: v}))
            points.append({
                "value": v,
                "options": {o: {k: s[k] for k in ("cost_rm", "co2_kg", "trucks", "km", "unserved_boxes", "on_time_pct")}
                            for o, s in c["options"].items()},
                "hubs_opened": c["hubs_opened"], "hub_names": c["hub_names"],
            })
        if len(_sweep_cache) > 64:
            _sweep_cache.clear()
        _sweep_cache[key] = {"param": param, "scenario": scenario.upper(), "points": points}
    return _sweep_cache[key]


@app.get("/api/compare/all")
def get_compare_all(user=Depends(allow(*PLANNERS))):
    data, version = data_and_version()
    return {"results": [_compare(data, version, s) for s in _presets()]}


_repeats_lock = threading.Lock()
_repeats_done = None  # the day repeat orders were last filled in


def add_repeat_orders():
    """Fill in the next days' repeat orders, once a day and after a repeat order changes."""
    global _repeats_done
    today = models.today()
    if _repeats_done == today or Session is None:
        return
    with _repeats_lock:
        if _repeats_done == today:
            return
        with Session() as session:
            added = repeats.add_due(session, today)
        _repeats_done = today
    if added:
        reload_data()


def _repeats_changed():
    global _repeats_done
    with _repeats_lock:  # after a fill that is running now, which may not have seen the change
        _repeats_done = None
    add_repeat_orders()


@app.get("/api/orders")
def get_orders(user=Depends(current_user)):
    """Buyers see their own orders; everyone else sees all of them."""
    add_repeat_orders()
    require_data()
    with Session() as session:
        q = (session.query(models.Order, models.Customer.state, models.Customer.customer_name, models.Product.sku_name)
             .join(models.Customer).join(models.Product, models.Product.sku_id == models.Order.sku_id))
        if user.role == "buyer":
            q = q.filter(models.Order.customer_id == user.customer_id)
        rows = q.order_by(models.Order.id).all()
        where = lifecycle.tracking(session, [row[0] for row in rows])
        return [{
            "id": o.id, "customer_id": o.customer_id, "customer_name": cname or o.customer_id, "state": state,
            "sku_id": o.sku_id, "sku_name": sname or o.sku_id, "boxes": o.boxes,
            "cold_storage_requested": int(o.cold_storage_requested), "max_lead_time_h": o.max_lead_time_h,
            "status": o.status, "source": o.source, "created_at": o.created_at.isoformat(),
            "note": o.note, "split_from": o.split_from, "delivered_at": models.aware(o.delivered_at).isoformat() if o.delivered_at else None,
            **({"price_rm": o.price_rm} if user.role in ("dispatcher", "buyer") else {}),
            "tracking": where.get(o.id), "deliver_on": o.deliver_on.isoformat() if o.deliver_on else None,
        } for o, state, cname, sname in rows]


class NewOrder(BaseModel):
    customer_id: str = Field(min_length=1, max_length=40)
    sku_id: str = Field(min_length=1, max_length=40)
    boxes: int = Field(gt=0, le=100000)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)  # only needed for a customer the system doesn't know yet
    lon: Optional[float] = Field(default=None, ge=-180, le=180)
    state: str = Field(default="", max_length=60)
    cold: bool = False
    max_lead_time_h: float = Field(default=48, gt=0, le=720)
    deliver_on: Optional[date] = None  # leave out for the next plan
    request_id: Optional[str] = Field(default=None, max_length=40)  # the same on a retry, so an order isn't added twice
    expected_price_rm: Optional[float] = None  # the price the person saw


def _sent_before(session, model, request_id: Optional[str], customer_id: str):
    """The order a form already added, when its answer got lost and the person tries again."""
    if not request_id:
        return None
    return session.query(model).filter(model.request_id == request_id, model.customer_id == customer_id).first()


def _check_price(session, sent: PydanticModel, sku_id: str):
    if "expected_price_rm" not in sent.model_fields_set:
        return
    product = session.get(models.Product, sku_id.upper())
    if product is not None and product.price_rm != sent.expected_price_rm:
        now = "no price" if product.price_rm is None else f"RM {product.price_rm:.2f} a box"
        raise HTTPException(status_code=409, detail=f"The price of {product.sku_name or sku_id} just changed: it's now {now}. Check it and send the order again.")


def _check_day(day: Optional[date]):
    if day and not 0 <= (day - models.today()).days <= 365:
        raise HTTPException(status_code=422, detail="Pick a delivery day from today up to a year ahead.")


@app.post("/api/orders/new")
def create_new_order(order: NewOrder, user=Depends(allow("dispatcher", "buyer"))):
    require_data()
    _check_day(order.deliver_on)
    with changing(Session) as session:
        if user.role == "buyer":
            # A buyer orders for their own shop, at its saved location
            own = session.get(models.Customer, user.customer_id or "")
            if own is None:
                raise HTTPException(status_code=422, detail="Your account isn't linked to a customer yet. Ask a dispatcher.")
            order = order.model_copy(update={"customer_id": own.customer_id, "lat": own.lat, "lon": own.lon, "state": own.state or ""})
        known = session.get(models.Customer, order.customer_id.strip().upper())
        if known is not None:
            order = order.model_copy(update={"lat": known.lat, "lon": known.lon, "state": known.state or ""})
        elif order.lat is None or order.lon is None:
            raise HTTPException(status_code=422, detail=f"{order.customer_id} isn't a customer yet. Add them on the Customers page first.")
        try:
            saved = _sent_before(session, models.Order, order.request_id, order.customer_id.upper())
            if saved is None:
                _check_price(session, order, order.sku_id)
                saved = store.add_order(session, **order.model_dump(exclude={"expected_price_rm"}))
        except DataError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
    reload_data()
    out = {"message": "Order saved. Plans now include it.", "id": saved.id}
    if user.role == "dispatcher":
        out["order_lines"] = len(require_data().demand_lines())
    return out


class RepeatIn(BaseModel):
    customer_id: str = Field(default="", max_length=40)  # buyers always order for their own shop
    sku_id: str = Field(min_length=1, max_length=40)
    boxes: int = Field(gt=0, le=100000)
    cold: bool = False
    max_lead_time_h: float = Field(default=48, gt=0, le=720)
    weekdays: list[int] = Field(min_length=1, max_length=7)  # 0 is Monday
    request_id: Optional[str] = Field(default=None, max_length=40)
    expected_price_rm: Optional[float] = None


class RepeatEdit(BaseModel):
    boxes: Optional[int] = Field(default=None, gt=0, le=100000)
    weekdays: Optional[list[int]] = Field(default=None, min_length=1, max_length=7)
    active: Optional[bool] = None


def _weekdays(days: list[int]) -> list[int]:
    if any(not 0 <= d <= 6 for d in days):
        raise HTTPException(status_code=422, detail="Pick weekdays from Monday (0) to Sunday (6).")
    return sorted(set(days))


def _check_days_free(session, customer_id: str, product, days: list[int], but: Optional[int] = None):
    if taken := repeats.same_days(session, customer_id, product.sku_id, days, but):
        names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        raise HTTPException(status_code=422, detail=f"{product.sku_name or product.sku_id} already repeats on {', '.join(names[d] for d in taken)}. "
                            "Change that repeat order instead.")


def _own_repeat(session, repeat_id: int, user):
    row = session.get(models.RepeatOrder, repeat_id)
    if row is None or (user.role == "buyer" and row.customer_id != user.customer_id):
        raise HTTPException(status_code=404, detail="No such repeat order.")
    return row


@app.get("/api/repeat-orders")
def list_repeats(user=Depends(allow("dispatcher", "buyer"))):
    with Session() as session:
        q = session.query(models.RepeatOrder)
        if user.role == "buyer":
            q = q.filter(models.RepeatOrder.customer_id == user.customer_id)
        names = lifecycle.place_names(session)
        return [repeats.as_dict(r, names) for r in q.order_by(models.RepeatOrder.id)]


@app.post("/api/repeat-orders")
def add_repeat(body: RepeatIn, user=Depends(allow("dispatcher", "buyer"))):
    """The same order every week on chosen weekdays. It joins the order list two days ahead, waiting to be confirmed."""
    days = _weekdays(body.weekdays)
    with changing(Session) as session:
        customer = session.get(models.Customer, (user.customer_id or "") if user.role == "buyer" else body.customer_id.strip().upper())
        product = session.get(models.Product, body.sku_id.strip().upper())
        if customer is None:
            raise HTTPException(status_code=422, detail="Your account isn't linked to a customer yet. Ask a dispatcher."
                                if user.role == "buyer" else "Choose a customer from the list.")
        if product is None:
            raise HTTPException(status_code=422, detail="Choose a product from the list.")
        if sent := _sent_before(session, models.RepeatOrder, body.request_id, customer.customer_id):
            return {**repeats.as_dict(sent, lifecycle.place_names(session)), "added_for": repeats.next_days(session, sent)}
        _check_days_free(session, customer.customer_id, product, days)
        _check_price(session, body, product.sku_id)
        row = models.RepeatOrder(customer_id=customer.customer_id, request_id=body.request_id, sku_id=product.sku_id, boxes=body.boxes, weekdays=days,
                                 cold=body.cold or bool(product.cold_required), max_lead_time_h=body.max_lead_time_h)
        session.add(row)
        session.commit()
        out = repeats.as_dict(row, lifecycle.place_names(session))
    _repeats_changed()
    with Session() as session:
        out["added_for"] = repeats.next_days(session, row)
    return out


@app.patch("/api/repeat-orders/{repeat_id}")
def edit_repeat(repeat_id: int, body: RepeatEdit, user=Depends(allow("dispatcher", "buyer"))):
    """Change the boxes or days, pause or restart. Orders already on the list stay as they are."""
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    if "weekdays" in changes:
        changes["weekdays"] = _weekdays(changes["weekdays"])
    with changing(Session) as session:
        row = _own_repeat(session, repeat_id, user)
        if "weekdays" in changes:
            _check_days_free(session, row.customer_id, session.get(models.Product, row.sku_id), changes["weekdays"], row.id)
        repeats.change(session, row, changes)
        out = repeats.as_dict(row, lifecycle.place_names(session))
    _repeats_changed()
    return out


@app.delete("/api/repeat-orders/{repeat_id}")
def delete_repeat(repeat_id: int, user=Depends(allow("dispatcher", "buyer"))):
    with changing(Session) as session:
        session.delete(_own_repeat(session, repeat_id, user))
        session.commit()
    return {"message": "Repeat order removed. Orders already on the list stay; cancel them there if you don't want them."}


class StatusChange(BaseModel):
    status: str
    keys: Optional[list[str]] = Field(default=None, max_length=500)  # the stops the phone shows, to spot a changed run
    at: Optional[datetime] = None  # when it happened, if a phone without signal reports it later


class OrderEdit(BaseModel):
    boxes: Optional[int] = Field(default=None, gt=0, le=100000)
    cold: Optional[bool] = None
    max_lead_time_h: Optional[float] = Field(default=None, gt=0, le=720)
    deliver_on: Optional[date] = None  # send null for the next plan


@app.patch("/api/orders/{order_id}/details")
def edit_order(order_id: int, body: OrderEdit, user=Depends(allow("dispatcher", "buyer"))):
    """Change the boxes, day, lead time or cold chain. Buyers can until the order is confirmed; dispatchers until it's on a truck."""
    changes = body.model_dump(exclude_unset=True)
    changes = {k: v for k, v in changes.items() if v is not None or k == "deliver_on"}
    if "cold" in changes:
        changes["cold_storage_requested"] = changes.pop("cold")
    with changing(Session) as session:
        order = session.get(models.Order, order_id)
        if order is None or (user.role == "buyer" and order.customer_id != user.customer_id):
            raise HTTPException(status_code=404, detail="No such order.")
        if user.role == "buyer" and order.status != "PENDING":
            raise HTTPException(status_code=403, detail="You can change an order until it's confirmed. After that, ask the dispatcher.")
        if changes.get("deliver_on") != order.deliver_on:  # an overdue order may keep its old day
            _check_day(changes.get("deliver_on"))
        try:
            lifecycle.edit_order(session, order, changes)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
    reload_data()
    return {"id": order_id, "message": "Order changed."}


@app.patch("/api/orders/{order_id}")
def change_order(order_id: int, body: StatusChange, user=Depends(allow("dispatcher", "buyer"))):
    """Confirm, cancel or reopen an order. Buyers can only cancel their own pending orders."""
    require_data()
    with changing(Session) as session:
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
    add_repeat_orders()
    require_data()
    with changing(Session) as session:
        n = lifecycle.confirm_pending(session)
    return {"message": f"Confirmed {n} orders.", "confirmed": n}


class TruckIn(BaseModel):
    truck_id: str = Field(min_length=1, max_length=40)
    vehicle_type_id: str
    base: Optional[str] = Field(default=None, max_length=40)
    driver_id: Optional[int] = None


class TruckUpdate(BaseModel):
    status: Optional[str] = None
    driver_id: Optional[int] = None
    base: Optional[str] = Field(default=None, max_length=40)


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
    with changing(Session) as session:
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


@app.patch("/api/trucks/{truck_id:path}")
def update_truck(truck_id: str, body: TruckUpdate, user=Depends(allow("dispatcher"))):
    with changing(Session) as session:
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


@app.delete("/api/trucks/{truck_id:path}")
def delete_truck(truck_id: str, user=Depends(allow("dispatcher"))):
    """Take a truck off the list for good. One that has driven stays, because finished runs name it."""
    with changing(Session) as session:
        t = session.get(models.Truck, truck_id.upper())
        if t is None:
            raise HTTPException(status_code=404, detail="No such truck.")
        if session.query(models.DispatchRun).filter(models.DispatchRun.truck_id == t.truck_id).first():
            raise HTTPException(status_code=422, detail=f"Truck {t.truck_id} is on a run or has driven one, so it stays on the list. Set it to Off duty to stop using it.")
        session.delete(t)
        session.commit()
    return {"message": f"Truck {t.truck_id} removed."}


class DispatchIn(BaseModel):
    option: str = "B"
    scenario: str = "S0"
    day: Optional[date] = None  # the day the trucks leave; today when left out


@app.post("/api/dispatch")
def create_dispatch(body: DispatchIn, user=Depends(allow("dispatcher"))):
    """Route every confirmed order now, assign trucks, and mark the orders planned (or unserved)."""
    require_data()
    if body.option.upper() not in OPTIONS:
        raise HTTPException(status_code=404, detail=f"Unknown option {body.option}.")
    if get_scenario(body.scenario).demand_mult != 1:
        raise HTTPException(status_code=422, detail="A real plan carries the boxes people ordered, so it can't use a scenario that changes demand.")
    with changing(Session) as session:
        try:
            dp = lifecycle.create_dispatch(session, body.option.upper(), body.scenario, user.id, body.day)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        plan_id = dp.id
    reload_data()
    return get_dispatch(plan_id, user)


@app.get("/api/dispatch/preview")
def preview_dispatch(scenario: str = "S0", day: Optional[date] = None, user=Depends(allow("dispatcher"))):
    """What each option would cost for the confirmed orders due on a day, so the dispatcher can pick."""
    require_data()
    day = day or models.today()
    with Session() as session:
        later = session.query(models.Order).filter(models.Order.status == "CONFIRMED", models.Order.deliver_on > day).count()
        if not lifecycle.due(session, day):
            return {"orders": 0, "later": later, "options": {}, "cheapest": None}
        data = lifecycle.confirmed_dataset(session, day)
    c = compare(data, get_scenario(scenario, deliveries_per_week=1))
    keep = ("cost_rm", "trucks", "km", "co2_kg", "on_time_pct", "unserved_boxes", "hubs_open")
    return {"orders": len(data.demand), "later": later, "cheapest": c["cheapest"],
            "options": {o: {k: v.get(k) for k in keep} for o, v in c["options"].items()}}


@app.delete("/api/dispatch/{plan_id}")
def undo_dispatch(plan_id: int, user=Depends(allow("dispatcher"))):
    """Undo a plan before any of its trucks leaves. Its orders go back to confirmed."""
    with changing(Session) as session:
        try:
            n = lifecycle.undo_dispatch(session, _plan_or_404(session, plan_id))
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
    reload_data()
    return {"message": f"Plan {plan_id} is undone. {n} {'order is' if n == 1 else 'orders are'} confirmed and ready to plan again."}


@app.post("/api/dispatch/{plan_id}/send")
def send_dispatch(plan_id: int, user=Depends(allow("dispatcher"))):
    """Send out every run on a plan that can leave now, and say why the others can't."""
    with changing(Session) as session:
        sent, held = lifecycle.send_ready(session, _plan_or_404(session, plan_id))
    reload_data()
    return {"sent": sent, "held": held}


def _plan_or_404(session, plan_id: int):
    dp = session.get(models.DispatchPlan, plan_id)
    if dp is None:
        raise HTTPException(status_code=404, detail="No such dispatch plan.")
    return dp


@app.get("/api/runs/open")
def open_runs(user=Depends(allow(*PLANNERS))):
    """Runs not finished yet from any plan, newest plan first, so nothing drops off the board."""
    with Session() as session:
        names = lifecycle.place_names(session)
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        runs = (session.query(models.DispatchRun).filter(models.DispatchRun.status != "COMPLETED")
                .order_by(models.DispatchRun.plan_id.desc(), models.DispatchRun.id).all())
        return [lifecycle.run_dict(r, trucks, names) for r in runs]


@app.get("/api/dispatch/open")
def open_dispatches(user=Depends(allow(*PLANNERS))):
    """Every plan with trucks still to leave or on the road, the earliest day first, then today's finished ones. On a
    day without plans, the last one."""
    with Session() as session:
        plan, run = models.DispatchPlan, models.DispatchRun
        busy = {i for i, in session.query(run.plan_id).filter(run.status != "COMPLETED")}
        rows = session.query(plan.id, plan.for_day).filter(plan.id.in_(busy) | (plan.for_day == models.today())).all()
        ids = [i for i, _ in sorted(rows, key=lambda r: (r.id not in busy, r.for_day or date.min, r.id))]
        if not ids:
            ids = [i for i, in session.query(plan.id).order_by(plan.id.desc()).limit(1)]
    return [get_dispatch(i, user) for i in ids]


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
        dp = _plan_or_404(session, plan_id)
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        runs = session.query(models.DispatchRun).filter(models.DispatchRun.plan_id == plan_id).order_by(models.DispatchRun.id).all()
        names = lifecycle.place_names(session)
        # Cancelled orders and other trucks change what a plan costs after it was made
        cost = round(sum(r.cost_rm for r in runs) + dp.summary.get("hub_cost_rm", 0), 2)
        short = [{**s, "farm_name": names.get(s["farm_id"], s["farm_id"]), "sku_name": names.get(s["sku_id"], s["sku_id"])}
                 for s in lifecycle.short_supply(session, runs)]
        return {"id": dp.id, "option": dp.option, "summary": {**dp.summary, "cost_rm": cost}, "short_supply": short, "created_at": models.aware(dp.created_at).isoformat(),
                "for_day": dp.for_day.isoformat() if dp.for_day else None,
                "runs": [lifecycle.run_dict(r, trucks, names) for r in runs]}


@app.get("/api/runs/mine")
def my_runs(user=Depends(allow("driver"))):
    """Runs on trucks this driver is assigned to, and those they started themselves: the ones on the road first,
    then in leaving order, then the latest finished ones."""
    with Session() as session:
        mine = {t.truck_id: t for t in session.query(models.Truck).filter(models.Truck.driver_id == user.id)}
        run = models.DispatchRun
        q = session.query(run).filter(run.truck_id.in_(mine) | (run.driver_id == user.id))
        runs = (q.filter(run.status != "COMPLETED").order_by(run.status, run.for_day, run.id).all()
                + q.filter(run.status == "COMPLETED").order_by(run.finished_at.desc(), run.id.desc()).limit(30).all())
        names = lifecycle.place_names(session)
        return [lifecycle.run_dict(r, mine, names, _phones(session, user)) for r in runs]


@app.patch("/api/runs/{run_id}")
def change_run(run_id: int, body: StatusChange, user=Depends(allow("dispatcher", "driver", "hub_operator"))):
    """Send a run out or complete it. Hub operators check in trucks arriving at their hub and send out its deliveries."""
    with changing(Session) as session:
        run = _own_run(session, run_id, user)
        new = body.status.upper()
        if user.role == "hub_operator" and (run.leg == "linehaul") != (new == "COMPLETED"):
            raise HTTPException(status_code=403, detail="A hub checks in arriving trucks and sends out its own deliveries. The driver or dispatcher does the rest.")
        try:
            lifecycle.change_run_status(session, run, new, body.at, body.keys, user.id if user.role == "driver" else None)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        out = lifecycle.run_dict(run, trucks, lifecycle.place_names(session), _phones(session, user))
    reload_data()
    return out


class ShortArrival(BaseModel):
    missing: dict[str, int] = Field(min_length=1, max_length=200)  # product -> boxes that weren't on the truck
    reason: str = Field(min_length=1, max_length=120)


@app.post("/api/runs/{run_id}/missing")
def report_missing(run_id: int, body: ShortArrival, user=Depends(allow("dispatcher", "hub_operator"))):
    """A hub counted fewer boxes than the truck should have brought."""
    missing = {k: n for k, n in body.missing.items() if n}
    if not missing or min(missing.values()) < 0:
        raise HTTPException(status_code=422, detail="Fill in how many boxes are missing.")
    with changing(Session) as session:
        run = _own_run(session, run_id, user)
        try:
            lifecycle.short_arrival(session, run, missing, body.reason)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        out = lifecycle.run_dict(run, trucks, lifecycle.place_names(session), _phones(session, user))
    reload_data()
    return out


class TruckChoice(BaseModel):
    truck_id: Optional[str] = Field(default=None, max_length=40)


@app.put("/api/runs/{run_id}/truck")
def set_run_truck(run_id: int, body: TruckChoice, user=Depends(allow("dispatcher"))):
    """Put a planned run on another truck, or take it off its truck."""
    with changing(Session) as session:
        run = _own_run(session, run_id, user)
        try:
            lifecycle.assign_truck(session, run, body.truck_id)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        return lifecycle.run_dict(run, trucks, lifecycle.place_names(session), _phones(session, user))


def _phones(session, user) -> Optional[dict]:
    """Shops' phone numbers, only for the people who call them."""
    if user.role not in ("dispatcher", "driver"):
        return None
    return {c.customer_id: c.phone for c in session.query(models.Customer).filter(models.Customer.phone.is_not(None))}


def _own_run(session, run_id: int, user):
    run = session.get(models.DispatchRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="No such run.")
    if user.role == "driver":
        truck = session.get(models.Truck, run.truck_id) if run.truck_id else None
        # Whoever started a run can finish it, even when the truck gets another driver meanwhile
        if run.driver_id != user.id and (truck is None or truck.driver_id != user.id):
            raise HTTPException(status_code=404, detail="No such run.")
    if user.role == "hub_operator":
        at_hub = run.stops[-1]["customer_id"] if run.leg == "linehaul" else run.origin_id
        if not user.hub_id or at_hub != user.hub_id:
            raise HTTPException(status_code=404, detail="No such run.")
    return run


class Handover(BaseModel):
    received_by: Optional[str] = Field(default=None, max_length=120)
    returned: Optional[dict[str, int]] = Field(default=None, max_length=200)  # product -> boxes the shop sent back
    reason: Optional[str] = Field(default=None, max_length=200)  # why they came back
    at: Optional[datetime] = None  # when it happened, if the phone had no signal
    key: Optional[str] = Field(default=None, max_length=40)  # the stop the phone showed


class FailedStop(BaseModel):
    reason: str = Field(min_length=1, max_length=200)
    at: Optional[datetime] = None
    key: Optional[str] = Field(default=None, max_length=40)


def _finish_stop(run_id: int, index: int, user, **result):
    with changing(Session) as session:
        run = _own_run(session, run_id, user)
        try:
            lifecycle.finish_stop(session, run, index, **result)
        except lifecycle.LifecycleError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        out = lifecycle.run_dict(run, trucks, lifecycle.place_names(session), _phones(session, user))
    reload_data()
    return out


@app.post("/api/runs/{run_id}/stops/{index}/delivered")
def deliver_stop(run_id: int, index: int, body: Optional[Handover] = None, user=Depends(allow("dispatcher", "driver"))):
    """Mark one stop handed over, less any boxes the shop sent back. The run completes itself after its last stop."""
    name = (body.received_by or "").strip() if body else ""
    back = {k: n for k, n in ((body.returned if body else None) or {}).items() if n != 0}
    why = (body.reason or "").strip() if body else ""
    return _finish_stop(run_id, index, user, received_by=name or None, returned=back, why=why or None,
                        at=body.at if body else None, key=body.key if body else None)


@app.post("/api/runs/{run_id}/stops/{index}/failed")
def fail_stop(run_id: int, index: int, body: FailedStop, user=Depends(allow("dispatcher", "driver"))):
    """The boxes couldn't be handed over. Their orders show as not delivered, with the reason, and can be planned again."""
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Say why it couldn't be delivered.")
    return _finish_stop(run_id, index, user, reason=reason, at=body.at, key=body.key)


PHONE = r"^(\+?[0-9][0-9 ()-]{5,18})?$"  # or empty


class CustomerIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=120)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    state: str = Field(default="", max_length=60)
    customer_id: Optional[str] = Field(default=None, max_length=40)
    phone: str = Field(default="", max_length=20, pattern=PHONE)


class CustomerUpdate(BaseModel):
    customer_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lon: Optional[float] = Field(default=None, ge=-180, le=180)
    state: Optional[str] = Field(default=None, max_length=60)
    phone: Optional[str] = Field(default=None, max_length=20, pattern=PHONE)


def customer_dict(c, open_orders=0, phone=True):
    return {**({"phone": c.phone} if phone else {}), "customer_id": c.customer_id, "customer_name": c.customer_name or c.customer_id, "lat": c.lat, "lon": c.lon,
            "state": c.state, "open_orders": open_orders}


@app.get("/api/customers")
def list_customers(user=Depends(allow(*PLANNERS))):
    from sqlalchemy import func
    with Session() as session:
        open_ = dict(session.query(models.Order.customer_id, func.count()).filter(
            models.Order.status.in_(("PENDING", "CONFIRMED", "PLANNED", "DISPATCHED"))).group_by(models.Order.customer_id))
        return [customer_dict(c, open_.get(c.customer_id, 0), phone=user.role == "dispatcher")
                for c in session.query(models.Customer).order_by(models.Customer.customer_id)]


@app.post("/api/customers")
def add_customer(body: CustomerIn, user=Depends(allow("dispatcher"))):
    with changing(Session) as session:
        cid = (body.customer_id or "").strip().upper()
        if not cid:
            n = session.query(models.Customer).count() + 1
            while session.get(models.Customer, f"C{n:03d}"):
                n += 1
            cid = f"C{n:03d}"
        elif session.get(models.Customer, cid):
            raise HTTPException(status_code=422, detail=f"There's already a customer {cid}.")
        c = models.Customer(customer_id=cid, customer_name=body.customer_name.strip(), lat=body.lat, lon=body.lon,
                            state=masterdata.tidy_state(session, body.state), phone=body.phone.strip() or None)
        session.add(c)
        session.commit()
        out = customer_dict(c)
    reload_data()
    return out


@app.patch("/api/customers/{customer_id}")
def update_customer(customer_id: str, body: CustomerUpdate, user=Depends(allow("dispatcher"))):
    with changing(Session) as session:
        c = session.get(models.Customer, customer_id.upper())
        if c is None:
            raise HTTPException(status_code=404, detail="No such customer.")
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(c, k, v.strip() if isinstance(v, str) else v)
        c.phone = c.phone or None
        c.state = masterdata.tidy_state(session, c.state)
        session.commit()
        out = customer_dict(c)
    reload_data()
    return out


@app.delete("/api/customers/{customer_id}")
def delete_customer(customer_id: str, user=Depends(allow("dispatcher"))):
    return _delete_master("customers", customer_id)


def _own_site(user, farm_id: Optional[str], hub_id: Optional[str]):
    """Farm managers and hub operators see their own site; dispatchers pick one."""
    if user.role == "farm_manager":
        return "farm", user.farm_id
    if user.role == "hub_operator":
        return "hub", user.hub_id
    if farm_id:
        return "farm", farm_id
    if hub_id:
        return "hub", hub_id
    raise HTTPException(status_code=422, detail="Choose a farm or a hub.")


@app.get("/api/site/today")
def site_today(farm_id: Optional[str] = None, hub_id: Optional[str] = None,
               user=Depends(allow("dispatcher", "farm_manager", "hub_operator"))):
    """What a farm loads, or what a hub receives and sends out, on the latest plan, plus any other run not finished or finished in the last 12 hours."""
    kind, site = _own_site(user, farm_id, hub_id)
    if not site:
        raise HTTPException(status_code=422, detail="Your account isn't linked to a farm or hub yet. Ask a dispatcher.")
    with Session() as session:
        names = lifecycle.place_names(session)
        trucks = {t.truck_id: t for t in session.query(models.Truck)}
        dp = session.query(models.DispatchPlan).order_by(models.DispatchPlan.id.desc()).first()
        out = {"kind": kind, "id": site, "name": names.get(site, site), "plan": None, "loads": [], "inbound": [], "outbound": []}
        if dp is None:
            return out
        out["plan"] = {"id": dp.id, "option": dp.option, "created_at": models.aware(dp.created_at).isoformat()}
        # A newer plan must not hide trucks still to be loaded or received, nor one just checked in: a hub
        # counts the boxes after that, and may have to report some missing
        run, just_now = models.DispatchRun, models.utcnow() - timedelta(hours=12)
        runs = (session.query(models.DispatchRun)
                .filter((run.plan_id == dp.id) | (run.status != "COMPLETED") | (run.finished_at >= just_now))
                .order_by(models.DispatchRun.id).all())
        for r in runs:
            d = lifecycle.run_dict(r, trucks, names)
            if kind == "farm":
                for i, p in enumerate(d["pickups"]):
                    if p["farm_id"] == site:
                        out["loads"].append({**d, "load": p, "pickup_order": i + 1, "pickup_count": len(d["pickups"])})
            else:
                if r.leg == "linehaul" and r.stops and r.stops[-1]["customer_id"] == site:
                    out["inbound"].append(d)
                if r.origin_id == site:
                    out["outbound"].append(d)
        return out


@app.get("/api/farm/supply")
def farm_supply(farm_id: Optional[str] = None, user=Depends(allow("dispatcher", "farm_manager"))):
    kind, site = _own_site(user, farm_id, None)
    with Session() as session:
        names = lifecycle.place_names(session)
        rows = session.query(models.FarmProduct).filter(models.FarmProduct.farm_id == site).order_by(models.FarmProduct.sku_id).all()
        return {"farm_id": site, "name": names.get(site, site), "products": [
            {"sku_id": r.sku_id, "sku_name": names.get(r.sku_id, r.sku_id), "daily_capacity_boxes": r.daily_capacity_boxes}
            for r in rows]}


class SupplyChange(BaseModel):
    sku_id: str = Field(min_length=1, max_length=40)
    daily_capacity_boxes: int = Field(ge=0, le=1_000_000)
    farm_id: Optional[str] = None


@app.patch("/api/farm/supply")
def change_supply(body: SupplyChange, user=Depends(allow("dispatcher", "farm_manager"))):
    """A farm says how many boxes of a product it can send a day. 0 means none."""
    kind, site = _own_site(user, body.farm_id, None)
    with changing(Session) as session:
        if session.get(models.Farm, site) is None:
            raise HTTPException(status_code=404, detail="No such farm.")
        if session.get(models.Product, body.sku_id.upper()) is None:
            raise HTTPException(status_code=404, detail="No such product.")
        row = session.query(models.FarmProduct).filter_by(farm_id=site, sku_id=body.sku_id.upper()).first()
        if row is None:
            row = models.FarmProduct(farm_id=site, sku_id=body.sku_id.upper(), daily_capacity_boxes=body.daily_capacity_boxes)
            session.add(row)
        else:
            row.daily_capacity_boxes = body.daily_capacity_boxes
        session.commit()
        # Trucks are already coming for more than that: the farm and the dispatcher have to talk
        over = {d.isoformat(): n for d, n in lifecycle.promised(session, site, row.sku_id).items() if n > body.daily_capacity_boxes}
    reload_data()
    return {**farm_supply(site if user.role == "dispatcher" else None, user), "already_promised": over}


def _replace_data(session, data, name: str) -> dict:
    try:
        return store.import_dataset(session, data, name)
    except DataError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


class ClearAll(BaseModel):
    confirm: str = Field(max_length=20)


@app.post("/api/import/blank")
def import_blank(body: ClearAll, user=Depends(allow("dispatcher"))):
    """Remove all farms, products, customers, hubs, orders and finished plans, to enter your own. Trucks and vehicle
    types stay. This can't be undone, so the word CLEAR has to be sent along."""
    if body.confirm.strip().upper() != "CLEAR":
        raise HTTPException(status_code=422, detail="Nothing was removed. Type CLEAR to confirm.")
    with changing(Session) as session:
        try:
            store.clear_all(session)
        except DataError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
    reload_data()
    return {"message": "Everything is cleared. Add your farms and products on the Setup page next."}


class Settings(BaseModel):
    fuel_price_rm: Optional[float] = Field(default=None, gt=0, le=50)
    business_name: Optional[str] = Field(default=None, max_length=120)
    business_details: Optional[str] = Field(default=None, max_length=400)
    payment_details: Optional[str] = Field(default=None, max_length=400)


@app.get("/api/settings")
def get_settings(user=Depends(allow("dispatcher"))):
    with Session() as session:
        last = session.get(models.Setting, backup.LAST_KEY)
        real_use = session.query(models.DispatchRun).filter(models.DispatchRun.status == "COMPLETED").first() is not None
        old = last is None or models.utcnow() - datetime.fromisoformat(last.value) > timedelta(days=7)
        nightly = os.getenv("GREENLOGISTICS_BACKUPS", "") == "nightly"
        return {"fuel_price_rm": masterdata.fuel_price(session), **billing.business(session), "last_backup_at": last.value if last else None,
                "nightly_backups": nightly, "backup_due": old and real_use and not nightly}


@app.get("/api/backup")
def download_backup(user=Depends(allow("dispatcher"))):
    """Everything in one file: data, orders, plans and accounts. Keep it private."""
    with Session() as session:
        content = backup.save(session)
    name = f"greenlogistics-{datetime.now(models.MYT):%Y-%m-%d-%H%M}.backup"
    return Response(content, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@app.post("/api/restore")
async def restore_backup(file: UploadFile = File(...), confirm: str = Form(max_length=20), user=Depends(allow("dispatcher"))):
    """Replace everything with a backup, accounts included. Everyone is signed out."""
    global _repeats_done
    if confirm.strip().upper() != "RESTORE":
        raise HTTPException(status_code=422, detail="Nothing was changed. Type RESTORE to confirm.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The backup is over 20 MB.")

    def work():
        demo = os.getenv("GREENLOGISTICS_DEMO_USERS", "1") != "0"
        data = backup.read(content)
        with changing(Session) as session:
            backup.restore(session, data, demo_allowed=demo)
            if not demo:
                auth.turn_off_demo_users(session)
        return data
    try:
        data = await run_in_threadpool(work)
    except backup.BackupError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    _repeats_done = None
    reload_data()
    return {"message": f"Restored the backup made {models.aware(datetime.fromisoformat(data['made_at'])).astimezone(models.MYT):%d %b %Y, %H:%M}. Sign in again."}


@app.put("/api/settings")
def put_settings(body: Settings, user=Depends(allow("dispatcher"))):
    """The diesel price every plan uses, and what is printed on delivery notes and statements. Only what is sent changes."""
    with Session() as session:
        for k in billing.BUSINESS:
            if getattr(body, k) is not None:
                session.merge(models.Setting(key=k, value=getattr(body, k).strip()))
        session.commit()
        if body.fuel_price_rm is not None:
            masterdata.set_fuel_price(session, body.fuel_price_rm)
        out = {"fuel_price_rm": masterdata.fuel_price(session), **billing.business(session)}
    if body.fuel_price_rm is not None:
        reload_data()
    return out


def _save_master(kind: str, body: dict, row_id: Optional[str]):
    if kind not in masterdata.KINDS:
        raise HTTPException(status_code=404, detail="No such list.")
    with changing(Session) as session:
        try:
            row = masterdata.save_row(session, kind, body, row_id)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=_what_is_wrong(e.errors()[0])) from None
    if row is None:
        raise HTTPException(status_code=404, detail="No such entry.")
    reload_data()
    return row


@app.get("/api/setup/{kind}")
def list_master(kind: str, user=Depends(allow("dispatcher"))):
    """Farms, products, hubs or vehicle-types, as edited on the Setup page."""
    if kind not in masterdata.KINDS:
        raise HTTPException(status_code=404, detail="No such list.")
    with Session() as session:
        return masterdata.list_rows(session, kind)


@app.post("/api/setup/{kind}")
def add_master(kind: str, body: dict, user=Depends(allow("dispatcher"))):
    return _save_master(kind, body, None)


@app.put("/api/setup/{kind}/{row_id}")
def edit_master(kind: str, row_id: str, body: dict, user=Depends(allow("dispatcher"))):
    return _save_master(kind, body, row_id)


@app.delete("/api/setup/{kind}/{row_id}")
def delete_master(kind: str, row_id: str, user=Depends(allow("dispatcher"))):
    """Remove a farm, product or hub added by mistake. One with orders, runs or accounts stays."""
    return _delete_master(kind, row_id)


def _delete_master(kind: str, row_id: str):
    with changing(Session) as session:
        try:
            name = masterdata.delete_row(session, kind, row_id)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
    if name is None:
        raise HTTPException(status_code=404, detail="No such entry.")
    reload_data()
    return {"message": f"{name} removed."}


@app.get("/api/reports/results")
def report_results(weeks: Optional[int] = Query(None, ge=1, le=260), user=Depends(allow("dispatcher"))):
    """What finished plans delivered, what they cost, and what they saved against direct shipping. No weeks means all time."""
    with Session() as session:
        return reports.results(session, weeks)


@app.get("/api/reports/deliveries.csv")
def report_deliveries(weeks: Optional[int] = Query(None, ge=1, le=260), user=Depends(allow("dispatcher"))):
    with Session() as session:
        text = reports.deliveries_csv(session, weeks)
    # The byte order mark makes Excel read names with accents correctly
    return Response("\ufeff" + text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="greenlogistics-deliveries.csv"'})


MONTH = Query(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")  # such as 2026-12, in Malaysia


@app.get("/api/statements")
def list_statements(month: str = MONTH, user=Depends(allow("dispatcher"))):
    """What each customer received in a month, and what it comes to."""
    with Session() as session:
        return billing.statements(session, month)


@app.get("/api/statements.csv")
def download_statements(month: str = MONTH, user=Depends(allow("dispatcher"))):
    with Session() as session:
        text = billing.statements_csv(session, month)
    return Response("\ufeff" + text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="greenlogistics-{month}.csv"'})


@app.get("/api/statements/mine")
def my_statement(month: str = MONTH, user=Depends(allow("buyer"))):
    """A shop's own statement."""
    return _statement(user.customer_id or "", month)


@app.get("/api/statements/{customer_id}")
def get_statement(customer_id: str, month: str = MONTH, user=Depends(allow("dispatcher"))):
    return _statement(customer_id, month)


def _statement(customer_id: str, month: str) -> dict:
    with Session() as session:
        c = session.get(models.Customer, customer_id)
        if c is None:
            raise HTTPException(status_code=404, detail="No such customer.")
        return billing.statement(session, c, month)


class PriceChange(BaseModel):
    price_rm: float = Field(ge=0, le=100_000, allow_inf_nan=False)


@app.put("/api/orders/{order_id}/price")
def set_order_price(order_id: int, body: PriceChange, user=Depends(allow("dispatcher"))):
    """Agree another price for one order, or correct it on a statement."""
    with changing(Session) as session:
        o = session.get(models.Order, order_id)
        if o is None:
            raise HTTPException(status_code=404, detail="No such order.")
        o.price_rm = body.price_rm
        session.commit()
    return {"id": order_id, "price_rm": body.price_rm}


@app.get("/api/forecast")
def get_forecast(extra_pct: float = Query(0, ge=0, le=300), user=Depends(allow("dispatcher", "farm_manager"))):
    """Expected orders for the next 7 days. Farm managers see their own farm's share."""
    farm = None
    if user.role == "farm_manager":
        farm = user.farm_id
        if not farm:
            raise HTTPException(status_code=422, detail="Your account isn't linked to a farm yet. Ask a dispatcher.")
    with Session() as session:
        return reports.forecast(session, extra_pct=extra_pct, farm_id=farm)


def _skipped(counts: dict) -> str:
    n = counts.get("orders_skipped", 0)
    return f" {n} {'line' if n == 1 else 'lines'} in the Demand sheet named a customer or product the workbook doesn't have, so {'it was' if n == 1 else 'they were'} left out." if n else ""


def _import(name: str, content: bytes) -> dict:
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
    with changing(Session) as session:
        return _replace_data(session, data, name)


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
    counts = await run_in_threadpool(_import, name, content)
    reload_data()
    return {"message": f"Imported {name}.{_skipped(counts)}", "counts": counts}


@app.post("/api/import/sample")
def import_sample(user=Depends(allow("dispatcher"))):
    """Go back to the made-up sample data."""
    if Session is None:
        raise HTTPException(status_code=503, detail=f"The database isn't available ({DATA_ERROR}).")
    with changing(Session) as session:
        counts = _replace_data(session, load_dataset(None, SAMPLE_DIR), "sample data")
    reload_data()
    return {"message": "Sample data loaded.", "counts": counts}


@app.get("/api/imports")
def get_imports(user=Depends(allow("dispatcher"))):
    if Session is None:
        return []
    with Session() as session:
        return store.import_history(session)


# One service for everything: when GREENLOGISTICS_WEB names the built dashboard, serve it here too.
# With Docker Compose nginx does this instead (frontend/nginx.conf); keep the headers the same.
WEB_DIR = os.getenv("GREENLOGISTICS_WEB", "")
if WEB_DIR:
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    _WEB_ROOT = os.path.realpath(WEB_DIR)

    @app.get("/{path:path}", include_in_schema=False)
    def dashboard(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        file = os.path.realpath(os.path.join(_WEB_ROOT, path))
        inside = file.startswith(_WEB_ROOT + os.sep) and os.path.isfile(file)
        fixed = inside and path.startswith("assets/")  # these names change with their content
        return FileResponse(file if inside else os.path.join(_WEB_ROOT, "index.html"), headers={
            "Cache-Control": "public, max-age=31536000, immutable" if fixed else "no-cache",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
        })
