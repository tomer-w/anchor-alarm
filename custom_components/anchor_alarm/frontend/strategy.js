// Dashboard generation for the "Anchor Watch" Community dashboard strategy.
// Imported with this module's own ?v= so an upgrade never pairs it with a cached old i18n.js.
const { language, translate } = await import(`./i18n.js${new URL(import.meta.url).search}`);

export const DOMAIN = "anchor_alarm";

// Group visible anchor_alarm entities per device, keyed by translation_key.
export function findBoats(hass, platform = DOMAIN) {
  const lang = language(hass);
  const boats = new Map();
  const aisSources = hasAisSources(hass);
  for (const entry of Object.values(hass.entities || {})) {
    if (entry.platform !== platform || !entry.device_id || !entry.translation_key) continue;
    if (entry.hidden || !hass.states[entry.entity_id]) continue;
    if (!boats.has(entry.device_id)) {
      const device = (hass.devices || {})[entry.device_id];
      boats.set(entry.device_id, {
        deviceId: entry.device_id,
        name: (device && (device.name_by_user || device.name)) || translate(lang, "boat"),
        entities: {},
        aisSources,
      });
    }
    const domain = entry.entity_id.split(".")[0];
    boats.get(entry.device_id).entities[`${domain}.${entry.translation_key}`] = entry.entity_id;
  }
  return [...boats.values()].sort((a, b) => a.name.localeCompare(b.name));
}

// Any device_tracker that publishes an AIS target (from any integration).
export function hasAisSources(hass) {
  return Object.entries(hass.states || {}).some(
    ([id, s]) => id.startsWith("device_tracker.") && s && s.attributes && s.attributes.vessel_role === "ais_target",
  );
}

// Rows show only the entity's own name; the view title already names the boat.
const ENTITY_NAME = { type: "entity" };
export const AIS_MAP_HEIGHT = 520;

// AIS is on by default, so its entities exist on every boat; the AIS layout appears only once
// some integration publishes AIS targets.
export const hasAis = (boat) => Boolean(boat.entities["sensor.nearest_ais_vessel"] && boat.aisSources);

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

// Cards in three groups: the map, live watch state, and controls.
export function boatGroups(boat, lang = "en") {
  const t = (key) => translate(lang, key);
  const e = boat.entities;
  const ais = hasAis(boat);
  let map = null;
  if (e["sensor.anchor_location"]) {
    map = { type: "custom:anchor-alarm-map-card", entity: e["sensor.anchor_location"], title: boat.name };
    // A 500 m anchorage needs more room than the zone alone.
    if (ais) map.map_height = AIS_MAP_HEIGHT;
  }
  const cards = [];
  if (e["button.snooze_alarm"] && e["sensor.alarm_level"]) {
    cards.push({
      type: "conditional",
      conditions: [{ entity: e["sensor.alarm_level"], state: "critical" }],
      card: press({ entity: e["button.snooze_alarm"] }),
    });
  }
  // Right after the map, so it stacks under it on a phone.
  const neighbours = pick(boat, [
    "sensor.nearest_ais_vessel",
    "binary_sensor.ais_proximity",
    "binary_sensor.ais_neighbour_drag",
    "switch.ais_notifications",
  ]);
  if (ais && neighbours.length) {
    cards.push({ type: "entities", title: t("neighbours"), entities: neighbours, state_color: true });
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
  const watch = cards.splice(0);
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
  return { map, watch, controls: cards };
}

export function boatCards(boat, lang = "en") {
  const { map, watch, controls } = boatGroups(boat, lang);
  return [...(map ? [map] : []), ...watch, ...controls];
}

// AIS boats get a sections view: a full-width map on top, then two columns of cards.
// Masonry picks its column count from the screen width, which left the map narrow on desktops.
function aisSections(boat, lang) {
  const { map, watch, controls } = boatGroups(boat, lang);
  const sections = [];
  if (map) {
    sections.push({
      type: "grid",
      column_span: 2,
      cards: [{ ...map, grid_options: { columns: "full", rows: "auto" } }],
    });
  }
  for (const cards of [watch, controls]) if (cards.length) sections.push({ type: "grid", cards });
  return sections;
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
      ...(hasAis(boat)
        ? { type: "sections", max_columns: 2, sections: aisSections(boat, lang) }
        : { cards: boatCards(boat, lang) }),
    })),
  };
}
