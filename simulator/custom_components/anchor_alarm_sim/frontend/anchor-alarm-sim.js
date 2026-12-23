// "Anchor Alarm Simulator" Community dashboard strategy.
const TYPE = "anchor-alarm-simulator";
const PLATFORM = "anchor_alarm_sim";

// UI strings. Add a language by adding a table with the same keys.
export const STRINGS = {
  en: {
    title: "Anchor Alarm Simulator",
    description: "Map, scenario player and instrument sliders for the anchor alarm simulator.",
    simulator: "Simulator",
    scenario: "Scenario",
    instruments: "Instruments",
    noSims: "Add the **Smart Anchor Alarm Simulator** integration first, then reload.",
  },
  de: {
    title: "Ankeralarm-Simulator",
    description: "Karte, Szenario-Player und Instrumentenregler für den Ankeralarm-Simulator.",
    simulator: "Simulator",
    scenario: "Szenario",
    instruments: "Instrumente",
    noSims: "Füge zuerst die Integration **Smart Anchor Alarm Simulator** hinzu und lade dann neu.",
  },
  fr: {
    title: "Simulateur d'alarme de mouillage",
    description: "Carte, lecteur de scénarios et curseurs d'instruments pour le simulateur d'alarme de mouillage.",
    simulator: "Simulateur",
    scenario: "Scénario",
    instruments: "Instruments",
    noSims: "Ajoutez d'abord l'intégration **Smart Anchor Alarm Simulator**, puis rechargez la page.",
  },
  nl: {
    title: "Ankeralarm-simulator",
    description: "Kaart, scenariospeler en instrumentschuifregelaars voor de ankeralarm-simulator.",
    simulator: "Simulator",
    scenario: "Scenario",
    instruments: "Instrumenten",
    noSims: "Voeg eerst de integratie **Smart Anchor Alarm Simulator** toe en herlaad daarna.",
  },
};

export function pickLanguage(tag) {
  const value = tag || "en";
  if (STRINGS[value]) return value;
  const base = value.split("-")[0].toLowerCase();
  return STRINGS[base] ? base : "en";
}

const hassLanguage = (hass) => pickLanguage(hass && ((hass.locale && hass.locale.language) || hass.language));
const pageLanguage = () =>
  pickLanguage((typeof document !== "undefined" && document.documentElement.lang) || (typeof navigator !== "undefined" && navigator.language));
export const translate = (lang, key) => (STRINGS[lang] && STRINGS[lang][key]) || STRINGS.en[key] || key;

function findSims(hass) {
  const lang = hassLanguage(hass);
  const sims = new Map();
  for (const e of Object.values(hass.entities || {})) {
    if (e.platform !== PLATFORM || !e.device_id || !e.translation_key || !hass.states[e.entity_id]) continue;
    if (!sims.has(e.device_id)) {
      const dev = (hass.devices || {})[e.device_id];
      sims.set(e.device_id, { id: e.device_id, name: (dev && (dev.name_by_user || dev.name)) || translate(lang, "simulator"), e: {} });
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

export function simCards(sim, lang = "en") {
  const t = (key) => translate(lang, key);
  const e = sim.e;
  const cards = [];
  if (e["device_tracker.tracker"]) {
    cards.push({ type: "map", entities: [e["device_tracker.tracker"]], hours_to_show: 1, default_zoom: 18 });
  }
  cards.push({
    type: "entities",
    title: t("scenario"),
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
    title: t("instruments"),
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
  const lang = hassLanguage(hass);
  const t = (key) => translate(lang, key);
  const sims = findSims(hass);
  if (!sims.length) {
    return {
      title: t("title"),
      views: [{ title: t("simulator"), cards: [{ type: "markdown", content: t("noSims") }] }],
    };
  }
  return {
    title: t("title"),
    views: sims.map((sim) => ({ title: sim.name, path: `sim-${sim.id.slice(0, 8)}`, icon: "mdi:ferry", cards: simCards(sim, lang) })),
  };
}

class AnchorAlarmSimulatorStrategy extends (typeof HTMLElement !== "undefined" ? HTMLElement : class {}) {
  static async generate(_config, hass) {
    return generateSimDashboard(hass);
  }

  // Prefills the Add dashboard form (Home Assistant 2026.12+); the URL is derived from the title.
  static getCreateSuggestions(hass) {
    return { title: translate(hassLanguage(hass), "title"), icon: "mdi:ferry" };
  }
}

export { AnchorAlarmSimulatorStrategy };

if (typeof customElements !== "undefined" && !customElements.get(`ll-strategy-dashboard-${TYPE}`)) {
  customElements.define(`ll-strategy-dashboard-${TYPE}`, AnchorAlarmSimulatorStrategy);
}
if (typeof window !== "undefined") {
  window.customStrategies = window.customStrategies || [];
  if (!window.customStrategies.some((s) => s.type === TYPE)) {
    window.customStrategies.push({
      type: TYPE,
      strategyType: "dashboard",
      name: translate(pageLanguage(), "title"),
      description: translate(pageLanguage(), "description"),
      documentationURL: "https://github.com/tomer-w/ha-anchor-alarm#simulator",
    });
  }
}
