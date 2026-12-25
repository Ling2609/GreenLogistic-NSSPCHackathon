"""Repeat orders, and the whole database saved to a file and brought back."""

import gzip
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in
from test_operations import complete, make, only, orders, plan, send  # noqa: F401 (make is a fixture)

EVERY_DAY = list(range(7))


def repeat(c, **more):
    return c.post("/api/repeat-orders", json={"customer_id": "C002", "sku_id": "SKU_TOM", "boxes": 12, "weekdays": EVERY_DAY, **more})


def of_kind(c):
    return [o for o in orders(c).values() if o["source"] == "repeat"]


def test_repeat_orders_are_added_once_per_day(make):
    d = make()
    assert repeat(d).status_code == 200
    import main
    today = main.models.today()
    added = of_kind(d)
    assert [o["deliver_on"] for o in added] == [(today + timedelta(days=i)).isoformat() for i in range(3)]
    assert {o["status"] for o in added} == {"PENDING"}
    with main.Session() as s:
        assert main.repeats.add_due(s) == 0  # looking again, or a restart, adds nothing
        assert main.repeats.add_due(s, today + timedelta(days=1)) == 1
        # Nobody opened the app for ten days: only the days still ahead are added
        assert main.repeats.add_due(s, today + timedelta(days=11)) == 3


def test_repeat_orders_only_on_their_weekdays(make):
    d = make()
    repeat(d, weekdays=[0, 3])
    import main
    with main.Session() as s:
        s.query(main.models.Order).filter_by(source="repeat").delete()
        s.query(main.models.RepeatOrder).update({"added_until": None})
        s.commit()
        start = date(2030, 1, 7)  # a Monday
        for i in range(14):
            main.repeats.add_due(s, start + timedelta(days=i))
        days = [o.deliver_on for o in s.query(main.models.Order).filter_by(source="repeat").order_by(main.models.Order.deliver_on)]
    assert days == [date(2030, 1, 7), date(2030, 1, 10), date(2030, 1, 14), date(2030, 1, 17), date(2030, 1, 21)]


def test_pausing_changing_and_removing(make):
    d = make()
    i = repeat(d).json()["id"]
    path = f"/api/repeat-orders/{i}"
    assert d.patch(path, json={"active": False}).json()["active"] is False
    import main
    tomorrow = main.models.today() + timedelta(days=1)
    with main.Session() as s:
        assert main.repeats.add_due(s, tomorrow) == 0
    d.patch(path, json={"active": True, "boxes": 20})
    assert len(of_kind(d)) == 3  # restarting doesn't add the same days again
    with main.Session() as s:
        assert main.repeats.add_due(s, tomorrow) == 1
    assert sorted(o["boxes"] for o in of_kind(d)) == [12, 12, 12, 20]
    for bad in ({"weekdays": []}, {"weekdays": [7]}, {"boxes": 0}):
        assert d.patch(path, json=bad).status_code == 422
    assert d.delete(path).status_code == 200 and d.get("/api/repeat-orders").json() == []
    assert len(of_kind(d)) == 4


def test_buyers_repeat_only_for_their_own_shop(make):
    d, b = make(), make("buyer@demo.local")
    other = repeat(d).json()["id"]
    mine = repeat(b, customer_id="C002").json()
    assert mine["customer_id"] == "C001"
    assert [r["id"] for r in b.get("/api/repeat-orders").json()] == [mine["id"]]
    assert b.patch(f"/api/repeat-orders/{other}", json={"boxes": 1}).status_code == 404
    assert b.delete(f"/api/repeat-orders/{other}").status_code == 404
    assert repeat(d, customer_id="NOPE").status_code == repeat(d, sku_id="NOPE").status_code == 422


def test_repeat_orders_survive_an_import(make):
    d = make()
    repeat(d)
    assert d.post("/api/import/sample").status_code == 200
    assert len(d.get("/api/repeat-orders").json()) == 1 and len(of_kind(d)) == 3


def restore(c, content, confirm="RESTORE"):
    return c.post("/api/restore", files={"file": ("x.backup", content)}, data={"confirm": confirm})


