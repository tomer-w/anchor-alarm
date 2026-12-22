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
    KIND_GUESS,
    KIND_SWING,
    AisHistory,
    AisIndex,
    AisWarningEvaluator,
    Nearby,
    SwingEstimate,
    age_class,
    display_swing,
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
    minimal = {
        "vessel_role": "ais_target",
        "mmsi": 999000002,
        "latitude": LAT,
        "longitude": LON,
        "last_seen": T0.isoformat(),
    }
    target = parse_target(_state(minimal))
    assert target is not None
    assert target.mmsi == "999000002"
    assert target.last_seen == T0.timestamp()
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


def test_display_circle_guesses_at_once_then_fits_the_track() -> None:
    # First report: no history yet, a guess from our rode along the reported heading.
    lat, lon = destination(LAT, LON, 270, 30)
    guess = display_swing([], c.AIS_NAV_AT_ANCHOR, 0.1, 90.0, lat, lon, 12.0, 40.0, 10_000.0)
    assert guess is not None and guess.kind == KIND_GUESS and guess.confidence == 0
    assert guess.radius == pytest.approx(40.0)  # exactly our suggested rode, not plus the boat length
    assert haversine(guess.lat, guess.lon, *destination(lat, lon, 90, 40)) < 0.5
    # Without a heading the guess is centred on the boat.
    blind = display_swing([], None, 0.2, None, lat, lon, None, 40.0, 10_000.0)
    assert blind is not None and haversine(blind.lat, blind.lon, lat, lon) < 0.01 and blind.radius == 40.0
    # A moving boat, or one with no SOG or status, gets nothing.
    assert display_swing([], None, 4.0, 90.0, lat, lon, 12.0, 40.0, 10_000.0) is None
    assert display_swing([], None, None, 90.0, lat, lon, 12.0, 40.0, 10_000.0) is None


def test_display_circle_blends_toward_the_fit() -> None:
    rows, now = _swing_samples(count=16)  # real rode 30 m around (LAT, LON)
    _t, lat, lon, _heading, sog = rows[-1]
    weights, dists = [], []
    for n in (2, 4, 8, 16):
        part = rows[:n]
        end, p_lat, p_lon, p_heading, _sog = part[-1]
        est = display_swing(part, None, sog, p_heading, p_lat, p_lon, 12.0, 40.0, end)
        weights.append(est.confidence)
        dists.append(haversine(est.lat, est.lon, LAT, LON))
    assert weights == sorted(weights) and 0 < weights[0] < 1 and weights[-1] == 1
    assert est.kind == KIND_SWING
    # Fully fitted: the median projection along the headings (40 m rode on a 30 m swing) lands near the anchor.
    assert dists[-1] < 12
    # Without headings the refined circle is the observed spread around the centroid.
    flat = [(t, la, lo, math.nan, s) for t, la, lo, _, s in rows]
    fit = display_swing(flat, None, sog, None, lat, lon, 12.0, 40.0, now)
    assert fit.kind == KIND_SWING and haversine(fit.lat, fit.lon, LAT, LON) < 30
    assert fit.radius < 40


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


# ---------------------------------------------------------------------------- phase 3: warnings


def _near(
    distance: float, seen: float, age: float = 10.0, mmsi: str = "999000001", lat=LAT, lon=LON
) -> Nearby:
    target = AisTarget(f"device_tracker.sim_ais_{mmsi[-2:]}", mmsi, lat, lon, seen)
    return Nearby(target, distance, 90.0, age)


def test_proximity_confirms_then_clears_with_hysteresis() -> None:
    ev = AisWarningEvaluator()
    assert ev.evaluate(0, [_near(20, 0)], {}, 30, 15) == []
    assert ev.evaluate(30, [_near(20, 30)], {}, 30, 15) == []
    raised = ev.evaluate(60, [_near(20, 60)], {}, 30, 15)
    assert [(ch.warning, ch.active) for ch in raised] == [(c.AIS_PROXIMITY, True)]
    assert ev.is_on(c.AIS_PROXIMITY)
    # Inside the 10 m hysteresis band: stays on.
    assert ev.evaluate(200, [_near(35, 200)], {}, 30, 15) == []
    assert ev.evaluate(300, [_near(45, 300)], {}, 30, 15) == []
    cleared = ev.evaluate(360, [_near(45, 360)], {}, 30, 15)
    assert [(ch.warning, ch.active) for ch in cleared] == [(c.AIS_PROXIMITY, False)]


