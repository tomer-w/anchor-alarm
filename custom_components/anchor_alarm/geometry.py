"""Dependency-free spherical geometry helpers (WGS-84 lat/lon, mean Earth radius)."""

from __future__ import annotations

import math

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_NM = 1852.0
MS_PER_KNOT = METERS_PER_NM / 3600.0


def valid_coordinate(lat: object, lon: object) -> bool:
    """Return True when lat/lon are finite numbers within range."""
    if isinstance(lat, bool) or isinstance(lon, bool):
        return False
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return False
    return math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def normalize_bearing(deg: float) -> float:
    """Normalize to [0, 360)."""
    value = math.fmod(deg, 360.0)
    if value < 0:
        value += 360.0
    if value >= 360.0:
        value = 0.0
    return value


def normalize_lon(lon: float) -> float:
    """Normalize longitude to [-180, 180)."""
    return ((lon + 180.0) % 360.0) - 180.0


def signed_angle(deg: float) -> float:
    """Normalize to (-180, 180]."""
    value = normalize_bearing(deg)
    if value > 180.0:
        value -= 360.0
    return value


def angle_diff(a: float, b: float) -> float:
    """Absolute shortest difference between two bearings in [0, 180]."""
    return abs(signed_angle(a - b))


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    h = min(1.0, max(0.0, h))
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def initial_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float | None:
    """Initial great-circle bearing from point 1 to point 2; None when coincident."""
    if lat1 == lat2 and normalize_lon(lon1) == normalize_lon(lon2):
        return None
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    if x == 0 and y == 0:
        return None
    return normalize_bearing(math.degrees(math.atan2(y, x)))


def destination(lat: float, lon: float, bearing: float, distance: float) -> tuple[float, float]:
    """Destination point given start, true bearing (deg) and distance (m)."""
    d = distance / EARTH_RADIUS_M
    t = math.radians(bearing)
    p1 = math.radians(lat)
    l1 = math.radians(lon)
    sin_p2 = math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(t)
    sin_p2 = min(1.0, max(-1.0, sin_p2))
    p2 = math.asin(sin_p2)
    y = math.sin(t) * math.sin(d) * math.cos(p1)
    x = math.cos(d) - math.sin(p1) * sin_p2
    l2 = l1 + math.atan2(y, x)
    return math.degrees(p2), normalize_lon(math.degrees(l2))


def to_local(
    center_lat: float, center_lon: float, lat: float, lon: float
) -> tuple[float, float, float, float | None]:
    """Return (east, north, range, bearing) of a point in an anchor-centered plane."""
    rng = haversine(center_lat, center_lon, lat, lon)
    brg = initial_bearing(center_lat, center_lon, lat, lon)
    if brg is None or rng == 0:
        return 0.0, 0.0, 0.0, None
    rad = math.radians(brg)
    return rng * math.sin(rad), rng * math.cos(rad), rng, brg


def rode_length(horizontal: float, vertical: float | None) -> float:
    """Rode length from horizontal setback and vertical distance."""
    if vertical is None or vertical <= 0:
        return horizontal
    return math.hypot(horizontal, vertical)


def scope_ratio(rode: float, vertical: float | None) -> float | None:
    """Scope = rode / vertical; unknown without a positive vertical."""
    if vertical is None or vertical <= 0:
        return None
    return rode / vertical
