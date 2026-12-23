// Renderer geometry and strategy tests: node --test tests/js
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

import {
  contains,
  destination,
  gridSpacing,
  haversine,
  innerDisk,
  isSector,
  metersPerPixel,
  overlayPlacement,
  zoneOutline,
} from "../../custom_components/anchor_alarm/frontend/geo.js";
import { boatCards, findBoats, generateDashboard } from "../../custom_components/anchor_alarm/frontend/strategy.js";
import {
  AisHistoryBuffer,
  TRACK_BANDS,
  circleOverlapsZone,
  circleTextKey,
  colorizeHeat,
  drawAisCircles,
  circleStyle,
  drawAisHistory,
  drawAisTargets,
  drawAisTracks,
  drawHeatPoints,
  fitTargets,
  heatPalette,
  historyLayers,
  fitExtent,
  fitPadding,
  hitTest,
  spriteRadius,
  statusChip,
  labelIds,
  labelText,
  makeProjector,
  mercator,
  targetAge,
  targetOpacity,
  vectorEnd,
} from "../../custom_components/anchor_alarm/frontend/ais.js";
import { STRINGS, language, translate } from "../../custom_components/anchor_alarm/frontend/i18n.js";
import { STRINGS as SIM_STRINGS } from "../../simulator/custom_components/anchor_alarm_sim/frontend/anchor-alarm-sim.js";

const LANGUAGES = ["de", "fr", "nl"];
const placeholders = (text) => (text.match(/\{\w+\}/g) || []).sort().join(",");

for (const [name, table] of [["card", STRINGS], ["simulator", SIM_STRINGS]]) {
  test(`${name} strings: every language has every key and placeholder`, () => {
    for (const lang of LANGUAGES) {
      assert.ok(table[lang], `missing ${lang}`);
      assert.deepEqual(Object.keys(table[lang]).sort(), Object.keys(table.en).sort(), lang);
      for (const [key, text] of Object.entries(table.en)) {
        assert.equal(placeholders(table[lang][key]), placeholders(text), `${lang}.${key}`);
      }
    }
  });
}

test("strategy follows the user's language", () => {
  const dash = generateDashboard({ entities: {}, states: {}, devices: {}, locale: { language: "de" } });
  assert.equal(dash.title, STRINGS.de.dashboardTitle);
  assert.equal(dash.views[0].cards[0].content, STRINGS.de.noBoats);
});

test("card strings: language pick, fallback and placeholders", () => {
  assert.equal(language({ locale: { language: "en-GB" } }), "en");
  assert.equal(language({ language: "xx" }), "en");
  assert.equal(translate("xx", "recenter"), "Recenter");
  assert.equal(translate("en", "samples", { count: 3, hours: "0.5" }), "3 pts · 0.5 h");
  const constPy = readFileSync(new URL("../../custom_components/anchor_alarm/const.py", import.meta.url), "utf8");
  const reasons = constPy.match(/FALLBACK_REASONS = \[([^\]]*)\]/)[1].match(/"(\w+)"/g).map((s) => s.slice(1, -1));
  assert.ok(reasons.length >= 7);
  for (const r of reasons) assert.ok(STRINGS.en[`fallback_${r}`], r);
});

test("map card never interpolates into innerHTML outside the static shell", () => {
  const src = readFileSync(new URL("../../custom_components/anchor_alarm/frontend/map-card.js", import.meta.url), "utf8");
  const uses = src.match(/innerHTML\s*=/g) || [];
  assert.equal(uses.length, 1); // the constant shadow-root template
});

const cases = JSON.parse(readFileSync(new URL("../fixtures/zone_cases.json", import.meta.url)));

test("JS containment matches the backend model", () => {
  for (const { zone, points } of cases) {
    for (const p of points) {
      assert.equal(contains(zone, p.lat, p.lon), p.inside, `${JSON.stringify(zone)} ${p.lat},${p.lon}`);
    }
  }
});

test("outline vertices lie on the outer arc, inner arc or apex", () => {
  for (const { zone } of cases) {
    for (const [lat, lon] of zoneOutline(zone)) {
      const r = haversine(zone.latitude, zone.longitude, lat, lon);
      const onOuter = Math.abs(r - zone.radius) < 0.05;
      const onInner = isSector(zone) && Math.abs(r - zone.inner_radius) < 0.05;
      assert.ok(onOuter || onInner, `radius ${r}`);
    }
  }
});