def test_backup_brings_everything_back(make):
    d = make()
    only(d, ("C001", "SKU_TOM", 40), ("C002", "SKU_TOM", 10))
    repeat(d, boxes=7)
    p = plan(d)
    send(d, p["runs"][0])
    complete(d, p["runs"][0])
    due = d.get("/api/settings").json()
    assert due["backup_due"] and due["last_backup_at"] is None
    saved = d.get("/api/backup")
    assert saved.headers["content-disposition"].endswith('.backup"') and not d.get("/api/settings").json()["backup_due"]
    assert "auth_tokens" not in json.loads(gzip.decompress(saved.content))["tables"]
    before = {k: d.get(k).json() for k in ("/api/orders", "/api/repeat-orders", "/api/setup/farms", "/api/trucks", "/api/users",
                                           "/api/reports/results", f"/api/dispatch/{p['id']}")}
    d.put("/api/settings", json={"fuel_price_rm": 9})
    d.post("/api/orders/new", json={"customer_id": "C003", "sku_id": "SKU_TOM", "boxes": 99})
    assert restore(d, saved.content, "yes").status_code == 422
    r = restore(d, saved.content)
    assert r.status_code == 200, r.text
    assert d.get("/api/orders").status_code == 401  # everyone signs in again
    import main
    d = sign_in(TestClient(main.app))
    assert {k: d.get(k).json() for k in before} == before
    assert d.get("/api/settings").json()["fuel_price_rm"] != 9
    # New rows don't collide with the restored ones
    new = d.post("/api/orders/new", json={"customer_id": "C003", "sku_id": "SKU_TOM", "boxes": 5})
    assert new.status_code == 200 and new.json()["id"] > max(o["id"] for o in before["/api/orders"])


def changed(content, fn):
    data = json.loads(gzip.decompress(content))
    fn(data)
    return gzip.compress(json.dumps(data).encode())


@pytest.mark.parametrize("bad, why", [
    (lambda c: b"not a backup", "isn't a GreenLogistics backup"),
    (lambda c: gzip.compress(b"[1, 2]"), "isn't a GreenLogistics backup"),
    (lambda c: c[:len(c) // 2], "cut off"),
    (lambda c: changed(c, lambda d: d.update(version="9999")), "newer version"),
    (lambda c: changed(c, lambda d: d["tables"].update(users=[])), "no dispatcher"),
    (lambda c: changed(c, lambda d: d["tables"]["orders"][0].update(customer_id="GONE")), "nothing was changed"),
    (lambda c: changed(c, lambda d: d["tables"]["orders"][0].update(created_at="soon")), "nothing was changed"),
])
def test_a_bad_backup_changes_nothing(make, bad, why):
    d = make()
    content = d.get("/api/backup").content
    before = d.get("/api/orders").json()
    r = restore(d, bad(content))
    assert r.status_code == 422 and why in r.json()["detail"], r.text
    assert d.get("/api/orders").json() == before  # still signed in, too


def test_a_backup_bomb_is_refused(make, monkeypatch):
    d = make()
    import main
    monkeypatch.setattr(main.backup, "MAX_UNPACKED", 1000)
    assert "too big" in restore(d, gzip.compress(b"0" * 100_000)).json()["detail"]


def test_demo_accounts_from_a_backup_stay_off_in_real_use(make, monkeypatch):
    d = make()
    only_demo = d.get("/api/backup").content
    d.post("/api/users", json={"email": "ali@coop.my", "name": "Ali", "role": "dispatcher", "password": "long-enough"})
    with_ali = d.get("/api/backup").content
    monkeypatch.setenv("GREENLOGISTICS_DEMO_USERS", "0")
    assert "no dispatcher" in restore(d, only_demo).json()["detail"]
    assert restore(d, with_ali).status_code == 200
    import main
    c = TestClient(main.app)
    assert c.post("/api/auth/login", json={"email": "dispatcher@demo.local", "password": "greenlogistics"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "ali@coop.my", "password": "long-enough"}).status_code == 200
