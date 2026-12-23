# Smart Anchor Alarm: AIS nearby vessels (design)

Status: **draft for approval**. It covers Phases 1–3 of the approved AIS requirements. Phase 4 (CPA/TCPA for vessels underway) is out of scope. Phase 0 is separate work in ha-nmea2000, which will publish AIS targets as `device_tracker`s. Read this next to the [implementation design](design.md).

## Goals and limits

- **What it is:** an anchor-watch awareness layer. It shows nearby AIS targets on the existing map card, estimates the swing circles of anchored neighbours, and gives a **warning-level** notification when a neighbour comes too close or drags toward us.
- **What it is not:**
  - not a chartplotter: no charts, routing, target tables, guard zones or CPA/TCPA;
  - not a collision-avoidance aid, because boats without AIS are invisible to it;
  - it never changes the anchor alarm's level, reasons, critical episodes or repeats.
- **Sources:** it depends only on Home Assistant entities. Any integration can provide targets by following the contract below; there is no SignalK or cloud.
- **On by default:** `ais_enabled` defaults to on, and an entry without the option (from before AIS) counts as on; an explicitly saved value, on or off, is kept. Upgrade step (config entry 1.3 → 1.4): setup in 2026.12.4 and 2026.12.5 saved `ais_enabled: False` from the then defaults, so the migration sets it on once for every older entry; an off saved after that is kept, as the entry is no longer migrated. Downgrading to 2026.12.5 still loads the 1.4 entry (same major version) with AIS as saved. With no AIS trackers in Home Assistant nothing changes for the user: the map payload reports `ais_sources: 0` and the card shows no AIS chip, buttons or text; the dashboard strategy keeps the normal layout (it needs a `vessel_role: ais_target` tracker in the states); the AIS sensor stays unknown and the warnings off, with no repair issues. The four AIS entities do exist on every boat.

## Resolved decisions

| Question | Decision | Why |
|---|---|---|
| Display range | **500 m** by default; option range 100–5,000 m | Anchorage neighbours sit within 50–300 m. 500 m also shows boats arriving, without turning a harbour into clutter |
| Shown and tracked boats | Map and payload: the **20** nearest (option 5–50), **live boats ranked before stale ones**. History, swing estimates and warnings: every boat in range, up to a fixed **50** | Boats beyond the nearest 20 rarely matter on the map, but a dragging neighbour outside them still needs its history; silent boats must never push live ones out (end-to-end test S4) |
| AIS history | **12 h** per tracked boat while a watch is armed, at most one sample per 60 s; **in memory only**, so it starts empty after a Home Assistant restart; cleared when the session ends | Overnight review: see how each neighbour swung, or whether it moved. Same 12 h window as our own track. Persisting it would be overkill for now |
| AIS heatmap and track | Yes. The existing Heatmap / Track / Both buttons apply to AIS boats too, in a distinct colour | One consistent control; no new UI concepts |
| Fade and hide | Faded from **6 min** since `last_seen`; hidden from **10 min**, or as soon as the tracker is `unavailable` (both fixed) | The approved retention policy. Anchor Alarm hides at 10 min too, so a source that never marks targets unavailable still behaves |
| Nearest-distance sensor | **Ships in Phase 1** | Cheap, and users can build automations before Phase 3 exists |
| Swing-circle estimate | Shown at once as a **guess** from our suggested rode, then blended into a circle **fitted** from the boat's track over 15 min (see Phase 2) | Gives a useful picture immediately and improves with real data; always labelled as an estimate |
| Proximity threshold | **30 m** default (option 10–200 m), bow to target antenna | Larger than GPS error plus a typical antenna offset; small enough to mean "too close" |
| Proximity confirm and clear | Condition holds **60 s** on fresh data to raise; distance stays above **threshold + 10 m for 60 s** to clear | Mirrors the existing confirm and clear hysteresis; Class A and B position reports at anchor are minutes apart, so time-based confirmation is fairer than counting reports |
| Drag margin | **15 m** beyond the neighbour's estimated swing circle, **and** its range to us has shrunk **≥ 10 m over 5 min**, confirmed on **2 consecutive reports** | Both conditions together cut false alarms from a poor estimate |
| Notification level | **Warning only.** Never critical, never the critical sound payload, no repeats, separate from the anchor level | User requirement; the anchor alarm keeps its meaning |
| When Phase 3 runs | Only in **Anchored** mode | Marina neighbours are always within 30 m; Dropped is a transient state |

