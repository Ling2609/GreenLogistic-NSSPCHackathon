"""Option C: collection hubs between farms and customers (two-echelon network).

Farms send full truckloads to a hub (line haul). The hub sorts the boxes and
local vans or reefers deliver them (last mile). Customers that no open hub can
serve in time keep their regional milk run from the farm, as in Option B.

Which hubs to open is a small capacitated facility-location problem. We solve
it greedily: start with no hubs, keep opening the hub that saves the most money
(transport plus hub fixed and handling costs), stop when no hub saves anything.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, asdict

import pandas as pd

from .allocate import Allocation
from .data import Dataset
from .geo import road_km
from .routing import Fleet, ortools_tours, solver_name, tour_cost
from .scenarios import Scenario

# A customer is only served from a hub within this road distance.
HUB_RADIUS_KM = 150.0
# A farm sends its produce to a collection hub within this road distance.
COLLECT_RADIUS_KM = 60.0
DEFAULT_DWELL_H = 3.0
# Boxes ready at a hub within this many hours of each other share last-mile trucks.
WAVE_GAP_H = 2.0


@dataclass
class Hub:
    hub_id: str
    hub_name: str
    lat: float
    lon: float
    region: str
    capacity_boxes: int
    fixed_cost_rm: float
    handling_rm_per_box: float
    cold: bool
    dwell_h: float
    kind: str = "distribution"  # "collection": near farms, gathers their produce; "distribution": near customers


def candidate_hubs(data: Dataset) -> list[Hub]:
    """Hubs from the Hubs sheet, or one per region at the demand-weighted centre when there is no sheet."""
    if data.hubs is not None and not data.hubs.empty:
        df = data.hubs
        return [Hub(
            hub_id=str(r["hub_id"]), hub_name=str(r.get("hub_name", r["hub_id"])),
            lat=float(r["lat"]), lon=float(r["lon"]), region=str(r.get("state", "")),
            capacity_boxes=int(r["capacity_boxes"]), fixed_cost_rm=float(r["fixed_cost_rm"]),
            handling_rm_per_box=float(r["handling_rm_per_box"]),
            cold=bool(int(r.get("cold", 1))) if not pd.isna(r.get("cold", 1)) else True,
            dwell_h=float(r.get("dwell_h", DEFAULT_DWELL_H)) if not pd.isna(r.get("dwell_h", DEFAULT_DWELL_H)) else DEFAULT_DWELL_H,
            kind="collection" if str(r.get("kind", "")).strip().lower() == "collection" else "distribution",
        ) for _, r in df.iterrows()]
    lines = data.demand_lines()
    region = data.region_col
    hubs = []
    for name, g in lines.groupby(region):
        w = g["weekly_demand_mean_boxes"].astype(float)
        total = float(w.sum())
        if total <= 0:
            continue
        hubs.append(Hub(
            hub_id=f"H_{str(name).upper().replace(' ', '_')[:12]}", hub_name=f"{name} hub (suggested)",
            lat=float((g["lat"] * w).sum() / total), lon=float((g["lon"] * w).sum() / total), region=str(name),
            capacity_boxes=int(math.ceil(total * 1.5)), fixed_cost_rm=1000.0, handling_rm_per_box=0.6,
            cold=True, dwell_h=DEFAULT_DWELL_H,
        ))
    return hubs


def _speed(data: Dataset, cold: bool, last_mile: bool) -> float:
    vid = "REEFER_TRK" if cold else ("VAN_AMB" if last_mile else "LORRY_AMB")
    return float(data.vehicle(vid)["avg_speed_kmph"])


def assign_to_hubs(data: Dataset, sc: Scenario, allocations: list[Allocation], hubs: list[Hub],
                   keep_direct: frozenset = frozenset()):
    """Send each allocation through the nearest open hub that has room, handles its cold chain and is fast enough.
    Returns ({hub_id: [allocations]}, [allocations served directly])."""
    room = {h.hub_id: h.capacity_boxes / max(1, sc.deliveries_per_week) for h in hubs}
    via, direct = defaultdict(list), []
    # Biggest lines first so the hub capacity goes where consolidation helps most
    for a in sorted(allocations, key=lambda a: -a.boxes):
        best = None
        if (a.customer_id, a.sku_id) in keep_direct:
            direct.append(a)
            continue
        for h in sorted((h for h in hubs if h.kind == "collection"), key=lambda h: road_km(h.lat, h.lon, a.farm_lat, a.farm_lon)):
            first_km = road_km(a.farm_lat, a.farm_lon, h.lat, h.lon)
            if first_km > COLLECT_RADIUS_KM:
                break
            if (a.cold and not h.cold) or room[h.hub_id] < a.boxes:
                continue
            eta = (first_km / _speed(data, a.cold, False) + h.dwell_h
                   + road_km(h.lat, h.lon, a.cust_lat, a.cust_lon) / _speed(data, a.cold, False)) * sc.time_mult
            if eta <= a.max_lead_time_h:
                best = h
                break
        for h in ([] if best else sorted((h for h in hubs if h.kind != "collection"), key=lambda h: road_km(h.lat, h.lon, a.cust_lat, a.cust_lon))):
            last_km = road_km(h.lat, h.lon, a.cust_lat, a.cust_lon)
            if last_km > HUB_RADIUS_KM:
                break
            if a.cold and not h.cold:
                continue
            if room[h.hub_id] < a.boxes:
                continue
            first_km = road_km(a.farm_lat, a.farm_lon, h.lat, h.lon)
            eta = (first_km / _speed(data, a.cold, False) + h.dwell_h + last_km / _speed(data, a.cold, True)) * sc.time_mult
            if eta > a.max_lead_time_h:
                continue
            # Only detour through a hub that is roughly on the way
            if first_km + last_km > 1.5 * a.km + 40:
                continue
            best = h
            break
        if best is None:
            direct.append(a)
        else:
            room[best.hub_id] -= a.boxes
            via[best.hub_id].append(a)
    return via, direct


def _pickup_tours(data: Dataset, cold: bool, allocs: list[Allocation], hub: Hub, sc: Scenario | None = None):
    """Group farm pickups into truckloads bound for one hub. A farm with more than a truckload fills whole
    trucks first; the rest are combined, starting at the farm farthest from the hub and adding the nearest
    farm that still fits. With OR-Tools installed the grouping is also solved as a routing problem from the hub
    and the cheaper plan is kept. Returns [(vehicle_type, [pickup])], pickup = {farm_id, lat, lon, boxes, items}."""
    vtype = "REEFER_TRK" if cold else "LORRY_AMB"
    cap = int(data.vehicle(vtype)["capacity_boxes"])
    per_farm = defaultdict(list)
    for a in allocs:
        per_farm[a.farm_id].append(a)
    pending, tours = [], []
    for farm_id, items in sorted(per_farm.items()):
        queue = [[a, a.boxes] for a in items]
        while queue:
            chunk, left = [], cap
            while left > 0 and queue:
                take = min(left, queue[0][1])
                chunk.append((queue[0][0], take))
                queue[0][1] -= take
                left -= take
                if queue[0][1] == 0:
                    queue.pop(0)
            pending.append({"farm_id": farm_id, "lat": items[0].farm_lat, "lon": items[0].farm_lon,
                            "boxes": sum(t for _, t in chunk), "items": chunk})
    groups = _farthest_first(pending, hub, cap)
    if sc is not None and solver_name() == "ortools" and len(pending) > 1:
        # A pickup loop through the hub costs the same as the same loop started at the hub, and a one-way pickup
        # ending at the hub is a one-way run from the hub driven backwards, so solve it from the hub.
        fleet = Fleet(data.vehicle(vtype), fuel_price_rm=sc.fuel_price_rm, time_mult=sc.time_mult,
                      round_trip=sc.round_trip)
        origin = (hub.lat, hub.lon)

        def as_runs(gs):
            return [g if sc.round_trip else g[::-1] for g in gs]

        solved = ortools_tours(origin, pending, fleet, hint=as_runs(groups))
        if solved is not None and tour_cost(origin, solved, fleet) < tour_cost(origin, as_runs(groups), fleet) - 1e-6:
            groups = as_runs(solved)
    for tour in groups:
        load = sum(p["boxes"] for p in tour)
        small = vtype == "LORRY_AMB" and load <= int(data.vehicle("VAN_AMB")["capacity_boxes"])
        tours.append(("VAN_AMB" if small else vtype, tour))
    return tours


def _farthest_first(pending: list, hub: Hub, cap: int) -> list[list]:
    """Start at the farm farthest from the hub and keep adding the nearest farm that still fits."""
    pending, groups = list(pending), []
    while pending:
        start = max(pending, key=lambda p: road_km(p["lat"], p["lon"], hub.lat, hub.lon))
        pending.remove(start)
        tour, load = [start], start["boxes"]
        while True:
            fits = [p for p in pending if load + p["boxes"] <= cap]
            if not fits:
                break
            cur = tour[-1]
            nxt = min(fits, key=lambda p: road_km(cur["lat"], cur["lon"], p["lat"], p["lon"]))
            pending.remove(nxt)
            tour.append(nxt)
            load += nxt["boxes"]
        groups.append(tour)
    return groups


def plan_hubs(data: Dataset, sc: Scenario, allocations: list[Allocation], hubs: list[Hub], option: str = "C"):
    """Plan Option C for one delivery day with a fixed set of open hubs. Returns (runs, hub_usage).
    Hub capacity_boxes is per week; fixed_cost_rm is per week."""
    keep_direct: set = set()
    # An order line whose hub delivery turns out late goes back to a direct milk run; replan until none is late.
    for _ in range(5):
        runs, usage = _plan_hubs_once(data, sc, allocations, hubs, option, frozenset(keep_direct))
        # Only the late lines go back; any line whose own deadline was missed on a late stop
        late = {(st.customer_id, ln["sku_id"]) for r in runs if r.leg == "lastmile"
                for st in r.stops if not st.on_time for ln in st.lines}
        if not late:
            break
        keep_direct |= late
    return runs, usage


def _plan_hubs_once(data, sc, allocations, hubs, option, keep_direct):
    from .proposals import _build_run, _line, _milk_runs, plan_milkrun

    via, direct = assign_to_hubs(data, sc, allocations, hubs, keep_direct)
    by_id = {h.hub_id: h for h in hubs}
    runs: list = []
    ready_h: dict = {}  # id(allocation) -> hour its boxes are sorted and ready at the hub
    # Line haul: per (hub, cold chain) a truck collects from one or more farms, then drives to the hub
    groups = defaultdict(list)
    for hub_id, allocs in via.items():
        for a in allocs:
            groups[(hub_id, a.cold)].append(a)
    for (hub_id, cold), allocs in sorted(groups.items()):
        h = by_id[hub_id]
        for vtype, pickups in _pickup_tours(data, cold, allocs, h, sc):
            first = pickups[0]
            stops = [{"customer_id": p["farm_id"], "lat": p["lat"], "lon": p["lon"], "lines": []} for p in pickups[1:]]
            lines, carried = [], []
            for p in pickups:
                for a, take in p["items"]:
                    carried.append(a)
                    line = _line(a, take)
                    line.pop("max_lead_time_h")  # the deadline applies at the customer, not at the hub
                    lines.append(line)
            stops.append({"customer_id": hub_id, "lat": h.lat, "lon": h.lon, "lines": lines})
            run = _build_run(data, sc, option, f"{option}{len(runs) + 1}", (first["farm_id"], first["lat"], first["lon"]),
                             h.hub_name, vtype, cold, stops, leg="linehaul")
            per_farm: dict = defaultdict(lambda: defaultdict(int))
            for p in pickups:
                for a, take in p["items"]:
                    per_farm[p["farm_id"]][a.sku_id] += take
            run.pickups = [{"farm_id": f, "lines": [{"sku_id": k, "boxes": v} for k, v in sorted(skus.items())]}
                           for f, skus in per_farm.items()]
            runs.append(run)
            for a in carried:
                ready_h[id(a)] = max(ready_h.get(id(a), 0.0), run.stops[-1].arrival_h + h.dwell_h)
    # Last mile: hub to customers, milk runs per (hub, cold chain, wave). Boxes that are ready at the
    # hub within WAVE_GAP_H of each other leave together, so a far farm doesn't hold up the rest.
    for hub_id, allocs in sorted(via.items()):
        h = by_id[hub_id]
        keys = sorted({(a.region if h.kind == "collection" else h.region, a.cold) for a in allocs})
        for region, cold in keys:
            subset = sorted((a for a in allocs if a.cold == cold and (h.kind != "collection" or a.region == region)),
                            key=lambda a: ready_h[id(a)])
            waves: list[list] = []
            for a in subset:
                if waves and ready_h[id(a)] - ready_h[id(waves[-1][0])] <= WAVE_GAP_H:
                    waves[-1].append(a)
                else:
                    waves.append([a])
            for wave in waves:
                _milk_runs(data, sc, option, (hub_id, h.lat, h.lon), region if h.kind == "collection" else h.hub_name, cold, wave, runs,
                           start_h=max(ready_h[id(a)] for a in wave), leg="lastmile")
    # Everyone else: regional milk runs straight from the farm
    plan_milkrun(data, sc, direct, option=option, runs=runs)

    freq = max(1, sc.deliveries_per_week)
    usage = []
    for hub_id, allocs in sorted(via.items()):
        h = by_id[hub_id]
        boxes = sum(a.boxes for a in allocs)
        handling = h.handling_rm_per_box * boxes * freq
        usage.append({**asdict(h), "boxes_per_delivery": boxes, "boxes_per_week": boxes * freq,
                      "utilisation_pct": round(100 * boxes * freq / h.capacity_boxes, 1),
                      "customers": sorted({a.customer_id for a in allocs}),
                      "handling_rm": round(handling, 2), "cost_rm": round(h.fixed_cost_rm + handling, 2)})
    return runs, usage


def hub_cost_per_week(usage: list) -> float:
    return sum(u["cost_rm"] for u in usage)


def _weekly_cost(sc: Scenario, runs: list, usage: list) -> float:
    return sum(r.cost_rm for r in runs) * max(1, sc.deliveries_per_week) + hub_cost_per_week(usage)


def choose_hubs(data: Dataset, sc: Scenario, allocations: list[Allocation], candidates: list[Hub]) -> list[Hub]:
    """Greedy add: open the hub that saves the most, repeat until nothing saves money.
    A hub that ends up carrying nothing is never kept."""
    open_hubs: list[Hub] = []
    runs, usage = plan_hubs(data, sc, allocations, open_hubs)
    best_cost = _weekly_cost(sc, runs, usage)
    while True:
        best = None
        for h in candidates:
            if h in open_hubs:
                continue
            runs, usage = plan_hubs(data, sc, allocations, open_hubs + [h])
            if not any(u["hub_id"] == h.hub_id for u in usage):
                continue
            cost = _weekly_cost(sc, runs, usage)
            if cost < best_cost - 1e-6:
                best_cost, best = cost, h
        if best is None:
            return open_hubs
        open_hubs.append(best)