test("inner disk only in sector mode", () => {
  assert.equal(innerDisk(cases[0].zone), null);
  assert.ok(innerDisk(cases[1].zone).length > 10);
  assert.equal(innerDisk(cases[2].zone), null); // inner radius 0
});

test("graticule spacing stays bounded at world zoom (no main-thread freeze)", () => {
  // Zoom 0-2 at 36°N: previously ~1e-4 px spacing -> millions of strokes.
  for (const zoom of [0, 1, 2, 5]) assert.equal(gridSpacing(metersPerPixel(36.13, zoom)), null);
  assert.equal(gridSpacing(0), null);
  assert.equal(gridSpacing(Number.NaN), null);
  const g = gridSpacing(metersPerPixel(36.13, 18));
  assert.ok(g.px >= 24 && [10, 20, 50].includes(g.step), JSON.stringify(g));
  assert.ok(Math.abs(metersPerPixel(0, 0) - 156543.03) < 0.1);
  const ft = gridSpacing(metersPerPixel(36.13, 18), 80, true);
  assert.equal(ft.unit, "ft");
  assert.ok(ft.px >= 24 && [100, 200].includes(ft.step), JSON.stringify(ft));
  assert.equal(gridSpacing(metersPerPixel(36.13, 18)).unit, "m");
});

const fakeHass = () => {
  const entities = {};
  const states = {};
  const add = (domain, key, device = "dev1") => {
    const id = `${domain}.boat_${key}`;
    entities[id] = { entity_id: id, platform: "anchor_alarm", device_id: device, translation_key: key };
    states[id] = { state: "x", attributes: {} };
  };
  ["anchor_location", "alarm_level", "anchor_watch_state"].forEach((k) => add("sensor", k));
  ["drop_anchor", "anchor_set", "lift_anchor"].forEach((k) => add("button", k));
  add("select", "zone_shape");
  add("binary_sensor", "gps_stale");
  entities["sensor.other"] = { entity_id: "sensor.other", platform: "demo", device_id: "x", translation_key: "t" };
  return { entities, states, devices: { dev1: { name: "Test Boat" } } };
};

test("strategy builds one view per boat with map, actions and zone controls", () => {
  const hass = fakeHass();
  assert.equal(findBoats(hass).length, 1);
  const dash = generateDashboard(hass);
  assert.equal(dash.views.length, 1);
  const view = dash.views[0];
  assert.equal(view.title, "Test Boat");
  assert.equal(view.cards[0].type, "custom:anchor-alarm-map-card");
  assert.equal(view.cards[0].entity, "sensor.boat_anchor_location");
  const grid = view.cards.find((c) => c.type === "grid");
  assert.equal(grid.cards.length, 3);
  assert.equal(grid.cards[0].tap_action.perform_action, "button.press");
  assert.ok(view.cards.some((c) => c.title === "Safe zone" && c.entities.some((r) => r.entity === "select.boat_zone_shape" && r.name.type === "entity")));
});

test("strategy shows suggested rode and target scope only when present", () => {
  const hass = fakeHass();
  const status = () => generateDashboard(hass).views[0].cards.find((c) => c.title === "Status").entities.map((r) => r.entity);
  assert.ok(!status().includes("sensor.boat_suggested_rode"));
  for (const [domain, key] of [["sensor", "suggested_rode"], ["number", "target_scope"]]) {
    const id = `${domain}.boat_${key}`;
    hass.entities[id] = { entity_id: id, platform: "anchor_alarm", device_id: "dev1", translation_key: key };
    hass.states[id] = { state: "1", attributes: {} };
  }
  const rows = status();
  assert.equal(rows.indexOf("number.boat_target_scope"), rows.indexOf("sensor.boat_suggested_rode") + 1);
});

test("strategy shows guidance with no boats", () => {
  const dash = generateDashboard({ entities: {}, states: {}, devices: {} });
  assert.equal(dash.views[0].cards[0].type, "markdown");
});

