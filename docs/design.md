# Smart Anchor Alarm: implementation design

See the [product requirements](requirements.md) for expected behavior and the [README](../README.md) for installation and operation.

## Components and state

| Component | Responsibility |
| --- | --- |
| `config_flow.py`, `inputs.py` | Collect tracker, optional instrument entities, and per-boat options. Parse incoming values into the units used by the watch. |
| `engine.py`, `models.py`, `geometry.py`, `zone.py`, `wind.py` | Evaluate the watch without Home Assistant imports. Hold session state and produce a snapshot with geometry, GPS health, and alarm reasons. |
| `runtime.py`, `storage.py`, `samples.py` | Run one watch per config entry, subscribe to tracker and instrument reports, evaluate on input and a one-second timer, and persist sessions and position samples separately. |
| Entity platforms, `services.py`, `notifications.py` | Publish readings, diagnostics and controls; validate and route actions; notify on watch and alarm transitions. |
| `dashboard.py`, `frontend/`, `websocket.py` | Register the dashboard strategy and map card, render the effective zone, and serve session positions to authorized readers. |

Config entries hold tracker and instrument assignments and watch options. Session storage holds the mode, captured positions and depth, armed geometry, session overrides, and position alarm state. On startup the runtime restores the session, reads the current entity states and resumes evaluation. Store failures and notification delivery failures are exposed as faults. Downloadable diagnostics redact coordinates, bearings, boat names, tracker and instrument entity IDs, notification targets, and session IDs, and report fault categories instead of raw messages.

The manifest lists `frontend` under `after_dependencies`, not `dependencies`: the watch, its entities, and notifications work without the frontend, and the dashboard and card are registered only when it is loaded.

## Watch geometry

**Drop** captures the tracker position or its projection to the bow. True heading combines a fresh magnetic heading with sensor variation or, if unavailable, the manual variation (config key `manual_declination`). If true heading cannot be resolved, the tracker fix is used without the offset. Drop depth comes from an explicit action parameter, live depth, or last known depth. **Set** uses the distance between drop and set positions. Estimated rode is the hypotenuse of that distance and the captured depth plus roller height; without a usable vertical distance, it uses the horizontal distance alone. Scope is available when the vertical distance is known.

The normal anchored outer radius is `rode + critical margin`. The warning band is inset by `critical margin − warning margin`. A positive override or the Marina radius supplies a fixed outer radius; for those radii, the inset is capped at half the radius. The default margins are 5 m (warning) and 15 m (critical).

A wind-shaped zone is the union of an inner circle and a sector with the outer radius. Follow-wind points the sector downwind using smoothed true wind direction, seeded with the current wind at Anchor set. While the smoothed direction lags a shift, the sector is centred between the smoothed and current wind and widened by half the difference, so a boat that already follows the new wind stays inside. Follow-wind requires fresh direction and wind speed at or above the configured minimum; once the sector is active it stays until wind speed drops 1 kn below that minimum. If no direction sensor is configured, it tries fixed-bearing mode. Fixed mode uses an explicit session bearing or the drop-to-set bearing. When the effective sector cannot be resolved, or in Marina, the engine uses a circle. Automatic inner radius is the larger of half the outer radius and 1.5 times the vertical distance (5 m without depth), capped by the outer radius. Positions inside the inner circle never raise a position warning or alarm.

## Alarm evaluation

- **Position:** The approach band warns before a breach. The warning latches and ends only after the boat stays more than 2 m inside the warning line for 30 seconds, so GPS noise at the line does not flap. A breach becomes critical only after two distinct outside fixes spanning at least five seconds, so a short multipath excursion from a fast GPS does not escalate. A fix whose reported accuracy exceeds the limit still counts toward that confirmation, but cannot by itself latch the position warning. Pending evidence survives a change of the effective zone shape and is dropped only when the boat is inside the current zone. A confirmed position alarm clears only after two distinct fixes spanning at least five seconds, each at least max(5 m, reported GPS accuracy) inside the boundary; an outside or marginal fix restarts that count. Unusable GPS clears pending and clearing evidence without clearing an already-confirmed position alarm.
- **Movement and wind:** Drag uses sustained SOG above the threshold. If no SOG sensor is configured, the engine prefers a valid `speed` attribute (m/s) on a fresh tracker fix; otherwise it derives SOG from tracker motion. In Anchored mode and above the wind gate, the engine checks sustained apparent-wind angle and true-wind shift relative to a captured or re-baselined direction. Sustained drag plus either active wind alarm is critical, even before the position boundary is crossed.
- **GPS:** Unavailable or stale GPS warns, and extended loss is critical. Horizontal accuracy above the configured limit sets a low-accuracy flag; it does not invalidate an otherwise usable fix.

