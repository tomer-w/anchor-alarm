"""Pure geometry, zone and wind smoothing tests."""

from __future__ import annotations

import math

import pytest

from custom_components.anchor_alarm.geometry import (
    angle_diff,
    destination,
    haversine,
    initial_bearing,
    rode_length,
    scope_ratio,
    signed_angle,
    to_local,
    valid_coordinate,
)
from custom_components.anchor_alarm.wind import WindSmoother
from custom_components.anchor_alarm.zone import SHAPE_CIRCLE, SHAPE_WIND_SHAPED, ZoneDescriptor


def test_haversine_one_degree_latitude() -> None:
    assert haversine(0, 0, 1, 0) == pytest.approx(111_195, rel=0.001)


@pytest.mark.parametrize(
    ("lat", "lon", "bearing", "dist"),
    [(36.0, -5.0, 90, 30), (0.0, 179.9999, 90, 50), (-33.9, 151.2, 315, 120), (0, 0, 0, 10)],
)
def test_destination_roundtrip(lat: float, lon: float, bearing: float, dist: float) -> None:
    lat2, lon2 = destination(lat, lon, bearing, dist)
    assert haversine(lat, lon, lat2, lon2) == pytest.approx(dist, rel=0.001)
    assert angle_diff(initial_bearing(lat, lon, lat2, lon2), bearing) < 0.01


def test_dateline_wraps() -> None:
    lat2, lon2 = destination(0.0, 179.9999, 90, 50)
    assert lon2 < 0
    assert haversine(0.0, 179.9999, lat2, lon2) == pytest.approx(50, rel=0.001)


def test_coincident_has_no_bearing() -> None:
    assert initial_bearing(1, 2, 1, 2) is None
    assert to_local(1, 2, 1, 2) == (0.0, 0.0, 0.0, None)


def test_angles() -> None:
    assert angle_diff(350, 10) == pytest.approx(20)
    assert signed_angle(270) == pytest.approx(-90)
    assert signed_angle(180) == pytest.approx(180)


def test_valid_coordinate() -> None:
    assert valid_coordinate(0, 0)
    assert not valid_coordinate(91, 0)
    assert not valid_coordinate(float("nan"), 0)
    assert not valid_coordinate(True, 0)
    assert not valid_coordinate("1", 0)


def test_rode_and_scope() -> None:
    rode = rode_length(30, 6)
    assert rode == pytest.approx(30.594, abs=0.001)
    assert scope_ratio(rode, 6) == pytest.approx(5.099, abs=0.001)
    assert rode_length(30, None) == 30
    assert scope_ratio(30, None) is None


def _sector(inner: float = 10.0, half: float = 60.0, axis: float = 0.0) -> ZoneDescriptor:
    return ZoneDescriptor(0, 0, SHAPE_WIND_SHAPED, 50.0, inner, axis, half, 10.0)


def test_circle_contains_and_warning() -> None:
    zone = ZoneDescriptor(0, 0, SHAPE_CIRCLE, 50.0, warning_distance=10)
    assert zone.contains(50, 0)
    assert not zone.contains(50.1, 0)
    assert not zone.in_warning(39, 0)
    assert zone.in_warning(40, 0)
    assert zone.in_warning(60, 0)
    assert zone.distance_to_boundary(30, 123) == pytest.approx(20)


def test_sector_contains() -> None:
    zone = _sector()
    assert zone.contains(45, 30)
    assert zone.contains(45, 300)  # -60 is on the edge
    assert not zone.contains(45, 90)
    assert zone.contains(9, 180)  # protected inner disk upwind
    assert not zone.contains(11, 180)
    assert zone.contains(0, None)


def test_sector_boundary_distances() -> None:
    zone = _sector()
    # On the axis, 30 m out: nearest exterior is the outer arc (20 m) vs side segments
    side = 30 * math.sin(math.radians(60))
    assert zone.distance_to_boundary(30, 0) == pytest.approx(min(20, side))
    # Upwind inside the inner disk: distance to the exposed inner arc
    assert zone.distance_to_boundary(4, 180) == pytest.approx(6)
    # Outside beside the sector: distance to side segment
    assert zone.distance_to_boundary(30, 90) == pytest.approx(30 * math.sin(math.radians(30)))
    # Beyond the arc endpoint: distance to the endpoint
    ex, ey = 50 * math.sin(math.radians(60)), 50 * math.cos(math.radians(60))
    px, py = 70 * math.sin(math.radians(80)), 70 * math.cos(math.radians(80))
    assert zone.distance_to_boundary(70, 80) == pytest.approx(math.hypot(px - ex, py - ey))


def test_sector_warning_band_and_protected_disk() -> None:
    zone = _sector(inner=20)
    assert zone.in_warning(45, 0)  # within 10 m of the arc
    assert not zone.in_warning(25, 0)
    assert not zone.in_warning(15, 180)  # protected inner disk never warns
    assert zone.in_warning(25, 180)  # outside


def test_sector_180_equals_circle_and_full_inner() -> None:
    assert not _sector(half=180).is_sector
    full = ZoneDescriptor(0, 0, SHAPE_WIND_SHAPED, 50.0, 50.0, 0, 60, 10)
    assert not full.is_sector
    assert not full.in_warning(45, 180)
    assert full.in_warning(51, 180)


def test_sector_across_north() -> None:
    zone = _sector(axis=350, half=30)
    assert zone.contains(40, 15)
    assert not zone.contains(40, 30)


def test_wind_smoother_across_north() -> None:
    sm = WindSmoother(120)
    sm.add(0, 350)
    sm.add(60, 10)
    value = sm.value(120)
    assert angle_diff(value, 0) < 0.5


def test_wind_smoother_reversal_turns_clockwise() -> None:
    sm = WindSmoother(100)
    sm.add(0, 0)
    sm.add(50, 180)
    assert sm.value(100) == pytest.approx(90)


def test_wind_smoother_seed_and_reset() -> None:
    sm = WindSmoother(120)
    assert sm.value(0) is None
    sm.add(5, 200)
    assert sm.value(5) == pytest.approx(200)
    sm.reset()
    assert not sm.has_data