test("strategy shows sector controls only for the wind-shaped zone and snooze only while critical", () => {
  const hass = fakeHass();
  for (const [domain, key] of [["number", "sector_half_angle"], ["number", "warning_margin"], ["button", "snooze_alarm"], ["select", "sector_direction_mode"], ["number", "fixed_sector_bearing"]]) {
    const id = `${domain}.boat_${key}`;
    hass.entities[id] = { entity_id: id, platform: "anchor_alarm", device_id: "dev1", translation_key: key };
    hass.states[id] = { state: "1", attributes: {} };
  }
  const cards = generateDashboard(hass).views[0].cards;
  const zone = cards.find((c) => c.title === "Safe zone").entities;
  const half = zone.find((r) => r.row && r.row.entity === "number.boat_sector_half_angle");
  assert.deepEqual(half.conditions, [{ entity: "select.boat_zone_shape", state: ["wind_shaped"] }]);
  const fixed = zone.find((r) => r.row && r.row.entity === "number.boat_fixed_sector_bearing");
  assert.deepEqual(fixed.conditions, [
    { entity: "select.boat_zone_shape", state: ["wind_shaped"] },
    { entity: "select.boat_sector_direction_mode", state: ["fixed_bearing"] },
  ]);
  assert.ok(zone.some((r) => r.entity === "number.boat_warning_margin"));
  const snooze = cards.find((c) => c.type === "conditional");
  assert.deepEqual(snooze.conditions, [{ entity: "sensor.boat_alarm_level", state: "critical" }]);
  assert.equal(snooze.card.entity, "button.boat_snooze_alarm");
});

test("strategies suggest a translated title and icon for the Add dashboard form", async () => {
  const defined = new Map();
  globalThis.HTMLElement ??= class {};
  globalThis.customElements ??= { get: (tag) => defined.get(tag), define: (tag, cls) => defined.set(tag, cls) };
  globalThis.window ??= {};
  await import("../../custom_components/anchor_alarm/frontend/anchor-alarm.js");
  const watch = globalThis.customElements.get("ll-strategy-dashboard-anchor-watch");
  assert.deepEqual(watch.getCreateSuggestions({ locale: { language: "en" } }), { title: "Anchor Watch", icon: "mdi:anchor" });
  assert.equal(watch.getCreateSuggestions({ locale: { language: "nl" } }).title, STRINGS.nl.dashboardTitle);
  const { AnchorAlarmSimulatorStrategy } = await import(
    "../../simulator/custom_components/anchor_alarm_sim/frontend/anchor-alarm-sim.js"
  );
  assert.deepEqual(AnchorAlarmSimulatorStrategy.getCreateSuggestions({ locale: { language: "de" } }), {
    title: SIM_STRINGS.de.title,
    icon: "mdi:ferry",
  });
});

// ------------------------------------------------------------------ AIS (synthetic targets only)
const recordingCtx = () => {
  const calls = { drawImage: 0, lineTo: 0, fill: 0, fillText: 0, stroke: 0 };
  const noop = () => {};
  const ctx = new Proxy(
    {},
    {
      get: (_t, name) => (name in calls ? () => (calls[name] += 1) : noop),
      set: () => true,
    },
  );
  return { ctx, calls };
};

const simTarget = (i, extra = {}) => ({
  id: `device_tracker.sim_ais_${i}`,
  mmsi: `9990000${String(i).padStart(2, "0")}`,
  lat: 36 + i * 1e-4,
  lon: -5,
  hdg: 90,
  cog: 90,
  sog: 0,
  seen: 1000,
  name: `SIM ${i}`,
  len: 12,
  nav: 1,
  dist: 50 + i,
  brg: 0,
  ...extra,
});

test("AIS targets fade after two missed reports and hide at ten minutes", () => {
  assert.equal(targetOpacity(0), 1);
  assert.equal(targetOpacity(359), 1);
  assert.equal(targetOpacity(360), 0.4);
  assert.equal(targetOpacity(600), 0);
  // Server clock: seen 1000, server now 1100, response received 30 s ago.
  assert.equal(targetAge({ seen: 1000 }, 1100, 0, 30000), 130);
});

test("AIS vectors only for moving targets with a course", () => {
  assert.equal(vectorEnd(simTarget(1)), null);
  assert.equal(vectorEnd(simTarget(1, { sog: 4, cog: null })), null);
  const end = vectorEnd(simTarget(1, { sog: 4, cog: 0, lat: 36, lon: -5 }));
  const metres = haversine(36, -5, end[0], end[1]);
  assert.ok(Math.abs(metres - 4 * (1852 / 3600) * 180) < 0.5, String(metres));
});

