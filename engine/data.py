"""Loading and validating the planning data."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import pandas as pd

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
        return lines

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


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    for col in ID_COLUMNS:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip().str.upper()
    return df


def _validate(tables: dict) -> None:
    for sheet, (_, required) in SHEETS.items():
        missing = [c for c in required if c not in tables[sheet].columns]
        if missing:
            raise DataError(f"{sheet} is missing column(s): {', '.join(missing)}.")
    have = set(tables["Vehicles"]["vehicle_type_id"])
    lacking = [v for v in VEHICLE_ROLES if v not in have]
    if lacking:
        raise DataError(f"Vehicles needs these types: {', '.join(lacking)}.")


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
    _validate(tables)
    if hubs is not None:
        missing = [c for c in OPTIONAL_SHEETS["Hubs"][1] if c not in hubs.columns]
        if missing:
            raise DataError(f"Hubs is missing column(s): {', '.join(missing)}.")
    if "cold" not in tables["Vehicles"].columns:
        tables["Vehicles"]["cold"] = (tables["Vehicles"]["vehicle_type_id"] == "REEFER_TRK").astype(int)
    return Dataset(
        farms=tables["Farms"], products=tables["Products"], farm_products=tables["Farm_Products"],
        customers=tables["Customers"], demand=tables["Demand"], vehicles=tables["Vehicles"], source=source,
        hubs=hubs,
    )
