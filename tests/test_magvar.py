"""World Magnetic Model variation and its per-boat cache."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging

import pytest

from custom_components.anchor_alarm import magvar
from custom_components.anchor_alarm.geometry import destination


@pytest.fixture(scope="module")
def model():
    return magvar.load_model()


@pytest.mark.parametrize(
    ("lat", "lon", "utc", "expected"),
    [
        # WMM2025 report test values (sea level, 2025.0)
        (80.0, 0.0, datetime(2025, 1, 1, tzinfo=UTC), 1.28),
        (0.0, 120.0, datetime(2025, 1, 1, tzinfo=UTC), -0.16),
        # Eastern Caribbean: about 15° west
        (13.0, -61.2, datetime(2026, 12, 24, tzinfo=UTC), -15.58),
    ],
)
def test_known_declinations(model, lat: float, lon: float, utc: datetime, expected: float) -> None:
    assert magvar.declination(model, lat, lon, utc) == pytest.approx(expected, abs=0.05)


def test_outside_model_life_span_raises(model) -> None:
    with pytest.raises(ValueError):
        magvar.declination(model, 13.0, -61.2, datetime(2031, 1, 1, tzinfo=UTC))


def test_decimal_year() -> None:
    assert magvar.decimal_year(datetime(2026, 1, 1, tzinfo=UTC)) == 2026.0
    assert magvar.decimal_year(datetime(2026, 7, 2, 12, tzinfo=UTC)) == pytest.approx(2026.5, abs=0.001)


def test_cache_refreshes_after_long_move_or_a_day() -> None:
    calls: list[tuple[float, float, datetime]] = []

    def compute(lat: float, lon: float, utc: datetime) -> float:
        calls.append((lat, lon, utc))
        return float(len(calls))

    cache = magvar.VariationCache(compute)
    t0 = datetime(2026, 6, 1, tzinfo=UTC)
    assert cache(13.0, -61.2, t0) == 1.0
    near = destination(13.0, -61.2, 90, 9_000)
    assert cache(*near, t0 + timedelta(hours=23)) == 1.0
    far = destination(13.0, -61.2, 90, 11_000)
    assert cache(*far, t0 + timedelta(hours=1)) == 2.0
    assert cache(*far, t0 + timedelta(hours=25)) == 3.0
    assert len(calls) == 3


def test_cache_model_error_is_unknown_and_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    def compute(lat: float, lon: float, utc: datetime) -> float:
        raise ValueError("Time extends beyond model 5-year life span")

    cache = magvar.VariationCache(compute)
    t0 = datetime(2031, 6, 1, tzinfo=UTC)
    with caplog.at_level(logging.WARNING):
        assert cache(13.0, -61.2, t0) is None
        assert cache(13.0, -61.2, t0 + timedelta(days=2)) is None
    assert sum("World Magnetic Model" in r.getMessage() for r in caplog.records) == 1


def test_cache_diagnostics_round_the_position() -> None:
    cache = magvar.VariationCache(lambda lat, lon, utc: -14.234)
    assert cache.diagnostics() == {"variation_deg": None, "computed_for_time": None, "computed_near": None}
    cache(13.0123, -61.2456, datetime(2026, 6, 1, 12, 34, 56, tzinfo=UTC))
    assert cache.diagnostics() == {
        "variation_deg": -14.2,
        "computed_for_time": "2026-06-01T12:34+00:00",
        "computed_near": {"lat_deg": 13, "lon_deg": -61},
    }