test("AIS labels: nearest few at high zoom, the selected one always", () => {
  const targets = Array.from({ length: 40 }, (_v, i) => simTarget(i));
  assert.equal(labelIds(targets, 16, null).size, 0);
  assert.equal(labelIds(targets, 17, null).size, 30);
  assert.ok(labelIds(targets, 16, targets[39].id).has(targets[39].id));
  assert.equal(labelText({ mmsi: "999000123" }), "AIS …123");
  assert.equal(labelText(simTarget(2)), "SIM 2");
});

test("AIS hit test picks the nearest point within the radius", () => {
  const pts = [{ id: "a", x: 10, y: 10 }, { id: "b", x: 20, y: 10 }];
  assert.equal(hitTest(pts, 18, 10), "b");
  assert.equal(hitTest(pts, 100, 100), null);
});

test("fast projector matches Web Mercator pixel offsets", () => {
  const zoom = 17;
  const project = makeProjector(zoom, 36, -5, 200, 150);
  const [x0, y0] = project(mercator(36, -5));
  assert.ok(Math.abs(x0 - 200) < 1e-6 && Math.abs(y0 - 150) < 1e-6);
  const [x1] = project(mercator(36, -5 + 0.001));
  const metres = haversine(36, -5, 36, -4.999);
  assert.ok(Math.abs(x1 - 200 - metres / metersPerPixel(36, zoom)) < 0.5);
});

test("AIS history buffer applies increments, epochs and the age limit", () => {
  const buf = new AisHistoryBuffer();
  buf.apply({ ais_epoch: 1, ais_replace: true, ais_max_age: 100, ais_samples: [[1, 0, "999000001", 36, -5], [2, 10, "999000002", 36, -5]] });
  assert.equal(buf.rows.length, 2);
  assert.equal(buf.lastSeq, 2);
  buf.apply({ ais_epoch: 1, ais_replace: false, ais_samples: [[3, 105, "999000001", 36, -5]] });
  assert.deepEqual(buf.rows.map((r) => r.seq), [2, 3]); // seq 1 is older than 100 s
  assert.deepEqual([...buf.tracks().keys()].sort(), ["999000001", "999000002"]);
  buf.apply({ ais_epoch: 2, ais_replace: false, ais_samples: [[9, 200, "999000003", 36, -5]] });
  assert.deepEqual(buf.rows.map((r) => r.seq), [9]);
});

test("AIS draw stays within budget for 20 boats with 12 h of history", () => {
  const buf = new AisHistoryBuffer();
  const samples = [];
  let seq = 1;
  for (let b = 0; b < 20; b += 1) {
    for (let i = 0; i < 720; i += 1) {
      const a = (i / 720) * 2 * Math.PI;
      samples.push([seq++, i * 60, `9990000${String(b).padStart(2, "0")}`, 36 + b * 3e-4 + 2e-4 * Math.cos(a), -5 + 2e-4 * Math.sin(a)]);
    }
  }
  buf.apply({ ais_epoch: 1, ais_replace: true, ais_samples: samples });
  const size = { x: 800, y: 600 };
  const project = makeProjector(17, 36.003, -5, 400, 300);
  const sprite = { r: 4, canvas: {} };
  const targets = Array.from({ length: 20 }, (_v, i) => ({ target: simTarget(i), x: 400, y: 300 - i * 10, opacity: 1, lengthPx: 20, vector: null, label: `SIM ${i}`, selected: false }));
  const { ctx, calls } = recordingCtx();
  const started = performance.now();
  const drawn = drawAisHistory(ctx, buf, project, size, "both", sprite);
  const points = drawAisTargets(ctx, targets);
  const ms = performance.now() - started;
  assert.equal(points.length, 20);
  assert.ok(drawn < samples.length, `deduplicated: ${drawn}`);
  assert.equal(calls.drawImage, drawn);
  assert.ok(ms < 250, `${ms.toFixed(1)} ms`);
  // Far zoomed out, everything collapses into a handful of cells.
  const { ctx: ctx2 } = recordingCtx();
  assert.ok(drawAisHistory(ctx2, buf, makeProjector(10, 36.003, -5, 400, 300), size, "heatmap", sprite) < 50);
});

