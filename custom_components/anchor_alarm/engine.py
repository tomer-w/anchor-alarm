"""Pure anchor-watch engine: no Home Assistant imports, explicit time everywhere."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
import math
import uuid

from . import const as c
from .geometry import (
    MS_PER_KNOT,
    angle_diff,
    destination,
    haversine,
    initial_bearing,
    normalize_bearing,
    rode_length,
    scope_ratio,
    signed_angle,
    to_local,
    valid_coordinate,
)
from .models import Fix, Reading, Session, Settings, Snapshot
from .wind import WindSmoother
from .zone import ZoneDescriptor


class CommandError(Exception):
    """A watch command was rejected; key is a translation key."""

    def __init__(self, key: str, **placeholders: object) -> None:
        """Initialize."""
        super().__init__(key)
        self.key = key
        self.placeholders = {k: str(v) for k, v in placeholders.items()}


class Sustain:
    """Condition that must hold continuously for a duration."""

    __slots__ = ("since",)

    def __init__(self) -> None:
        """Initialize."""
        self.since: float | None = None

    def update(self, cond: bool, now: float, duration: float) -> bool:
        """Update with the current condition; return True once sustained."""
        if not cond:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        return now - self.since >= duration

    def reset(self) -> None:
        """Clear."""
        self.since = None


type VariationFn = Callable[[float, float, datetime], float | None]


def _iso(value: datetime) -> str:
    return value.isoformat()


class WatchEngine:
    """Deterministic reducer for one boat."""

    def __init__(
        self,
        settings: Settings | None = None,
        session: Session | None = None,
        variation: VariationFn | None = None,
    ) -> None:
        """Initialize."""
        self.settings = settings or Settings()
        self.session = session or Session()
        # (latitude, longitude, utc) -> magnetic variation in degrees (east +), or None if unknown.
        self.variation = variation
        self.readings: dict[str, Reading] = {}
        self.fix: Fix | None = None
        self.gps_unavailable = False
        self._fix_seq = 0
        self._counted_seq = -1
        self._pending_since: float | None = None
        self._pending_count = 0
        self._clear_since: float | None = None
        self._clear_count = 0
        self._warning_latched = False
        self._sustain_warning_clear = Sustain()
        self._armed_mono: float | None = None
        self._gps_base_mono: float | None = None
        self._last_depth: Reading | None = None
        self._sog_track: deque[tuple[float, float, float]] = deque()
        self._derived_sog: float | None = None
        self._smoother = WindSmoother(self.settings.smoothing_window)
        self._sustain_drag = Sustain()
        self._sustain_awa = Sustain()
        self._sustain_shift = Sustain()
        self._lift_until: float | None = None
        self._last_effective: tuple | None = None
        self.revision = 0
        self.snapshot = Snapshot()

    # ------------------------------------------------------------------ restore
    def restore(self, now: float, utc: datetime) -> None:
        """Rebuild volatile state after loading a persisted session."""
        if self.session.mode in (c.MODE_ANCHORED, c.MODE_MARINA):
            self._armed_mono = now
            self._gps_base_mono = now
            if self.session.last_fix_utc:
                try:
                    last = datetime.fromisoformat(self.session.last_fix_utc)
                    age = max(0.0, (utc - last).total_seconds())
                    self._gps_base_mono = now - age
                except ValueError:
                    pass
        self.revision += 1

    # ------------------------------------------------------------------ inputs
    @property
    def armed(self) -> bool:
        """True when a watch is evaluating alarms."""
        return self.session.mode in (c.MODE_ANCHORED, c.MODE_MARINA)

    def update_settings(self, settings: Settings) -> None:
        """Apply new settings; geometry may change."""
        if settings.smoothing_window != self.settings.smoothing_window:
            self._smoother.window = max(1.0, settings.smoothing_window)
        self.settings = settings
        self.geometry_changed()

    def geometry_changed(self) -> None:
        """The user changed the boundary: re-evaluate warning and clearing against it.

        Pending outside evidence is kept; the next evaluation drops it if the boat is
        inside the new boundary.
        """
        self._reset_clear()
        self._warning_latched = False
        self._sustain_warning_clear.reset()
        self.revision += 1

    def _reset_clear(self) -> None:
        self._clear_since = None
        self._clear_count = 0

    def on_fix(
        self,
        now: float,
        utc: datetime,
        latitude: float,
        longitude: float,
        accuracy: float | None = None,
        *,
        sog: float | None = None,
    ) -> bool:
        """Accept a GPS report. Returns False if invalid (treated as unavailable)."""
        if not valid_coordinate(latitude, longitude):
            self.on_gps_unavailable(now)
            return False
        if accuracy is not None and (not math.isfinite(accuracy) or accuracy < 0):
            accuracy = None
        prev = self.fix
        if prev is not None and (now - prev.mono > self.settings.stale_warn or self.gps_unavailable):
            self._sog_track.clear()
        self._fix_seq += 1
        self.fix = Fix(float(latitude), float(longitude), accuracy, now, utc, self._fix_seq, sog=sog)
        self.gps_unavailable = False
        self._gps_base_mono = now
        self.session.last_fix_utc = _iso(utc)
        self._track_sog(now, float(latitude), float(longitude))
        return True

    def on_gps_unavailable(self, now: float) -> None:
        """Tracker reported unavailable/unknown/invalid coordinates."""
        if not self.gps_unavailable:
            self.gps_unavailable = True
            self._sog_track.clear()
            self._derived_sog = None

    def on_reading(self, key: str, value: float | None, now: float) -> None:
        """Optional input update; None means unavailable."""
        if value is None or not math.isfinite(value):
            self.readings.pop(key, None)
            if key == "wind_dir":
                self._smoother.reset()
            return
        self.readings[key] = Reading(float(value), now)
        if key == "depth":
            self._last_depth = Reading(float(value), now)
        elif key == "wind_dir":
            self._smoother.add(now, float(value))

    def _fresh(self, key: str, now: float) -> float | None:
        reading = self.readings.get(key)
        if reading is None or now - reading.mono > self.settings.stale_crit:
            return None
        return reading.value

    def _reading_state(self, key: str, now: float) -> str:
        reading = self.readings.get(key)
        if reading is None:
            return "unavailable"
        if now - reading.mono > self.settings.stale_crit:
            return "stale"
        return "ok"

    def _track_sog(self, now: float, lat: float, lon: float) -> None:
        track = self._sog_track
        track.append((now, lat, lon))
        while len(track) > 2 and now - track[1][0] >= c.SOG_WINDOW_S:
            track.popleft()
        t0, lat0, lon0 = track[0]
        dt = now - t0
        if dt >= c.SOG_MIN_BASELINE_S:
            self._derived_sog = haversine(lat0, lon0, lat, lon) / dt / MS_PER_KNOT
        elif len(track) == 1:
            self._derived_sog = None

    # ------------------------------------------------------------------ helpers
    def fresh_fix(self, now: float) -> Fix | None:
        """Return the latest fix when usable for position decisions."""
        if self.fix is None or self.gps_unavailable:
            return None
        if now - self.fix.mono >= self.settings.stale_warn:
            return None
        return self.fix

    def _heading(self, now: float) -> tuple[float | None, str, str | None]:
        """Return (true heading, variation source, reason if unavailable)."""
        s = self.settings
        variation = None
        fix = self.fix
        if self.variation is not None and fix is not None:
            variation = self.variation(fix.latitude, fix.longitude, fix.utc)
        source = "unknown" if variation is None else "wmm"
        if not s.has_heading:
            return None, source, "no_heading_sensor"
        magnetic = self._fresh("heading", now)
        if magnetic is None:
            return None, source, "heading_unavailable"
        if variation is None:
            return None, source, "variation_unknown"
        return normalize_bearing(magnetic + variation), source, None

    def bow_position(self, fix: Fix, now: float) -> tuple[float, float, str, str | None]:
        """Bow coordinates and method ('bow' or 'gps')."""
        offset = self.settings.bow_offset
        heading, _source, reason = self._heading(now)
        if offset <= 0:
            return fix.latitude, fix.longitude, "gps", None
        if heading is None:
            return fix.latitude, fix.longitude, "gps", reason
        lat, lon = destination(fix.latitude, fix.longitude, heading, offset)
        return lat, lon, "bow", None

    def _require_fix(self, now: float) -> Fix:
        fix = self.fresh_fix(now)
        if fix is None:
            raise CommandError("no_fix")
        return fix

    def _vertical(self) -> float | None:
        depth = self.session.drop_depth
        if depth is None:
            return None
        roller = self.session.drop_roller
        if roller is None:
            roller = self.settings.roller_height
        vertical = depth + roller
        return vertical if vertical > 0 else None

    def outer_radius(self) -> float | None:
        """Current outer alarm radius."""
        s = self.session
        if s.radius_override is not None and s.radius_override > 0:
            return s.radius_override
        if s.mode == c.MODE_MARINA:
            return self.settings.marina_radius
        if s.mode == c.MODE_ANCHORED and s.rode is not None:
            return s.rode + self.settings.critical_margin
        return None

    def warning_band(self, radius: float) -> float:
        """Width of the warning band inside the alarm boundary (critical - warning margin)."""
        band = max(0.0, self.settings.critical_margin - self.settings.warning_margin)
        s = self.session
        if (s.radius_override is not None and s.radius_override > 0) or s.mode == c.MODE_MARINA:
            # Fixed radius: keep the warning boundary at no less than half the radius.
            band = min(band, radius * c.MIN_WARNING_FRACTION)
        return band

    def auto_inner_radius(self, radius: float | None) -> float:
        """Automatic inner safe radius before clamping."""
        vertical = self._vertical()
        value = c.DEFAULT_INNER_NO_DEPTH if vertical is None else c.INNER_DEPTH_FACTOR * vertical
        if radius is not None:
            value = min(max(value, c.INNER_RADIUS_FRACTION * radius), radius)
        return value

    # ------------------------------------------------------------------ commands
    def _new_session(self) -> None:
        self.session = Session(session_id=uuid.uuid4().hex)
        self._reset_alarm_state()

    def _reset_alarm_state(self) -> None:
        self._pending_since = None
        self._pending_count = 0
        self._counted_seq = -1
        self._reset_clear()
        self._warning_latched = False
        self._sustain_warning_clear.reset()
        self._sustain_drag.reset()
        self._sustain_awa.reset()
        self._sustain_shift.reset()
        self._lift_until = None
        self._sog_track.clear()
        self._derived_sog = None
        self.revision += 1

    def drop(self, now: float, utc: datetime, depth: float | None = None) -> None:
        """Record the anchor drop point."""
        if self.session.mode not in (c.MODE_IDLE, c.MODE_DROPPED):
            raise CommandError("invalid_mode", mode=self.session.mode)
        fix = self._require_fix(now)
        lat, lon, method, _reason = self.bow_position(fix, now)
        if depth is not None and (not math.isfinite(depth) or depth < 0):
            raise CommandError("invalid_depth")
        source = None
        if depth is not None:
            source = "explicit"
        else:
            live = self._fresh("depth", now) if self.settings.has_depth else None
            if live is not None:
                depth, source = live, "live"
            elif self._last_depth is not None:
                depth, source = self._last_depth.value, "last_known"
        staged = self.session if self.session.mode == c.MODE_IDLE else None
        if self.session.mode == c.MODE_IDLE:
            self._new_session()
            if staged is not None:
                self.session.radius_override = staged.radius_override
                self.session.fixed_bearing = staged.fixed_bearing
        s = self.session
        s.mode = c.MODE_DROPPED
        s.drop_lat, s.drop_lon = lat, lon
        s.drop_utc = _iso(utc)
        s.drop_depth = depth
        s.depth_source = source
        s.drop_roller = self.settings.roller_height
        s.drop_method = method
        self.revision += 1

    def anchor_set(self, now: float, utc: datetime) -> None:
        """Arm the anchor watch."""
        s = self.session
        if s.mode != c.MODE_DROPPED:
            raise CommandError("invalid_mode", mode=s.mode)
        fix = self._require_fix(now)
        lat, lon, method, _reason = self.bow_position(fix, now)
        horizontal = haversine(s.drop_lat, s.drop_lon, lat, lon)
        vertical = self._vertical()
        s.horizontal = horizontal
        s.rode = rode_length(horizontal, vertical)
        s.scope = scope_ratio(s.rode, vertical)
        s.anchor_lat, s.anchor_lon = s.drop_lat, s.drop_lon
        s.set_bearing = initial_bearing(s.drop_lat, s.drop_lon, lat, lon)
        s.set_method = method
        s.set_utc = _iso(utc)
        s.armed_utc = s.set_utc
        s.position_critical = False
        wind = self._fresh("wind_dir", now) if self.settings.has_wind_dir else None
        s.wind_ref = wind
        s.wind_ref_utc = _iso(utc) if wind is not None else None
        if wind is not None:
            # Wind from before the set (another anchorage, a previous swing) must not steer the sector.
            self._smoother.reset()
            self._smoother.add(now, wind)
        s.mode = c.MODE_ANCHORED
        self._armed_mono = now
        self._reset_alarm_state()

    def marina(self, now: float, utc: datetime) -> None:
        """Arm marina mode at the current tracker position."""
        if self.session.mode != c.MODE_IDLE:
            raise CommandError("invalid_mode", mode=self.session.mode)
        fix = self._require_fix(now)
        staged = self.session
        self._new_session()
        s = self.session
        s.radius_override = staged.radius_override
        s.mode = c.MODE_MARINA
        s.anchor_lat, s.anchor_lon = fix.latitude, fix.longitude
        s.armed_utc = _iso(utc)
        self._armed_mono = now

    def lift_press(self, now: float) -> bool:
        """Two-press lift. Returns True when the session was lifted."""
        if self.session.mode == c.MODE_IDLE:
            raise CommandError("invalid_mode", mode=self.session.mode)
        if self._lift_until is not None and now <= self._lift_until:
            self.lift()
            return True
        self._lift_until = now + c.LIFT_WINDOW_S
        return False

    def lift(self) -> None:
        """End the session."""
        if self.session.mode == c.MODE_IDLE:
            raise CommandError("invalid_mode", mode=self.session.mode)
        self.session = Session()
        self._armed_mono = None
        self._reset_alarm_state()

    def set_anchor(
        self,
        now: float,
        utc: datetime,
        latitude: float | None = None,
        longitude: float | None = None,
        bearing: float | None = None,
        distance: float | None = None,
        radius: float | None = None,
        reset_radius: bool = False,
    ) -> None:
        """Manually set the anchor position and/or radius."""
        has_abs = latitude is not None or longitude is not None
        has_rel = bearing is not None or distance is not None
        if has_abs and has_rel:
            raise CommandError("mixed_coordinates")
        if has_abs and (latitude is None or longitude is None):
            raise CommandError("incomplete_coordinates")
        if has_rel and (bearing is None or distance is None):
            raise CommandError("incomplete_coordinates")
        if radius is not None and (not math.isfinite(radius) or radius <= 0):
            raise CommandError("invalid_radius")
        if not (has_abs or has_rel or radius is not None or reset_radius):
            raise CommandError("nothing_to_set")
        position: tuple[float, float] | None = None
        if has_abs:
            if not valid_coordinate(latitude, longitude):
                raise CommandError("invalid_coordinates")
            position = (float(latitude), float(longitude))
        elif has_rel:
            fix = self._require_fix(now)
            if distance < 0:
                raise CommandError("invalid_distance")
            position = destination(fix.latitude, fix.longitude, bearing, distance)
        s = self.session
        if position is not None:
            if s.mode == c.MODE_IDLE:
                staged = s
                self._new_session()
                self.session.radius_override = staged.radius_override
                self.session.fixed_bearing = staged.fixed_bearing
                s = self.session
                s.mode = c.MODE_DROPPED
                s.drop_utc = _iso(utc)
                s.drop_roller = self.settings.roller_height
                s.drop_method = "manual"
            if s.mode == c.MODE_DROPPED:
                s.drop_lat, s.drop_lon = position
            else:
                s.anchor_lat, s.anchor_lon = position
                s.center_overridden = True
        if reset_radius:
            s.radius_override = None
        if radius is not None:
            s.radius_override = float(radius)
        self.geometry_changed()

    def set_radius_override(self, value: float | None) -> None:
        """Set or clear (None/0) the session radius override."""
        self.session.radius_override = value if value and value > 0 else None
        self.geometry_changed()

    def set_fixed_bearing(self, value: float | None) -> None:
        """Set or clear the explicit fixed sector bearing."""
        self.session.fixed_bearing = None if value is None else normalize_bearing(value)
        self.geometry_changed()

    def rebaseline_wind(self, now: float, utc: datetime) -> None:
        """Capture the current true wind as the shift reference."""
        if self.session.mode != c.MODE_ANCHORED:
            raise CommandError("invalid_mode", mode=self.session.mode)
        wind = self._fresh("wind_dir", now) if self.settings.has_wind_dir else None
        if wind is None:
            raise CommandError("no_wind_direction")
        self.session.wind_ref = wind
        self.session.wind_ref_utc = _iso(utc)
        self._sustain_shift.reset()

    # ------------------------------------------------------------------ zone
    def _resolve_zone(
        self, now: float, radius: float
    ) -> tuple[ZoneDescriptor, str, str | None, str | None, float | None]:
        """Return (zone, effective shape, effective direction mode, fallback reason, axis)."""
        s, cfg = self.session, self.settings
        circle = ZoneDescriptor(
            s.anchor_lat,
            s.anchor_lon,
            c.SHAPE_CIRCLE,
            radius,
            warning_distance=self.warning_band(radius),
        )
        if s.mode == c.MODE_MARINA or cfg.zone_shape != c.SHAPE_WIND_SHAPED:
            return circle, c.SHAPE_CIRCLE, None, None, None
        requested = cfg.requested_direction_mode
        reason = None
        axis = None
        widen = 0.0
        mode = requested
        if requested == c.DIRECTION_FOLLOW_WIND and not cfg.has_wind_dir:
            mode = c.DIRECTION_FIXED
            reason = "no_wind_sensor"
        if mode == c.DIRECTION_FIXED:
            axis = s.fixed_bearing if s.fixed_bearing is not None else s.set_bearing
            if axis is None:
                return circle, c.SHAPE_CIRCLE, mode, "fixed_bearing_unknown", None
        else:
            state = self._reading_state("wind_dir", now)
            if state != "ok" or not self._smoother.has_data:
                return (
                    circle,
                    c.SHAPE_CIRCLE,
                    mode,
                    f"direction_{'stale' if state == 'stale' else 'unavailable'}",
                    None,
                )
            if not cfg.has_wind_speed:
                return circle, c.SHAPE_CIRCLE, mode, "speed_unavailable", None
            sstate = self._reading_state("wind_speed", now)
            if sstate != "ok":
                return (
                    circle,
                    c.SHAPE_CIRCLE,
                    mode,
                    f"speed_{'stale' if sstate == 'stale' else 'unavailable'}",
                    None,
                )
            min_wind = cfg.min_wind
            if self._last_effective is not None and self._last_effective[0] == c.SHAPE_WIND_SHAPED:
                min_wind = max(0.0, min_wind - c.MIN_WIND_HYSTERESIS_KN)
            if self.readings["wind_speed"].value < min_wind:
                return circle, c.SHAPE_CIRCLE, mode, "low_wind", None
            smoothed = self._smoother.value(now)
            # The smoothed axis lags a real shift. Widen the sector to cover both the smoothed
            # and the current wind, so a boat that already follows the new wind stays inside.
            lag = (self.readings["wind_dir"].value - smoothed + 540.0) % 360.0 - 180.0
            axis = normalize_bearing(smoothed + lag / 2.0 + 180.0)
            widen = abs(lag) / 2.0
        inner = min(self.auto_inner_radius(radius), radius)
        zone = ZoneDescriptor(
            s.anchor_lat,
            s.anchor_lon,
            c.SHAPE_WIND_SHAPED,
            radius,
            inner,
            axis,
            min(180.0, max(0.0, cfg.half_angle + widen)),
            self.warning_band(radius),
        )
        return zone, c.SHAPE_WIND_SHAPED, mode, reason, axis

    # ------------------------------------------------------------------ evaluate
    def _update_clear(self, boundary: float, fix: Fix, now: float, new_fix: bool) -> None:
        """Collect inside evidence for clearing a confirmed position alarm."""
        margin = max(c.CLEAR_MARGIN_M, fix.accuracy or 0.0)
        if boundary < margin:
            self._reset_clear()
            return
        if self._clear_since is None:
            self._clear_since = now
            self._clear_count = 1
        elif new_fix:
            self._clear_count += 1
        if self._clear_count >= c.CONFIRM_FIXES and now - self._clear_since >= c.CONFIRM_SECONDS:
            self.session.position_critical = False
            self._reset_clear()

    def _update_warning(
        self, zone: ZoneDescriptor, rng: float, brg: float, boundary: float, now: float, weak: bool
    ) -> None:
        """Latch the position warning; release it after a sustained margin inside the warning line.

        A weak (low-accuracy) fix alone does not latch the warning: it still counts toward
        confirming a critical alarm, but a single outlier must not raise and clear a warning.
        """
        if self.session.position_critical:
            self._warning_latched = True
            self._sustain_warning_clear.reset()
            return
        if zone.in_warning(rng, brg):
            if weak:
                return
            self._warning_latched = True
            self._sustain_warning_clear.reset()
            return
        if not self._warning_latched:
            return
        deep = rng <= zone.protected_radius or boundary > zone.warning_distance + c.WARNING_CLEAR_MARGIN_M
        if self._sustain_warning_clear.update(deep, now, c.WARNING_CLEAR_S):
            self._warning_latched = False
            self._sustain_warning_clear.reset()

    def evaluate(self, now: float) -> Snapshot:
        """Evaluate all checks and return a fresh snapshot."""
        s, cfg = self.session, self.settings
        snap = Snapshot(
            mode=s.mode,
            session_id=s.session_id,
            requested_shape=cfg.zone_shape,
            requested_direction_mode=cfg.requested_direction_mode,
            rode=s.rode,
            scope=s.scope,
            depth_at_drop=s.drop_depth,
            center_overridden=s.center_overridden,
            fixed_bearing=s.fixed_bearing if s.fixed_bearing is not None else s.set_bearing,
            wind_ref=s.wind_ref,
        )
        if self._lift_until is not None and now > self._lift_until:
            self._lift_until = None
        snap.lift_armed = self._lift_until is not None
        fix = self.fresh_fix(now)
        snap.wind_speed = self._fresh("wind_speed", now)
        snap.wind_dir = self._fresh("wind_dir", now)
        awa = self._fresh("awa", now)
        snap.awa = None if awa is None else signed_angle(awa)
        heading, var_source, _reason = self._heading(now)
        snap.true_heading = heading
        snap.variation_source = var_source

        # GPS health
        if self.fix is not None:
            snap.accuracy = self.fix.accuracy
            snap.low_accuracy = self.fix.accuracy is not None and self.fix.accuracy > cfg.accuracy_limit
        base = self._gps_base_mono if self._gps_base_mono is not None else self._armed_mono
        if self.fix is not None:
            base = self.fix.mono
        if base is not None and (self.fix is not None or self.armed):
            snap.gps_age = max(0.0, now - base)
        if self.gps_unavailable:
            snap.gps_status = "unavailable"
        elif self.fix is None:
            snap.gps_status = "waiting"
        elif fix is None:
            snap.gps_status = "stale"
        else:
            snap.gps_status = "ok"

        # Bow position
        ref = self.fix
        if ref is not None:
            lat, lon, method, reason = self.bow_position(ref, now)
            snap.bow_lat, snap.bow_lon = lat, lon
            snap.offset_unapplied = cfg.bow_offset > 0 and method == "gps"
            snap.offset_reason = reason if snap.offset_unapplied else None
            snap.last_known = fix is None

        # Suggested rode
        snap.target_scope = cfg.target_scope
        if cfg.has_depth:
            depth_used, depth_source = self._fresh("depth", now), "live"
            if depth_used is None and s.mode != c.MODE_IDLE and s.drop_depth is not None:
                depth_used, depth_source = s.drop_depth, "at_drop"
            if depth_used is None and self._last_depth is not None:
                depth_used, depth_source = self._last_depth.value, "last_known"
            if depth_used is not None:
                snap.suggested_depth, snap.suggested_depth_source = depth_used, depth_source
                snap.suggested_rode = max(0.0, (depth_used + cfg.roller_height) * cfg.target_scope)

        # Anchor reference/geometry
        reasons: set[str] = set()
        center = None
        if s.mode in (c.MODE_ANCHORED, c.MODE_MARINA):
            center = (s.anchor_lat, s.anchor_lon)
        elif s.mode == c.MODE_DROPPED:
            center = (s.drop_lat, s.drop_lon)
        if center is not None:
            snap.anchor_lat, snap.anchor_lon = center
        if center is not None and ref is not None and center[0] is not None:
            _e, _n, rng, _b = to_local(center[0], center[1], snap.bow_lat, snap.bow_lon)
            snap.distance = rng
            snap.bearing_to_anchor = initial_bearing(snap.bow_lat, snap.bow_lon, *center)

        if s.mode == c.MODE_ANCHORED and s.rode is not None:
            snap.inner_radius_auto = self.auto_inner_radius(self.outer_radius())
        elif s.mode in (c.MODE_IDLE, c.MODE_DROPPED):
            snap.inner_radius_auto = self.auto_inner_radius(None)

        snap.revision = self.revision
        if not self.armed:
            snap.level = c.LEVEL_OFF
            snap.radius = self.outer_radius()
            self._pending_since = None
            self.snapshot = snap
            return snap

        radius = self.outer_radius() or cfg.marina_radius
        snap.radius = radius
        zone, eff_shape, eff_mode, fallback, axis = self._resolve_zone(now, radius)
        key = (eff_shape, eff_mode)
        if self._last_effective is not None and self._last_effective != key:
            # Automatic shape change: pending outside evidence and the warning latch stay;
            # clearing evidence restarts against the new boundary.
            self._reset_clear()
            self.revision += 1
        self._last_effective = key
        snap.revision = self.revision
        snap.zone = zone
        snap.effective_shape = eff_shape
        snap.effective_direction_mode = eff_mode
        snap.fallback_reason = fallback
        snap.sector_axis = axis

        # Position checks
        if fix is not None:
            lat, lon = snap.bow_lat, snap.bow_lon
            _e, _n, rng, brg = to_local(zone.latitude, zone.longitude, lat, lon)
            inside = zone.contains(rng, brg)
            boundary = zone.distance_to_boundary(rng, brg)
            snap.distance_to_boundary = boundary
            new_fix = fix.seq != self._counted_seq
            if inside:
                self._pending_since = None
                self._pending_count = 0
                if s.position_critical:
                    self._update_clear(boundary, fix, now, new_fix)
            else:
                self._reset_clear()
                if not s.position_critical:
                    if self._pending_since is None:
                        self._pending_since = now
                        self._pending_count = 1
                    elif new_fix:
                        self._pending_count += 1
                    if (
                        self._pending_count >= c.CONFIRM_FIXES
                        and now - self._pending_since >= c.CONFIRM_SECONDS
                    ):
                        s.position_critical = True
                        self._pending_since = None
                        self._pending_count = 0
            self._counted_seq = fix.seq
            weak = fix.accuracy is not None and fix.accuracy > cfg.accuracy_limit
            self._update_warning(zone, rng, brg, boundary, now, weak)
            snap.position_warning = self._warning_latched
        else:
            self._pending_since = None
            self._pending_count = 0
            self._reset_clear()
            self._sustain_warning_clear.reset()
            snap.position_warning = self._warning_latched
        snap.position_pending = self._pending_since is not None
        snap.position_alarm = s.position_critical
        if snap.position_warning:
            reasons.add(c.REASON_POSITION_WARNING)
        if snap.position_pending:
            reasons.add(c.REASON_POSITION_PENDING)
        if snap.position_alarm:
            reasons.add(c.REASON_POSITION_CRITICAL)

        # SOG / drag
        if cfg.has_sog:
            sog = self._fresh("sog", now)
            snap.sog_source = "sensor"
        elif fix is not None and fix.sog is not None:
            sog = fix.sog
            snap.sog_source = "tracker"
        else:
            sog = self._derived_sog if fix is not None else None
            snap.sog_source = "derived"
        snap.sog = sog
        snap.drag = self._sustain_drag.update(sog is not None and sog > cfg.sog_threshold, now, cfg.sustain)
        if snap.drag:
            reasons.add(c.REASON_DRAG)

        # Wind checks (anchored only)
        gate = s.mode == c.MODE_ANCHORED and snap.wind_speed is not None and snap.wind_speed >= cfg.min_wind
        snap.wind_gate_open = gate
        snap.awa_alarm = self._sustain_awa.update(
            gate and snap.awa is not None and abs(snap.awa) > cfg.awa_limit, now, cfg.sustain
        )
        if s.wind_ref is not None and snap.wind_dir is not None:
            snap.wind_shift_delta = angle_diff(snap.wind_dir, s.wind_ref)
        snap.wind_shift_alarm = self._sustain_shift.update(
            gate and snap.wind_shift_delta is not None and snap.wind_shift_delta > cfg.wind_shift_limit,
            now,
            cfg.sustain,
        )
        if snap.awa_alarm:
            reasons.add(c.REASON_AWA)
        if snap.wind_shift_alarm:
            reasons.add(c.REASON_WIND_SHIFT)
        snap.combined = snap.drag and (snap.awa_alarm or snap.wind_shift_alarm)
        if snap.combined:
            reasons.add(c.REASON_COMBINED)

        # GPS staleness
        age = snap.gps_age if snap.gps_age is not None else 0.0
        if self.gps_unavailable:
            reasons.add(c.REASON_GPS_UNAVAILABLE)
        if age >= cfg.stale_warn or self.gps_unavailable:
            snap.gps_stale = True
            reasons.add(c.REASON_GPS_STALE)
        if age >= cfg.stale_crit:
            reasons.add(c.REASON_GPS_LOST)

        snap.reasons = [r for r in c.REASON_ORDER if r in reasons]
        if reasons & c.CRITICAL_REASONS:
            snap.level = c.LEVEL_CRITICAL
        elif reasons:
            snap.level = c.LEVEL_WARNING
        else:
            snap.level = c.LEVEL_OK
        self.snapshot = snap
        return snap

    def decision_progress(self, now: float) -> dict[str, int | float | None]:
        """Return confirmation evidence without exposing a fix."""
        return {
            "pending_count": self._pending_count,
            "pending_seconds": round(now - self._pending_since, 1)
            if self._pending_since is not None
            else None,
            "clear_count": self._clear_count,
            "clear_seconds": round(now - self._clear_since, 1) if self._clear_since is not None else None,
        }

    def clone_settings(self, **changes: object) -> Settings:
        """Return a copy of settings with changes."""
        return replace(self.settings, **changes)
