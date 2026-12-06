"""Route building: which stops go on which truck, and in what order.

Two solvers share one cost model (fixed cost per truck plus fuel and maintenance per km, plus a
penalty for each minute a stop arrives after its lead time):

* greedy  - capacitated nearest neighbour, the original method. Fast and predictable.
* ortools - Google OR-Tools vehicle routing (capacity and lead-time windows), with a short local
            search. Used by default when the ortools package is installed.

Whatever solver is chosen, the greedy plan is also built and the cheaper of the two is kept, so
switching solvers can never make a plan worse. Set GREENLOGISTICS_SOLVER=greedy to skip OR-Tools.
"""

from __future__ import annotations

import os

from .geo import road_km

LATE_PENALTY_RM_PER_MIN = 100.0  # a late stop costs as much as most of a truck
SOLVER_SECONDS = float(os.environ.get("GREENLOGISTICS_SOLVER_SECONDS", "1"))

try:  # optional dependency
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2
except ImportError:  # pragma: no cover - exercised only without ortools
    pywrapcp = routing_enums_pb2 = None


def solver_name() -> str:
    want = os.environ.get("GREENLOGISTICS_SOLVER", "ortools").lower()
    return "ortools" if want == "ortools" and pywrapcp is not None else "greedy"


class Fleet:
    """One vehicle type's economics, in the units the solvers need."""

    def __init__(self, vehicle, *, fuel_price_rm: float, time_mult: float, round_trip: bool, start_h: float = 0.0):
        self.cap = int(vehicle["capacity_boxes"])
        self.fixed_rm = float(vehicle["fixed_cost_per_trip_rm"])
        self.rm_per_km = float(vehicle["fuel_l_per_km"]) * fuel_price_rm + float(vehicle["maintenance_rm_per_km"])
        self.h_per_km = time_mult / float(vehicle["avg_speed_kmph"])
        self.round_trip = round_trip
        self.start_h = start_h


def _lead_h(stop: dict) -> float | None:
    leads = [l.get("max_lead_time_h") for l in stop.get("lines", ()) if l.get("max_lead_time_h") is not None]
    leads = [x for x in leads if x == x and x != float("inf")]  # drop NaN and inf
    return min(leads) if leads else None


def tour_cost(origin: tuple, tours: list[list[dict]], fleet: Fleet) -> float:
    """Cost in RM of a set of tours from origin (lat, lon), including late penalties."""
    total = 0.0
    for tour in tours:
        if not tour:
            continue
        cur, km, h, late_min = origin, 0.0, fleet.start_h, 0.0
        for s in tour:
            d = road_km(cur[0], cur[1], s["lat"], s["lon"])
            km += d
            h += d * fleet.h_per_km
            lead = _lead_h(s)
            if lead is not None and h > lead:
                late_min += (h - lead) * 60
            cur = (s["lat"], s["lon"])
        if fleet.round_trip:
            km += road_km(cur[0], cur[1], origin[0], origin[1])
        total += fleet.fixed_rm + km * fleet.rm_per_km + late_min * LATE_PENALTY_RM_PER_MIN
    return total


def greedy_tours(origin: tuple, stops: list[dict], fleet: Fleet) -> list[list[dict]]:
    """Capacitated nearest neighbour: start a truck, add the nearest stop that still fits."""
    pending, tours = list(stops), []
    while pending:
        cur, load, tour = origin, 0, []
        while True:
            fits = [p for p in pending if load + p["boxes"] <= fleet.cap]
            if not fits:
                break
            nxt = min(fits, key=lambda p: road_km(cur[0], cur[1], p["lat"], p["lon"]))
            pending.remove(nxt)
            tour.append(nxt)
            load += nxt["boxes"]
            cur = (nxt["lat"], nxt["lon"])
        tours.append(tour)
    return tours


