"""Preset what-if scenarios. Every field can also be overridden per request."""

from dataclasses import dataclass, replace
from typing import Optional


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    demand_mult: float = 1.0      # multiplies every order line
    time_mult: float = 1.0        # multiplies travel time (traffic, weather)
    shock_location: Optional[str] = None  # farms at this location_id lose part of their supply
    yield_shock: float = 0.8      # share of capacity left at the shocked location
    fuel_price_rm: float = 2.05   # RM per litre of diesel
    co2_per_l: float = 2.68       # kg CO2 per litre
    round_trip: bool = True       # vehicles drive back to where they started
    deliveries_per_week: int = 1  # the week's demand and supply are split over this many delivery days

    def with_overrides(self, **kw) -> "Scenario":
        return replace(self, **{k: v for k, v in kw.items() if v is not None})


SCENARIOS = [
    Scenario("S0", "Normal week"),
    Scenario("S1", "Peak demand (+30%)", demand_mult=1.3),
    Scenario("S2a", "Supply shock at LOC_CH", shock_location="LOC_CH"),
    Scenario("S2b", "Supply shock at LOC_BB", shock_location="LOC_BB"),
    Scenario("S2c", "Supply shock at LOC_AH", shock_location="LOC_AH"),
    Scenario("S3", "Heavy traffic (+40% travel time)", time_mult=1.4),
    Scenario("S4", "Fresh deliveries 6 days a week", deliveries_per_week=6),
]


def scenario_by_id(scenario_id: str) -> Scenario:
    for s in SCENARIOS:
        if s.id.upper() == str(scenario_id).upper():
            return s
    raise KeyError(scenario_id)
