"""Security checks: who can call what, sign-in protection, and hostile input."""

import importlib

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in

ROLES = {
    "dispatcher": "dispatcher@demo.local",
    "farm_manager": "farm@demo.local",
    "hub_operator": "hub@demo.local",
    "buyer": "buyer@demo.local",
    "driver": "driver@demo.local",
}
PLANNERS = {"dispatcher", "farm_manager", "hub_operator"}

# (method, path, body, roles allowed). Allowed roles must not get 401/403; everyone else must get 403.
MATRIX = [
    ("GET", "/api/plan?option=B", None, PLANNERS),
    ("GET", "/api/compare", None, PLANNERS),
    ("GET", "/api/customers", None, PLANNERS),
    ("POST", "/api/customers", {"customer_name": "T", "lat": 3, "lon": 101}, {"dispatcher"}),
    ("PATCH", "/api/customers/C001", {"customer_name": "Pasar Borong Selangor"}, {"dispatcher"}),
    ("GET", "/api/users", None, {"dispatcher"}),
    ("POST", "/api/users", {"email": "x@y.z", "name": "X", "role": "buyer", "password": "12345678", "customer_id": "C001"}, {"dispatcher"}),
    ("GET", "/api/trucks", None, PLANNERS),
    ("POST", "/api/trucks", {"truck_id": "SEC 1", "vehicle_type_id": "VAN_AMB"}, {"dispatcher"}),
    ("POST", "/api/orders/confirm-pending", None, {"dispatcher"}),
    ("POST", "/api/orders/new", {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 5}, {"dispatcher", "buyer"}),
    ("GET", "/api/orders", None, set(ROLES)),
    ("GET", "/api/dispatch/latest", None, PLANNERS),
    ("GET", "/api/dispatch/preview", None, {"dispatcher"}),
    ("PATCH", "/api/orders/999999/details", {"boxes": 5}, {"dispatcher", "buyer"}),
    ("GET", "/api/settings", None, {"dispatcher"}),
    ("PUT", "/api/settings", {"fuel_price_rm": 2.05}, {"dispatcher"}),
    ("GET", "/api/setup/farms", None, {"dispatcher"}),
    ("POST", "/api/setup/farms", {}, {"dispatcher"}),
    ("PUT", "/api/setup/farms/NOPE", {}, {"dispatcher"}),
    ("POST", "/api/import/blank", {"confirm": "no"}, {"dispatcher"}),
    ("GET", "/api/repeat-orders", None, {"dispatcher", "buyer"}),
    ("POST", "/api/repeat-orders", {}, {"dispatcher", "buyer"}),
    ("PATCH", "/api/repeat-orders/999", {}, {"dispatcher", "buyer"}),
    ("DELETE", "/api/repeat-orders/999", None, {"dispatcher", "buyer"}),
    ("GET", "/api/backup", None, {"dispatcher"}),
    ("GET", "/api/statements?month=2026-12", None, {"dispatcher"}),
    ("GET", "/api/statements.csv?month=2026-12", None, {"dispatcher"}),
    ("GET", "/api/statements/C001?month=2026-12", None, {"dispatcher"}),
    ("GET", "/api/statements/mine?month=2026-12", None, {"buyer"}),
    ("PUT", "/api/orders/999999/price", {"price_rm": 5}, {"dispatcher"}),
    ("POST", "/api/restore", None, {"dispatcher"}),
    ("GET", "/api/runs/open", None, PLANNERS),
    ("GET", "/api/runs/mine", None, {"driver"}),
    ("GET", "/api/site/today", None, {"farm_manager", "hub_operator", "dispatcher"}),
    ("GET", "/api/farm/supply", None, {"farm_manager", "dispatcher"}),
    ("DELETE", "/api/dispatch/999", None, {"dispatcher"}),
    ("POST", "/api/dispatch/999/send", None, {"dispatcher"}),
    ("PUT", "/api/runs/999/truck", {"truck_id": "VAN 101"}, {"dispatcher"}),
    ("PATCH", "/api/runs/999", {"status": "DISPATCHED"}, {"dispatcher", "driver", "hub_operator"}),
    ("POST", "/api/runs/999/stops/0/delivered", None, {"dispatcher", "driver"}),
    ("POST", "/api/runs/999/stops/0/failed", {"reason": "Closed"}, {"dispatcher", "driver"}),
    ("GET", "/api/reports/results", None, {"dispatcher"}),
    ("GET", "/api/reports/deliveries.csv", None, {"dispatcher"}),
    ("GET", "/api/forecast", None, {"dispatcher", "farm_manager"}),
    ("POST", "/api/import/sample", None, {"dispatcher"}),
    ("GET", "/api/imports", None, {"dispatcher"}),
    ("GET", "/api/auth/me", None, set(ROLES)),
]


@pytest.fixture
def make(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'sec.db'}")
    import main
    importlib.reload(main)
    return lambda email=None: sign_in(TestClient(main.app), email) if email else TestClient(main.app)


