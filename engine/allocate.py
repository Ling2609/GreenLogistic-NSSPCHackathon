"""Allocate each order line to farms that grow the product, nearest farm first,
within each farm's capacity (reduced at a shocked location). Everything here is for one
delivery day: the week's demand and supply divided by the scenario's deliveries per week."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .data import Dataset
from .geo import road_km
from .scenarios import Scenario


@dataclass
class Allocation:
    customer_id: str
    sku_id: str
    farm_id: str
    boxes: int
    cold: bool
    max_lead_time_h: float
    shelf_life_h: float
    spoil_rate: float
    region: str
    cust_lat: float
    cust_lon: float
    farm_lat: float
    farm_lon: float
    km: float  # farm to customer, one way


@dataclass
class Unserved:
    customer_id: str
    sku_id: str
    boxes: int
    reason: str


def farm_capacity(data: Dataset, scenario: Scenario) -> dict:
    farms = data.farms.set_index("farm_id")
    cap = {}
    for row in data.farm_products.itertuples(index=False):
        if row.farm_id not in farms.index:
            continue
        c = float(row.daily_capacity_boxes) / max(1, scenario.deliveries_per_week)
        if scenario.shock_location and farms.at[row.farm_id, "location_id"] == scenario.shock_location.upper():
            c *= scenario.yield_shock
        cap[(row.farm_id, row.sku_id)] = cap.get((row.farm_id, row.sku_id), 0.0) + c
    return {k: math.floor(v) for k, v in cap.items()}


def allocate(data: Dataset, scenario: Scenario) -> tuple[list[Allocation], list[Unserved]]:
    lines = data.demand_lines()
    products = data.products.set_index("sku_id")
    farms = data.farms.set_index("farm_id")
    capacity = farm_capacity(data, scenario)
    growers: dict[str, list[str]] = {}
    for (farm_id, sku_id) in capacity:
        growers.setdefault(sku_id, []).append(farm_id)
    region_col = data.region_col

    # Combine duplicate lines (same customer and product) before allocating
    lines = lines.groupby(["customer_id", "sku_id"], as_index=False).agg(
        boxes=("weekly_demand_mean_boxes", "sum"), lat=("lat", "first"), lon=("lon", "first"),
        region=(region_col, "first"), cold_req=("cold_storage_requested", "max"), lead=("max_lead_time_h", "min"))

    allocations, unserved = [], []
    for line in lines.sort_values(["customer_id", "sku_id"]).itertuples(index=False):
        need = int(math.ceil(float(line.boxes) * scenario.demand_mult / max(1, scenario.deliveries_per_week)))
        if need <= 0:
            continue
        if line.sku_id not in products.index:
            unserved.append(Unserved(line.customer_id, line.sku_id, need, "Product not in the Products sheet"))
            continue
        prod = products.loc[line.sku_id]
        cold = bool(int(prod["cold_required"])) or bool(int(line.cold_req))
        shelf = float(prod["shelf_life_cold_h"] if cold else prod["shelf_life_ambient_h"])
        options = sorted(growers.get(line.sku_id, []),
                         key=lambda f: road_km(farms.at[f, "lat"], farms.at[f, "lon"], line.lat, line.lon))
        for farm_id in options:
            if need <= 0:
                break
            take = min(need, capacity[(farm_id, line.sku_id)])
            if take <= 0:
                continue
            capacity[(farm_id, line.sku_id)] -= take
            need -= take
            flat, flon = float(farms.at[farm_id, "lat"]), float(farms.at[farm_id, "lon"])
            allocations.append(Allocation(
                customer_id=line.customer_id, sku_id=line.sku_id, farm_id=farm_id, boxes=int(take), cold=cold,
                max_lead_time_h=float(line.lead), shelf_life_h=shelf, spoil_rate=float(prod["spoilage_rate_per_h_after_limit"]),
                region=str(line.region), cust_lat=float(line.lat), cust_lon=float(line.lon), farm_lat=flat, farm_lon=flon,
                km=road_km(flat, flon, line.lat, line.lon)))
        if need > 0:
            reason = "No farm grows this product" if not options else "Not enough supply"
            unserved.append(Unserved(line.customer_id, line.sku_id, int(need), reason))
    return allocations, unserved
