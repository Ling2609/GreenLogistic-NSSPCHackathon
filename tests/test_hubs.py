import os

import pytest

from engine import compare, load_dataset, plan, scenario_by_id
from engine.allocate import allocate
from engine.hubs import candidate_hubs, plan_hubs

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "data", "sample")


@pytest.fixture
def data():
    return load_dataset(None, SAMPLE)


def test_no_hubs_is_the_same_as_milk_runs(data):
    sc = scenario_by_id("S0")
    c = plan(data, "C", sc, hub_ids=[])["summary"]
    b = plan(data, "B", sc)["summary"]
    assert c["cost_rm"] == b["cost_rm"] and c["trucks"] == b["trucks"]


def test_hub_plan_keeps_every_box_and_deadline(data):
    sc = scenario_by_id("S4")
    p = plan(data, "C", sc, hub_ids=["H_CH", "H_KV"])
    s = p["summary"]
    b = plan(data, "B", sc)["summary"]
    assert s["boxes"] == b["boxes"]
    assert s["on_time_pct"] == 100.0
    legs = {r["leg"] for r in p["runs"]}
    assert {"linehaul", "lastmile"} <= legs
    for r in p["runs"]:
        assert r["boxes"] <= int(data.vehicle(r["vehicle_type"])["capacity_boxes"])


def test_hub_cost_is_charged(data):
    p = plan(data, "C", scenario_by_id("S4"), hub_ids=["H_CH"])
    s = p["summary"]
    assert s["hubs_open"] == 1
    assert s["hub_cost_rm"] >= 500
    assert s["cost_rm"] == pytest.approx(s["transport_cost_rm"] + s["hub_cost_rm"], abs=0.05)


def test_planner_never_opens_a_hub_that_costs_more(data):
    for sid in ("S0", "S4"):
        c = compare(data, scenario_by_id(sid))
        assert c["options"]["C"]["cost_rm"] <= c["options"]["B"]["cost_rm"] + 0.01


def test_collection_centre_pays_off_with_daily_deliveries(data):
    c = compare(data, scenario_by_id("S4"))
    assert "H_CH" in c["hubs_opened"]
    assert c["cheapest"] == "C"


def test_unknown_hub_is_rejected(data):
    with pytest.raises(ValueError):
        plan(data, "C", scenario_by_id("S0"), hub_ids=["NOPE"])


def test_hubs_suggested_when_sheet_missing(data):
    data.hubs = None
    hubs = candidate_hubs(data)
    assert {h.region for h in hubs} == set(data.customers["state"])
    al, _ = allocate(data, scenario_by_id("S0"))
    runs, usage = plan_hubs(data, scenario_by_id("S0"), al, hubs[:1])
    assert runs
