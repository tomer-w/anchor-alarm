// Zone map card implementation (lazy-loaded). Draws the effective safe zone exactly
// from the backend's parametric descriptor, plus boat/heading, track and heatmap.
// Imports reuse this module's ?v= query so every asset is cached per release.
const VERSION_QUERY = new URL(import.meta.url).search;
const [
  L,
  { LEVEL_COLORS, destination, gridSpacing, innerDisk, metersPerPixel, overlayPlacement, zoneOutline },
  { language, translate },
  AIS,
] = await Promise.all([
  import(`./leaflet/leaflet.esm.min.js${VERSION_QUERY}`),
  import(`./geo.js${VERSION_QUERY}`),
  import(`./i18n.js${VERSION_QUERY}`),
  import(`./ais.js${VERSION_QUERY}`),
]);

const CSS_URL = new URL(`./leaflet/leaflet.css${VERSION_QUERY}`, import.meta.url).href;
const FETCH_MIN_INTERVAL_MS = 1000;
const POLL_MS = 5000;
const TOKEN_REFRESH_MS = 20 * 60 * 1000;
const HEAT_RADIUS_M = 4;
// AIS boats wander tens of metres, so their density blobs are wider than our own GPS heat.
const AIS_HEAT_RADIUS_M = 8;
const AIS_HEAT_MIN_PX = 6;
// A heat blob never grows beyond this on screen: large sprites drawn per sample stall the page.
const HEAT_MAX_PX = 40;
// The cached heat layer is used up to this size per side; beyond it, draw the visible part directly.
const HEAT_CACHE_MAX_PX = 2048;
const MAX_ZOOM = 19;
const MODES = ["heatmap", "track", "both"];

const STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; height: 100%; display: flex; flex-direction: column; }
  .head { display: flex; align-items: center; gap: 8px; padding: 8px 12px; flex-wrap: wrap; }
  .title { font-weight: 500; flex: 1; }
  .badge { padding: 2px 8px; border-radius: 10px; color: #fff; font-size: 12px; text-transform: uppercase; }
  .chip { padding: 2px 8px; border-radius: 10px; font-size: 12px; border: 1px solid var(--divider-color, #ccc);
    color: var(--secondary-text-color); }
  .chip.alert { background: var(--warning-color, #f08c00); border-color: transparent; color: #fff; }
  /* flex-basis auto keeps the configured height; flex-grow still fills a fixed-height grid cell. */
  .map { position: relative; flex: 1 0 auto; min-height: 320px; height: 400px; background: #dfe7ee; }
  .overlay { position: absolute; left: 0; top: 0; pointer-events: none; }
  .bar { display: flex; gap: 4px; padding: 6px 12px; align-items: center; flex-wrap: wrap; font-size: 12px; }
  .bar button { font: inherit; border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff);
    color: var(--primary-text-color); border-radius: 6px; padding: 2px 8px; cursor: pointer; }
  .bar button.on { background: var(--primary-color, #03a9f4); color: #fff; }
  .info { color: var(--secondary-text-color); margin-left: auto; text-align: right; }
  .warn { color: var(--warning-color, #f08c00); }
  .err { padding: 16px; color: var(--error-color, #e03131); }
  .loading { position: absolute; inset: 0; z-index: 440; display: flex; align-items: center; justify-content: center;
    gap: 8px; color: var(--secondary-text-color); background: var(--secondary-background-color, #eef2f5);
    pointer-events: none; transition: opacity 0.3s; }
  .loading.done { opacity: 0; }
`;

export class AnchorZoneMap {
  constructor(host) {
    this.host = host;
    this.root = host.shadowRoot || host.attachShadow({ mode: "open" });
    this.root.innerHTML = `<link rel="stylesheet" href="${CSS_URL}"><style>${STYLE}</style>
      <ha-card><div class="head"><span class="title"></span><span class="chip" hidden></span><span class="badge"></span></div>
      <div class="map"><canvas class="overlay"></canvas><div class="loading"></div></div>
      <div class="bar"></div></ha-card>`;
    this.mapEl = this.root.querySelector(".map");
    this.canvas = this.root.querySelector(".overlay");
    this.bar = this.root.querySelector(".bar");
    this.titleEl = this.root.querySelector(".title");
    this.badgeEl = this.root.querySelector(".badge");
    this.chipEl = this.root.querySelector(".chip");
    this.loadingEl = this.root.querySelector(".loading");
    this.lang = "en";
    this.loadingEl.textContent = this.t("loading");
    this.mode = "both";
    this.samples = [];
    this.data = null;
    this.sessionId = null;
    this.lastFetch = 0;
    this.fitted = null;
    this.tilesOk = false;
    this.ais = null; // {targets, rev, status, now, receivedAt, names}
    this.aisHistory = new AIS.AisHistoryBuffer();
    this.aisPoints = [];
    this.selectedAis = null;
    this.showAis = true;
    this.renderBar();
  }

  aisStorageKey() {
    return `anchor_alarm.ais.${this.config ? this.config.entity : ""}`;
  }

  setShowAis(value) {
    this.showAis = value;
    try {
      localStorage.setItem(this.aisStorageKey(), value ? "1" : "0");
    } catch (_err) {
      // Private mode or storage disabled: keep the choice for this page only.
    }
  }

  t(key, vars) {
    return translate(this.lang, key, vars);
  }

  setConfig(config) {
    this.config = config;
    if (config.history_mode && MODES.includes(config.history_mode)) this.mode = config.history_mode;
    this.titleEl.textContent = config.title || "";
    const height = Number(config.map_height);
    this.mapEl.style.height = Number.isFinite(height) && height >= 200 ? `${Math.min(height, 1200)}px` : "";
    this.showAis = config.show_ais !== false;
    try {
      const stored = localStorage.getItem(this.aisStorageKey());
      if (stored !== null) this.showAis = stored === "1";
    } catch (_err) {
      // Storage unavailable: use the card default.
    }
  }

  set hass(hass) {
    this._hass = hass;
    const lang = language(hass);
    if (lang !== this.lang) {
      this.lang = lang;
      this.loadingEl.textContent = this.t("loading");
      this.renderBar();
    }
    const state = hass.states[this.config.entity];
    if (!state) {
      if (!this.entityMissing) console.debug("[anchor_alarm] Map entity unavailable");
      this.entityMissing = true;
      const err = document.createElement("div");
      err.className = "err";
      err.textContent = this.t("entityNotFound", { entity: this.config.entity });
      this.mapEl.replaceChildren(err);
      return;
    }
    this.entityMissing = false;
    this.state = state;
    const attrs = state.attributes;
    if (!this.map) {
      // Start centred on the zone/anchor from the entity, never on a world view.
      const hasPos = attrs.latitude !== undefined && attrs.longitude !== undefined && attrs.latitude !== null;
      this.initMap(hasPos ? [attrs.latitude, attrs.longitude] : null);
      if (attrs.zone) {
        // Provisional data until the first map_positions response replaces it.
        this.data = {
          zone: attrs.zone,
          effective_shape: attrs.effective_shape,
          anchor: { latitude: attrs.latitude, longitude: attrs.longitude },
        };
        this.fitView();
        this.fitted = null;
        this.renderBar();
        this.draw();
      }
    }
    const level = attrs.level || "off";
    this.badgeEl.textContent = level;
    this.badgeEl.style.background = LEVEL_COLORS[level] || LEVEL_COLORS.off;
    const key = `${attrs.session_id}|${attrs.revision}|${level}|${state.last_updated}`;
    if (key !== this.lastKey) {
      this.lastKey = key;
      this.scheduleFetch(true);
    } else {
      this.scheduleFetch(false);
    }
  }

  connected() {
    if (this.map) setTimeout(() => this.map.invalidateSize(), 0);
    this.startPolling();
  }

  disconnected() {
    clearInterval(this.poll);
    this.poll = null;
  }

  startPolling() {
    if (!this.poll) this.poll = setInterval(() => this.scheduleFetch(true), POLL_MS);
  }

  initMap(center) {
    const started = performance.now();
    this.mapEl.querySelectorAll(".err").forEach((e) => e.remove());
    // maxZoom from the start: before the tile layer exists, fitting a small zone could zoom far past
    // the tiles, where every heat sample becomes a huge sprite.
    this.map = L.map(this.mapEl, {
      zoomControl: true, attributionControl: true, zoomSnap: 0.25, maxZoom: MAX_ZOOM, minZoom: 2,
    });
    this.programmatic(() => this.map.setView(center || [0, 0], center ? 17 : 2));
    // The overlay lives in its own pane inside the map pane, under the popup pane (700), so popups
    // always draw above it; as a sibling of the map pane it covered them whatever its z-index.
    const pane = this.map.createPane("anchorOverlay");
    pane.style.zIndex = "640";
    pane.style.pointerEvents = "none";
    // Scaled with Leaflet's CSS zoom transition, like its own canvas renderer.
    this.canvas.classList.add("leaflet-zoom-animated");
    pane.appendChild(this.canvas);
    // Keep the last drawing on the map at once (a cheap transform), then redraw on the next frame.
    this.map.on("zoomanim", (ev) => this.placeOverlay(ev.zoom, ev.center));
    this.map.on("zoom move", () => {
      if (!this.map._animatingZoom) this.placeOverlay(this.map.getZoom());
      this.draw();
    });
    this.map.on("zoomend resize viewreset", () => this.draw());
    // Any move we did not start ourselves is the user's (drag, pinch, wheel, buttons, keys, a
    // popup panning into view): later automatic fits must not undo it. Leaflet's gesture events
    // carry no originalEvent, so that can't tell them apart.
    this.map.on("movestart", () => {
      if (!this.fitting) this.userMoved = true;
    });
    this.map.on("click", (ev) => this.selectAisAt(ev.containerPoint));
    new ResizeObserver((entries) => {
      const box = entries[entries.length - 1].contentRect;
      const size = `${Math.round(box.width)}x${Math.round(box.height)}`;
      // Only a real size change matters: refitting on every callback can loop during layout.
      if (size === this.observedSize) return;
      this.observedSize = size;
      this.programmatic(() => this.map.invalidateSize());
      // The card may get its real size after the first fit (fitBounds on a 0×0 map
      // lands on zoom 0), so refit unless the user has panned/zoomed.
      if (!this.userMoved && box.width > 0 && box.height > 0) this.fitView(true);
      this.draw();
    }).observe(this.mapEl);
    // Never hide the zone behind a slow basemap/token request for long.
    setTimeout(() => this.hideLoading(), 2500);
    this.initTiles();
    this.startPolling();
    console.debug("[anchor_alarm] Map initialized", {
      ms: Math.round(performance.now() - started), hasCenter: Boolean(center),
    });
  }

  async initTiles() {
    const started = performance.now();
    try {
      const { token } = await this._hass.callWS({ type: "map_tiles/access_token" });
      console.debug("[anchor_alarm] Basemap token received", { ms: Math.round(performance.now() - started) });
      this.token = token;
      this.tiles = L.tileLayer("/api/map_tiles/raster/{z}/{x}/{y}.png?token={token}", {
        token,
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(this.map);
      this.tileErrors = 0;
      this.tiles.once("load", () => {
        console.debug("[anchor_alarm] First basemap load complete", {
          ms: Math.round(performance.now() - started), hasTiles: this.tilesOk,
        });
        this.hideLoading();
      });
      this.tiles.on("tileload", () => {
        this.tilesOk = true;
        this.tilesFailed = false;
        this.tileErrors = 0;
        this.renderBar();
      });
      this.tiles.on("tileerror", () => {
        this.tileErrors += 1;
        if (this.tileErrors > 4) {
          if (!this.tilesFailed) console.debug("[anchor_alarm] Basemap tile failures; using fallback");
          this.tilesOk = false;
          this.tilesFailed = true;
          this.hideLoading();
          this.renderBar();
          this.draw();
        }
      });
      clearInterval(this.tokenTimer);
      this.tokenTimer = setInterval(async () => {
        const refreshStarted = performance.now();
        try {
          const res = await this._hass.callWS({ type: "map_tiles/access_token" });
          this.tiles.options.token = res.token;
          this.tiles.redraw();
          console.debug("[anchor_alarm] Basemap refreshed", { ms: Math.round(performance.now() - refreshStarted) });
        } catch (_err) {
          console.debug("[anchor_alarm] Basemap refresh failed; keeping previous token");
        }
      }, TOKEN_REFRESH_MS);
    } catch (_err) {
      console.debug("[anchor_alarm] Basemap setup failed", { ms: Math.round(performance.now() - started) });
      this.tilesOk = false;
      this.tilesFailed = true;
      this.hideLoading();
      this.renderBar();
    }
  }

  hideLoading() {
    if (this.loadingEl) this.loadingEl.classList.add("done");
  }

  scheduleFetch(force) {
    const now = Date.now();
    if (!force && now - this.lastFetch < POLL_MS) return;
    if (this.pending) {
      this.again = true;
      return;
    }
    const wait = Math.max(0, FETCH_MIN_INTERVAL_MS - (now - this.lastFetch));
    this.pending = setTimeout(() => this.fetch(), wait);
  }

  async fetch() {
    const started = performance.now();
    this.lastFetch = Date.now();
    const entryId = this.state && this.state.attributes.entry_id;
    let outcome = entryId ? "failed" : "missing_entry";
    try {
      if (!entryId) throw new Error("no entry");
      const last = this.samples.length ? this.samples[this.samples.length - 1][0] : null;
      const res = await this._hass.callWS({
        type: "anchor_alarm/map_positions",
        entry_id: entryId,
        since_seq: last,
        session_id: this.sessionId,
        ais_rev: this.ais ? this.ais.rev : null,
        ais_since_seq: this.aisHistory.lastSeq,
        ais_epoch: this.aisHistory.epoch,
      });
      this.applyAis(res);
      if (res.replace || res.session_id !== this.sessionId) this.samples = [];
      if (res.session_id !== this.sessionId) this.fitted = null;
      this.sessionId = res.session_id;
      this.samples.push(...res.samples);
      if (res.oldest_seq !== null && res.oldest_seq !== undefined) {
        this.samples = this.samples.filter((s) => s[0] >= res.oldest_seq);
      } else {
        this.samples = [];
      }
      this.data = res;
      outcome = "received";
    } catch (_err) {
      this.data = null;
      this.samples = [];
      this.ais = null;
      this.aisHistory.reset();
    } finally {
      this.pending = null;
      this.fitView();
      this.renderBar();
      this.draw();
      const ms = Math.round(performance.now() - started);
      if (this.lastFetchOutcome !== outcome || this.lastFetch - this.lastFetchTrace >= 30_000) {
        console.debug("[anchor_alarm] Map position update", {
          outcome, ms, samples: this.samples.length, hasZone: Boolean(this.data?.zone),
        });
        this.lastFetchTrace = this.lastFetch;
      }
      this.lastFetchOutcome = outcome;
      if (this.again) {
        this.again = false;
        this.scheduleFetch(true);
      }
    }
  }

  fitView(force = false) {
    if (!this.map || !this.data) return;
    // With AIS shown, the default view also takes in the closest live neighbours.
    const nearby = this.ais && this.showAis ? AIS.fitTargets(this.ais.targets, (t) => this.aisAge(t)) : [];
    const key = `${this.sessionId}|${this.data.zone ? this.data.zone.radius : ""}|${nearby.length > 0}`;
    if (!force && (this.fitted === key || this.userMoved)) return;
    if (this.fitBounds(this.baseBounds(), nearby)) this.fitted = key;
  }

  baseBounds() {
    const d = this.data;
    if (d.zone) {
      const r = d.zone.radius * 1.3;
      const c = [d.zone.latitude, d.zone.longitude];
      return L.latLngBounds([destination(c[0], c[1], 0, r), destination(c[0], c[1], 180, r)]).extend(
        L.latLngBounds([destination(c[0], c[1], 90, r), destination(c[0], c[1], 270, r)]),
      );
    }
    if (d.bow) {
      const c = [d.bow.latitude, d.bow.longitude];
      return L.latLngBounds([destination(c[0], c[1], 45, 80), destination(c[0], c[1], 225, 80)]);
    }
    return null;
  }

  fitBounds(bounds, targets) {
    // Whole boats: hulls and swing circles, not just their positions.
    for (const point of AIS.fitExtent(targets)) {
      const p = L.latLng(point[0], point[1]);
      bounds = bounds ? bounds.extend(p) : L.latLngBounds(p, p);
    }
    if (!bounds) return false;
    const size = this.map.getSize();
    const pad = targets.length ? AIS.fitPadding(targets, size.x, size.y) : { topLeft: [0, 0], bottomRight: [0, 0] };
    this.programmatic(() =>
      this.map.fitBounds(bounds, {
        animate: false,
        maxZoom: MAX_ZOOM,
        paddingTopLeft: pad.topLeft,
        paddingBottomRight: pad.bottomRight,
      }),
    );
    this.userMoved = false;
    return true;
  }

  // Run a map move the card makes itself, so it is not taken for the user's.
  programmatic(fn) {
    this.fitting = true;
    try {
      return fn();
    } finally {
      this.fitting = false;
    }
  }

  // Move/scale the last drawing to match the map, until the next redraw replaces it.
  placeOverlay(zoom, center) {
    if (!this.map || !this.drawnAt) return;
    const { pos, scale } = overlayPlacement(this.map, this.drawnAt, zoom, center);
    L.DomUtil.setTransform(this.canvas, pos, scale);
  }

  // Zone plus every AIS boat on the map (the "All boats" button).
  fitAllAis() {
    if (!this.map || !this.data || !this.ais) return;
    const shown = this.ais.targets.filter((t) => AIS.targetOpacity(this.aisAge(t)) > 0);
    this.fitBounds(this.baseBounds(), shown);
    this.draw();
  }

  renderChip() {
    const chip = this.ais && this.showAis ? AIS.statusChip(this.ais) : null;
    this.chipEl.hidden = !chip;
    if (!chip) return;
    this.chipEl.textContent = this.t(chip.key, chip.vars);
    this.chipEl.classList.toggle("alert", chip.alert);
  }

  renderBar() {
    // Built with DOM nodes and textContent: no state or config text is parsed as HTML.
    const el = (tag, text, className) => {
      const node = document.createElement(tag);
      node.textContent = text;
      if (className) node.className = className;
      return node;
    };
    const nodes = MODES.map((m) => {
      const b = el("button", this.t(m), m === this.mode ? "on" : "");
      b.dataset.mode = m;
      b.addEventListener("click", () => {
        this.mode = m;
        this.renderBar();
        this.draw();
      });
      return b;
    });
    const recenter = el("button", this.t("recenter"));
    recenter.dataset.act = "recenter";
    recenter.addEventListener("click", () => {
      this.userMoved = false;
      this.fitView(true);
      this.draw();
    });
    nodes.push(recenter);
    if (this.ais) {
      const toggle = el("button", this.t("ais"), this.showAis ? "on" : "");
      toggle.dataset.act = "ais";
      toggle.addEventListener("click", () => {
        this.setShowAis(!this.showAis);
        if (!this.showAis) this.closeAisPopup();
        this.renderBar();
        this.draw();
      });
      nodes.push(toggle);
      if (this.showAis && this.ais.targets.length) {
        const all = el("button", this.t("aisFitAll"));
        all.dataset.act = "ais-fit";
        all.addEventListener("click", () => this.fitAllAis());
        nodes.push(all);
      }
    }
    const d = this.data;
    const info = el("span", "", "info");
    const add = (text, className) => {
      if (info.childNodes.length) info.append(" ");
      info.append(className ? el("span", text, className) : text);
    };
    if (d && d.effective_shape) {
      add(this.t(d.effective_shape === "wind_shaped" ? "sector" : "circle"));
      if (d.fallback_reason) add(`(${this.t(`fallback_${d.fallback_reason}`)})`);
    } else if (d && !d.zone) {
      add(this.t("noAnchor"));
    }
    if (this.samples.length) {
      const span = (this.samples[this.samples.length - 1][1] - this.samples[0][1]) / 3600;
      add(this.t("samples", { count: this.samples.length, hours: span.toFixed(1) }));
    }
    if (d && d.bow && d.bow.offset_unapplied) add(this.t("gpsAsBow"), "warn");
    if (this.ais && this.showAis) {
      const shown = this.ais.targets.length;
      const total = this.ais.inRange ?? shown;
      if (total > shown) add(this.t("aisCountOf", { shown, total }));
      else if (shown) add(this.t("aisCount", { count: shown }));
      else add(this.t("aisNone"));
      if (this.ais.status === "stale") add(this.t("aisStale"), "warn");
    }
    if (this.tilesFailed) add(this.t("basemap"), "warn");
    nodes.push(info);
    this.bar.replaceChildren(...nodes);
    this.renderChip();
  }

  // ------------------------------------------------------------------ drawing
  pt(lat, lon) {
    const p = this.map.latLngToContainerPoint([lat, lon]);
    return [p.x, p.y];
  }

  metersToPx(lat, _lon, meters) {
    return meters / metersPerPixel(lat, this.map.getZoom());
  }

  pathFrom(ctx, ring) {
    ring.forEach(([lat, lon], i) => {
      const [x, y] = this.pt(lat, lon);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.closePath();
  }

  // Coalesce redraws (map move/zoom fire many events) into one per animation frame.
  draw() {
    if (!this.map || this.rafId) return;
    this.rafId = requestAnimationFrame(() => {
      this.rafId = null;
      this.drawNow();
    });
  }

  drawNow() {
    if (!this.map) return;
    // Mid zoom animation the map's state is still the old zoom; the CSS transform carries the
    // last drawing, and zoomend redraws.
    if (this.map._animatingZoom) return;
    const size = this.map.getSize();
    const dpr = window.devicePixelRatio || 1;
    const canvas = this.canvas;
    // Panes move with the map while panning; pin the canvas to the container's top-left corner.
    L.DomUtil.setPosition(canvas, this.map.containerPointToLayerPoint([0, 0]));
    this.drawnAt = { latlng: this.map.containerPointToLatLng([0, 0]), zoom: this.map.getZoom() };
    if (canvas.width !== size.x * dpr || canvas.height !== size.y * dpr) {
      canvas.width = size.x * dpr;
      canvas.height = size.y * dpr;
      canvas.style.width = `${size.x}px`;
      canvas.style.height = `${size.y}px`;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size.x, size.y);
    const d = this.data;
    const level = (this.state && this.state.attributes.level) || "off";
    const color = LEVEL_COLORS[level] || LEVEL_COLORS.off;
    if (!this.tilesOk) this.drawGraticule(ctx, size);
    if (!d) return;
    const ais = this.ais && this.showAis;
    if (this.mode !== "track") this.drawHeatmap(ctx);
    if (ais) this.drawAisHistory(ctx, size);
    if (this.mode !== "heatmap") this.drawTrack(ctx);
    if (d.zone) this.drawZone(ctx, d.zone, color);
    // The compass sits under the boats so it never hides an AIS label.
    if (d.wind_direction !== null && d.wind_direction !== undefined) this.drawWind(ctx, size, d.wind_direction);
    if (ais) this.drawAisTargets(ctx);
    else this.aisPoints = [];
    if (d.anchor) this.drawAnchor(ctx, d.anchor);
    if (d.bow) this.drawBoat(ctx, d.bow, color);
  }

  drawGraticule(ctx, size) {
    const c = this.map.getCenter();
    const imperial = !!(this._hass && this._hass.config && this._hass.config.unit_system && this._hass.config.unit_system.length === "mi");
    const grid = gridSpacing(metersPerPixel(c.lat, this.map.getZoom()), 80, imperial);
    if (!grid) return;
    const { step, unit, px } = grid;
    ctx.save();
    ctx.strokeStyle = "rgba(0,0,0,0.12)";
    ctx.lineWidth = 1;
    const [cx, cy] = this.pt(c.lat, c.lng);
    ctx.beginPath();
    for (let x = ((cx % px) + px) % px; x < size.x; x += px) {
      ctx.moveTo(x, 0);
      ctx.lineTo(x, size.y);
    }
    for (let y = ((cy % px) + px) % px; y < size.y; y += px) {
      ctx.moveTo(0, y);
      ctx.lineTo(size.x, y);
    }
    ctx.stroke();
    ctx.fillStyle = "rgba(0,0,0,0.55)";
    ctx.font = "11px sans-serif";
    ctx.fillText(this.t("grid", { step, unit }), 8, size.y - 8);
    ctx.restore();
  }

  heatSprite(radius) {
    const r = AIS.spriteRadius(radius, HEAT_MAX_PX);
    if (this.sprite && this.sprite.r === r) return this.sprite;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 2 * r;
    const ctx = canvas.getContext("2d");
    const g = ctx.createRadialGradient(r, r, 0, r, r, r);
    g.addColorStop(0, "rgba(255,120,0,0.28)");
    g.addColorStop(1, "rgba(255,120,0,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 2 * r, 2 * r);
    this.sprite = { r, canvas };
    return this.sprite;
  }

  // The heat layer is rendered once per zoom and sample set in projected pixels; a pan or a redraw
  // only places that image. Every sample is drawn, so time spent in one spot still builds up heat.
  drawHeatmap(ctx) {
    if (!this.samples.length) return;
    const zoom = this.map.getZoom();
    const s0 = this.samples[0];
    const sprite = this.heatSprite(this.metersToPx(s0[2], s0[3], HEAT_RADIUS_M));
    const last = this.samples[this.samples.length - 1];
    const key = `${this.sessionId}|${zoom}|${sprite.r}|${this.samples.length}|${s0[0]}|${last[0]}`;
    if (!this.heatCache || this.heatCache.key !== key) this.heatCache = this.buildHeat(zoom, sprite, key);
    const cache = this.heatCache;
    if (cache.canvas) {
      const [x, y] = this.pt(cache.origin.lat, cache.origin.lng);
      ctx.drawImage(cache.canvas, x, y);
      return;
    }
    const size = this.map.getSize();
    const points = this.samples.map((s) => this.pt(s[2], s[3]));
    AIS.drawHeatPoints(ctx, points, sprite, 0, 0, size.x, size.y, 0);
  }

  buildHeat(zoom, sprite, key) {
    const { r } = sprite;
    const projected = this.samples.map((s) => this.map.project([s[2], s[3]], zoom));
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const p of projected) {
      minX = Math.min(minX, p.x);
      minY = Math.min(minY, p.y);
      maxX = Math.max(maxX, p.x);
      maxY = Math.max(maxY, p.y);
    }
    const width = Math.ceil(maxX - minX) + 2 * r;
    const height = Math.ceil(maxY - minY) + 2 * r;
    if (width > HEAT_CACHE_MAX_PX || height > HEAT_CACHE_MAX_PX) return { key, canvas: null };
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, width);
    canvas.height = Math.max(1, height);
    const ox = minX - r;
    const oy = minY - r;
    const points = projected.map((p) => [p.x - ox, p.y - oy]);
    AIS.drawHeatPoints(canvas.getContext("2d"), points, sprite, 0, 0, canvas.width, canvas.height, 0);
    return { key, canvas, origin: this.map.unproject([ox, oy], zoom) };
  }

  drawTrack(ctx) {
    if (this.samples.length < 2) return;
    ctx.save();
    ctx.strokeStyle = "rgba(25,113,194,0.85)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    this.samples.forEach((s, i) => {
      const [x, y] = this.pt(s[2], s[3]);
      if (i === 0 || s[5].includes("b")) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.restore();
  }

  drawZone(ctx, zone, color) {
    const outline = zoneOutline(zone);
    const disk = innerDisk(zone);
    ctx.save();
    ctx.globalAlpha = 0.28;
    ctx.fillStyle = color;
    ctx.beginPath();
    this.pathFrom(ctx, outline);
    ctx.fill();
    ctx.globalAlpha = 1;
    // Warning band: exterior stroke clipped to the zone, minus the protected inner disk.
    const w = this.metersToPx(zone.latitude, zone.longitude, zone.warning_distance || 0);
    const fullyProtected = zone.shape === "wind_shaped" && zone.inner_radius >= zone.radius;
    if (w > 0.5 && !fullyProtected) {
      ctx.save();
      ctx.beginPath();
      this.pathFrom(ctx, outline);
      if (disk) this.pathFrom(ctx, disk);
      ctx.clip("evenodd");
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.35;
      ctx.lineWidth = 2 * w;
      ctx.lineJoin = "round";
      ctx.beginPath();
      this.pathFrom(ctx, outline);
      ctx.stroke();
      ctx.restore();
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    this.pathFrom(ctx, outline);
    ctx.stroke();
    if (disk) {
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(0,0,0,0.35)";
      ctx.beginPath();
      this.pathFrom(ctx, disk);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.restore();
  }

  // ------------------------------------------------------------------ AIS
  applyAis(res) {
    if (!res.ais_enabled) {
      if (this.ais) this.closeAisPopup();
      this.ais = null;
      this.aisHistory.reset();
      return;
    }
    this.aisHistory.apply(res);
    // AIS is on by default: without any AIS source (and no history left) the card looks exactly as
    // it does with AIS off, with no chip, buttons or "No AIS targets" text.
    if (!res.ais_sources && !this.aisHistory.rows.length && !(res.ais && res.ais.length)) {
      if (this.ais) this.closeAisPopup();
      this.ais = null;
      return;
    }
    const prev = this.ais;
    this.ais = {
      targets: "ais" in res ? res.ais : prev ? prev.targets : [],
      rev: "ais" in res ? res.ais_rev : prev ? prev.rev : null,
      status: res.ais_status,
      now: res.ais_now,
      receivedAt: Date.now(),
      names: res.ais_names || {},
      warnings: res.ais_warnings || {},
      inRange: res.ais_in_range ?? null,
      capped: new Set(res.ais_capped || []),
    };
    if (this.selectedAis && !this.ais.targets.some((t) => t.id === this.selectedAis)) this.closeAisPopup();
  }

  aisAge(target) {
    return AIS.targetAge(target, this.ais.now, this.ais.receivedAt, Date.now());
  }

  aisHeatSprite(radius) {
    const r = AIS.spriteRadius(radius, HEAT_MAX_PX);
    if (this.aisSprite && this.aisSprite.r === r) return this.aisSprite;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 2 * r;
    const ctx = canvas.getContext("2d");
    // Density only (black alpha); colorizeHeat turns the summed alpha into the heat palette.
    const g = ctx.createRadialGradient(r, r, 0, r, r, r);
    g.addColorStop(0, "rgba(0,0,0,0.25)");
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 2 * r, 2 * r);
    this.aisSprite = { r, canvas };
    return this.aisSprite;
  }

  drawAisHistory(ctx, size) {
    const history = this.aisHistory;
    if (!history.rows.length) return;
    const center = this.map.getCenter();
    const [cx, cy] = this.pt(center.lat, center.lng);
    const project = AIS.makeProjector(this.map.getZoom(), center.lat, center.lng, cx, cy);
    const { hideForLive, hideForDimmed } = AIS.historyLayers(
      history.tracks().keys(),
      this.ais.targets.map((t) => t.mmsi),
      this.ais.capped,
    );
    if (this.mode !== "track") {
      const radius = Math.max(AIS_HEAT_MIN_PX, this.metersToPx(center.lat, center.lng, AIS_HEAT_RADIUS_M));
      const sprite = this.aisHeatSprite(radius);
      const heat = this.aisHeatCanvas || (this.aisHeatCanvas = document.createElement("canvas"));
      if (heat.width !== size.x || heat.height !== size.y) {
        heat.width = size.x;
        heat.height = size.y;
      }
      const hctx = heat.getContext("2d", { willReadFrequently: true });
      hctx.clearRect(0, 0, size.x, size.y);
      // Boats that left range or went silent count less; capped boats are not drawn at all.
      hctx.globalAlpha = 0.45;
      const drawn = AIS.drawAisHistory(hctx, history, project, size, "heatmap", sprite, hideForDimmed);
      hctx.globalAlpha = 1;
      if (drawn + AIS.drawAisHistory(hctx, history, project, size, "heatmap", sprite, hideForLive) > 0) {
        const image = hctx.getImageData(0, 0, size.x, size.y);
        AIS.colorizeHeat(image.data, this.heatLut || (this.heatLut = AIS.heatPalette()));
        hctx.putImageData(image, 0, 0);
        ctx.drawImage(heat, 0, 0, size.x, size.y);
      }
    }
    if (this.mode !== "heatmap") {
      ctx.save();
      ctx.globalAlpha = 0.45;
      AIS.drawAisTracks(ctx, history, project, hideForDimmed);
      ctx.globalAlpha = 1;
      AIS.drawAisTracks(ctx, history, project, hideForLive);
      ctx.restore();
    }
  }

  drawAisTargets(ctx) {
    const targets = this.ais.targets;
    const zoom = this.map.getZoom();
    const labels = AIS.labelIds(targets, zoom, this.selectedAis);
    const items = [];
    const circles = [];
    const zone = this.data && this.data.zone;
    for (const t of targets) {
      const opacity = AIS.targetOpacity(this.aisAge(t));
      if (opacity <= 0) continue;
      const [x, y] = this.pt(t.lat, t.lon);
      if (t.circle) {
        const [cx, cy] = this.pt(t.circle.lat, t.circle.lon);
        circles.push({
          x: cx,
          y: cy,
          rPx: this.metersToPx(t.circle.lat, t.circle.lon, t.circle.r),
          kind: t.circle.kind,
          conf: t.circle.conf,
          overlap: AIS.circleOverlapsZone(t.circle, zone),
          opacity,
        });
      }
      const end = AIS.vectorEnd(t);
      items.push({
        target: t,
        x,
        y,
        opacity,
        lengthPx: t.len ? this.metersToPx(t.lat, t.lon, t.len) : 0,
        vector: end ? this.pt(end[0], end[1]) : null,
        label: labels.has(t.id) ? AIS.labelText(t) : null,
        selected: t.id === this.selectedAis,
      });
    }
    // Draw the farthest first so the nearest boats stay on top.
    items.reverse();
    AIS.drawAisCircles(ctx, circles);
    this.aisPoints = AIS.drawAisTargets(ctx, items);
  }

  selectAisAt(point) {
    if (!this.ais || !this.showAis || !point) return;
    const id = AIS.hitTest(this.aisPoints, point.x, point.y);
    if (!id) return;
    const target = this.ais.targets.find((t) => t.id === id);
    if (target) this.openAisPopup(target);
  }

  formatLength(meters) {
    const imperial = !!(this._hass && this._hass.config && this._hass.config.unit_system && this._hass.config.unit_system.length === "mi");
    return imperial ? `${Math.round(meters / 0.3048)} ft` : `${Math.round(meters)} m`;
  }

  navText(code) {
    const known = { 0: "navUnderway", 1: "navAnchor", 5: "navMoored", 7: "navFishing", 8: "navSailing" };
    if (code === null || code === undefined) return null;
    return known[code] ? this.t(known[code]) : this.t("navOther", { code });
  }

  openAisPopup(target) {
    // Built with DOM nodes and textContent: vessel names are untrusted broadcast text.
    const box = document.createElement("div");
    const line = (text, bold) => {
      const node = document.createElement(bold ? "strong" : "div");
      node.textContent = text;
      box.append(node);
    };
    line(AIS.labelText(target), true);
    line(`MMSI ${target.mmsi}`);
    if (target.dist !== null) line(this.t("aisDistance", { distance: this.formatLength(target.dist), bearing: target.brg ?? "?" }));
    if (target.sog !== null && target.sog !== undefined) line(this.t("aisSog", { sog: target.sog.toFixed(1) }));
    const nav = this.navText(target.nav);
    if (nav) line(nav);
    if (target.circle) {
      line(this.t(AIS.circleTextKey(target.circle), { radius: this.formatLength(target.circle.r) }));
    }
    line(this.t("aisAge", { minutes: Math.round(this.aisAge(target) / 60) }));
    this.closeAisPopup(false);
    this.selectedAis = target.id;
    const width = this.map.getSize().x;
    // Pan the popup fully into view, clear of the zoom control (top-left) and attribution (bottom).
    this.aisPopup = L.popup({
      autoPan: true,
      autoPanPaddingTopLeft: [48, 12],
      autoPanPaddingBottomRight: [12, 24],
      maxWidth: Math.max(160, Math.min(280, width - 72)),
    })
      .setLatLng([target.lat, target.lon])
      .setContent(box)
      .openOn(this.map);
    this.aisPopup.on("remove", () => {
      if (this.selectedAis === target.id) this.selectedAis = null;
      this.draw();
    });
    this.draw();
  }

  closeAisPopup(clearSelection = true) {
    if (this.aisPopup) {
      const popup = this.aisPopup;
      this.aisPopup = null;
      this.map.closePopup(popup);
    }
    if (clearSelection) this.selectedAis = null;
  }

  drawAnchor(ctx, anchor) {
    const [x, y] = this.pt(anchor.latitude, anchor.longitude);
    ctx.save();
    ctx.font = "20px sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#1c1c1c";
    ctx.fillText("⚓", x, y);
    ctx.restore();
  }

  drawBoat(ctx, bow, color) {
    const [x, y] = this.pt(bow.latitude, bow.longitude);
    ctx.save();
    if (bow.heading !== null && bow.heading !== undefined && !bow.last_known) {
      const r = ((bow.heading - 90) * Math.PI) / 180;
      ctx.translate(x, y);
      ctx.rotate(r);
      ctx.fillStyle = "#1864ab";
      ctx.beginPath();
      ctx.moveTo(26, 0);
      ctx.lineTo(10, -6);
      ctx.lineTo(10, 6);
      ctx.closePath();
      ctx.fill();
      ctx.fillRect(0, -1.5, 12, 3);
      ctx.setTransform(window.devicePixelRatio || 1, 0, 0, window.devicePixelRatio || 1, 0, 0);
    }
    ctx.beginPath();
    ctx.arc(x, y, 7, 0, Math.PI * 2);
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#fff";
    ctx.fillStyle = bow.last_known ? "rgba(255,255,255,0.6)" : "#1864ab";
    ctx.fill();
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(x, y, 9, 0, Math.PI * 2);
    ctx.lineWidth = 2;
    ctx.strokeStyle = color;
    ctx.stroke();
    if (bow.last_known) {
      ctx.fillStyle = "#333";
      ctx.font = "11px sans-serif";
      ctx.fillText(this.t("lastKnown"), x + 12, y - 10);
    }
    ctx.restore();
  }

  drawWind(ctx, size, from) {
    // Small, bottom-left: away from the zoom control, the attribution and most boat labels.
    const cx = 26;
    const cy = size.y - 40;
    const r = ((from + 180 - 90) * Math.PI) / 180;
    ctx.save();
    ctx.fillStyle = "rgba(255,255,255,0.8)";
    ctx.beginPath();
    ctx.arc(cx, cy, 17, 0, Math.PI * 2);
    ctx.fill();
    ctx.translate(cx, cy);
    ctx.rotate(r);
    ctx.strokeStyle = "#5c2d91";
    ctx.fillStyle = "#5c2d91";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(-11, 0);
    ctx.lineTo(7, 0);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(12, 0);
    ctx.lineTo(6, -4);
    ctx.lineTo(6, 4);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
    ctx.save();
    ctx.fillStyle = "#333";
    ctx.font = "10px sans-serif";
    ctx.textAlign = "left";
    ctx.fillText(`wind ${Math.round(from)}°`, 8, cy + 30);
    ctx.restore();
  }
}

