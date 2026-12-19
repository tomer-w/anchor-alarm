<h1><img src="custom_components/anchor_alarm/brand/icon.png" alt="" width="48" height="48"> Smart Anchor Alarm for Home Assistant</h1>

**See where your boat is swinging, and get an alert when it strays.**

Smart Anchor Alarm turns a GPS tracker into an anchor watch. See your boat, anchor, and safe zone on a live map. Start with GPS alone, or add depth, wind, speed, and heading for more context. No Signal K server required.

> **Safety aid only.** Keep a proper anchor watch. Alerts depend on your GPS feed, Home Assistant, and your notification setup.

## What you get

- **A watch built around Drop and Set.** Mark where the anchor went down, then arm the watch after backing down.
- **Two zone shapes.** Use a circle, or a downwind sector with an inner safe circle. Let the sector follow the wind or lock it to a bearing.
- **More than a distance alarm.** Get position warnings, confirmed boundary alarms, GPS-loss alerts, and warnings for sustained drag or wind changes.
- **A dashboard without YAML.** See the live zone, boat heading when available, and the session track or heatmap. Try it ashore with the companion simulator.

## Quick start

**You need:** Home Assistant **2026.12 or newer** and a `device_tracker` with latitude and longitude.

<!-- ha-marketplace:exclude-start -->

### Install through Home Assistant Marketplace

1. [Open Smart Anchor Alarm in Home Assistant Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=tomer-w&repository=anchor-alarm&category=integration).
2. If prompted, add it as a custom repository. Select **Install** to start the integration setup.

### Manual installation (alternative)

1. Copy [`custom_components/anchor_alarm`](custom_components/anchor_alarm) into `custom_components` inside your Home Assistant configuration directory. The resulting path should be `config/custom_components/anchor_alarm/manifest.json`.
2. Restart Home Assistant.

