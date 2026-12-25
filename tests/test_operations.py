"""The days that don't go to plan: no truck, a plan undone, a shop that's closed, half an order, a cancelled order on a
truck, a hub that hasn't received its boxes. Plus the report and forecast built from what happened."""

import csv
import importlib
import io
import sqlite3
from collections import defaultdict
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in


@pytest.fixture
def make(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'ops.db'}")
    import main
    importlib.reload(main)
    return lambda email="dispatcher@demo.local": sign_in(TestClient(main.app), email)


def orders(c):
    return {o["id"]: o for o in c.get("/api/orders").json()}


def only(d, *wanted):
    """Cancel the sample orders and place just these (customer, sku, boxes); returns their ids, confirmed."""
    import main
    with main.Session() as s:
        s.query(main.models.Order).update({"status": "CANCELLED"})
        s.commit()
    main.reload_data()
    ids = [d.post("/api/orders/new", json={"customer_id": c, "sku_id": k, "boxes": n}).json()["id"] for c, k, n in wanted]
    d.post("/api/orders/confirm-pending")
    return ids


def supply(d, sku, **farms):
    for farm, boxes in farms.items():
        assert d.patch("/api/farm/supply", json={"farm_id": farm, "sku_id": sku, "daily_capacity_boxes": boxes}).status_code == 200


def plan(d, option="B"):
    r = d.post("/api/dispatch", json={"option": option})
    assert r.status_code == 200, r.text
    return r.json()


def send(d, run):
    r = d.patch(f"/api/runs/{run['id']}", json={"status": "DISPATCHED"})
    assert r.status_code == 200, r.text
    return r.json()


def complete(d, run):
    return d.patch(f"/api/runs/{run['id']}", json={"status": "COMPLETED"}).json()


def finish_everything(d, plan_id):
    for _ in range(60):
        sent = d.post(f"/api/dispatch/{plan_id}/send").json()["sent"]
        rolling = [r for r in d.get(f"/api/dispatch/{plan_id}").json()["runs"] if r["status"] == "DISPATCHED"]
        for r in rolling:
            complete(d, r)
        if not sent and not rolling:
            return
    raise AssertionError("runs never finished")


def test_run_without_a_truck_can_get_one(make):
    d = make()
    for t in d.get("/api/trucks").json():
        if t["vehicle_type_id"] == "VAN_AMB":
            d.patch(f"/api/trucks/{t['truck_id']}", json={"status": "MAINTENANCE"})
    only(d, ("C001", "SKU_TOM", 40))
    run = plan(d)["runs"][0]
    assert run["vehicle_type_id"] == "VAN_AMB" and run["truck_id"] is None
    assert "no truck" in d.patch(f"/api/runs/{run['id']}", json={"status": "DISPATCHED"}).json()["detail"]
    assert "isn't available" in d.put(f"/api/runs/{run['id']}/truck", json={"truck_id": "VAN 101"}).json()["detail"]
    assert d.put(f"/api/runs/{run['id']}/truck", json={"truck_id": "NOPE"}).status_code == 422
    # A bigger truck will do, and the cost follows the truck
    out = d.put(f"/api/runs/{run['id']}/truck", json={"truck_id": "LRY 201"}).json()
    assert out["truck_id"] == "LRY 201" and out["vehicle_type_id"] == "LORRY_AMB" and out["cost_rm"] > run["cost_rm"]
    send(d, run)
    assert d.put(f"/api/runs/{run['id']}/truck", json={"truck_id": None}).status_code == 422  # it has left


def test_cold_and_oversized_loads_refuse_the_wrong_truck(make):
    d = make()
    only(d, ("C001", "SKU_LET", 40), ("C001", "SKU_TOM", 300))
    runs = plan(d)["runs"]
    cold, warm = next(r for r in runs if r["cold"]), next(r for r in runs if not r["cold"])
    assert "stay cold" in d.put(f"/api/runs/{cold['id']}/truck", json={"truck_id": "LRY 201"}).json()["detail"]
    assert "takes 150 boxes" in d.put(f"/api/runs/{warm['id']}/truck", json={"truck_id": "VAN 101"}).json()["detail"]


