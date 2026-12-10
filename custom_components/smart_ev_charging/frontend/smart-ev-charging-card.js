// Version: 2026-12-10 - Skräddarsytt Lovelace Custom Card för Avancerad Elbilsladdning (smart_ev_charging)
/**
 * Smart EV Charging Card (custom:smart-ev-charging-card)
 *
 * Proffsigt, modernt och responsivt Home Assistant-kort för Avancerad Elbilsladdning.
 * - Upptäcker automatiskt alla entiteter från smart_ev_charging (noll krav på manuell entitetslistning).
 * - Stödjer individuella true/false-flaggor i YAML för att visa/gömma varje knapp och sektion.
 * - Stödjer smart auto_hide (döljer t.ex. solknappar om sol-entiteter är avstängda i integrationen,
 *   samt Färdig senast / utvalda kvartar när kvartsoptimering är AV).
 */

const CARD_VERSION = "1.0.0";

const DEFAULT_CONFIG = {
  title: "Avancerad Elbilsladdning",
  auto_hide: true,
  compact: false,
  price_step: 0.1,
  // Sektioner & infopaneler (kan sättas till true/false i YAML)
  show_header: true,
  show_soc: true,
  show_status_banner: true,
  show_metrics: true,
  show_price: true,
  show_duration: true,
  show_cost: true,
  show_last_cost: true,
  show_selected_quarters: true,
  // Styrknappar (kan sättas till true/false i YAML)
  show_controls: true,
  show_smart_button: true,
  show_boost_button: true,
  show_optimize_button: true,
  show_solar_button: true,
  // Snabbinställningar i kortet (kan sättas till true/false i YAML)
  show_settings: true,
  show_max_price: true,
  show_max_duration: true,
  show_ready_by: true,
  show_solar_settings: true,
};

// Entitetsnycklar och matchande unique_id-suffix + reservsuffix på svenska/engelska
const ENTITY_SPECS = {
  smart_switch: {
    domain: "switch",
    uniqueSuffix: "_smart_charging_enabled",
    idPatterns: ["_aktivera_smart_laddning", "_smart_charging_enabled"],
  },
  boost_switch: {
    domain: "switch",
    uniqueSuffix: "_boost_charge_now",
    idPatterns: ["_ladda_nu_boost", "_boost_charge_now"],
  },
  optimize_switch: {
    domain: "switch",
    uniqueSuffix: "_optimize_cheapest_quarters",
    idPatterns: ["_optimera_billigaste_kvartar", "_optimize_cheapest_quarters"],
  },
  solar_switch: {
    domain: "switch",
    uniqueSuffix: "_enable_solar_charging",
    idPatterns: ["_aktivera_solenergiladdning", "_solar_surplus_charging_enabled", "_enable_solar_charging"],
  },
  max_price: {
    domain: "number",
    uniqueSuffix: "_max_charging_price",
    idPatterns: ["_max_elpris", "_max_charging_price", "_max_electricity_price"],
  },
  solar_buffer: {
    domain: "number",
    uniqueSuffix: "_solar_charging_buffer",
    idPatterns: ["_solenergibuffert", "_solar_charging_buffer"],
  },
  min_solar_current: {
    domain: "number",
    uniqueSuffix: "_min_solar_charging_current",
    idPatterns: ["_minsta_laddstrom_solenergi", "_min_solar_charging_current"],
  },
  max_duration: {
    domain: "select",
    uniqueSuffix: "_max_charge_duration",
    idPatterns: ["_max_laddtid", "_max_charge_duration", "_max_charging_duration"],
  },
  ready_by: {
    domain: "select",
    uniqueSuffix: "_ready_by_time",
    idPatterns: ["_fardig_senast", "_ready_by_time", "_ready_by"],
  },
  control_mode: {
    domain: "sensor",
    uniqueSuffix: "_active_control_mode",
    idPatterns: ["_aktivt_styrningslage", "_active_control_mode"],
  },
  status_reason: {
    domain: "sensor",
    uniqueSuffix: "_charging_status_reason",
    idPatterns: ["_laddningsbeslut", "_charging_status_reason", "_charging_decision"],
  },
  planned_start: {
    domain: "sensor",
    uniqueSuffix: "_planned_charging_start",
    idPatterns: ["_planerad_laddstart", "_planned_charging_start"],
  },
  charged_duration: {
    domain: "sensor",
    uniqueSuffix: "_charged_duration",
    idPatterns: ["_laddad_tid", "_charged_duration", "_charged_time"],
  },
  session_cost: {
    domain: "sensor",
    uniqueSuffix: "_session_charging_cost",
    idPatterns: ["_laddningskostnad", "_session_charging_cost", "_charging_cost"],
  },
  last_session_cost: {
    domain: "sensor",
    uniqueSuffix: "_last_session_charging_cost",
    idPatterns: ["_senaste_laddningskostnad", "_last_session_charging_cost", "_last_charging_cost"],
  },
};

