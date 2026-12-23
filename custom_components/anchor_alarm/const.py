"""Constants shared by the pure engine and the Home Assistant glue (no HA imports)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

DOMAIN = "anchor_alarm"
NAME = "Smart Anchor Alarm"

# Config entry data
CONF_BOAT_NAME = "name"
CONF_TRACKER = "tracker"
CONF_DEPTH = "depth_entity"
CONF_WIND_SPEED = "wind_speed_entity"
CONF_AWA = "awa_entity"
CONF_WIND_DIR = "wind_direction_entity"
CONF_SOG = "sog_entity"
CONF_HEADING = "heading_entity"
CONF_VARIATION = "variation_entity"
INPUT_KEYS = {
    CONF_DEPTH: "depth",
    CONF_WIND_SPEED: "wind_speed",
    CONF_AWA: "awa",
    CONF_WIND_DIR: "wind_dir",
    CONF_SOG: "sog",
    CONF_HEADING: "heading",
    CONF_VARIATION: "variation",
}

# Options
CONF_MANUAL_DECLINATION = "manual_declination"
CONF_ROLLER_HEIGHT = "roller_height"
CONF_BOW_OFFSET = "bow_offset"
CONF_WARNING_MARGIN = "warning_margin"
CONF_CRITICAL_MARGIN = "critical_margin"
CONF_TARGET_SCOPE = "target_scope"
CONF_SOG_THRESHOLD = "sog_threshold"
CONF_AWA_LIMIT = "awa_limit"
CONF_WIND_SHIFT_LIMIT = "wind_shift_limit"
CONF_MIN_WIND = "min_wind"
CONF_SUSTAIN = "sustain"
CONF_ACCURACY_LIMIT = "accuracy_limit"
CONF_STALE_WARN = "stale_warn"
CONF_STALE_CRIT = "stale_crit"
CONF_REPEAT_MINUTES = "critical_repeat"
CONF_HEARTBEAT = "heartbeat_time"
CONF_MARINA_RADIUS = "marina_radius"
CONF_ZONE_SHAPE = "zone_shape"
CONF_HALF_ANGLE = "sector_half_angle"
CONF_DIRECTION_MODE = "sector_direction_mode"
CONF_SMOOTHING = "wind_smoothing"
CONF_INNER_RADIUS = "inner_safe_radius"
CONF_NOTIFY_TARGETS = "notify_targets"
CONF_AIS_ENABLED = "ais_enabled"
CONF_AIS_RANGE = "ais_range"
CONF_AIS_MAX_TARGETS = "ais_max_targets"
CONF_AIS_PROXIMITY = "ais_proximity_distance"
CONF_AIS_DRAG_MARGIN = "ais_drag_margin"

MIN_WARNING_FRACTION = 0.5

DEFAULTS: dict[str, object] = {
    CONF_ROLLER_HEIGHT: 1.0,
    CONF_BOW_OFFSET: 0.0,
    CONF_WARNING_MARGIN: 5.0,
    CONF_CRITICAL_MARGIN: 15.0,
    CONF_TARGET_SCOPE: 5.0,
    CONF_SOG_THRESHOLD: 1.2,
    CONF_AWA_LIMIT: 60.0,
    CONF_WIND_SHIFT_LIMIT: 45.0,
    CONF_MIN_WIND: 5.0,
    CONF_SUSTAIN: 30.0,
    CONF_ACCURACY_LIMIT: 50.0,
    CONF_STALE_WARN: 30.0,
    CONF_STALE_CRIT: 60.0,
    CONF_REPEAT_MINUTES: 2.0,
    CONF_HEARTBEAT: "",
    CONF_MARINA_RADIUS: 15.0,
    CONF_ZONE_SHAPE: "circle",
    CONF_HALF_ANGLE: 60.0,
    CONF_SMOOTHING: 120.0,
    CONF_INNER_RADIUS: 0.0,
    CONF_NOTIFY_TARGETS: [],
    CONF_AIS_ENABLED: True,
    CONF_AIS_RANGE: 500.0,
    CONF_AIS_MAX_TARGETS: 20,
    CONF_AIS_PROXIMITY: 30.0,
    CONF_AIS_DRAG_MARGIN: 15.0,
}


def ais_enabled(options: Mapping[str, Any]) -> bool:
    """AIS is on unless the options explicitly turn it off (a missing value means on)."""
    return bool(options.get(CONF_AIS_ENABLED, True))


MODE_IDLE = "idle"
MODE_DROPPED = "dropped"
MODE_ANCHORED = "anchored"
MODE_MARINA = "marina"
MODES = [MODE_IDLE, MODE_DROPPED, MODE_ANCHORED, MODE_MARINA]

LEVEL_OFF = "off"
LEVEL_OK = "ok"
LEVEL_WARNING = "warning"
LEVEL_CRITICAL = "critical"
LEVELS = [LEVEL_OFF, LEVEL_OK, LEVEL_WARNING, LEVEL_CRITICAL]
LEVEL_RANK = {LEVEL_OFF: 0, LEVEL_OK: 1, LEVEL_WARNING: 2, LEVEL_CRITICAL: 3}

SHAPE_CIRCLE = "circle"
SHAPE_WIND_SHAPED = "wind_shaped"
SHAPES = [SHAPE_CIRCLE, SHAPE_WIND_SHAPED]
DIRECTION_FOLLOW_WIND = "follow_wind"
DIRECTION_FIXED = "fixed_bearing"
DIRECTION_MODES = [DIRECTION_FOLLOW_WIND, DIRECTION_FIXED]

# Alarm reasons (stable keys) and severity
REASON_POSITION_WARNING = "position_warning"
REASON_POSITION_PENDING = "position_pending"
REASON_POSITION_CRITICAL = "position_critical"
REASON_DRAG = "drag"
REASON_AWA = "awa_out_of_window"
REASON_WIND_SHIFT = "wind_shift"
REASON_COMBINED = "combined"
REASON_GPS_STALE = "gps_stale"
REASON_GPS_UNAVAILABLE = "gps_unavailable"
REASON_GPS_LOST = "gps_lost"
REASON_ORDER = [
    REASON_POSITION_CRITICAL,
    REASON_COMBINED,
    REASON_GPS_LOST,
    REASON_POSITION_PENDING,
    REASON_POSITION_WARNING,
    REASON_DRAG,
    REASON_AWA,
    REASON_WIND_SHIFT,
    REASON_GPS_UNAVAILABLE,
    REASON_GPS_STALE,
]
CRITICAL_REASONS = {REASON_POSITION_CRITICAL, REASON_COMBINED, REASON_GPS_LOST}

FALLBACK_REASONS = [
    "no_wind_sensor",
    "fixed_bearing_unknown",
    "direction_unavailable",
    "direction_stale",
    "speed_unavailable",
    "speed_stale",
    "low_wind",
]

LIFT_WINDOW_S = 10.0
CONFIRM_FIXES = 2
CONFIRM_SECONDS = 5.0
# A confirmed position alarm clears only after CONFIRM_FIXES inside fixes spanning
# CONFIRM_SECONDS, each at least max(CLEAR_MARGIN_M, GPS accuracy) inside the boundary.
CLEAR_MARGIN_M = 5.0
# A position warning ends only after the boat stays this far inside the warning line for this long.
WARNING_CLEAR_MARGIN_M = 2.0
WARNING_CLEAR_S = 30.0
# Once the wind-shaped zone is active, it falls back to the circle only below min wind minus this.
MIN_WIND_HYSTERESIS_KN = 1.0
DEFAULT_INNER_NO_DEPTH = 5.0
INNER_DEPTH_FACTOR = 1.5
# The automatic inner safe circle covers at least this fraction of the alarm radius, so a boat
# lying anywhere close to the anchor never needs to be inside the sector.
INNER_RADIUS_FRACTION = 0.5
# Minutes a critical alarm's repeat notifications stay silent after a snooze.
SNOOZE_DEFAULT_MIN = 15
SNOOZE_MAX_MIN = 120
# A restart notification waits this long for its notify service before it counts as failed.
RESTART_NOTIFY_TIMEOUT_S = 120.0
# After Home Assistant starts (or the entry reloads) wind inputs need time to load: zone
# fallback and recovery notifications wait this long, so a start-up blip is not announced.
STARTUP_INPUT_GRACE_S = 60.0
SOG_WINDOW_S = 30.0
SOG_MIN_BASELINE_S = 5.0

SAMPLE_INTERVAL_S = 10.0
SAMPLE_MAX_AGE_S = 12 * 3600.0
SAMPLE_MAX_COUNT = 4320

EVENT_LEVEL_CHANGED = "anchor_alarm_level_changed"
EVENT_AIS_WARNING = "anchor_alarm_ais_warning"

# AIS nearby vessels (see docs/design-ais.md).
AIS_ROLE = "ais_target"
OWN_SHIP_ROLE = "own_ship"
AIS_FADE_S = 6 * 60.0  # two missed 3-minute reports
AIS_HIDE_S = 10 * 60.0
AIS_TICK_S = 5.0
AIS_SAMPLE_INTERVAL_S = 60.0
AIS_HISTORY_MAX_AGE_S = 12 * 3600.0
AIS_HISTORY_MAX_PER_BOAT = 720
# Boats in range that are tracked (history, swing estimates, warnings), whatever the display cap:
# a dragging neighbour beyond the nearest boats shown still needs its history.
AIS_TRACKED_MAX = 50
AIS_LABEL_MAX = 30
# Phase 2: swing-circle estimate.
AIS_ESTIMATE_WINDOW_S = 3600.0
AIS_ESTIMATE_MIN_SPAN_S = 15 * 60.0
AIS_ESTIMATE_MIN_SAMPLES = 5
AIS_ESTIMATE_LAG_S = 10 * 60.0
AIS_ANCHORED_SOG_KN = 0.5
AIS_ANCHORED_WINDOW_S = 10 * 60.0
AIS_DEFAULT_RODE_M = 30.0
AIS_FOOTPRINT_MIN_M = 10.0
AIS_NAV_AT_ANCHOR = 1
AIS_NAV_MOORED = 5
# Phase 3: warnings.
AIS_PROXIMITY = "ais_proximity"
AIS_NEIGHBOUR_DRAG = "ais_neighbour_drag"
AIS_WARNINGS = [AIS_PROXIMITY, AIS_NEIGHBOUR_DRAG]
AIS_CONFIRM_S = 60.0
AIS_CLEAR_MARGIN_M = 10.0
AIS_CLEAR_S = 60.0
AIS_DRAG_CLOSING_M = 10.0
AIS_DRAG_CLOSING_WINDOW_S = 5 * 60.0
AIS_DRAG_REPORTS = 2
AIS_DRAG_STALL_S = 10 * 60.0
AIS_NOTIFY_COOLDOWN_S = 15 * 60.0