## Target contract and adapter

All attribute parsing lives in **one adapter**, `ais_adapter.py`. It turns a `State` into an immutable `AisTarget`, or returns `None`. When ha-nmea2000 finalises its names and units, only this file and its tests change.

The contract the adapter accepts follows the ha-nmea2000 AIS trackers (one `device_tracker` per integration entry and MMSI, opt-in through its `ais_trackers` option). Unknown attributes are omitted, not null. All parsing is in `ais_adapter.py`; the earlier draft names are still accepted as fallbacks, so other integrations can feed it too.

| Field | Source attribute | Required | Parsing |
|---|---|---|---|
| discovery | `vessel_role == "ais_target"` | yes | anything else is ignored |
| position | `latitude`, `longitude` | yes | both finite; cleared coordinates (disconnect, unavailable) mean the target is skipped |
| id | `mmsi` | yes | string of 9 digits; also accepts an int |
| last report | `last_seen` | yes | ISO UTC time of the last valid position, the only freshness source. Static-data writes never renew it. A tracker without a valid `last_seen` is ignored (freshness unknown): state writes are never used as report times |
| motion | `speed` (m/s), `course` (°), `heading` (° true) | no | heading or course of 511 or more, or missing, means unknown. Draft fallbacks: `sog` (kn), `cog` |
| identity | `vessel_name`, `callsign`, `ship_type`, `ais_class` | no | strings, trimmed and capped at 32 characters. Draft fallback: `name` |
| status | `navigation_status_code` | no | integer AIS code: 1 = at anchor, 5 = moored. Draft fallback: `nav_status` |
| size | `length`, `beam` (m) | no | positive |

`AisTarget` holds `entity_id, mmsi, lat, lon, last_seen, sog, cog, heading, name, ship_type, ais_class, nav_status, length, beam`.

**Own-ship picker.** The setup and reconfigure forms leave `ais_target` trackers out of the GPS tracker list (a busy harbour can have hundreds) and pre-select the tracker that declares `vessel_role: own_ship` when there is exactly one.

**Own-ship exclusion.** Never treat as a target:
- the watch's own tracker;
- any tracker with `vessel_role: own_ship`;
- any target whose MMSI equals the `mmsi` attribute of the watch's own tracker, when it has one.

There is no own-MMSI option: the source contract publishes only received vessels, never our own transmitter (ha-nmea2000 creates trackers only for real A/B receptions). An `ais_own_mmsi` value stored by a pre-release build is dropped when the entry is set up. There is deliberately no position heuristic, because it could hide a real boat that is very close, such as one rafted alongside.

## Architecture

```mermaid
flowchart LR
  SRC[device_tracker<br>vessel_role ais_target] --> AD[ais_adapter.py]
  AD --> IDX[AisIndex<br>ais.py, pure]
  IDX --> FLT[range filter + cap]
  FLT --> WS[map_positions WS]
  WS --> CARD[map card canvas]
  IDX --> EST[swing estimator P2]
  EST --> PROX[AIS warning evaluator P3]
  FLT --> NEAR[nearest distance sensor]
  PROX --> BS[AIS binary sensors]
  PROX --> NOTIF[notifier, warning only]
```

- **`ais.py` (pure, no HA imports, like `engine.py`):**
  - `AisIndex`: latest `AisTarget` per entity; `AisHistory`: the bounded in-memory history of tracked boats (Phase 1 heatmap and track, Phase 2 estimates);
  - range filtering and age classification;
  - the swing estimator;
  - `AisWarningEvaluator`, with explicit `now` for deterministic tests.
- **`ais_watch.py` (HA glue, owned by `BoatRuntime` only when AIS is enabled):**
  - On setup, scans `hass.states.async_all("device_tracker")`.
  - Subscribes with `async_track_state_change_filtered` on the `device_tracker` domain. Each event costs one attribute lookup; non-AIS trackers return at once.
  - Removed or `unavailable` trackers leave the index.
  - Evaluates the AIS warnings on a 5 s timer, never on the main 1 s anchor evaluation path, and never re-runs the anchor engine.
