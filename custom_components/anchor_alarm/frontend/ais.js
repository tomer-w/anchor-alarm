// AIS nearby vessels for the map card: pure helpers and canvas drawing (testable in node).
import { destination, haversine } from "./geo.js";

export const AIS_FADE_S = 360;
export const AIS_HIDE_S = 600;
export const LABEL_MIN_ZOOM = 17;
export const LABEL_MAX = 30;
export const HIT_PX = 16;
export const VECTOR_MIN_KN = 0.5;
export const VECTOR_MINUTES = 3;
const KNOT_MS = 1852 / 3600;
const RAD = Math.PI / 180;

export const AIS_COLORS = {
  anchored: "#4c6e91",
  moving: "#0c8599",
  track: "rgba(112,72,232,0.7)",
  heat: [112, 72, 232],
  circle: "#5f3dc4",
};

/** Seconds since a target's last report, using the server clock plus time since the response. */
export function targetAge(target, serverNow, receivedAtMs, nowMs) {
  return Math.max(0, serverNow - target.seen + (nowMs - receivedAtMs) / 1000);
}

/** Opacity by report age: live, faded, then hidden. */
export function targetOpacity(age) {
  if (age >= AIS_HIDE_S) return 0;
  if (age >= AIS_FADE_S) return 0.4;
  return 1;
}

export function isAnchored(target) {
  if (target.nav === 1 || target.nav === 5) return true;
  return target.sog !== null && target.sog !== undefined && target.sog <= VECTOR_MIN_KN;
}

/** End of the course vector ([lat, lon]) for a moving target, or null. */
export function vectorEnd(target, minutes = VECTOR_MINUTES) {
  if (!(target.sog > VECTOR_MIN_KN) || target.cog === null || target.cog === undefined) return null;
  return destination(target.lat, target.lon, target.cog, target.sog * KNOT_MS * 60 * minutes);
}

export function labelText(target) {
  return target.name || `AIS …${String(target.mmsi).slice(-3)}`;
}

/** Ids of targets to label: the nearest few at high zoom, and always the selected one. */
export function labelIds(targets, zoom, selectedId, max = LABEL_MAX) {
  const ids = new Set();
  if (zoom >= LABEL_MIN_ZOOM) {
    for (const t of targets) {
      if (ids.size >= max) break;
      ids.add(t.id);
    }
  }
  if (selectedId) ids.add(selectedId);
  return ids;
}

/** Nearest point id within radius pixels of (x, y), or null. */
export function hitTest(points, x, y, radius = HIT_PX) {
  let best = null;
  let bestD = radius * radius;
  for (const p of points) {
    const d = (p.x - x) ** 2 + (p.y - y) ** 2;
    if (d <= bestD) {
      bestD = d;
      best = p.id;
    }
  }
  return best;
}

/** Web Mercator coordinates normalised to [0, 1) (zoom-independent). */
export function mercator(lat, lon) {
  const s = Math.sin(Math.max(-85.05, Math.min(85.05, lat)) * RAD);
  return [(lon + 180) / 360, 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)];
}

/**
 * A fast projector to container pixels for many points: one reference point projected by the
 * map, then a linear transform (Leaflet's own projection per point is too slow for 14k rows).
 */
export function makeProjector(zoom, refLat, refLon, refX, refY) {
  const scale = 256 * 2 ** zoom;
  const [mx, my] = mercator(refLat, refLon);
  const ox = refX - mx * scale;
  const oy = refY - my * scale;
  return (m) => [m[0] * scale + ox, m[1] * scale + oy];
}

/** Incremental copy of the backend's AIS history, trimmed by age like the backend. */
export class AisHistoryBuffer {
  constructor() {
    this.rows = []; // {seq, t, mmsi, m: [mx, my]}
    this.epoch = null;
    this.maxAge = 12 * 3600;
    this.version = 0;
    this._tracks = null;
  }

  get lastSeq() {
    return this.rows.length ? this.rows[this.rows.length - 1].seq : null;
  }

  reset() {
    this.rows = [];
    this.epoch = null;
    this.version += 1;
    this._tracks = null;
  }

  apply(res) {
    if (res.ais_replace || res.ais_epoch !== this.epoch) this.rows = [];
    this.epoch = res.ais_epoch;
    if (res.ais_max_age) this.maxAge = res.ais_max_age;
    for (const [seq, t, mmsi, lat, lon] of res.ais_samples || []) {
      this.rows.push({ seq, t, mmsi, m: mercator(lat, lon) });
    }
    if (this.rows.length) {
      const cutoff = this.rows[this.rows.length - 1].t - this.maxAge;
      if (this.rows[0].t < cutoff) this.rows = this.rows.filter((r) => r.t >= cutoff);
    }
    if (res.ais_replace || (res.ais_samples && res.ais_samples.length)) {
      this.version += 1;
      this._tracks = null;
    }
  }

