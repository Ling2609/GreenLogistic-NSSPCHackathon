import importlib

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    import main
    importlib.reload(main)
    return sign_in(TestClient(main.app))


def test_status_uses_sample_data(client):
    body = client.get("/api/status").json()
    assert body["ready"] is True
    assert body["source"] == "sample"


def test_plan_and_compare(client):
    p = client.get("/api/plan", params={"option": "A", "scenario": "S1"}).json()
    assert p["option"] == "A" and p["scenario"]["id"] == "S1"
    c = client.get("/api/compare", params={"scenario": "S0", "fuel_price_rm": 3.0}).json()
    assert c["scenario"]["fuel_price_rm"] == 3.0
    assert set(c["options"]) == {"A", "B", "C"}


def test_bad_inputs_get_clear_errors(client):
    assert client.get("/api/plan", params={"option": "Z"}).status_code == 404
    assert client.get("/api/plan", params={"scenario": "S9"}).status_code == 404
    assert client.get("/api/compare", params={"demand_mult": -1}).status_code == 422
    r = client.post("/api/orders/new", json={"customer_id": "C1", "sku_id": "NOPE", "boxes": 1, "lat": 3, "lon": 101})
    assert r.status_code == 422 and "Unknown product" in r.json()["detail"]


def test_add_order_shows_in_orders(client):
    n = len(client.get("/api/orders").json())
    r = client.post("/api/orders/new", json={"customer_id": "c777", "sku_id": "SKU_TOM", "boxes": 5,
                                             "lat": 3.1, "lon": 101.6, "state": "Selangor"})
    assert r.status_code == 200
    orders = client.get("/api/orders").json()
    assert len(orders) == n + 1
    assert orders[-1]["customer_id"] == "C777"


def test_option_c_and_hub_choice(client):
    c = client.get("/api/plan", params={"option": "C", "scenario": "S4", "hubs": "H_CH"}).json()
    assert [h["hub_id"] for h in c["hubs"]] == ["H_CH"]
    assert client.get("/api/plan", params={"option": "C", "hubs": "XX"}).status_code == 422
    assert client.get("/api/compare", params={"deliveries_per_week": 0}).status_code == 422
    cat = client.get("/api/catalog").json()
    assert any(h["kind"] == "collection" for h in cat["hubs"])


def test_sweep_shows_hubs_paying_off_with_frequent_deliveries(client):
    r = client.get("/api/sweep", params={"param": "deliveries_per_week"}).json()
    assert [p["value"] for p in r["points"]] == [1, 2, 3, 4, 5, 6, 7]
    first, last = r["points"][0], r["points"][-1]
    assert first["options"]["C"]["cost_rm"] == first["options"]["B"]["cost_rm"]
    assert last["options"]["C"]["cost_rm"] < last["options"]["B"]["cost_rm"]
    assert client.get("/api/sweep", params={"param": "nope"}).status_code == 404