- **Enabling AIS** joins the input signature, so switching it reloads the entry and creates or removes the AIS entities. The other AIS options apply live through `apply_settings()`.

### Options (new `ais` step after `zone`)

| Key | Default | Notes |
|---|---|---|
| `ais_enabled` | on (missing = on) | The step shows how many `ais_target` trackers are currently found |
| `ais_range` | 500 m | 100–5,000 |
| `ais_max_targets` | 20 | 5–50; nearest boats shown, tracked and kept in history |
| `ais_proximity_distance` | 30 m | 10–200; Phase 3 |
| `ais_drag_margin` | 15 m | 5–100; Phase 3 |

These are setup-time choices, so they live in the options flow rather than as number entities. The new number entities stay limited to live watch controls.

## Phase 1: map display and nearest-distance sensor

**Backend.** `map_positions` gains two optional request fields and these response fields:

- `ais_rev` (request) is the index revision the card last saw. When it hasn't changed, the response omits `ais`, so an idle anchorage costs almost nothing per poll.
- `ais`, when AIS is enabled and the revision changed: a list of live targets nearest first, then stale ones nearest first, capped to `ais_max_targets` (20), of
  `{id, lat, lon, hdg, cog, sog, age, name, len, nav, dist, brg}`
  - `id` is the entity ID; the MMSI is shown in the tap popup only;
  - numbers are rounded: position to 6 decimals, angles to whole degrees, `sog` to 0.1;
  - `age` is seconds since `last_seen`.
- `ais_status`: `disabled`, `none` (no targets found), `ok`, or `stale` (all shown targets are faded).
- `ais_in_range` (every target in range, not only the shown ones) and `ais_warnings` (active count per warning), for the header chip.
- **Permission:** each target is included only if the user can read its tracker entity, using the same `check_entity` check the endpoint already applies to the own tracker.
- **Distances** are measured from the bow position (from the tracker when the bow is unknown), with the existing `geometry` helpers.

**Card** (`map-card.js` plus a new pure `frontend/ais.js` for testable helpers):

- **Single canvas.** Targets are drawn on the existing overlay canvas, in the existing `requestAnimationFrame` pass, after the track and before our own boat. No Leaflet markers and no DOM nodes per target.
- **Icon:**
  - with a heading: a hull shape rotated to it, scaled to `length` when known (with a minimum on-screen size);
  - otherwise: a circle, with a COG tick when `sog > 0.5`;
  - colour by state: anchored or moored grey-blue, moving teal, faded at 40% opacity.
- **Vector:** for `sog > 0.5`, a line for the next 3 minutes of travel.
- **Labels:** drawn only at zoom ≥ 17, at most 30 (nearest first), and always for the selected target. The text is the name, or "AIS" plus the last 3 MMSI digits.
- **Tap:** a Leaflet `click` on the map selects the nearest target within 16 px. The popup content is built with `textContent`: name, MMSI, distance, bearing, SOG, nav status and age.
- **Control bar:**
  - an **AIS** toggle button, remembered per browser in `localStorage`, shown only when the backend reports AIS enabled;
  - an **All boats** button that fits the zone and every AIS boat on the map;
  - info text: "AIS: n shown", or "AIS: n shown / m in range" when the display cap hides some, or "No AIS targets".
