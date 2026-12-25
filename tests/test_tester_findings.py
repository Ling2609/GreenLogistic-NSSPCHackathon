"""What five independent testers broke: two people at once, late reports from phones, imports, odd workbooks, retries."""

import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pandas as pd
import pytest

from engine.data import SHEETS, load_dataset
from test_operations import complete, make, only, orders, plan, send, supply  # noqa: F401 (make is a fixture)

SAMPLE = "data/sample"


def live(d):
    return sorted((o["status"], o["boxes"]) for o in orders(d).values() if o["status"] != "CANCELLED")


def truck(d, plate, vtype="REEFER_TRK", email=None):
    driver = next((u["id"] for u in d.get("/api/users").json() if u["email"] == email), None)
    assert d.post("/api/trucks", json={"truck_id": plate, "vehicle_type_id": vtype, "driver_id": driver}).status_code == 200


# ---------- Two people at once ----------

def test_two_dispatches_at_once_plan_every_order_once(make):
    d = make()
    only(d, ("C001", "SKU_TOM", 40), ("C002", "SKU_TOM", 30))
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: d.post("/api/dispatch", json={"option": "B"}).status_code, range(2)))
    assert sorted(answers) == [200, 422]
    plans = d.get("/api/dispatch/open").json()
    assert sum(s["boxes"] for p in plans for r in p["runs"] for s in r["stops"]) == 70


def test_taps_at_the_same_moment_are_all_kept(make):
    d = make()
    only(d, *[(f"C{i:03d}", "SKU_TOM", 5) for i in range(1, 13)])
    run = max(plan(d)["runs"], key=lambda r: len(r["stops"]))
    assert len(run["stops"]) > 1
    send(d, run)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: d.post(f"/api/runs/{run['id']}/stops/{i}/delivered").status_code, range(len(run["stops"]))))
    assert set(codes) == {200}
    after = next(r for r in d.get(f"/api/dispatch/{run['plan_id']}").json()["runs"] if r["id"] == run["id"])
    assert after["status"] == "COMPLETED" and all(s["delivered"] for s in after["stops"])


def test_an_order_sent_twice_is_added_once(make):
    d = make()
    body = {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 9, "request_id": "form-1"}
    first, again = (d.post("/api/orders/new", json=body).json()["id"] for _ in range(2))
    assert first == again
    assert d.post("/api/orders/new", json={**body, "request_id": "form-2"}).json()["id"] != first
    repeat = {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 9, "weekdays": [0, 1, 2, 3, 4, 5, 6], "request_id": "form-3"}
    first, again = (d.post("/api/repeat-orders", json=repeat).json() for _ in range(2))
    assert first["id"] == again["id"] and len(first["added_for"]) == 3


# ---------- Late reports ----------

def test_a_failed_order_replanned_isnt_delivered_by_the_old_truck(make):
    d = make()
    supply(d, "SKU_CAB", F_CH02=60, F_AH01=60)
    oid, = only(d, ("C001", "SKU_CAB", 100))
    a, b = plan(d)["runs"]
    for r in (a, b):
        send(d, r)
    d.post(f"/api/runs/{a['id']}/stops/0/failed", json={"reason": "Shop was closed"})
    failed = next(o for o in orders(d).values() if o["status"] == "FAILED")
    supply(d, "SKU_CAB", F_CH02=200, F_AH01=200)
    d.patch(f"/api/orders/{failed['id']}", json={"status": "CONFIRMED"})
    plan(d)
    d.post(f"/api/runs/{b['id']}/stops/0/delivered")
    assert orders(d)[failed["id"]]["status"] == "PLANNED"
    assert live(d) == sorted([("PLANNED", a["boxes"]), ("DELIVERED", b["boxes"])])


