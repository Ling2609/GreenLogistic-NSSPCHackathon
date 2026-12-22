"""Everyday tasks: customers, orders for known customers, passwords, farm and hub views, farm supply."""

import importlib

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in


@pytest.fixture
def make(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'use.db'}")
    import main
    importlib.reload(main)
    return lambda email="dispatcher@demo.local", password="greenlogistics": sign_in(TestClient(main.app), email, password)


def test_customers_have_names_everywhere(make):
    d = make()
    customers = d.get("/api/customers").json()
    assert len(customers) == 18 and customers[0]["customer_name"] == "Pasar Borong Selangor"
    assert customers[0]["open_orders"] == 3
    cat = d.get("/api/catalog").json()
    assert cat["customers"][0]["customer_name"] == "Pasar Borong Selangor"
    order = d.get("/api/orders").json()[0]
    assert order["customer_name"] == "Pasar Borong Selangor" and order["sku_name"] == "Chili"


def test_add_and_edit_customer_then_order_without_coordinates(make):
    d = make()
    r = d.post("/api/customers", json={"customer_name": "Bentong Grocer", "lat": 3.52, "lon": 101.91, "state": "Pahang"})
    assert r.status_code == 200, r.text
    cid = r.json()["customer_id"]
    assert cid == "C019"
    assert d.post("/api/customers", json={"customer_name": "X", "lat": 1, "lon": 1, "customer_id": "C001"}).status_code == 422
    assert d.patch(f"/api/customers/{cid}", json={"customer_name": "Bentong Fresh"}).json()["customer_name"] == "Bentong Fresh"
    assert d.patch("/api/customers/NOPE", json={"customer_name": "x"}).status_code == 404
    # A known customer needs no coordinates; an unknown one is refused with a clear message
    assert d.post("/api/orders/new", json={"customer_id": cid, "sku_id": "SKU_TOM", "boxes": 20}).status_code == 200
    r = d.post("/api/orders/new", json={"customer_id": "C999", "sku_id": "SKU_TOM", "boxes": 20})
    assert r.status_code == 422 and "Customers page" in r.json()["detail"]
    assert any(o["customer_name"] == "Bentong Fresh" for o in d.get("/api/orders").json())
    # Only dispatchers edit customers
    farm = make("farm@demo.local")
    assert farm.post("/api/customers", json={"customer_name": "X", "lat": 1, "lon": 1}).status_code == 403
    assert make("buyer@demo.local").get("/api/customers").status_code == 403


def test_change_own_password_and_reset_someone_elses(make):
    drv = make("driver@demo.local")
    assert drv.post("/api/auth/password", json={"current_password": "wrong", "new_password": "newpass123"}).status_code == 422
    assert drv.post("/api/auth/password", json={"current_password": "greenlogistics", "new_password": "short"}).status_code == 422
    assert drv.post("/api/auth/password", json={"current_password": "greenlogistics", "new_password": "newpass123"}).status_code == 200
    make("driver@demo.local", "newpass123")
    d = make()
    driver = next(u for u in d.get("/api/users").json() if u["role"] == "driver")
    assert d.patch(f"/api/users/{driver['id']}", json={"password": "reset-pass-1"}).status_code == 200
    assert drv.get("/api/runs/mine").status_code == 401  # old sessions end on a reset
    make("driver@demo.local", "reset-pass-1")
    assert d.patch(f"/api/users/{driver['id']}", json={"active": False}).json()["active"] is False


def test_farm_sees_what_to_load_and_hub_sees_both_ways(make):
    d = make()
    farm = make("farm@demo.local")
    empty = farm.get("/api/site/today").json()
    assert empty["kind"] == "farm" and empty["name"] == "Cameron Highlands Co-op A" and empty["plan"] is None
    d.post("/api/orders/confirm-pending")
    d.post("/api/dispatch", json={"option": "B"})
    today = farm.get("/api/site/today").json()
    assert today["loads"], "the farm has something to load"
    load = today["loads"][0]
    assert load["load"]["farm_id"] == "F_CH01" and load["load"]["lines"][0]["name"]
    assert sum(ln["boxes"] for ln in load["load"]["lines"]) == load["boxes"]  # a farm run carries what it loads
    # Hub plan: the hub operator sees trucks coming in and going out
    d.post("/api/orders/new", json={"customer_id": "C001", "sku_id": "SKU_LET", "boxes": 30})
    d.post("/api/orders/confirm-pending")
    plan = d.post("/api/dispatch", json={"option": "C", "scenario": "S4"}).json()
    hub = make("hub@demo.local").get("/api/site/today").json()
    assert hub["kind"] == "hub"
    used = {r["origin_id"] for r in plan["runs"] if r["leg"] == "lastmile"}
    if "H_CH" in used:
        assert hub["outbound"] and hub["inbound"]
    for r in hub["inbound"]:
        assert r["stops"][-1]["customer_id"] == "H_CH" and r["pickups"]
    assert make("buyer@demo.local").get("/api/site/today").status_code == 403
    assert d.get("/api/site/today").status_code == 422  # a dispatcher has to pick a site
    assert d.get("/api/site/today?farm_id=F_CH02").json()["name"] == "Cameron Highlands Co-op B"


def test_farm_updates_its_supply(make):
    farm = make("farm@demo.local")
    supply = farm.get("/api/farm/supply").json()
    assert supply["farm_id"] == "F_CH01" and supply["products"]
    sku = supply["products"][0]["sku_id"]
    out = farm.patch("/api/farm/supply", json={"sku_id": sku, "daily_capacity_boxes": 0}).json()
    assert next(p for p in out["products"] if p["sku_id"] == sku)["daily_capacity_boxes"] == 0
    # A farm manager can't change someone else's farm, even by naming it
    farm.patch("/api/farm/supply", json={"sku_id": sku, "daily_capacity_boxes": 5, "farm_id": "F_CH02"})
    d = make()
    assert next(p for p in d.get("/api/farm/supply?farm_id=F_CH02").json()["products"] if p["sku_id"] == sku)["daily_capacity_boxes"] != 5
    assert farm.patch("/api/farm/supply", json={"sku_id": "SKU_NOPE", "daily_capacity_boxes": 5}).status_code == 404
    assert farm.patch("/api/farm/supply", json={"sku_id": sku, "daily_capacity_boxes": -1}).status_code == 422
    assert make("driver@demo.local").get("/api/farm/supply").status_code == 403