- **Header chip** next to the level badge: "AIS: dragging" or "AIS: n close" (warning colour) while a warning is on, else "AIS: n in range".
- **Fit extent:** fits (default and **All boats**) take in each boat's hull (at least 8 m around it) and its whole swing circle, with pixel padding for the labels drawn up and to the right of each boat. The label room is capped at 30% of the width and 20% of the height, so a phone keeps most of its map.
- **Labels** are drawn after every hull, vector and circle, with a white halo, so no stroke crosses the text.
- **Default fit:** the zone plus up to 3 live boats within 200 m, so close neighbours are on screen without zooming out. The fit is redone once when AIS data first arrives, unless the user has moved the map.
- **Card config:** `show_ais` (default true) and `map_height` (px, 200–1200).
- **Dashboard strategy** (only when the boat's AIS entities exist): the view becomes a **sections** view with `max_columns: 2`. The map sits alone in a section spanning both columns (`grid_options: {columns: full, rows: auto}`, `map_height: 520`); below it, one section holds the live watch cards, starting with a **Neighbours (AIS)** entities card (nearest vessel, both warnings, the notifications switch), and another the controls. A masonry view picks its column count from the screen width, which left the map about 435 px wide on a 1600 px screen. On a phone the sections stack: map, Neighbours, the rest.
- **Map height:** the map element is `flex: 1 0 auto`, so `map_height` sets its real height and it still grows to fill a fixed-height grid cell.
- **Wind compass:** small, in the bottom-left corner, and drawn under the boats so it never hides an AIS label.
- **Disclaimer:** the help text and README say vessels without AIS are not shown.

### AIS history, heatmap and track

**Who gets history:**
- Every boat in range is tracked, up to 50 (live first, then nearest), whatever the display cap.
- A boat that drifts out of range, or loses signal, **keeps its history** for the session, so the overnight picture stays complete.
- When 50 boats have history and a new boat qualifies, the boat not currently tracked and unseen for longest is evicted, history and all.

**Sampling:**
- Recorded only while the watch is armed (Dropped, Anchored or Marina), like our own samples.
- At most one sample per boat per 60 s, and only on a new report (`last_seen` advanced).
- Each sample is `[seq, t, mmsi, lat, lon]`.
- Bounded to 12 h and 720 samples per boat, so at most 36,000 rows. Real anchored traffic reports about every 3 min, which is roughly 240 samples per boat per night.

**Storage:**
- In memory only, in a bounded `AisHistory` (in `ais.py`), scoped to the session. Each tracked boat keeps a compact ring buffer (`array('d')` of `seq, t, lat, lon, heading, sog`, 48 B per row), not Python tuples (about 190 B per row). The worst case of 36,000 rows is about 1.7 MB per watch.
- Never written to a `Store`. A restart or reload starts with empty AIS history while our own track is restored; the card simply shows less AIS history.
- **Drag warm-up (accepted).** The drag check uses an estimate from history ending 10 min ago that needs a 15 min span, so a neighbour can only be flagged about 25 min after it is first seen, after a restart, or after a new watch starts. The user chose to keep history in memory and document this rather than persist it.
- Cleared when the session ends. Diagnostics report row and boat counts only, never MMSIs, names or positions.

**WS:**
- `map_positions` takes `ais_since_seq` and returns `ais_samples` (rows since then), `ais_oldest_seq` and `ais_replace`. The card keeps them incrementally, exactly as it does for its own samples.
- `ais` list entries carry `mmsi` so the card can match history to live targets; boats that only have history are listed in `ais_history_only` with their name, for labels and popups.

**Card:**
- The Heatmap / Track / Both mode applies to AIS boats too.
- **Heatmap** is a density map: AIS samples (8 m sprites, at least 6 px) are summed into an offscreen alpha image, then recoloured with a palette from blue (a little time) through yellow to red (a lot of time), so a boat's favourite spots stand out.
- **Track** is a 2.5 px line per boat on a white casing, fading with age from opaque (now) to faint (12 h ago). Segments are batched into 6 age bands, so the cost is a dozen strokes, not one per row.
- Boats with history but no live target (they left range or went silent) draw their history at reduced opacity, with no icon.
- Boats in range but hidden by the display cap draw **no** history: `map_positions` lists them in `ais_capped`, so the map never shows heat or tracks without a marker. Their history is still kept for the warnings and appears as soon as they are shown.
- The AIS toggle hides AIS history as well.
- **Draw cost:** points outside the view are skipped. Per frame, AIS heatmap points are de-duplicated on a 2 px screen grid, so drawing cost is bounded by visible area rather than row count.

**Phase 2** uses this history for its estimates, so there is no separate in-memory history.

**Entity:** `sensor.<boat>_nearest_ais_vessel`.
- State: distance in HA's length unit, `device_class: distance`.
- Attributes: `name`, `mmsi`, `bearing`, `target_count`. These are `_unrecorded_attributes`, so the recorder never keeps vessel identities.
- `unknown` when no live target is within range.
- Created only while AIS is enabled.

**Alarm, notification and repair fit:** none. With AIS enabled and no targets, the card says so. There is no repair issue, because an empty anchorage is normal.

## Phase 2: estimated swing circles

**History:** the estimator reads the last 60 min of the tracked boat's AIS history (see Phase 1). Boats that aren't tracked get no circle.

**Anchored candidates:** `nav_status` 1 or 5, or the current SOG and every SOG in the last 10 min under 0.5 kn. A candidate gets a circle from its first report; there is no display warm-up.

**Reference rode `R`:** our own suggested rode, the value the **Suggested rode** sensor shows (neighbours usually lie in similar depth). Without one, our estimated rode while Anchored; otherwise 30 m.

**Display circle (guess, then refined):**

1. **Guess** (`kind: "guess"`, confidence 0), at once:
   - radius = `R`, exactly our suggested rode;
   - centre = the boat's position projected along its reported heading by `R` (an anchored bow points roughly at its anchor), or the boat's own position when it reports no heading.
2. **Fit** from the observed samples in the window:
   - with headings on at least half of them: the **component-wise median** of each sample's position projected along its heading by `R`; radius `R + length/2` (the bow-to-stern reach of the fitted boat). As the wind swings the boat, the projections converge on the real anchor;
   - without headings: the **centroid** of the samples; radius = the 90th-percentile distance from the centroid plus `length/2`, at least 10 m.
3. **Blend:** confidence `w = min(1, span / 15 min) × min(1, samples / 5)`. Centre and radius move linearly from the guess to the fit as `w` grows, so the circle never jumps. At `w = 1` the circle is refined (`kind: "swing"`).

The old dotted "observed area" footprint is gone from the map; the refined circle replaces it.

**Drag estimate (Phase 3 only):** separate from the display circle and unchanged. It uses only samples **older than 10 min**, needs ≥ 15 min of history and ≥ 5 samples, and only its heading-based `swing` form can raise a drag warning (the no-heading form, `footprint`, never does). Recent movement therefore shows up as departure from the estimate instead of dragging it along, and the guess can never cause a warning.

**WS:** each target may carry `circle: {lat, lon, r, kind, conf}` with `kind` `guess` or `swing` and `conf` the blend weight 0–1.

**Card:** a guess is dotted, getting stronger as `conf` grows; a refined circle is dashed. Each circle is a 2.5 px stroke over a white halo so it reads on street tiles. A filled tint marks a circle that overlaps our zone (display only). The popup says "guessed from your rode" (`conf` 0), "estimated, refining from its track" (blending) or "fitted from its track" (final).

**Alarm fit:** none. Display only.

## Phase 3: AIS proximity and neighbour-drag warnings

**Evaluation:** `AisWarningEvaluator`, every 5 s while Anchored. It only uses **fresh** targets, under 6 min since `last_seen`.

| Warning | Raise | Clear |
|---|---|---|
| `ais_proximity` | A target within `ais_proximity_distance` of the bow, continuously for 60 s | Above distance + 10 m for 60 s, or the target is hidden (≥ 10 min old, unavailable or gone). A warned boat that leaves range or the tracked set is still evaluated at its current position, so the hold applies |
| `ais_neighbour_drag` | The target has a heading-based lagged `swing` estimate (not the display guess or the no-heading `footprint`), is outside it by ≥ `ais_drag_margin`, **and** its range to us fell by ≥ 10 m over the last 5 min, on 2 consecutive reports | Back inside the estimate + margin/2, or its range has not decreased for 10 min, or the target is hidden |

A target that goes **stale** (6–10 min) keeps any active warning latched, but cannot raise a new one. Losing the signal is not proof the danger has passed.

**Entities** (created while AIS is enabled):
- `binary_sensor.<boat>_ais_proximity` and `binary_sensor.<boat>_ais_neighbour_drag`, `device_class: problem`. Attributes: `targets` (entity IDs of the triggering targets), `nearest_distance` (whole number) and `distance_unit` (`m` or `ft`, Home Assistant's unit system).
- `switch.<boat>_ais_notifications`, default on, restored across restarts. It mutes AIS notifications in a crowded anchorage without disabling the sensors or the map.

**Notifications:**
- Use `NotificationDispatcher.async_send(..., critical=False)`, so delivery failures still feed the existing notification fault.
- One message when a warning episode starts for a target:
  - `notify_ais_proximity`: "{vessel} is {distance} from your bow ({bearing}°)";
  - `notify_ais_drag`: "{vessel} appears to be dragging toward you, now {distance} away".
- One `notify_ais_clear` when the last AIS warning ends after an announced one.
- No repeats, no critical payload, no snooze interaction. Per target there is a 15 min cool-down after it clears, so a boat oscillating around the threshold doesn't spam.
- Warnings raised in the same 5 s evaluation are bundled into one message.

**Separation from the anchor alarm:**
- AIS warnings never enter `snapshot.reasons`, `REASON_ORDER`, `CRITICAL_REASONS`, `alarm_level` or the critical repeat and snooze machinery.
- They fire their own event, `anchor_alarm_ais_warning` (`entry_id`, `warning`, `active`, `target_entity_id`, `distance`, `distance_unit`; `distance` is in the user's unit and empty when the warning ended because the boat was lost), with no MMSI or name, so it is usable in automations.

**Repairs:** none new. A failed AIS notification surfaces through the existing notification fault.

**Diagnostics:** counts and states only (targets indexed, shown, stale, active warnings). There are no MMSIs, names or positions.

## Simulator

The simulator's `device_tracker` platform gains **dynamic AIS target trackers** that follow the same contract:
- `vessel_role: ais_target`, `mmsi`, `last_seen`, `speed` (m/s), `course`, `heading`, `navigation_status_code`, `length`, `beam`, `vessel_name`;
- static attributes are unrecorded.

Targets are created when a scenario needs them and removed from the entity registry when it ends or is stopped. Like ha-nmea2000, a synthetic tracker writes its state only on a new report (every 60 s at anchor, every 10 s when moving) or an availability change; a silent target keeps its last position and `last_seen`, and an unavailable one has no coordinates. The simulator's own tracker exposes `mmsi: 999000099`, the MMSI of the own-ship echo target.

**Synthetic identities only:** MMSIs `999000001` and up (no valid MID, so never a real vessel), names `SIM ALPHA`, `SIM BRAVO`, and so on. Positions are offsets from the scenario origin.

**Fixed anchorage:** AIS scenarios ignore the configured simulator origin (Home Assistant's home location by default, often on land) and play out in Admiralty Bay, Bequia (13.0060 N, 61.2460 W): open water off Port Elizabeth, about 500 m from shore to the north and east, with room for the crowded grid. Its easterly trade wind matches the simulated wind, so every boat lies west of its anchor with its bow to the east. `ais_showcase` uses its own spot closer to shore. Other scenarios keep the configured origin.

**Showcase warm-up.** Live AIS history grows at one sample per boat per minute, so a fresh demo would need hours before Track and Heatmap mean anything. On its first frame (after the prelude has set the anchor), `ais_showcase` therefore replays the previous 12 h of its own deterministic model into the bound watch: one sample per minute per boat and for our boat, with past timestamps, through the watch's own `AisHistory.record` and sample buffer. It is the same data the live scenario would have produced overnight, the history the card draws and the swing estimator fits is the real watch history, and live reports simply carry on from it (the oldest rows roll off at 12 h). This is simulator-only test tooling (`warm_up_history`): Anchor Alarm gains no API for it, nothing outside the watch's normal buffers is written, and no other scenario uses it. Because the history is complete at once, swing circles are fitted immediately and the drag check has its lagged estimate from the start; the neighbours stay on their anchors, so no warning fires.

| Scenario | What it shows |
|---|---|
| `ais_anchorage` | 8 anchored targets swinging with the simulated wind for 30 min (guessed swing circles appear at once and are fully fitted after 15 min), plus the own-ship echo at our position (exclusion check) |
| `ais_neighbour_drag` | One neighbour lies to its anchor upwind of us for 27 min, then drags toward us at 0.5 kn; raises `ais_neighbour_drag`, then `ais_proximity` |
| `ais_passing` | A vessel at 1 kn passes 15 m from us over 400 m; raises and clears `ais_proximity` |
| `ais_stale` | Two targets report, then go silent: faded at 6 min, hidden at 10 min, then unavailable and removed |
| `ais_crowded` | 200 static targets on a 40 m grid, none within 45 m of us, for the performance check; only the nearest 20 are tracked |
| `ais_showcase` | A capture-friendly demo for 12 h: four neighbours anchored 70–110 m around us in the inner bay off the Belmont waterfront (13.0072 N, 61.2396 W), so the default view includes the shoreline. The wind oscillates ±35° every 10 min with a slower wander, and every boat, ours included, swings to it, so each boat traces an arc (Track) that is hottest at its ends (Heatmap). The warm-up replays the previous 12 h on the first frame, so both modes are meaningful within seconds of starting |

Each scenario uses the anchored prelude, so it needs a bound watch like the existing scenarios. The AIS phases always run in real time, because AIS freshness, history sampling and the confirm windows follow the clock.

## Performance

| Path | Budget and approach |
|---|---|
| Event loop | An O(1) index update per tracker event, plus an O(N) filter on each map poll and evaluator tick, with N ≤ the source's cap. The main anchor evaluation is never triggered by AIS |
| WS payload | ≤ 20 live targets of about 120 bytes each, sent only when `ais_rev` changed. AIS history is incremental (`ais_since_seq`). Only the first load after opening the card sends the full history: realistically about 5k rows, at worst 36k rows (about 1.8 MB) |
| Card draw | One canvas pass. Per target: one transform, one path and an optional label; labels are capped at 30. AIS heatmap points are culled to the view and de-duplicated on a 2 px grid. Our own heatmap is rendered once per zoom and sample set into a cached image in projected pixels, so a pan draws one image. Heat sprites are capped at 40 px, and the map has `maxZoom` 19 from creation: a cold-load fit used to overshoot past the tiles, where each sample became a huge sprite and froze the page for seconds (end-to-end test S1). The size observer refits only on a real size change |
| Card perf test | A node test runs the AIS draw routines against a recording 2-D context for 20 targets with 720 history rows each, and asserts it stays within a generous time budget. A manual check with `ais_crowded` (200 sources, 20 tracked) confirms frames stay smooth while panning |
| Memory | ≤ 36,000 AIS rows per entry, held in memory only (about 1.7 MB in compact arrays; well under 0.5 MB on a typical night); nothing AIS-related is written to disk |
| Recorder | Anchor Alarm records no target identities. The README recommends excluding the source's AIS trackers from the recorder |

## Testing

- **Python** (`tests/test_ais.py` for the pure adapter, index, history, estimator and evaluator; `tests/test_ais_integration.py` for Home Assistant behaviour):
  - adapter parsing and edge cases (511 heading, int MMSI, missing `last_seen`, own-ship exclusion);
  - range filter, cap and age classes;
  - AIS history: sampling interval, eviction, the 12 h and per-boat bounds, empty after a reload, and clearing at session end;
  - guessed, blended and fitted swing circles, and the lagged drag estimate;
  - the evaluator's raise, clear, stale-latch and cool-down rules;
  - the WS payload, including `ais_rev` and permission filtering;
  - entities only existing when AIS is enabled;
  - notifications are never critical and never change the anchor level.
- **Simulator:** `tests/sim/test_scenarios.py` covers each new scenario's targets, and acceptance tests cover the passing scenario end to end and the synthetic tracker lifecycle (created, silent, unavailable, removed). The 27-minute drag scenario is covered by the evaluator's unit tests rather than an end-to-end run.
- **JS:** `tests/js/frontend.test.mjs` covers `ais.js` (opacity by age, vector endpoints, label selection, hit testing) and the draw-budget test.
- **Translations:** en/de/fr/nl for the options step, entities, notifications, the card strings and the simulator; `tests/test_translations.py` keeps them in sync.

## Delivery

- **One PR** with a commit per phase (1, 2, 3, then the simulator), with README and docs updates: `design.md` links here, `requirements.md` gains a short AIS section.
- **Contract:** the adapter follows the ha-nmea2000 AIS tracker contract (its PR #31) and still accepts the earlier draft names. Any later change of names or units only touches `ais_adapter.py` and its tests.

## Open items (not blocking)

- The ha-nmea2000 AIS trackers are not released yet; until then, AIS can be tried with the simulator.
- Whether the user's transponder actually puts AIS targets on the N2K bus has to be confirmed on the boat.
- Phase 3 defaults will be tuned after real-world use; they are options, so tuning needs no code change.
