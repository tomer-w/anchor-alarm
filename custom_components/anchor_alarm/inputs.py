"""Normalize Home Assistant states into engine observations."""

from __future__ import annotations

import math

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State

from .geometry import MS_PER_KNOT

ATTR_LATITUDE = "latitude"
ATTR_LONGITUDE = "longitude"
ATTR_GPS_ACCURACY = "gps_accuracy"

_LENGTH = {
    None: 1.0,
    "": 1.0,
    "m": 1.0,
    "cm": 0.01,
    "mm": 0.001,
    "km": 1000.0,
    "ft": 0.3048,
    "in": 0.0254,
    "yd": 0.9144,
    "fathom": 1.8288,
    "fathoms": 1.8288,
}
_SPEED_TO_KN = {
    None: 1.0,
    "": 1.0,
    "kn": 1.0,
    "kt": 1.0,
    "kts": 1.0,
    "knots": 1.0,
    "m/s": 1.0 / MS_PER_KNOT,
    "km/h": 1.0 / 1.852,
    "mph": 0.868976,
    "ft/s": 0.592484,
}
_ANGLE = {None, "", "°", "deg", "degrees"}

UNIT_KIND = {
    "depth": "length",
    "wind_speed": "speed",
    "sog": "speed",
    "awa": "angle",
    "wind_dir": "angle",
    "heading": "angle",
    "variation": "angle",
}


class UnsupportedUnit(ValueError):
    """The entity reports a unit we cannot convert."""


def is_missing(state: State | None) -> bool:
    """True for absent/unknown/unavailable."""
    return state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE, "")


def convert(kind: str, value: float, unit: str | None) -> float:
    """Convert to meters, knots or degrees."""
    if kind == "length":
        if unit not in _LENGTH:
            raise UnsupportedUnit(unit)
        return value * _LENGTH[unit]
    if kind == "speed":
        if unit not in _SPEED_TO_KN:
            raise UnsupportedUnit(unit)
        return value * _SPEED_TO_KN[unit]
    if unit not in _ANGLE:
        raise UnsupportedUnit(unit)
    return value


def numeric_reading(key: str, state: State | None) -> float | None:
    """Return the normalized numeric value, or None if unusable."""
    if is_missing(state):
        return None
    try:
        value = float(state.state)
    except TypeError, ValueError:
        return None
    if not math.isfinite(value):
        return None
    try:
        return convert(UNIT_KIND[key], value, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT))
    except UnsupportedUnit:
        return None


def is_unitless(key: str, state: State | None) -> bool:
    """True when a length or speed input has a numeric state but no unit (assumed m or kn)."""
    if UNIT_KIND[key] == "angle" or is_missing(state):
        return False
    return state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) in (None, "")


def tracker_position(state: State | None) -> tuple[float, float, float | None] | None:
    """Return (lat, lon, accuracy) from a device tracker state, or None."""
    if is_missing(state):
        return None
    lat = state.attributes.get(ATTR_LATITUDE)
    lon = state.attributes.get(ATTR_LONGITUDE)
    try:
        lat = float(lat)
        lon = float(lon)
    except TypeError, ValueError:
        return None
    acc = state.attributes.get(ATTR_GPS_ACCURACY)
    try:
        acc = None if acc is None else float(acc)
    except TypeError, ValueError:
        acc = None
    return lat, lon, acc


def tracker_sog(state: State) -> float | None:
    """Read a tracker's `speed` attribute (m/s, the usual HA tracker unit) in knots."""
    speed = state.attributes.get("speed")
    if isinstance(speed, int | float) and not isinstance(speed, bool) and math.isfinite(speed) and speed >= 0:
        return convert("speed", speed, "m/s")
    return None
