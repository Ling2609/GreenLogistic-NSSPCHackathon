"""One service that serves the API and the dashboard, on a hosted database."""

import importlib

import pytest
from fastapi.testclient import TestClient

from db.session import database_url


@pytest.mark.parametrize("given", ["postgres://u:p@h/db?sslmode=require", "postgresql://u:p@h/db?sslmode=require",
                                   "postgresql+psycopg://u:p@h/db?sslmode=require"])
def test_database_address_from_a_host_works_as_given(monkeypatch, given):
    monkeypatch.setenv("DATABASE_URL", given)
    assert database_url() == "postgresql+psycopg://u:p@h/db?sslmode=require"


def test_dashboard_and_api_from_one_service(monkeypatch, tmp_path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<html>the app</html>")
    (web / "assets" / "app-1.js").write_text("let a")
    (web / "sw.js").write_text("let sw")
    (tmp_path / "secret.txt").write_text("secret")
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'one.db'}")
    monkeypatch.setenv("GREENLOGISTICS_WEB", str(web))
    import main
    importlib.reload(main)
    c = TestClient(main.app)
    assert c.get("/api/health").json() == {"ok": True} and c.get("/api/status").json()["ready"]
    for path in ("/", "/orders", "/setup"):
        r = c.get(path)
        assert "the app" in r.text and r.headers["cache-control"] == "no-cache" and r.headers["x-frame-options"] == "DENY"
    assert "immutable" in c.get("/assets/app-1.js").headers["cache-control"]
    assert c.get("/sw.js").text == "let sw" and c.get("/sw.js").headers["cache-control"] == "no-cache"
    r = c.get("/api/nothing")
    assert r.status_code == 404 and "the app" not in r.text
    for path in ("/..%2fsecret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt", "//etc/passwd"):
        r = c.get(path)
        assert "secret" not in r.text and "root:" not in r.text
