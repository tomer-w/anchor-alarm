"""AIS adapter, index and history (pure; synthetic MMSIs and names only)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import math
from types import SimpleNamespace

import pytest

from custom_components.anchor_alarm import const as c
from custom_components.anchor_alarm.ais import (
    AGE_HIDDEN,
    AGE_LIVE,
    AGE_STALE,
    KIND_FOOTPRINT,
    KIND_SWING,
    AisHistory,
    AisIndex,
    age_class,
    estimate_swing,
)
from custom_components.anchor_alarm.ais_adapter import AisTarget, parse_mmsi, parse_target
from custom_components.anchor_alarm.geometry import MS_PER_KNOT, destination, haversine

LAT, LON = 36.0, -5.0
T0 = datetime(2026, 7, 1, 2, 0, tzinfo=UTC)


def _state(attrs: dict, state: str = "not_home", entity_id: str = "device_tracker.sim_ais_1"):
    return SimpleNamespace(entity_id=entity_id, state=state, attributes=attrs, last_updated=T0)


def _contract(**extra) -> dict:
    """Attributes as ha-nmea2000 publishes them (unknown values omitted)."""
    return {
        "vessel_role": "ais_target",
        "mmsi": "999000001",
        "latitude": LAT,
        "longitude": LON,
        "gps_accuracy": None,
        "last_seen": (T0 - timedelta(seconds=30)).isoformat(),
        "vessel_name": "SIM ALPHA",
        "callsign": "SIM1",
        "ship_type": "Sailing",
        "ship_type_code": 36,
        "ais_class": "B",
        "navigation_status": "At anchor",
        "navigation_status_code": 1,
        "speed": 0.2 * MS_PER_KNOT,
        "course": 271,
        "heading": 268,
        "length": 12.5,
        "beam": 4.1,
        "position_accuracy": "high",
        "position_pgn": 129039,
        **extra,
    }


def test_adapter_reads_the_nmea2000_contract() -> None:
    target = parse_target(_state(_contract()))
    assert target == AisTarget(
        entity_id="device_tracker.sim_ais_1",
        mmsi="999000001",
        lat=LAT,
        lon=LON,
        last_seen=(T0 - timedelta(seconds=30)).timestamp(),
        sog=pytest.approx(0.2),
        cog=271.0,
        heading=268.0,
        name="SIM ALPHA",
        callsign="SIM1",
        ship_type="Sailing",
        ais_class="B",
        nav_status=1,
        length=12.5,
        beam=4.1,
    )


def test_adapter_minimal_and_fallbacks() -> None:
    minimal = {"vessel_role": "ais_target", "mmsi": 999000002, "latitude": LAT, "longitude": LON}
    target = parse_target(_state(minimal))
    assert target is not None
    assert target.mmsi == "999000002"
    assert target.last_seen == T0.timestamp()  # no last_seen: the state time
    assert target.sog is target.heading is target.name is target.nav_status is None
    draft = parse_target(
        _state({**minimal, "sog": 3.0, "cog": 45, "nav_status": 5, "name": "  SIM   BRAVO ", "heading": 511})
    )
    assert (draft.sog, draft.cog, draft.nav_status, draft.name, draft.heading) == (
        3.0,
        45.0,
        5,
        "SIM BRAVO",
        None,
    )
    assert parse_target(_state({**minimal, "ship_type_code": 36})).ship_type == "36"


@pytest.mark.parametrize(
    ("attrs", "state"),
    [
        ({"vessel_role": "own_ship"}, "not_home"),
        ({"mmsi": "12345"}, "not_home"),
        ({"latitude": None, "longitude": None}, "not_home"),  # disconnect clears coordinates
        ({"latitude": 95}, "not_home"),
        ({}, "unavailable"),
    ],
)
def test_adapter_rejects(attrs: dict, state: str) -> None:
    assert parse_target(_state(_contract(**attrs), state)) is None


def test_parse_mmsi() -> None:
    assert parse_mmsi("999000001") == "999000001"
    assert parse_mmsi(1) == "000000001"
    assert parse_mmsi("99900000x") is None
    assert parse_mmsi(True) is None


def _target(i: int, distance: float, seen: float, bearing: float = 0.0, **kw) -> AisTarget:
    lat, lon = destination(LAT, LON, bearing, distance)
    return AisTarget(f"device_tracker.sim_ais_{i}", f"9990000{i:02d}", lat, lon, seen, **kw)


def test_age_classes() -> None:
    assert age_class(0) == AGE_LIVE
    assert age_class(c.AIS_FADE_S) == AGE_STALE
    assert age_class(c.AIS_HIDE_S) == AGE_HIDDEN


def test_index_filters_range_age_own_and_caps() -> None:
    index = AisIndex()
    now = 10_000.0
    for i in range(30):
        index.update(_target(i, 20 + 10 * i, now - 30))
    index.update(_target(40, 50, now - c.AIS_HIDE_S))  # hidden
    index.update(_target(41, 5000, now))  # out of range
    rev = index.revision
    assert not index.update(_target(0, 20, now - 30))  # unchanged report
    assert index.revision == rev
    found = index.nearby(LAT, LON, now, 500, 20, exclude_mmsi={"999000000"})
    assert len(found) == 20
    assert found[0].target.mmsi == "999000001"
    assert [n.distance for n in found] == sorted(n.distance for n in found)
    assert found[0].fresh
    assert index.remove("device_tracker.sim_ais_1")
    assert not index.remove("device_tracker.sim_ais_1")


def test_history_cadence_bounds_and_eviction() -> None:
    history = AisHistory()
    history.reset("s1")
    a = _target(1, 50, 0.0)
    assert history.record(a, {a.mmsi}, 2)
    assert not history.record(a, {a.mmsi}, 2)  # same report
    assert not history.record(_target(1, 51, 30.0), {a.mmsi}, 2)  # within 60 s
    assert history.record(_target(1, 52, 61.0), {a.mmsi}, 2)
    b = _target(2, 80, 61.0)
    assert history.record(b, {a.mmsi, b.mmsi}, 2)
    rows = history.since(None)
    assert [r[0] for r in rows] == [1, 2, 3]
    assert [r[2] for r in rows] == [a.mmsi, a.mmsi, b.mmsi]
    assert history.since(2) == rows[2:]
    epoch = history.epoch
    # Full: a new boat may only replace one that is no longer among the nearest.
    d = _target(3, 90, 70.0)
    assert not history.record(d, {a.mmsi, b.mmsi, d.mmsi}, 2)
    assert history.record(d, {a.mmsi, d.mmsi}, 2)
    assert set(history.tracks) == {a.mmsi, d.mmsi}
    assert history.epoch == epoch + 1
    # Age bound: everything older than 12 h goes, and empty boats with it.
    history.trim(61.0 + c.AIS_HISTORY_MAX_AGE_S + 1)
    assert set(history.tracks) == {d.mmsi}
    samples = history.samples(d.mmsi, 0, 100)
    assert samples[0][0] == 70.0


def test_history_memory_bound() -> None:
    history = AisHistory()
    history.reset("s1")
    for step in range(c.AIS_HISTORY_MAX_PER_BOAT + 50):
        for i in range(20):
            history.record(_target(i, 30 + i, step * 60.0), {f"9990000{i:02d}" for i in range(20)}, 20)
    assert history.row_count == 20 * c.AIS_HISTORY_MAX_PER_BOAT
    # Six doubles per row in flat arrays.
    assert sum(t.rows.buffer_info()[1] * t.rows.itemsize for t in history.tracks.values()) < 800_000


# ---------------------------------------------------------------------------- phase 2: swing circles


def _swing_samples(count: int = 16, step: float = 60.0, headings=(60.0, 90.0, 120.0), sog: float = 0.1):
    """A boat on a 30 m rode around (LAT, LON), pointing at it with the given headings."""
    now = 10_000.0
    rows = []
    for i in range(count):
        heading = headings[i % len(headings)]
        lat, lon = destination(LAT, LON, (heading + 180) % 360, 30)
        rows.append((now - (count - 1 - i) * step, lat, lon, heading, sog))
    return rows, now


def test_swing_estimate_finds_the_anchor() -> None:
    rows, now = _swing_samples()
    est = estimate_swing(rows, None, 12.0, 30.0, now)
    assert est is not None and est.kind == KIND_SWING
    assert haversine(est.lat, est.lon, LAT, LON) < 1.0
    assert est.radius == pytest.approx(36.0)


def test_swing_estimate_needs_enough_history() -> None:
    rows, now = _swing_samples(count=4)
    assert estimate_swing(rows, 1, 12.0, 30.0, now) is None
    rows, now = _swing_samples(count=10, step=60.0)  # 9 min span < 15 min
    assert estimate_swing(rows, 1, 12.0, 30.0, now) is None


def test_moving_boat_gets_no_circle() -> None:
    rows, now = _swing_samples(sog=4.0)
    assert estimate_swing(rows, None, 12.0, 30.0, now) is None
    # Reported at anchor wins over a noisy SOG.
    assert estimate_swing(rows, c.AIS_NAV_AT_ANCHOR, 12.0, 30.0, now) is not None
    # No SOG and no status: not known to be anchored.
    rows = [(t, lat, lon, h, math.nan) for t, lat, lon, h, _ in rows]
    assert estimate_swing(rows, None, 12.0, 30.0, now) is None


def test_footprint_without_heading() -> None:
    rows, now = _swing_samples()
    rows = [(t, lat, lon, math.nan, sog) for t, lat, lon, _, sog in rows]
    est = estimate_swing(rows, None, None, 30.0, now)
    assert est is not None and est.kind == KIND_FOOTPRINT
    assert est.radius >= c.AIS_FOOTPRINT_MIN_M
    assert haversine(est.lat, est.lon, LAT, LON) < 30


def test_lagged_estimate_ignores_recent_drag() -> None:
    rows, now = _swing_samples(count=40)
    # The last 8 minutes drag 60 m east.
    dragged = [
        (t, *destination(lat, lon, 90, 60), h, s) if now - t < 8 * 60 else (t, lat, lon, h, s)
        for t, lat, lon, h, s in rows
    ]
    lagged = estimate_swing(dragged, 1, 12.0, 30.0, now, lag=c.AIS_ESTIMATE_LAG_S)
    assert lagged is not None
    assert haversine(lagged.lat, lagged.lon, LAT, LON) < 1.0