  /** Rows grouped per boat (by MMSI), each oldest first. */
  tracks() {
    if (!this._tracks) {
      const map = new Map();
      for (const r of this.rows) {
        if (!map.has(r.mmsi)) map.set(r.mmsi, []);
        map.get(r.mmsi).push(r);
      }
      this._tracks = map;
    }
    return this._tracks;
  }
}

/**
 * Draw AIS history (heatmap and/or tracks). Heatmap points are culled to the view and
 * de-duplicated on a `cell`-pixel grid, so cost follows the visible area, not the row count.
 * Returns the number of heat sprites drawn.
 */
export function drawAisHistory(ctx, history, project, size, mode, sprite, hidden = new Set(), cell = 2) {
  let drawn = 0;
  if (mode !== "track" && sprite) {
    const { r, canvas } = sprite;
    const seen = new Set();
    for (const row of history.rows) {
      if (hidden.has(row.mmsi)) continue;
      const [x, y] = project(row.m);
      if (x < -r || y < -r || x > size.x + r || y > size.y + r) continue;
      const key = Math.floor(x / cell) * 100003 + Math.floor(y / cell);
      if (seen.has(key)) continue;
      seen.add(key);
      ctx.drawImage(canvas, x - r, y - r);
      drawn += 1;
    }
  }
  if (mode !== "heatmap") {
    ctx.save();
    ctx.strokeStyle = AIS_COLORS.track;
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    for (const [mmsi, rows] of history.tracks()) {
      if (hidden.has(mmsi) || rows.length < 2) continue;
      rows.forEach((row, i) => {
        const [x, y] = project(row.m);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
    }
    ctx.stroke();
    ctx.restore();
  }
  return drawn;
}

function hull(ctx, x, y, headingDeg, lengthPx) {
  const l = Math.max(14, lengthPx);
  const b = Math.max(6, l * 0.35);
  const pts = [
    [0, -l / 2],
    [b / 2, -l / 6],
    [b / 2, l / 2],
    [-b / 2, l / 2],
    [-b / 2, -l / 6],
  ];
  const a = headingDeg * RAD;
  const cos = Math.cos(a);
  const sin = Math.sin(a);
  ctx.beginPath();
  pts.forEach(([px, py], i) => {
    const rx = x + px * cos - py * sin;
    const ry = y + px * sin + py * cos;
    if (i === 0) ctx.moveTo(rx, ry);
    else ctx.lineTo(rx, ry);
  });
  ctx.closePath();
}

/** True when an estimated circle {lat, lon, r} reaches into our zone {latitude, longitude, radius}. */
export function circleOverlapsZone(circle, zone) {
  if (!circle || !zone || !(zone.radius > 0)) return false;
  return haversine(circle.lat, circle.lon, zone.latitude, zone.longitude) < circle.r + zone.radius;
}

/** Draw estimated swing circles (dashed) and footprints (dotted). Items: {x, y, rPx, kind, overlap, opacity}. */
export function drawAisCircles(ctx, items) {
  ctx.save();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = AIS_COLORS.circle;
  ctx.fillStyle = AIS_COLORS.circle;
  for (const it of items) {
    if (it.opacity <= 0 || !(it.rPx > 0.5)) continue;
    ctx.beginPath();
    ctx.arc(it.x, it.y, it.rPx, 0, 2 * Math.PI);
    if (it.overlap) {
      ctx.globalAlpha = 0.12 * it.opacity;
      ctx.fill();
    }
    ctx.globalAlpha = 0.8 * it.opacity;
    ctx.setLineDash(it.kind === "swing" ? [6, 4] : [2, 4]);
    ctx.stroke();
  }
  ctx.restore();
}

/**
 * Draw AIS targets. Each item: {target, x, y, opacity, lengthPx, vector: [x, y] | null,
 * label: string | null, selected}. Returns hit points for tap selection.
 */
export function drawAisTargets(ctx, items) {
  const points = [];
  ctx.save();
  ctx.lineWidth = 1.5;
  ctx.font = "11px sans-serif";
  for (const it of items) {
    if (it.opacity <= 0) continue;
    const t = it.target;
    const color = isAnchored(t) ? AIS_COLORS.anchored : AIS_COLORS.moving;
    ctx.globalAlpha = it.opacity;
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    if (it.vector) {
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(it.x, it.y);
      ctx.lineTo(it.vector[0], it.vector[1]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (t.hdg !== null && t.hdg !== undefined) {
      hull(ctx, it.x, it.y, t.hdg, it.lengthPx);
      ctx.fill();
      ctx.strokeStyle = it.selected ? "#000" : "#fff";
      ctx.stroke();
    } else {
      ctx.beginPath();
      ctx.arc(it.x, it.y, 5, 0, 2 * Math.PI);
      ctx.fill();
      ctx.strokeStyle = it.selected ? "#000" : "#fff";
      ctx.stroke();
    }
    if (it.label) {
      ctx.fillStyle = "rgba(0,0,0,0.75)";
      ctx.fillText(it.label, it.x + 9, it.y - 9);
    }
    points.push({ id: t.id, x: it.x, y: it.y });
  }
  ctx.restore();
  return points;
}
