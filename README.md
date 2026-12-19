# Smart Anchor Alarm for Home Assistant

A Home Assistant custom integration that watches your boat at anchor using any `device_tracker` as the GPS source, with optional depth, wind, speed and heading sensors. It needs nothing outside Home Assistant (no SignalK).

It provides:

- A state machine: Idle → Dropped → Anchored, plus Marina mode.
- A circle or wind-shaped zone. The wind-shaped zone is a sector toward downwind plus an inner safe circle. The sector can follow the wind or use a fixed bearing.
- Position warnings and alarms that need a confirmed fix before they fire.
- Drag detection from speed over ground.
- Wind-angle and wind-shift alerts.
- GPS-stale and GPS-lost alerts.
- Critical, repeating phone notifications.
- A dashboard with a live zone map, adding no YAML to your configuration.

A companion **simulator** integration lets you test everything from your couch.

Requires **Home Assistant 2026.12 or newer**.

Design and requirements: [`docs/requirements.md`](docs/requirements.md) and [`docs/design.md`](docs/design.md).

## Install

### Main integration (HACS)

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/tomer-w/anchor-alarm`, category **Integration**. HACS needs the repository to be public.
2. Install **Smart Anchor Alarm** and restart Home Assistant.
3. Settings → Devices & services → **Add integration** → *Smart Anchor Alarm*.
   - Pick the boat's GPS tracker.
   - Then add any optional instruments: depth, wind speed, apparent wind angle, true wind direction, SOG, magnetic heading and variation.
   - Also set the bow roller height, GPS-to-bow distance, and notification targets (`notify.mobile_app_*` gets critical alerts).
   - Add one entry per boat. Instruments and targets can be changed later under **Configure**.

Manual install: copy `custom_components/anchor_alarm` into your `config/custom_components/`.

### Dashboard (no YAML)

Settings → Dashboards → **Add dashboard** → *Community dashboards* → **Anchor Watch**.

The dashboard is generated live from your boats, so it updates itself when you add boats or change sensors. It contains:

- The **Anchor zone map** card: satellite or basemap view, the zone shape coloured by alarm level, the boat with a heading arrow, and the track or position heatmap.
- Status and controls: Drop / Set / Lift / Marina, radius, zone shape, sector direction, inner radius and fixed bearing.

To customise the dashboard, use *Take control* in its edit menu.

## Simulator (for testing away from the boat)

The simulator is a separate integration and is **not** installed by HACS.

1. Download `anchor_alarm_sim.zip` from the latest [release](https://github.com/tomer-w/anchor-alarm/releases).
2. Extract it into `config/` so you get `config/custom_components/anchor_alarm_sim/`, then restart. From a checkout, you can instead build the ZIP with `python scripts/build_sim_zip.py`.
3. Add integration → **Smart Anchor Alarm Simulator**. Choose a start position. This creates the following entities:
   - a GPS tracker (`device_tracker`);
   - depth, wind, AWA, SOG, heading and variation sensors;
   - controls: number sliders, nudge buttons, GPS-off and heading-off switches, and scenario and speed selects.
4. Add a **test boat** in Smart Anchor Alarm using the simulator tracker and sensors.
5. Simulator → **Configure** → select that boat as the *Test watch*. Scenarios can drop, set and lift only this bound watch, and only when it uses the simulator tracker.
6. Settings → Dashboards → Add dashboard → Community dashboards → **Anchor Alarm Simulator**.

### Playing scenarios

Pick a **Scenario** and a **Speed** (1×, 10× or 60×), then press **Start scenario**. The scenarios are:

| Scenario | What it exercises |
|---|---|
| Calm swing | Normal swinging inside the zone; no alarms |
| Wind shift swing | Wind veers; wind-shift alert and sector follows wind |
| Slow drag | Gradual drag → warning → confirmed position alarm |
| Fast drag | SOG drag + outside zone → combined critical |
| GPS dropout | Fixes stop → GPS stale → GPS lost critical |
| GPS noise / jumps | Low-accuracy fixes and single outliers are ignored |
| Drop & set | Full drop → back down → Anchor set flow |
| Marina drift | Marina mode circle alarm |

Acceleration speeds up boat motion only. Alarm confirmation and staleness timers always run in real time.

You can also drive the simulator by hand: move the sliders, use the nudge buttons, or call these services:

- `anchor_alarm_sim.sim_set_position`
- `sim_move`
- `sim_set_sensor`
- `sim_run_scenario`
- `sim_stop`

## Entities (per boat)

- **Sensors:**
  - Anchor watch (state)
  - Alarm level
  - Distance and bearing to anchor
  - Alarm radius
  - Rode length
  - Scope
  - Depth at drop
  - Suggested rode (only with a depth sensor): (depth + bow roller height) × target scope. Uses live depth, else the session's depth at drop, else the last known depth, and is reported in every mode so you can compare it with the actual rode. Attributes: `depth_used`, `depth_source` (`live`/`at_drop`/`last_known`), `target_scope`.
  - Speed over ground
  - Wind shift
  - GPS age
  - **Anchor location**: has latitude and longitude, so it works with the Map card.
- **Binary sensors:**
  - Position warning and position alarm
  - Dragging
  - Wind angle out of window
  - Wind shift
  - GPS stale
  - Watch fault
  - Notification fault
- **Buttons:**
  - Drop anchor
  - Anchor set
  - Lift anchor (press twice within 10 s)
  - Marina mode
  - Re-baseline wind
  - Reset sector bearing
- **Selects:** Zone shape (circle or sector), Sector direction (follow wind or fixed bearing).
- **Numbers:**
  - Alarm radius override
  - Warning margin
  - Critical margin
  - Target scope (only with a depth sensor; default 5, range 3–10)
  - Sector half-angle
  - Inner safe radius
  - Fixed sector bearing

## Services

All services target a boat by device or entity:

- `anchor_alarm.drop_anchor`
- `anchor_alarm.anchor_set`
- `anchor_alarm.marina_mode`
- `anchor_alarm.lift` (requires `confirm: true`)
- `anchor_alarm.set_anchor` (move the anchor to given coordinates)
- `anchor_alarm.rebaseline_wind`
- `anchor_alarm.test_notification`

The `anchor_alarm_level_changed` event fires on every alarm-level change, for use in automations.

## Notifications

- One notification per alarm episode for warnings.
- Critical alarms repeat until the condition clears (or the watch is lifted). The critical alarms are a confirmed position alarm, the combined drag-plus-outside alarm, and GPS lost.
- Mobile-app targets receive iOS critical-sound and Android alarm-stream payloads.
- **Test notification** verifies your setup.

## Limitations

- Safety aid only. Never rely on it as your sole anchor watch.
- Alarm quality depends on your GPS update rate and accuracy.
- The tracker is referenced by entity ID; renaming the tracker requires reconfiguring the boat.
- Zone distances come from the rode and two margins. The warning boundary is rode + **warning margin** (default 5 m). The alarm boundary is rode + **critical margin** (default 15 m), which must be larger than the warning margin. If you override the radius, the alarm boundary is the override and the warning boundary is the override minus (critical − warning). Marina mode works the same way, using the marina radius.

## Development

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q tests          # main + simulator (pythonpath includes ./simulator)
node --test tests/js/*.test.mjs    # frontend geometry/strategy tests
```

The CI workflow runs lint, tests, hassfest (for both integrations) and HACS validation. Publishing a release attaches `anchor_alarm_sim.zip`.