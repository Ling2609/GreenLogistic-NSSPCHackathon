import importlib

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in


@pytest.fixture
def make(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'life.db'}")
    import main
    importlib.reload(main)
    return lambda email="dispatcher@demo.local": sign_in(TestClient(main.app), email)


def statuses(c):
    out = {}
    for o in c.get("/api/orders").json():
        out[o["status"]] = out.get(o["status"], 0) + 1
    return out


def test_order_moves_from_pending_to_delivered(make):
    d = make()
    assert statuses(d) == {"PENDING": 54}
    assert d.post("/api/dispatch", json={"option": "B"}).status_code == 422  # nothing confirmed yet
    assert d.post("/api/orders/confirm-pending").json()["confirmed"] == 54
    plan = d.post("/api/dispatch", json={"option": "B"}).json()
    assert plan["runs"] and all(r["status"] == "PLANNED" for r in plan["runs"])
    assert statuses(d) == {"PLANNED": 54}
    assert any(r["truck_id"] for r in plan["runs"])  # demo fleet handed out
    for r in plan["runs"]:
        assert d.patch(f"/api/runs/{r['id']}", json={"status": "COMPLETED"}).status_code == 422  # must dispatch first
    # Each truck goes out once at a time; its other runs wait for it to come back
    first = d.post(f"/api/dispatch/{plan['id']}/send").json()
    assert first["sent"] == len({r["truck_id"] for r in plan["runs"]}) and "still out" in first["held"][0]
    assert set(statuses(d)) == {"PLANNED", "DISPATCHED"}
    for _ in plan["runs"]:
        for r in d.get("/api/runs/open").json():
            if r["status"] == "DISPATCHED":
                assert d.patch(f"/api/runs/{r['id']}", json={"status": "COMPLETED"}).status_code == 200
        if not d.post(f"/api/dispatch/{plan['id']}/send").json()["sent"]:
            break
    assert set(statuses(d)) == {"DELIVERED"}  # an order that came on two trucks is two deliveries
    assert d.get("/api/dispatch/latest").json()["id"] == plan["id"]


def test_hub_plan_delivers_only_when_last_mile_completes(make):
    d = make()
    d.post("/api/orders/confirm-pending")
    plan = d.post("/api/dispatch", json={"option": "C", "scenario": "S4"}).json()
    legs = {r["leg"] for r in plan["runs"]}
    if "linehaul" in legs:
        for r in plan["runs"]:
            if r["leg"] == "linehaul":
                d.patch(f"/api/runs/{r['id']}", json={"status": "DISPATCHED"})
                d.patch(f"/api/runs/{r['id']}", json={"status": "COMPLETED"})
        assert "DELIVERED" not in statuses(d)


def test_cancelled_orders_leave_the_plan(make):
    d = make()
    orders = d.get("/api/orders").json()
    first = orders[0]["id"]
    assert d.patch(f"/api/orders/{first}", json={"status": "CANCELLED"}).json()["status"] == "CANCELLED"
    before = d.get("/api/compare").json()["options"]["B"]["boxes"]
    assert before < sum(o["boxes"] for o in orders)
    # A cancel made by mistake can be undone: the order comes back as confirmed and rejoins the plans
    assert d.patch(f"/api/orders/{first}", json={"status": "CONFIRMED"}).json()["status"] == "CONFIRMED"
    assert d.get("/api/compare").json()["options"]["B"]["boxes"] > before
    assert d.patch(f"/api/orders/{first}", json={"status": "DELIVERED"}).status_code == 422  # only dispatching delivers


def test_buyer_can_cancel_own_pending_only(make):
    d = make()
    b = make("buyer@demo.local")
    mine = b.get("/api/orders").json()
    assert b.patch(f"/api/orders/{mine[0]['id']}", json={"status": "CONFIRMED"}).status_code == 403
    assert b.patch(f"/api/orders/{mine[0]['id']}", json={"status": "CANCELLED"}).status_code == 200
    someone_else = next(o for o in d.get("/api/orders").json() if o["customer_id"] != "C001")
    assert b.patch(f"/api/orders/{someone_else['id']}", json={"status": "CANCELLED"}).status_code == 404


def test_fleet_and_driver_runs(make):
    d = make()
    trucks = d.get("/api/trucks").json()
    assert len(trucks) == 5
    r = d.post("/api/trucks", json={"truck_id": "jqa 9", "vehicle_type_id": "VAN_AMB"})
    assert r.status_code == 200 and r.json()["truck_id"] == "JQA 9"
    assert d.post("/api/trucks", json={"truck_id": "JQA 9", "vehicle_type_id": "VAN_AMB"}).status_code == 422
    assert d.patch("/api/trucks/JQA 9", json={"status": "MAINTENANCE"}).json()["status"] == "MAINTENANCE"
    assert d.patch("/api/trucks/JQA 9", json={"status": "BROKEN"}).status_code == 422

    d.post("/api/orders/confirm-pending")
    plan = d.post("/api/dispatch", json={"option": "B"}).json()
    assert all(r["truck_id"] != "JQA 9" for r in plan["runs"])  # trucks in maintenance get no runs
    drv = make("driver@demo.local")
    runs = drv.get("/api/runs/mine").json()
    assert runs and all(r["truck_id"] == "RFR 301" for r in runs)
    assert drv.patch(f"/api/runs/{runs[0]['id']}", json={"status": "DISPATCHED"}).status_code == 200
    other = next(r for r in plan["runs"] if r["truck_id"] != "RFR 301")
    assert drv.patch(f"/api/runs/{other['id']}", json={"status": "DISPATCHED"}).status_code == 404


def test_driver_delivers_stop_by_stop(make):
    d = make()
    d.post("/api/orders/confirm-pending")
    d.post("/api/dispatch", json={"option": "B"})
    drv = make("driver@demo.local")
    run = max(drv.get("/api/runs/mine").json(), key=lambda r: len(r["stops"]))
    assert all(s["name"] and not s["delivered"] for s in run["stops"])  # customer names for the driver
    path = f"/api/runs/{run['id']}/stops"
    assert drv.post(f"{path}/0/delivered").status_code == 422  # start the run first
    drv.patch(f"/api/runs/{run['id']}", json={"status": "DISPATCHED"})
    assert drv.post(f"{path}/99/delivered").status_code == 422
    first = run["stops"][0]["order_ids"]
    out = drv.post(f"{path}/0/delivered").json()
    assert out["stops"][0]["delivered"] and out["stops"][0]["delivered_at"]
    # Everything this stop carried is delivered; an order with boxes on another truck stays open with just those
    orders = {o["id"]: o for o in d.get("/api/orders").json()}
    here = out["stops"][0]["order_ids"]
    assert all(orders[i]["status"] == "DELIVERED" for i in here)
    assert sum(orders[i]["boxes"] for i in here) == run["stops"][0]["boxes"]
    assert all(i in here or orders[i]["status"] == "DISPATCHED" or orders[i]["status"] == "PLANNED" for i in first)
    for i in range(1, len(run["stops"])):
        out = drv.post(f"{path}/{i}/delivered").json()
    assert out["status"] == "COMPLETED"  # last stop completes the run
    again = drv.post(f"{path}/0/delivered")  # a phone that lost the answer sends the same tap again
    assert again.status_code == 200 and again.json() == out
    assert drv.post(f"{path}/0/failed", json={"reason": "Shop was closed"}).status_code == 422  # but it can't change the outcome
