"""Hand-overs where a shop sends some boxes back, phone numbers, prices and monthly statements."""

import csv
import io
from datetime import datetime, timedelta, timezone

import pytest

from test_operations import finish_everything, make, only, orders, plan, send  # noqa: F401 (make is a fixture)

NOW = lambda: datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m")  # noqa: E731


def one_run(d, *wanted, option="A"):
    ids = only(d, *wanted)
    return ids, plan(d, option)["runs"][0]


def hand_over(c, run, **body):
    return c.post(f"/api/runs/{run['id']}/stops/0/delivered", json=body)


def test_boxes_the_shop_sent_back_go_to_the_dispatcher(make):
    d = make()
    (oid,), run = one_run(d, ("C001", "SKU_TOM", 40))
    send(d, run)
    r = hand_over(d, run, returned={"SKU_TOM": 6}, reason="Boxes were damaged or spoiled", received_by="Aminah")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "COMPLETED" and r.json()["stops"][0]["returned"] == [{"sku_id": "SKU_TOM", "boxes": 6, "name": "Tomato"}]
    mine = [o for o in orders(d).values() if o["status"] != "CANCELLED"]
    assert sorted((o["boxes"], o["status"], o["note"]) for o in mine) == [(6, "FAILED", "Boxes were damaged or spoiled"), (34, "DELIVERED", None)]
    # The same tap again, from a phone that lost the answer, changes nothing
    assert hand_over(d, run, returned={"SKU_TOM": 6}, reason="Boxes were damaged or spoiled").status_code == 200
    assert len([o for o in orders(d).values() if o["status"] != "CANCELLED"]) == 2

    res = d.get("/api/reports/results").json()
    assert (res["totals"]["boxes"], res["totals"]["failed_boxes"]) == (34, 6)
    assert res["failed_reasons"] == [{"reason": "Boxes were damaged or spoiled", "boxes": 6}]
    rows = list(csv.DictReader(io.StringIO(d.get("/api/reports/deliveries.csv").text.lstrip("\ufeff"))))
    assert [(r["Boxes"], r["Result"], r["Reason"]) for r in rows] == [("34", "Delivered", ""), ("6", "Not delivered", "Boxes were damaged or spoiled")]

    lines = d.get("/api/statements/C001", params={"month": NOW()}).json()["lines"]
    assert [(x["boxes"], x["amount_rm"]) for x in lines] == [(34, 34 * 32)]


@pytest.mark.parametrize("body, why", [
    ({"returned": {"SKU_TOM": 41}, "reason": "x"}, "More boxes came back"),
    ({"returned": {"SKU_LET": 1}, "reason": "x"}, "More boxes came back"),
    ({"returned": {"SKU_TOM": -1}, "reason": "x"}, "More boxes came back"),
    ({"returned": {"SKU_TOM": 40}, "reason": "x"}, "Every box came back"),
    ({"returned": {"SKU_TOM": 4}, "reason": " "}, "Say why"),
])
def test_impossible_returns_are_refused(make, body, why):
    d = make()
    _, run = one_run(d, ("C001", "SKU_TOM", 40))
    send(d, run)
    r = hand_over(d, run, **body)
    assert r.status_code == 422 and why in r.json()["detail"]
    assert d.get(f"/api/dispatch/{run['plan_id']}").json()["runs"][0]["status"] == "DISPATCHED"


