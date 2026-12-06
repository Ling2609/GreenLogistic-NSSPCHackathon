import importlib

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'auth.db'}")
    import main
    importlib.reload(main)
    return lambda: TestClient(main.app)


def test_signed_out_requests_are_refused(app_client):
    c = app_client()
    assert c.get("/api/status").status_code == 200  # the status page stays open
    for path in ("/api/plan", "/api/orders", "/api/catalog", "/api/users"):
        assert c.get(path).status_code == 401
    c.headers["Authorization"] = "Bearer made-up"
    assert c.get("/api/orders").status_code == 401


def test_wrong_password(app_client):
    r = app_client().post("/api/auth/login", json={"email": "dispatcher@demo.local", "password": "nope"})
    assert r.status_code == 401


def test_buyer_sees_and_places_only_their_own_orders(app_client):
    buyer = sign_in(app_client(), "buyer@demo.local")
    assert buyer.get("/api/auth/me").json()["customer_id"] == "C001"
    assert {o["customer_id"] for o in buyer.get("/api/orders").json()} == {"C001"}
    r = buyer.post("/api/orders/new", json={"customer_id": "C999", "sku_id": "SKU_TOM", "boxes": 3, "lat": 0, "lon": 0})
    assert r.status_code == 200
    mine = buyer.get("/api/orders").json()
    assert mine[-1]["customer_id"] == "C001"  # forced to the buyer's own shop
    assert buyer.get("/api/plan").status_code == 403
    assert buyer.post("/api/import/sample").status_code == 403


def test_farm_manager_can_plan_but_not_import(app_client):
    farm = sign_in(app_client(), "farm@demo.local")
    assert farm.get("/api/plan").status_code == 200
    assert farm.post("/api/import/sample").status_code == 403
    assert farm.post("/api/orders/new", json={"customer_id": "C1", "sku_id": "SKU_TOM", "boxes": 1, "lat": 3, "lon": 101}).status_code == 403


def test_dispatcher_manages_accounts(app_client):
    d = sign_in(app_client())
    r = d.post("/api/users", json={"email": "New@Coop.my", "name": "New buyer", "role": "buyer",
                                   "password": "longenough", "customer_id": "c002"})
    assert r.status_code == 200 and r.json()["email"] == "new@coop.my"
    assert d.post("/api/users", json={"email": "x@y.z", "name": "X", "role": "boss", "password": "longenough"}).status_code == 422
    newbie = sign_in(app_client(), "new@coop.my", "longenough")
    assert newbie.get("/api/auth/me").status_code == 200
    d.patch(f"/api/users/{r.json()['id']}", json={"active": False})
    assert newbie.get("/api/auth/me").status_code == 401  # turning an account off ends its sessions
    me = d.get("/api/auth/me").json()
    assert d.patch(f"/api/users/{me['id']}", json={"active": False}).status_code == 422


def test_logout_ends_the_session(app_client):
    c = sign_in(app_client())
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401


def test_passwords_are_hashed():
    from db.auth import hash_password, verify_password
    h = hash_password("greenlogistics")
    assert "greenlogistics" not in h
    assert verify_password("greenlogistics", h) and not verify_password("other", h)
