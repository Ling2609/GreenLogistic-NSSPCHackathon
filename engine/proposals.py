"""Proposal A (direct shipping) and Proposal B (regional milk runs) on one cost model."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict

from .allocate import Allocation, allocate
from .costs import trip_cost, spoiled_boxes
from .data import Dataset
from .geo import road_km
from .routing import Fleet, build_tours
from .scenarios import Scenario

OPTIONS = {
    "A": "Direct shipping: each farm sends its own trucks to each customer.",
    "B": "Regional milk runs: one truck per farm, region and cold chain visits several customers.",
    "C": "Hubs: nearby farms pool their produce at a collection centre, or trucks unload at a hub near customers, and shared trucks deliver from there.",
}


@dataclass
class Stop:
    customer_id: str
    lat: float
    lon: float
    boxes: int
    arrival_h: float
    lead_time_h: float | None  # None for pickups and hub drop-offs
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
    leg: str = "direct"  # direct, linehaul (farm to hub) or lastmile (hub to customers)
    start_h: float = 0.0  # hours the goods had been travelling when this truck left (hub deliveries)
    pickups: list = field(default_factory=list)  # [{farm_id, lines: [{sku_id, boxes}]}]: what each farm loads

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
               cold: bool, stops_in: list[dict], *, start_h: float = 0.0, leg: str = "direct") -> Run:
    """farm is (id, lat, lon) of where the truck starts: a farm, or a hub for last-mile runs.
    stops_in: ordered [{customer_id, lat, lon, lines: [Allocation-like dicts with boxes]}].
    start_h: hours the goods have already been travelling when this truck leaves."""
    v = data.vehicle(vtype)
    path = [list(farm[1:])]
    stops, hours_total, km_total, spoiled_total = [], start_h, 0.0, 0.0
    cur = farm[1:]
    for s in stops_in:
        leg_km = road_km(cur[0], cur[1], s["lat"], s["lon"])
        km_total += leg_km
        hours_total += leg_km / float(v["avg_speed_kmph"]) * sc.time_mult
        lead = min((l.get("max_lead_time_h", math.inf) for l in s["lines"]), default=math.inf)
        lines = []
        for l in s["lines"]:
            sp = spoiled_boxes(l["boxes"], hours_total, l["shelf_life_h"], l["spoil_rate"])
            spoiled_total += sp
            lines.append({"sku_id": l["sku_id"], "boxes": l["boxes"], "spoiled": round(sp, 2)})
        if leg == "linehaul":
            spoiled_total = 0.0  # counted once, on the last-mile run that delivers the boxes
        stops.append(Stop(s["customer_id"], s["lat"], s["lon"], sum(l["boxes"] for l in s["lines"]),
                          round(hours_total, 2), None if math.isinf(lead) else lead, hours_total <= lead, lines))
        path.append([s["lat"], s["lon"]])
        cur = (s["lat"], s["lon"])
    if sc.round_trip:
        km_total += road_km(cur[0], cur[1], farm[1], farm[2])
        path.append(list(farm[1:]))
    trip = trip_cost(v, km_total, fuel_price_rm=sc.fuel_price_rm, time_mult=sc.time_mult, co2_per_l=sc.co2_per_l)
    loaded = Counter()
    for st in stops:
        for ln in st.lines:
            loaded[ln["sku_id"]] += ln["boxes"]
    # A truck that starts at a farm loads everything there; last-mile trucks load at the hub, not a farm
    pickups = [] if leg == "lastmile" else [{"farm_id": farm[0], "lines": [{"sku_id": k, "boxes": v} for k, v in sorted(loaded.items())]}]
    return Run(option=option, run_id=run_id, farm_id=farm[0], region=region, vehicle_type=vtype, cold=cold,
               boxes=sum(s.boxes for s in stops), km=round(km_total, 2), hours=round(trip.hours, 2),
               fuel_l=round(trip.fuel_l, 2), cost_rm=round(trip.cost_rm, 2), co2_kg=round(trip.co2_kg, 2),
               spoiled_boxes=round(spoiled_total, 2), path=path, stops=stops, leg=leg, start_h=start_h, pickups=pickups)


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


def _split_stops(allocs: list, cap: int) -> list[dict]:
    """One pending stop per customer; a stop bigger than a truck is split into full loads first."""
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
    return pending


def _milk_runs(data: Dataset, sc: Scenario, option: str, origin: tuple, region: str, cold: bool, allocs: list,
               runs: list, *, start_h: float = 0.0, leg: str = "direct") -> None:
    """Shared trucks from origin (id, lat, lon) to the customers in allocs. engine.routing picks which
    stops share a truck and their order (OR-Tools when installed, nearest neighbour otherwise)."""
    vtype = _vehicle_for(data, cold, sum(a.boxes for a in allocs))
    v = data.vehicle(vtype)
    fleet = Fleet(v, fuel_price_rm=sc.fuel_price_rm, time_mult=sc.time_mult, round_trip=sc.round_trip, start_h=start_h)
    for stops in build_tours((origin[1], origin[2]), _split_stops(allocs, fleet.cap), fleet):
        runs.append(_build_run(data, sc, option, f"{option}{len(runs) + 1}", origin, region, vtype, cold, stops,
                               start_h=start_h, leg=leg))


def plan_milkrun(data: Dataset, sc: Scenario, allocations: list[Allocation], option: str = "B",
                 runs: list | None = None) -> list[Run]:
    groups = defaultdict(list)
    for a in allocations:
        groups[(a.farm_id, a.region, a.cold)].append(a)
    runs = [] if runs is None else runs
    for (farm_id, region, cold), allocs in sorted(groups.items()):
        a0 = allocs[0]
        _milk_runs(data, sc, option, (farm_id, a0.farm_lat, a0.farm_lon), region, cold, allocs, runs)
    return runs


def summarize(runs: list[Run], unserved: list, deliveries_per_week: int = 1, hub_cost_rm: float = 0.0) -> dict:
    """Weekly totals: one delivery day's runs times the deliveries per week, plus weekly hub costs.
    'trucks' counts truck trips per week."""
    f = max(1, deliveries_per_week)
    delivering = [r for r in runs if r.leg != "linehaul"]
    stops = [s for r in delivering for s in r.stops]
    boxes = sum(r.boxes for r in delivering) * f
    transport = sum(r.cost_rm for r in runs) * f
    cost = transport + hub_cost_rm
    return {
        "deliveries_per_week": f,
        "trucks_per_delivery": len(runs),
        "trucks": len(runs) * f,
        "trucks_by_type": {k: v * f for k, v in Counter(r.vehicle_type for r in runs).items()},
        "boxes": boxes,
        "km": round(sum(r.km for r in runs) * f, 1),
        "fuel_l": round(sum(r.fuel_l for r in runs) * f, 1),
        "transport_cost_rm": round(transport, 2),
        "hub_cost_rm": round(hub_cost_rm, 2),
        "cost_rm": round(cost, 2),
        "co2_kg": round(sum(r.co2_kg for r in runs) * f, 1),
        "cost_per_box_rm": round(cost / boxes, 2) if boxes else 0.0,
        "spoiled_boxes": round(sum(r.spoiled_boxes for r in runs) * f, 1),
        "on_time_pct": round(100 * sum(s.on_time for s in stops) / len(stops), 1) if stops else 100.0,
        "unserved_boxes": sum(u.boxes for u in unserved) * f,
        "hubs_open": 0,
    }


def _run_dict(r: Run) -> dict:
    d = asdict(r)
    d["on_time"] = r.on_time
    return d


def plan(data: Dataset, option: str, scenario: Scenario, hub_ids: list[str] | None = None) -> dict:
    """hub_ids: for Option C, open exactly these hubs instead of letting the planner choose."""
    from .hubs import candidate_hubs, choose_hubs, hub_cost_per_week, plan_hubs

    option = option.upper()
    if option not in OPTIONS:
        raise KeyError(option)
    allocations, unserved = allocate(data, scenario)
    hubs_used, candidates = [], []
    if option == "A":
        runs = plan_direct(data, scenario, allocations)
    elif option == "B":
        runs = plan_milkrun(data, scenario, allocations)
    else:
        candidates = candidate_hubs(data)
        if hub_ids is not None:
            wanted = {h.strip().upper() for h in hub_ids if h.strip()}
            unknown = wanted - {h.hub_id for h in candidates}
            if unknown:
                raise ValueError(f"Unknown hub(s): {', '.join(sorted(unknown))}.")
            chosen = [h for h in candidates if h.hub_id in wanted]
        else:
            chosen = choose_hubs(data, scenario, allocations, candidates)
        runs, hubs_used = plan_hubs(data, scenario, allocations, chosen)
    summary = summarize(runs, unserved, scenario.deliveries_per_week, hub_cost_per_week(hubs_used))
    summary["hubs_open"] = len(hubs_used)
    return {
        "option": option, "description": OPTIONS[option], "scenario": asdict(scenario),
        "summary": summary,
        "runs": [_run_dict(r) for r in runs],
        "unserved": [asdict(u) for u in unserved],
        "farms": data.farms[["farm_id", "lat", "lon"]].assign(
            farm_name=data.farms.get("farm_name", data.farms["farm_id"])).to_dict(orient="records"),
        "hubs": hubs_used,
        "hub_candidates": [asdict(h) for h in candidates],
    }


def compare(data: Dataset, scenario: Scenario) -> dict:
    plans = {o: plan(data, o, scenario) for o in OPTIONS}
    summaries = {o: p["summary"] for o, p in plans.items()}
    base = summaries["A"]
    savings = {o: {k: round(base[k] - s[k], 2) for k in ("cost_rm", "co2_kg", "km", "trucks")} for o, s in summaries.items()}
    best = min(summaries, key=lambda o: summaries[o]["cost_rm"])
    return {"scenario": asdict(scenario), "options": summaries, "savings_vs_A": savings, "cheapest": best,
            "hubs_opened": [h["hub_id"] for h in plans["C"]["hubs"]],
            "hub_names": [h.get("hub_name") or h["hub_id"] for h in plans["C"]["hubs"]]}