def test_undo_a_plan_until_a_truck_leaves(make):
    d = make()
    ids = only(d, ("C001", "SKU_TOM", 40), ("C002", "SKU_CAB", 30))
    p = plan(d)
    assert d.delete(f"/api/dispatch/{p['id']}").status_code == 200
    assert {orders(d)[i]["status"] for i in ids} == {"CONFIRMED"}
    assert d.get("/api/dispatch/latest").json() is None and d.get("/api/runs/open").json() == []
    p = plan(d)
    send(d, p["runs"][0])
    assert "already left" in d.delete(f"/api/dispatch/{p['id']}").json()["detail"]


def test_second_plan_of_the_day_cant_sell_the_same_harvest(make):
    d = make()
    supply(d, "SKU_STR", F_CH01=100, F_GT01=0)
    first, = only(d, ("C001", "SKU_STR", 80))
    p1 = plan(d)
    second = d.post("/api/orders/new", json={"customer_id": "C002", "sku_id": "SKU_STR", "boxes": 50}).json()["id"]
    d.post("/api/orders/confirm-pending")
    assert d.get("/api/dispatch/preview").json()["options"]["B"]["unserved_boxes"] == 30
    plan(d)
    o = orders(d)
    assert o[second]["status"] == "PLANNED" and o[second]["boxes"] == 20
    rest = o[max(o)]
    assert rest["status"] == "UNSERVED" and rest["boxes"] == 30 and rest["note"] == "Not enough supply"
    assert rest["customer_id"] == "C002" and rest["max_lead_time_h"] == o[second]["max_lead_time_h"]
    # The farm still sees the first plan's truck, which hasn't left
    today = make("farm@demo.local").get("/api/site/today").json()
    assert {ln["plan_id"] for ln in today["loads"]} >= {p1["id"]} and len(today["loads"]) == 2
    # Nothing left: planning says so instead of making an empty plan
    d.patch(f"/api/orders/{rest['id']}", json={"status": "CONFIRMED"})
    assert "supply left" in d.post("/api/dispatch", json={"option": "B"}).json()["detail"]
    assert orders(d)[first]["status"] == "PLANNED"


def test_failed_stop_can_be_tried_again(make):
    d, buyer = make(), make("buyer@demo.local")
    oid, other = only(d, ("C001", "SKU_TOM", 40), ("C002", "SKU_TOM", 20))
    p = plan(d)
    for run in p["runs"]:
        send(d, run)
        for i, st in enumerate(run["stops"]):
            path = f"/api/runs/{run['id']}/stops/{i}"
            if st["customer_id"] == "C001":
                assert d.post(f"{path}/failed", json={"reason": "  "}).status_code == 422
                d.post(f"{path}/failed", json={"reason": "Shop was closed"})
            else:
                out = d.post(f"{path}/delivered", json={"received_by": "Aminah"}).json()
                assert out["stops"][i]["received_by"] == "Aminah"
    assert all(r["status"] == "COMPLETED" for r in d.get(f"/api/dispatch/{p['id']}").json()["runs"])
    o = orders(d)
    assert o[oid]["status"] == "FAILED" and o[oid]["note"] == "Shop was closed"
    assert o[other]["status"] == "DELIVERED" and o[other]["delivered_at"]
    assert orders(buyer)[oid]["note"] == "Shop was closed"
    assert d.patch(f"/api/orders/{oid}", json={"status": "CONFIRMED"}).status_code == 200
    assert orders(d)[oid]["note"] is None
    finish_everything(d, plan(d)["id"])
    assert orders(d)[oid]["status"] == "DELIVERED"


