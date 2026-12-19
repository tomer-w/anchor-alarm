"""Generate/verify the shared zone fixture used by the JavaScript renderer tests."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.anchor_alarm.geometry import destination, to_local
from custom_components.anchor_alarm.zone import ZoneDescriptor

FIXTURE = Path(__file__).parent / "fixtures" / "zone_cases.json"
ZONES = [
    ZoneDescriptor(36.0, -5.0, "circle", 40.0, warning_distance=10),
    ZoneDescriptor(36.0, -5.0, "wind_shaped", 50.0, 10.0, 0.0, 60.0, 10),
    ZoneDescriptor(-33.9, 151.2, "wind_shaped", 60.0, 0.0, 350.0, 30.0, 5),
    ZoneDescriptor(0.0, 179.9998, "wind_shaped", 45.0, 20.0, 90.0, 100.0, 10),
]
PROBES = [(b, d) for b in range(0, 360, 30) for d in (3, 9, 15, 30, 44, 49, 55, 70)]


def build() -> list[dict]:
    """Expected containment for probe points around each zone."""
    cases = []
    for zone in ZONES:
        points = []
        for bearing, dist in PROBES:
            lat, lon = destination(zone.latitude, zone.longitude, bearing, dist)
            _e, _n, rng, brg = to_local(zone.latitude, zone.longitude, lat, lon)
            points.append(
                {
                    "lat": lat,
                    "lon": lon,
                    "inside": zone.contains(rng, brg),
                    "warning": zone.in_warning(rng, brg),
                }
            )
        cases.append({"zone": zone.as_dict(), "points": points})
    return cases


def test_fixture_matches_python_model() -> None:
    expected = build()
    if not FIXTURE.exists():  # pragma: no cover - regenerate helper
        FIXTURE.parent.mkdir(exist_ok=True)
        FIXTURE.write_text(json.dumps(expected, indent=1))
    assert json.loads(FIXTURE.read_text()) == json.loads(json.dumps(expected))