test("AIS swing circle tints only when it reaches our zone", () => {
  const zone = { latitude: 36, longitude: -5, radius: 40 };
  const [lat, lon] = destination(36, -5, 90, 100);
  assert.equal(circleOverlapsZone({ lat, lon, r: 50 }, zone), false);
  assert.equal(circleOverlapsZone({ lat, lon, r: 70 }, zone), true);
  assert.equal(circleOverlapsZone({ lat, lon, r: 70 }, null), false);
  const { ctx, calls } = recordingCtx();
  drawAisCircles(ctx, [
    { x: 10, y: 10, rPx: 20, kind: "swing", overlap: true, opacity: 1 },
    { x: 10, y: 10, rPx: 20, kind: "guess", conf: 0, overlap: false, opacity: 1 },
    { x: 10, y: 10, rPx: 20, kind: "swing", overlap: true, opacity: 0 },
  ]);
  assert.equal(calls.fill || 0, 1);
  assert.equal(calls.stroke, 4); // a white halo under each of the two visible circles
});

test("AIS swing popup wording follows the blend: guessed, refining, fitted", () => {
  assert.equal(circleTextKey({ kind: "guess", conf: 0 }), "aisGuess");
  assert.equal(circleTextKey({ kind: "guess", conf: 0.4 }), "aisRefining");
  assert.equal(circleTextKey({ kind: "swing", conf: 1 }), "aisSwing");
  for (const lang of ["en", "de", "fr", "nl"]) assert.ok(STRINGS[lang].aisRefining.includes("{radius}"));
});

test("AIS tracks fade with age in a few batched strokes", () => {
  const buf = new AisHistoryBuffer();
  const samples = [];
  for (let i = 0; i < 721; i += 1) samples.push([i + 1, i * 60, "999000001", 36 + i * 1e-6, -5]);
  buf.apply({ ais_epoch: 1, ais_replace: true, ais_samples: samples });
  const alphas = [];
  let alpha = 1;
  const ctx = {
    save() {},
    restore() {},
    beginPath() {},
    moveTo() {},
    lineTo() {},
    stroke() {
      alphas.push(alpha);
    },
    get globalAlpha() {
      return alpha;
    },
    set globalAlpha(v) {
      alpha = v;
    },
  };
  drawAisTracks(ctx, buf, makeProjector(17, 36, -5, 400, 300));
  assert.equal(alphas.length, 2 * TRACK_BANDS); // halo + line per age band
  const line = alphas.slice(TRACK_BANDS);
  assert.equal(line[0], 1);
  assert.ok(line.every((a, i) => i === 0 || a < line[i - 1]));
});

test("AIS heat density maps blue to red", () => {
  const lut = heatPalette();
  const data = new Uint8ClampedArray([0, 0, 0, 0, 0, 0, 0, 20, 0, 0, 0, 255]);
  colorizeHeat(data, lut);
  assert.equal(data[3], 0);
  assert.ok(data[6] > data[4], "low density is blue");
  assert.ok(data[8] > data[10], "high density is red");
  assert.ok(data[11] > data[7]);
});

test("AIS guessed swing circles are dotted and lighter until fitted", () => {
  const guess = circleStyle("guess", 0);
  const half = circleStyle("guess", 0.5);
  const fitted = circleStyle("swing", 1);
  assert.deepEqual(guess.dash, [2, 4]);
  assert.deepEqual(fitted.dash, [6, 4]);
  assert.ok(guess.alpha < half.alpha && half.alpha < fitted.alpha);
});

const addEntity = (hass, domain, key) => {
  const id = `${domain}.boat_${key}`;
  hass.entities[id] = { entity_id: id, platform: "anchor_alarm", device_id: "dev1", translation_key: key };
  hass.states[id] = { state: "x", attributes: {} };
};

