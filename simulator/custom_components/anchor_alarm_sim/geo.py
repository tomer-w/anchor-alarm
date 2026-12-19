"""Minimal spherical helpers (kept independent from the main integration)."""

from __future__ import annotations

import math

EARTH_RADIUS_M = 6_371_008.8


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
    lon2 = math.degrees(l1 + math.atan2(y, x))
    return math.degrees(p2), ((lon2 + 180.0) % 360.0) - 180.0
