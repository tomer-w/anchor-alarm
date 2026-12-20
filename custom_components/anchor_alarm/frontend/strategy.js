// Dashboard generation for the "Anchor Watch" Community dashboard strategy.
import { language, translate } from "./i18n.js";

export const DOMAIN = "anchor_alarm";

// Group visible anchor_alarm entities per device, keyed by translation_key.
export function findBoats(hass, platform = DOMAIN) {
  const lang = language(hass);
  const boats = new Map();
  for (const entry of Object.values(hass.entities || {})) {
    if (entry.platform !== platform || !entry.device_id || !entry.translation_key) continue;
    if (entry.hidden || !hass.states[entry.entity_id]) continue;
    if (!boats.has(entry.device_id)) {
      const device = (hass.devices || {})[entry.device_id];
      boats.set(entry.device_id, {
        deviceId: entry.device_id,
        name: (device && (device.name_by_user || device.name)) || translate(lang, "boat"),
        entities: {},
      });
    }
    const domain = entry.entity_id.split(".")[0];
    boats.get(entry.device_id).entities[`${domain}.${entry.translation_key}`] = entry.entity_id;
  }
  return [...boats.values()].sort((a, b) => a.name.localeCompare(b.name));
}

// Rows show only the entity's own name; the view title already names the boat.
const ENTITY_NAME = { type: "entity" };

const pick = (boat, keys) =>
  keys
    .map((k) => boat.entities[k])
    .filter(Boolean)
    .map((entity) => ({ entity, name: ENTITY_NAME }));

// Show a row only while another entity is in one of the given states.
const when = (rows, entity, states) =>
  entity ? rows.map((row) => ({ type: "conditional", conditions: [{ entity, state: states }], row })) : rows;

const press = ({ entity }) => ({
  type: "button",
  entity,
  name: ENTITY_NAME,
  show_state: false,
  tap_action: { action: "perform-action", perform_action: "button.press", target: { entity_id: entity } },
  hold_action: { action: "more-info" },
});

export function boatCards(boat, lang = "en") {
  const t = (key) => translate(lang, key);
  const e = boat.entities;
  const cards = [];
  if (e["sensor.anchor_location"]) {
    cards.push({ type: "custom:anchor-alarm-map-card", entity: e["sensor.anchor_location"], title: boat.name });
  }
  if (e["button.snooze_alarm"] && e["sensor.alarm_level"]) {
    cards.push({
      type: "conditional",
      conditions: [{ entity: e["sensor.alarm_level"], state: "critical" }],
      card: press({ entity: e["button.snooze_alarm"] }),
    });
  }
  const status = pick(boat, [
    "sensor.anchor_watch_state",
    "sensor.alarm_level",
    "sensor.distance_to_anchor",
    "sensor.alarm_radius",
    "sensor.bearing_to_anchor",
    "sensor.rode_length",
    "sensor.scope",
    "sensor.depth_at_drop",
    "sensor.suggested_rode",
    "number.target_scope",
    "sensor.sog",
    "sensor.wind_shift_delta",
    "sensor.gps_age",
  ]);
  if (status.length) cards.push({ type: "entities", title: t("status"), entities: status, state_color: true });
  const actions = pick(boat, [
    "button.drop_anchor",
    "button.anchor_set",
    "button.lift_anchor",
    "button.marina_mode",
    "button.rebaseline_wind",
  ]);
  if (actions.length) {
    cards.push({ type: "grid", columns: Math.min(actions.length, 3), square: false, cards: actions.map(press) });
  }
  const shape = e["select.zone_shape"];
  const direction = e["select.sector_direction_mode"];
  const fixedOnly = pick(boat, ["number.fixed_sector_bearing", "button.reset_sector_bearing"]);
  const zone = [
    ...pick(boat, ["select.zone_shape"]),
    ...when(
      pick(boat, [
        "select.sector_direction_mode",
        "number.sector_half_angle",
        "number.inner_safe_radius",
      ]),
      shape,
      ["wind_shaped"],
    ),
    ...(shape && direction
      ? fixedOnly.map((row) => ({
          type: "conditional",
          conditions: [
            { entity: shape, state: ["wind_shaped"] },
            { entity: direction, state: ["fixed_bearing"] },
          ],
          row,
        }))
      : when(fixedOnly, shape, ["wind_shaped"])),
    ...pick(boat, ["number.alarm_radius_override", "number.warning_margin", "number.critical_margin"]),
  ];
  if (zone.length) cards.push({ type: "entities", title: t("safeZone"), entities: zone });
  const warnings = pick(boat, [
    "binary_sensor.position_warning",
    "binary_sensor.position_alarm",
    "binary_sensor.drag",
    "binary_sensor.awa_out_of_window",
    "binary_sensor.wind_shift",
    "binary_sensor.gps_stale",
    "binary_sensor.watch_fault",
    "binary_sensor.notification_fault",
  ]);
  if (warnings.length) cards.push({ type: "entities", title: t("alarms"), entities: warnings, state_color: true });
  return cards;
}

const slug = (text) =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "") || "boat";

export function generateDashboard(hass, title) {
  const lang = language(hass);
  title = title || translate(lang, "dashboardTitle");
  const boats = findBoats(hass);
  if (!boats.length) {
    return {
      title,
      views: [
        {
          title,
          path: "anchor-watch",
          cards: [
            {
              type: "markdown",
              content: translate(lang, "noBoats"),
            },
          ],
        },
      ],
    };
  }
  return {
    title,
    views: boats.map((boat) => ({
      title: boat.name,
      path: `boat-${slug(boat.name)}-${boat.deviceId.slice(0, 6)}`,
      icon: "mdi:anchor",
      cards: boatCards(boat, lang),
    })),
  };
}