The highest active reason determines the alarm level. Runtime publishes `anchor_alarm_level_changed` with the watch, session, previous and new levels, reasons, mode, and GPS context. Notification targets get episode-based warnings and configurable repeats for critical episodes. An unconfirmed breach (pending only) is shown but not announced, and all-clear is sent only after an announced warning or critical. Messages name each problem once (implied reasons such as the approach band under a confirmed breach are dropped), give distances in Home Assistant's unit system, and omit GPS accuracy when there is no current fix. A snooze (button or `anchor_alarm.snooze_alarm`) silences critical repeats for a set time while the alarm stays active; it ends with the critical episode, and if the alarm is still critical when it expires, repeats resume at once. Critical messages carry a payload that requests the iOS critical sound and the Android alarm stream; it goes to every target so notify groups pass it on, and other services ignore it. While a watch is armed, the runtime checks that notify targets are configured and registered, rechecking when notify services are added or removed. The restart notification is sent after Home Assistant has started and waits up to two minutes for each target's notify service; a target still missing then is recorded as failed and keeps the notification fault on. A problem turns on the notification fault, raises a repair issue, and is named in the arm notification. Depth and speed inputs without a unit are read as metres and knots and reported in the watch fault attributes without setting the fault.

## Dashboards and samples

The integration registers the **Anchor Watch** community dashboard strategy and the **Anchor zone map** card. The user adds the dashboard through the picker. Its generated views use each boat's entities for status and controls. The card renders the engine's effective zone description, not a second alarm evaluation. It can display a track, a heatmap, or both. Basemap and satellite tiles are external; local watch evaluation does not depend on them.

The runtime samples new usable fixes while armed, at most once per 10 seconds. Samples are scoped to the session and bounded to 12 hours or 4,320 points; GPS interruptions can mark breaks in the track. The map endpoint checks access to the watch before returning its positions.

## Localization

Backend text comes from `strings.json` and `translations/<lang>.json`: config and options flows, entity names, states and attributes, exceptions, repair issues, and notification texts. The runtime loads notification messages and their placeholder values (alert levels, GPS status, fallback reasons) in the Home Assistant system language. Frontend text lives in `frontend/i18n.js` (and a table in the simulator's `anchor-alarm-sim.js`). It is selected from the user's `hass.locale.language` and falls back to the base language, then English. Device model names, default entry titles, and WebSocket error messages are not translatable through Home Assistant and stay in English.

## Simulator and verification

[`simulator/custom_components/anchor_alarm_sim`](../simulator/custom_components/anchor_alarm_sim) is a separate integration with its own tracker, instruments, controls, and dashboard strategy. It advances scenario phases and publishes readings through Home Assistant. Every scenario needs a watch that uses its tracker: the one bound in its options, or, with nothing bound, the only loaded boat that uses the tracker. The simulator does not replace or bypass watch evaluation. Release automation packages it as `anchor_alarm_sim.zip`.

Python tests cover engine, geometry, configuration, integration lifecycle, and simulator scenarios. JavaScript tests cover frontend geometry and strategy generation. The [development commands](../README.md#development) run the suites locally.
## Troubleshooting traces

The runtime retains a bounded, per-entry history of alarm decisions in memory. It samples routine evaluations and records changes to alarm, GPS and zone state immediately. Diagnostics use an explicit allowlist for decision data; they don't include position history or raw error messages. See the README for how to capture startup and browser logs.
