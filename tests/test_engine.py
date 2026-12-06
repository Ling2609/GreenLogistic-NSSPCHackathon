import os

import pytest

from engine import SCENARIOS, compare, load_dataset, plan, scenario_by_id
from engine.costs import spoiled_boxes, trip_cost
from engine.geo import haversine_km

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "data", "sample")


@pytest.fixture
def data():
    return load_dataset(None, SAMPLE)


def test_haversine_kl_to_penang():
    # Kuala Lumpur to George Town is roughly 290 km in a straight line.
    assert 280 < haversine_km(3.139, 101.687, 5.414, 100.329) < 300


def test_trip_cost_adds_fixed_fuel_and_maintenance():
    van = {"fixed_cost_per_trip_rm": 80, "fuel_l_per_km": 0.1, "maintenance_rm_per_km": 0.2, "avg_speed_kmph": 50}
    c = trip_cost(van, 100, fuel_price_rm=2.0, co2_per_l=2.68)
    assert c.fuel_l == pytest.approx(10)
    assert c.cost_rm == pytest.approx(80 + 10 * 2.0 + 100 * 0.2)
    assert c.hours == pytest.approx(2)
    assert c.co2_kg == pytest.approx(26.8)


def test_no_spoilage_within_shelf_life():
    assert spoiled_boxes(100, 10, 24, 0.05) == 0
    assert spoiled_boxes(100, 30, 24, 0.05) > 0


@pytest.mark.parametrize("option", ["A", "B"])
def test_plan_delivers_every_allocated_box(data, option):
    p = plan(data, option, scenario_by_id("S0"))
    s = p["summary"]
    ordered = int(data.demand_lines()["weekly_demand_mean_boxes"].sum())
    assert s["boxes"] + s["unserved_boxes"] == ordered
    for run in p["runs"]:
        cap = int(data.vehicle(run["vehicle_type"])["capacity_boxes"])
        assert run["boxes"] <= cap
        assert run["boxes"] == sum(st["boxes"] for st in run["stops"])


def test_cold_products_ride_in_reefers(data):
    cold_skus = set(data.products.loc[data.products["cold_required"] == 1, "sku_id"])
    p = plan(data, "B", scenario_by_id("S0"))
    for run in p["runs"]:
        skus = {line["sku_id"] for st in run["stops"] for line in st["lines"]}
        if skus & cold_skus:
            assert run["vehicle_type"] == "REEFER_TRK"


def test_milk_runs_beat_direct_shipping_on_sample(data):
    c = compare(data, scenario_by_id("S0"))
    assert c["cheapest"] == "B"
    assert c["options"]["B"]["trucks"] < c["options"]["A"]["trucks"]
    assert c["savings_vs_A"]["B"]["co2_kg"] > 0


def test_peak_demand_leaves_orders_unserved(data):
    s0 = compare(data, scenario_by_id("S0"))["options"]["B"]
    s1 = compare(data, scenario_by_id("S1"))["options"]["B"]
    assert s0["unserved_boxes"] == 0
    assert s1["unserved_boxes"] > 0


def test_supply_shock_cuts_capacity(data):
    from engine.allocate import farm_capacity
    normal = farm_capacity(data, scenario_by_id("S0"))
    shocked = farm_capacity(data, scenario_by_id("S2a"))
    assert shocked[("F_CH01", "SKU_STR")] < normal[("F_CH01", "SKU_STR")]
    assert shocked[("F_BB01", "SKU_CHI")] == normal[("F_BB01", "SKU_CHI")]


def test_new_order_is_planned(data):
    before = plan(data, "B", scenario_by_id("S0"))["summary"]["boxes"]
    data.add_order(customer_id="c900", sku_id="sku_cab", boxes=12, lat=3.07, lon=101.52, state="Selangor")
    after = plan(data, "B", scenario_by_id("S0"))
    assert after["summary"]["boxes"] == before + 12
    assert any(st["customer_id"] == "C900" for r in after["runs"] for st in r["stops"])


def test_every_preset_scenario_runs(data):
    for s in SCENARIOS:
        assert compare(data, s)["options"]
