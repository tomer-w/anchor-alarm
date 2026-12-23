// AIS nearby vessels for the map card: pure helpers and canvas drawing (testable in node).
// Imported with this module's own ?v= so an upgrade never pairs it with a cached old geo.js.
const { destination, haversine } = await import(`./geo.js${new URL(import.meta.url).search}`);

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
const LABEL_CHAR_PX = 6.5;
const LABEL_OFFSET_PX = 9;
const FIT_MARGIN_PX = 28;

/**
 * Points that must be on screen to show boats whole: each position, its hull reach and the
 * north/east/south/west extremes of its swing circle. Returns [[lat, lon], ...].
 */
export function fitExtent(targets) {
  const points = [];
  for (const t of targets) {
    points.push([t.lat, t.lon]);
    const reach = Math.max(8, (t.len || 0) / 2);
    for (const brg of [0, 90, 180, 270]) points.push(destination(t.lat, t.lon, brg, reach));
    const c = t.circle;
    if (c && c.r > 0) for (const brg of [0, 90, 180, 270]) points.push(destination(c.lat, c.lon, brg, c.r));
  }
  return points;
}

/**
 * Pixel padding around fitted boats: room for labels (drawn up and to the right of each boat)
 * plus a comfortable margin, capped to a share of the map so a phone keeps most of its width.
 * Returns {topLeft: [x, y], bottomRight: [x, y]}.
 */
export function fitPadding(targets, width, height) {
  const longest = targets.reduce((m, t) => Math.max(m, Math.min(24, labelText(t).length)), 0);
  const labelW = longest ? LABEL_OFFSET_PX + longest * LABEL_CHAR_PX : 0;
  const capX = Math.max(FIT_MARGIN_PX, width * 0.3);
  const capY = Math.max(FIT_MARGIN_PX, height * 0.2);
  return {
    topLeft: [FIT_MARGIN_PX, Math.min(capY, FIT_MARGIN_PX + (longest ? 20 : 0))],
    bottomRight: [Math.min(capX, FIT_MARGIN_PX + labelW), FIT_MARGIN_PX],
  };
}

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

/**
 * Which boats' history to skip in each pass. Shown boats draw at full strength; boats that left
 * range or went silent draw dimmed; boats in range but hidden by the display cap are not drawn,
 * so the map never has history blobs without a marker.
 * Returns {hideForLive, hideForDimmed}: the `hidden` sets for the full and the dimmed pass.
 */
export function historyLayers(historyMmsis, shownMmsis, capped = new Set()) {
  const shown = new Set(shownMmsis);
  const hideForLive = new Set();
  const hideForDimmed = new Set(shown);
  for (const m of historyMmsis) {
    if (!shown.has(m)) hideForLive.add(m);
    if (capped.has(m)) hideForDimmed.add(m);
  }
  return { hideForLive, hideForDimmed };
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
  if (mode !== "heatmap") drawAisTracks(ctx, history, project, hidden);
  return drawn;
}

export const TRACK_BANDS = 6;

/**
 * Draw each boat's track as a thick line that fades with age: newest opaque, 12 h old faint.
 * Segments are batched into TRACK_BANDS age bands, so the cost is a few strokes, not one per row.
 */
export function drawAisTracks(ctx, history, project, hidden = new Set()) {
  const rows = history.rows;
  if (rows.length < 2) return;
  const newest = rows[rows.length - 1].t;
  const maxAge = history.maxAge || 12 * 3600;
  const bands = Array.from({ length: TRACK_BANDS }, () => []);
  for (const [mmsi, track] of history.tracks()) {
    if (hidden.has(mmsi) || track.length < 2) continue;
    let prev = project(track[0].m);
    for (let i = 1; i < track.length; i += 1) {
      const p = project(track[i].m);
      const age = Math.min(1, Math.max(0, (newest - track[i].t) / maxAge));
      bands[Math.min(TRACK_BANDS - 1, Math.floor(age * TRACK_BANDS))].push(prev[0], prev[1], p[0], p[1]);
      prev = p;
    }
  }
  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const base = ctx.globalAlpha;
  for (const [width, style] of [
    [5, "rgba(255,255,255,0.7)"],
    [2.5, AIS_COLORS.track],
  ]) {
    ctx.lineWidth = width;
    ctx.strokeStyle = style;
    bands.forEach((segs, band) => {
      if (!segs.length) return;
      ctx.globalAlpha = base * (1 - (band / TRACK_BANDS) * 0.8);
      ctx.beginPath();
      for (let i = 0; i < segs.length; i += 4) {
        ctx.moveTo(segs[i], segs[i + 1]);
        ctx.lineTo(segs[i + 2], segs[i + 3]);
      }
      ctx.stroke();
    });
  }
  ctx.restore();
}

