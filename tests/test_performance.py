"""Response-time budgets for one person using the app, and the plan cache."""

import importlib
import time

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in

BUDGET_MS = {
    "/api/orders": 500,
    "/api/catalog": 500,
    "/api/customers": 500,
    "/api/dispatch/latest": 500,
    "/api/runs/open": 500,
    "/api/site/today?farm_id=F_CH01": 500,
    "/api/plan?option=B": 3000,
    "/api/plan?option=C": 6000,
    "/api/compare": 8000,
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'perf.db'}")
    import main
    importlib.reload(main)
    c = sign_in(TestClient(main.app))
    c.post("/api/orders/confirm-pending")
    c.post("/api/dispatch", json={"option": "C"})
    return c


def timed(c, path):
    start = time.perf_counter()
    r = c.get(path)
    assert r.status_code == 200, (path, r.text)
    return (time.perf_counter() - start) * 1000


def test_each_screen_answers_within_budget(client):
    slow = {p: round(ms) for p, budget in BUDGET_MS.items() if (ms := timed(client, p)) > budget}
    assert not slow, f"over budget (ms): {slow}"


def test_repeat_plans_come_from_the_cache_until_data_changes(client):
    first = timed(client, "/api/plan?option=C")
    again = timed(client, "/api/plan?option=C")
    assert again < max(50, first / 5), (first, again)
    client.post("/api/orders/new", json={"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": 10})
    plan = client.get("/api/plan?option=C").json()
    assert plan["summary"]["boxes"] > 0  # recomputed with the new order, not served stale
    lines = client.get("/api/status").json()["order_lines"]
    assert lines >= 1


def test_a_request_arriving_while_data_reloads_waits_for_the_fresh_data(client, monkeypatch):
    """Regression: a reload cleared the 'stale' flag when it started, so a request arriving mid-reload
    skipped the wait and served the old dataset (a new customer missing from the order form)."""
    import threading
    import main

    real = main.store.load_from_db
    started, release = threading.Event(), threading.Event()

    def slow_load(session, *a, **k):
        started.set()
        release.wait(5)
        return real(session, *a, **k)

    old = main.require_data()
    monkeypatch.setattr(main.store, "load_from_db", slow_load)
    main.reload_data()
    loader = threading.Thread(target=main.require_data)
    loader.start()
    assert started.wait(5)
    result = {}
    reader = threading.Thread(target=lambda: result.setdefault("data", main.require_data()))
    reader.start()
    reader.join(0.3)
    assert reader.is_alive(), "the reader must wait for the reload in progress, not return old data"
    release.set()
    loader.join(5)
    reader.join(5)
    assert result["data"] is not old


def test_a_change_made_during_a_reload_is_not_lost(client, monkeypatch):
    import main

    real = main.store.load_from_db
    calls = []

    def load_with_a_write_in_the_middle(session, *a, **k):
        calls.append(1)
        if len(calls) == 1:
            main.reload_data()  # someone saves while this load is reading
        return real(session, *a, **k)

    monkeypatch.setattr(main.store, "load_from_db", load_with_a_write_in_the_middle)
    main.reload_data()
    main.require_data()
    main.require_data()
    assert len(calls) == 2, "the change made mid-load triggers one more reload"


def test_orders_stay_quick_while_someone_compares_scenarios(client):
    """Regression: with What-if open, every other page waited about four seconds instead of 20 ms."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    busy = [threading.Thread(target=client.get, args=(p,)) for p in ("/api/compare/all", "/api/sweep?param=demand_mult")]
    for t in busy:
        t.start()
    time.sleep(0.2)
    with ThreadPoolExecutor(1) as pool:
        waits = sorted(pool.map(lambda _: timed(client, "/api/orders"), range(5)))
    assert any(t.is_alive() for t in busy), "the comparison finished too soon to prove anything"
    for t in busy:
        t.join()
    assert waits[2] < 1500, waits