def test_stale_target_latches_but_cannot_raise() -> None:
    ev = AisWarningEvaluator()
    stale = c.AIS_FADE_S + 1
    ev.evaluate(0, [_near(10, 0, age=stale)], {}, 30, 15)
    assert ev.evaluate(120, [_near(10, 0, age=stale + 120)], {}, 30, 15) == []
    ev.evaluate(0, [_near(10, 0)], {}, 30, 15)
    ev.evaluate(60, [_near(10, 60)], {}, 30, 15)
    assert ev.is_on(c.AIS_PROXIMITY)
    assert ev.evaluate(500, [_near(100, 60, age=stale)], {}, 30, 15) == []
    assert ev.is_on(c.AIS_PROXIMITY)
    # Hidden (gone from the view): the warning ends.
    gone = ev.evaluate(700, [], {}, 30, 15)
    assert [(ch.warning, ch.active) for ch in gone] == [(c.AIS_PROXIMITY, False)]


def test_neighbour_drag_needs_departure_and_closing_on_two_reports() -> None:
    ev = AisWarningEvaluator()
    estimate = SwingEstimate(LAT, LON, 36.0, KIND_SWING)
    lagged = {"999000001": estimate}

    def report(t: float, off: float, dist: float):
        lat, lon = destination(LAT, LON, 90, off)
        return ev.evaluate(t, [_near(dist, t, lat=lat, lon=lon)], lagged, 10, 15)

    assert report(0, 30, 120) == []  # inside its circle
    assert report(60, 60, 105) == []  # outside by 24 m and closing 15 m: first report
    raised = report(120, 70, 95)
    assert [(ch.warning, ch.active) for ch in raised] == [(c.AIS_NEIGHBOUR_DRAG, True)]
    # Back inside its circle plus half the margin: clears.
    cleared = report(180, 40, 95)
    assert [(ch.warning, ch.active) for ch in cleared] == [(c.AIS_NEIGHBOUR_DRAG, False)]


def test_footprint_or_moving_away_never_drags() -> None:
    ev = AisWarningEvaluator()
    footprint = {"999000001": SwingEstimate(LAT, LON, 20.0, KIND_FOOTPRINT)}
    for i, dist in enumerate((120, 100, 80, 60)):
        lat, lon = destination(LAT, LON, 90, 60 + 10 * i)
        assert ev.evaluate(i * 60, [_near(dist, i * 60, lat=lat, lon=lon)], footprint, 30, 15) == []
    ev = AisWarningEvaluator()
    swing = {"999000001": SwingEstimate(LAT, LON, 20.0, KIND_SWING)}
    for i, dist in enumerate((100, 110, 120)):
        lat, lon = destination(LAT, LON, 90, 60 + 10 * i)
        assert ev.evaluate(i * 60, [_near(dist, i * 60, lat=lat, lon=lon)], swing, 30, 15) == []


def test_reset_ends_all_warnings() -> None:
    ev = AisWarningEvaluator()
    ev.evaluate(0, [_near(10, 0)], {}, 30, 15)
    ev.evaluate(60, [_near(10, 60)], {}, 30, 15)
    assert [ch.active for ch in ev.reset()] == [False]
    assert not ev.is_on(c.AIS_PROXIMITY)


def test_lagged_estimate_survives_a_fast_drag_without_nav_status() -> None:
    """Class B boats send no navigation status; a fast drag must not hide the lagged circle."""
    rows, now = _swing_samples(count=40)
    dragged = [
        (t, *destination(lat, lon, 90, 60), h, 2.0) if now - t < 8 * 60 else (t, lat, lon, h, s)
        for t, lat, lon, h, s in rows
    ]
    assert estimate_swing(dragged, None, 12.0, 30.0, now) is None  # moving now: no display circle
    lagged = estimate_swing(dragged, None, 12.0, 30.0, now, lag=c.AIS_ESTIMATE_LAG_S)
    assert lagged is not None and lagged.kind == KIND_SWING
    assert haversine(lagged.lat, lagged.lon, LAT, LON) < 1.0


def test_adapter_ignores_targets_without_a_report_time() -> None:
    """Freshness comes only from last_seen: a state write is not a position report."""
    for last_seen in (None, "", "not a time"):
        attrs = _contract(last_seen=last_seen)
        if last_seen is None:
            attrs.pop("last_seen")
        assert parse_target(_state(attrs)) is None
    assert parse_target(_state(_contract(last_seen=None))) is None
