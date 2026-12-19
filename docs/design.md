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

Config entries hold tracker and instrument assignments and watch options. Session storage holds the mode, captured positions and depth, armed geometry, session overrides, and position alarm state. On startup the runtime restores the session, reads the current entity states and resumes evaluation. Store failures and notification delivery failures are exposed as faults. Downloadable diagnostics redact coordinates, boat names, tracker IDs, notification targets, and session IDs.

## Watch geometry

**Drop** captures the tracker position or its projection to the bow. True heading combines a fresh magnetic heading with sensor variation or, if unavailable, manual declination. If true heading cannot be resolved, the tracker fix is used without the offset. Drop depth comes from an explicit action parameter, live depth, or last known depth. **Set** uses the distance between drop and set positions. Estimated rode is the hypotenuse of that distance and the captured depth plus roller height; without a usable vertical distance, it uses the horizontal distance alone. Scope is available when the vertical distance is known.

The normal anchored outer radius is `rode + critical margin`. The warning band is inset by `critical margin − warning margin`. A positive override or the Marina radius supplies a fixed outer radius; for those radii, the inset is capped at half the radius. The default margins are 5 m (warning) and 15 m (critical).

A wind-shaped zone is the union of an inner circle and a sector with the outer radius. Follow-wind points the sector downwind using smoothed true wind direction and requires fresh direction and wind speed at or above the configured minimum. If no direction sensor is configured, it tries fixed-bearing mode. Fixed mode uses an explicit session bearing or the drop-to-set bearing. When the effective sector cannot be resolved, or in Marina, the engine uses a circle. Automatic inner radius is 1.5 times the vertical distance, or 5 m without it, capped by the outer radius.

## Alarm evaluation

- **Position:** The approach band can warn before a breach. A breach becomes critical after two distinct outside fixes or five seconds outside with a still-fresh fix. A usable inside fix clears the position alarm. Unusable GPS clears pending confirmation without clearing an already-confirmed position alarm.
- **Movement and wind:** Drag uses sustained SOG above the threshold. If no SOG sensor is configured, the engine derives it from tracker motion. In Anchored mode and above the wind gate, the engine checks sustained apparent-wind angle and true-wind shift relative to a captured or re-baselined direction. Sustained drag plus either active wind alarm is critical, even before the position boundary is crossed.
- **GPS:** Unavailable or stale GPS warns, and extended loss is critical. Horizontal accuracy above the configured limit sets a low-accuracy flag; it does not invalidate an otherwise usable fix.

The highest active reason determines the alarm level. Runtime publishes `anchor_alarm_level_changed` with the watch, session, previous and new levels, reasons, mode, and GPS context. Notification targets get episode-based warnings and configurable repeats for critical episodes. The mobile app service payload requests critical iOS sound or the Android alarm stream.

## Dashboards and samples

The integration registers the **Anchor Watch** community dashboard strategy and the **Anchor zone map** card. The user adds the dashboard through the picker. Its generated views use each boat's entities for status and controls. The card renders the engine's effective zone description, not a second alarm evaluation. It can display a track, a heatmap, or both. Basemap and satellite tiles are external; local watch evaluation does not depend on them.

The runtime samples new usable fixes while armed, at most once per 10 seconds. Samples are scoped to the session and bounded to 12 hours or 4,320 points; GPS interruptions can mark breaks in the track. The map endpoint checks access to the watch before returning its positions.

## Simulator and verification

[`simulator/custom_components/anchor_alarm_sim`](../simulator/custom_components/anchor_alarm_sim) is a separate integration with its own tracker, instruments, controls, and dashboard strategy. It advances scenario phases and publishes readings through Home Assistant. It can run against a bound watch only when that watch uses its tracker. The simulator does not replace or bypass watch evaluation. Release automation packages it as `anchor_alarm_sim.zip`.

Python tests cover engine, geometry, configuration, integration lifecycle, and simulator scenarios. JavaScript tests cover frontend geometry and strategy generation. The [development commands](../README.md#development) run the suites locally.