test("strategy gives AIS boats a full-width map and a Neighbours (AIS) card", () => {
  const plain = generateDashboard(fakeHass()).views[0];
  assert.equal(plain.type, undefined);
  assert.equal(plain.cards[0].map_height, undefined);
  assert.ok(!plain.cards.some((c) => c.title === "Neighbours (AIS)"));

  const hass = fakeHass();
  addEntity(hass, "sensor", "nearest_ais_vessel");
  addEntity(hass, "binary_sensor", "ais_proximity");
  addEntity(hass, "binary_sensor", "ais_neighbour_drag");
  addEntity(hass, "switch", "ais_notifications");
  // AIS is on by default, so its entities exist on every boat: with no AIS tracker anywhere the
  // dashboard stays exactly as without AIS.
  const idle = generateDashboard(hass).views[0];
  assert.equal(idle.type, undefined);
  assert.equal(idle.cards[0].map_height, undefined);
  assert.ok(!idle.cards.some((c) => c.title === "Neighbours (AIS)"));
  hass.states["device_tracker.phone"] = { state: "home", attributes: { latitude: 1, longitude: 2 } };
  assert.equal(generateDashboard(hass).views[0].type, undefined);
  hass.states["device_tracker.sim_ais_1"] = { state: "not_home", attributes: { vessel_role: "ais_target" } };
  const view = generateDashboard(hass).views[0];
  assert.equal(view.type, "sections");
  assert.equal(view.max_columns, 2);
  assert.equal(view.cards, undefined);
  const [mapSection, watch, controls] = view.sections;
  assert.equal(mapSection.column_span, 2);
  assert.equal(mapSection.cards[0].type, "custom:anchor-alarm-map-card");
  assert.equal(mapSection.cards[0].map_height, 520);
  assert.deepEqual(mapSection.cards[0].grid_options, { columns: "full", rows: "auto" });
  // First under the map, so it stacks right below it on a phone.
  const card = watch.cards[0];
  assert.equal(card.title, "Neighbours (AIS)");
  assert.deepEqual(card.entities.map((r) => r.entity), [
    "sensor.boat_nearest_ais_vessel",
    "binary_sensor.boat_ais_proximity",
    "binary_sensor.boat_ais_neighbour_drag",
    "switch.boat_ais_notifications",
  ]);
  assert.ok(controls.cards.some((c) => c.title === "Safe zone"));
  // Same cards as the masonry layout, just grouped.
  assert.equal(watch.cards.length + controls.cards.length + 1, boatCards(findBoats(hass)[0]).length);
});

test("heat sprites stay small at any zoom and overlapping points draw once", () => {
  assert.equal(spriteRadius(2, 40), 3);
  assert.equal(spriteRadius(13.4, 40), 13);
  assert.equal(spriteRadius(900, 40), 40); // zoom far past the tiles used to make huge sprites
  assert.equal(spriteRadius(Number.NaN, 40), 3);
  const calls = [];
  const ctx = { drawImage: (...args) => calls.push(args) };
  const sprite = { r: 4, canvas: {} };
  const points = [[10, 10], [10.5, 10.4], [50, 50], [-100, 5]];
  assert.equal(drawHeatPoints(ctx, points, sprite, 0, 0, 100, 100), 2);
  assert.deepEqual(calls.map((c) => [c[1], c[2]]), [[6, 6], [46, 46]]);
  assert.equal(drawHeatPoints(ctx, points, sprite, 0, 0, 100, 100, 0), 3); // own heatmap keeps every sample
});

test("default AIS fit takes the closest live boats within 200 m", () => {
  const ages = { a: 10, b: 400, c: 20, d: 30, e: 5 };
  const targets = [
    { id: "a", dist: 150 },
    { id: "b", dist: 40 }, // faded
    { id: "c", dist: 60 },
    { id: "d", dist: 250 }, // too far
    { id: "e", dist: 90 },
  ];
  assert.deepEqual(fitTargets(targets, (t) => ages[t.id]).map((t) => t.id), ["c", "e", "a"]);
  assert.deepEqual(fitTargets(targets, (t) => ages[t.id], 200, 2).map((t) => t.id), ["c", "e"]);
});

test("AIS header chip: dragging, then too close, then the count in range", () => {
  const base = { targets: [{}, {}], inRange: 7 };
  assert.deepEqual(statusChip({ ...base, warnings: { ais_neighbour_drag: 1, ais_proximity: 2 } }), {
    key: "aisChipDrag",
    vars: {},
    alert: true,
  });
  assert.deepEqual(statusChip({ ...base, warnings: { ais_proximity: 2 } }), {
    key: "aisChipClose",
    vars: { count: 2 },
    alert: true,
  });
  assert.deepEqual(statusChip({ ...base, warnings: {} }), { key: "aisChipCount", vars: { count: 7 }, alert: false });
  assert.equal(statusChip({ targets: [], inRange: 0, warnings: {} }).key, "aisChipNone");
  assert.equal(translate("de", "aisChipClose", { count: 2 }), "AIS: 2 zu nah");
});

