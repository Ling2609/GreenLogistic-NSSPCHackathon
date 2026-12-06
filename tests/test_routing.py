"""Road distances (OSRM with fallback) and the route solvers."""

import random

import pytest

from engine import geo, routing
from engine.routing import Fleet, build_tours, greedy_tours, ortools_tours, tour_cost

VAN = {"capacity_boxes": 150, "fixed_cost_per_trip_rm": 80, "fuel_l_per_km": 0.12,
       "maintenance_rm_per_km": 0.15, "avg_speed_kmph": 60}


@pytest.fixture(autouse=True)
def estimate_only():
    geo.clear()
    yield
    geo.clear()


def _stops(n, seed=7, lead=None):
    rng = random.Random(seed)
    return [{"customer_id": f"C{i}", "lat": 3.0 + rng.random(), "lon": 101.0 + rng.random(),
             "boxes": rng.randint(10, 60), "lines": [{"max_lead_time_h": lead}]} for i in range(n)]


def _fleet(**kw):
    return Fleet(VAN, fuel_price_rm=2.05, time_mult=1.0, round_trip=kw.pop("round_trip", True), **kw)


def test_estimate_is_straight_line_times_factor():
    km = geo.haversine_km(3.1, 101.6, 5.4, 100.3)
    assert geo.road_km(3.1, 101.6, 5.4, 100.3) == pytest.approx(km * geo.ROAD_FACTOR)
    assert geo.distance_source()["source"] == "estimate"


def test_osrm_matrix_is_used_and_chunked(monkeypatch):
    monkeypatch.setattr(geo, "OSRM_CHUNK", 2)
    calls = []

    def fake(url, timeout):
        calls.append(url)
        q = url.split("?", 1)[1]
        params = dict(p.split("=") for p in q.split("&"))
        n_src, n_dst = len(params["sources"].split(";")), len(params["destinations"].split(";"))
        return {"code": "Ok", "distances": [[12345.0] * n_dst for _ in range(n_src)]}

    pts = [(3.1, 101.6), (5.4, 100.3), (1.5, 103.7)]
    assert geo.prefetch(pts, base_url="http://osrm.test", fetch=fake)
    assert len(calls) == 4  # 3 places in chunks of 2 -> 2 x 2 blocks
    assert calls[0].startswith("http://osrm.test/table/v1/driving/103.7,1.5;101.6,3.1;")
    assert geo.road_km(3.1, 101.6, 1.5, 103.7) == pytest.approx(12.345)
    assert geo.distance_source() == {"source": "osrm", "pairs": 9, "road_factor": geo.ROAD_FACTOR}
    # A place outside the matrix falls back to the estimate
    assert geo.road_km(3.1, 101.6, 6.0, 102.0) == pytest.approx(geo.haversine_km(3.1, 101.6, 6.0, 102.0) * 1.3)
    # Same places again: no new requests
    assert geo.prefetch(pts, base_url="http://osrm.test", fetch=fake) and len(calls) == 4


def test_osrm_failure_keeps_estimate():
    def broken(url, timeout):
        raise OSError("connection refused")

    assert not geo.prefetch([(3.1, 101.6), (5.4, 100.3)], base_url="http://osrm.test", fetch=broken)
    assert geo.distance_source()["source"] == "estimate"
    assert not geo.prefetch([(3.1, 101.6), (5.4, 100.3)], base_url="")  # no URL: nothing happens


def _check_tours(tours, stops, cap):
    assert sorted(s["customer_id"] for t in tours for s in t) == sorted(s["customer_id"] for s in stops)
    assert all(sum(s["boxes"] for s in t) <= cap for t in tours)


@pytest.mark.parametrize("round_trip", [True, False])
def test_ortools_beats_or_matches_greedy(round_trip):
    stops, fleet, origin = _stops(30), _fleet(round_trip=round_trip), (3.5, 101.5)
    greedy = greedy_tours(origin, stops, fleet)
    solved = ortools_tours(origin, stops, fleet, hint=greedy)
    _check_tours(solved, stops, fleet.cap)
    assert tour_cost(origin, solved, fleet) <= tour_cost(origin, greedy, fleet) + 1e-6


def _late_minutes(origin, tours, fleet):
    total = 0.0
    for t in tours:
        cur, h = origin, fleet.start_h
        for s in t:
            h += geo.road_km(*cur, s["lat"], s["lon"]) * fleet.h_per_km
            total += max(0.0, h - s["lines"][0]["max_lead_time_h"]) * 60
            cur = (s["lat"], s["lon"])
    return total


def test_ortools_respects_lead_times_when_it_can():
    # Tight deadlines: rather than arrive late, the solver sends more trucks
    stops, fleet, origin = _stops(12, lead=1.2), _fleet(), (3.5, 101.5)
    greedy = greedy_tours(origin, stops, fleet)
    best = build_tours(origin, stops, fleet, solver="ortools")
    _check_tours(best, stops, fleet.cap)
    assert _late_minutes(origin, greedy, fleet) > 0
    assert _late_minutes(origin, best, fleet) < _late_minutes(origin, greedy, fleet)


def test_greedy_solver_setting(monkeypatch):
    monkeypatch.setenv("GREENLOGISTICS_SOLVER", "greedy")
    assert routing.solver_name() == "greedy"
    stops, fleet, origin = _stops(10), _fleet(), (3.5, 101.5)
    assert build_tours(origin, stops, fleet) == greedy_tours(origin, stops, fleet)
    monkeypatch.setenv("GREENLOGISTICS_SOLVER", "ortools")
    assert routing.solver_name() == "ortools"


def test_plans_are_no_worse_with_ortools(monkeypatch):
    from engine import compare, load_dataset, scenario_by_id
    data = load_dataset(None, "data/sample")
    sc = scenario_by_id("S0")
    monkeypatch.setenv("GREENLOGISTICS_SOLVER", "greedy")
    greedy = compare(data, sc)["options"]
    monkeypatch.setenv("GREENLOGISTICS_SOLVER", "ortools")
    solved = compare(data, sc)["options"]
    for o in "ABC":
        assert solved[o]["cost_rm"] <= greedy[o]["cost_rm"] + 0.01
        assert solved[o]["unserved_boxes"] == greedy[o]["unserved_boxes"]