/** Heat palette: density (0-255 alpha) to colour, blue for a little time, red for a lot. */
export function heatPalette() {
  const stops = [
    [0, [77, 171, 247]],
    [0.45, [255, 212, 59]],
    [1, [240, 62, 62]],
  ];
  const lut = new Uint8ClampedArray(256 * 4);
  for (let a = 0; a < 256; a += 1) {
    const v = a / 255;
    let i = 0;
    while (i < stops.length - 2 && v > stops[i + 1][0]) i += 1;
    const [v0, c0] = stops[i];
    const [v1, c1] = stops[i + 1];
    const f = Math.min(1, Math.max(0, (v - v0) / (v1 - v0)));
    for (let k = 0; k < 3; k += 1) lut[a * 4 + k] = c0[k] + f * (c1[k] - c0[k]);
    lut[a * 4 + 3] = a ? Math.min(200, 40 + a * 1.6) : 0;
  }
  return lut;
}

/** Recolour an alpha-only density image in place with a palette from heatPalette(). */
export function colorizeHeat(data, lut) {
  for (let i = 0; i < data.length; i += 4) {
    const a = data[i + 3] * 4;
    data[i] = lut[a];
    data[i + 1] = lut[a + 1];
    data[i + 2] = lut[a + 2];
    data[i + 3] = lut[a + 3];
  }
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

/** Stroke style of a swing circle: a rode-based guess is dotted; a fitted one is dashed and solid. */
export function circleStyle(kind, conf) {
  const c = Number.isFinite(conf) ? Math.min(1, Math.max(0, conf)) : 1;
  if (kind === "guess") return { dash: [2, 4], alpha: 0.6 + 0.3 * c };
  return { dash: [6, 4], alpha: 0.95 };
}

/** Popup wording: guessed from our rode, refining from its track, or fitted from its track. */
export function circleTextKey(circle) {
  if (circle.kind !== "guess") return "aisSwing";
  return circle.conf > 0 ? "aisRefining" : "aisGuess";
}

/** Draw swing circles over a white halo so they read on any basemap. Items: {x, y, rPx, kind, conf, overlap, opacity}. */
export function drawAisCircles(ctx, items) {
  ctx.save();
  ctx.lineCap = "round";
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
    ctx.setLineDash(style.dash);
    ctx.globalAlpha = 0.75 * it.opacity;
    ctx.strokeStyle = "#fff";
    ctx.lineWidth = 4.5;
    ctx.stroke();
    ctx.globalAlpha = style.alpha * it.opacity;
    ctx.strokeStyle = AIS_COLORS.circle;
    ctx.lineWidth = 2.5;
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
  const labels = [];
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
    if (it.label) labels.push(it);
    points.push({ id: t.id, x: it.x, y: it.y });
  }
  // Labels last, over a white halo, so no circle, vector or other hull crosses the text.
  ctx.setLineDash([]);
  ctx.lineJoin = "round";
  ctx.lineWidth = 3;
  ctx.strokeStyle = "rgba(255,255,255,0.9)";
  ctx.fillStyle = "rgba(0,0,0,0.85)";
  for (const it of labels) {
    ctx.globalAlpha = it.opacity;
    ctx.strokeText(it.label, it.x + 9, it.y - 9);
    ctx.fillText(it.label, it.x + 9, it.y - 9);
  }
  ctx.restore();
  return points;
}
