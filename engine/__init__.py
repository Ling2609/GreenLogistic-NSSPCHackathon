"""GreenLogistics planning engine.

Pure Python planning code shared by the API and the tests:

- ``data``: load the workbook (or the sample CSVs) into a validated ``Dataset``.
- ``geo``: distances.
- ``costs``: what one vehicle trip costs in time, fuel, ringgit and CO2.
- ``allocate``: which farm supplies which order line.
- ``proposals``: Option A (direct) and Option B (regional milk runs).
- ``hubs``: Option C, collection and distribution hubs, and choosing which to open.
- ``scenarios``: preset what-ifs (peak demand, supply shock, fuel price).
"""

from .data import Dataset, load_dataset
from .scenarios import Scenario, SCENARIOS, scenario_by_id
from .proposals import plan, compare, OPTIONS

__all__ = ["Dataset", "load_dataset", "Scenario", "SCENARIOS", "scenario_by_id", "plan", "compare", "OPTIONS"]
