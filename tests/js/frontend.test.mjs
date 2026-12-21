// Renderer geometry and strategy tests: node --test tests/js
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  contains,
  gridSpacing,
  haversine,
  innerDisk,
  isSector,
  metersPerPixel,
  zoneOutline,
} from "../../custom_components/anchor_alarm/frontend/geo.js";
import { findBoats, generateDashboard } from "../../custom_components/anchor_alarm/frontend/strategy.js";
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