test("AIS history skips boats hidden by the display cap; boats that left stay dimmed", () => {
  const { hideForLive, hideForDimmed } = historyLayers(["a", "b", "gone", "capped"], ["a", "b"], new Set(["capped"]));
  // Full pass draws only shown boats.
  assert.deepEqual([...hideForLive].sort(), ["capped", "gone"]);
  // Dimmed pass draws only boats that left range or went silent, never capped ones.
  assert.deepEqual([...hideForDimmed].sort(), ["a", "b", "capped"]);
});

test("All boats framing covers hulls, swing circles and label room", () => {
  const boat = { lat: 36, lon: -5, len: 30, name: "SIM ALPHA", mmsi: "999000001", circle: { lat: 36.0003, lon: -5, r: 40 } };
  const pts = fitExtent([boat]);
  const north = Math.max(...pts.map((p) => p[0]));
  assert.ok(haversine(36, -5, north, -5) > 70, "includes the far side of the swing circle");
  const west = Math.min(...pts.map((p) => p[1]));
  assert.ok(haversine(36, -5, 36, west) >= 15, "includes half the hull");
  const desk = fitPadding([boat], 1000, 520);
  assert.ok(desk.bottomRight[0] > desk.topLeft[0], "extra room on the right for the label");
  assert.ok(desk.topLeft[1] > 28, "room above for the label");
  const phone = fitPadding([{ ...boat, name: "A VERY LONG SYNTHETIC VESSEL NAME" }], 360, 400);
  assert.ok(phone.bottomRight[0] <= 360 * 0.3, "a phone keeps most of its width");
  assert.deepEqual(fitPadding([], 360, 400).bottomRight, [28, 28]);
});

test("AIS labels are drawn last, over a halo", () => {
  const order = [];
  const ctx = new Proxy(
    {},
    { get: (_t, name) => (["fill", "stroke", "strokeText", "fillText"].includes(name) ? () => order.push(name) : () => {}), set: () => true },
  );
  const items = [0, 1].map((i) => ({ target: simTarget(i), x: 100, y: 100 + i * 5, opacity: 1, lengthPx: 20, vector: null, label: `SIM ${i}`, selected: false }));
  drawAisTargets(ctx, items);
  const firstText = order.indexOf("strokeText");
  assert.ok(firstText > order.lastIndexOf("stroke"), "every hull is stroked before any label");
  assert.deepEqual(order.slice(firstText), ["strokeText", "fillText", "strokeText", "fillText"]);
});

test("every relative frontend import carries the module's ?v= version", () => {
  // An unversioned import is served from HA's 31-day cache, so after an upgrade a new module could
  // run against an old dependency (the Neighbours card showed the raw key "neighbours").
  const dirs = [
    new URL("../../custom_components/anchor_alarm/frontend/", import.meta.url),
    new URL("../../simulator/custom_components/anchor_alarm_sim/frontend/", import.meta.url),
  ];
  const bad = [];
  let checked = 0;
  let files = 0;
  for (const dir of dirs) {
    // Recursive, so a module added in a subfolder is checked too.
    for (const name of readdirSync(dir, { recursive: true })) {
      if (!/\.m?js$/.test(name)) continue;
      files += 1;
      const found = relativeImports(readFileSync(new URL(name.replaceAll("\\", "/"), dir), "utf8"));
      checked += found.versioned;
      bad.push(...found.bad.map((b) => `${name}: ${b}`));
    }
  }
  assert.deepEqual(bad, []);
  assert.ok(files >= 8, `scanned ${files} files`);
  assert.ok(checked >= 8, `found ${checked} relative imports`);
});

