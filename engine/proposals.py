"""Proposal A (direct shipping) and Proposal B (regional milk runs) on one cost model."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict

from .allocate import Allocation, allocate
from .costs import trip_cost, spoiled_boxes
from .data import Dataset
from .geo import road_km
from .scenarios import Scenario

OPTIONS = {
    "A": "Direct shipping: each farm sends its own trucks to each customer.",
    "B": "Regional milk runs: one truck per farm, region and cold chain visits several customers.",
}


@dataclass
class Stop:
    customer_id: str
    lat: float
    lon: float
    boxes: int
    arrival_h: float
    lead_time_h: float
    on_time: bool
    lines: list = field(default_factory=list)  # [{sku_id, boxes, spoiled}]


@dataclass
class Run:
    option: str
    run_id: str
    farm_id: str
    region: str
    vehicle_type: str
    cold: bool
    boxes: int
    km: float
    hours: float
    fuel_l: float
    cost_rm: float
    co2_kg: float
    spoiled_boxes: float
    path: list
    stops: list

    @property
    def on_time(self) -> bool:
        return all(s.on_time for s in self.stops)


def _vehicle_for(data: Dataset, cold: bool, boxes: int) -> str:
    if cold:
        return "REEFER_TRK"
    return "LORRY_AMB" if boxes > int(data.vehicle("VAN_AMB")["capacity_boxes"]) else "VAN_AMB"


def _loads(data: Dataset, cold: bool, boxes: int) -> list[tuple[str, int]]:
    """Split a shipment into vehicle loads: reefers for cold, lorries then a van for ambient."""
    if cold:
        cap = int(data.vehicle("REEFER_TRK")["capacity_boxes"])
        return [("REEFER_TRK", min(cap, boxes - i * cap)) for i in range(math.ceil(boxes / cap))]
    van, lorry = int(data.vehicle("VAN_AMB")["capacity_boxes"]), int(data.vehicle("LORRY_AMB")["capacity_boxes"])
    out, left = [], boxes
    while left > 0:
        if left > van:
            take = min(lorry, left)
            out.append(("LORRY_AMB", take))
        else:
            take = left
            out.append(("VAN_AMB", take))
        left -= take
    return out


def _build_run(data: Dataset, sc: Scenario, option: str, run_id: str, farm: tuple, region: str, vtype: str,
               cold: bool, stops_in: list[dict]) -> Run:
    """stops_in: ordered [{customer_id, lat, lon, lines: [Allocation-like dicts with boxes]}]."""
    v = data.vehicle(vtype)
    path = [list(farm[1:])]
    stops, hours_total, km_total, spoiled_total = [], 0.0, 0.0, 0.0
    cur = farm[1:]
    for s in stops_in:
        leg = road_km(cur[0], cur[1], s["lat"], s["lon"])
        km_total += leg
        hours_total += leg / float(v["avg_speed_kmph"]) * sc.time_mult
        lead = min(l["max_lead_time_h"] for l in s["lines"])
        lines = []
        for l in s["lines"]:
            sp = spoiled_boxes(l["boxes"], hours_total, l["shelf_life_h"], l["spoil_rate"])
            spoiled_total += sp
            lines.append({"sku_id": l["sku_id"], "boxes": l["boxes"], "spoiled": round(sp, 2)})
        stops.append(Stop(s["customer_id"], s["lat"], s["lon"], sum(l["boxes"] for l in s["lines"]),
                          round(hours_total, 2), lead, hours_total <= lead, lines))
        path.append([s["lat"], s["lon"]])
        cur = (s["lat"], s["lon"])
    if sc.round_trip:
        km_total += road_km(cur[0], cur[1], farm[1], farm[2])
        path.append(list(farm[1:]))
    trip = trip_cost(v, km_total, fuel_price_rm=sc.fuel_price_rm, time_mult=sc.time_mult, co2_per_l=sc.co2_per_l)
    return Run(option=option, run_id=run_id, farm_id=farm[0], region=region, vehicle_type=vtype, cold=cold,
               boxes=sum(s.boxes for s in stops), km=round(km_total, 2), hours=round(trip.hours, 2),
               fuel_l=round(trip.fuel_l, 2), cost_rm=round(trip.cost_rm, 2), co2_kg=round(trip.co2_kg, 2),
               spoiled_boxes=round(spoiled_total, 2), path=path, stops=stops)


def _line(a: Allocation, boxes: int) -> dict:
    return {"sku_id": a.sku_id, "boxes": boxes, "max_lead_time_h": a.max_lead_time_h,
            "shelf_life_h": a.shelf_life_h, "spoil_rate": a.spoil_rate}


def plan_direct(data: Dataset, sc: Scenario, allocations: list[Allocation]) -> list[Run]:
    groups = defaultdict(list)
    for a in allocations:
        groups[(a.farm_id, a.customer_id, a.cold)].append(a)
    runs = []
    for (farm_id, cust, cold), allocs in sorted(groups.items()):
        a0 = allocs[0]
        # Fill each load line by line so every box keeps its product's shelf life
        queue = [[a, a.boxes] for a in allocs]
        for vtype, load in _loads(data, cold, sum(a.boxes for a in allocs)):
            lines, left = [], load
            while left > 0 and queue:
                take = min(left, queue[0][1])
                lines.append(_line(queue[0][0], take))
                queue[0][1] -= take
                left -= take
                if queue[0][1] == 0:
                    queue.pop(0)
            runs.append(_build_run(data, sc, "A", f"A{len(runs) + 1}", (farm_id, a0.farm_lat, a0.farm_lon), a0.region,
                                   vtype, cold, [{"customer_id": cust, "lat": a0.cust_lat, "lon": a0.cust_lon, "lines": lines}]))
    return runs


def plan_milkrun(data: Dataset, sc: Scenario, allocations: list[Allocation]) -> list[Run]:
    groups = defaultdict(list)
    for a in allocations:
        groups[(a.farm_id, a.region, a.cold)].append(a)
    runs = []
    for (farm_id, region, cold), allocs in sorted(groups.items()):
        a0 = allocs[0]
        vtype = _vehicle_for(data, cold, sum(a.boxes for a in allocs))
        cap = int(data.vehicle(vtype)["capacity_boxes"])
        # One pending stop per customer; a stop bigger than a truck is split into full loads first
        per_cust = defaultdict(list)
        for a in allocs:
            per_cust[a.customer_id].append(a)
        pending = []
        for cust, items in per_cust.items():
            queue = [[a, a.boxes] for a in items]
            while queue:
                lines, left = [], cap
                while left > 0 and queue:
                    take = min(left, queue[0][1])
                    lines.append(_line(queue[0][0], take))
                    queue[0][1] -= take
                    left -= take
                    if queue[0][1] == 0:
                        queue.pop(0)
                pending.append({"customer_id": cust, "lat": items[0].cust_lat, "lon": items[0].cust_lon, "lines": lines,
                                "boxes": sum(l["boxes"] for l in lines)})
        # Capacitated nearest neighbour: start a truck at the farm, add the nearest stop that still fits
        while pending:
            cur, load, stops = (a0.farm_lat, a0.farm_lon), 0, []
            while True:
                fits = [p for p in pending if load + p["boxes"] <= cap]
                if not fits:
                    break
                nxt = min(fits, key=lambda p: road_km(cur[0], cur[1], p["lat"], p["lon"]))
                pending.remove(nxt)
                stops.append(nxt)
                load += nxt["boxes"]
                cur = (nxt["lat"], nxt["lon"])
            runs.append(_build_run(data, sc, "B", f"B{len(runs) + 1}", (farm_id, a0.farm_lat, a0.farm_lon), region,
                                   vtype, cold, stops))
    return runs


def summarize(runs: list[Run], unserved: list) -> dict:
    stops = [s for r in runs for s in r.stops]
    boxes = sum(r.boxes for r in runs)
    cost = sum(r.cost_rm for r in runs)
    return {
        "trucks": len(runs),
        "trucks_by_type": dict(Counter(r.vehicle_type for r in runs)),
        "boxes": boxes,
        "km": round(sum(r.km for r in runs), 1),
        "fuel_l": round(sum(r.fuel_l for r in runs), 1),
        "cost_rm": round(cost, 2),
        "co2_kg": round(sum(r.co2_kg for r in runs), 1),
        "cost_per_box_rm": round(cost / boxes, 2) if boxes else 0.0,
        "spoiled_boxes": round(sum(r.spoiled_boxes for r in runs), 1),
        "on_time_pct": round(100 * sum(s.on_time for s in stops) / len(stops), 1) if stops else 100.0,
        "unserved_boxes": sum(u.boxes for u in unserved),
    }


def _run_dict(r: Run) -> dict:
    d = asdict(r)
    d["on_time"] = r.on_time
    return d


def plan(data: Dataset, option: str, scenario: Scenario) -> dict:
    option = option.upper()
    if option not in OPTIONS:
        raise KeyError(option)
    allocations, unserved = allocate(data, scenario)
    runs = plan_direct(data, scenario, allocations) if option == "A" else plan_milkrun(data, scenario, allocations)
    return {
        "option": option, "description": OPTIONS[option], "scenario": asdict(scenario),
        "summary": summarize(runs, unserved),
        "runs": [_run_dict(r) for r in runs],
        "unserved": [asdict(u) for u in unserved],
        "farms": data.farms[["farm_id", "lat", "lon"]].assign(
            farm_name=data.farms.get("farm_name", data.farms["farm_id"])).to_dict(orient="records"),
    }


def compare(data: Dataset, scenario: Scenario) -> dict:
    plans = {o: plan(data, o, scenario)["summary"] for o in OPTIONS}
    base = plans["A"]
    savings = {o: {k: round(base[k] - s[k], 2) for k in ("cost_rm", "co2_kg", "km", "trucks")} for o, s in plans.items()}
    best = min(plans, key=lambda o: plans[o]["cost_rm"])
    return {"scenario": asdict(scenario), "options": plans, "savings_vs_A": savings, "cheapest": best}