@pytest.mark.parametrize("fails_first", [True, False])
def test_half_delivered_order_is_split(make, fails_first):
    d = make()
    supply(d, "SKU_CAB", F_CH02=60, F_AH01=60)  # two farms, so two trucks for one order
    oid, = only(d, ("C001", "SKU_CAB", 100))
    runs = plan(d)["runs"]
    assert len(runs) == 2
    for r in runs:
        send(d, r)
    if fails_first:
        d.post(f"/api/runs/{runs[1]['id']}/stops/0/failed", json={"reason": "Boxes were damaged or spoiled"})
        assert orders(d)[max(orders(d))]["status"] == "FAILED"  # known at once, not when the other truck arrives
        assert orders(d)[oid]["status"] == "DISPATCHED"
        d.post(f"/api/runs/{runs[0]['id']}/stops/0/delivered")
    else:
        d.post(f"/api/runs/{runs[0]['id']}/stops/0/delivered")
        o = orders(d)
        assert (o[oid]["status"], o[oid]["boxes"]) == ("DISPATCHED", runs[1]["boxes"])  # the other truck is still coming
        assert (o[max(o)]["status"], o[max(o)]["split_from"]) == ("DELIVERED", oid)  # and this shows what came already
        d.post(f"/api/runs/{runs[1]['id']}/stops/0/failed", json={"reason": "Boxes were damaged or spoiled"})
    assert {(o["status"], o["boxes"]) for o in orders(d).values() if o["status"] != "CANCELLED"} == {("DELIVERED", runs[0]["boxes"]), ("FAILED", runs[1]["boxes"])}


@pytest.mark.parametrize("option", ["A", "B", "C"])
def test_cancelling_a_planned_order_unloads_it_everywhere(make, option):
    d = make()
    if option == "C":  # make the hub worth opening
        import main
        with main.Session() as s:
            s.query(main.models.Hub).filter_by(hub_id="H_CH").update({"fixed_cost_rm": 0, "handling_rm_per_box": 0})
            s.commit()
        main.reload_data()
    d.post("/api/orders/confirm-pending")
    p = plan(d, option)
    if option == "C":
        assert any(r["leg"] == "linehaul" for r in p["runs"])

    def totals():
        runs = d.get(f"/api/dispatch/{p['id']}").json()["runs"]
        at_stops, picked, sent, into_hub = defaultdict(float), defaultdict(float), 0.0, 0.0
        for r in runs:
            assert r["boxes"] == pytest.approx(sum(s["boxes"] for s in r["stops"]))
            assert all(s["boxes"] == pytest.approx(sum(ln["boxes"] for ln in s["lines"])) for s in r["stops"])
            for x in r["pickups"]:
                for ln in x["lines"]:
                    picked[ln["sku_id"]] += ln["boxes"]
            if r["leg"] == "linehaul":
                into_hub += r["boxes"]
                continue
            sent += r["boxes"] if r["leg"] == "lastmile" else 0
            for s in r["stops"]:
                for ln in s["lines"]:
                    at_stops[ln["sku_id"]] += ln["boxes"]
        assert into_hub == pytest.approx(sent)
        assert dict(at_stops) == pytest.approx({k: v for k, v in picked.items() if v})  # farms pack what customers get
        return sum(at_stops.values()), sum(r["km"] for r in runs), sum(r["cost_rm"] for r in runs)

    before = totals()
    gone = [o for o in orders(d).values() if o["status"] == "PLANNED" and o["customer_id"] in ("C001", "C007")]
    assert gone
    for o in gone:
        r = d.patch(f"/api/orders/{o['id']}", json={"status": "CANCELLED"})
        assert r.status_code == 200, r.text
    after = totals()
    assert before[0] - after[0] == pytest.approx(sum(o["boxes"] for o in gone))
    assert after[1] < before[1] and after[2] < before[2]
    assert not any(s["customer_id"] in ("C001", "C007") for r in d.get(f"/api/dispatch/{p['id']}").json()["runs"] for s in r["stops"])
    finish_everything(d, p["id"])
    assert "PLANNED" not in {o["status"] for o in orders(d).values()}


def hub_plan(d):
    import main
    with main.Session() as s:
        s.query(main.models.Hub).filter_by(hub_id="H_CH").update({"fixed_cost_rm": 0, "handling_rm_per_box": 0})
        s.commit()
    main.reload_data()
    d.post("/api/orders/confirm-pending")
    return plan(d, "C")


