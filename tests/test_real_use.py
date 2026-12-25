"""Delivery days, changing orders, data typed in without a workbook, the first account, and taps sent late by a phone."""

import importlib
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from conftest import sign_in
from test_operations import make, only, orders, plan, supply  # noqa: F401 (make is a fixture)


def day(ahead):
    import main
    return (main.models.today() + timedelta(days=ahead)).isoformat()


def order(d, sku="SKU_TOM", boxes=40, **more):
    r = d.post("/api/orders/new", json={"customer_id": "C001", "sku_id": sku, "boxes": boxes, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_later_orders_wait_for_their_day(make):
    d = make()
    only(d)
    now, later = order(d), order(d, deliver_on=day(2))
    d.post("/api/orders/confirm-pending")
    p = d.get("/api/dispatch/preview").json()
    assert (p["orders"], p["later"]) == (1, 1)
    first = plan(d)
    assert first["for_day"] == day(0) and all(r["for_day"] == day(0) for r in first["runs"])
    o = orders(d)
    assert o[now]["status"] == "PLANNED" and o[later]["status"] == "CONFIRMED"
    assert d.post("/api/dispatch", json={"option": "B"}).status_code == 422  # nothing else is due today
    ahead = d.post("/api/dispatch", json={"option": "B", "day": day(2)}).json()
    assert ahead["for_day"] == day(2) and orders(d)[later]["status"] == "PLANNED"
    assert d.post("/api/dispatch", json={"option": "B", "day": day(-1)}).status_code == 422


def test_each_day_has_its_own_supply(make):
    d = make()
    only(d)
    supply(d, "SKU_TOM", F_CH01=50, F_GT01=0)
    others = [f["farm_id"] for f in d.get("/api/setup/farms").json() if f["farm_id"] not in ("F_CH01", "F_GT01")]
    supply(d, "SKU_TOM", **{f: 0 for f in others})
    today, tomorrow = order(d, boxes=50), order(d, boxes=50, deliver_on=day(1))
    d.post("/api/orders/confirm-pending")
    plan(d)
    d.post("/api/dispatch", json={"option": "B", "day": day(1)})
    o = orders(d)
    assert o[today]["status"] == o[tomorrow]["status"] == "PLANNED"
    extra = order(d, boxes=10)
    d.post("/api/orders/confirm-pending")
    assert d.post("/api/dispatch", json={"option": "B"}).status_code == 422  # today's 50 are gone
    assert orders(d)[extra]["status"] in ("CONFIRMED", "UNSERVED")


def test_changing_an_order(make):
    d, b = make(), make("buyer@demo.local")
    only(d)
    i = order(b)
    path = f"/api/orders/{i}/details"
    assert b.patch(path, json={"boxes": 55, "deliver_on": day(3)}).status_code == 200
    o = orders(d)[i]
    assert (o["boxes"], o["deliver_on"], o["max_lead_time_h"]) == (55, day(3), 48)
    assert b.patch(path, json={"deliver_on": None}).status_code == 200 and orders(d)[i]["deliver_on"] is None
    assert b.patch(path, json={"boxes": 0}).status_code == 422
    assert b.patch(path, json={"deliver_on": day(-1)}).status_code == 422
    d.post("/api/orders/confirm-pending")
    assert b.patch(path, json={"boxes": 60}).status_code == 403
    assert d.patch(path, json={"boxes": 60}).status_code == 200
    plan(d)
    assert d.patch(path, json={"boxes": 70}).status_code == 422
    other = d.post("/api/orders/new", json={"customer_id": "C002", "sku_id": "SKU_TOM", "boxes": 5}).json()["id"]
    assert b.patch(f"/api/orders/{other}/details", json={"boxes": 6}).status_code == 404
    assert make("driver@demo.local").patch(path, json={"boxes": 6}).status_code == 403


def test_run_a_day_on_data_typed_in(make):
    d = make()
    assert d.post("/api/import/blank", json={"confirm": "yes"}).status_code == 422
    assert d.post("/api/import/blank", json={"confirm": "clear"}).status_code == 200
    assert d.get("/api/setup/farms").json() == [] and d.get("/api/orders").json() == []
    users = {u["email"]: u for u in d.get("/api/users").json()}
    assert not users["buyer@demo.local"]["active"] and users["driver@demo.local"]["active"]
    farm = d.post("/api/setup/farms", json={"farm_name": "Kea Farm", "state": "Pahang", "lat": 4.5, "lon": 101.41}).json()["farm_id"]
    sku = d.post("/api/setup/products", json={"sku_name": "Broccoli", "cold_required": True, "shelf_life_cold_h": 120,
                                              "shelf_life_ambient_h": 24}).json()["sku_id"]
    supply(d, sku, **{farm: 200})
    shop = d.post("/api/customers", json={"customer_name": "Ipoh Mart", "state": "Perak", "lat": 4.6, "lon": 101.08}).json()["customer_id"]
    for option in "ABC":
        assert d.get(f"/api/plan?option={option}").status_code == 200
    d.post("/api/orders/new", json={"customer_id": shop, "sku_id": sku, "boxes": 30})
    d.post("/api/orders/confirm-pending")
    p = plan(d)
    assert len(p["runs"]) == 1 and p["runs"][0]["cold"]
    assert d.post("/api/import/blank", json={"confirm": "CLEAR"}).status_code == 422  # a truck is planned
    # The database keeps the empty start: a restart must not bring the sample data back
    import main
    importlib.reload(main)
    assert [f["farm_id"] for f in make().get("/api/setup/farms").json()] == [farm]


def test_setup_lists_check_what_is_typed(make):
    d = make()
    r = d.post("/api/setup/farms", json={"farm_name": "Nowhere", "lat": 95, "lon": 101})
    assert r.status_code == 422 and "lat" in r.json()["detail"]
    assert d.post("/api/setup/farms", json={"farm_name": "  ", "lat": 4, "lon": 101}).status_code == 422
    v = d.get("/api/setup/vehicle-types").json()[0]
    assert d.post("/api/setup/vehicle-types", json=v).status_code == 404  # the types are fixed
    assert d.put(f"/api/setup/vehicle-types/{v['vehicle_type_id']}", json={**v, "capacity_boxes": 77}).json()["capacity_boxes"] == 77
    assert d.put("/api/setup/farms/NOPE", json={"farm_name": "A", "lat": 4, "lon": 101}).status_code == 404
    assert d.get("/api/setup/users").status_code == 404
    farm = make("farm@demo.local")
    assert farm.get("/api/setup/farms").status_code == farm.put("/api/settings", json={"fuel_price_rm": 3}).status_code == 403


def test_diesel_price_changes_the_cost(make):
    d = make()
    before = d.get("/api/compare").json()["options"]["B"]["cost_rm"]
    assert d.put("/api/settings", json={"fuel_price_rm": 4.1}).status_code == 200
    assert d.get("/api/compare").json()["options"]["B"]["cost_rm"] > before
    assert d.get("/api/scenarios").json()["scenarios"][0]["fuel_price_rm"] == 4.1
    assert d.put("/api/settings", json={"fuel_price_rm": 0}).status_code == 422


def test_first_account_needs_the_code_and_works_once(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'new.db'}")
    import main
    importlib.reload(main)
    sign_in(TestClient(main.app))  # a try-out with demo accounts, then the real start
    monkeypatch.setenv("GREENLOGISTICS_DEMO_USERS", "0")
    importlib.reload(main)
    c = TestClient(main.app)
    assert c.get("/api/status").json()["needs_setup"]
    assert c.post("/api/auth/login", json={"email": "dispatcher@demo.local", "password": "greenlogistics"}).status_code == 401
    me = {"name": "Ali", "email": "ali@coop.my", "password": "a-long-password"}
    assert c.post("/api/auth/setup", json={**me, "code": "wrong"}).status_code == 403
    r = c.post("/api/auth/setup", json={**me, "code": main.SETUP_CODE.lower()})
    assert r.status_code == 200 and r.json()["user"]["role"] == "dispatcher"
    assert not c.get("/api/status").json()["needs_setup"]
    assert c.post("/api/auth/setup", json={**me, "email": "eve@x.my", "code": main.SETUP_CODE}).status_code == 403


def test_setup_is_closed_when_demo_accounts_are_on(make):
    import main
    make()
    r = TestClient(main.app).post("/api/auth/setup", json={"code": main.SETUP_CODE, "name": "E", "email": "e@x.my", "password": "12345678"})
    assert r.status_code == 403


def test_setup_stops_after_too_many_wrong_codes(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'guess.db'}")
    monkeypatch.setenv("GREENLOGISTICS_DEMO_USERS", "0")
    import main
    importlib.reload(main)
    c = TestClient(main.app)
    body = {"code": "nope", "name": "Eve", "email": "eve@x.my", "password": "a-long-password"}
    assert [c.post("/api/auth/setup", json=body).status_code for _ in range(21)] == [403] * 20 + [429]


def test_taps_sent_late_keep_their_time(make):
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    run = plan(d)["runs"][0]
    import main
    with main.Session() as s:  # planned three hours ago
        s.query(main.models.DispatchRun).update({"updated_at": main.models.utcnow() - timedelta(hours=3)})
        s.commit()
    now = datetime.now(timezone.utc)
    left, arrived = now - timedelta(hours=2), now - timedelta(minutes=30)
    path = f"/api/runs/{run['id']}"
    for _ in range(2):  # the first answer got lost, so the phone sends it again
        r = d.patch(path, json={"status": "DISPATCHED", "at": left.isoformat()}).json()
        assert datetime.fromisoformat(r["departed_at"]) == left
    done = d.post(f"{path}/stops/0/delivered", json={"at": arrived.isoformat()}).json()
    assert done["status"] == "COMPLETED" and datetime.fromisoformat(done["stops"][0]["delivered_at"]) == arrived
    o = next(o for o in orders(d).values() if o["status"] == "DELIVERED")
    assert datetime.fromisoformat(o["delivered_at"]) == arrived


def test_a_wrong_phone_clock_is_not_believed(make):
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    run = plan(d)["runs"][0]
    path = f"/api/runs/{run['id']}"
    r = d.patch(path, json={"status": "DISPATCHED", "at": "2020-01-01T00:00:00Z"}).json()
    now = datetime.now(timezone.utc)
    assert now - datetime.fromisoformat(r["departed_at"]) < timedelta(minutes=1)
    done = d.post(f"{path}/stops/0/delivered", json={"at": "2099-01-01T00:00:00Z"}).json()
    assert datetime.fromisoformat(done["stops"][0]["delivered_at"]) <= datetime.now(timezone.utc)


def test_plans_from_before_delivery_days_keep_their_day(make, tmp_path):
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    p = plan(d)
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    root = Path(__file__).resolve().parent.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    command.downgrade(cfg, "0005")
    command.upgrade(cfg, "head")
    again = d.get(f"/api/dispatch/{p['id']}").json()
    assert again["for_day"] == day(0) and [r["for_day"] for r in again["runs"]] == [day(0)] * len(p["runs"])