def test_role_matrix(make):
    clients = {role: make(email) for role, email in ROLES.items()}
    anon = make()
    problems = []
    for method, path, body, allowed in MATRIX:
        if anon.request(method, path, json=body).status_code != 401:
            problems.append(f"signed out {method} {path} should be 401")
        for role, c in clients.items():
            code = c.request(method, path, json=body).status_code
            if role in allowed and code in (401, 403):
                problems.append(f"{role} {method} {path} -> {code}, should be allowed")
            if role not in allowed and code != 403:
                problems.append(f"{role} {method} {path} -> {code}, should be 403")
    assert not problems, "\n".join(problems)


def test_buyers_only_see_and_touch_their_own_orders(make):
    buyer = make(ROLES["buyer"])
    mine = buyer.get("/api/orders").json()
    assert mine and {o["customer_id"] for o in mine} == {"C001"}
    # Ordering for another shop is quietly turned into an order for their own shop
    buyer.post("/api/orders/new", json={"customer_id": "C005", "sku_id": "SKU_TOM", "boxes": 7})
    assert {o["customer_id"] for o in buyer.get("/api/orders").json()} == {"C001"}
    other = next(o for o in make(ROLES["dispatcher"]).get("/api/orders").json() if o["customer_id"] != "C001")
    assert buyer.patch(f"/api/orders/{other['id']}", json={"status": "CANCELLED"}).status_code in (403, 404)


def test_password_hashes_never_leave_the_api(make):
    d = make(ROLES["dispatcher"])
    for payload in (d.get("/api/users").json(), d.get("/api/auth/me").json()):
        assert "password" not in str(payload).lower().replace("password_reset", "")


def test_sign_in_is_throttled_after_repeated_wrong_passwords(make, monkeypatch):
    import main
    monkeypatch.setattr(main, "LOGIN_MAX_FAILS", 3)
    c = make()
    for _ in range(3):
        assert c.post("/api/auth/login", json={"email": "farm@demo.local", "password": "guess"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": "FARM@demo.local ", "password": "greenlogistics"})
    assert r.status_code == 429 and "Try again" in r.json()["detail"]
    # Other accounts are unaffected
    assert c.post("/api/auth/login", json={"email": "buyer@demo.local", "password": "greenlogistics"}).status_code == 200


def test_tampered_or_expired_tokens_are_refused(make):
    d = make(ROLES["dispatcher"])
    token = d.headers["Authorization"].split()[1]
    c = make()
    for bad in (token[:-2] + "xx", "", "null", "' OR 1=1 --", token + token):
        c.headers["Authorization"] = f"Bearer {bad}"
        assert c.get("/api/orders").status_code == 401
    d.post("/api/auth/logout")
    assert d.get("/api/orders").status_code == 401


@pytest.mark.parametrize("value", ["'; DROP TABLE orders; --", "<script>alert(1)</script>", "C001' OR '1'='1", "../../etc/passwd", "😀" * 50])
def test_hostile_text_is_stored_as_text_or_refused(make, value):
    d = make(ROLES["dispatcher"])
    r = d.post("/api/customers", json={"customer_name": value[:120], "lat": 3.1, "lon": 101.6})
    assert r.status_code == 200
    assert r.json()["customer_name"] == value[:120].strip()
    assert d.get(f"/api/customers/{value}").status_code in (404, 405)
    assert d.patch(f"/api/customers/{value}", json={"customer_name": "x"}).status_code == 404
    assert d.post("/api/orders/new", json={"customer_id": value[:40], "sku_id": "SKU_TOM", "boxes": 1}).status_code == 422
    assert len(d.get("/api/orders").json()) == 54  # the orders table is intact


@pytest.mark.parametrize("body", [
    {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 0},
    {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": -5},
    {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 10 ** 9},
    {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": "lots"},
    {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 5, "max_lead_time_h": 0},
    {"customer_id": "C001", "sku_id": "SKU_NOPE", "boxes": 5},
    {"customer_id": "", "sku_id": "SKU_TOM", "boxes": 5},
    {"customer_id": "C999", "sku_id": "SKU_TOM", "boxes": 5, "lat": 999, "lon": 101},
])
def test_bad_orders_are_refused(make, body):
    assert make(ROLES["dispatcher"]).post("/api/orders/new", json=body).status_code == 422


def test_bad_customers_and_accounts_are_refused(make):
    d = make(ROLES["dispatcher"])
    for body in ({"customer_name": "", "lat": 3, "lon": 101}, {"customer_name": "X", "lat": 91, "lon": 101},
                 {"customer_name": "X", "lat": 3, "lon": -181}, {"customer_name": "X" * 121, "lat": 3, "lon": 101}):
        assert d.post("/api/customers", json=body).status_code == 422
    for body in ({"email": "a@b.c", "name": "A", "role": "admin", "password": "12345678"},
                 {"email": "a@b.c", "name": "A", "role": "buyer", "password": "short"},
                 {"email": "dispatcher@demo.local", "name": "A", "role": "buyer", "password": "12345678"}):
        assert d.post("/api/users", json=body).status_code == 422
    me = d.get("/api/auth/me").json()
    assert d.patch(f"/api/users/{me['id']}", json={"active": False}).status_code == 422  # can't lock yourself out


def test_upload_rejects_non_workbooks(make):
    d = make(ROLES["dispatcher"])
    r = d.post("/api/import", files={"file": ("evil.xlsx", b"not a workbook at all", "application/octet-stream")})
    assert r.status_code == 422
    r = d.post("/api/import", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code in (415, 422)
