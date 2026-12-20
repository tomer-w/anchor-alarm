"""Constants shared by the pure engine and the Home Assistant glue (no HA imports)."""

from __future__ import annotations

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
}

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
