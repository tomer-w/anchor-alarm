# Smart Anchor Alarm — Home Assistant Integration

## Requirements Document (v1.1)

**Repository:** tomer-w/anchor-alarm
**Status:** Draft v1.1 — awaiting approval (v1.0 approved 2026-12-18)

### Changes since v1.0
- New **FR-3a: selectable safe-zone shape** — *Circle* or *Wind-shaped*, switchable from the dashboard at runtime.
- **FR-9 revised:** the dashboard map must draw the actual safe zone (circle or wind shape), anchor, boat, track **and a heatmap of the session's position samples**. HA's built-in Map card cannot draw these, so a small map card is bundled with the integration (replaces Q2 decision; still no manual install or YAML).
- Wind-shaped zone width (sector half-angle) adjustable from the dashboard.
- **FR-11 aligned with design decision:** dashboard is added via Settings → Dashboards → Add dashboard → Community → Anchor Watch (supported route, no YAML), not auto-created.

### Changes since v0.1
- Scope limited to signals related to the boat leaving the anchor zone; battery/solar/fridge monitoring removed (Q1).
- Added optional **true wind direction** input and a **wind-shift** early warning (FR-4).
- HA's built-in Map card is used; no custom card (Q2).
- Notifications: once per event; critical alarms repeat every N minutes while active (Q3).
- Simulator moved to a **separate companion integration** in the same repo, with an easy UI to play with it (Q6, FR-10).
- New **FR-11: dashboard auto-created during onboarding** — no YAML copy/paste.
- Q4, Q5, Q7 resolved with proposed defaults (see §7) — object if you disagree.

---

## 1. Purpose

Provide a reliable, HA-native anchor watch that detects a dragging anchor (and conditions that precede it) early, alerts the crew through distinguishable warning/critical levels, and never fails silently.

## 2. Scope & Principles

| # | Principle |
|---|-----------|
| P1 | **HA-only.** No dependency on SignalK, InfluxDB, TileServer or any service outside Home Assistant. All inputs are HA entities. |
| P2 | **Position source = a user-selected `device_tracker`** (must expose `latitude`/`longitude`; `gps_accuracy` used if present). |
| P3 | Other inputs (depth, wind speed, apparent wind angle, true wind direction, SOG, heading) are **optional** HA entities. The integration degrades gracefully when they are absent. |
| P4 | **Only signals related to the boat leaving the anchor zone** are monitored (position, motion, wind, GPS health). General boat systems (battery, solar, fridge…) are out of scope. |
| P5 | **Correct geometry over assumed ratios** — rode/scope derived from measured distances and depth. |
| P6 | **Fail loudly.** Loss of position, restarts, and broken notification paths must be visible. |
| P7 | **Testable without a boat** — a separate simulator integration provides a fake GPS tracker and sensors that can be driven interactively or by scripted scenarios. |
| P8 | Distributable via HACS; configured entirely through the UI; **dashboard created automatically** — no YAML editing required. |

