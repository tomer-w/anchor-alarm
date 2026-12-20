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
    grid: "grid {step} {unit}",
    fallback_no_wind_sensor: "no wind sensor",
    fallback_fixed_bearing_unknown: "fixed bearing unknown",
    fallback_direction_unavailable: "wind direction unavailable",
    fallback_direction_stale: "wind direction stale",
    fallback_speed_unavailable: "wind speed unavailable",
    fallback_speed_stale: "wind speed stale",
    fallback_low_wind: "low wind",
    loadFailed: "Map failed to load: {error}. Reload the page to retry.",
    entityRequired: "entity (the boat's anchor location sensor) is required",
    cardName: "Anchor zone map",
    cardDescription: "Safe zone (circle or wind-shaped sector), boat heading, track and heatmap.",
    dashboardTitle: "Anchor Watch",
    dashboardDescription: "Smart Anchor Alarm: map, safe zone, alarms and controls for each boat.",
    boat: "Boat",
    status: "Status",
    safeZone: "Safe zone",
    alarms: "Alarms",
    noBoats:
      "No Smart Anchor Alarm boats are visible. Add one under **Settings → Devices & services → Add integration → Smart Anchor Alarm**, then reload this page.",
  },
  de: {
    heatmap: "Heatmap",
    track: "Spur",
    both: "Beides",
    recenter: "Zentrieren",
    basemap: "Basiskarte nicht verfügbar",
    noAnchor: "Keine aktive Wache",
    lastKnown: "zuletzt bekannt",
    gpsAsBow: "GPS-Position statt Bug verwendet",
    loading: "Karte wird geladen…",
    entityNotFound: "Entität {entity} nicht gefunden",
    sector: "Sektor",
    circle: "Kreis",
    samples: "{count} Pkt. · {hours} h",
    grid: "Raster {step} {unit}",
    fallback_no_wind_sensor: "kein Windsensor",
    fallback_fixed_bearing_unknown: "feste Peilung unbekannt",
    fallback_direction_unavailable: "Windrichtung nicht verfügbar",
    fallback_direction_stale: "Windrichtung veraltet",
    fallback_speed_unavailable: "Windgeschwindigkeit nicht verfügbar",
    fallback_speed_stale: "Windgeschwindigkeit veraltet",
    fallback_low_wind: "schwacher Wind",
    loadFailed: "Karte konnte nicht geladen werden: {error}. Lade die Seite neu, um es erneut zu versuchen.",
    entityRequired: "entity (der Ankerpositionssensor des Boots) ist erforderlich",
    cardName: "Ankerzonen-Karte",
    cardDescription: "Sicherheitszone (Kreis oder Windsektor), Steuerkurs des Boots, Spur und Heatmap.",
    dashboardTitle: "Ankerwache",
    dashboardDescription: "Smart Anchor Alarm: Karte, Sicherheitszone, Alarme und Steuerung für jedes Boot.",
    boat: "Boot",
    status: "Status",
    safeZone: "Sicherheitszone",
    alarms: "Alarme",
    noBoats: "Keine Boote von Smart Anchor Alarm sichtbar. Füge eines unter **Einstellungen → Geräte & Dienste → Integration hinzufügen → Smart Anchor Alarm** hinzu und lade diese Seite dann neu.",
  },
  fr: {
    heatmap: "Carte de densité",
    track: "Trace",
    both: "Les deux",
    recenter: "Recentrer",
    basemap: "Fond de carte indisponible",
    noAnchor: "Aucune veille active",
    lastKnown: "dernière connue",
    gpsAsBow: "Position GPS utilisée à la place de l'étrave",
    loading: "Chargement de la carte…",
    entityNotFound: "Entité {entity} introuvable",
    sector: "Secteur",
    circle: "Cercle",
    samples: "{count} pts · {hours} h",
    grid: "grille {step} {unit}",
    fallback_no_wind_sensor: "aucun capteur de vent",
    fallback_fixed_bearing_unknown: "relèvement fixe inconnu",
    fallback_direction_unavailable: "direction du vent indisponible",
    fallback_direction_stale: "direction du vent obsolète",
    fallback_speed_unavailable: "vitesse du vent indisponible",
    fallback_speed_stale: "vitesse du vent obsolète",
    fallback_low_wind: "vent faible",
    loadFailed: "Échec du chargement de la carte : {error}. Rechargez la page pour réessayer.",
    entityRequired: "entity (le capteur de position de l'ancre du bateau) est obligatoire",
    cardName: "Carte de la zone de mouillage",
    cardDescription: "Zone de sécurité (cercle ou secteur orienté au vent), cap du bateau, trace et carte de densité.",
    dashboardTitle: "Veille au mouillage",
    dashboardDescription: "Smart Anchor Alarm : carte, zone de sécurité, alarmes et commandes pour chaque bateau.",
    boat: "Bateau",
    status: "État",
    safeZone: "Zone de sécurité",
    alarms: "Alarmes",
    noBoats: "Aucun bateau Smart Anchor Alarm n'est visible. Ajoutez-en un via **Paramètres → Appareils et services → Ajouter une intégration → Smart Anchor Alarm**, puis rechargez cette page.",
  },
  nl: {
    heatmap: "Heatmap",
    track: "Track",
    both: "Beide",
    recenter: "Centreren",
    basemap: "Basiskaart niet beschikbaar",
    noAnchor: "Geen actieve ankerwacht",
    lastKnown: "laatst bekend",
    gpsAsBow: "GPS-positie gebruikt in plaats van boeg",
    loading: "Kaart laden…",
    entityNotFound: "Entiteit {entity} niet gevonden",
    sector: "Sector",
    circle: "Cirkel",
    samples: "{count} ptn · {hours} u",
    grid: "raster {step} {unit}",
    fallback_no_wind_sensor: "geen windsensor",
    fallback_fixed_bearing_unknown: "vaste peiling onbekend",
    fallback_direction_unavailable: "windrichting niet beschikbaar",
    fallback_direction_stale: "windrichting verouderd",
    fallback_speed_unavailable: "windsnelheid niet beschikbaar",
    fallback_speed_stale: "windsnelheid verouderd",
    fallback_low_wind: "weinig wind",
    loadFailed: "Kaart kon niet worden geladen: {error}. Herlaad de pagina om het opnieuw te proberen.",
    entityRequired: "entity (de ankerlocatiesensor van de boot) is verplicht",
    cardName: "Kaart ankerzone",
    cardDescription: "Veilige zone (cirkel of windgevormde sector), koers van de boot, track en heatmap.",
    dashboardTitle: "Ankerwacht",
    dashboardDescription: "Smart Anchor Alarm: kaart, veilige zone, alarmen en bediening voor elke boot.",
    boat: "Boot",
    status: "Status",
    safeZone: "Veilige zone",
    alarms: "Alarmen",
    noBoats: "Er zijn geen Smart Anchor Alarm-boten zichtbaar. Voeg er een toe via **Instellingen → Apparaten & diensten → Integratie toevoegen → Smart Anchor Alarm** en herlaad daarna deze pagina.",
  },
};

/** Pick the best table for a language tag such as "de" or "pt-BR". */
export function pickLanguage(tag) {
  const value = tag || "en";
  if (STRINGS[value]) return value;
  const base = value.split("-")[0].toLowerCase();
  return STRINGS[base] ? base : "en";
}

/** The Home Assistant user's language. */
export function language(hass) {
  return pickLanguage(hass && ((hass.locale && hass.locale.language) || hass.language));
}

/** The page language, for registrations that run before hass is available. */
export function pageLanguage() {
  const doc = typeof document !== "undefined" ? document.documentElement.lang : "";
  const nav = typeof navigator !== "undefined" ? navigator.language : "";
  return pickLanguage(doc || nav);
}

/** Translate a key, falling back to English and then to the key itself. */
export function translate(lang, key, vars = {}) {
  const text = (STRINGS[lang] && STRINGS[lang][key]) || STRINGS.en[key] || key;
  return text.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
}
