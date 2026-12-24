# Smart Anchor Alarm: product requirements

Smart Anchor Alarm is a local Home Assistant safety aid that monitors a boat at anchor or in a marina. It helps the crew recognize a boat leaving its expected swing area, sustained movement or wind changes, and loss of GPS. It is not a substitute for a proper anchor watch.

## Setup and operation

- Run on Home Assistant 2026.12 or newer. Configure one watch per boat in the UI. Require a GPS `device_tracker` with coordinates; depth, wind, speed, heading, and notification targets are optional. Calculate magnetic variation from the boat's position with the World Magnetic Model; don't ask the crew for it. No Signal K or external monitoring service is required.
- Start in **Idle**. **Drop anchor** records the drop point and available depth. **Anchor set** records the backed-down position, estimates rode and scope where possible, and arms the watch. Use the bow position when the offset and heading are known; otherwise use the tracker position.
- From Idle, **Marina mode** arms a circle centered at the current GPS position without a drop/set sequence. **Lift anchor** requires a second press within 10 seconds; the corresponding automation action requires explicit confirmation. Lifting ends the session.
- Offer a circle or a wind-shaped sector plus inner circle when anchored. A sector can follow suitable wind readings or use a fixed bearing. The sector is the crew's chosen safe area (wind, depth and shoreline), so a confirmed position outside it is critical even within rode reach. Fall back to a circle when the effective sector cannot be resolved, and do not announce a fallback caused only by inputs still loading at start-up. Expose the effective shape so the dashboard reflects what the watch actually evaluates.
- Keep the warning margin distinct from the critical margin. In a normal anchored watch, add them to estimated rode to derive the warning and outer boundaries. An override replaces the outer radius; Marina supplies its own default radius. Both retain an inset warning boundary.
- With a depth sensor, show suggested rode based on depth, bow roller height, and target scope. Keep this suggestion separate from the armed watch's estimated rode and radius.

## Alerts and visibility

- Report **Off**, **OK**, **Warning**, or **Critical**, with reasons. Use warnings for the approach band, an unconfirmed boundary breach, sustained drag or wind conditions, and stale or unavailable GPS. Treat a confirmed boundary breach, sustained drag combined with an active wind alarm, and GPS loss as critical.
- Confirm a boundary breach before escalating, and confirm the return inside before clearing it. Do not let GPS noise at a boundary flap the warning or alarm. When the tracker reports the receiver's time of fix, base GPS freshness on new receiver times, not on state reports, so a replayed or cached fix never counts as fresh; without it, use the report time, and fall back to report time when the receiver time has been missing for 60 seconds while reports continue. Distinguish stale or unavailable fixes from low reported accuracy, which is flagged rather than used to reject an otherwise valid fix. Never assume missing optional instruments mean normal readings.
- Send configured warnings once per episode and repeat critical notifications at the configured interval unless disabled. Let the crew snooze repeats for a limited time without hiding or clearing the alarm. Do not notify for an unconfirmed excursion or a single low-accuracy outlier. Give distances in Home Assistant's unit system. Deliver Companion App critical payloads, including through notify groups, and provide a test-notification action. Flag an armed watch with no reachable notification targets. Expose alarm transitions for Home Assistant automations.
- Restore watch session state across restarts and send the restart notification once notify services are available. Surface storage and delivery faults rather than treating them as normal operation.
- Provide a user-added **Anchor Watch** dashboard with one view per boat, watch controls, the effective zone and position, and a session track or heatmap. Expose entities and actions independently of the dashboard.

## AIS nearby vessels

- Optional and on by default (a missing setting means on; an explicit off stays off). Until AIS targets exist, it must change nothing visible and raise no warnings. Read AIS targets from any Home Assistant `device_tracker` with `vessel_role: ais_target`, without depending on a particular integration or on anything outside Home Assistant. Base freshness on the target's last position report, not on state writes. Never show our own transponder as a target.
- Show the nearest vessels within 500 m (capped, 20 by default) on the map with heading, course and a fade for old reports, and keep 12 hours of their positions in memory while the watch is armed for the track and heatmap.
- Estimate swing circles for anchored neighbours from their history and show them as estimates.
- While anchored, warn (never critical, never part of the anchor alarm level) when a vessel stays too close or an anchored neighbour drags toward us. Confirm before raising and clearing, notify once per episode with a per-boat cool-down, let the crew mute AIS notifications, and expose warning transitions for automations. State clearly that boats without AIS are not shown.
- Keep vessel identities out of the recorder and diagnostics.

## Simulator

The separately installed simulator provides a GPS tracker and optional instrument readings, manual controls, and repeatable scenarios. Use it to exercise a dedicated **Test Boat** watch. Scenarios may issue watch commands only to the bound entry (or, with nothing bound, the only entry using the simulator's tracker) and only while that entry uses the simulator's tracker. Every scenario refuses to start without such a watch. Faster playback does not shorten the watch's real-time alarm and GPS timers.

See [the implementation design](design.md) for geometry, timing, and component details.