test("the import-version check catches every unversioned relative import form", () => {
  const src = [
    'import { a } from "./a.js";',
    "import b from '../b.js';",
    'import "./side-effect.js";',
    "import './side-effect2.js'",
    'export { c } from "./c.js";',
    'export * from "./d.js";',
    "await import('./e.js');",
    "await import(`./f.js`);",
    'import { g } from "https://example.invalid/g.js";', // not relative: ignored
    "await import(`./ok.js${VERSION_QUERY}`);",
    "await import(`./ok2.js${new URL(import.meta.url).search}`);",
  ].join("\n");
  const found = relativeImports(src);
  assert.deepEqual(found.bad, [
    "static import ./a.js",
    "static import ../b.js",
    "static import ./side-effect.js",
    "static import ./side-effect2.js",
    "static import ./c.js",
    "static import ./d.js",
    "import(./e.js)",
    "import(./f.js)",
  ]);
  assert.equal(found.versioned, 2);
});

// Relative imports in a module: static ones can't carry a runtime ?v=, so all of them are bad;
// dynamic ones must end with the module's own version query.
function relativeImports(src) {
  const bad = [];
  let versioned = 0;
  const statics = [
    /\b(?:import|export)\b[^"'`;()]*?\bfrom\s*["'](\.\.?\/[^"']+)["']/g, // import x from / export x from
    /\bimport\s*["'](\.\.?\/[^"']+)["']/g, // side-effect import "./x.js"
  ];
  for (const re of statics) for (const m of src.matchAll(re)) bad.push({ at: m.index, text: `static import ${m[1]}` });
  for (const m of src.matchAll(/\bimport\s*\(\s*(["'`])(\.\.?\/[^"'`]*)\1/g)) {
    if (/\$\{(VERSION_QUERY|new URL\(import\.meta\.url\)\.search)\}$/.test(m[2])) versioned += 1;
    else bad.push({ at: m.index, text: `import(${m[2]})` });
  }
  return { bad: bad.sort((x, y) => x.at - y.at).map((b) => b.text), versioned };
}

test("overlay placement keeps the last drawing on the map through a zoom", () => {
  // A minimal Web Mercator map: layer points relative to a pixel origin at the view's top-left.
  const W = 800;
  const H = 600;
  const project = (ll, z) => {
    const [mx, my] = mercator(ll[0], ll[1]);
    return { x: mx * 256 * 2 ** z, y: my * 256 * 2 ** z };
  };
  const origin = (center, z) => {
    const c = project(center, z);
    return { x: c.x - W / 2, y: c.y - H / 2 };
  };
  const view = { center: [13.0072, -61.2396], zoom: 17 };
  const fakeMap = {
    latLngToLayerPoint: (ll) => {
      const p = project(ll, view.zoom);
      const o = origin(view.center, view.zoom);
      return { x: p.x - o.x, y: p.y - o.y };
    },
    _latLngToNewLayerPoint: (ll, z, center) => {
      const p = project(ll, z);
      const o = origin(center, z);
      return { x: p.x - o.x, y: p.y - o.y };
    },
    getZoomScale: (to, from) => 2 ** (to - from),
  };
  // Drawn at zoom 17 with the canvas top-left at the view's top-left (layer point 0, 0).
  const unproject = (x, y, z) => {
    const s = 256 * 2 ** z;
    const lon = (x / s) * 360 - 180;
    const lat = (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / s))) * 180) / Math.PI;
    return [lat, lon];
  };
  const o17 = origin(view.center, 17);
  const drawnAt = { latlng: unproject(o17.x, o17.y, 17), zoom: 17 };
  const boat = unproject(o17.x + 300, o17.y + 200, 17); // drawn at canvas pixel (300, 200)
  const check = (placement, layerPoint) => {
    assert.ok(Math.abs(placement.pos.x + placement.scale * 300 - layerPoint.x) < 0.01);
    assert.ok(Math.abs(placement.pos.y + placement.scale * 200 - layerPoint.y) < 0.01);
  };
  // +/- button or double tap: zoomanim to 18 around another centre, before the map changes.
  const target = [13.0075, -61.2391];
  const anim = overlayPlacement(fakeMap, drawnAt, 18, target);
  assert.equal(anim.scale, 2);
  check(anim, fakeMap._latLngToNewLayerPoint(boat, 18, target));
  // Pinch: the map is already at the in-between zoom.
  view.zoom = 17.6;
  view.center = [13.0071, -61.2394];
  const pinch = overlayPlacement(fakeMap, drawnAt, 17.6);
  check(pinch, fakeMap.latLngToLayerPoint(boat));
});
