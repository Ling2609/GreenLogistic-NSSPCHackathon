"""Distances.

By default road distance is great-circle distance times a detour factor (1.3, as in the original
Proposal A/B scripts). Set GREENLOGISTICS_OSRM_URL (for example http://localhost:5000, an OSRM
server loaded with the Malaysia extract) and call ``prefetch`` with every place in the dataset:
real road distances are then fetched once as a matrix and used everywhere. Any pair that is not
in the matrix, or any failure to reach OSRM, falls back to the estimate.
"""

from __future__ import annotations

import json
import logging
import math
import os
import urllib.request

EARTH_RADIUS_KM = 6371.0
ROAD_FACTOR = 1.3
OSRM_CHUNK = 100  # places per table request; the public demo server allows 100

log = logging.getLogger(__name__)
_road: dict[tuple, float] = {}  # (lat1, lon1, lat2, lon2) rounded -> road km from OSRM
_places: set = set()  # places covered by _road
_source = "estimate"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return EARTH_RADIUS_KM * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _key(lat: float, lon: float) -> tuple:
    return (round(float(lat), 5), round(float(lon), 5))


def road_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    if _road:
        km = _road.get(_key(lat1, lon1) + _key(lat2, lon2))
        if km is not None:
            return km
    return haversine_km(lat1, lon1, lat2, lon2) * ROAD_FACTOR


def path_km(points: list) -> float:
    """Length of a path through [(lat, lon), ...] in road km."""
    return sum(road_km(a[0], a[1], b[0], b[1]) for a, b in zip(points, points[1:]))


def distance_source() -> dict:
    """What road_km is using right now, for the status endpoint."""
    return {"source": _source, "pairs": len(_road), "road_factor": ROAD_FACTOR}


def _changed() -> None:
    from . import routing  # routes cached for the old distances are stale now
    routing._memo.clear()


def clear() -> None:
    global _source
    _road.clear()
    _places.clear()
    _source = "estimate"
    _changed()


def _fetch(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 (operator-set URL)
        return json.loads(resp.read().decode())


def prefetch(points, base_url: str | None = None, timeout: float = 20.0, fetch=_fetch) -> bool:
    """Fetch a road distance matrix for points [(lat, lon), ...] from OSRM's table service.
    Returns True when OSRM distances are in use. Without a URL, does nothing."""
    global _source
    base_url = (base_url if base_url is not None else os.environ.get("GREENLOGISTICS_OSRM_URL", "")).rstrip("/")
    if not base_url:
        return False
    places = sorted({_key(lat, lon) for lat, lon in points})
    if len(places) < 2:
        return False
    if _source == "osrm" and set(places) <= _places:
        return True  # nothing new since the last fetch
    found: dict[tuple, float] = {}
    try:
        for i in range(0, len(places), OSRM_CHUNK):
            for j in range(0, len(places), OSRM_CHUNK):
                src, dst = places[i:i + OSRM_CHUNK], places[j:j + OSRM_CHUNK]
                coords = ";".join(f"{lon},{lat}" for lat, lon in src + dst)
                sources = ";".join(str(k) for k in range(len(src)))
                dests = ";".join(str(len(src) + k) for k in range(len(dst)))
                data = fetch(f"{base_url}/table/v1/driving/{coords}?annotations=distance"
                             f"&sources={sources}&destinations={dests}", timeout)
                if data.get("code") != "Ok":
                    raise RuntimeError(data.get("message") or data.get("code"))
                for a, row in zip(src, data["distances"]):
                    for b, metres in zip(dst, row):
                        if metres is not None:
                            found[a + b] = metres / 1000.0
    except Exception as exc:  # network, bad URL, server error: keep the estimate
        log.warning("OSRM distances unavailable (%s); using straight-line x %.1f", exc, ROAD_FACTOR)
        return False
    _road.clear()
    _road.update(found)
    _changed()
    _places.clear()
    _places.update(places)
    _source = "osrm"
    log.info("Loaded %d OSRM road distances for %d places", len(found), len(places))
    return True


def dataset_points(data) -> list[tuple]:
    """Every place a truck can start or stop at in a Dataset."""
    pts = [(r.lat, r.lon) for r in data.farms.itertuples()]
    pts += [(r.lat, r.lon) for r in data.customers.itertuples()]
    if getattr(data, "hubs", None) is not None:
        pts += [(r.lat, r.lon) for r in data.hubs.itertuples()]
    return pts
