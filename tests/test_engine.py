"""Pure WatchEngine tests with explicit time."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.anchor_alarm import const as c
from custom_components.anchor_alarm.engine import CommandError, VariationFn, WatchEngine
from custom_components.anchor_alarm.geometry import destination, haversine
from custom_components.anchor_alarm.models import Session, Settings

LAT, LON = 36.0, -5.0
T0 = datetime(2026, 12, 1, tzinfo=UTC)


class Harness:
    """Engine plus clock."""

    def __init__(self, variation: VariationFn | None = None, **settings: object) -> None:
        self.engine = WatchEngine(Settings(**settings), variation=variation)
        self.t = 0.0

    def utc(self) -> datetime:
        return T0 + timedelta(seconds=self.t)

    def fix(self, bearing: float = 0, dist: float = 0, acc: float = 5, lat: float = LAT, lon: float = LON):
        plat, plon = destination(lat, lon, bearing, dist) if dist else (lat, lon)
        self.engine.on_fix(self.t, self.utc(), plat, plon, acc)
        return self.engine.evaluate(self.t)

    def tick(self, seconds: float = 1.0):
        self.t += seconds
        return self.engine.evaluate(self.t)

    def reading(self, key: str, value: float | None):
        self.engine.on_reading(key, value, self.t)
        return self.engine.evaluate(self.t)

    def anchor(self, back: float = 30.0, depth: float | None = 5.0):
        """Drop at origin, back down to the west, set."""
        self.fix()
        self.engine.drop(self.t, self.utc(), depth)
        self.t += 1
        self.fix(270, back)
        self.engine.anchor_set(self.t, self.utc())
        return self.engine.evaluate(self.t)


def test_drop_set_rode_scope_radius() -> None:
    h = Harness()
    snap = h.anchor()
    assert snap.mode == c.MODE_ANCHORED
    assert snap.rode == pytest.approx(30.59, abs=0.05)
    assert snap.scope == pytest.approx(5.10, abs=0.01)
    assert snap.radius == pytest.approx(45.59, abs=0.05)
    assert snap.level == c.LEVEL_OK
    assert snap.anchor_lat == LAT


def test_warning_and_critical_margins() -> None:
    h = Harness(warning_margin=5, critical_margin=15)
    snap = h.anchor()
    rode = snap.rode
    assert snap.radius == pytest.approx(rode + 15, abs=0.01)
    h.t += 1
    assert not h.fix(270, rode + 4).position_warning
    h.t += 1
    snap = h.fix(270, rode + 6)  # beyond rode + warning margin, inside critical
    assert snap.position_warning and not snap.position_pending
    h.engine.set_radius_override(60)  # warning = 60 - (15 - 5) = 50
    h.t += 1
    assert not h.fix(270, 49).position_warning
    h.t += 1
    assert h.fix(270, 51).position_warning
    h.engine.set_radius_override(12)  # band capped at half the radius -> warning at 6
    h.t += 1
    assert not h.fix(270, 5).position_warning
    h.t += 1
    assert h.fix(270, 7).position_warning


def test_drop_requires_fix_and_mode() -> None:
    h = Harness()
    with pytest.raises(CommandError, match="no_fix"):
        h.engine.drop(0, h.utc())
    with pytest.raises(CommandError, match="invalid_mode"):
        h.engine.anchor_set(0, h.utc())
    h.fix()
    h.t = 40  # fix now stale
    with pytest.raises(CommandError, match="no_fix"):
        h.engine.drop(h.t, h.utc())


def test_depth_precedence() -> None:
    h = Harness(has_depth=True)
    h.reading("depth", 7.0)
    h.fix()
    h.engine.drop(h.t, h.utc())
    assert h.engine.session.drop_depth == 7.0
    assert h.engine.session.depth_source == "live"
    h.engine.drop(h.t, h.utc(), 3.0)
    assert h.engine.session.depth_source == "explicit"
    h.t = 100
    h.fix()
    h.engine.drop(h.t, h.utc())
    assert h.engine.session.depth_source == "last_known"
    snap = h.engine.evaluate(h.t)  # live depth stale -> session depth at drop
    assert snap.suggested_depth_source == "at_drop"
    assert snap.suggested_rode == pytest.approx((7 + 1) * 5)


def test_suggested_rode() -> None:
    h = Harness(has_depth=True)
    h.fix()
    snap = h.reading("depth", 4.0)
    assert snap.suggested_rode == pytest.approx((4 + 1) * 5)
    assert (snap.suggested_depth, snap.suggested_depth_source, snap.target_scope) == (4.0, "live", 5.0)
    h.t = 100  # stale live depth while idle -> last known reading
    h.fix()
    snap = h.engine.evaluate(h.t)
    assert snap.suggested_depth_source == "last_known"
    assert snap.suggested_rode == pytest.approx(25)


def test_suggested_rode_without_depth_sensor() -> None:
    h = Harness()
    h.fix()
    assert h.engine.evaluate(h.t).suggested_rode is None


def _confirm_outside(h: Harness, dist: float):
    """Two outside fixes five seconds apart: the minimum evidence for a critical alarm."""
    h.t += 1
    h.fix(270, dist)
    h.t += c.CONFIRM_SECONDS
    return h.fix(270, dist)


def test_warning_then_confirmation_needs_two_fixes_and_five_seconds() -> None:
    h = Harness()
    h.anchor()
    h.t += 1
    snap = h.fix(270, 38)  # radius 45.6, warning from 35.6
    assert snap.level == c.LEVEL_WARNING
    assert c.REASON_POSITION_WARNING in snap.reasons
    h.t += 1
    snap = h.fix(270, 50)
    assert snap.position_pending and not snap.position_alarm
    assert snap.level == c.LEVEL_WARNING
    h.t += 1
    snap = h.fix(270, 51)  # two fixes, but only 1 s outside (a fast multipath excursion)
    assert snap.position_pending and not snap.position_alarm
    h.t += 3
    assert not h.fix(270, 51).position_alarm
    h.t += 1
    snap = h.fix(270, 51)
    assert snap.position_alarm and snap.level == c.LEVEL_CRITICAL


def test_single_outlier_then_inside_no_critical() -> None:
    h = Harness()
    h.anchor()
    h.t += 1
    snap = h.fix(90, 80, acc=120)
    assert snap.low_accuracy and snap.position_pending
    h.t += 1
    snap = h.fix(270, 30)
    assert not snap.position_pending and not snap.position_alarm


def test_time_alone_does_not_confirm_without_second_fix() -> None:
    h = Harness()
    h.anchor()
    h.t += 1
    h.fix(270, 50)
    snap = h.tick(10)
    assert snap.position_pending and not snap.position_alarm
    h.t += 1
    assert h.fix(270, 50).position_alarm


def test_duplicate_evaluation_does_not_count_as_second_fix() -> None:
    h = Harness()
    h.anchor()
    h.t += 1
    h.fix(270, 50)
    snap = h.engine.evaluate(h.t)
    snap = h.engine.evaluate(h.t)
    assert not snap.position_alarm


def test_critical_latched_on_gps_loss_cleared_by_inside_fixes() -> None:
    h = Harness()
    h.anchor()
    assert _confirm_outside(h, 50).position_alarm
    snap = h.tick(40)
    assert snap.position_alarm and snap.gps_stale
    h.t += 1
    snap = h.fix(270, 30)
    assert snap.position_alarm  # one inside fix is not enough
    for _ in range(5):
        h.t += 1
        snap = h.fix(270, 30)
    assert not snap.position_alarm
    assert snap.level == c.LEVEL_WARNING  # warning latch still holding
    for _ in range(30):
        h.t += 1
        snap = h.fix(270, 30)
    assert snap.level == c.LEVEL_OK


def test_critical_does_not_clear_on_boundary_jitter() -> None:
    h = Harness()
    snap = h.anchor()
    radius = snap.radius
    assert _confirm_outside(h, radius + 3).position_alarm
    # GPS noise around the boundary: inside fixes closer than the clear margin never clear it
    for i in range(60):
        h.t += 1
        snap = h.fix(270, radius - 3 if i % 2 else radius + 2)
        assert snap.position_alarm and snap.level == c.LEVEL_CRITICAL
    for i in range(20):
        h.t += 1
        snap = h.fix(270, radius - 6 if i % 2 else radius + 1)
        assert snap.position_alarm  # alternating outside resets the clear evidence


def test_critical_clear_margin_follows_accuracy() -> None:
    h = Harness()
    snap = h.anchor()
    radius = snap.radius
    assert _confirm_outside(h, radius + 3).position_alarm
    for _ in range(10):
        h.t += 1
        snap = h.fix(270, radius - 8, acc=12)
    assert snap.position_alarm  # 8 m inside is within the 12 m accuracy
    for _ in range(6):
        h.t += 1
        snap = h.fix(270, radius - 13, acc=12)
    assert not snap.position_alarm


def test_critical_clear_needs_two_fixes_not_just_time() -> None:
    h = Harness()
    snap = h.anchor()
    radius = snap.radius
    assert _confirm_outside(h, radius + 3).position_alarm
    h.t += 1
    h.fix(270, radius - 10)
    snap = h.tick(20)  # stale fix, no new evidence
    assert snap.position_alarm


def test_warning_line_jitter_does_not_flap() -> None:
    h = Harness()
    snap = h.anchor()
    line = snap.radius - 10  # warning band 15 - 5
    levels = []
    for i in range(120):
        h.t += 1
        levels.append(h.fix(270, line + (-1.5 if i % 2 else 1.5)).level)
    assert set(levels) == {c.LEVEL_WARNING}  # latched from the first crossing, no flapping
    for _ in range(30):
        h.t += 1
        assert h.fix(270, line - 2.5).level == c.LEVEL_WARNING
    h.t += 1
    assert h.fix(270, line - 2.5).level == c.LEVEL_OK


def test_warning_release_needs_more_than_two_metres() -> None:
    h = Harness()
    snap = h.anchor()
    line = snap.radius - 10
    h.t += 1
    assert h.fix(270, line + 1).position_warning
    for _ in range(60):
        h.t += 1
        snap = h.fix(270, line - 1.5)
    assert snap.position_warning


def test_low_wind_fallback_has_hysteresis() -> None:
    h = _wind_harness()
    h.engine.update_settings(h.engine.clone_settings(zone_shape=c.SHAPE_WIND_SHAPED))
    assert _feed(h, 2, wind_speed=12, wind_dir=90, awa=0, sog=0).effective_shape == c.SHAPE_WIND_SHAPED
    snap = _feed(h, 1, wind_speed=4.5, wind_dir=90, awa=0, sog=0)  # min_wind 5, hysteresis 1 kn
    assert snap.effective_shape == c.SHAPE_WIND_SHAPED
    snap = _feed(h, 1, wind_speed=3.9, wind_dir=90, awa=0, sog=0)
    assert snap.fallback_reason == "low_wind"
    snap = _feed(h, 1, wind_speed=4.5, wind_dir=90, awa=0, sog=0)
    assert snap.effective_shape == c.SHAPE_CIRCLE
    assert _feed(h, 1, wind_speed=5, wind_dir=90, awa=0, sog=0).effective_shape == c.SHAPE_WIND_SHAPED


def test_shape_flip_keeps_pending_when_outside_both_zones() -> None:
    h = _wind_harness()
    h.engine.update_settings(h.engine.clone_settings(zone_shape=c.SHAPE_WIND_SHAPED))
    radius = _feed(h, 2, wind_speed=12, wind_dir=90, awa=0, sog=0).radius
    h.t += 1
    h.engine.on_reading("wind_speed", 12, h.t)
    h.engine.on_reading("wind_dir", 90, h.t)
    snap = h.fix(270, radius + 5)
    assert snap.position_pending and snap.effective_shape == c.SHAPE_WIND_SHAPED
    h.t += 1
    h.engine.on_reading("wind_speed", 1, h.t)  # flips to circle; boat still outside
    snap = h.engine.evaluate(h.t)
    assert snap.effective_shape == c.SHAPE_CIRCLE and snap.position_pending
    h.t += c.CONFIRM_SECONDS
    h.engine.on_reading("wind_speed", 12, h.t)
    snap = h.fix(270, radius + 5)
    assert snap.position_alarm  # second outside fix confirms despite the flips


def test_gps_staleness_timeline() -> None:
    h = Harness()
    h.anchor()
    assert h.tick(29).level == c.LEVEL_OK
    snap = h.tick(1)
    assert snap.level == c.LEVEL_WARNING and c.REASON_GPS_STALE in snap.reasons
    snap = h.tick(30)
    assert snap.level == c.LEVEL_CRITICAL and c.REASON_GPS_LOST in snap.reasons
    snap = h.fix(270, 30)
    assert snap.level == c.LEVEL_OK


def test_gps_unavailable_warns_immediately() -> None:
    h = Harness()
    h.anchor()
    h.engine.on_gps_unavailable(h.t)
    snap = h.engine.evaluate(h.t)
    assert snap.gps_status == "unavailable"
    assert snap.level == c.LEVEL_WARNING


def test_invalid_coordinates_are_not_fixes() -> None:
    h = Harness()
    h.anchor()
    assert not h.engine.on_fix(h.t, h.utc(), 200, 0, 5)
    assert h.engine.gps_unavailable


def test_sog_sensor_sustain() -> None:
    h = Harness(has_sog=True)
    h.anchor()
    h.reading("sog", 2.0)
    for _ in range(29):
        h.engine.on_reading("sog", 2.0, h.t)
        h.fix(270, 30)
        snap = h.tick()
    assert not snap.drag
    h.engine.on_reading("sog", 2.0, h.t)
    h.fix(270, 30)
    snap = h.tick()
    assert snap.drag and snap.level == c.LEVEL_WARNING
    snap = h.reading("sog", 0.5)
    assert not snap.drag


def test_derived_sog() -> None:
    h = Harness()
    h.anchor(back=10)
    dist = 10.0
    for _ in range(20):
        h.t += 1
        dist += 1.0  # ~1.94 kn
        snap = h.fix(270, dist)
    assert snap.sog_source == "derived"
    assert snap.sog == pytest.approx(1.94, abs=0.1)


def _wind_harness() -> Harness:
    h = Harness(has_wind_speed=True, has_awa=True, has_wind_dir=True, has_sog=True)
    h.reading("wind_speed", 12)
    h.reading("wind_dir", 90)
    h.reading("awa", 0)
    h.reading("sog", 0)
    h.anchor()
    return h


def _feed(h: Harness, seconds: int, **values: float):
    snap = None
    for _ in range(seconds):
        h.t += 1
        for key, value in values.items():
            h.engine.on_reading(key, value, h.t)
        snap = h.fix(270, 30)
    return snap


def test_wind_shift_warning_sustained_and_gated() -> None:
    h = _wind_harness()
    assert h.engine.session.wind_ref == 90
    snap = _feed(h, 29, wind_speed=12, wind_dir=150, awa=0, sog=0)
    assert snap.wind_shift_delta == pytest.approx(60)
    assert not snap.wind_shift_alarm
    snap = _feed(h, 2, wind_speed=12, wind_dir=150, awa=0, sog=0)
    assert snap.wind_shift_alarm and snap.level == c.LEVEL_WARNING
    snap = _feed(h, 1, wind_speed=3, wind_dir=150, awa=0, sog=0)
    assert not snap.wind_shift_alarm and not snap.wind_gate_open
    h.engine.rebaseline_wind(h.t, h.utc())
    assert h.engine.session.wind_ref == 150


def test_combined_critical() -> None:
    h = _wind_harness()
    snap = _feed(h, 31, wind_speed=12, wind_dir=90, awa=80, sog=2)
    assert snap.drag and snap.awa_alarm and snap.combined
    assert snap.level == c.LEVEL_CRITICAL
    snap = _feed(h, 1, wind_speed=12, wind_dir=90, awa=0, sog=2)
    assert not snap.combined


def test_sector_follow_wind_and_fallbacks() -> None:
    h = _wind_harness()
    h.engine.update_settings(h.engine.clone_settings(zone_shape=c.SHAPE_WIND_SHAPED))
    snap = _feed(h, 2, wind_speed=12, wind_dir=90, awa=0, sog=0)
    assert snap.effective_shape == c.SHAPE_WIND_SHAPED
    assert snap.sector_axis == pytest.approx(270)
    assert snap.zone.inner_radius == pytest.approx(snap.radius / 2)  # half R beats 1.5 * (5 + 1)
    snap = _feed(h, 1, wind_speed=2, wind_dir=90, awa=0, sog=0)
    assert snap.effective_shape == c.SHAPE_CIRCLE and snap.fallback_reason == "low_wind"
    h.engine.on_reading("wind_dir", None, h.t)
    snap = h.engine.evaluate(h.t)
    assert snap.fallback_reason == "direction_unavailable"


def test_sector_without_wind_sensor_uses_fixed_bearing() -> None:
    h = Harness(zone_shape=c.SHAPE_WIND_SHAPED, direction_mode=c.DIRECTION_FOLLOW_WIND)
    snap = h.anchor()
    assert snap.effective_direction_mode == c.DIRECTION_FIXED
    assert snap.fallback_reason == "no_wind_sensor"
    assert snap.sector_axis == pytest.approx(270, abs=0.01)
    h.engine.set_fixed_bearing(90)
    snap = h.engine.evaluate(h.t)
    assert snap.sector_axis == 90


def test_shape_change_resets_pending_and_reseeds() -> None:
    h = Harness()
    h.anchor()  # anchor -> boat bearing 270, radius ~40.6, inner 9
    h.t += 1
    snap = h.fix(0, 25)  # north of anchor: inside circle, outside a 60° sector around 270
    assert snap.level == c.LEVEL_OK
    h.engine.update_settings(h.engine.clone_settings(zone_shape=c.SHAPE_WIND_SHAPED))
    snap = h.engine.evaluate(h.t)
    assert snap.position_pending and not snap.position_alarm
    # widen to include the boat before confirmation
    h.engine.update_settings(h.engine.clone_settings(zone_shape=c.SHAPE_WIND_SHAPED, half_angle=120))
    snap = h.tick(1)
    assert not snap.position_pending and not snap.position_alarm


def test_inner_disk_protects_upwind_crossing() -> None:
    h = Harness(zone_shape=c.SHAPE_WIND_SHAPED)
    h.anchor()  # fixed bearing 270
    h.t += 1
    snap = h.fix(90, 5)
    assert snap.level == c.LEVEL_OK and not snap.position_warning


def _wind_sector_harness(prior_wind: float) -> Harness:
    """Wind-shaped, follow wind; the wind blew from prior_wind for minutes before the drop."""
    h = Harness(
        zone_shape=c.SHAPE_WIND_SHAPED,
        direction_mode=c.DIRECTION_FOLLOW_WIND,
        has_wind_speed=True,
        has_wind_dir=True,
    )
    h.reading("wind_speed", 12)
    for _ in range(150):
        h.t += 1
        h.reading("wind_dir", prior_wind)
    h.reading("wind_dir", 90)
    h.anchor(back=26)
    return h


def _wind_step(h: Harness, bearing: float, dist: float, wind: float = 90):
    h.t += 1
    h.engine.on_reading("wind_speed", 12, h.t)
    h.engine.on_reading("wind_dir", wind, h.t)
    return h.fix(bearing, dist)


def test_sector_ignores_wind_from_before_the_set() -> None:
    """Live test slow_drag: critical 1 s after Anchor Set at 26 m from a stale smoothed axis."""
    h = _wind_sector_harness(prior_wind=270)
    for _ in range(20):
        snap = _wind_step(h, 270, 26)
        assert snap.effective_shape == c.SHAPE_WIND_SHAPED
        assert snap.level == c.LEVEL_OK, snap.reasons


def test_boat_upwind_within_rode_reach_is_not_critical() -> None:
    """Live test repro: boat 20 m upwind of the anchor (rode ~27 m, R ~42 m) went critical."""
    h = _wind_sector_harness(prior_wind=90)
    for _ in range(20):
        _wind_step(h, 270, 26)
    for _ in range(20):
        snap = _wind_step(h, 90, 20)
        assert snap.zone.inner_radius >= 20
        assert not snap.position_alarm and not snap.position_pending and not snap.position_warning


def test_sector_covers_boat_that_follows_a_wind_shift_before_the_average() -> None:
    h = _wind_sector_harness(prior_wind=90)
    for _ in range(30):
        _wind_step(h, 270, 26)
    for _ in range(60):  # wind veers 90° at once; the boat swings with it (outside the inner disk)
        snap = _wind_step(h, 0, 30, wind=180)
        assert not (snap.position_warning or snap.position_pending or snap.position_alarm), snap.reasons
    assert snap.zone.half_angle > 60  # widened while the smoothed axis catches up


def test_sector_still_alarms_outside_the_wind_cone() -> None:
    h = _wind_sector_harness(prior_wind=90)
    for _ in range(10):
        _wind_step(h, 270, 26)
    snap = _wind_step(h, 0, 35)  # beam-on to the steady wind, beyond the inner disk
    assert snap.position_pending
    for _ in range(int(c.CONFIRM_SECONDS)):
        snap = _wind_step(h, 0, 35)
    assert snap.position_alarm and snap.level == c.LEVEL_CRITICAL


def test_low_accuracy_outlier_does_not_latch_warning_but_still_counts() -> None:
    h = Harness()
    h.anchor()
    h.t += 1
    snap = h.fix(270, 85, acc=150)
    assert snap.position_pending and not snap.position_warning
    h.t += 1
    snap = h.fix(270, 30)
    assert snap.level == c.LEVEL_OK
    # repeated low-accuracy fixes outside still confirm a critical alarm
    h.t += 1
    h.fix(270, 85, acc=150)
    h.t += c.CONFIRM_SECONDS
    snap = h.fix(270, 85, acc=150)
    assert snap.position_alarm and snap.position_warning


def test_bow_offset_with_magnetic_heading() -> None:
    h = Harness(bow_offset=5, has_heading=True, has_depth=True, variation=lambda *_: 10.0)
    h.reading("heading", 80)
    h.reading("depth", 5)
    h.fix()
    h.engine.drop(h.t, h.utc())
    s = h.engine.session
    assert haversine(LAT, LON, s.drop_lat, s.drop_lon) == pytest.approx(5, abs=0.01)
    assert s.drop_lon > LON and s.drop_method == "bow"
    h.t += 1
    h.engine.on_reading("heading", 80, h.t)
    plat, plon = destination(LAT, LON, 270, 30)
    h.engine.on_fix(h.t, h.utc(), plat, plon, 5)
    h.engine.anchor_set(h.t, h.utc())
    snap = h.engine.evaluate(h.t)
    assert snap.rode == pytest.approx(30.59, abs=0.05)
    # heading drops out -> GPS fallback flagged, anchor unchanged
    h.engine.on_reading("heading", None, h.t)
    snap = h.engine.evaluate(h.t)
    assert snap.offset_unapplied and snap.offset_reason == "heading_unavailable"
    assert h.engine.session.anchor_lat == s.drop_lat


def test_variation_from_model_converts_heading_at_the_fix() -> None:
    calls: list[tuple[float, float, datetime]] = []

    def variation(lat: float, lon: float, utc: datetime) -> float:
        calls.append((lat, lon, utc))
        return -3.0

    h = Harness(bow_offset=5, has_heading=True, variation=variation)
    h.reading("heading", 93)
    snap = h.fix()
    assert snap.true_heading == pytest.approx(90)
    assert snap.variation_source == "wmm"
    assert calls[-1] == (LAT, LON, h.utc())


def test_unknown_variation_uses_gps_as_bow() -> None:
    h = Harness(bow_offset=5, has_heading=True, variation=lambda *_: None)
    h.reading("heading", 93)
    snap = h.fix()
    assert snap.true_heading is None and snap.variation_source == "unknown"
    assert snap.offset_unapplied and snap.offset_reason == "variation_unknown"
    h.engine.drop(h.t, h.utc(), 5.0)
    assert h.engine.session.drop_method == "gps"
    assert (h.engine.session.drop_lat, h.engine.session.drop_lon) == (LAT, LON)


def test_lift_two_press() -> None:
    h = Harness()
    h.anchor()
    assert h.engine.lift_press(h.t) is False
    assert h.engine.evaluate(h.t).lift_armed
    h.t += 11
    assert not h.engine.evaluate(h.t).lift_armed
    assert h.engine.lift_press(h.t) is False
    h.t += 5
    assert h.engine.lift_press(h.t) is True
    assert h.engine.evaluate(h.t).mode == c.MODE_IDLE


def test_marina_mode() -> None:
    h = Harness()
    h.fix()
    h.engine.marina(h.t, h.utc())
    snap = h.engine.evaluate(h.t)
    assert snap.mode == c.MODE_MARINA and snap.radius == 15
    h.t += 1
    h.fix(0, 20)
    h.t += c.CONFIRM_SECONDS
    snap = h.fix(0, 21)
    assert snap.level == c.LEVEL_CRITICAL


def test_set_anchor_manual() -> None:
    h = Harness()
    h.fix()
    with pytest.raises(CommandError, match="mixed_coordinates"):
        h.engine.set_anchor(h.t, h.utc(), latitude=1, longitude=1, bearing=1, distance=1)
    with pytest.raises(CommandError, match="incomplete_coordinates"):
        h.engine.set_anchor(h.t, h.utc(), latitude=1)
    h.engine.set_anchor(h.t, h.utc(), bearing=90, distance=20)
    assert h.engine.session.mode == c.MODE_DROPPED
    h.engine.set_anchor(h.t, h.utc(), radius=25)
    assert h.engine.session.radius_override == 25


def test_restore_session_enters_stale_immediately() -> None:
    h = Harness()
    h.anchor()
    data = h.engine.session.as_dict()
    engine = WatchEngine(Settings(), Session.from_dict(data))
    engine.restore(500.0, h.utc() + timedelta(seconds=90))
    snap = engine.evaluate(500.0)
    assert snap.level == c.LEVEL_CRITICAL and c.REASON_GPS_LOST in snap.reasons


def test_corrupt_session_rejected() -> None:
    with pytest.raises(ValueError):
        Session.from_dict({"mode": "bogus"})
