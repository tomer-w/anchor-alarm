"""The one place that reads AIS target trackers (see docs/design-ais.md).

Any integration can publish nearby vessels as ``device_tracker`` entities with
``vessel_role: ais_target``. Names and units follow ha-nmea2000's tracker contract:
``mmsi`` (9-digit string), ``last_seen`` (UTC ISO time of the last valid position, the only
freshness source; a tracker without it is ignored), ``vessel_name``, ``callsign``, ``ship_type``/``ship_type_code``,
``ais_class``, ``navigation_status_code``, ``speed`` (m/s), ``course`` and ``heading``
(degrees true), ``length`` and ``beam`` (m). Unknown values are omitted. The draft names
``name``, ``sog`` (kn), ``cog`` and ``nav_status`` are still read as fallbacks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
from typing import Any

from .const import AIS_ROLE
from .geometry import MS_PER_KNOT, normalize_bearing, valid_coordinate

TEXT_MAX = 32
HEADING_UNAVAILABLE = 511
UNAVAILABLE_STATES = ("unavailable", "unknown")


@dataclass(frozen=True, slots=True)
class AisTarget:
    """One AIS vessel as last reported."""

    entity_id: str
    mmsi: str
    lat: float
    lon: float
    last_seen: float  # UNIX time of the last position report
    sog: float | None = None  # knots
    cog: float | None = None  # degrees true
    heading: float | None = None  # degrees true
    name: str | None = None
    callsign: str | None = None
    ship_type: str | None = None
    ais_class: str | None = None
    nav_status: int | None = None
    length: float | None = None  # metres
    beam: float | None = None  # metres


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return number if math.isfinite(number) else None


def _angle(value: Any) -> float | None:
    number = _number(value)
    if number is None or number < 0 or number >= HEADING_UNAVAILABLE:
        return None
    return normalize_bearing(number)


def _positive(value: Any) -> float | None:
    number = _number(value)
    return number if number is not None and number > 0 else None


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:TEXT_MAX] or None


def _mmsi(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        value = f"{value:09d}"
    text = str(value).strip()
    return text if len(text) == 9 and text.isdigit() else None


def _timestamp(value: Any) -> float | None:
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return None
        return parsed.timestamp()
    return None


def is_ais_tracker(attributes: dict[str, Any]) -> bool:
    """True when the attributes carry the AIS target marker."""
    return attributes.get("vessel_role") == AIS_ROLE


def parse_mmsi(value: Any) -> str | None:
    """A 9-digit MMSI string, or None."""
    return _mmsi(value)


def parse_target(state: Any) -> AisTarget | None:
    """Build an AisTarget from a Home Assistant state, or None when it isn't a usable target."""
    if state is None or state.state in UNAVAILABLE_STATES:
        return None
    attrs = state.attributes
    if not is_ais_tracker(attrs):
        return None
    lat, lon = attrs.get("latitude"), attrs.get("longitude")
    mmsi = _mmsi(attrs.get("mmsi"))
    if mmsi is None or not valid_coordinate(lat, lon):
        return None
    last_seen = _timestamp(attrs.get("last_seen"))
    if last_seen is None:
        # State writes are not position reports: without a report time freshness is unknown.
        return None
    sog = None
    if (speed := _number(attrs.get("speed"))) is not None:
        sog = speed / MS_PER_KNOT
    elif (knots := _number(attrs.get("sog"))) is not None:
        sog = knots
    if sog is not None and sog < 0:
        sog = None
    nav = _number(attrs.get("navigation_status_code"))
    if nav is None:
        nav = _number(attrs.get("nav_status"))
    ship_type = attrs.get("ship_type")
    if ship_type is None:
        ship_type = attrs.get("ship_type_code")
    course = attrs.get("course")
    return AisTarget(
        entity_id=state.entity_id,
        mmsi=mmsi,
        lat=float(lat),
        lon=float(lon),
        last_seen=last_seen,
        sog=sog,
        cog=_angle(course if course is not None else attrs.get("cog")),
        heading=_angle(attrs.get("heading")),
        name=_text(attrs.get("vessel_name") or attrs.get("name")),
        callsign=_text(attrs.get("callsign")),
        ship_type=_text(ship_type),
        ais_class=_text(attrs.get("ais_class")),
        nav_status=int(nav) if nav is not None and nav >= 0 else None,
        length=_positive(attrs.get("length")),
        beam=_positive(attrs.get("beam")),
    )