For the companion integration, follow the [simulator installation steps](#simulator) to use the release ZIP or copy its folder.

<!-- ha-marketplace:exclude-end -->

### Configure your watch

1. If the setup form hasn't opened, go to **Settings → Devices & services → Add integration** and choose **Smart Anchor Alarm**.
2. Give the watch a name, such as **My boat**, and choose its GPS tracker. Add any optional instruments and notification targets. Create a separate entry for each boat; change inputs and thresholds later under **Configure**.
3. Add the [Anchor Watch dashboard](#dashboards) and run the **Test notification** action before relying on alerts.

## Run a watch

| Control | What it does |
| --- | --- |
| **Drop anchor** | Records the drop point and captures depth when available. The watch is not armed yet. |
| **Anchor set** | After backing down, estimates rode from the drop-to-set distance and depth when available, then arms the watch. This is a geometry estimate, not a measurement of chain paid out. |
| **Marina mode** | From Idle, arms a circle centered on the current GPS position without a drop-and-set sequence. |
| **Lift anchor** | Press twice within 10 seconds to disarm and return to Idle. |

## Dashboards

Open **Settings → Dashboards → Add dashboard → Community dashboards → Anchor Watch**. The generated dashboard gives each configured boat a view with watch controls, alerts, and the **Anchor zone map**. The map shows the effective zone and can switch between the track and heatmap and between map layers. The dashboard is not created automatically. Use **Take control** in the dashboard editor if you want to maintain your own layout.

| Wind-shaped sector | Circle zone |
| --- | --- |
| [![Anchor Watch showing a wind-shaped sector downwind of the anchor in a small cove](docs/images/anchor-watch-sector.png)](docs/images/anchor-watch-sector.png) | [![Anchor Watch showing a circular safe zone and the boat's swing track in the same cove](docs/images/anchor-watch-circle.png)](docs/images/anchor-watch-circle.png) |

On a phone, the map and watch status stack vertically:

<img src="docs/images/anchor-watch-mobile.png" alt="Mobile Anchor Watch dashboard with the wind-shaped sector above the watch status" width="360">

## Configuration reference

| Setting | What to know |
| --- | --- |
| GPS tracker | Required. Use a source with regular position updates. Accuracy worse than 50 m is flagged by default, not filtered out. GPS stale/lost thresholds default to 30/60 seconds. |
| Depth and bow geometry | Depth is optional. Bow roller height defaults to 1 m; the GPS-to-bow offset defaults to 0 m. A nonzero offset needs a usable heading. |
| Wind, speed, and heading | Optional inputs include wind speed, apparent wind angle, true wind direction, speed over ground (SOG), magnetic heading, and magnetic variation. A manual declination can supplement heading setup. |
| Rode and scope | With a depth sensor, **Suggested rode** uses `(depth + bow roller height) × target scope` (default 5:1). It uses fresh depth first, then captured drop depth during a session, then last known depth. It does not set the alarm radius. |
| Warning and critical margins | Defaults are 5 m and 15 m. In Anchored mode the normal warning boundary is rode plus the warning margin, and the outer alarm boundary is rode plus the critical margin. The critical margin must be larger. |
| Fixed radius | The radius override replaces the outer radius; Marina otherwise defaults to 15 m. The warning boundary is inset by the difference between the margins, capped so it stays at least halfway out. |
| Zone shape | Circle by default. For a wind-shaped zone, set the sector half-angle and inner radius, then choose **Follow wind** or **Fixed bearing**. The watch falls back to a circle when it cannot determine a usable direction for the selected mode. |
| Notifications | Configure one or more Home Assistant notify services. Warnings notify once per episode. Critical alerts repeat every two minutes by default (configurable; set to zero to disable). Companion App targets get platform-specific critical payloads. |

The integration exposes watch and alarm state, anchor coordinates, range and bearing, rode and scope, GPS age, and individual alarm and fault indicators. Automations can use `anchor_alarm_level_changed` or target a boat by device or entity with `anchor_alarm.drop_anchor`, `anchor_alarm.anchor_set`, `anchor_alarm.marina_mode`, `anchor_alarm.lift` (`confirm: true`), `anchor_alarm.set_anchor`, `anchor_alarm.rebaseline_wind`, and `anchor_alarm.test_notification`.

## Simulator

Use a dedicated **Test Boat** to practice the drop/set workflow, check alerts, or see what a GPS outage looks like.

1. Download `anchor_alarm_sim.zip` from [Releases](https://github.com/tomer-w/anchor-alarm/releases) and extract it into your Home Assistant configuration directory. From a checkout, you can instead copy [`simulator/custom_components/anchor_alarm_sim`](simulator/custom_components/anchor_alarm_sim) into `config/custom_components`. Either way, the result is `config/custom_components/anchor_alarm_sim/manifest.json`.
2. Restart Home Assistant. Add **Smart Anchor Alarm Simulator** and choose a starting position. Add a separate Smart Anchor Alarm entry using the simulator's tracker and any desired simulated instruments.
3. In the simulator's **Configure** options, choose that entry as the **Test watch**. Scenarios only control a bound watch that uses the simulator's tracker.
4. Add **Anchor Alarm Simulator** from the **Community dashboards** picker. Choose a scenario and speed (1×, 10×, or 60×), then press **Start scenario**.

Try calm swing, wind shift, slow or fast drag, GPS dropout, GPS noise and jumps, drop and set, or marina drift. Faster playback speeds up simulated motion, not the watch's confirmation or staleness timers. For manual testing, use the sliders, nudge buttons, GPS-off and heading-off switches, or the `anchor_alarm_sim.sim_set_position`, `anchor_alarm_sim.sim_move`, `anchor_alarm_sim.sim_set_sensor`, `anchor_alarm_sim.sim_run_scenario`, and `anchor_alarm_sim.sim_stop` actions.

![Simulator dashboard with the simulated boat's track, scenario controls, nudge buttons, and instrument sliders](docs/images/simulator-dashboard.png)

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Integration does not appear after a manual install | Check that `manifest.json` is directly inside the copied integration folder, then restart Home Assistant. |
| Drop or Set fails | Check the watch mode and confirm that the assigned tracker has a fresh fix with usable coordinates. If its entity ID changed, update the boat's configuration. |
| Wind-shaped zone displays as a circle | Follow wind needs fresh direction and wind speed at or above the configured minimum. In Fixed bearing mode, set a bearing or use the drop-to-set bearing. Marina always uses a circle. |
| Phone stays silent | Run `anchor_alarm.test_notification` for the watch to check ordinary delivery. Confirm the target exists and the phone allows Companion App notifications and critical alerts where supported. |
| Dashboard option is missing | Confirm the integration entry is loaded, then refresh the browser and reopen the Community dashboards picker. |

## Development

See [product requirements](docs/requirements.md) and [implementation design](docs/design.md).

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q tests
node --test tests/js/*.test.mjs
```
