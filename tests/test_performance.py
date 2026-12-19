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