### Out of scope (v1)
- Custom chart/map card with nautical tiles, alarm-circle drawing or AIS targets (HA's built-in Map card is used).
- High-resolution track storage outside HA's recorder.
- Pushing pages to chartplotters (Navico MFD).
- Monitoring of non-movement boat systems (battery, solar, refrigeration, bilge…).
- Exclusion-zone polygons (candidate for v2).

---

## 3. Actors & Inputs

### 3.1 Configuration (config flow / options flow)
| Setting | Required | Default | Notes |
|---|---|---|---|
| Position `device_tracker` | ✅ | — | GPS source |
| Depth sensor | ❌ | — | Meters or feet (unit taken from entity) |
| Apparent wind angle sensor | ❌ | — | Degrees, ±180 or 0–360 |
| Wind speed sensor | ❌ | — | Knots / m/s |
| True wind direction sensor | ❌ | — | Degrees 0–360 (compass) |
| Speed-over-ground sensor | ❌ | derived | If absent, SOG is computed from successive tracker fixes |
| Heading sensor | ❌ | — | For display/attributes only in v1 |
| Bow-roller height above water | ❌ | 1.0 m | Added to depth for rode geometry |
| GPS-to-bow offset | ❌ | 0 m | Distance from GPS antenna to bow roller |
| Warning margin | ❌ | 5 m | Warning boundary = rode + this margin |
| Critical margin | ❌ | 15 m | Alarm (critical) boundary = rode + this margin; must be > warning margin |
| SOG warning threshold | ❌ | 1.2 kn | |
| AWA warning window | ❌ | ±60° | Around bow (0°) |
| Wind-shift threshold | ❌ | 45° | Change of true wind direction vs. reference |
| Minimum wind speed for wind checks | ❌ | 5 kn | Below this, AWA / wind-shift checks are ignored |
| Sustain time for SOG/AWA/wind-shift warnings | ❌ | 30 s | |
| GPS accuracy limit | ❌ | 50 m | Fixes worse than this are still used but flagged `low_accuracy` |
| GPS stale warning / critical | ❌ | 30 s / 60 s | |
| Critical re-notify interval | ❌ | 2 min | 0 = notify once only |
| Notify targets | ❌ | — | List of `notify.*` services |
| Daily heartbeat time | ❌ | off | |
| Zone shape | ❌ | Circle | Circle / Wind-shaped (FR-3a); also changeable from the dashboard |
| Wind-shaped sector half-angle | ❌ | 60° | Either side of the downwind line |
| Wind smoothing window | ❌ | 2 min | Averaging of true wind direction used to orient the sector |
| Inner safe circle (wind-shaped) | ❌ | 1.5 × (depth + roller height) | Always-safe circle around the anchor |
| Marina radius | ❌ | 15 m | |
| Create dashboard | ❌ | on | See FR-11 |

## 4. Functional Requirements

### FR-1 Watch modes (state machine)
The integration exposes a mode: `idle` → `dropped` → `anchored`, plus `marina`.
- **Drop Anchor** (from `idle`): record anchor position (tracker position + bow offset) and depth (if available, else manual/last known).
- **Anchor Set** (from `dropped`): compute rode and alarm radius (FR-2), capture wind-direction reference, and start watching.
- **Lift Anchor** (from `dropped`/`anchored`/`marina`): ends the session → `idle`. Requires confirmation (FR-8).
- **Marina Mode** (from `idle`): records current position, uses the marina radius, no rode geometry, AWA and wind-shift checks disabled.
- **Manual set:** a service to set anchor position (lat/lon, or bearing + distance from the boat) and/or radius explicitly.
- Session state (mode, anchor position, depth at drop, rode, radius, wind reference, timestamps) **persists across HA restarts** and resumes watching automatically.

### FR-2 Geometry
- Horizontal distance `h` = distance from anchor drop point to bow position at Anchor Set.
- Vertical distance `v` = depth at drop + bow-roller height.
- Rode length `r = √(h² + v²)`; scope = `r / v`.
- Zone distances derive only from rode `r` and two margins: warning boundary = `r + warning margin` (default 5 m), alarm (critical) boundary = `r + critical margin` (default 15 m); critical margin must exceed warning margin. If the alarm radius is overridden, warning boundary = override − (critical margin − warning margin).
- Without depth: `r = h` and scope is unknown.
- Suggested rode length = (depth + roller height) × target scope, in every mode, using live depth, else depth at drop, else last known depth — exposed as a sensor (with `depth_used`, `depth_source`, `target_scope` attributes) only when a depth sensor is configured; target scope (default 5:1, 3–10) is adjustable from the dashboard.
- Depth captured at drop is reused for the session; instruments may be switched off afterwards.
- Distances use haversine on WGS-84 (pure Python, no deps).

### FR-3 Position alarm
- Continuously compute distance from anchor to bow position.
- **Warning** when distance > rode + warning margin — the boat is beyond its chain reach, likely starting to drag.
- **Critical** when distance > radius.
- **All fixes are used, including low-accuracy ones** — acting on an imprecise position is safer than ignoring it. Fixes with `gps_accuracy` worse than the configured limit set a `low_accuracy` flag (attribute + mentioned in notifications) and count as "GPS alive" for staleness.
- To avoid a single GPS jump causing a false critical, the position critical requires the boat to be outside the radius for a short confirmation window (default 2 consecutive fixes or 5 s, whichever is first).

### FR-3a Safe-zone shape (selectable)
The user chooses the zone shape in options and can switch it **at any time from the dashboard** (select entity); the change takes effect immediately and is persisted.
- **Circle** (default): centre = anchor, radius = alarm radius (FR-2). Shape is independent of wind; wind is covered by the FR-4 early warnings.
- **Wind-shaped**: a downwind sector with its apex at the anchor —
  - Orientation — selectable **direction mode** (dashboard select):
    - **Follow wind** (default when a true wind sensor exists): centred on the downwind direction (true wind direction + 180°), using the **smoothed** true wind direction (configurable window, default 2 min), so the zone slowly follows the wind and the boat as it swings.
    - **Fixed bearing**: the sector points along a user-set bearing from the anchor (default = bearing from anchor to boat at Anchor Set; adjustable from the dashboard). Useful to keep the zone away from a shore or other boats, as in the reference sample below. Used automatically when no wind sensor exists.
  - Sector half-angle: configurable (default ±60°); outer radius = alarm radius. **Width is adjustable at runtime from the dashboard** (number slider, e.g. ±20°…±180°, where ±180° equals a circle) and persisted.
  - Plus an **inner safe circle** around the anchor (default 1.5 × (depth + roller height), **adjustable from the dashboard**, up to the outer radius) so the boat near its anchor never alarms regardless of direction.
  - Reference look (user-provided sample, Anchor Lite app): a filled pie-slice sector from the anchor out to the alarm radius, merged with a smaller full circle around the anchor; boat shown as a dot with heading arrow.
  - Warning band: between the warning and critical boundaries along the sector edges and arc.
  - **Fallback to Circle** automatically (with an attribute/notification saying so) when no true wind direction sensor is configured, the sensor is unavailable/stale, or wind speed is below the minimum wind speed — in light/variable wind the boat's position is not wind-driven.
  - A sudden large wind shift rotates the sector gradually (smoothing) and also raises the FR-4 wind-shift warning, so the crew is told why the boat is swinging.
- Position warning/critical (FR-3) and the confirmation window apply to whichever shape is active.
- The active shape, its parameters and its geometry (e.g. polygon points) are exposed as entity attributes for the map card and user automations.

### FR-4 Early warnings (precursors to leaving the zone)
- **SOG / drag**: warning when SOG > threshold sustained ≥ sustain time.
- **AWA**: warning when |AWA| outside window sustained ≥ sustain time, only when wind speed ≥ minimum (boat not lying head-to-wind ⇒ possible drag).
- **Wind shift**: warning when true wind direction differs from the reference captured at Anchor Set by more than the threshold, sustained ≥ sustain time and wind ≥ minimum. Reference can be re-baselined via a button/service once the user is satisfied the anchor has reset.
- **Combined**: SOG warning **and** (AWA or wind-shift) warning simultaneously ⇒ **critical**.
- Each check is disabled when its sensors are absent; marina mode uses SOG only.

### FR-5 GPS staleness
- Warning after N s without a new fix, critical after M s; auto-clears ("all clear") when fixes resume.
- A tracker that becomes `unavailable`/`unknown` is treated as stale.

### FR-6 Alert levels & entities
Exposed entities (one device per config entry / boat):
- `sensor.<boat>_anchor_watch_state` (idle/dropped/anchored/marina)
- `sensor.<boat>_alarm_level` (ok / warning / critical) with attribute listing active reasons
- Binary sensors: position warning, position alarm, drag (SOG), AWA out of window, wind shift, GPS stale
- Sensors: distance to anchor, bearing to anchor, alarm radius, rode length, scope, depth at drop, suggested rode, SOG (measured or derived), wind-shift delta, GPS age
- Buttons: Drop Anchor, Anchor Set, Lift Anchor, Marina Mode, Re-baseline wind
- Numbers: alarm radius override, warning margin, critical margin (runtime-adjustable)
- A location entity for the anchor point (shown on HA's Map card, with radius attribute).
- HA event `anchor_alarm_level_changed` fired on every alarm-level transition, for user automations (sirens, lights…).

### FR-7 Notifications
- Optional list of `notify` targets.
- **Once per event** on: warning raised, critical raised, all-clear, GPS stale/recovered, wind shift, anchor set (summary "Anchor Watch Active — radius X, rode Y, scope Z:1"), anchor lifted, marina mode on/off, HA restart while a session is active.
- **Critical alarms repeat** every *critical re-notify interval* (default 2 min) while the critical condition persists; repetition stops when the condition clears or the session ends.
- Critical notifications use the mobile-app "critical" payload (bypass DND) where supported.
- Sirens/lights are left to user automations driven by the entities/event above.

### FR-8 Safety UX
- Lift Anchor requires confirmation: the button arms on first press and confirms on a second press within 10 s; the `anchor_alarm.lift` service requires `confirm: true`.
- Daily heartbeat notification at a configured time while a session is active: position, distance, radius, GPS age, alarm level.

### FR-9 Visualization
- The dashboard map **draws the actual safe zone** — circle or wind-shaped sector (incl. inner circle and warning band) — plus the anchor, the boat (bow position), the boat's recent track and the wind direction.
- Zone fill/outline colour reflects the alarm level (ok / warning / critical) and updates live when the shape, radius or wind changes.
- HA's built-in Map card cannot draw arbitrary shapes, so the integration **bundles its own map card** (served by the integration itself; no separate HACS frontend install, no YAML). Map tiles use the same source as HA's map; the card still shows zone/boat/anchor geometry without tiles when offline.
- Key values (distance, radius, rode, scope, alarm level, GPS age) shown alongside the map.
- **Position heatmap:** the map overlays a heatmap of the boat's position samples for the current session (since Anchor Set / Marina mode), so the crew can see whether the boat stays mostly in the same place or is creeping. Samples are kept by the integration (persisted across restarts, bounded size, e.g. one sample per 10 s, cleared on Lift); a toggle on the card switches heatmap / track / both.

### FR-10 Simulator (separate companion integration)
Shipped in the same repo as a **separate integration** (`anchor_alarm_sim`), installed/enabled only when wanted; the main integration has no dependency on it.
- Creates a **simulated `device_tracker`** plus simulated depth, wind speed, AWA, true wind direction and SOG sensors, selectable as inputs in the main integration's config flow.
- **Easy interactive play (no YAML / Developer Tools needed):**
  - Its own auto-created dashboard (or a view in the anchor dashboard) with: map, scenario **select** + Start/Stop buttons, time-acceleration **select** (1×/10×/60×), **nudge buttons** (move boat N/S/E/W by X m), **number sliders** for depth, wind speed, wind direction, AWA, GPS accuracy, and a "GPS off" switch.
  - Start point = current HA home location or a set lat/lon.
- Services for scripting: `sim_set_position`, `sim_move` (bearing, distance), `sim_set_sensor`, `sim_run_scenario` (name, speed), `sim_stop`.
- Built-in scenarios:
  1. **Calm swing** — swings within the circle with GPS noise; no alarms.
  2. **Wind shift swing** — 180° wind shift, boat swings to opposite side; transient wind-shift/AWA warnings only, no critical.
  3. **Slow drag** — drags at ~0.5–1 kn; warning then critical.
  4. **Fast drag** — SOG + AWA out ⇒ critical.
  5. **GPS dropout** — fixes stop 90 s then resume (stale warning → critical → all clear).
  6. **GPS noise/jumps** — outliers with poor accuracy; no false critical.
  7. **Drop & set** — scripted drop, back-down 30 m, set; validates rode/scope.
  8. **Marina drift** — boat leaves slip.
- The same scenario engine is reused by the automated test suite.

### FR-11 Dashboard at onboarding
> **v1.1 note:** per design decision, the dashboard is added by the user via **Settings → Dashboards → Add dashboard → Community → Anchor Watch** (supported HA route, a few clicks, no YAML); the config flow ends with these instructions. The dashboard regenerates itself from the configured entities. Bullets below about automatic creation/removal are superseded. It includes the zone-shape selector (FR-3a) and the zone map (FR-9).

- When the config entry is created (option "Create dashboard", default on), the integration **automatically creates an "Anchor Watch" dashboard** in the HA sidebar, pre-wired to that entry's entities: map (boat + anchor), mode/alarm-level status, distance/radius/rode/scope, early-warning indicators, GPS age, and the action buttons.
- A "Recreate dashboard" button/service regenerates it (e.g. after options change); user edits to the dashboard are otherwise preserved.
- Removing the config entry offers to remove the dashboard.
- Multiple boats ⇒ one view per boat (or one dashboard per boat).
- If HA prevents programmatic dashboard creation, fallback: the integration still exposes the generated dashboard config for one-click import — never manual YAML copy/paste. (Mechanism decided in the design doc.)

## 5. Non-Functional Requirements
| # | Requirement |
|---|---|
| NFR-1 | Python, modern HA patterns (config entries, event-driven state tracking, entity translations). Min HA **2026.12** (and the Python version it requires); no backward-compat code for older releases. |
| NFR-2 | Event-driven: re-evaluate on every tracker/sensor state change, plus a 1 s timer for staleness/sustain timers. |
| NFR-3 | No external Python dependencies (pure-math geo). |
| NFR-4 | Unit tests (pytest + `pytest-homeassistant-custom-component`) for geometry, state machine, alarm logic, notifications, persistence, dashboard generation, and each simulator scenario. |
| NFR-5 | HACS-compatible layout, `hacs.json`, `manifest.json`, CI (lint + tests). |
| NFR-6 | Multiple config entries supported (e.g. two boats). |
| NFR-7 | All user-facing strings translatable (en provided). |
| NFR-8 | Diagnostic logging; diagnostics download with optional position redaction. |

## 6. Acceptance Criteria
1. With only a `device_tracker` configured, the user can drop/set, see the radius, and receive warning/critical alarms when the simulator drags the boat.
2. With simulated depth, rode/scope match hand-calculated values within 1%.
3. GPS dropout produces warning at 30 s, critical at 60 s, all-clear on resume.
4. Calm-swing and GPS-noise scenarios produce **zero** critical alarms.
5. Session survives HA restart and a restart notification is sent.
6. Anchor-set notification contains radius, rode and scope.
7. Critical alarm notifies immediately, repeats every interval while active, and stops on clear.
8. A 60° true-wind shift sustained 30 s raises a wind-shift warning.
9. After adding the integration, an "Anchor Watch" dashboard appears in the sidebar with no YAML editing.
10. A user can install the simulator, select its tracker, and run every scenario from the dashboard UI alone.
11. Switching zone shape from the dashboard takes effect immediately; the map redraws the new shape and alarms follow it.
12. In wind-shaped mode, the simulator's "wind shift swing" scenario produces no critical alarm, while "slow drag" downwind raises critical at the sector arc; with wind below the minimum, the zone falls back to a circle.

## 7. Decisions
| # | Decision |
|---|---|
| Q1 | Monitor only movement-related signals; wind direction added; no battery/solar/fridge. ✅ user |
| Q2 | ~~HA built-in Map card~~ → bundled map card that draws the actual zone shape (v1.1). ✅ user |
| Q8 | Zone shape selectable (Circle / Wind-shaped) from the dashboard; map draws it. ✅ user |
| Q3 | Notify once per event; critical repeats every N min while active. ✅ user |
| Q4 | Low-accuracy fixes are **used** (flagged, never ignored); short confirmation window guards against single jumps. ✅ user |
| Q5 | Both: two-press button and service with `confirm: true`. ✅ user |
| Q6 | Separate companion simulator integration in the same repo, with interactive dashboard controls. ✅ user |
| Q7 | Min HA 2026.12. ✅ user |