def test_hub_receives_then_sends_and_the_buyer_can_follow(make):
    d, hub = make(), make("hub@demo.local")
    p = hub_plan(d)
    inbound = [r for r in p["runs"] if r["leg"] == "linehaul"]
    outbound = [r for r in p["runs"] if r["leg"] == "lastmile"]
    assert inbound and outbound
    out = outbound[0]
    oid = out["stops"][0]["order_ids"][0]
    assert "haven't reached" in hub.patch(f"/api/runs/{out['id']}", json={"status": "DISPATCHED"}).json()["detail"]
    assert orders(d)[oid]["tracking"]["stage"] is None
    # The hub checks trucks in, but doesn't send them from the farm, and can't touch other sites' runs
    assert hub.patch(f"/api/runs/{inbound[0]['id']}", json={"status": "DISPATCHED"}).status_code == 403
    direct = next((r for r in p["runs"] if r["leg"] == "direct"), None)
    if direct:
        assert hub.patch(f"/api/runs/{direct['id']}", json={"status": "DISPATCHED"}).status_code == 404
    for i, r in enumerate(inbound):
        send(d, r)
        if i == 0 and r["cold"] == out["cold"] and orders(d)[oid]["sku_id"] in {ln["sku_id"] for ln in r["stops"][-1]["lines"]}:
            assert orders(d)[oid]["tracking"]["stage"] == "TO_HUB"
            assert "already left the farm" in d.patch(f"/api/orders/{oid}", json={"status": "CANCELLED"}).json()["detail"]
        assert hub.patch(f"/api/runs/{r['id']}", json={"status": "COMPLETED"}).status_code == 200
    assert orders(d)[oid]["tracking"]["stage"] == "AT_HUB"
    assert hub.patch(f"/api/runs/{out['id']}", json={"status": "DISPATCHED"}).status_code == 200
    t = orders(d)[oid]["tracking"]
    assert t["eta"] and t["truck_id"] == out["truck_id"]
    assert hub.patch(f"/api/runs/{out['id']}", json={"status": "COMPLETED"}).status_code == 403  # the driver delivers


def test_most_perishable_runs_leave_first(make):
    d = make()
    d.post("/api/orders/confirm-pending")
    runs = plan(d)["runs"]
    slack = [r["leave_within_h"] for r in runs]
    assert slack == sorted(slack) and None not in slack
    for r in runs:
        for s in r["stops"]:
            assert s["deadline_h"] <= s["lead_time_h"]
            assert r["leave_within_h"] <= s["deadline_h"] - s["arrival_h"] + 0.1


def test_import_waits_for_open_runs_and_never_reuses_order_ids(make):
    d = make()
    d.post("/api/orders/confirm-pending")
    p = plan(d)
    r = d.post("/api/import/sample")
    assert r.status_code == 422 and "undo the plan" in r.json()["detail"]
    finish_everything(d, p["id"])
    delivered = {i for i, o in orders(d).items() if o["status"] == "DELIVERED"}
    week = d.get("/api/compare").json()["options"]["B"]
    assert d.post("/api/import/sample").status_code == 200
    now = orders(d)
    assert {i for i, o in now.items() if o["status"] == "DELIVERED"} == delivered  # history stays
    assert min(i for i, o in now.items() if o["status"] == "PENDING") > max(delivered)
    # A re-import is a new week: last week's deliveries don't count twice in what-ifs
    again = d.get("/api/compare").json()["options"]["B"]
    assert again["boxes"] + again["unserved_boxes"] == week["boxes"] + week["unserved_boxes"]


def test_what_if_forgets_deliveries_older_than_a_week(make):
    import main
    d = make()
    d.post("/api/orders/confirm-pending")
    finish_everything(d, plan(d)["id"])
    assert d.get("/api/compare").json()["options"]["B"]["boxes"] > 0
    with main.Session() as s:
        s.query(main.models.Order).update({"delivered_at": main.models.utcnow() - timedelta(days=8)})
        s.commit()
    main.reload_data()
    assert d.get("/api/compare").json()["options"]["B"]["boxes"] == 0


def test_report_counts_finished_plans_and_savings(make):
    d = make()
    empty = d.get("/api/reports/results").json()
    assert empty["totals"]["plans"] == 0 and empty["totals"]["on_time_pct"] is None
    a = d.get("/api/compare").json()["options"]["A"]
    d.post("/api/orders/confirm-pending")
    p = plan(d)
    assert d.get("/api/reports/results?weeks=4").json()["plans_open"] == 1
    finish_everything(d, p["id"])
    r = d.get("/api/reports/results?weeks=4").json()
    assert r["plans_open"] == 0 and r["totals"]["plans"] == 1
    assert r["totals"]["boxes"] == p["summary"]["boxes"] and r["totals"]["on_time_pct"] == 100
    assert r["totals"]["cost_rm"] == pytest.approx(p["summary"]["cost_rm"], abs=1)
    assert r["direct"]["cost_rm"] == pytest.approx(a["cost_rm"], abs=1)
    assert r["saved"]["cost_rm"] == pytest.approx(a["cost_rm"] - p["summary"]["cost_rm"], abs=1) and r["saved"]["cost_rm"] > 0
    assert sum(c["boxes"] for c in r["by_customer"]) == r["totals"]["boxes"] == sum(f["boxes"] for f in r["by_farm"])
    assert d.get("/api/reports/results?weeks=0").status_code == 422


