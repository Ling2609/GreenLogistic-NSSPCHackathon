import importlib
import io
import os

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from engine.data import SHEETS, OPTIONAL_SHEETS
from conftest import sign_in

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "data", "sample")


def workbook_bytes(edit=None, drop_sheet=None) -> bytes:
    """The sample CSVs as an .xlsx with the competition's sheet names."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        for sheet, (csv, _) in {**SHEETS, **OPTIONAL_SHEETS}.items():
            if sheet == drop_sheet:
                continue
            df = pd.read_csv(os.path.join(SAMPLE, csv))
            if edit:
                df = edit(sheet, df)
            df.to_excel(xl, sheet_name=sheet, index=False)
    return buf.getvalue()


def make_client(monkeypatch, tmp_path):
    monkeypatch.setenv("GREENLOGISTICS_DATASET", str(tmp_path / "missing.xlsx"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    import main
    importlib.reload(main)
    return sign_in(TestClient(main.app))


def test_orders_survive_a_restart(monkeypatch, tmp_path):
    c = make_client(monkeypatch, tmp_path)
    r = c.post("/api/orders/new", json={"customer_id": "C950", "sku_id": "SKU_CAB", "boxes": 9,
                                        "lat": 3.0, "lon": 101.5, "state": "Selangor"})
    assert r.status_code == 200
    c = make_client(monkeypatch, tmp_path)  # same database file, fresh process state
    orders = c.get("/api/orders").json()
    assert any(o["customer_id"] == "C950" and o["source"] == "manual" for o in orders)


def test_import_workbook_replaces_data(monkeypatch, tmp_path):
    c = make_client(monkeypatch, tmp_path)

    def double_demand(sheet, df):
        if sheet == "Demand":
            df["weekly_demand_mean_boxes"] *= 2
        return df

    before = c.get("/api/compare").json()["options"]["B"]["boxes"]
    r = c.post("/api/import", files={"file": ("Dataset.xlsx", workbook_bytes(double_demand), "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["orders"] == 54
    status = c.get("/api/status").json()
    assert status["source"] == "workbook"
    after = c.get("/api/compare").json()["options"]
    assert after["B"]["boxes"] + after["B"]["unserved_boxes"] == 2 * before
    assert c.get("/api/imports").json()[0]["filename"] == "Dataset.xlsx"


def test_manual_orders_kept_on_import(monkeypatch, tmp_path):
    c = make_client(monkeypatch, tmp_path)
    c.post("/api/orders/new", json={"customer_id": "C951", "sku_id": "SKU_TOM", "boxes": 4, "lat": 3.1, "lon": 101.6})
    r = c.post("/api/import", files={"file": ("w.xlsx", workbook_bytes(), "application/octet-stream")})
    assert r.json()["counts"]["manual_orders_kept"] == 1
    assert any(o["customer_id"] == "C951" for o in c.get("/api/orders").json())


def test_bad_uploads_are_rejected(monkeypatch, tmp_path):
    c = make_client(monkeypatch, tmp_path)
    r = c.post("/api/import", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 422
    r = c.post("/api/import", files={"file": ("broken.xlsx", b"not a zip", "application/octet-stream")})
    assert r.status_code == 422
    r = c.post("/api/import", files={"file": ("w.xlsx", workbook_bytes(drop_sheet="Vehicles"), "application/octet-stream")})
    assert r.status_code == 422 and "Vehicles" in r.json()["detail"]
    # The failed imports changed nothing
    assert c.get("/api/status").json()["source"] == "sample"


def test_workbook_without_hubs_sheet(monkeypatch, tmp_path):
    c = make_client(monkeypatch, tmp_path)
    r = c.post("/api/import", files={"file": ("w.xlsx", workbook_bytes(drop_sheet="Hubs"), "application/octet-stream")})
    assert r.status_code == 200
    hubs = c.get("/api/catalog").json()["hubs"]
    assert hubs and all("suggested" in h["hub_name"] for h in hubs)


def test_cli_importer(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    path = tmp_path / "book.xlsx"
    path.write_bytes(workbook_bytes())
    from db.importer import main as cli
    assert cli([str(path)]) == 0
    assert cli([str(tmp_path / "nope.xlsx")]) == 1
