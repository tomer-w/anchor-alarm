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

// Default map fit: the closest live neighbours.
export const FIT_MAX_M = 200;
export const FIT_COUNT = 3;

/** Live targets the default map view should include: the nearest few within FIT_MAX_M. */
export function fitTargets(targets, ageOf, maxM = FIT_MAX_M, count = FIT_COUNT) {
  return targets
    .filter((t) => t.dist !== null && t.dist !== undefined && t.dist <= maxM && ageOf(t) < AIS_FADE_S)
    .sort((a, b) => a.dist - b.dist)
    .slice(0, count);
}

/**
 * Header chip for the AIS state: warnings first (alert), else how many boats are in range.
 * Returns {key, vars, alert} for translation, or null when there is nothing to show.
 */
export function statusChip(ais) {
  const warnings = ais.warnings || {};
  if (warnings.ais_neighbour_drag) return { key: "aisChipDrag", vars: {}, alert: true };
  if (warnings.ais_proximity) return { key: "aisChipClose", vars: { count: warnings.ais_proximity }, alert: true };
  const count = ais.inRange ?? ais.targets.length;
  return { key: count ? "aisChipCount" : "aisChipNone", vars: { count }, alert: false };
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

/** Heat sprite radius in pixels: at least 3, at most `maxPx`, whatever the zoom. */
export function spriteRadius(radiusPx, maxPx) {
  const r = Number.isFinite(radiusPx) ? Math.round(radiusPx) : 3;
  return Math.min(maxPx, Math.max(3, r));
}

/**
 * Draw a heat sprite at each [x, y] point inside the box, once per `cell`-pixel grid cell
 * (every point when `cell` is 0). Returns the number of sprites drawn.
 */
export function drawHeatPoints(ctx, points, sprite, minX, minY, maxX, maxY, cell = 2) {
  const { r, canvas } = sprite;
  const seen = new Set();
  let drawn = 0;
  for (const [x, y] of points) {
    if (x < minX - r || y < minY - r || x > maxX + r || y > maxY + r) continue;
    if (cell > 0) {
      const key = Math.floor(x / cell) * 100003 + Math.floor(y / cell);
      if (seen.has(key)) continue;
      seen.add(key);
    }
    ctx.drawImage(canvas, x - r, y - r);
    drawn += 1;
  }
  return drawn;
}

/**
 * Draw AIS history (heatmap and/or tracks). Heatmap points are culled to the view and
 * de-duplicated on a `cell`-pixel grid, so cost follows the visible area, not the row count.
 * Returns the number of heat sprites drawn.
 */
export function drawAisHistory(ctx, history, project, size, mode, sprite, hidden = new Set(), cell = 2) {
  let drawn = 0;
  if (mode !== "track" && sprite) {
    const points = [];
    for (const row of history.rows) {
      if (!hidden.has(row.mmsi)) points.push(project(row.m));
    }
    drawn = drawHeatPoints(ctx, points, sprite, 0, 0, size.x, size.y, cell);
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

/** Stroke style of a swing circle: a rode-based guess is dotted and light; a fitted one is dashed. */
export function circleStyle(kind, conf) {
  const c = Number.isFinite(conf) ? Math.min(1, Math.max(0, conf)) : 1;
  if (kind === "guess") return { dash: [2, 4], alpha: 0.35 + 0.35 * c };
  return { dash: [6, 4], alpha: 0.8 };
}

/** Draw swing circles: guesses dotted and light, fitted estimates dashed. Items: {x, y, rPx, kind, conf, overlap, opacity}. */
export function drawAisCircles(ctx, items) {
  ctx.save();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = AIS_COLORS.circle;
  ctx.fillStyle = AIS_COLORS.circle;
  for (const it of items) {
    if (it.opacity <= 0 || !(it.rPx > 0.5)) continue;
    const style = circleStyle(it.kind, it.conf);
    ctx.beginPath();
    ctx.arc(it.x, it.y, it.rPx, 0, 2 * Math.PI);
    if (it.overlap) {
      ctx.globalAlpha = 0.15 * style.alpha * it.opacity;
      ctx.fill();
    }
    ctx.globalAlpha = style.alpha * it.opacity;
    ctx.setLineDash(style.dash);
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