def test_late_deliveries_count_as_late(make):
    import main
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    p = plan(d)
    send(d, p["runs"][0])
    with main.Session() as s:
        s.query(main.models.DispatchRun).update({"departed_at": main.models.utcnow() - timedelta(hours=72)})
        s.commit()
    complete(d, p["runs"][0])
    assert d.get("/api/reports/results").json()["totals"]["on_time_pct"] == 0


def test_csv_download_is_safe_to_open_in_a_spreadsheet(make):
    d = make()
    d.patch("/api/customers/C001", json={"customer_name": "=HYPERLINK(\"http://x\")"})
    only(d, ("C001", "SKU_TOM", 40), ("C002", "SKU_CAB", 10))
    finish_everything(d, plan(d)["id"])
    r = d.get("/api/reports/deliveries.csv?weeks=4")
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert len(rows) == 2 and {x["Result"] for x in rows} == {"Delivered"}
    assert any(x["Customer"].startswith("'=") for x in rows)


def test_forecast_weights_recent_weeks_and_splits_by_farm(make):
    import main
    d, farm = make(), make("farm@demo.local")
    ids = only(d, ("C001", "SKU_STR", 100), ("C001", "SKU_STR", 40))
    with main.Session() as s:
        s.query(main.models.Order).filter_by(id=ids[1]).update({"created_at": main.models.utcnow() - timedelta(days=10)})
        s.commit()
    f = d.get("/api/forecast").json()
    row = next(p for p in f["products"] if p["sku_id"] == "SKU_STR")
    assert f["weeks_used"] == 2 and row["history"] == [40, 100]
    assert row["expected"] == 80  # (2 x 100 + 1 x 40) / 3
    assert {x["farm_id"]: x["boxes"] for x in row["farms"]} == {"F_CH01": 52, "F_GT01": 28}  # 520 and 280 a day
    assert next(p for p in d.get("/api/forecast?extra_pct=50").json()["products"] if p["sku_id"] == "SKU_STR")["expected"] == 120
    mine = farm.get("/api/forecast").json()["products"]
    assert {x["farm_id"] for p in mine for x in p["farms"]} == {"F_CH01"} and len(mine) == 3


def test_upgrade_keeps_plans_made_by_the_previous_version(monkeypatch, tmp_path):
    """A database from before this version, with a run on the road, keeps working after the upgrade."""
    path = tmp_path / "old.db"
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    import main
    importlib.reload(main)
    d = sign_in(TestClient(main.app))
    only(d, ("C001", "SKU_TOM", 40))
    p = plan(d)
    send(d, p["runs"][0])
    from alembic import command
    from alembic.config import Config
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "migrations"))
    command.downgrade(cfg, "0004")
    with sqlite3.connect(path) as db:  # old runs and plans had none of the new details
        import json
        stops = json.loads(db.execute("select stops from dispatch_runs").fetchone()[0])
        old = [{k: v for k, v in s.items() if k not in ("drive_h", "deadline_h")} for s in stops]
        db.execute("update dispatch_runs set stops = ?", (json.dumps(old),))
        summary = json.loads(db.execute("select summary from dispatch_plans").fetchone()[0])
        summary.pop("direct")
        db.execute("update dispatch_plans set summary = ?", (json.dumps(summary),))
    importlib.reload(main)
    d = sign_in(TestClient(main.app))
    assert any(o["status"] == "DISPATCHED" and o["tracking"]["eta"] is None for o in orders(d).values())
    assert complete(d, p["runs"][0])["status"] == "COMPLETED"
    r = d.get("/api/reports/results").json()
    assert r["totals"]["boxes"] == 40 and r["totals"]["co2_kg"] > 0 and r["plans_compared"] == 0
