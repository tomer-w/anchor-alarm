# Changelog

All notable changes are listed here. Versions follow the `version` in `custom_components/anchor_alarm/manifest.json`.

## 2026.12.1 (2026-12-20)

- The integration is now distributed as a release ZIP (`anchor_alarm.zip`), which HACS installs and counts downloads for.

## 2026.12.0 (2026-12-20)

First public release.

- Anchor watch with Drop and Set, Marina mode, and two-press Lift.
- Circle or wind-shaped safe zone, following the wind or a fixed bearing.
- Position warnings and confirmed boundary alarms with hysteresis, drag and wind alarms, and GPS stale and lost alarms.
- Notifications with critical payloads for every target, critical repeats, a daily heartbeat, and repair issues for missing targets.
- A critical alarm needs two outside fixes over at least 5 seconds; it clears after two fixes over 5 seconds well inside. Warnings release only after 30 seconds more than 2 m inside.
- Wind-shaped zone: automatic inner circle of at least half the alarm radius, and a sector that starts from the wind at Anchor set and widens while the smoothed wind catches up with a shift.
- Snooze for repeating critical alarms (dashboard button and `anchor_alarm.snooze_alarm`); the alarm stays active and visible.
- Single low-accuracy fixes and unconfirmed excursions no longer send notifications; messages name each problem once.
- The restart notification waits for notify services to load and reports a fault if a target never appears. Zone fallback notifications wait for wind inputs to load after a restart.
- Distances in notifications, number inputs, setup and options forms, and the map grid follow Home Assistant's unit system.
- GPS freshness from the receiver clock for Victron (`utc_time`) and NMEA 2000 PGN 129029 (`last_fix_at`) trackers, so replayed fixes cannot hide GPS loss; falls back to report time if the receiver time stops for 60 seconds.
- Tracker `speed` attribute used as SOG when no SOG sensor is configured.
- Wind-only entities are created only when their sensors are configured.
- Translations: English, German, French and Dutch, including notification texts in the Home Assistant system language.
- Privacy-safe debug traces and diagnostics with a short decision history.
- Anchor Watch dashboard strategy and zone map card with track and heatmap.
- Companion simulator integration for practice and testing; scenarios drive the only boat on its tracker automatically.
