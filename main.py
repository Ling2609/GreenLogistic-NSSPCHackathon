"""GreenLogistics API: plans farm-to-customer deliveries and compares distribution options."""

import os
from dataclasses import asdict
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from engine import OPTIONS, SCENARIOS, compare, load_dataset, plan, scenario_by_id
from engine.data import DataError
from engine.hubs import candidate_hubs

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

DATA = None
DATA_ERROR = None
try:
    DATA = load_dataset(WORKBOOK_PATH if os.path.exists(WORKBOOK_PATH) else None, SAMPLE_DIR)
    print(f"GreenLogistics API ready, using {DATA.source} data.")
except (DataError, OSError, ValueError, KeyError) as e:
    DATA_ERROR = f"{type(e).__name__}: {e}"
    print(f"GreenLogistics API could not load data: {DATA_ERROR}")


def require_data():
    if DATA is None:
        raise HTTPException(
            status_code=503,
            detail=f"Planning data could not be loaded ({DATA_ERROR}). Check the dataset path and restart the API.",
        )
    return DATA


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
        "error": DATA_ERROR,
        "order_lines": lines,
    }


@app.get("/api/scenarios")
def get_scenarios():
    return {"scenarios": [asdict(s) for s in SCENARIOS], "options": OPTIONS}


@app.get("/api/catalog")
def get_catalog():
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


@app.get("/api/compare/all")
def get_compare_all():
    data = require_data()
    return {"results": [compare(data, s) for s in SCENARIOS]}


@app.get("/api/orders")
def get_orders():
    data = require_data()
    lines = data.demand_lines()
    region = data.region_col
    cols = ["customer_id", "sku_id", "weekly_demand_mean_boxes", "cold_storage_requested", "max_lead_time_h", region]
    out = lines[cols].rename(columns={region: "state", "weekly_demand_mean_boxes": "boxes"})
    return out.to_dict(orient="records")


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
def create_new_order(order: NewOrder):
    data = require_data()
    try:
        data.add_order(**order.model_dump())
    except DataError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return {"message": "Order added. Plans now include it.", "order_lines": len(data.demand_lines())}
