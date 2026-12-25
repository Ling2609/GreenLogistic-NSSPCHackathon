"""Loading and validating the planning data."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

import pandas as pd

from .geo import road_km

# Sheet name -> (sample file, required columns)
SHEETS = {
    "Farms": ("farms.csv", ["farm_id", "location_id", "lat", "lon"]),
    "Products": ("products.csv", ["sku_id", "cold_required", "shelf_life_cold_h", "shelf_life_ambient_h", "spoilage_rate_per_h_after_limit"]),
    "Farm_Products": ("farm_products.csv", ["farm_id", "sku_id", "daily_capacity_boxes"]),
    "Customers": ("customers.csv", ["customer_id", "lat", "lon"]),
    "Demand": ("demand.csv", ["customer_id", "sku_id", "weekly_demand_mean_boxes"]),
    "Vehicles": ("vehicles.csv", ["vehicle_type_id", "capacity_boxes", "avg_speed_kmph", "fuel_l_per_km", "fixed_cost_per_trip_rm", "maintenance_rm_per_km"]),
}
# Optional sheets: used when present, otherwise the engine works without them
OPTIONAL_SHEETS = {
    "Hubs": ("hubs.csv", ["hub_id", "lat", "lon", "capacity_boxes", "fixed_cost_rm", "handling_rm_per_box"]),
}
ID_COLUMNS = ["farm_id", "location_id", "sku_id", "customer_id", "vehicle_type_id", "hub_id"]
# The three vehicle roles the planner needs, by the ids the competition workbook uses
VEHICLE_ROLES = ("VAN_AMB", "LORRY_AMB", "REEFER_TRK")


# Column -> (smallest value allowed, whether it may be exactly that). Checked in every sheet that has the column
NUMBERS = {
    "lat": (-90, True), "lon": (-180, True), "daily_capacity_boxes": (0, True), "weekly_demand_mean_boxes": (0, True),
    "shelf_life_cold_h": (0, True), "shelf_life_ambient_h": (0, True), "spoilage_rate_per_h_after_limit": (0, True),
    "capacity_boxes": (1, True), "avg_speed_kmph": (0, False), "fuel_l_per_km": (0, True),
    "fixed_cost_per_trip_rm": (0, True), "maintenance_rm_per_km": (0, True), "fixed_cost_rm": (0, True),
    "handling_rm_per_box": (0, True), "max_lead_time_h": (0, False), "dwell_h": (0, True),
}
LARGEST = {"lat": 90, "lon": 180}
OPTIONAL_NUMBERS = ("max_lead_time_h", "dwell_h")
YES_NO = ("cold_required", "cold_storage_requested", "cold")
YES, NO = {"1", "1.0", "yes", "y", "true", "ya"}, {"", "0", "0.0", "no", "n", "false", "tidak"}
KEYS = {"Farms": ["farm_id"], "Products": ["sku_id"], "Customers": ["customer_id"], "Vehicles": ["vehicle_type_id"], "Hubs": ["hub_id"]}

# Other spellings people use for the same state
STATES = {"kl": "kuala lumpur", "wp kuala lumpur": "kuala lumpur", "wilayah persekutuan kuala lumpur": "kuala lumpur",
          "pulau pinang": "penang", "malacca": "melaka", "negri sembilan": "negeri sembilan", "n sembilan": "negeri sembilan",
          "johore": "johor", "wp putrajaya": "putrajaya"}
# A customer without a state joins the region of the nearest one that has it, if that's this close
SAME_REGION_KM = 40


def region_key(name) -> str:
    """"Selangor", " SELANGOR " and "selangor" are one region. Empty when there is no name."""
    if name is None or name != name:
        return ""
    key = " ".join(re.sub(r"[.,]", "", str(name)).split()).casefold()
    return STATES.get(key, key)


class DataError(ValueError):
    """The dataset is missing a sheet, a column or a required vehicle type."""


@dataclass
class Dataset:
    farms: pd.DataFrame
    products: pd.DataFrame
    farm_products: pd.DataFrame
    customers: pd.DataFrame
    demand: pd.DataFrame
    vehicles: pd.DataFrame
    source: str = "sample"
    hubs: pd.DataFrame | None = None  # candidate collection hubs; None means derive them from demand
    fuel_price_rm: float | None = None  # today's diesel price, when one is set in the app
    extra_orders: list = field(default_factory=list)

    @property
    def region_col(self) -> str:
        for col in ("state", "city"):
            if col in self.customers.columns:
                return col
        return "customer_id"

    def vehicle(self, vehicle_type_id: str) -> dict:
        row = self.vehicles.loc[self.vehicles["vehicle_type_id"] == vehicle_type_id]
        if row.empty:
            raise DataError(f"Vehicle type {vehicle_type_id} is missing from the Vehicles sheet.")
        return row.iloc[0].to_dict()

    def demand_lines(self) -> pd.DataFrame:
        """Demand joined with customer location, plus any orders added at runtime."""
        demand = self.demand
        if self.extra_orders:
            extra = pd.DataFrame(self.extra_orders).drop(columns=["lat", "lon", "state"])
            demand = pd.concat([demand, extra], ignore_index=True)
        cust = self.customers
        if self.extra_orders:
            extra_cust = pd.DataFrame([
                {"customer_id": o["customer_id"], "lat": o["lat"], "lon": o["lon"], self.region_col: o.get("state", "")}
                for o in self.extra_orders
            ])
            cust = pd.concat([cust, extra_cust], ignore_index=True).drop_duplicates("customer_id", keep="first")
        lines = demand.merge(cust, on="customer_id", how="inner")
        if "cold_storage_requested" not in lines.columns:
            lines["cold_storage_requested"] = 0
        if "max_lead_time_h" not in lines.columns:
            lines["max_lead_time_h"] = 48
        lines["cold_storage_requested"] = lines["cold_storage_requested"].fillna(0).astype(int)
        lines["max_lead_time_h"] = lines["max_lead_time_h"].fillna(48).astype(float)
        if self.region_col != "customer_id":
            regions = self._regions(lines)
            lines[self.region_col] = [regions[c] for c in lines["customer_id"]]
        return lines

    def _regions(self, lines: pd.DataFrame) -> dict:
        """Region per customer, one spelling each. Customers without one join a near neighbour, or stand alone, so
        shops at opposite ends of the country never share a truck for having no state."""
        first, out, blank = {}, {}, []
        places = lines.drop_duplicates("customer_id").sort_values("customer_id")
        for c, lat, lon, name in zip(places["customer_id"], places["lat"], places["lon"], places[self.region_col]):
            if key := region_key(name):
                out[c] = first.setdefault(key, " ".join(str(name).split()))
            else:
                blank.append((c, lat, lon))
        known = [(lat, lon, out[c]) for c, lat, lon in zip(places["customer_id"], places["lat"], places["lon"]) if c in out]
        for c, lat, lon in blank:
            near = min(((road_km(lat, lon, a, b), name) for a, b, name in known), default=(math.inf, ""))
            out[c] = near[1] if near[0] <= SAME_REGION_KM else c
        return out

    def add_order(self, *, customer_id: str, sku_id: str, boxes: int, lat: float, lon: float, state: str,
                  cold: bool = False, max_lead_time_h: float = 48) -> None:
        sku_id = sku_id.strip().upper()
        if sku_id not in set(self.products["sku_id"]):
            raise DataError(f"Unknown product {sku_id}.")
        self.extra_orders.append({
            "customer_id": customer_id.strip().upper(), "sku_id": sku_id, "weekly_demand_mean_boxes": int(boxes),
            "cold_storage_requested": int(bool(cold)), "max_lead_time_h": float(max_lead_time_h),
            "lat": float(lat), "lon": float(lon), "state": state,
        })


def _id(value) -> str:
    if value is None or value != value:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # a spreadsheet turns 101 into 101.0 when another cell in the column is empty
    return str(value).strip().upper()


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """Trim names and ids. Rows keep their number in the sheet as the index, for messages about them."""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    df.index = range(2, len(df) + 2)
    df = df.dropna(how="all")
    for col in df.columns:
        if col in ID_COLUMNS:
            df[col] = [_id(v) for v in df[col]]
        elif col.endswith("_name") or col in ("state", "city"):
            df[col] = [None if v != v or v is None or not str(v).strip() else str(v).strip()[:60 if col in ("state", "city") else 120]
                       for v in df[col]]
    return df


def _check(sheet: str, df: pd.DataFrame) -> pd.DataFrame:
    """Every id and number is there and makes sense, or a message that names the sheet, the row and the reason."""
    def stop(row, why):
        raise DataError(f"{sheet}, row {row}: {why}.")

    df = df.copy()
    for col in [c for c in ID_COLUMNS if c in df.columns]:
        for row, v in df[col].items():
            if not v:
                stop(row, f"{col} is empty")
            if len(v) > 40:
                stop(row, f"{col} is longer than 40 characters")
    if key := KEYS.get(sheet):
        for row, v in df.loc[df.duplicated(key), key[0]].items():
            stop(row, f"{v} is in the sheet twice")
    for col, (low, included) in NUMBERS.items():
        if col not in df.columns:
            continue
        values = pd.to_numeric(df[col], errors="coerce")
        for row, v in values.items():
            raw = df.at[row, col]
            if raw is None or raw != raw:
                if col in OPTIONAL_NUMBERS:
                    continue
                stop(row, f"{col} is empty")
            if v != v:
                stop(row, f"{col} should be a number, not {str(raw)[:40]!r}")
            if v < low or (v == low and not included):
                stop(row, f"{col} is {v:g}, but should be {'at least' if included else 'more than'} {low:g}")
            if v > LARGEST.get(col, 1_000_000):
                stop(row, f"{col} is {v:g}, but should be at most {LARGEST.get(col, 1_000_000):g}")
        df[col] = values
    for col in [c for c in YES_NO if c in df.columns]:
        words = df[col].map(lambda v: "" if v is None or v != v else str(v).strip().lower(), na_action=None)
        for row, w in words.items():
            if w not in YES | NO:
                stop(row, f"{col} should be 1 or 0 (or yes or no), not {str(df.at[row, col])[:40]!r}")
        yes = words.isin(YES)
        if sheet == "Hubs":  # a hub that doesn't say is taken to have cold storage
            yes |= df[col].isna()
        df[col] = yes.astype(int)
    if sheet == "Hubs":
        if "dwell_h" in df.columns:
            df["dwell_h"] = df["dwell_h"].fillna(3.0)
        if "kind" in df.columns:
            df["kind"] = ["collection" if str(v).strip().lower() == "collection" else "distribution" for v in df["kind"]]
    return df


def _validate(tables: dict) -> None:
    for sheet, (_, required) in {**SHEETS, **OPTIONAL_SHEETS}.items():
        if tables.get(sheet) is None:
            continue
        missing = [c for c in required if c not in tables[sheet].columns]
        if missing:
            raise DataError(f"{sheet} is missing column(s): {', '.join(missing)}.")
        tables[sheet] = _check(sheet, tables[sheet])
    have = set(tables["Vehicles"]["vehicle_type_id"])
    lacking = [v for v in VEHICLE_ROLES if v not in have]
    if lacking:
        raise DataError(f"Vehicles needs these types: {', '.join(lacking)}.")
    grown = tables["Farm_Products"]
    for col, sheet in (("farm_id", "Farms"), ("sku_id", "Products")):
        known = set(tables[sheet][col])
        for row, v in grown[col].items():
            if v not in known:
                raise DataError(f"Farm_Products, row {row}: {v} isn't in the {sheet} sheet.")
    # The same farm and product twice means two fields, not a mistake
    tables["Farm_Products"] = grown.groupby(["farm_id", "sku_id"], as_index=False, sort=False)["daily_capacity_boxes"].sum()
    for sheet, df in tables.items():
        if df is not None:
            tables[sheet] = df.reset_index(drop=True)


def load_dataset(workbook_path: str | None, sample_dir: str) -> Dataset:
    """Read the workbook when it exists, otherwise the sample CSVs."""
    if workbook_path and os.path.exists(workbook_path):
        book = pd.read_excel(workbook_path, sheet_name=None)
        missing = [s for s in SHEETS if s not in book]
        if missing:
            raise DataError(f"Workbook is missing sheet(s): {', '.join(missing)}.")
        tables = {s: _clean(book[s]) for s in SHEETS}
        hubs = _clean(book["Hubs"]) if "Hubs" in book else None
        source = "workbook"
    else:
        tables = {s: _clean(pd.read_csv(os.path.join(sample_dir, f))) for s, (f, _) in SHEETS.items()}
        hub_file = os.path.join(sample_dir, OPTIONAL_SHEETS["Hubs"][0])
        hubs = _clean(pd.read_csv(hub_file)) if os.path.exists(hub_file) else None
        source = "sample"
    tables["Hubs"] = hubs
    _validate(tables)
    if "cold" not in tables["Vehicles"].columns:
        tables["Vehicles"]["cold"] = (tables["Vehicles"]["vehicle_type_id"] == "REEFER_TRK").astype(int)
    return Dataset(
        farms=tables["Farms"], products=tables["Products"], farm_products=tables["Farm_Products"],
        customers=tables["Customers"], demand=tables["Demand"], vehicles=tables["Vehicles"], source=source,
        hubs=tables["Hubs"],
    )
