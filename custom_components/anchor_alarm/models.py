"""Typed models for the pure watch engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from typing import Any

from . import const as c
from .zone import ZoneDescriptor


@dataclass(slots=True)
class Settings:
    """Engine tuning and input availability."""

    roller_height: float = 1.0
    bow_offset: float = 0.0
    warning_margin: float = 5.0
    critical_margin: float = 15.0
    target_scope: float = 5.0
    sog_threshold: float = c.SOG_THRESHOLD_KN
    awa_limit: float = c.AWA_LIMIT_DEG
    wind_shift_limit: float = c.WIND_SHIFT_LIMIT_DEG
    min_wind: float = c.MIN_WIND_KN
    sustain: float = c.SUSTAIN_S
    accuracy_limit: float = c.ACCURACY_LIMIT_M
    stale_warn: float = c.STALE_WARN_S
    stale_crit: float = c.STALE_CRIT_S
    marina_radius: float = c.MARINA_RADIUS_M
    zone_shape: str = c.SHAPE_CIRCLE
    half_angle: float = 60.0
    direction_mode: str | None = None
    smoothing_window: float = c.WIND_SMOOTHING_S
    has_depth: bool = False
    has_wind_speed: bool = False
    has_awa: bool = False
    has_wind_dir: bool = False
    has_sog: bool = False
    has_heading: bool = False

    @property
    def requested_direction_mode(self) -> str:
        """Requested direction mode with its default."""
        if self.direction_mode in c.DIRECTION_MODES:
            return self.direction_mode
        return c.DIRECTION_FOLLOW_WIND if self.has_wind_dir else c.DIRECTION_FIXED


@dataclass(slots=True)
class Reading:
    """Latest valid numeric report of an optional input."""

    value: float
    mono: float


@dataclass(slots=True)
class Fix:
    """Accepted GPS report."""

    latitude: float
    longitude: float
    accuracy: float | None
    mono: float
    utc: datetime
    seq: int = 0
    sog: float | None = None


@dataclass(slots=True)
class Session:
    """Durable watch session state."""

    session_id: str | None = None
    mode: str = c.MODE_IDLE
    drop_lat: float | None = None
    drop_lon: float | None = None
    drop_utc: str | None = None
    drop_depth: float | None = None
    depth_source: str | None = None
    drop_roller: float | None = None
    drop_method: str | None = None
    anchor_lat: float | None = None
    anchor_lon: float | None = None
    set_utc: str | None = None
    set_method: str | None = None
    horizontal: float | None = None
    rode: float | None = None
    scope: float | None = None
    radius_override: float | None = None
    center_overridden: bool = False
    set_bearing: float | None = None
    fixed_bearing: float | None = None
    wind_ref: float | None = None
    wind_ref_utc: str | None = None
    position_critical: bool = False
    last_fix_utc: str | None = None
    armed_utc: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialize."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Session:
        """Deserialize, ignoring unknown keys."""
        names = {f.name for f in fields(cls)}
        session = cls(**{k: v for k, v in data.items() if k in names})
        if session.mode not in c.MODES:
            raise ValueError(f"invalid mode {session.mode!r}")
        return session


@dataclass(slots=True)
class Snapshot:
    """Published evaluation result."""

    mode: str = c.MODE_IDLE
    level: str = c.LEVEL_OFF
    reasons: list[str] = field(default_factory=list)
    session_id: str | None = None
    revision: int = 0
    position_warning: bool = False
    position_pending: bool = False
    position_alarm: bool = False
    drag: bool = False
    awa_alarm: bool = False
    wind_shift_alarm: bool = False
    combined: bool = False
    gps_stale: bool = False
    gps_status: str = "waiting"
    gps_age: float | None = None
    low_accuracy: bool = False
    accuracy: float | None = None
    last_known: bool = False
    distance: float | None = None
    bearing_to_anchor: float | None = None
    distance_to_boundary: float | None = None
    radius: float | None = None
    rode: float | None = None
    scope: float | None = None
    depth_at_drop: float | None = None
    suggested_rode: float | None = None
    suggested_depth: float | None = None
    suggested_depth_source: str | None = None
    target_scope: float | None = None
    sog: float | None = None
    sog_source: str | None = None
    wind_shift_delta: float | None = None
    awa: float | None = None
    wind_speed: float | None = None
    wind_dir: float | None = None
    wind_gate_open: bool = False
    anchor_lat: float | None = None
    anchor_lon: float | None = None
    bow_lat: float | None = None
    bow_lon: float | None = None
    true_heading: float | None = None
    variation_source: str = "unknown"
    offset_unapplied: bool = False
    offset_reason: str | None = None
    zone: ZoneDescriptor | None = None
    requested_shape: str = c.SHAPE_CIRCLE
    effective_shape: str | None = None
    requested_direction_mode: str = c.DIRECTION_FIXED
    effective_direction_mode: str | None = None
    fallback_reason: str | None = None
    inner_radius_auto: float | None = None
    sector_axis: float | None = None
    fixed_bearing: float | None = None
    lift_armed: bool = False
    center_overridden: bool = False
    wind_ref: float | None = None