def test_a_late_tap_names_its_stop(make):
    d = make()
    ids = only(d, *[(f"C{i:03d}", "SKU_TOM", 5) for i in range(1, 13)])
    run = max(plan(d)["runs"], key=lambda r: len(r["stops"]))
    first, second = run["stops"][0], run["stops"][1]
    gone, = first["order_ids"]
    assert d.patch(f"/api/orders/{gone}", json={"status": "CANCELLED"}).status_code == 200
    send(d, run)
    path = f"/api/runs/{run['id']}/stops"
    # The phone still shows the cancelled shop first: its second stop moved up one place
    out = d.post(f"{path}/1/delivered", json={"key": second["key"]}).json()
    assert out["stops"][0]["customer_id"] == second["customer_id"] and out["stops"][0]["delivered"]
    r = d.post(f"{path}/0/delivered", json={"key": first["key"]})
    assert r.status_code == 422 and "changed this run" in r.json()["detail"]
    assert len(ids) == 12


def test_a_run_from_an_undone_plan_isnt_started(make):
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    old = plan(d)["runs"][0]
    d.delete(f"/api/dispatch/{old['plan_id']}")
    new = plan(d)["runs"][0]
    r = d.patch(f"/api/runs/{new['id']}", json={"status": "DISPATCHED", "keys": [s["key"] for s in old["stops"]]})
    assert r.status_code == 422
    assert d.patch(f"/api/runs/{new['id']}", json={"status": "DISPATCHED", "keys": [s["key"] for s in new["stops"]]}).status_code == 200


def test_boxes_sent_back_after_the_stop_was_marked_delivered(make):
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    run = plan(d, "A")["runs"][0]
    send(d, run)
    path = f"/api/runs/{run['id']}/stops/0/delivered"
    d.post(path)
    back = {"returned": {"SKU_TOM": 6}, "reason": "Wrong product"}
    for _ in range(2):  # the second is the same tap again
        assert d.post(path, json=back).status_code == 200
        assert live(d) == [("DELIVERED", 34), ("FAILED", 6)]
    assert d.post(path, json={**back, "returned": {"SKU_TOM": 7}}).status_code == 422


def test_whoever_started_a_run_finishes_it(make):
    d, drv = make(), make("driver@demo.local")
    only(d, ("C001", "SKU_TOM", 40), ("C002", "SKU_TOM", 40))
    truck(d, "A/B 1", email="driver@demo.local")  # a plate with a slash works too
    a, b = plan(d, "A")["runs"][:2]
    for r in (a, b):
        assert d.put(f"/api/runs/{r['id']}/truck", json={"truck_id": "A/B 1"}).status_code == 200
    assert drv.patch(f"/api/runs/{a['id']}", json={"status": "DISPATCHED"}).status_code == 200
    assert d.patch("/api/trucks/A%2FB%201", json={"driver_id": None}).status_code == 200
    assert [r["id"] for r in drv.get("/api/runs/mine").json()] == [a["id"]]
    assert drv.post(f"/api/runs/{a['id']}/stops/0/delivered").status_code == 200
    assert drv.patch(f"/api/runs/{b['id']}", json={"status": "DISPATCHED"}).status_code == 404


