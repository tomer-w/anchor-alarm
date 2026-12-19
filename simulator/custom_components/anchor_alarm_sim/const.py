"""Constants for the simulator."""

from __future__ import annotations

DOMAIN = "anchor_alarm_sim"
MAIN_DOMAIN = "anchor_alarm"
CONF_LATITUDE = "latitude"
CONF_LONGITUDE = "longitude"
CONF_BOUND_ENTRY = "bound_watch"
SENSOR_KEYS = ["depth", "wind_speed", "wind_dir", "awa", "sog", "heading", "variation"]
STATUSES = ["idle", "starting", "running", "real_time", "action_failed", "finished", "stopped"]
