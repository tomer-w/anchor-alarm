<h1><img src="custom_components/anchor_alarm/brand/icon.png" alt="" width="48" height="48"> Smart Anchor Alarm for Home Assistant</h1>

**See where your boat is swinging, and get an alert when it strays.**

Smart Anchor Alarm turns a GPS tracker into an anchor watch. See your boat, anchor, and safe zone on a live map. Start with GPS alone, or add depth, wind, speed, and heading for more context. No Signal K server required.

> **Safety aid only.** Keep a proper anchor watch. Alerts depend on your GPS feed, Home Assistant, and your notification setup. See [Limitations](#limitations).

## What you get

- **A watch built around Drop and Set.** Mark where the anchor went down, then arm the watch after backing down.
- **Two zone shapes.** Use a circle, or a downwind sector with an inner safe circle. Let the sector follow the wind or lock it to a bearing.
- **More than a distance alarm.** Get position warnings, confirmed boundary alarms, GPS-loss alerts, and warnings for sustained drag or wind changes.
- **A dashboard without YAML.** See the live zone, boat heading when available, and the session track or heatmap. Try it ashore with the companion simulator.
- **Nearby AIS vessels.** Show the boats around you, their 12-hour tracks, estimated swing circles, and get a warning when a boat comes too close or a neighbour drags toward you.

[![Anchor Watch dashboard: the anchor zone map with your boat's green safe circle, four nearby AIS vessels with their dashed swing circles and track heatmaps off the Bequia waterfront, the Neighbours (AIS) card and the watch buttons](docs/images/ais-dashboard.png)](#ais-nearby-vessels)

## Quick start

**You need:** Home Assistant **2026.12 or newer** and a `device_tracker` with latitude and longitude that reports at least every 10–20 seconds. A marine GPS bridged through NMEA 0183/2000, Signal K, or ESPHome works well. The Companion App only works if it is set to send frequent, high-accuracy location updates; at its default rate a phone reports every few minutes when stationary, and the watch would raise a critical **GPS lost** alarm.

<!-- ha-marketplace:exclude-start -->

### Install through Home Assistant Marketplace

1. [![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=tomer-w&repository=ha-anchor-alarm&category=integration)
2. If prompted, add it as a custom repository. Select **Install** to start the integration setup.

### Manual installation (alternative)

1. Copy [`custom_components/anchor_alarm`](custom_components/anchor_alarm) into `custom_components` inside your Home Assistant configuration directory. The resulting path should be `config/custom_components/anchor_alarm/manifest.json`.
2. Restart Home Assistant.

For the companion integration, follow the [simulator installation steps](#simulator) to use the release ZIP or copy its folder.

<!-- ha-marketplace:exclude-end -->

### Configure your watch

1. If the setup form hasn't opened, go to **Settings → Devices & services → Add integration** and choose **Smart Anchor Alarm**.
2. Give the watch a name, such as **My boat**, and choose its GPS tracker. AIS targets (other vessels) are not offered, and a tracker that declares itself your own ship (`vessel_role: own_ship`, as ha-nmea2000's GPS trackers do) is pre-selected when it is the only one. Add any optional instruments and notification targets. Create a separate entry for each boat; change inputs and thresholds later under **Configure**.
3. Hard-reload the browser (**Ctrl+Shift+R**, or **Cmd+Shift+R** on Mac) so it loads the new dashboard; in the Companion app, use **Settings → Companion app → Debugging → Reset frontend cache**. Without this, **Anchor Watch** is missing from the Community dashboards list.
4. Open your dashboards, then select **Add dashboard → Community dashboards → Anchor Watch → Create** (the name and icon are filled in; see [Dashboards](#dashboards)):

   [![Open your Home Assistant instance and show your dashboards.](https://my.home-assistant.io/badges/lovelace_dashboards.svg)](https://my.home-assistant.io/redirect/lovelace_dashboards/)

5. Run the **Test notification** action before relying on alerts.

## Run a watch

| Control | What it does |
| --- | --- |
| **Drop anchor** | Records the drop point and captures depth when available. The watch is not armed yet. |
| **Anchor set** | After backing down, estimates rode from the drop-to-set distance and depth when available, then arms the watch. This is a geometry estimate, not a measurement of chain paid out. |
| **Marina mode** | From Idle, arms a circle centered on the current GPS position without a drop-and-set sequence. |
| **Lift anchor** | Press twice within 10 seconds to disarm and return to Idle. |

## Dashboards

After installing or updating, hard-reload the browser first (**Ctrl+Shift+R**, or **Cmd+Shift+R** on Mac; in the Companion app, **Settings → Companion app → Debugging → Reset frontend cache**). Then open [**Settings → Dashboards**](https://my.home-assistant.io/redirect/lovelace_dashboards/) and select **Add dashboard → Community dashboards → Anchor Watch**. The name (**Anchor Watch**, in your language) and icon (`mdi:anchor`) are filled in, so select **Create**. The generated dashboard gives each configured boat a view with watch controls, alerts, and the **Anchor zone map**. The map shows the effective zone and can switch between the track and heatmap and between map layers. The dashboard is not created automatically. Use **Take control** in the dashboard editor if you want to maintain your own layout.

| Wind-shaped sector | Circle zone |
| --- | --- |
| [![Anchor Watch showing a wind-shaped sector downwind of the anchor in a small cove](docs/images/anchor-watch-sector.png)](docs/images/anchor-watch-sector.png) | [![Anchor Watch showing a circular safe zone and the boat's swing track in the same cove](docs/images/anchor-watch-circle.png)](docs/images/anchor-watch-circle.png) |

On a phone, the map, the **Neighbours (AIS)** card and the watch status stack vertically:

<img src="docs/images/ais-mobile.png" alt="Mobile Anchor Watch dashboard: the anchor zone map with four nearby AIS vessels and their swing circles, above the Neighbours (AIS) card with the nearest vessel distance, the two AIS warnings and the notifications switch" width="360">

## Configuration reference

| Setting | What to know |
| --- | --- |
| GPS tracker | Required. It needs a position at least every 10–20 seconds: GPS is reported stale after 30 seconds (warning) and lost after 60 seconds (critical). Setup asks you to confirm a tracker whose last report is older than 30 seconds. Accuracy worse than 50 m is flagged, not filtered out. Victron trackers that report the GPS clock (`utc_time`) and NMEA 2000 PGN 129029 trackers (`last_fix_at`) get accurate GPS-loss detection: only a new receiver time counts as a fresh fix, so replayed or cached positions cannot hide a dead GPS. If reports keep arriving without the receiver time for 60 seconds, the watch falls back to report time until it returns. |
| Depth and bow geometry | Depth is optional. Bow roller height defaults to 1 m; the GPS-to-bow offset defaults to 0 m. Above 0, drop and set positions are moved to the bow along the true heading; without a usable heading, the GPS position is treated as the bow. Depth and speed inputs without a unit of measurement are read as metres and knots and listed in the `unitless_inputs` attribute of **Watch fault**. |
| Wind, speed, and heading | Optional inputs include wind speed, apparent wind angle, true wind direction, speed over ground (SOG), and magnetic heading. The heading is used only to move the GPS position to the bow when the GPS-to-bow distance is above 0, and to draw the boat on the map. Magnetic variation is calculated automatically from your position with the World Magnetic Model (WMM2025, through the `pygeomag` library); there is nothing to enter. If the model cannot give a value (for example after the model's validity ends in 2030), the GPS position is treated as the bow. |
| Rode and scope | With a depth sensor, **Suggested rode** uses `(depth + bow roller height) × target scope` (default 5:1, set on the **Alarm thresholds** page of **Configure**). It uses fresh depth first, then captured drop depth during a session, then last known depth. It does not set the alarm radius. |
| Warning and critical margins | Defaults are 5 m and 15 m, set on the **Alarm thresholds** page of **Configure**. In Anchored mode the normal warning boundary is rode plus the warning margin, and the outer alarm boundary is rode plus the critical margin. The critical margin must be larger. A warning ends only after the boat stays more than 2 m inside the warning boundary for 30 seconds. A boundary breach turns critical after two fixes spanning at least 5 seconds outside. |
| Fixed radius | The radius override replaces the outer radius; Marina otherwise uses 15 m. The warning boundary is inset by the difference between the margins, capped so it stays at least halfway out. |
| Zone shape | Circle by default. A wind-shaped zone is the safe area you choose: the sector covers where the wind will swing the boat and keeps it away from shallows and the shoreline. A boat outside the sector and the inner circle goes critical even when it is within rode reach of the anchor, so in tidal anchorages where wind and current can hold the boat upwind of its anchor, use a wider sector or the circle. Choose the zone shape on the dashboard. For a wind-shaped zone, set the sector half-angle, then choose **Follow wind** or **Fixed bearing**. The watch falls back to a circle when it cannot determine a usable direction for the selected mode. Once the sector is active, it falls back for low wind only when wind speed drops 1 kn below the 5 kn minimum. The inner safe radius is automatic: half the alarm radius (or 1.5 × depth plus roller if larger). Follow wind starts from the wind at Anchor set and widens the sector while the smoothed wind catches up with a shift. The sector controls are shown on the dashboard only for the wind-shaped zone, and the fixed-bearing controls only in **Fixed bearing** mode. After Home Assistant starts, zone fallback and recovery are announced only once the wind inputs have had a minute to load. |
| Notifications | Configure one or more Home Assistant notify services, including notify groups. Warnings notify once per episode. Critical alerts repeat every two minutes by default (configurable; set to zero to disable). **Snooze alarm** (shown on the dashboard while critical, or `anchor_alarm.snooze_alarm` with optional `minutes`, default 15) pauses the repeats while the alarm stays active; repeats resume if it is still critical when the snooze ends. An unconfirmed excursion or a single low-accuracy fix is shown but not notified. Distances in notifications, and lengths in the setup and options forms, follow Home Assistant's unit system (m or ft). After a restart, the restart notification waits up to two minutes for notify services to load; if a target never appears, **Notification fault** stays on. Every target receives the critical payload (iOS critical sound and the Android alarm stream), so phones behind a notify group still break through Do Not Disturb. On iOS, allow **Critical Alerts** for the Companion App. While a watch is armed, **Notification fault** turns on and a repair issue appears if no targets are configured or a configured target does not exist; the arm notification names missing targets. |
| Daily heartbeat | Optional **Daily heartbeat time** on the **Alarm thresholds** page of **Configure**. While a watch is armed, the watch sends one ordinary notification a day with level, distance, GPS age, and position, so silence means something is wrong. |

### Fixed behaviour

These values are built in and cannot be changed:

- GPS is stale (warning) after 30 seconds without a fresh fix and lost (critical) after 60 seconds.
- A GPS accuracy worse than 50 m is flagged as low accuracy.
- Early warnings (drag speed, apparent wind angle, wind shift) must last 30 seconds before they turn on.
- Drag: speed over ground above 1.2 kn.
- Apparent wind angle: more than 60° off the bow.
- Wind shift: true wind direction more than 45° from the direction at Anchor set (or the last re-baseline).
- The wind checks run only in Anchored mode and need at least 5 kn of wind; the wind-shaped sector also needs 5 kn. In **Follow wind** mode the sector follows the wind direction smoothed over 2 minutes.
- Marina mode uses a 15 m radius unless you set a radius override.
- The inner safe radius of a wind-shaped zone is always automatic.
- AIS vessels are shown within 500 m of the bow; a neighbour counts as dragging 15 m outside its estimated swing circle.
- Magnetic variation comes from the World Magnetic Model and is recalculated after the boat moves 10 km or once a day.

The integration exposes watch and alarm state, anchor coordinates, range and bearing, rode and scope, GPS age, and individual alarm and fault indicators. Automations can target a boat by device or entity with `anchor_alarm.drop_anchor`, `anchor_alarm.anchor_set`, `anchor_alarm.marina_mode`, `anchor_alarm.lift` (`confirm: true`), `anchor_alarm.set_anchor`, `anchor_alarm.rebaseline_wind`, `anchor_alarm.snooze_alarm`, and `anchor_alarm.test_notification`. Wind-shift and apparent-wind entities are created only when the matching wind sensors are configured.

Each alarm level change fires an `anchor_alarm_level_changed` event with these fields:

| Field | Meaning |
| --- | --- |
| `entry_id`, `device_id` | The boat's config entry and device. |
| `session_id` | The watch session. |
| `previous_level`, `level` | `off`, `ok`, `warning`, or `critical`. |
| `reasons` | Active reasons, most severe first, such as `position_critical`, `gps_lost`, or `position_warning`. |
| `mode` | `idle`, `dropped`, `anchored`, or `marina`. |
| `cause` | `evaluation`, `session_started`, or `session_ended`. |
| `timestamp` | UTC time of the change. |
| `low_accuracy`, `gps_status` | GPS accuracy flag and `ok`, `waiting`, `stale`, or `unavailable`. |

## AIS nearby vessels

On by default. Turn it off in the boat's **Configure** options, on the **AIS nearby vessels** page. Until some integration publishes AIS targets, nothing about AIS appears on the map or the generated dashboard, and no AIS warning can fire. Targets come from any integration that publishes one `device_tracker` per vessel with `vessel_role: ais_target`, an `mmsi`, and the time of the last position report in `last_seen`; [ha-nmea2000](https://github.com/tomer-w/ha-nmea2000) v2026.12.4 or later does this when its **AIS trackers** option is on. Nothing outside Home Assistant is used.

![Anchor Watch dashboard with AIS: your boat's green safe circle and track in the middle, four anchored neighbours (SIM ALPHA to SIM DELTA) with dashed swing circles and 12-hour track heatmaps, the Neighbours (AIS) card and the watch controls](docs/images/ais-dashboard.png)

[![Close-up of the anchor zone map: four AIS neighbours, each with its estimated swing circle and the arc it has swung along, around your boat's safe circle off the Bequia shoreline](docs/images/ais-map.png)](docs/images/ais-map.png)

These screenshots come from the [simulator](#simulator)'s **AIS: showcase** scenario (`ais_showcase`), so you can reproduce them with simulated boats.

- **Map.** The **Anchor zone map** shows the nearest vessels within 500 m (the nearest 20 by default, 5 to 50), with heading, a three-minute course line for moving boats, and names at close zoom. Vessels that are reporting come before ones that have gone quiet, so silent boats never push live ones off the map. Tap a vessel for its details. A vessel fades after 6 minutes without a report and disappears after 10. The default view also takes in up to three live vessels within 200 m; **All boats** fits every vessel on the map, and the **AIS** button hides or shows them. The bar under the map says how many are shown and, when the cap hides some, how many are in range; a chip in the map header shows how many vessels are in range, or **too close** and **dragging** while those warnings are on.
- **Dashboard.** With AIS on, the **Anchor Watch** view puts a taller, full-width map on top, with a **Neighbours (AIS)** card under it (nearest vessel, the two warnings and the notifications switch). On a phone it stacks under the map.
- **History.** While a watch is armed, the position of every vessel in range (up to 50, even beyond the ones shown) is kept once a minute for 12 hours, in memory only (under 2 MB). The map's **Track**, **Heatmap** and **Both** buttons apply to it as well: **Track** draws each boat's path, fading with age, and **Heatmap** shows where boats spent the most time, from blue to red. It starts empty after a Home Assistant restart and with each new watch.
- **Swing circles.** As soon as a vessel reports being at anchor or moored, or is moving slower than 0.5 kn, the map draws a guessed swing circle: its radius is your suggested rode (from the **Suggested rode** sensor; 30 m without one), placed ahead of its bow when it reports a heading, or centred on it when it doesn't. The guess is dotted. Over its first 15 minutes it blends smoothly into a circle fitted from the boat's own track, drawn dashed; tap the boat to see whether its circle is guessed, still refining, or fitted. It is tinted when it reaches your zone. These are estimates, for display only; the guess never triggers a warning.
- **Warm-up.** Drag detection compares a neighbour with where it lay 10 minutes earlier, so it needs about 25 minutes of history: it cannot flag a boat during roughly its first 25 minutes after the boat is first seen, after a Home Assistant restart, or after you start a new watch. **AIS vessel too close** works from the first minute.
- **Warnings (Anchored mode only).** **AIS vessel too close** turns on when a vessel stays within the proximity distance (default 30 m) of your bow for a minute. **AIS neighbour dragging** turns on when an anchored neighbour moves at least 15 m outside its estimated swing circle while closing on you. Each sends one ordinary notification (never critical) and a notification when all AIS warnings have ended. A boat that clears is not announced again for 15 minutes. **AIS notifications** mutes the messages without disabling the sensors. AIS warnings never change the anchor alarm level.
- **Sensor.** **Nearest AIS vessel** gives the distance from the bow to the closest vessel in range, as a whole number in your unit system; `target_count` is the number of vessels in range.
- **Own boat.** There is no MMSI to enter. The AIS source does not publish your own transmitter (ha-nmea2000 only creates trackers for vessels it receives), and Anchor Alarm also skips your GPS tracker, any `own_ship` tracker and a target whose MMSI matches your GPS tracker's `mmsi` attribute when it has one.

Each AIS warning start and end fires an `anchor_alarm_ais_warning` event with `entry_id`, `warning` (`ais_proximity` or `ais_neighbour_drag`), `active`, `target_entity_id`, `distance` and `distance_unit` (`m` or `ft`, following your unit system). `distance` is empty when the warning ended because the vessel was lost.

AIS integrations write many position updates. To keep your database small, exclude the AIS trackers from the [recorder](https://www.home-assistant.io/integrations/recorder/#configure-filter) (for example with an `entity_globs` pattern that matches their entity IDs). Anchor Alarm does not need their recorded history.

## Limitations

- **Failures can be silent.** If Home Assistant, its host, the network, the notification service, or the phone stops working, the watch cannot alert you. Use the daily heartbeat so that a missing message tells you something is wrong.
- **Keep an independent backup alarm**, such as a chartplotter or a standalone anchor-alarm app, and keep a proper watch in bad conditions.
- **Alarms are only as good as the GPS feed.** A slow or noisy tracker delays alarms or causes false ones. A confirmed position alarm clears only after two fresh fixes over at least five seconds, each at least 5 m (or the reported GPS accuracy, if larger) inside the boundary.
- **Rode is an estimate** from the drop and set positions and depth, not a measurement of chain paid out.
- **AIS shows only boats that transmit.** Many small boats have no AIS, or only a receiver, so an empty AIS map does not mean the anchorage is clear. Swing circles are estimates and the AIS warnings are advisory; they are not a collision-avoidance system.

## Simulator

Use a dedicated **Test Boat** to practice the drop/set workflow, check alerts, or see what a GPS outage looks like.

1. Download [`anchor_alarm_sim.zip`](https://github.com/tomer-w/ha-anchor-alarm/releases/latest/download/anchor_alarm_sim.zip) from the [latest release](https://github.com/tomer-w/ha-anchor-alarm/releases/latest) and extract it into your Home Assistant configuration directory. From a checkout, you can instead copy [`simulator/custom_components/anchor_alarm_sim`](simulator/custom_components/anchor_alarm_sim) into `config/custom_components`. Either way, the result is `config/custom_components/anchor_alarm_sim/manifest.json`.
2. Restart Home Assistant. Add **Smart Anchor Alarm Simulator** and choose a starting position. Add a separate Smart Anchor Alarm entry using the simulator's tracker and any desired simulated instruments.
3. Scenarios drive that boat automatically when it is the only one using the simulator's tracker. If several boats use it, choose one as the **Test watch** in the simulator's **Configure** options. Every scenario refuses to start without such a watch.
4. Hard-reload the browser (**Ctrl+Shift+R**, or **Cmd+Shift+R** on Mac), then open [**Settings → Dashboards**](https://my.home-assistant.io/redirect/lovelace_dashboards/) and add **Anchor Alarm Simulator** from the **Community dashboards** picker; its name and icon are filled in. Choose a scenario and speed (1×, 10×, or 60×), then press **Start scenario**.

Try calm swing, wind shift, slow or fast drag, GPS dropout, GPS noise and jumps, drop and set, or marina drift. With AIS turned on for the test boat, the AIS scenarios add synthetic vessels (MMSIs from 999000001, named **SIM ALPHA**, **SIM BRAVO** and so on): a quiet anchorage, a neighbour that drags toward you after 27 minutes, a boat passing 15 m away, targets that go silent, and a crowded anchorage with 200 targets. They run in real time, because AIS freshness follows the clock. Faster playback speeds up simulated motion, not the watch's confirmation or staleness timers. For manual testing, use the sliders, nudge buttons, GPS-off and heading-off switches, or the `anchor_alarm_sim.sim_set_position`, `anchor_alarm_sim.sim_move`, `anchor_alarm_sim.sim_set_sensor`, `anchor_alarm_sim.sim_run_scenario`, and `anchor_alarm_sim.sim_stop` actions.

The simulator remembers where it was. After a Home Assistant restart, a running scenario continues from where it stopped. It doesn't replay its drop and set, because the watch restores itself, and the AIS neighbours come back. The showcase scenario also refills its 12 hours of AIS history. When no scenario is running, the boat stays at its last simulated position and instrument values. Use **Back to origin** to return to the configured starting position.

![Simulator dashboard with the simulated boat's track, scenario controls, nudge buttons, and instrument sliders](docs/images/simulator-dashboard.png)

## Troubleshooting / reporting a bug

| Symptom | Check |
| --- | --- |
| Integration does not appear after a manual install | Check that `manifest.json` is directly inside the copied integration folder, then restart Home Assistant. |
| Drop or Set fails | Check the watch mode and confirm that the assigned tracker has a fresh fix with usable coordinates. If its entity ID changed, update the boat's configuration. |
| Wind-shaped zone displays as a circle | Follow wind needs fresh direction and wind speed of at least 5 kn. In Fixed bearing mode, set a bearing or use the drop-to-set bearing. Marina always uses a circle. |
| Phone stays silent | Run `anchor_alarm.test_notification` for the watch to check ordinary delivery. Check **Notification fault** and **Settings → Repairs** for missing targets. Confirm the phone allows Companion App notifications and critical alerts where supported. |
| GPS lost right after arming | The tracker reports too rarely. Make it report at least every 10–20 seconds. |
| Dashboard option is missing | Confirm the integration entry is loaded, then hard-reload the browser (**Ctrl+Shift+R**, or **Cmd+Shift+R** on Mac; in the Companion app, **Settings → Companion app → Debugging → Reset frontend cache**) and reopen the Community dashboards picker. A normal reload can keep the cached page without the dashboard. |

1. In Home Assistant, open **Settings > Devices & services > Integrations > Smart Anchor Alarm**. Choose **Enable debug logging** from the integration's menu, reproduce the issue, then choose **Disable debug logging** to download the log. To capture startup or restore, merge the following into `configuration.yaml` and restart Home Assistant with it enabled:

   ```yaml
   logger:
     logs:
       custom_components.anchor_alarm: debug
   ```

2. Choose **Download diagnostics** from the affected boat's entry menu. For a map issue, open the browser's developer console, enable **Debug** or **Verbose** messages, then reproduce the issue. Copy only the `[anchor_alarm]` lines; don't attach a network capture.
3. Attach the log and diagnostics to a [GitHub issue](https://github.com/tomer-w/ha-anchor-alarm/issues), along with your Home Assistant and integration versions, reproduction steps, the approximate time and time zone, and what you expected to happen.

The integration's traces include GPS age and accuracy, relative distances and angles, zone and alarm decisions, notification service outcomes, and persistence status. They omit exact positions, absolute bearings, notification target names, and tokens. A notify service accepting a call does not prove delivery to a device. Diagnostics include a short, redacted decision history from the current run; it resets on reload or restart. Review any files before sharing: logs from other integrations and browser/network captures can contain sensitive data.

## Languages

The integration, simulator, notifications, and dashboards are available in English, German, French, and Dutch. Notifications use the Home Assistant system language; the dashboards and map card follow each user's language. Other languages fall back to English.

To add a language, copy `translations/en.json` in both integrations and the `en` tables in `frontend/i18n.js` and the simulator's `frontend/anchor-alarm-sim.js`. Translate the values and keep every key and `{placeholder}` unchanged. Edit English text in `strings.json`, then copy it to `translations/en.json`. The tests check that every language has the same keys and placeholders as English.

## Development

See [product requirements](docs/requirements.md) and [implementation design](docs/design.md).

The [integration](docs/brand/anchor-alarm.svg) and [simulator](docs/brand/anchor-alarm-simulator.svg) SVG icon sources live in `docs/brand`. Only Home Assistant-supported PNG images belong in the integrations' `brand` directories.

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q tests
node --test tests/js/*.test.mjs
```