def test_runs_come_in_the_order_they_are_driven(make):
    import main
    d, drv = make(), make("driver@demo.local")
    tomorrow = (main.models.today() + timedelta(days=1)).isoformat()
    truck(d, "T1", email="driver@demo.local")
    for day in (tomorrow, None):
        d.post("/api/orders/new", json={"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 5})
        only(d, ("C001", "SKU_TOM", 5), ("C002", "SKU_TOM", 5))
        for r in d.post("/api/dispatch", json={"option": "A", "day": day}).json()["runs"]:
            d.put(f"/api/runs/{r['id']}/truck", json={"truck_id": "T1"})
    runs = drv.get("/api/runs/mine").json()
    assert [(r["for_day"], r["id"]) for r in runs] == sorted((r["for_day"], r["id"]) for r in runs) and len(runs) == 4
    assert [p["for_day"] for p in d.get("/api/dispatch/open").json()] == [main.models.today().isoformat(), tomorrow]


# ---------- Hubs and farms ----------

@pytest.fixture
def hub_plan(make):
    d = make()
    import main
    with main.Session() as s:
        s.query(main.models.Hub).filter_by(hub_id="H_CH").update({"fixed_cost_rm": 0, "handling_rm_per_box": 0})
        s.commit()
    main.reload_data()
    d.post("/api/orders/confirm-pending")
    return d, plan(d, "C")


def test_hub_receives_fewer_boxes_than_the_truck_should_bring(make, hub_plan):
    d, p = hub_plan
    hub = make("hub@demo.local")
    into = [r for r in p["runs"] if r["leg"] == "linehaul" and r["stops"][-1]["customer_id"] == "H_CH"]
    total = sum(o["boxes"] for o in orders(d).values() if o["status"] == "PLANNED")
    for r in into:  # the drivers never pressed Start
        assert hub.patch(f"/api/runs/{r['id']}", json={"status": "COMPLETED"}).status_code == 200
        assert hub.patch(f"/api/runs/{r['id']}", json={"status": "COMPLETED"}).status_code == 200
    line = into[0]["stops"][-1]["lines"][0]
    missing = {line["sku_id"]: 3}
    assert hub.post(f"/api/runs/{into[0]['id']}/missing", json={"missing": {line["sku_id"]: line["boxes"] + 5000}, "reason": "x"}).status_code == 422
    r = hub.post(f"/api/runs/{into[0]['id']}/missing", json={"missing": missing, "reason": "Left at the farm"})
    assert r.status_code == 200, r.text
    failed = [o for o in orders(d).values() if o["status"] == "FAILED"]
    assert sum(o["boxes"] for o in failed) == 3 and failed[0]["note"] == "Missing at the hub: Left at the farm"
    after = d.get(f"/api/dispatch/{p['id']}").json()["runs"]
    for r in after:
        assert r["boxes"] == sum(s["boxes"] for s in r["stops"]) or r["leg"] == "linehaul"
    on_trucks = sum(s["boxes"] for r in after if r["leg"] != "linehaul" for s in r["stops"])
    assert on_trucks == total - 3
    out = next(r for r in after if r["leg"] == "lastmile" and r["origin_id"] == "H_CH" and r["cold"] == into[0]["cold"] and r["truck_id"])
    assert hub.patch(f"/api/runs/{out['id']}", json={"status": "DISPATCHED"}).status_code == 200, "what arrived can go out"


def test_a_checked_in_truck_stays_on_the_hubs_page_after_a_newer_plan(make, hub_plan):
    d, p = hub_plan
    hub = make("hub@demo.local")
    into = next(r for r in p["runs"] if r["leg"] == "linehaul" and r["stops"][-1]["customer_id"] == "H_CH")
    assert d.post("/api/orders/new", json={"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 5}).status_code == 200
    d.post("/api/orders/confirm-pending")
    assert plan(d, "A")["id"] != p["id"]
    assert hub.patch(f"/api/runs/{into['id']}", json={"status": "COMPLETED"}).status_code == 200
    assert into["id"] in [r["id"] for r in hub.get("/api/site/today").json()["inbound"]]


def test_cancelling_leaves_no_empty_farm_visit(hub_plan):
    d, p = hub_plan
    for oid in [o["id"] for o in orders(d).values() if o["status"] == "PLANNED"][:-2]:
        assert d.patch(f"/api/orders/{oid}", json={"status": "CANCELLED"}).status_code == 200
        open_ = d.get("/api/dispatch/open").json()[0]
        for r in open_["runs"]:
            assert all(x["lines"] for x in r["pickups"])
            if r["leg"] == "linehaul":
                farms = {x["farm_id"] for x in r["pickups"]}
                assert {r["origin_id"], *(s["customer_id"] for s in r["stops"][:-1])} == farms
                assert len(r["path"]) >= len(r["stops"]) + 1
        assert open_["summary"]["cost_rm"] == pytest.approx(sum(r["cost_rm"] for r in open_["runs"]) + open_["summary"]["hub_cost_rm"], abs=0.02)


def test_lowering_supply_below_what_is_planned_warns_both_sides(make):
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    p = plan(d)
    farm = p["runs"][0]["pickups"][0]["farm_id"]
    assert p["short_supply"] == []
    r = d.patch("/api/farm/supply", json={"farm_id": farm, "sku_id": "SKU_TOM", "daily_capacity_boxes": 10}).json()
    assert r["already_promised"] == {p["for_day"]: 40}
    short, = d.get(f"/api/dispatch/{p['id']}").json()["short_supply"]
    assert (short["planned"], short["has"], short["sku_name"]) == (40, 10, "Tomato")


# ---------- Imports, workbooks and backups ----------

def workbook(tmp_path, **changes):
    """The sample data as an .xlsx, with some sheets changed by a function."""
    path = tmp_path / "book.xlsx"
    with pd.ExcelWriter(path) as w:
        for sheet, (file, _) in SHEETS.items():
            df = pd.read_csv(f"{SAMPLE}/{file}")
            changes.get(sheet, lambda df: df)(df).to_excel(w, sheet_name=sheet, index=False)
    return path


def upload(d, path):
    with open(path, "rb") as f:
        return d.post("/api/import", files={"file": ("book.xlsx", f)})


def put(col, value, row=0):
    def change(df):
        df = df.astype({col: object})
        df.loc[row, col] = value
        return df
    return change


@pytest.mark.parametrize("sheet, change, why", [
    ("Customers", lambda df: pd.concat([df, df.head(1)]), "is in the sheet twice"),
    ("Demand", put("weekly_demand_mean_boxes", None), "Demand, row 2: weekly_demand_mean_boxes is empty"),
    ("Demand", put("weekly_demand_mean_boxes", "ten", 3), "Demand, row 5: weekly_demand_mean_boxes should be a number"),
    ("Demand", put("weekly_demand_mean_boxes", -4), "at least 0"),
    ("Farm_Products", put("farm_id", "F_NONE"), "isn't in the Farms sheet"),
    ("Farm_Products", put("daily_capacity_boxes", -1), "at least 0"),
    ("Vehicles", put("avg_speed_kmph", 0), "more than 0"),
    ("Vehicles", put("capacity_boxes", 0), "at least 1"),
    ("Products", put("cold_required", "maybe"), "should be 1 or 0"),
    ("Farms", put("farm_id", None), "farm_id is empty"),
    ("Farms", put("lat", 400), "at most 90"),
])
def test_a_bad_workbook_is_refused_with_the_row(make, tmp_path, sheet, change, why):
    d = make()
    before = d.get("/api/setup/farms").json()
    r = upload(d, workbook(tmp_path, **{sheet: change}))
    assert r.status_code == 422 and why in r.json()["detail"], r.text
    assert d.get("/api/setup/farms").json() == before


def test_a_sloppy_but_clear_workbook_works(make, tmp_path):
    d = make()

    def demand(df):
        df["weekly_demand_mean_boxes"] = df["weekly_demand_mean_boxes"].astype(float) + 0.4
        return put("customer_id", "C_GONE")(df)

    r = upload(d, workbook(tmp_path, Products=lambda df: df.assign(cold_required=["yes" if c else "no" for c in df["cold_required"]]),
                           Demand=demand, Customers=put("state", None)))
    assert r.status_code == 200, r.text
    assert "1 line in the Demand sheet" in r.json()["message"]
    assert all(float(o["boxes"]).is_integer() for o in orders(d).values())


def test_an_import_keeps_what_was_delivered_and_who_drove_it(make, tmp_path):
    d = make()
    only(d, ("C001", "SKU_TOM", 40))
    run = plan(d)["runs"][0]
    send(d, run)
    complete(d, run)
    no_tomato = {s: lambda df: df[df["sku_id"] != "SKU_TOM"] for s in ("Products", "Farm_Products", "Demand")}
    assert upload(d, workbook(tmp_path, **no_tomato)).status_code == 200
    assert ("DELIVERED", 40) in live(d)
    month = d.get("/api/statements", params={"month": run["for_day"][:7]}).json()
    assert month["total"]["boxes"] == 40 if "total" in month else sum(c["boxes"] for c in month["customers"]) == 40
    assert d.get(f"/api/dispatch/{run['plan_id']}").json()["runs"][0]["truck_id"] == run["truck_id"]


def test_a_hubs_sheet_with_blanks_gets_the_usual_values(make, tmp_path):
    d = make()
    path = workbook(tmp_path)
    hubs = put("kind", None)(put("dwell_h", None)(put("cold", None)(pd.read_csv(f"{SAMPLE}/hubs.csv"))))
    with pd.ExcelWriter(path, mode="a") as w:
        hubs.to_excel(w, sheet_name="Hubs", index=False)
    assert upload(d, path).status_code == 200
    first = next(h for h in d.get("/api/setup/hubs").json() if h["hub_id"] == hubs["hub_id"].iloc[0])
    assert (first["kind"], first["dwell_h"], first["cold"]) == ("distribution", 3, 1)


def test_a_real_plan_never_carries_more_than_was_ordered(make):
    d = make()
    d.post("/api/orders/confirm-pending")
    assert d.post("/api/dispatch", json={"option": "B", "scenario": "S1"}).status_code == 422
    assert "PLANNED" not in {o["status"] for o in orders(d).values()}


@pytest.mark.parametrize("value", ["nan", "inf", "1e9", "-1"])
def test_what_if_refuses_impossible_numbers(make, value):
    assert make().get("/api/plan", params={"demand_mult": value}).status_code == 422


def test_states_in_other_spellings_are_one_region(tmp_path):
    data = load_dataset(None, SAMPLE)
    name = data.customers["state"].iloc[0]
    data.customers.loc[data.customers["state"] == name, "state"] = [f" {name.upper()} " if i % 2 else name for i in range((data.customers["state"] == name).sum())]
    lone = data.customers.index[-1]
    data.customers.loc[lone, ["state", "lat", "lon"]] = [None, 1.0, 110.0]
    regions = data.demand_lines().drop_duplicates("customer_id").set_index("customer_id")["state"]
    assert len({r.casefold() for r in regions}) == regions.nunique()
    assert regions[data.customers.loc[lone, "customer_id"]] == data.customers.loc[lone, "customer_id"]  # far from everyone


def test_a_damaged_backup_changes_nothing(make):
    d = make()
    good = json.loads(gzip.decompress(d.get("/api/backup").content))
    for bad in ({**good, "tables": {k: v for k, v in good["tables"].items() if k != "orders"}},
                {k: v for k, v in good.items() if k != "made_at"}, {**good, "version": "²"},
                {**good, "tables": {**good["tables"], "users": [1]}}):
        r = d.post("/api/restore", files={"file": ("x.backup", gzip.compress(json.dumps(bad).encode()))}, data={"confirm": "RESTORE"})
        assert r.status_code == 422, r.text
    assert len(orders(d)) == len(good["tables"]["orders"])


# ---------- Shops ----------

def test_a_price_that_just_changed_is_shown_before_ordering(make):
    d, b = make(), make("buyer@demo.local")
    tomato = next(p for p in b.get("/api/catalog").json()["products"] if p["sku_id"] == "SKU_TOM")
    body = {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 5, "expected_price_rm": tomato["price_rm"]}
    assert b.post("/api/orders/new", json=body).status_code == 200
    row = next(p for p in d.get("/api/setup/products").json() if p["sku_id"] == "SKU_TOM")
    d.put("/api/setup/products/SKU_TOM", json={**row, "cold_required": bool(row["cold_required"]), "price_rm": 45})
    r = b.post("/api/orders/new", json=body)
    assert r.status_code == 409 and "RM 45.00" in r.json()["detail"]


def test_a_repeat_order_cant_double_a_day(make):
    d = make()
    body = {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 9, "weekdays": [0, 1, 2, 3, 4, 5, 6]}
    first = d.post("/api/repeat-orders", json=body).json()
    r = d.post("/api/repeat-orders", json={**body, "weekdays": [2]})
    assert r.status_code == 422 and "Wednesday" in r.json()["detail"]
    d.delete(f"/api/repeat-orders/{first['id']}")
    d.post("/api/repeat-orders", json=body)
    assert len([o for o in orders(d).values() if o["source"] == "repeat"]) == 3


def test_shops_and_drivers_dont_see_each_others_addresses(make):
    d = make()
    assert len(d.get("/api/catalog").json()["customers"]) > 1
    c = make("buyer@demo.local").get("/api/catalog").json()
    assert [x["customer_id"] for x in c["customers"]] == ["C001"] and c["farms"] == c["vehicles"] == c["hubs"] == []
    assert make("driver@demo.local").get("/api/catalog").json()["customers"] == []


# ---------- Accounts, lists and odd values ----------

def test_an_account_can_be_linked_elsewhere_and_unlocked(make):
    d = make()
    buyer = next(u for u in d.get("/api/users").json() if u["email"] == "buyer@demo.local")
    path = f"/api/users/{buyer['id']}"
    assert d.patch(path, json={"customer_id": "c002"}).json()["customer_id"] == "C002"
    assert d.patch(path, json={"customer_id": "C_NONE"}).status_code == 422
    out = d.patch(path, json={"role": "farm_manager", "farm_id": "F_CH01", "name": " Siti "}).json()
    assert (out["role"], out["farm_id"], out["customer_id"], out["name"]) == ("farm_manager", "F_CH01", None, "Siti")
    me = next(u for u in d.get("/api/users").json() if u["email"] == "dispatcher@demo.local")
    assert d.patch(f"/api/users/{me['id']}", json={"role": "driver"}).status_code == 422
    for _ in range(9):
        locked = d.post("/api/auth/login", json={"email": "buyer@demo.local", "password": "wrong"}).status_code
    assert locked == 429
    d.patch(path, json={"password": "new password"})
    assert d.post("/api/auth/login", json={"email": "buyer@demo.local", "password": "new password"}).status_code == 200


def test_mistakes_can_be_removed_but_history_stays(make):
    d = make()
    farm = d.post("/api/setup/farms", json={"farm_name": "Typo", "lat": 4, "lon": 101, "state": "PAHANG"}).json()
    assert farm["state"] == "Pahang"
    assert d.delete(f"/api/setup/farms/{farm['farm_id']}").status_code == 200
    assert d.delete("/api/setup/farms/F_CH01").status_code == 422  # the demo farm manager's
    assert d.delete("/api/setup/products/SKU_TOM").status_code == 422 and d.delete("/api/customers/C001").status_code == 422
    shop = d.post("/api/customers", json={"customer_name": "Oops", "lat": 4, "lon": 101}).json()["customer_id"]
    assert d.delete(f"/api/customers/{shop}").status_code == 200
    assert d.delete("/api/trucks/RFR 302").status_code == 200
    only(d, ("C001", "SKU_TOM", 40))
    used = plan(d)["runs"][0]["truck_id"]
    assert d.delete(f"/api/trucks/{used}").status_code == 422


@pytest.mark.parametrize("path, body", [
    ("/api/customers", {"customer_name": "   ", "lat": 4, "lon": 101}),
    ("/api/customers", {"customer_name": "A\ud800", "lat": 4, "lon": 101}),
    ("/api/trucks", {"truck_id": "  ", "vehicle_type_id": "VAN_AMB"}),
    ("/api/trucks", {"truck_id": "OK 1", "vehicle_type_id": "VAN_AMB", "base": "x" * 500}),
    ("/api/trucks", {"truck_id": "OK 2", "vehicle_type_id": "VAN_AMB", "driver_id": 10 ** 30}),
    ("/api/farm/supply", {"farm_id": "F_CH01", "sku_id": "SKU_TOM", "daily_capacity_boxes": 2.5}),
])
def test_odd_values_get_a_sentence(make, path, body):
    d = make()
    send_ = d.patch if path.endswith("supply") else d.post
    r = send_(path, content=json.dumps(body), headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str), r.text
