"""What one vehicle trip costs."""

from dataclasses import dataclass

# kg CO2 per litre of diesel burned. A commonly used tank-to-wheel factor; adjust in the scenario.
DIESEL_KG_CO2_PER_L = 2.68


@dataclass
class TripCost:
    km: float
    hours: float
    fuel_l: float
    fuel_rm: float
    cost_rm: float
    co2_kg: float


def trip_cost(vehicle: dict, km: float, *, fuel_price_rm: float, time_mult: float = 1.0,
              co2_per_l: float = DIESEL_KG_CO2_PER_L) -> TripCost:
    fuel_l = km * float(vehicle["fuel_l_per_km"])
    fuel_rm = fuel_l * fuel_price_rm
    cost = float(vehicle["fixed_cost_per_trip_rm"]) + fuel_rm + km * float(vehicle["maintenance_rm_per_km"])
    hours = km / float(vehicle["avg_speed_kmph"]) * time_mult
    return TripCost(km=km, hours=hours, fuel_l=fuel_l, fuel_rm=fuel_rm, cost_rm=cost, co2_kg=fuel_l * co2_per_l)


def spoiled_boxes(boxes: float, hours: float, shelf_life_h: float, rate_per_h: float) -> float:
    """Boxes lost when a trip runs past the product's shelf life (same rule as the original scripts)."""
    over = max(0.0, hours - shelf_life_h)
    return min(boxes, boxes * rate_per_h * over)
