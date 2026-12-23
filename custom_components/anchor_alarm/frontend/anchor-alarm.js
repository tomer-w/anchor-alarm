// Entry module loaded on every Home Assistant page (registered via add_extra_js_url).
// Registers the "Anchor Watch" dashboard strategy and the zone map card. Leaflet is
// loaded lazily by the card only when it is shown.
// Nested modules carry the entry URL's ?v= so they can be cached long-term per release.
const VERSION_QUERY = new URL(import.meta.url).search;
const { language, pageLanguage, translate } = await import(`./i18n.js${VERSION_QUERY}`);
const t = (key, vars) => translate(pageLanguage(), key, vars);

const STRATEGY_TYPE = "anchor-watch";
const CARD_TYPE = "anchor-alarm-map-card";

class AnchorWatchStrategy extends HTMLElement {
  static async generate(config, hass) {
    const { generateDashboard } = await import(`./strategy.js${VERSION_QUERY}`);
    return generateDashboard(hass, config && config.title);
  }

  // Prefills the Add dashboard form (Home Assistant 2026.12+); the URL is derived from the title.
  static getCreateSuggestions(hass) {
    return { title: translate(language(hass), "dashboardTitle"), icon: "mdi:anchor" };
  }
}

if (!customElements.get(`ll-strategy-dashboard-${STRATEGY_TYPE}`)) {
  customElements.define(`ll-strategy-dashboard-${STRATEGY_TYPE}`, AnchorWatchStrategy);
}

window.customStrategies = window.customStrategies || [];
if (!window.customStrategies.some((s) => s.type === STRATEGY_TYPE && s.strategyType === "dashboard")) {
  window.customStrategies.push({
    type: STRATEGY_TYPE,
    strategyType: "dashboard",
    name: t("dashboardTitle"),
    description: t("dashboardDescription"),
    documentationURL: "https://github.com/tomer-w/ha-anchor-alarm",
  });
}

const placeholder = () => `<style>
  :host { display: block; }
  ha-card { overflow: hidden; height: 100%; }
  .ph { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px;
    min-height: 400px; height: 100%; color: var(--secondary-text-color); background: var(--secondary-background-color, #eef2f5); }
  .ph.err { color: var(--error-color, #db4437); padding: 16px; text-align: center; }
  .spin { width: 32px; height: 32px; border: 3px solid var(--divider-color, #ccc);
    border-top-color: var(--primary-color, #03a9f4); border-radius: 50%; animation: s 1s linear infinite; }
  @keyframes s { to { transform: rotate(360deg); } }
</style><ha-card><div class="ph"><div class="spin"></div><div class="msg"></div></div></ha-card>`;

class AnchorAlarmMapCardLoader extends HTMLElement {
  constructor() {
    super();
    // Paint a same-size placeholder right away; the implementation replaces it.
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = placeholder();
    root.querySelector(".msg").textContent = t("loading");
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error(t("entityRequired"));
    this._config = config;
    if (this._impl) this._impl.setConfig(config);
  }

  set hass(hass) {
    this._hass = hass;
    if (this._impl) {
      this._impl.hass = hass;
      return;
    }
    if (!this._loading) {
      const started = performance.now();
      this._loading = import(`./map-card.js${VERSION_QUERY}`)
        .then((mod) => {
          this._impl = new mod.AnchorZoneMap(this);
          this._impl.setConfig(this._config);
          this._impl.hass = this._hass;
          if (this.isConnected) this._impl.connected();
          console.debug("[anchor_alarm] Map module ready", { ms: Math.round(performance.now() - started) });
        })
        .catch((err) => {
          console.debug("[anchor_alarm] Map module failed", { ms: Math.round(performance.now() - started) });
          const ph = this.shadowRoot.querySelector(".ph");
          if (ph) {
            ph.className = "ph err";
            ph.textContent = t("loadFailed", { error: (err && err.message) || err });
          }
        });
    }
  }

  connectedCallback() {
    if (this._impl) this._impl.connected();
  }

  disconnectedCallback() {
    if (this._impl) this._impl.disconnected();
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, rows: 8, min_rows: 5 };
  }

  static getStubConfig(hass) {
    const entity = Object.values(hass.entities || {}).find(
      (e) => e.platform === "anchor_alarm" && e.translation_key === "anchor_location",
    );
    return { entity: entity ? entity.entity_id : "" };
  }
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, AnchorAlarmMapCardLoader);
}
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD_TYPE)) {
  window.customCards.push({
    type: CARD_TYPE,
    name: t("cardName"),
    description: t("cardDescription"),
    preview: false,
  });
}
