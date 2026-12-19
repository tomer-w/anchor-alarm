// UI strings for the Anchor Watch frontend. Add a language by adding a table with the same keys.
export const STRINGS = {
  en: {
    heatmap: "Heatmap",
    track: "Track",
    both: "Both",
    recenter: "Recenter",
    basemap: "Basemap unavailable",
    noAnchor: "No active watch",
    lastKnown: "last known",
    gpsAsBow: "Using GPS position instead of bow",
    loading: "Loading map…",
    entityNotFound: "Entity {entity} not found",
    sector: "Sector",
    circle: "Circle",
    samples: "{count} pts · {hours} h",
    fallback_no_wind_sensor: "no wind sensor",
    fallback_fixed_bearing_unknown: "fixed bearing unknown",
    fallback_direction_unavailable: "wind direction unavailable",
    fallback_direction_stale: "wind direction stale",
    fallback_speed_unavailable: "wind speed unavailable",
    fallback_speed_stale: "wind speed stale",
    fallback_low_wind: "low wind",
  },
};

/** Pick the best table for a Home Assistant language tag such as "de" or "pt-BR". */
export function language(hass) {
  const tag = (hass && ((hass.locale && hass.locale.language) || hass.language)) || "en";
  if (STRINGS[tag]) return tag;
  const base = tag.split("-")[0];
  return STRINGS[base] ? base : "en";
}

/** Translate a key, falling back to English and then to the key itself. */
export function translate(lang, key, vars = {}) {
  const text = (STRINGS[lang] && STRINGS[lang][key]) || STRINGS.en[key] || key;
  return text.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
}
