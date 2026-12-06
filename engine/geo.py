"""Distances. Road distance is estimated as great-circle distance times a detour factor
(1.3, as in the original Proposal A/B scripts) until a road-network service is added."""

import math

EARTH_RADIUS_KM = 6371.0
ROAD_FACTOR = 1.3


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return EARTH_RADIUS_KM * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def road_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return haversine_km(lat1, lon1, lat2, lon2) * ROAD_FACTOR


def path_km(points: list) -> float:
    """Length of a path through [(lat, lon), ...] in road km."""
    return sum(road_km(a[0], a[1], b[0], b[1]) for a, b in zip(points, points[1:]))