def ortools_tours(origin: tuple, stops: list[dict], fleet: Fleet, seconds: float = SOLVER_SECONDS,
                  hint: list[list[dict]] | None = None) -> list[list[dict]] | None:
    """Vehicle routing with OR-Tools. Returns None when no solution was found."""
    if pywrapcp is None or not stops:
        return None
    n = len(stops)
    pts = [origin] + [(s["lat"], s["lon"]) for s in stops]
    km = [[0.0 if i == j else road_km(*pts[i], *pts[j]) for j in range(n + 1)] for i in range(n + 1)]
    vehicles = n  # every stop fits a truck on its own, so n trucks is always enough
    manager = pywrapcp.RoutingIndexManager(n + 1, vehicles, 0)
    routing = pywrapcp.RoutingModel(manager)

    def arc_sen(i, j):  # cost of driving i -> j in sen; the drive home is free on one-way runs
        a, b = manager.IndexToNode(i), manager.IndexToNode(j)
        if b == 0 and not fleet.round_trip:
            return 0
        return int(round(km[a][b] * fleet.rm_per_km * 100))

    cost_cb = routing.RegisterTransitCallback(arc_sen)
    routing.SetArcCostEvaluatorOfAllVehicles(cost_cb)
    routing.SetFixedCostOfAllVehicles(int(round(fleet.fixed_rm * 100)))

    demand_cb = routing.RegisterUnaryTransitCallback(lambda i: int(stops[manager.IndexToNode(i) - 1]["boxes"])
                                                     if manager.IndexToNode(i) else 0)
    routing.AddDimensionWithVehicleCapacity(demand_cb, 0, [fleet.cap] * vehicles, True, "boxes")

    leads = [_lead_h(s) for s in stops]
    if any(x is not None for x in leads):
        start_min = int(round(fleet.start_h * 60))

        def minutes(i, j):
            a, b = manager.IndexToNode(i), manager.IndexToNode(j)
            return int(round(km[a][b] * fleet.h_per_km * 60))

        time_cb = routing.RegisterTransitCallback(minutes)
        horizon = start_min + int(sum(max(r) for r in km) * fleet.h_per_km * 60) + 60
        routing.AddDimension(time_cb, 0, horizon, False, "time")
        time = routing.GetDimensionOrDie("time")
        for v in range(vehicles):
            time.CumulVar(routing.Start(v)).SetValue(start_min)
        penalty = int(LATE_PENALTY_RM_PER_MIN * 100)
        for k, lead in enumerate(leads, start=1):
            if lead is not None:
                time.SetCumulVarSoftUpperBound(manager.NodeToIndex(k), int(lead * 60), penalty)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GREEDY_DESCENT
    params.time_limit.FromMilliseconds(max(50, int(seconds * 1000)))

    solution = None
    if hint:
        index_of = {id(s): k for k, s in enumerate(stops, start=1)}
        routes = [[index_of[id(s)] for s in t] for t in hint if t]
        routes += [[] for _ in range(vehicles - len(routes))]
        routing.CloseModelWithParameters(params)
        initial = routing.ReadAssignmentFromRoutes(routes, True)
        if initial is not None:
            solution = routing.SolveFromAssignmentWithParameters(initial, params)
    if solution is None:
        solution = routing.SolveWithParameters(params)
    if solution is None:
        return None
    tours = []
    for v in range(vehicles):
        i, tour = solution.Value(routing.NextVar(routing.Start(v))), []
        while not routing.IsEnd(i):
            tour.append(stops[manager.IndexToNode(i) - 1])
            i = solution.Value(routing.NextVar(i))
        if tour:
            tours.append(tour)
    return tours


_memo: dict = {}  # same stops, same truck, same scenario -> same answer; hub selection asks many times
_MEMO_MAX = 20000


def build_tours(origin: tuple, stops: list[dict], fleet: Fleet, solver: str | None = None) -> list[list[dict]]:
    """Group stops into truck tours from origin (lat, lon) with the configured solver."""
    solver = solver or solver_name()
    if solver != "ortools" or len(stops) < 2:
        return greedy_tours(origin, stops, fleet)
    key = (origin, fleet.cap, fleet.fixed_rm, fleet.rm_per_km, fleet.h_per_km, fleet.round_trip, fleet.start_h,
           tuple((s["lat"], s["lon"], s["boxes"], _lead_h(s)) for s in stops))
    if key in _memo:
        return [[stops[k] for k in t] for t in _memo[key]]
    greedy = greedy_tours(origin, stops, fleet)
    better = ortools_tours(origin, stops, fleet, hint=greedy)
    if better is None or tour_cost(origin, better, fleet) >= tour_cost(origin, greedy, fleet) - 1e-6:
        better = greedy
    if len(_memo) >= _MEMO_MAX:
        _memo.clear()
    index_of = {id(s): k for k, s in enumerate(stops)}
    _memo[key] = [[index_of[id(s)] for s in t] for t in better]
    return better
