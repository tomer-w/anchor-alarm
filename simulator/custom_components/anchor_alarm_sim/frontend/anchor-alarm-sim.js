// "Anchor Alarm Simulator" Community dashboard strategy.
const TYPE = "anchor-alarm-simulator";
const PLATFORM = "anchor_alarm_sim";

function findSims(hass) {
  const sims = new Map();
  for (const e of Object.values(hass.entities || {})) {
    if (e.platform !== PLATFORM || !e.device_id || !e.translation_key || !hass.states[e.entity_id]) continue;
    if (!sims.has(e.device_id)) {
      const dev = (hass.devices || {})[e.device_id];
      sims.set(e.device_id, { id: e.device_id, name: (dev && (dev.name_by_user || dev.name)) || "Simulator", e: {} });
    }
    sims.get(e.device_id).e[`${e.entity_id.split(".")[0]}.${e.translation_key}`] = e.entity_id;
  }
  return [...sims.values()];
}

const ENTITY_NAME = { type: "entity" };
const ids = (sim, keys) => keys.map((k) => sim.e[k]).filter(Boolean);
const pick = (sim, keys) => ids(sim, keys).map((entity) => ({ entity, name: ENTITY_NAME }));
const press = (entity, icon) => ({
  type: "button",
  entity,
  name: ENTITY_NAME,
  icon,
  show_state: false,
  tap_action: { action: "perform-action", perform_action: "button.press", target: { entity_id: entity } },
});

export function simCards(sim) {
  const e = sim.e;
  const cards = [];
  if (e["device_tracker.tracker"]) {
    cards.push({ type: "map", entities: [e["device_tracker.tracker"]], hours_to_show: 1, default_zoom: 18 });
  }
  cards.push({
    type: "entities",
    title: "Scenario",
    entities: pick(sim, ["select.scenario", "select.speed", "sensor.status"]),
  });
  cards.push({
    type: "grid",
    columns: 3,
    square: false,
    cards: [
      ...ids(sim, ["button.start", "button.stop", "button.reset_position"]).map((x) => press(x)),
      ...ids(sim, ["button.nudge_north", "button.nudge_south", "button.nudge_east", "button.nudge_west"]).map((x) =>
        press(x),
      ),
    ],
  });
  cards.push({
    type: "entities",
    title: "Instruments",
    show_header_toggle: false,
    entities: pick(sim, [
      "number.nudge_distance",
      "number.set_depth",
      "number.set_wind_speed",
      "number.set_wind_dir",
      "number.set_awa",
      "number.set_sog",
      "number.set_heading",
      "number.set_variation",
      "number.set_accuracy",
      "switch.gps_off",
      "switch.heading_off",
    ]),
  });
  return cards;
}

export function generateSimDashboard(hass) {
  const sims = findSims(hass);
  if (!sims.length) {
    return {
      title: "Anchor Alarm Simulator",
      views: [{ title: "Simulator", cards: [{ type: "markdown", content: "Add the **Smart Anchor Alarm Simulator** integration first, then reload." }] }],
    };
  }
  return {
    title: "Anchor Alarm Simulator",
    views: sims.map((sim) => ({ title: sim.name, path: `sim-${sim.id.slice(0, 8)}`, icon: "mdi:ferry", cards: simCards(sim) })),
  };
}

class AnchorAlarmSimulatorStrategy extends HTMLElement {
  static async generate(_config, hass) {
    return generateSimDashboard(hass);
  }
}

if (typeof customElements !== "undefined" && !customElements.get(`ll-strategy-dashboard-${TYPE}`)) {
  customElements.define(`ll-strategy-dashboard-${TYPE}`, AnchorAlarmSimulatorStrategy);
}
if (typeof window !== "undefined") {
  window.customStrategies = window.customStrategies || [];
  if (!window.customStrategies.some((s) => s.type === TYPE)) {
    window.customStrategies.push({
      type: TYPE,
      strategyType: "dashboard",
      name: "Anchor Alarm Simulator",
      description: "Map, scenario player and instrument sliders for the anchor alarm simulator.",
      documentationURL: "https://github.com/tomer-w/anchor-alarm#simulator",
    });
  }
}