function escapeHtml(raw) {
  if (raw === null || raw === undefined) return "";
  return String(raw)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function formatSvNumber(val, decimals = 2) {
  if (val === null || val === undefined || val === "" || Number.isNaN(Number(val))) {
    return "–";
  }
  return Number(val).toFixed(decimals).replace(".", ",");
}

class SmartEvChargingCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = { ...DEFAULT_CONFIG };
    this._hass = null;
    this._resolvedEntities = {};
    this._lastSignature = "";
    this._pendingRender = false;
  }

  static getStubConfig() {
    return {
      title: "Avancerad Elbilsladdning",
      auto_hide: true,
      show_boost_button: true,
      show_optimize_button: true,
      show_solar_button: true,
      show_cost: true,
      show_last_cost: true,
      show_selected_quarters: true,
    };
  }

  setConfig(config) {
    if (!config || typeof config !== "object") {
      throw new Error("Ogiltig konfiguration för smart-ev-charging-card");
    }
    this._config = {
      ...DEFAULT_CONFIG,
      ...config,
      entities: { ...(config.entities || {}) },
    };
    this._lastSignature = "";
    if (this._hass) {
      this._resolveEntities();
      this._render();
    }
  }

  set hass(hass) {
    this._hass = hass;
    if (!hass) return;

    this._resolveEntities();
    const signature = this._computeStateSignature();
    if (signature === this._lastSignature) {
      return;
    }

    // Undvik att stänga en öppen rullgardinsmeny eller avbryta pågående inmatning
    const activeEl = this.shadowRoot && this.shadowRoot.activeElement;
    if (activeEl && (activeEl.tagName === "SELECT" || activeEl.tagName === "INPUT")) {
      this._pendingRender = true;
      return;
    }

    this._lastSignature = signature;
    this._pendingRender = false;
    this._render();
  }

  getCardSize() {
    return this._config.compact ? 5 : 7;
  }

  getGridOptions() {
    return {
      columns: 12,
      min_columns: 6,
      rows: "auto",
    };
  }

  _resolveEntities() {
    const hass = this._hass;
    if (!hass || !hass.states) return;

    const overrides = this._config.entities || {};
    const targetEntryId = this._config.config_entry_id || null;
    const resolved = {};

    // 1. Primär uppslagning via Home Assistants entitetsregister (hass.entities)
    const regEntries = hass.entities ? Object.values(hass.entities) : [];
    const smartEntries = regEntries.filter(
      (item) =>
        item &&
        item.platform === "smart_ev_charging" &&
        (!targetEntryId || item.config_entry_id === targetEntryId)
    );

    for (const [key, spec] of Object.entries(ENTITY_SPECS)) {
      if (overrides[key] && hass.states[overrides[key]]) {
        resolved[key] = overrides[key];
        continue;
      }

      // Matcha via unique_id i hass.entities (fungerar även om användaren döpt om entity_id)
      const byUniqueId = smartEntries.find(
        (item) =>
          item.unique_id &&
          item.unique_id.endsWith(spec.uniqueSuffix) &&
          item.entity_id.startsWith(`${spec.domain}.`)
      );
      if (byUniqueId && hass.states[byUniqueId.entity_id]) {
        resolved[key] = byUniqueId.entity_id;
        continue;
      }

      // 2. Fallback: Matcha via entity_id-mönster i hass.states
      const allIds = Object.keys(hass.states).filter((id) =>
        id.startsWith(`${spec.domain}.`)
      );
      const byPattern = allIds.find((id) => {
        const lower = id.toLowerCase();
        // Undvik att "_laddningskostnad" matchar "_senaste_laddningskostnad"
        if (
          key === "session_cost" &&
          (lower.includes("senaste_") || lower.includes("last_"))
        ) {
          return false;
        }
        return spec.idPatterns.some((pat) => lower.endsWith(pat));
      });
      if (byPattern) {
        resolved[key] = byPattern;
      }
    }

    this._resolvedEntities = resolved;
  }

  _computeStateSignature() {
    const hass = this._hass;
    const parts = [JSON.stringify(this._config)];
    for (const [key, entityId] of Object.entries(this._resolvedEntities)) {
      const st = entityId ? hass.states[entityId] : null;
      if (st) {
        parts.push(`${key}:${entityId}:${st.state}:${JSON.stringify(st.attributes)}`);
        // Inkludera även extern effekt-/energisensor om sådan är kopplad
        if (key === "session_cost" && st.attributes && st.attributes.power_energy_entity_id) {
          const pwrSt = hass.states[st.attributes.power_energy_entity_id];
          if (pwrSt) {
            parts.push(`pwr:${pwrSt.state}:${pwrSt.attributes.unit_of_measurement || ""}`);
          }
        }
      } else {
        parts.push(`${key}:none`);
      }
    }
    return parts.join("|");
  }

  _getState(key) {
    const id = this._resolvedEntities[key];
    return id && this._hass && this._hass.states ? this._hass.states[id] : null;
  }

  _openMoreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        detail: { entityId },
        bubbles: true,
        composed: true,
      })
    );
  }

  _toggleSwitch(key) {
    const entityId = this._resolvedEntities[key];
    if (!entityId || !this._hass) return;
    this._hass.callService("switch", "toggle", { entity_id: entityId });
  }

  _setNumberValue(key, rawValue) {
    const entityId = this._resolvedEntities[key];
    const st = this._getState(key);
    if (!entityId || !this._hass || !st) return;
    const min = st.attributes.min !== undefined ? Number(st.attributes.min) : -5;
    const max = st.attributes.max !== undefined ? Number(st.attributes.max) : 5000;
    const num = Number(String(rawValue).replace(",", "."));
    if (Number.isNaN(num)) return;
    const clamped = Math.min(max, Math.max(min, Math.round(num * 100) / 100));
    this._hass.callService("number", "set_value", {
      entity_id: entityId,
      value: clamped,
    });
  }

  _selectOption(key, option) {
    const entityId = this._resolvedEntities[key];
    if (!entityId || !this._hass || !option) return;
    this._hass.callService("select", "select_option", {
      entity_id: entityId,
      option,
    });
  }

  _deriveThemeStatus(modeState, reasonState, attrs) {
    const chargerStatus = String(attrs.charger_status || "unknown").toLowerCase();
    const mode = modeState ? modeState.state : "AV";
    const reason = reasonState ? String(reasonState.state) : "";

    if (reason.startsWith("Blockerad:") || chargerStatus.includes("error") || chargerStatus === "offline") {
      return {
        tone: "danger",
        badge: "Blockerad / Fel",
        icon: "mdi:alert-octagon-outline",
        pulse: false,
      };
    }
    if (chargerStatus === "disconnected" || chargerStatus === "car_disconnected") {
      return {
        tone: "neutral",
        badge: "Ingen bil ansluten",
        icon: "mdi:ev-plug-type2",
        pulse: false,
      };
    }
    if (chargerStatus === "completed" || reason.startsWith("Klar:")) {
      return {
        tone: "teal",
        badge: "Färdigladdad",
        icon: "mdi:check-decagram",
        pulse: false,
      };
    }
    if (chargerStatus === "charging" || chargerStatus === "start_charging") {
      if (mode === "BOOST") {
        return {
          tone: "amber",
          badge: `Boost • ${attrs.target_current_a || 16} A`,
          icon: "mdi:rocket-launch",
          pulse: true,
        };
      }
      if (mode === "SOLENERGI") {
        return {
          tone: "gold",
          badge: `Solenergi • ${attrs.target_current_a || 6} A`,
          icon: "mdi:solar-power-variant",
          pulse: true,
        };
      }
      return {
        tone: "emerald",
        badge: `Laddar • ${attrs.target_current_a || 16} A`,
        icon: "mdi:lightning-bolt",
        pulse: true,
      };
    }
    if (mode === "BOOST") {
      return {
        tone: "amber",
        badge: "Startar Boost",
        icon: "mdi:rocket-launch-outline",
        pulse: true,
      };
    }
    if (attrs.is_paused_mid_session) {
      return {
        tone: "indigo",
        badge: "Pausad (inväntar tid/pris)",
        icon: "mdi:pause-circle-outline",
        pulse: false,
      };
    }
    if (attrs.will_start_or_resume) {
      return {
        tone: "sky",
        badge: "Schemalagd start",
        icon: "mdi:clock-check-outline",
        pulse: false,
      };
    }
    return {
      tone: "neutral",
      badge: mode === "AV" ? "Vänteläge" : mode,
      icon: "mdi:ev-station",
      pulse: false,
    };
  }

  _render() {
    if (!this.shadowRoot) return;
    if (!this._hass) {
      this.shadowRoot.innerHTML = "";
      return;
    }

    const cfg = this._config;
    const autoHide = Boolean(cfg.auto_hide);

    const reasonSt = this._getState("status_reason");
    const plannedSt = this._getState("planned_start");
    const modeSt = this._getState("control_mode");
    const durSt = this._getState("charged_duration");
    const costSt = this._getState("session_cost");
    const lastCostSt = this._getState("last_session_cost");
    const smartSw = this._getState("smart_switch");
    const boostSw = this._getState("boost_switch");
    const optSw = this._getState("optimize_switch");
    const solarSw = this._getState("solar_switch");
    const maxPriceSt = this._getState("max_price");
    const maxDurSt = this._getState("max_duration");
    const readyBySt = this._getState("ready_by");
    const solarBufSt = this._getState("solar_buffer");
    const solarMinASt = this._getState("min_solar_current");

    // Om inga entiteter alls hittades visar vi en hjälpsam informationsruta
    if (!reasonSt && !smartSw) {
      this.shadowRoot.innerHTML = `
        <style>${this._getStyles()}</style>
        <ha-card class="ev-card tone-neutral">
          <div class="empty-state">
            <ha-icon icon="mdi:ev-station"></ha-icon>
            <div>
              <strong>Avancerad Elbilsladdning hittades inte</strong>
              <p>Kontrollera att integrationen <code>smart_ev_charging</code> är tillagd och laddad i Home Assistant.</p>
            </div>
          </div>
        </ha-card>
      `;
      return;
    }

    const attrs = (reasonSt && reasonSt.attributes) || {};
    const durAttrs = (durSt && durSt.attributes) || {};
    const costAttrs = (costSt && costSt.attributes) || {};
    const lastCostAttrs = (lastCostSt && lastCostSt.attributes) || {};
    const theme = this._deriveThemeStatus(modeSt, reasonSt, attrs);

    const smartOn = smartSw && smartSw.state === "on";
    const boostOn = boostSw && boostSw.state === "on";
    const optOn = optSw && optSw.state === "on";
    const solarExists = Boolean(solarSw);
    const solarOn = solarSw && solarSw.state === "on";

    // Läs eventuell live-laddeffekt om effektsensor är kopplad
    let livePowerText = "";
    if (costAttrs.power_energy_entity_id && this._hass.states[costAttrs.power_energy_entity_id]) {
      const pwrSt = this._hass.states[costAttrs.power_energy_entity_id];
      const pwrUnit = String(pwrSt.attributes.unit_of_measurement || "");
      const pwrNum = Number(pwrSt.state);
      if (!Number.isNaN(pwrNum) && !pwrUnit.toLowerCase().includes("wh")) {
        const kw = pwrUnit.toLowerCase() === "w" ? pwrNum / 1000 : pwrNum;
        if (kw > 0.05) {
          livePowerText = `${formatSvNumber(kw, 1)} kW`;
        }
      }
    }

    // --- Synlighetsregler: YAML show_* kombinerat med smart auto_hide ---
    const hasSocConfigured =
      attrs.ev_soc_percent !== null && attrs.ev_soc_percent !== undefined
        ? true
        : String(reasonSt ? reasonSt.state : "").includes("SoC otillgänglig");
    const showSocBadge = Boolean(cfg.show_soc) && (!autoHide || hasSocConfigured);

    const costConfigured = Boolean(costAttrs.cost_tracking_configured);
    const hasNonZeroCost = costSt && Number(costSt.state) !== 0;
    const showCostTile = Boolean(cfg.show_cost) && Boolean(costSt) && (!autoHide || costConfigured || hasNonZeroCost);

    const lastCostKnown =
      lastCostSt &&
      lastCostSt.state !== "unknown" &&
      lastCostSt.state !== "unavailable" &&
      lastCostSt.state !== "";
    const showLastCostTile =
      Boolean(cfg.show_last_cost) && Boolean(lastCostSt) && (!autoHide || lastCostKnown);

    const showPriceTile = Boolean(cfg.show_price);
    const showDurationTile = Boolean(cfg.show_duration) && Boolean(durSt);
    const showAnyMetric =
      Boolean(cfg.show_metrics) &&
      (showPriceTile || showDurationTile || showCostTile || showLastCostTile);

    const selectedQuarters = Array.isArray(attrs.selected_quarters)
      ? attrs.selected_quarters
      : [];
    const showQuartersSection =
      Boolean(cfg.show_selected_quarters) &&
      (!autoHide ? optOn || selectedQuarters.length > 0 : optOn && selectedQuarters.length > 0);

    const showSmartBtn = Boolean(cfg.show_smart_button) && Boolean(smartSw);
    const showBoostBtn = Boolean(cfg.show_boost_button) && Boolean(boostSw);
    const showOptimizeBtn = Boolean(cfg.show_optimize_button) && Boolean(optSw);
    const showSolarBtn =
      Boolean(cfg.show_solar_button) && (autoHide ? solarExists : Boolean(solarSw));
    const showControlsSection =
      Boolean(cfg.show_controls) &&
      (showSmartBtn || showBoostBtn || showOptimizeBtn || showSolarBtn);

    const showMaxPriceCtrl = Boolean(cfg.show_max_price) && Boolean(maxPriceSt);
    const showMaxDurCtrl = Boolean(cfg.show_max_duration) && Boolean(maxDurSt);
    const showReadyByCtrl =
      Boolean(cfg.show_ready_by) && Boolean(readyBySt) && (!autoHide || optOn);
    const showSolarSettingsCtrl =
      Boolean(cfg.show_solar_settings) &&
      Boolean(solarBufSt || solarMinASt) &&
      (!autoHide || (solarExists && solarOn));
    const showSettingsSection =
      Boolean(cfg.show_settings) &&
      (showMaxPriceCtrl || showMaxDurCtrl || showReadyByCtrl || showSolarSettingsCtrl);

    // Prisfärg: Grön om aktuellt elpris <= max elpris, annars röd/amber
    const curPrice = attrs.current_price_sek;
    const maxPrice = maxPriceSt ? Number(maxPriceSt.state) : attrs.max_price_sek;
    const priceWithinCap =
      curPrice !== null &&
      curPrice !== undefined &&
      maxPrice !== null &&
      maxPrice !== undefined &&
      Number(curPrice) <= Number(maxPrice);

    // Laddtidsprogress
    const maxHours = durAttrs.max_duration_hours;
    const accSec = Number(durAttrs.accumulated_seconds || 0);
    const progressPct =
      maxHours && maxHours > 0
        ? Math.min(100, Math.round((accSec / (maxHours * 3600)) * 100))
        : null;

    // HTML-byggblock
    const headerHtml = cfg.show_header
      ? `
        <div class="card-header">
          <div class="title-wrap">
            <div class="brand-icon">
              <ha-icon icon="${escapeHtml(theme.icon)}"></ha-icon>
            </div>
            <div>
              <div class="card-title">${escapeHtml(cfg.title)}</div>
              <div class="card-subtitle">
                ${livePowerText ? `<span class="live-power">${escapeHtml(livePowerText)}</span> • ` : ""}
                <span>Status: ${escapeHtml(attrs.charger_status || "okänd")}</span>
              </div>
            </div>
          </div>
          <div class="header-badges">
            ${
              showSocBadge
                ? attrs.ev_soc_available
                  ? `<span class="soc-pill" title="Bilens batterinivå"><ha-icon icon="mdi:battery-charging-70"></ha-icon>${Math.round(Number(attrs.ev_soc_percent))} %</span>`
                  : `<span class="soc-pill soc-offline" title="Bilens batterisensor är tillfälligt otillgänglig"><ha-icon icon="mdi:battery-off-outline"></ha-icon>SoC viloläge</span>`
                : ""
            }
            <span class="status-pill">
              ${theme.pulse ? `<span class="pulse-dot"></span>` : ""}
              ${escapeHtml(theme.badge)}
            </span>
          </div>
        </div>
      `
      : "";

    const plannedHeadline = plannedSt
      ? plannedSt.state
      : reasonSt
        ? reasonSt.state
        : "Ingen status";
    const decisionSubtext = reasonSt ? reasonSt.state : "";
    const showDistinctSubtext =
      decisionSubtext && decisionSubtext !== plannedHeadline;

    const bannerHtml = cfg.show_status_banner
      ? `
        <div class="hero-banner" data-more-info="${escapeHtml(this._resolvedEntities.status_reason || "")}">
          <div class="hero-main">
            <ha-icon class="hero-icon" icon="${
              theme.pulse
                ? "mdi:flash"
                : attrs.is_paused_mid_session
                  ? "mdi:timer-pause-outline"
                  : "mdi:calendar-clock"
            }"></ha-icon>
            <div class="hero-texts">
              <div class="hero-headline">${escapeHtml(plannedHeadline)}</div>
              ${
                showDistinctSubtext
                  ? `<div class="hero-subtext">${escapeHtml(decisionSubtext)}</div>`
                  : ""
              }
            </div>
          </div>
        </div>
      `
      : "";

    const metricsHtml = showAnyMetric
      ? `
        <div class="metrics-grid">
          ${
            showPriceTile
              ? `
              <div class="metric-tile" data-more-info="${escapeHtml(costAttrs.cost_price_entity_id || this._resolvedEntities.max_price || "")}">
                <div class="metric-label">
                  <ha-icon icon="mdi:cash-clock"></ha-icon>
                  <span>Elpris nu</span>
                </div>
                <div class="metric-value ${
                  curPrice === null || curPrice === undefined
                    ? ""
                    : priceWithinCap
                      ? "price-ok"
                      : "price-high"
                }">
                  ${curPrice !== null && curPrice !== undefined ? `${formatSvNumber(curPrice, 2)} <small>kr/kWh</small>` : "–"}
                </div>
                <div class="metric-foot">
                  Pristak: ${maxPrice !== null && maxPrice !== undefined ? `${formatSvNumber(maxPrice, 2)} kr/kWh` : "–"}
                </div>
              </div>
            `
              : ""
          }
          ${
            showCostTile
              ? `
              <div class="metric-tile" data-more-info="${escapeHtml(this._resolvedEntities.session_cost || "")}">
                <div class="metric-label">
                  <ha-icon icon="mdi:currency-sek"></ha-icon>
                  <span>Laddningskostnad</span>
                </div>
                <div class="metric-value">
                  ${formatSvNumber(costSt.state, 2)} <small>kr</small>
                </div>
                <div class="metric-foot">
                  ${
                    costConfigured || Number(costAttrs.session_energy_kwh || 0) > 0
                      ? `${formatSvNumber(costAttrs.session_energy_kwh || 0, 2)} kWh${
                          costAttrs.average_price_sek_per_kwh !== null &&
                          costAttrs.average_price_sek_per_kwh !== undefined
                            ? ` • snitt ${formatSvNumber(costAttrs.average_price_sek_per_kwh, 2)} kr`
                            : ""
                        }`
                      : "Välj effekt-/energisensor i Alternativ"
                  }
                </div>
              </div>
            `
              : ""
          }
          ${
            showDurationTile
              ? `
              <div class="metric-tile" data-more-info="${escapeHtml(this._resolvedEntities.charged_duration || "")}">
                <div class="metric-label">
                  <ha-icon icon="mdi:timer-sand"></ha-icon>
                  <span>Laddad tid</span>
                </div>
                <div class="metric-value">
                  ${escapeHtml(durAttrs.formatted_duration || "0 min")}
                </div>
                <div class="metric-foot">
                  ${
                    maxHours
                      ? `Kvar: ${escapeHtml(durAttrs.remaining_formatted || "0 min")} av ${maxHours} h`
                      : "Max laddtid: Ingen begränsning"
                  }
                </div>
                ${
                  progressPct !== null
                    ? `<div class="progress-track"><div class="progress-fill" style="width:${progressPct}%"></div></div>`
                    : ""
                }
              </div>
            `
              : ""
          }
          ${
            showLastCostTile
              ? `
              <div class="metric-tile" data-more-info="${escapeHtml(this._resolvedEntities.last_session_cost || "")}">
                <div class="metric-label">
                  <ha-icon icon="mdi:receipt-text-clock-outline"></ha-icon>
                  <span>Senaste laddning</span>
                </div>
                <div class="metric-value">
                  ${lastCostKnown ? `${formatSvNumber(lastCostSt.state, 2)} <small>kr</small>` : "–"}
                </div>
                <div class="metric-foot">
                  ${
                    lastCostKnown && lastCostAttrs.energy_kwh !== null && lastCostAttrs.energy_kwh !== undefined
                      ? `${formatSvNumber(lastCostAttrs.energy_kwh, 2)} kWh • ${escapeHtml(lastCostAttrs.charged_duration || "")}`
                      : "Ingen avslutad laddning ännu"
                  }
                </div>
              </div>
            `
              : ""
          }
        </div>
      `
      : "";

    const quartersHtml = showQuartersSection
      ? `
        <div class="quarters-panel">
          <div class="section-heading">
            <ha-icon icon="mdi:chart-timeline-variant-shimmer"></ha-icon>
            <span>Utvalda billigaste kvartar (${Number(attrs.selected_quarters_count || selectedQuarters.length)} st)</span>
          </div>
          ${
            selectedQuarters.length > 0
              ? `<div class="quarter-chips">
                  ${selectedQuarters
                    .map((q) => `<span class="quarter-chip">${escapeHtml(q)}</span>`)
                    .join("")}
                </div>`
              : `<div class="quarters-empty">Inga utvalda kvartar just nu</div>`
          }
        </div>
      `
      : "";

    const controlsHtml = showControlsSection
      ? `
        <div class="controls-grid">
          ${
            showSmartBtn
              ? `
              <button type="button" class="toggle-btn ${smartOn ? "active active-primary" : ""}" data-toggle="smart_switch">
                <ha-icon icon="mdi:flash-auto"></ha-icon>
                <div class="btn-text">
                  <span class="btn-title">Smart laddning</span>
                  <span class="btn-state">${smartOn ? "På" : "Av"}</span>
                </div>
              </button>
            `
              : ""
          }
          ${
            showBoostBtn
              ? `
              <button type="button" class="toggle-btn ${boostOn ? "active active-amber" : ""}" data-toggle="boost_switch">
                <ha-icon icon="mdi:rocket-launch"></ha-icon>
                <div class="btn-text">
                  <span class="btn-title">Ladda nu (Boost)</span>
                  <span class="btn-state">${boostOn ? "Aktiv" : "Av"}</span>
                </div>
              </button>
            `
              : ""
          }
          ${
            showOptimizeBtn
              ? `
              <button type="button" class="toggle-btn ${optOn ? "active active-indigo" : ""}" data-toggle="optimize_switch">
                <ha-icon icon="mdi:chart-timeline-variant-shimmer"></ha-icon>
                <div class="btn-text">
                  <span class="btn-title">Billigaste kvartar</span>
                  <span class="btn-state">${optOn ? "På" : "Av"}</span>
                </div>
              </button>
            `
              : ""
          }
          ${
            showSolarBtn
              ? `
              <button type="button" class="toggle-btn ${solarOn ? "active active-gold" : ""}" data-toggle="solar_switch">
                <ha-icon icon="mdi:solar-power-variant"></ha-icon>
                <div class="btn-text">
                  <span class="btn-title">Solenergi</span>
                  <span class="btn-state">${solarOn ? "På" : "Av"}</span>
                </div>
              </button>
            `
              : ""
          }
        </div>
      `
      : "";

    const priceStep = Number(cfg.price_step) > 0 ? Number(cfg.price_step) : 0.1;
    const maxPriceVal = maxPriceSt ? Number(maxPriceSt.state) : 1.5;
    const durOptions =
      (maxDurSt && Array.isArray(maxDurSt.attributes.options) && maxDurSt.attributes.options) || [];
    const readyOptions =
      (readyBySt && Array.isArray(readyBySt.attributes.options) && readyBySt.attributes.options) || [];

    const settingsHtml = showSettingsSection
      ? `
        <div class="settings-panel">
          ${
            showMaxPriceCtrl
              ? `
              <div class="setting-row">
                <div class="setting-label">
                  <ha-icon icon="mdi:cash-lock"></ha-icon>
                  <div>
                    <div class="setting-title">Max elpris (pristak)</div>
                    <div class="setting-hint">SEK/kWh</div>
                  </div>
                </div>
                <div class="stepper-control">
                  <button type="button" class="step-btn" data-step-key="max_price" data-delta="${-priceStep}" aria-label="Sänk pristak">−</button>
                  <input
                    type="number"
                    class="price-input"
                    step="0.01"
                    min="${maxPriceSt.attributes.min ?? -5}"
                    max="${maxPriceSt.attributes.max ?? 20}"
                    value="${Number.isNaN(maxPriceVal) ? "1.50" : maxPriceVal.toFixed(2)}"
                    data-number-input="max_price"
                    aria-label="Max elpris i SEK/kWh"
                  />
                  <button type="button" class="step-btn" data-step-key="max_price" data-delta="${priceStep}" aria-label="Höj pristak">+</button>
                </div>
              </div>
            `
              : ""
          }
          ${
            showMaxDurCtrl
              ? `
              <div class="setting-row">
                <div class="setting-label">
                  <ha-icon icon="mdi:timer-cog-outline"></ha-icon>
                  <div>
                    <div class="setting-title">Max laddtid</div>
                    <div class="setting-hint">Aktiv tid per inkoppling</div>
                  </div>
                </div>
                <select class="ha-select" data-select-key="max_duration" aria-label="Max laddtid">
                  ${durOptions
                    .map(
                      (opt) =>
                        `<option value="${escapeHtml(opt)}" ${
                          maxDurSt.state === opt ? "selected" : ""
                        }>${escapeHtml(opt)}</option>`
                    )
                    .join("")}
                </select>
              </div>
            `
              : ""
          }
          ${
            showReadyByCtrl
              ? `
              <div class="setting-row">
                <div class="setting-label">
                  <ha-icon icon="mdi:clock-check-outline"></ha-icon>
                  <div>
                    <div class="setting-title">Färdig senast</div>
                    <div class="setting-hint">Sluttid för kvartsoptimering</div>
                  </div>
                </div>
                <select class="ha-select" data-select-key="ready_by" aria-label="Färdig senast">
                  ${readyOptions
                    .map(
                      (opt) =>
                        `<option value="${escapeHtml(opt)}" ${
                          readyBySt.state === opt ? "selected" : ""
                        }>${escapeHtml(opt)}</option>`
                    )
                    .join("")}
                </select>
              </div>
            `
              : ""
          }
          ${
            showSolarSettingsCtrl && solarBufSt
              ? `
              <div class="setting-row">
                <div class="setting-label">
                  <ha-icon icon="mdi:transmission-tower-export"></ha-icon>
                  <div>
                    <div class="setting-title">Solenergibuffert</div>
                    <div class="setting-hint">Watt (W)</div>
                  </div>
                </div>
                <div class="stepper-control">
                  <button type="button" class="step-btn" data-step-key="solar_buffer" data-delta="-100">−</button>
                  <input
                    type="number"
                    class="price-input"
                    step="10"
                    min="0"
                    max="5000"
                    value="${Math.round(Number(solarBufSt.state || 50))}"
                    data-number-input="solar_buffer"
                  />
                  <button type="button" class="step-btn" data-step-key="solar_buffer" data-delta="100">+</button>
                </div>
              </div>
            `
              : ""
          }
          ${
            showSolarSettingsCtrl && solarMinASt
              ? `
              <div class="setting-row">
                <div class="setting-label">
                  <ha-icon icon="mdi:current-ac"></ha-icon>
                  <div>
                    <div class="setting-title">Minsta laddström solenergi</div>
                    <div class="setting-hint">Ampere (A)</div>
                  </div>
                </div>
                <div class="stepper-control">
                  <button type="button" class="step-btn" data-step-key="min_solar_current" data-delta="-1">−</button>
                  <input
                    type="number"
                    class="price-input"
                    step="1"
                    min="1"
                    max="16"
                    value="${Math.round(Number(solarMinASt.state || 6))}"
                    data-number-input="min_solar_current"
                  />
                  <button type="button" class="step-btn" data-step-key="min_solar_current" data-delta="1">+</button>
                </div>
              </div>
            `
              : ""
          }
        </div>
      `
      : "";

    this.shadowRoot.innerHTML = `
      <style>${this._getStyles()}</style>
      <ha-card class="ev-card tone-${escapeHtml(theme.tone)} ${cfg.compact ? "compact" : ""}">
        <div class="card-inner">
          ${headerHtml}
          ${bannerHtml}
          ${metricsHtml}
          ${quartersHtml}
          ${controlsHtml}
          ${settingsHtml}
        </div>
      </ha-card>
    `;

    this._bindEvents();
  }

  _bindEvents() {
    const root = this.shadowRoot;
    if (!root) return;

    root.querySelectorAll("[data-more-info]").forEach((el) => {
      el.addEventListener("click", () => {
        const entityId = el.getAttribute("data-more-info");
        if (entityId) this._openMoreInfo(entityId);
      });
    });

    root.querySelectorAll("[data-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-toggle");
        if (key) this._toggleSwitch(key);
      });
    });

    root.querySelectorAll("[data-step-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-step-key");
        const delta = Number(btn.getAttribute("data-delta") || 0);
        const st = key ? this._getState(key) : null;
        if (key && st) {
          const cur = Number(st.state || 0);
          this._setNumberValue(key, cur + delta);
        }
      });
    });

    root.querySelectorAll("[data-number-input]").forEach((inp) => {
      inp.addEventListener("change", (ev) => {
        const key = inp.getAttribute("data-number-input");
        if (key) this._setNumberValue(key, ev.target.value);
      });
      inp.addEventListener("blur", () => this._flushPendingRender());
    });

    root.querySelectorAll("[data-select-key]").forEach((sel) => {
      sel.addEventListener("change", (ev) => {
        const key = sel.getAttribute("data-select-key");
        if (key) this._selectOption(key, ev.target.value);
      });
      sel.addEventListener("blur", () => this._flushPendingRender());
    });
  }

  _flushPendingRender() {
    if (!this._pendingRender || !this._hass) return;
    this._pendingRender = false;
    this._lastSignature = this._computeStateSignature();
    this._render();
  }

  _getStyles() {
    return `
      :host {
        display: block;
        --ev-accent: #64748b;
        --ev-accent-soft: rgba(100, 116, 139, 0.14);
        --ev-surface: color-mix(in srgb, var(--primary-text-color, #1e293b) 5%, var(--card-background-color, var(--ha-card-background, #ffffff)));
        --ev-border: color-mix(in srgb, var(--primary-text-color, #1e293b) 10%, transparent);
      }
      .ev-card {
        overflow: hidden;
        border-radius: var(--ha-card-border-radius, 18px);
        transition: border-color 0.25s ease, box-shadow 0.25s ease;
      }
      .ev-card.tone-emerald {
        --ev-accent: #10b981;
        --ev-accent-soft: rgba(16, 185, 129, 0.15);
      }
      .ev-card.tone-amber {
        --ev-accent: #f59e0b;
        --ev-accent-soft: rgba(245, 158, 11, 0.16);
      }
      .ev-card.tone-gold {
        --ev-accent: #eab308;
        --ev-accent-soft: rgba(234, 179, 8, 0.16);
      }
      .ev-card.tone-sky {
        --ev-accent: #0ea5e9;
        --ev-accent-soft: rgba(14, 165, 233, 0.15);
      }
      .ev-card.tone-indigo {
        --ev-accent: #6366f1;
        --ev-accent-soft: rgba(99, 102, 241, 0.15);
      }
      .ev-card.tone-teal {
        --ev-accent: #14b8a6;
        --ev-accent-soft: rgba(20, 184, 166, 0.15);
      }
      .ev-card.tone-danger {
        --ev-accent: #ef4444;
        --ev-accent-soft: rgba(239, 68, 68, 0.15);
      }
      .ev-card.tone-neutral {
        --ev-accent: #64748b;
        --ev-accent-soft: rgba(100, 116, 139, 0.13);
      }

      .card-inner {
        padding: 18px;
        display: flex;
        flex-direction: column;
        gap: 14px;
      }
      .ev-card.compact .card-inner {
        padding: 14px;
        gap: 10px;
      }

      /* Header */
      .card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
      }
      .title-wrap {
        display: flex;
        align-items: center;
        gap: 12px;
        min-width: 0;
      }
      .brand-icon {
        width: 42px;
        height: 42px;
        border-radius: 13px;
        background: var(--ev-accent-soft);
        color: var(--ev-accent);
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
      }
      .brand-icon ha-icon {
        --mdc-icon-size: 23px;
      }
      .card-title {
        font-size: 1.05rem;
        font-weight: 700;
        color: var(--primary-text-color);
        line-height: 1.25;
      }
      .card-subtitle {
        font-size: 0.78rem;
        color: var(--secondary-text-color);
        margin-top: 2px;
      }
      .live-power {
        color: var(--ev-accent);
        font-weight: 700;
      }
      .header-badges {
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }
      .soc-pill,
      .status-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 5px 11px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        white-space: nowrap;
      }
      .soc-pill {
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
        color: var(--primary-text-color);
      }
      .soc-pill ha-icon {
        --mdc-icon-size: 16px;
        color: #10b981;
      }
      .soc-pill.soc-offline {
        color: var(--secondary-text-color);
      }
      .soc-pill.soc-offline ha-icon {
        color: var(--secondary-text-color);
      }
      .status-pill {
        background: var(--ev-accent-soft);
        color: var(--ev-accent);
        border: 1px solid color-mix(in srgb, var(--ev-accent) 30%, transparent);
      }
      .pulse-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: var(--ev-accent);
        box-shadow: 0 0 0 0 var(--ev-accent);
        animation: ev-pulse 1.8s infinite;
      }
      @keyframes ev-pulse {
        0% { transform: scale(0.95); opacity: 1; }
        50% { transform: scale(1.25); opacity: 0.55; }
        100% { transform: scale(0.95); opacity: 1; }
      }

      /* Hero Status Banner */
      .hero-banner {
        padding: 13px 15px;
        border-radius: 14px;
        background: linear-gradient(
          135deg,
          var(--ev-accent-soft) 0%,
          var(--ev-surface) 100%
        );
        border: 1px solid color-mix(in srgb, var(--ev-accent) 24%, var(--ev-border));
        cursor: pointer;
        transition: transform 0.15s ease;
      }
      .hero-banner:hover {
        transform: translateY(-1px);
      }
      .hero-main {
        display: flex;
        align-items: flex-start;
        gap: 11px;
      }
      .hero-icon {
        color: var(--ev-accent);
        --mdc-icon-size: 22px;
        margin-top: 1px;
        flex-shrink: 0;
      }
      .hero-texts {
        min-width: 0;
      }
      .hero-headline {
        font-size: 0.95rem;
        font-weight: 700;
        color: var(--primary-text-color);
        line-height: 1.35;
      }
      .hero-subtext {
        font-size: 0.8rem;
        color: var(--secondary-text-color);
        margin-top: 3px;
        line-height: 1.35;
      }

      /* Metrics Grid */
      .metrics-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
        gap: 10px;
      }
      .metric-tile {
        padding: 12px 13px;
        border-radius: 13px;
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
        cursor: pointer;
        display: flex;
        flex-direction: column;
        gap: 4px;
        transition: border-color 0.15s ease;
      }
      .metric-tile:hover {
        border-color: color-mix(in srgb, var(--ev-accent) 45%, var(--ev-border));
      }
      .metric-label {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 0.76rem;
        font-weight: 600;
        color: var(--secondary-text-color);
      }
      .metric-label ha-icon {
        --mdc-icon-size: 16px;
        color: var(--ev-accent);
      }
      .metric-value {
        font-size: 1.22rem;
        font-weight: 750;
        color: var(--primary-text-color);
        line-height: 1.2;
        margin-top: 2px;
      }
      .metric-value small {
        font-size: 0.78rem;
        font-weight: 600;
        color: var(--secondary-text-color);
      }
      .metric-value.price-ok {
        color: #10b981;
      }
      .metric-value.price-high {
        color: #f59e0b;
      }
      .metric-foot {
        font-size: 0.73rem;
        color: var(--secondary-text-color);
        line-height: 1.3;
      }
      .progress-track {
        height: 5px;
        width: 100%;
        border-radius: 999px;
        background: color-mix(in srgb, var(--primary-text-color) 12%, transparent);
        overflow: hidden;
        margin-top: 5px;
      }
      .progress-fill {
        height: 100%;
        border-radius: 999px;
        background: var(--ev-accent);
        transition: width 0.35s ease;
      }

      /* Utvalda kvartar */
      .quarters-panel {
        padding: 12px 14px;
        border-radius: 13px;
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
      }
      .section-heading {
        display: flex;
        align-items: center;
        gap: 7px;
        font-size: 0.8rem;
        font-weight: 700;
        color: var(--primary-text-color);
        margin-bottom: 8px;
      }
      .section-heading ha-icon {
        --mdc-icon-size: 17px;
        color: #6366f1;
      }
      .quarter-chips {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
      }
      .quarter-chip {
        display: inline-flex;
        align-items: center;
        padding: 4px 10px;
        border-radius: 8px;
        font-size: 0.75rem;
        font-weight: 600;
        background: rgba(99, 102, 241, 0.12);
        color: var(--primary-text-color);
        border: 1px solid rgba(99, 102, 241, 0.25);
      }
      .quarters-empty {
        font-size: 0.78rem;
        color: var(--secondary-text-color);
      }

      /* Styrknappar */
      .controls-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(138px, 1fr));
        gap: 9px;
      }
      .toggle-btn {
        appearance: none;
        border: 1px solid var(--ev-border);
        background: var(--ev-surface);
        color: var(--primary-text-color);
        border-radius: 13px;
        padding: 10px 12px;
        display: flex;
        align-items: center;
        gap: 10px;
        cursor: pointer;
        text-align: left;
        font-family: inherit;
        transition: all 0.16s ease;
      }
      .toggle-btn:hover {
        border-color: color-mix(in srgb, var(--primary-text-color) 28%, transparent);
      }
      .toggle-btn ha-icon {
        --mdc-icon-size: 21px;
        color: var(--secondary-text-color);
        flex-shrink: 0;
      }
      .btn-text {
        display: flex;
        flex-direction: column;
        min-width: 0;
      }
      .btn-title {
        font-size: 0.81rem;
        font-weight: 700;
        line-height: 1.2;
      }
      .btn-state {
        font-size: 0.72rem;
        color: var(--secondary-text-color);
        margin-top: 2px;
      }
      .toggle-btn.active-primary {
        background: rgba(16, 185, 129, 0.14);
        border-color: rgba(16, 185, 129, 0.42);
      }
      .toggle-btn.active-primary ha-icon,
      .toggle-btn.active-primary .btn-state {
        color: #10b981;
        font-weight: 700;
      }
      .toggle-btn.active-amber {
        background: rgba(245, 158, 11, 0.16);
        border-color: rgba(245, 158, 11, 0.48);
      }
      .toggle-btn.active-amber ha-icon,
      .toggle-btn.active-amber .btn-state {
        color: #f59e0b;
        font-weight: 700;
      }
      .toggle-btn.active-indigo {
        background: rgba(99, 102, 241, 0.15);
        border-color: rgba(99, 102, 241, 0.45);
      }
      .toggle-btn.active-indigo ha-icon,
      .toggle-btn.active-indigo .btn-state {
        color: #6366f1;
        font-weight: 700;
      }
      .toggle-btn.active-gold {
        background: rgba(234, 179, 8, 0.16);
        border-color: rgba(234, 179, 8, 0.45);
      }
      .toggle-btn.active-gold ha-icon,
      .toggle-btn.active-gold .btn-state {
        color: #eab308;
        font-weight: 700;
      }

      /* Snabbinställningar */
      .settings-panel {
        display: flex;
        flex-direction: column;
        gap: 8px;
        padding-top: 4px;
        border-top: 1px solid var(--ev-border);
      }
      .setting-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 6px 4px;
      }
      .setting-label {
        display: flex;
        align-items: center;
        gap: 10px;
        min-width: 0;
      }
      .setting-label ha-icon {
        --mdc-icon-size: 19px;
        color: var(--secondary-text-color);
        flex-shrink: 0;
      }
      .setting-title {
        font-size: 0.83rem;
        font-weight: 650;
        color: var(--primary-text-color);
      }
      .setting-hint {
        font-size: 0.71rem;
        color: var(--secondary-text-color);
      }
      .stepper-control {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
        border-radius: 10px;
        padding: 3px;
      }
      .step-btn {
        appearance: none;
        border: none;
        background: transparent;
        color: var(--primary-text-color);
        width: 28px;
        height: 28px;
        border-radius: 7px;
        font-size: 1.05rem;
        font-weight: 700;
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
      }
      .step-btn:hover {
        background: color-mix(in srgb, var(--primary-text-color) 10%, transparent);
      }
      .price-input {
        width: 64px;
        border: none;
        background: transparent;
        color: var(--primary-text-color);
        font-size: 0.86rem;
        font-weight: 700;
        text-align: center;
        font-family: inherit;
        outline: none;
      }
      .ha-select {
        background: var(--ev-surface);
        color: var(--primary-text-color);
        border: 1px solid var(--ev-border);
        border-radius: 10px;
        padding: 7px 10px;
        font-size: 0.82rem;
        font-weight: 650;
        font-family: inherit;
        cursor: pointer;
        outline: none;
        max-width: 175px;
      }

      .empty-state {
        padding: 20px;
        display: flex;
        align-items: center;
        gap: 14px;
        color: var(--secondary-text-color);
      }
      .empty-state ha-icon {
        --mdc-icon-size: 32px;
      }
      .empty-state strong {
        color: var(--primary-text-color);
        display: block;
        margin-bottom: 4px;
      }
      .empty-state p {
        margin: 0;
        font-size: 0.82rem;
      }
    `;
  }
}

if (!customElements.get("smart-ev-charging-card")) {
  customElements.define("smart-ev-charging-card", SmartEvChargingCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "smart-ev-charging-card")) {
  window.customCards.push({
    type: "smart-ev-charging-card",
    name: "Avancerad Elbilsladdning",
    description:
      "Komplett styr- och översiktskort för Avancerad Elbilsladdning med elpris, laddningskostnad, valda kvartar och styrbara show_*-flaggor.",
    preview: true,
  });
}

console.info(
  `%c SMART-EV-CHARGING-CARD %c v${CARD_VERSION} `,
  "background:#10b981;color:#fff;font-weight:700;padding:2px 6px;border-radius:4px 0 0 4px;",
  "background:#1e293b;color:#fff;font-weight:600;padding:2px 6px;border-radius:0 4px 4px 0;"
);
