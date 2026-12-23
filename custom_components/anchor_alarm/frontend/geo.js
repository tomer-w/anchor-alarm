// Pure geometry helpers shared by the map card (mirrors geometry.py / zone.py).
export const EARTH_RADIUS_M = 6371008.8;
const RAD = Math.PI / 180;

export const normalizeBearing = (deg) => {
  const v = deg % 360;
  return v < 0 ? v + 360 : v;
};

export const angleDiff = (a, b) => {
  let d = normalizeBearing(a - b);
  if (d > 180) d = 360 - d;
  return d;
};

export function haversine(lat1, lon1, lat2, lon2) {
  const p1 = lat1 * RAD;
  const p2 = lat2 * RAD;
  const dp = p2 - p1;
  const dl = (lon2 - lon1) * RAD;
  let h = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  h = Math.min(1, Math.max(0, h));
  return 2 * EARTH_RADIUS_M * Math.asin(Math.sqrt(h));
}

export function destination(lat, lon, bearing, distance) {
  const d = distance / EARTH_RADIUS_M;
  const t = bearing * RAD;
  const p1 = lat * RAD;
  const l1 = lon * RAD;
  let sinP2 = Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(t);
  sinP2 = Math.min(1, Math.max(-1, sinP2));
  const p2 = Math.asin(sinP2);
  const y = Math.sin(t) * Math.sin(d) * Math.cos(p1);
  const x = Math.cos(d) - Math.sin(p1) * sinP2;
  const l2 = l1 + Math.atan2(y, x);
  let lon2 = l2 / RAD;
  lon2 = ((((lon2 + 180) % 360) + 360) % 360) - 180;
  return [p2 / RAD, lon2];
}

export function isSector(zone) {
  return (
    zone &&
    zone.shape === "wind_shaped" &&
    zone.axis !== null &&
    zone.axis !== undefined &&
    zone.half_angle < 180 &&
    zone.inner_radius < zone.radius
  );
}

function arc(lat, lon, radius, from, to, step) {
  const pts = [];
  const span = to - from;
  const n = Math.max(2, Math.ceil(Math.abs(span) / step));
  for (let i = 0; i <= n; i += 1) {
    pts.push(destination(lat, lon, from + (span * i) / n, radius));
  }
  return pts;
}

// Exterior outline of the effective zone as [lat, lon] vertices (closed ring, no repeat).
export function zoneOutline(zone, stepDeg = 3) {
  const { latitude: lat, longitude: lon, radius } = zone;
  if (!isSector(zone)) {
    return arc(lat, lon, radius, 0, 360, stepDeg).slice(0, -1);
  }
  const a = zone.axis;
  const h = zone.half_angle;
  const r = zone.inner_radius;
  const outer = arc(lat, lon, radius, a - h, a + h, stepDeg);
  const inner = r > 0 ? arc(lat, lon, r, a + h, a + 360 - h, stepDeg) : [[lat, lon]];
  return [...outer, ...inner];
}

// Inner protected disk outline (sector mode only).
export function innerDisk(zone, stepDeg = 5) {
  if (!isSector(zone) || zone.inner_radius <= 0) return null;
  return arc(zone.latitude, zone.longitude, zone.inner_radius, 0, 360, stepDeg).slice(0, -1);
}

// Matches zone.py contains()
export function contains(zone, lat, lon) {
  const rng = haversine(zone.latitude, zone.longitude, lat, lon);
  if (rng > zone.radius) return false;
  if (!isSector(zone) || rng === 0) return true;
  if (rng <= zone.inner_radius) return true;
  const y = Math.sin((lon - zone.longitude) * RAD) * Math.cos(lat * RAD);
  const x =
    Math.cos(zone.latitude * RAD) * Math.sin(lat * RAD) -
    Math.sin(zone.latitude * RAD) * Math.cos(lat * RAD) * Math.cos((lon - zone.longitude) * RAD);
  const brg = normalizeBearing(Math.atan2(y, x) / RAD);
  return angleDiff(brg, zone.axis) <= zone.half_angle;
}

// Web Mercator ground resolution (metres per CSS pixel) at a latitude and zoom.
// Analytic on purpose: Leaflet's latLngToContainerPoint rounds to whole pixels, which
// collapses short distances to 0 px at low zoom.
export function metersPerPixel(lat, zoom) {
  return (40075016.686 * Math.max(0.01, Math.cos(lat * RAD))) / (256 * 2 ** zoom);
}

/**
 * Where an overlay drawn at `drawnAt` ({latlng of its top-left corner, zoom}) must sit now, as a
 * layer-point offset and scale, so it stays on the map until it is redrawn: like Leaflet's own
 * canvas renderer. With `center`, for a zoom animation that is about to run (Leaflet's `zoomanim`).
 */
export function overlayPlacement(map, drawnAt, zoom, center) {
  const pos = center
    ? map._latLngToNewLayerPoint(drawnAt.latlng, zoom, center)
    : map.latLngToLayerPoint(drawnAt.latlng);
  return { pos, scale: map.getZoomScale(zoom, drawnAt.zoom) };
}

const GRID_STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000];
const MIN_GRID_PX = 24;
export const FOOT_M = 0.3048;

// Grid spacing for the no-basemap graticule: {step (in the display unit), unit, px}, or null when
// even the largest step would be denser than MIN_GRID_PX (so the line count is bounded by size/24).
export function gridSpacing(mpp, targetPx = 80, imperial = false) {
  if (!(mpp > 0) || !Number.isFinite(mpp)) return null;
  const unitM = imperial ? FOOT_M : 1;
  const step = GRID_STEPS.find((s) => (s * unitM) / mpp >= targetPx) || GRID_STEPS[GRID_STEPS.length - 1];
  const px = (step * unitM) / mpp;
  return px >= MIN_GRID_PX ? { step, unit: imperial ? "ft" : "m", px } : null;
}

export const LEVEL_COLORS = {
  off: "#808080",
  ok: "#2e9e44",
  warning: "#f08c00",
  critical: "#e03131",
};