def test_an_order_keeps_the_price_it_was_placed_at(make):
    d = make()
    tomato = next(p for p in d.get("/api/setup/products").json() if p["sku_id"] == "SKU_TOM")
    assert tomato["price_rm"] == 32
    first, = only(d, ("C001", "SKU_TOM", 10))
    d.put("/api/setup/products/SKU_TOM", json={**tomato, "price_rm": 40})
    second = d.post("/api/orders/new", json={"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 5}).json()["id"]
    assert (orders(d)[first]["price_rm"], orders(d)[second]["price_rm"]) == (32, 40)
    # A form that doesn't know about prices leaves them alone
    d.put("/api/setup/products/SKU_TOM", json={k: v for k, v in tomato.items() if k != "price_rm"})
    assert next(p for p in d.get("/api/catalog").json()["products"] if p["sku_id"] == "SKU_TOM")["price_rm"] == 40


def test_the_first_price_of_a_product_fills_in_its_orders(make):
    d = make()
    sku = d.post("/api/setup/products", json={"sku_name": "Broccoli", "shelf_life_cold_h": 100, "shelf_life_ambient_h": 20}).json()["sku_id"]
    oid = d.post("/api/orders/new", json={"customer_id": "C001", "sku_id": sku, "boxes": 5}).json()["id"]
    assert orders(d)[oid]["price_rm"] is None
    assert next(p for p in d.get("/api/catalog").json()["products"] if p["sku_id"] == sku)["price_rm"] is None
    d.put(f"/api/setup/products/{sku}", json={"sku_name": "Broccoli", "shelf_life_cold_h": 100, "shelf_life_ambient_h": 20, "price_rm": 45.5})
    assert orders(d)[oid]["price_rm"] == 45.5


def test_statements_add_up_and_stay_private(make):
    d = make()
    ids = only(d, ("C001", "SKU_TOM", 10), ("C001", "SKU_CAB", 4), ("C002", "SKU_TOM", 3))
    finish_everything(d, plan(d, "B")["id"])
    s = d.get("/api/statements", params={"month": NOW()}).json()
    assert [(c["customer_id"], c["amount_rm"]) for c in s["customers"]] == [("C001", 10 * 32 + 4 * 22), ("C002", 96)]
    assert s["total"]["amount_rm"] == 504 and s["total"]["boxes"] == 17

    d.put(f"/api/orders/{ids[2]}/price", json={"price_rm": 30.25})  # a price agreed on the phone
    assert d.get("/api/statements/C002", params={"month": NOW()}).json()["total"]["amount_rm"] == 90.75

    d.put("/api/settings", json={"business_name": " Kea Farm Co-op ", "payment_details": "Maybank 123"})
    buyer = make("buyer@demo.local")
    mine = buyer.get("/api/statements/mine", params={"month": NOW()}).json()
    assert mine["customer"]["customer_id"] == "C001" and mine["total"]["boxes"] == 14
    assert mine["business"]["business_name"] == "Kea Farm Co-op"
    assert buyer.get("/api/statements/C002", params={"month": NOW()}).status_code == 403
    assert d.get("/api/statements", params={"month": "2026-13"}).status_code == 422
    assert d.get("/api/statements", params={"month": "2020-12"}).json()["customers"] == []
    rows = list(csv.DictReader(io.StringIO(d.get("/api/statements.csv", params={"month": NOW()}).text.lstrip("\ufeff"))))
    assert sum(float(r["Amount (RM)"]) for r in rows) == 498.75


def test_a_month_starts_at_midnight_in_malaysia(make):
    d = make()
    oid, = only(d, ("C001", "SKU_TOM", 10))
    import main
    for at, month in [(datetime(2026, 11, 30, 15, 59, tzinfo=timezone.utc), "2026-11"), (datetime(2026, 11, 30, 16, 0, tzinfo=timezone.utc), "2026-12"),
                      (datetime(2026, 12, 31, 15, 59, tzinfo=timezone.utc), "2026-12")]:
        with main.Session() as s:
            o = s.get(main.models.Order, oid)
            o.status, o.delivered_at = "DELIVERED", at
            s.commit()
        for m in ("2026-11", "2026-12", "2027-01"):
            assert bool(d.get("/api/statements", params={"month": m}).json()["customers"]) == (m == month), (at, m)


def test_only_the_dispatcher_and_the_driver_see_phone_numbers(make):
    d = make()
    assert d.patch("/api/customers/C001", json={"phone": "012-345 6789"}).json()["phone"] == "012-345 6789"
    assert d.patch("/api/customers/C001", json={"phone": "call Ali"}).status_code == 422
    assert "phone" not in make("farm@demo.local").get("/api/customers").json()[0]
    only(d, ("C001", "SKU_TOM", 40))
    p = plan(d, "A")
    assert "012-345" not in make("hub@demo.local").get(f"/api/dispatch/{p['id']}").text
    truck = p["runs"][0]["truck_id"]
    driver = make("driver@demo.local")
    d.patch(f"/api/trucks/{truck}", json={"driver_id": driver.get("/api/auth/me").json()["id"]})
    mine = next(r for r in driver.get("/api/runs/mine").json() if r["plan_id"] == p["id"])
    assert mine["stops"][0]["phone"] == "012-345 6789"
    assert "price_rm" not in driver.get("/api/catalog").json()["products"][0]
    assert d.patch("/api/customers/C001", json={"phone": ""}).json()["phone"] is None


def test_a_new_import_keeps_phones_and_prices_of_the_same_shops_and_products(make):
    d = make()
    d.patch("/api/customers/C001", json={"phone": "012-345 6789"})
    d.patch("/api/customers/C002", json={"phone": "012-999 9999", "customer_name": "Another shop"})
    import main
    from dataclasses import replace
    from db import store
    data = main.load_dataset(None, main.SAMPLE_DIR)
    data = replace(data, products=data.products.drop(columns=["price_rm"]))
    customers = data.customers.astype(object).copy()
    customers["phone"] = [None, None, 123456789.0] + ["n/a"] * (len(customers) - 3)
    data = replace(data, customers=customers)
    with main.Session() as s:
        s.get(main.models.Product, "SKU_TOM").price_rm = 41
        store.import_dataset(s, data, "week.xlsx")
    phones = {c["customer_id"]: c["phone"] for c in d.get("/api/customers").json()}
    assert (phones["C001"], phones["C002"], phones["C003"], phones["C004"]) == ("012-345 6789", None, "0123456789", None)
    assert {o["price_rm"] for o in orders(d).values() if o["sku_id"] == "SKU_TOM"} == {41}
