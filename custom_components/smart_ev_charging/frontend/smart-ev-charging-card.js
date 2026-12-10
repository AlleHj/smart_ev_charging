// Version: 2026-12-10 - Komplett Lovelace Custom Card + Visuell Editor för Avancerad Elbilsladdning
/**
 * Smart EV Charging Card (custom:smart-ev-charging-card)
 *
 * Komplett styr- och översiktskort för Avancerad Elbilsladdning (smart_ev_charging):
 * - Automatisk entitetsupptäckt (inget krav på manuell entitetslistning).
 * - Inbyggd interaktiv kvartsprisgraf med pristakslinje och markerade utvalda kvartar.
 * - Knappar för Aktivera Smart laddning, Ladda nu (Boost), Optimera billigaste kvartar,
 *   Aktivera solenergiladdning, Veckoschema (öppnar schemaredigeraren) och Laddboxens Huvudbrytare.
 * - Svenska Easee-statusar, klickbar SoC med målnivå (t.ex. 62 % -> 80 %), dynamisk ström & solöverskott.
 * - Stöd för både YAML-kod (show_*: true/false + auto_hide) OCH visuell kortredigerare i Home Assistant UI.
 */

const CARD_VERSION = "1.6.0";

// Standardordning (uppifrån och ned) på ALLA enskilda rutor i kortet. Varje ruta kan flyttas
// fritt före/efter vilken annan ruta som helst via YAML (layout_order) eller dra-och-släpp
// / upp-ned-pilar i kortredigeraren. Sammanhängande rutor av samma typ grupperas automatiskt.
const DEFAULT_LAYOUT_ORDER = [
  "header",
  "banner",
  "chart",
  "tile_price",
  "tile_cost",
  "tile_duration",
  "tile_last_cost",
  "quarters",
  "mode_selector",
  "btn_boost",
  "btn_optimize",
  "btn_schedule",
  "btn_main_switch",
  "set_max_price",
  "set_max_duration",
  "set_ready_by",
  "set_solar_buffer",
  "set_solar_min",
];
const LAYOUT_LABELS = {
  header: "Sidhuvud (titel, anslutning & läge)",
  banner: "Prognos- & beslutsruta",
  chart: "Kvartsprisgraf",
  tile_price: "Ruta: Elpris nu",
  tile_cost: "Ruta: Pågående laddningskostnad",
  tile_duration: "Ruta: Laddad tid",
  tile_last_cost: "Ruta: Senaste laddning",
  quarters: "Utvalda billigaste kvartar",
  mode_selector: "Laddningsläge (Av / Smartladda / Solenergiladda)",
  btn_boost: "Knapp: Ladda nu (Boost)",
  btn_optimize: "Knapp: Billigaste kvartar",
  btn_schedule: "Knapp: Laddningstider schema",
  btn_main_switch: "Knapp: Huvudbrytare laddbox",
  set_max_price: "Inställning: Max elpris (pristak)",
  set_max_duration: "Inställning: Max laddtid",
  set_ready_by: "Inställning: Färdig senast",
  set_solar_buffer: "Inställning: Solenergibuffert",
  set_solar_min: "Inställning: Minsta laddström solenergi",
};

/** Returnerar rutans grupptyp (sammanhängande rutor av samma typ delar behållare). */
function layoutKind(key) {
  if (key.startsWith("tile_")) return "tile";
  if (key === "mode_selector" || key.startsWith("btn_")) return "ctrl";
  if (key.startsWith("set_")) return "setting";
  return "single";
}

/**
 * Normaliserar en ordningslista: behåller giltiga unika nycklar i användarens ordning och
 * lägger automatiskt till saknade nycklar sist (så inget kan försvinna av misstag).
 */
function normalizeOrder(userOrder, defaults) {
  const result = [];
  if (Array.isArray(userOrder)) {
    for (const key of userOrder) {
      if (defaults.includes(key) && !result.includes(key)) result.push(key);
    }
  }
  for (const key of defaults) {
    if (!result.includes(key)) result.push(key);
  }
  return result;
}

const DEFAULT_CONFIG = {
  title: "Avancerad Elbilsladdning",
  auto_hide: true,
  compact: false,
  price_step: 0.1,
  // Stil på lägesväljaren för Av / Smartladda / Solenergiladda: "dropdown" eller "segmented"
  mode_selector_style: "dropdown",
  // Ordning på varje enskild ruta (standard = nuvarande layout)
  layout_order: [...DEFAULT_LAYOUT_ORDER],
  // Informationspaneler & graf (true / false)
  show_header: true,
  show_connection_badge: true,
  show_soc: true,
  show_status_banner: true,
  show_price_chart: true,
  show_metrics: true,
  show_price: true,
  show_cost: true,
  show_duration: true,
  show_last_cost: true,
  show_selected_quarters: true,
  // Lägesväljare & styrknappar (true / false)
  show_controls: true,
  show_mode_selector: true,
  show_smart_button: true,
  show_solar_button: true,
  show_boost_button: true,
  show_optimize_button: true,
  show_schedule_button: true,
  show_main_switch_button: false,
  // Snabbreglage längst ner (true / false)
  show_settings: true,
  show_max_price: true,
  show_max_duration: true,
  show_ready_by: true,
  show_solar_settings: true,
};

const EASEE_STATUS_SV = {
  disconnected: "Frånkopplad",
  car_disconnected: "Frånkopplad",
  awaiting_start: "Väntar på start",
  awaiting_smart_start: "Väntar på smart start",
  awaiting_scheduled_start: "Väntar på laddboxschema",
  awaiting_schedule: "Väntar på schema",
  ready_to_charge: "Redo att ladda",
  charger_ready: "Laddbox redo",
  standby: "Viloläge",
  start_charging: "Startar laddning",
  charging: "Laddar aktivt",
  stop_charging: "Stoppar laddning",
  paused: "Pausad",
  paused_due_to_equalizer: "Begränsad av Equalizer",
  awaiting_load_balancing: "Väntar på lastbalansering",
  completed: "Färdigladdad av bilen",
  awaiting_authorization: "Kräver RFID-auktorisering",
  authenticating: "Verifierar RFID",
  de_authorizing: "Avslutar auktorisering",
  offline: "Offline",
  searching_for_master: "Söker huvudenhet",
  erratic_ev: "Felaktig signal från bil",
  error: "Laddarfel",
  error_temperature_too_high: "För hög temperatur",
  error_dead_powerboard: "Effektkortsfel",
  error_overcurrent: "Överström",
  error_pen_fault: "PEN-jordfel",
  unknown: "Okänd status",
  unavailable: "Otillgänglig",
};

const ENTITY_SPECS = {
  smart_switch: {
    domain: "switch",
    translationKey: "smart_charging_enabled",
    uniqueSuffix: "_smart_charging_enabled",
    idPatterns: [
      "_smartladda",
      "_smartladdning",
      "_enable_smart_charging",
      "_aktivera_smart_laddning",
      "_smart_charging_enabled",
    ],
  },
  boost_switch: {
    domain: "switch",
    translationKey: "boost_charge_now",
    uniqueSuffix: "_boost_charge_now",
    idPatterns: [
      "_charge_now_boost",
      "_ladda_nu_boost",
      "_boost_charge_now",
    ],
  },
  optimize_switch: {
    domain: "switch",
    translationKey: "optimize_cheapest_quarters",
    uniqueSuffix: "_optimize_cheapest_quarters",
    idPatterns: [
      "_optimize_cheapest_quarters",
      "_optimera_billigaste_kvartar",
    ],
  },
  solar_switch: {
    domain: "switch",
    translationKey: "solar_surplus_charging_enabled",
    uniqueSuffix: "_solar_surplus_charging_enabled",
    idPatterns: [
      "_solenergiladda",
      "_enable_solar_charging",
      "_aktivera_solenergiladdning",
      "_solar_surplus_charging_enabled",
    ],
  },
  max_price: {
    domain: "number",
    translationKey: "max_charging_price",
    uniqueSuffix: "_max_charging_price",
    idPatterns: [
      "_max_electricity_price",
      "_max_elpris",
      "_max_charging_price",
    ],
  },
  solar_buffer: {
    domain: "number",
    translationKey: "solar_charging_buffer",
    uniqueSuffix: "_solar_charging_buffer",
    idPatterns: [
      "_solar_power_buffer",
      "_solenergibuffert",
      "_solar_charging_buffer",
    ],
  },
  min_solar_current: {
    domain: "number",
    translationKey: "min_solar_charging_current",
    uniqueSuffix: "_min_solar_charging_current",
    idPatterns: [
      "_min_solar_charging_current",
      "_minsta_laddstrom_solenergi",
    ],
  },
  max_duration: {
    domain: "select",
    translationKey: "max_charge_duration",
    uniqueSuffix: "_max_charge_duration",
    idPatterns: [
      "_max_charging_duration",
      "_max_laddtid",
      "_max_charge_duration",
    ],
  },
  ready_by: {
    domain: "select",
    translationKey: "ready_by_time",
    uniqueSuffix: "_ready_by_time",
    idPatterns: ["_ready_by", "_fardig_senast", "_ready_by_time"],
  },
  control_mode: {
    domain: "sensor",
    translationKey: "active_control_mode",
    uniqueSuffix: "_active_control_mode",
    idPatterns: ["_active_control_mode", "_aktivt_styrningslage"],
  },
  status_reason: {
    domain: "sensor",
    translationKey: "charging_status_reason",
    uniqueSuffix: "_charging_status_reason",
    idPatterns: [
      "_charging_decision",
      "_laddningsbeslut",
      "_charging_status_reason",
    ],
  },
  planned_start: {
    domain: "sensor",
    translationKey: "planned_charging_start",
    uniqueSuffix: "_planned_charging_start",
    idPatterns: ["_planned_charging_start", "_planerad_laddstart"],
  },
  charged_duration: {
    domain: "sensor",
    translationKey: "charged_duration",
    uniqueSuffix: "_charged_duration",
    idPatterns: ["_charged_time", "_laddad_tid", "_charged_duration"],
  },
  session_cost: {
    domain: "sensor",
    translationKey: "session_charging_cost",
    uniqueSuffix: "_session_charging_cost",
    idPatterns: [
      "_charging_cost",
      "_laddningskostnad",
      "_session_charging_cost",
    ],
  },
  last_session_cost: {
    domain: "sensor",
    translationKey: "last_session_charging_cost",
    uniqueSuffix: "_last_session_charging_cost",
    idPatterns: [
      "_last_charging_cost",
      "_senaste_laddningskostnad",
      "_last_session_charging_cost",
    ],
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

function translateEaseeStatus(rawStatus) {
  const key = String(rawStatus || "unknown").trim().toLowerCase();
  return EASEE_STATUS_SV[key] || rawStatus || "Okänd";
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
    this._selectOpenUntil = 0;
    this._dirtyInputEl = null;
  }

  static getConfigElement() {
    return document.createElement("smart-ev-charging-card-editor");
  }

  static getStubConfig() {
    return {
      title: "Avancerad Elbilsladdning",
      auto_hide: true,
      mode_selector_style: "dropdown",
      show_connection_badge: true,
      show_mode_selector: true,
      show_price_chart: true,
      show_smart_button: true,
      show_solar_button: true,
      show_boost_button: true,
      show_optimize_button: true,
      show_schedule_button: true,
      show_main_switch_button: false,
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

    const activeEl = this.shadowRoot && this.shadowRoot.activeElement;
    const isTypingInput = Boolean(
      activeEl && activeEl.tagName === "INPUT" && this._dirtyInputEl === activeEl
    );
    const isSelectMenuOpen = Boolean(
      activeEl && activeEl.tagName === "SELECT" && Date.now() < this._selectOpenUntil
    );
    if (isTypingInput || isSelectMenuOpen) {
      this._pendingRender = true;
      return;
    }

    this._lastSignature = signature;
    this._pendingRender = false;
    this._render();
  }

  getCardSize() {
    return this._config.compact ? 6 : 8;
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

    const regEntries = hass.entities ? Object.values(hass.entities) : [];
    const smartEntries = regEntries.filter(
      (item) =>
        item &&
        item.platform === "smart_ev_charging" &&
        (!targetEntryId || item.config_entry_id === targetEntryId)
    );

    // Hitta även status_reason-sensorn via dess unika attributsignatur så vi alltid
    // har tillgång till coordinatorns exakta internal_entity_ids-karta
    let backendEntityMap = {};
    const statusByAttrId = Object.keys(hass.states).find((id) => {
      if (!id.startsWith("sensor.")) return false;
      const st = hass.states[id];
      return (
        st &&
        st.attributes &&
        "cheapest_quarters_active" in st.attributes &&
        "target_current_a" in st.attributes
      );
    });
    if (statusByAttrId && hass.states[statusByAttrId]) {
      backendEntityMap = hass.states[statusByAttrId].attributes.internal_entity_ids || {};
    }

    for (const [key, spec] of Object.entries(ENTITY_SPECS)) {
      // 1. Manuell override i YAML
      if (overrides[key] && hass.states[overrides[key]]) {
        resolved[key] = overrides[key];
        continue;
      }

      // 2. Exakt entity_id från koordinatorns EntityRegistry-uppslag
      if (backendEntityMap[key] && hass.states[backendEntityMap[key]]) {
        resolved[key] = backendEntityMap[key];
        continue;
      }

      // 3. Matcha via translation_key (eller unique_id) i hass.entities (list_for_display)
      const byRegistry = smartEntries.find(
        (item) =>
          item.entity_id &&
          item.entity_id.startsWith(`${spec.domain}.`) &&
          (item.translation_key === spec.translationKey ||
            (item.unique_id && item.unique_id.endsWith(spec.uniqueSuffix)))
      );
      if (byRegistry && hass.states[byRegistry.entity_id]) {
        resolved[key] = byRegistry.entity_id;
        continue;
      }

      // 4. Fallback: Matcha via svenska/engelska entity_id-mönster i hass.states
      const allIds = Object.keys(hass.states).filter((id) =>
        id.startsWith(`${spec.domain}.`)
      );
      const byPattern = allIds.find((id) => {
        const lower = id.toLowerCase();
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
        continue;
      }

      if (key === "status_reason" && statusByAttrId) {
        resolved[key] = statusByAttrId;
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
        if (key === "session_cost" && st.attributes && st.attributes.power_energy_entity_id) {
          const pwrSt = hass.states[st.attributes.power_energy_entity_id];
          if (pwrSt) {
            parts.push(`pwr:${pwrSt.state}:${pwrSt.attributes.unit_of_measurement || ""}`);
          }
        }
        if (key === "status_reason" && st.attributes) {
          for (const extKey of [
            "charger_enabled_switch_id",
            "time_schedule_entity_id",
            "ev_soc_entity_id",
          ]) {
            const extId = st.attributes[extKey];
            if (extId && hass.states[extId]) {
              parts.push(`${extKey}:${hass.states[extId].state}`);
            }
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

  _toggleEntityId(entityId) {
    if (!entityId || !this._hass) return;
    const domain = entityId.split(".")[0];
    if (domain === "switch" || domain === "input_boolean") {
      this._hass.callService(domain, "toggle", { entity_id: entityId });
    } else {
      this._openMoreInfo(entityId);
    }
  }

  _toggleSwitch(key) {
    const entityId = this._resolvedEntities[key];
    if (!entityId) return;
    this._toggleEntityId(entityId);
  }

  _setChargingMode(targetMode) {
    if (!this._hass) return;
    const smartId = this._resolvedEntities.smart_switch;
    const solarId = this._resolvedEntities.solar_switch;
    const smartSt = this._getState("smart_switch");
    const solarSt = this._getState("solar_switch");
    const isSmartOn = Boolean(smartSt && smartSt.state === "on");
    const isSolarOn = Boolean(solarSt && solarSt.state === "on");

    if (targetMode === "smart") {
      if (solarId && isSolarOn) {
        this._hass.callService("switch", "turn_off", { entity_id: solarId });
      }
      if (smartId && !isSmartOn) {
        this._hass.callService("switch", "turn_on", { entity_id: smartId });
      }
    } else if (targetMode === "solar") {
      if (smartId && isSmartOn) {
        this._hass.callService("switch", "turn_off", { entity_id: smartId });
      }
      if (solarId && !isSolarOn) {
        this._hass.callService("switch", "turn_on", { entity_id: solarId });
      }
    } else {
      if (smartId && isSmartOn) {
        this._hass.callService("switch", "turn_off", { entity_id: smartId });
      }
      if (solarId && isSolarOn) {
        this._hass.callService("switch", "turn_off", { entity_id: solarId });
      }
    }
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

  _deriveConnectionStatus(attrs) {
    const chargerStatus = String(attrs.charger_status || "unknown")
      .trim()
      .toLowerCase();

    if (chargerStatus === "disconnected" || chargerStatus === "car_disconnected") {
      return {
        connected: false,
        label: "Ej ansluten",
        icon: "mdi:power-plug-off-outline",
        cssClass: "conn-disconnected",
      };
    }
    if (
      chargerStatus === "offline" ||
      chargerStatus === "searching_for_master" ||
      chargerStatus === "unknown" ||
      chargerStatus === "unavailable"
    ) {
      return {
        connected: false,
        label:
          chargerStatus === "offline" || chargerStatus === "searching_for_master"
            ? "Laddare offline"
            : "Status okänd",
        icon: "mdi:lan-disconnect",
        cssClass: "conn-offline",
      };
    }
    return {
      connected: true,
      label: "Bil ansluten",
      icon: "mdi:ev-plug-type2",
      cssClass: "conn-connected",
    };
  }

  _deriveThemeStatus(modeState, reasonState, attrs, smartOn = false, solarOn = false, showConnBadge = true) {
    const chargerStatus = String(attrs.charger_status || "unknown").toLowerCase();
    const mode = modeState ? modeState.state : "AV";
    const reason = reasonState ? String(reasonState.state) : "";

    if (
      attrs.charger_main_switch_on === false ||
      reason.startsWith("Blockerad:") ||
      chargerStatus.includes("error") ||
      chargerStatus === "offline"
    ) {
      return {
        tone: "danger",
        badge: attrs.charger_main_switch_on === false ? "Huvudbrytare AV" : "Blockerad / Fel",
        icon: "mdi:alert-octagon-outline",
        pulse: false,
      };
    }
    if (chargerStatus === "disconnected" || chargerStatus === "car_disconnected") {
      const idleBadge = showConnBadge
        ? smartOn
          ? "Smartladda redo"
          : solarOn
            ? "Solenergi redo"
            : "Läge: Av"
        : "Ingen bil ansluten";
      return {
        tone: "neutral",
        badge: idleBadge,
        icon: "mdi:ev-station",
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
    if (
      chargerStatus === "paused_due_to_equalizer" ||
      chargerStatus === "awaiting_load_balancing"
    ) {
      return {
        tone: "amber",
        badge: "Lastbalanserar",
        icon: "mdi:scale-balance",
        pulse: false,
      };
    }
    if (chargerStatus === "charging" || chargerStatus === "start_charging") {
      const shownAmps =
        attrs.dynamic_current_a !== null &&
        attrs.dynamic_current_a !== undefined &&
        attrs.dynamic_current_a > 0
          ? Math.min(Number(attrs.target_current_a || 16), Number(attrs.dynamic_current_a))
          : attrs.target_current_a || 16;
      if (mode === "BOOST") {
        return {
          tone: "amber",
          badge: `Boost • ${shownAmps} A`,
          icon: "mdi:rocket-launch",
          pulse: true,
        };
      }
      if (mode === "SOLENERGI") {
        return {
          tone: "gold",
          badge: `Solenergi • ${shownAmps} A`,
          icon: "mdi:solar-power-variant",
          pulse: true,
        };
      }
      return {
        tone: "emerald",
        badge: `Laddar • ${shownAmps} A`,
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
      badge: mode === "AV" ? "Manuellt / Av" : mode,
      icon: "mdi:ev-station",
      pulse: false,
    };
  }

  _buildPriceChartHtml(bars, maxPrice, optOn, hasDurationLimit, priceEntityId) {
    if (!Array.isArray(bars) || bars.length === 0) {
      return `
        <div class="chart-panel">
          <div class="chart-header">
            <span class="chart-title"><ha-icon icon="mdi:chart-bar"></ha-icon>Kommande kvartspriser</span>
            <span class="chart-readout">Väntar på prisdata från Elpris Kvart</span>
          </div>
        </div>
      `;
    }

    const prices = bars.map((b) => Number(b.p || 0));
    const capVal =
      maxPrice !== null && maxPrice !== undefined && !Number.isNaN(Number(maxPrice))
        ? Number(maxPrice)
        : null;
    const minVal = Math.min(0, ...prices, capVal !== null ? capVal : 0);
    const maxVal = Math.max(0.5, ...prices, capVal !== null ? capVal * 1.08 : 0.5);
    const span = Math.max(0.1, maxVal - minVal);

    const svgW = 640;
    const svgH = 104;
    const padTop = 9;
    const padBottom = 4;
    const plotH = svgH - padTop - padBottom;
    const toY = (v) => padTop + ((maxVal - v) / span) * plotH;
    const zeroY = toY(0);
    const capY =
      capVal !== null ? Math.max(padTop, Math.min(padTop + plotH, toY(capVal))) : null;

    const count = bars.length;
    const slotW = svgW / count;
    const gap = count > 96 ? 0.8 : count > 48 ? 1.3 : 2.2;
    const barW = Math.max(1.4, slotW - gap);

    // Dekoda flaggor (stödjer både bitmask 'f' och äldre fält 'sel'/'ok'/'sch'/'now')
    const decoded = bars.map((bar) => {
      const f = typeof bar.f === "number" ? bar.f : null;
      const isSelected = Boolean(
        optOn && (bar.sel === true || (f !== null && (f & 1) !== 0))
      );
      const isOk = f !== null ? (f & 2) !== 0 : Boolean(bar.ok);
      const isSched = f !== null ? (f & 4) !== 0 : bar.sch !== false;
      const isNow = f !== null ? (f & 8) !== 0 : Boolean(bar.now);
      const endStr = bar.e || bar.end || "";
      return {
        ...bar,
        endStr,
        isSelected,
        isOk,
        isSched,
        isNow,
      };
    });

    const hasAnySelected = decoded.some((b) => b.isSelected);
    const hasBlockedSchedule = decoded.some((b) => !b.isSched);

    // Skapa skarp 45°-streckning för tider som spärras av laddschemat (kompenserar för SVG:ns breddskalning)
    const hatchW = Number(Math.max(3.5, (svgW / 340) * 6).toFixed(2));
    const hatchH = 6;
    const schedBlockedRails = [];
    const schedBoundaryLines = [];
    if (hasBlockedSchedule) {
      let blockStart = -1;
      for (let i = 0; i <= count; i++) {
        const blocked = i < count && !decoded[i].isSched;
        if (i > 0 && i < count && decoded[i].isSched !== decoded[i - 1].isSched) {
          const bx = (i * slotW).toFixed(2);
          schedBoundaryLines.push(
            `<line x1="${bx}" y1="${padTop - 2}" x2="${bx}" y2="${svgH}" class="sched-boundary-line" />`
          );
        }
        if (blocked && blockStart === -1) {
          blockStart = i;
        } else if (!blocked && blockStart !== -1) {
          const rx = (blockStart * slotW).toFixed(2);
          const rw = ((i - blockStart) * slotW).toFixed(2);
          schedBlockedRails.push(
            `<rect x="${rx}" y="${(svgH - 1.2).toFixed(2)}" width="${rw}" height="2.2" rx="1.1" class="sched-blocked-rail" />`
          );
          blockStart = -1;
        }
      }
    }

    const rects = [];
    const midnightLines = [];
    const xTicksHtml = [];
    // Välj minsta jämna timsteg (delare i 24 så 00:00 alltid träffas) som ger minst ~15,5 % avstånd
    const hourInterval =
      [1, 2, 3, 4, 6].find((h) => ((4 * h) / Math.max(1, count)) * 100 >= 15.5) || 6;
    // Konservativ etikettbredd (%) och minimimellanrum (%) så två klockslag ALDRIG kan överlappa
    // ens på smala mobilskärmar (~280 px kortbredd)
    const tickWidthPct = 10.5;
    const minTickGapPct = 3.0;
    let lastTickRightPct = -Infinity;

    decoded.forEach((bar, idx) => {
      const p = Number(bar.p || 0);
      const x = idx * slotW + (slotW - barW) / 2;
      const valY = toY(p);
      const y = p >= 0 ? valY : zeroY;
      const h = Math.max(2.2, Math.abs(zeroY - valY));

      if (idx > 0 && bar.t === "00:00") {
        const lineX = (idx * slotW).toFixed(2);
        midnightLines.push(
          `<line x1="${lineX}" y1="${padTop - 2}" x2="${lineX}" y2="${svgH}" class="midnight-line" />`
        );
      }

      let fill = optOn && hasAnySelected ? "rgba(245, 158, 11, 0.42)" : "#f59e0b";
      let statusLabel = "Över pristak";
      if (bar.isSelected) {
        fill = "#6366f1";
        statusLabel = "★ Utvald billigaste kvart";
      } else if (!bar.isSched) {
        fill = "url(#ev-sched-hatch)";
        statusLabel = "Ej tillåten tid (laddschema)";
      } else if (bar.isOk) {
        fill = optOn && hasAnySelected ? "rgba(16, 185, 129, 0.34)" : "#10b981";
        statusLabel = optOn ? "Under pristak (ej utvald)" : "Godkänd under pristak";
      }

      const tip = `${bar.isNow ? "Nu" : bar.day} ${bar.t}–${bar.endStr} • ${formatSvNumber(p, 2)} kr/kWh • ${statusLabel}`;
      rects.push(`
        <g class="chart-bar-group" data-bar-tip="${escapeHtml(tip)}">
          <rect
            x="${(idx * slotW).toFixed(2)}"
            y="0"
            width="${slotW.toFixed(2)}"
            height="${svgH}"
            fill="transparent"
          />
          <rect
            class="chart-bar ${bar.isNow ? "bar-now" : ""} ${bar.isSelected ? "bar-selected" : ""} ${!bar.isSched ? "bar-sched-blocked" : ""}"
            x="${x.toFixed(2)}"
            y="${y.toFixed(2)}"
            width="${barW.toFixed(2)}"
            height="${h.toFixed(2)}"
            rx="${count > 80 ? "1.2" : "2"}"
            fill="${fill}"
          />
          ${
            bar.isNow
              ? `<circle cx="${(x + barW / 2).toFixed(2)}" cy="${Math.max(4, y - 4).toFixed(2)}" r="2.6" fill="var(--primary-text-color)" />`
              : ""
          }
        </g>
      `);

      // X-axeletiketter i HTML med strikt kollisionsskydd (bounding-box i %)
      if (idx === 0) {
        xTicksHtml.push(
          `<span class="xaxis-tick tick-start" style="left:0%">${escapeHtml(bar.t)}</span>`
        );
        lastTickRightPct = tickWidthPct;
      } else {
        const [hhStr, mmStr] = String(bar.t || "").split(":");
        const hh = Number(hhStr);
        const isWholeInterval = mmStr === "00" && !Number.isNaN(hh) && hh % hourInterval === 0;
        if (isWholeInterval) {
          const pct = ((idx + 0.5) / count) * 100;
          const leftEdge = pct - tickWidthPct / 2;
          const rightEdge = pct + tickWidthPct / 2;
          if (leftEdge >= lastTickRightPct + minTickGapPct && rightEdge <= 98.5) {
            xTicksHtml.push(
              `<span class="xaxis-tick ${bar.t === "00:00" ? "tick-midnight" : ""}" style="left:${pct.toFixed(2)}%">${escapeHtml(bar.t)}</span>`
            );
            lastTickRightPct = rightEdge;
          }
        }
      }
    });

    const firstBar = decoded[0];
    const lastBar = decoded[decoded.length - 1];
    const endDisplay = lastBar.endStr === "00:00" ? "24:00" : lastBar.endStr;
    if (count >= 2 && endDisplay && 100 - tickWidthPct >= lastTickRightPct + minTickGapPct) {
      xTicksHtml.push(
        `<span class="xaxis-tick tick-end" style="left:100%">${escapeHtml(endDisplay)}</span>`
      );
    }
    const spanText = `Nu ${firstBar.t} → ${lastBar.day} ${endDisplay}`;

    const nowBar = decoded.find((b) => b.isNow) || firstBar;
    const defaultReadout =
      optOn && !hasDurationLimit
        ? "Välj Max laddtid (1–8 h) för att markera billigaste kvartar"
        : nowBar
          ? `${nowBar.isNow ? "Nu" : nowBar.day} ${nowBar.t}–${nowBar.endStr} • ${formatSvNumber(nowBar.p, 2)} kr/kWh`
          : "";

    const selectedCountInChart = decoded.filter((b) => b.isSelected).length;

    return `
      <div class="chart-panel">
        <div class="chart-header">
          <span class="chart-title" data-more-info="${escapeHtml(priceEntityId || "")}">
            <ha-icon icon="mdi:chart-bar"></ha-icon>
            <span>Kommande kvartspriser <small class="chart-span">(${escapeHtml(spanText)})</small></span>
          </span>
          <span class="chart-readout" id="ev-chart-readout" data-default-tip="${escapeHtml(defaultReadout)}">
            ${escapeHtml(defaultReadout)}
          </span>
        </div>
        <svg class="price-svg" viewBox="0 0 ${svgW} ${svgH}" preserveAspectRatio="none" role="img" aria-label="Kvartsprisgraf">
          ${
            hasBlockedSchedule
              ? `<defs>
                  <pattern id="ev-sched-hatch" patternUnits="userSpaceOnUse" width="${hatchW}" height="${hatchH}">
                    <rect width="${hatchW}" height="${hatchH}" fill="rgba(148, 163, 184, 0.20)" />
                    <path
                      d="M 0 ${hatchH} L ${hatchW} 0 M ${(-hatchW / 2).toFixed(2)} ${(hatchH / 2).toFixed(2)} L ${(hatchW / 2).toFixed(2)} ${(-hatchH / 2).toFixed(2)} M ${(hatchW / 2).toFixed(2)} ${(hatchH * 1.5).toFixed(2)} L ${(hatchW * 1.5).toFixed(2)} ${(hatchH / 2).toFixed(2)}"
                      stroke="rgba(100, 116, 139, 0.55)"
                      stroke-width="${Math.max(0.9, hatchW * 0.22).toFixed(2)}"
                    />
                  </pattern>
                </defs>`
              : ""
          }
          ${midnightLines.join("")}
          ${schedBoundaryLines.join("")}
          ${
            minVal < 0
              ? `<line x1="0" y1="${zeroY.toFixed(2)}" x2="${svgW}" y2="${zeroY.toFixed(2)}" class="zero-line" />`
              : ""
          }
          ${rects.join("")}
          ${schedBlockedRails.join("")}
          ${
            capY !== null
              ? `<line x1="0" y1="${capY.toFixed(2)}" x2="${svgW}" y2="${capY.toFixed(2)}" class="cap-line" />`
              : ""
          }
        </svg>
        <div class="chart-xaxis">${xTicksHtml.join("")}</div>
        <div class="chart-legend">
          ${
            optOn && hasAnySelected
              ? `<span class="legend-item legend-selected"><i style="background:#6366f1"></i>Utvalda kvartar (${selectedCountInChart} st)</span>`
              : ""
          }
          <span class="legend-item"><i style="background:#10b981"></i>Under pristak</span>
          <span class="legend-item"><i style="background:#f59e0b"></i>Över pristak</span>
          ${
            hasBlockedSchedule
              ? `<span class="legend-item"><i class="sched-blocked-swatch"></i>Ej tillåten tid (schema)</span>`
              : ""
          }
          ${
            capVal !== null
              ? `<span class="legend-item"><i class="cap-swatch"></i>Tak ${formatSvNumber(capVal, 2)} kr</span>`
              : ""
          }
        </div>
      </div>
    `;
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

    const smartOn = Boolean(smartSw && smartSw.state === "on");
    const boostOn = Boolean(boostSw && boostSw.state === "on");
    const optOn = Boolean(optSw && optSw.state === "on");
    const solarExists = Boolean(solarSw);
    const solarOn = Boolean(solarSw && solarSw.state === "on");

    const showConnectionBadge = Boolean(cfg.show_connection_badge);
    const conn = this._deriveConnectionStatus(attrs);
    const theme = this._deriveThemeStatus(
      modeSt,
      reasonSt,
      attrs,
      smartOn,
      solarExists && solarOn,
      showConnectionBadge
    );

    const scheduleEntityId = attrs.time_schedule_entity_id || null;
    const scheduleSt =
      scheduleEntityId && this._hass.states[scheduleEntityId]
        ? this._hass.states[scheduleEntityId]
        : null;
    const scheduleActive = scheduleSt
      ? scheduleSt.state === "on"
      : attrs.time_schedule_active !== false;

    const mainSwitchEntityId = attrs.charger_enabled_switch_id || null;
    const mainSwitchSt =
      mainSwitchEntityId && this._hass.states[mainSwitchEntityId]
        ? this._hass.states[mainSwitchEntityId]
        : null;
    const mainSwitchOn = mainSwitchSt
      ? mainSwitchSt.state === "on"
      : attrs.charger_main_switch_on !== false;

    // Live-laddeffekt / solöverskott i undertiteln
    const subtitleParts = [translateEaseeStatus(attrs.charger_status)];
    if (costAttrs.power_energy_entity_id && this._hass.states[costAttrs.power_energy_entity_id]) {
      const pwrSt = this._hass.states[costAttrs.power_energy_entity_id];
      const pwrUnit = String(pwrSt.attributes.unit_of_measurement || "");
      const pwrNum = Number(pwrSt.state);
      if (!Number.isNaN(pwrNum) && !pwrUnit.toLowerCase().includes("wh")) {
        const kw = pwrUnit.toLowerCase() === "w" ? pwrNum / 1000 : pwrNum;
        if (kw > 0.05) {
          subtitleParts.unshift(`<span class="live-power">${formatSvNumber(kw, 1)} kW</span>`);
        }
      }
    }
    if (
      attrs.dynamic_current_a !== null &&
      attrs.dynamic_current_a !== undefined &&
      attrs.hw_max_amps &&
      Number(attrs.dynamic_current_a) > 0 &&
      Number(attrs.dynamic_current_a) < Number(attrs.hw_max_amps)
    ) {
      subtitleParts.push(`Dyn. gräns ${attrs.dynamic_current_a} A`);
    }
    if (solarExists && solarOn && attrs.solar_production_w !== null && attrs.solar_production_w !== undefined) {
      const netW =
        attrs.house_power_w !== null && attrs.house_power_w !== undefined
          ? Number(attrs.solar_production_w) - Number(attrs.house_power_w)
          : Number(attrs.solar_production_w);
      subtitleParts.push(`Solöverskott ${Math.round(netW)} W`);
    }

    // --- Synlighetslogik (YAML show_* + smart auto_hide) ---
    const hasSocConfigured =
      Boolean(attrs.ev_soc_entity_id) ||
      (attrs.ev_soc_percent !== null && attrs.ev_soc_percent !== undefined) ||
      String(reasonSt ? reasonSt.state : "").includes("SoC otillgänglig");
    const showSocBadge = Boolean(cfg.show_soc) && (!autoHide || hasSocConfigured);

    const chartBars = Array.isArray(attrs.price_chart_quarters)
      ? attrs.price_chart_quarters
      : [];
    const showPriceChart =
      Boolean(cfg.show_price_chart) && (!autoHide || chartBars.length > 0);

    const costConfigured = Boolean(costAttrs.cost_tracking_configured);
    const hasNonZeroCost = Boolean(costSt && Number(costSt.state) !== 0);
    const showCostTile =
      Boolean(cfg.show_cost) && Boolean(costSt) && (!autoHide || costConfigured || hasNonZeroCost);

    const lastCostKnown = Boolean(
      lastCostSt &&
        lastCostSt.state !== "unknown" &&
        lastCostSt.state !== "unavailable" &&
        lastCostSt.state !== ""
    );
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

    const showSmartChoice = Boolean(cfg.show_smart_button) && Boolean(smartSw);
    const showSolarChoice =
      Boolean(cfg.show_solar_button) && (!autoHide || solarExists);
    const showModeSelector =
      Boolean(cfg.show_mode_selector) && (showSmartChoice || showSolarChoice);

    const showBoostBtn = Boolean(cfg.show_boost_button) && Boolean(boostSw);
    const showOptimizeBtn = Boolean(cfg.show_optimize_button) && Boolean(optSw);
    const showScheduleBtn =
      Boolean(cfg.show_schedule_button) && Boolean(scheduleEntityId);
    // Huvudströmbrytaren visas om show_main_switch_button: true, ELLER automatiskt som varningsknapp om den råkar vara AV!
    const showMainSwitchBtn =
      Boolean(mainSwitchEntityId) &&
      (Boolean(cfg.show_main_switch_button) || !mainSwitchOn);

    const showQuickButtons =
      showBoostBtn || showOptimizeBtn || showScheduleBtn || showMainSwitchBtn;
    const showControlsSection =
      Boolean(cfg.show_controls) && (showModeSelector || showQuickButtons);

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

    const curPrice = attrs.current_price_sek;
    const maxPrice = maxPriceSt ? Number(maxPriceSt.state) : attrs.max_price_sek;
    const priceWithinCap =
      curPrice !== null &&
      curPrice !== undefined &&
      maxPrice !== null &&
      maxPrice !== undefined &&
      Number(curPrice) <= Number(maxPrice);

    const maxHours = durAttrs.max_duration_hours;
    const accSec = Number(durAttrs.accumulated_seconds || 0);
    const progressPct =
      maxHours && maxHours > 0
        ? Math.min(100, Math.round((accSec / (maxHours * 3600)) * 100))
        : null;

    const targetSocText =
      attrs.target_soc_limit !== null && attrs.target_soc_limit !== undefined
        ? ` → ${Math.round(Number(attrs.target_soc_limit))} %`
        : "";

    const headerHtml = cfg.show_header
      ? `
        <div class="card-header">
          <div class="title-wrap" data-more-info="${escapeHtml(attrs.status_entity_id || "")}">
            <div class="brand-icon">
              <ha-icon icon="${escapeHtml(theme.icon)}"></ha-icon>
            </div>
            <div>
              <div class="card-title">${escapeHtml(cfg.title)}</div>
              <div class="card-subtitle">${subtitleParts.join(" • ")}</div>
            </div>
          </div>
          <div class="header-badges">
            ${
              showConnectionBadge
                ? `
                <span
                  class="conn-pill ${escapeHtml(conn.cssClass)}"
                  data-more-info="${escapeHtml(attrs.status_entity_id || "")}"
                  title="Kabelanslutning till laddboxen (tryck för statushistorik)"
                >
                  ${conn.connected ? `<span class="conn-dot"></span>` : ""}
                  <ha-icon icon="${escapeHtml(conn.icon)}"></ha-icon>
                  ${escapeHtml(conn.label)}
                </span>
              `
                : ""
            }
            ${
              showSocBadge
                ? attrs.ev_soc_available
                  ? `<span class="soc-pill" data-more-info="${escapeHtml(attrs.ev_soc_entity_id || "")}" title="Bilens batterinivå (tryck för historik)"><ha-icon icon="mdi:battery-charging-70"></ha-icon>${Math.round(Number(attrs.ev_soc_percent))} %${escapeHtml(targetSocText)}</span>`
                  : `<span class="soc-pill soc-offline" data-more-info="${escapeHtml(attrs.ev_soc_entity_id || "")}" title="Bilens batterisensor är tillfälligt otillgänglig"><ha-icon icon="mdi:battery-off-outline"></ha-icon>SoC viloläge</span>`
                : ""
            }
            <span class="status-pill" data-more-info="${escapeHtml(this._resolvedEntities.control_mode || "")}">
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

    const priceChartHtml = showPriceChart
      ? this._buildPriceChartHtml(
          chartBars,
          maxPrice,
          optOn,
          Boolean(maxHours && maxHours > 0),
          attrs.price_entity_id
        )
      : "";

    const metricTiles = {
          tile_price:
            showPriceTile
              ? `
              <div class="metric-tile" data-more-info="${escapeHtml(attrs.price_entity_id || this._resolvedEntities.max_price || "")}">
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
              : "",
          tile_cost:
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
              : "",
          tile_duration:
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
              : "",
          tile_last_cost:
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
                    lastCostKnown &&
                    lastCostAttrs.energy_kwh !== null &&
                    lastCostAttrs.energy_kwh !== undefined
                      ? `${formatSvNumber(lastCostAttrs.energy_kwh, 2)} kWh • ${escapeHtml(lastCostAttrs.charged_duration || "")}`
                      : "Ingen avslutad laddning ännu"
                  }
                </div>
              </div>
            `
              : "",
    };

    if (!showAnyMetric) {
      for (const k of Object.keys(metricTiles)) metricTiles[k] = "";
    }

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

    const isScheduleDomain =
      scheduleEntityId && scheduleEntityId.startsWith("schedule.");

    // Aktivt val i Laddningsläge-kontrollen ("off" | "smart" | "solar")
    const selectedModeKey = smartOn
      ? "smart"
      : solarExists && solarOn
        ? "solar"
        : "off";
    const modeMeta =
      selectedModeKey === "smart"
        ? {
            icon: "mdi:flash-auto",
            toneClass: "mode-tone-smart",
            hint: "Pris- & tidsstyrd laddning aktiv",
          }
        : selectedModeKey === "solar"
          ? {
              icon: "mdi:solar-power-variant",
              toneClass: "mode-tone-solar",
              hint: "Laddar efter solöverskott",
            }
          : {
              icon: "mdi:power-standby",
              toneClass: "mode-tone-off",
              hint: "Automatisk laddning avstängd",
            };

    const modeOptions = [{ key: "off", label: "Av", icon: "mdi:power-standby", disabled: false }];
    if (showSmartChoice) {
      modeOptions.push({
        key: "smart",
        label: "Smartladda",
        icon: "mdi:flash-auto",
        disabled: false,
      });
    }
    if (showSolarChoice) {
      modeOptions.push({
        key: "solar",
        label: solarExists ? "Solenergiladda" : "Solenergiladda (inaktiverad)",
        icon: "mdi:solar-power-variant",
        disabled: !solarExists,
      });
    }

    const useSegmentedMode = String(cfg.mode_selector_style || "dropdown") === "segmented";
    const modeSelectorHtml = showModeSelector
      ? useSegmentedMode
        ? `
          <div class="mode-segmented-wrap">
            <div class="mode-seg-label">
              <ha-icon icon="${escapeHtml(modeMeta.icon)}"></ha-icon>
              <span>Laddningsläge</span>
            </div>
            <div class="mode-segmented" role="tablist" aria-label="Laddningsläge">
              ${modeOptions
                .map(
                  (opt) => `
                  <button
                    type="button"
                    class="seg-btn ${selectedModeKey === opt.key ? `seg-active seg-${opt.key}` : ""}"
                    data-mode-btn="${escapeHtml(opt.key)}"
                    ${opt.disabled ? 'disabled title="Aktivera sol-entiteter under Konfigurera i integrationen"' : ""}
                  >
                    <ha-icon icon="${escapeHtml(opt.icon)}"></ha-icon>
                    <span>${escapeHtml(opt.key === "solar" ? "Solenergiladda" : opt.label)}</span>
                  </button>
                `
                )
                .join("")}
            </div>
          </div>
        `
        : `
          <div class="mode-dropdown-row ${modeMeta.toneClass}">
            <div class="mode-info">
              <div class="mode-icon-box">
                <ha-icon icon="${escapeHtml(modeMeta.icon)}"></ha-icon>
              </div>
              <div>
                <div class="mode-title">Laddningsläge</div>
                <div class="mode-hint">${escapeHtml(modeMeta.hint)}</div>
              </div>
            </div>
            <div class="mode-select-wrap">
              <select class="ha-select mode-select" data-mode-select="true" aria-label="Välj laddningsläge">
                ${modeOptions
                  .map(
                    (opt) => `
                    <option
                      value="${escapeHtml(opt.key)}"
                      ${selectedModeKey === opt.key ? "selected" : ""}
                      ${opt.disabled ? "disabled" : ""}
                    >${escapeHtml(opt.label)}</option>
                  `
                  )
                  .join("")}
              </select>
            </div>
          </div>
        `
      : "";

    const buttonItems = {
          btn_boost:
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
              : "",
          btn_optimize:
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
              : "",
          btn_schedule:
            showScheduleBtn
              ? `
              <button
                type="button"
                class="toggle-btn ${scheduleActive ? "active active-sky" : ""}"
                ${
                  isScheduleDomain
                    ? `data-more-info="${escapeHtml(scheduleEntityId)}"`
                    : `data-external-toggle="${escapeHtml(scheduleEntityId)}"`
                }
              >
                <ha-icon icon="mdi:calendar-clock"></ha-icon>
                <div class="btn-text">
                  <span class="btn-title">Laddningstider schema</span>
                  <span class="btn-state">${
                    scheduleActive ? "Tillåten tid nu" : "Utanför schema"
                  }${isScheduleDomain ? " • Redigera" : ""}</span>
                </div>
              </button>
            `
              : "",
          btn_main_switch:
            showMainSwitchBtn
              ? `
              <button
                type="button"
                class="toggle-btn ${mainSwitchOn ? "active active-primary" : "active active-danger"}"
                data-external-toggle="${escapeHtml(mainSwitchEntityId)}"
              >
                <ha-icon icon="${mainSwitchOn ? "mdi:ev-station" : "mdi:power-plug-off"}"></ha-icon>
                <div class="btn-text">
                  <span class="btn-title">Huvudbrytare laddbox</span>
                  <span class="btn-state">${mainSwitchOn ? "På (Tillåten)" : "AV (Spärrad – tryck för På)"}</span>
                </div>
              </button>
            `
              : "",
    };

    const priceStep = Number(cfg.price_step) > 0 ? Number(cfg.price_step) : 0.1;
    const maxPriceVal = maxPriceSt ? Number(maxPriceSt.state) : 1.5;
    const durOptions =
      (maxDurSt && Array.isArray(maxDurSt.attributes.options) && maxDurSt.attributes.options) || [];
    const readyOptions =
      (readyBySt && Array.isArray(readyBySt.attributes.options) && readyBySt.attributes.options) || [];

    const settingItems = {
          set_max_price:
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
              : "",
          set_max_duration:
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
              : "",
          set_ready_by:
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
              : "",
          set_solar_buffer:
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
              : "",
          set_solar_min:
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
              : "",
    };

    // Varje ruta är ett eget block. Dolda rutor blir tomma strängar och hoppas över.
    const itemHtml = {
      header: headerHtml,
      banner: bannerHtml,
      chart: priceChartHtml,
      quarters: quartersHtml,
      mode_selector: showControlsSection ? modeSelectorHtml : "",
      ...metricTiles,
      ...Object.fromEntries(
        Object.entries(buttonItems).map(([k, v]) => [k, showControlsSection ? v : ""])
      ),
      ...Object.fromEntries(
        Object.entries(settingItems).map(([k, v]) => [k, showSettingsSection ? v : ""])
      ),
    };

    // Gruppera sammanhängande rutor av samma typ i rätt behållare (rutnät / panel)
    const layoutKeys = normalizeOrder(cfg.layout_order, DEFAULT_LAYOUT_ORDER).filter(
      (k) => itemHtml[k]
    );
    const orderedParts = [];
    for (let i = 0; i < layoutKeys.length; ) {
      const kind = layoutKind(layoutKeys[i]);
      let j = i;
      while (j < layoutKeys.length && layoutKind(layoutKeys[j]) === kind) j++;
      const run = layoutKeys.slice(i, j);
      if (kind === "tile") {
        orderedParts.push(
          `<div class="metrics-grid">${run.map((k) => itemHtml[k]).join("")}</div>`
        );
      } else if (kind === "setting") {
        orderedParts.push(
          `<div class="settings-panel">${run.map((k) => itemHtml[k]).join("")}</div>`
        );
      } else if (kind === "ctrl") {
        let inner = "";
        let btnRun = [];
        const flushBtns = () => {
          if (btnRun.length) {
            inner += `<div class="controls-grid">${btnRun.join("")}</div>`;
            btnRun = [];
          }
        };
        for (const k of run) {
          if (k === "mode_selector") {
            flushBtns();
            inner += itemHtml[k];
          } else {
            btnRun.push(itemHtml[k]);
          }
        }
        flushBtns();
        orderedParts.push(`<div class="controls-section">${inner}</div>`);
      } else {
        orderedParts.push(itemHtml[run[0]]);
        if (run.length > 1) {
          orderedParts.push(...run.slice(1).map((k) => itemHtml[k]));
        }
      }
      i = j;
    }
    const orderedSectionsHtml = orderedParts.join("");

    this.shadowRoot.innerHTML = `
      <style>${this._getStyles()}</style>
      <ha-card class="ev-card tone-${escapeHtml(theme.tone)} ${cfg.compact ? "compact" : ""}">
        <div class="card-inner">
          ${orderedSectionsHtml}
        </div>
      </ha-card>
    `;

    this._bindEvents();
  }

  _bindEvents() {
    const root = this.shadowRoot;
    if (!root) return;

    root.querySelectorAll("[data-more-info]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const entityId = el.getAttribute("data-more-info");
        if (entityId) this._openMoreInfo(entityId);
      });
    });

    const clearFormLocks = () => {
      this._selectOpenUntil = 0;
      this._dirtyInputEl = null;
    };

    const bindSelectImmediate = (sel, onSelectValue) => {
      const markMenuOpening = () => {
        this._selectOpenUntil = Date.now() + 4000;
      };
      sel.addEventListener("pointerdown", markMenuOpening);
      sel.addEventListener("mousedown", markMenuOpening);
      sel.addEventListener("keydown", (ev) => {
        if (ev.key === " " || ev.key === "ArrowDown" || ev.key === "ArrowUp") {
          markMenuOpening();
        } else if (ev.key === "Escape") {
          this._selectOpenUntil = 0;
          this._flushPendingRender();
        }
      });
      sel.addEventListener("change", (ev) => {
        clearFormLocks();
        const val = ev.target.value;
        if (typeof sel.blur === "function") {
          sel.blur();
        }
        onSelectValue(val);
      });
      sel.addEventListener("blur", () => {
        this._selectOpenUntil = 0;
        this._flushPendingRender();
      });
    };

    root.querySelectorAll("[data-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        clearFormLocks();
        const key = btn.getAttribute("data-toggle");
        if (key) this._toggleSwitch(key);
      });
    });

    root.querySelectorAll("[data-mode-select]").forEach((sel) => {
      bindSelectImmediate(sel, (val) => this._setChargingMode(val));
    });

    root.querySelectorAll("[data-mode-btn]").forEach((btn) => {
      btn.addEventListener("click", () => {
        clearFormLocks();
        const mode = btn.getAttribute("data-mode-btn");
        if (mode) this._setChargingMode(mode);
      });
    });

    root.querySelectorAll("[data-external-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        clearFormLocks();
        const entityId = btn.getAttribute("data-external-toggle");
        if (entityId) this._toggleEntityId(entityId);
      });
    });

    const readoutEl = root.getElementById("ev-chart-readout");
    if (readoutEl) {
      const defaultTip = readoutEl.getAttribute("data-default-tip") || "";
      root.querySelectorAll("[data-bar-tip]").forEach((barEl) => {
        const showTip = () => {
          readoutEl.textContent = barEl.getAttribute("data-bar-tip") || defaultTip;
        };
        barEl.addEventListener("mouseenter", showTip);
        barEl.addEventListener("click", showTip);
      });
      const svgEl = root.querySelector(".price-svg");
      if (svgEl) {
        svgEl.addEventListener("mouseleave", () => {
          readoutEl.textContent = defaultTip;
        });
      }
    }

    root.querySelectorAll("[data-step-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        clearFormLocks();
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
      let typingFromKeyboard = false;
      inp.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          clearFormLocks();
          const key = inp.getAttribute("data-number-input");
          if (key) this._setNumberValue(key, inp.value);
          if (typeof inp.blur === "function") inp.blur();
        } else if (ev.key === "Escape") {
          clearFormLocks();
          if (typeof inp.blur === "function") inp.blur();
          this._flushPendingRender();
        } else if (ev.key !== "Tab") {
          typingFromKeyboard = true;
          this._dirtyInputEl = inp;
        }
      });
      inp.addEventListener("input", (ev) => {
        const inputType = ev && typeof ev.inputType === "string" ? ev.inputType : "";
        if (
          typingFromKeyboard ||
          inputType.startsWith("insert") ||
          inputType.startsWith("delete")
        ) {
          this._dirtyInputEl = inp;
        } else {
          // Pilknappar inuti <input type="number"> ska uppdatera direkt
          clearFormLocks();
          const key = inp.getAttribute("data-number-input");
          if (key) this._setNumberValue(key, inp.value);
        }
        typingFromKeyboard = false;
      });
      inp.addEventListener("change", (ev) => {
        clearFormLocks();
        const key = inp.getAttribute("data-number-input");
        if (key) this._setNumberValue(key, ev.target.value);
      });
      inp.addEventListener("blur", () => {
        if (this._dirtyInputEl === inp) {
          this._dirtyInputEl = null;
        }
        this._flushPendingRender();
      });
    });

    root.querySelectorAll("[data-select-key]").forEach((sel) => {
      bindSelectImmediate(sel, (val) => {
        const key = sel.getAttribute("data-select-key");
        if (key) this._selectOption(key, val);
      });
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
      .ev-card.tone-emerald { --ev-accent: #10b981; --ev-accent-soft: rgba(16, 185, 129, 0.15); }
      .ev-card.tone-amber { --ev-accent: #f59e0b; --ev-accent-soft: rgba(245, 158, 11, 0.16); }
      .ev-card.tone-gold { --ev-accent: #eab308; --ev-accent-soft: rgba(234, 179, 8, 0.16); }
      .ev-card.tone-sky { --ev-accent: #0ea5e9; --ev-accent-soft: rgba(14, 165, 233, 0.15); }
      .ev-card.tone-indigo { --ev-accent: #6366f1; --ev-accent-soft: rgba(99, 102, 241, 0.15); }
      .ev-card.tone-teal { --ev-accent: #14b8a6; --ev-accent-soft: rgba(20, 184, 166, 0.15); }
      .ev-card.tone-danger { --ev-accent: #ef4444; --ev-accent-soft: rgba(239, 68, 68, 0.15); }
      .ev-card.tone-neutral { --ev-accent: #64748b; --ev-accent-soft: rgba(100, 116, 139, 0.13); }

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
        cursor: pointer;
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
      .brand-icon ha-icon { --mdc-icon-size: 23px; }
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
      .conn-pill,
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
        cursor: pointer;
      }
      .conn-pill ha-icon { --mdc-icon-size: 16px; }
      .conn-pill.conn-connected {
        background: rgba(16, 185, 129, 0.14);
        color: #10b981;
        border: 1px solid rgba(16, 185, 129, 0.38);
      }
      .conn-pill.conn-connected ha-icon { color: #10b981; }
      .conn-dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: #10b981;
        flex-shrink: 0;
      }
      .conn-pill.conn-disconnected {
        background: var(--ev-surface);
        color: var(--secondary-text-color);
        border: 1px solid var(--ev-border);
      }
      .conn-pill.conn-disconnected ha-icon { color: var(--secondary-text-color); }
      .conn-pill.conn-offline {
        background: rgba(245, 158, 11, 0.15);
        color: #f59e0b;
        border: 1px solid rgba(245, 158, 11, 0.38);
      }
      .conn-pill.conn-offline ha-icon { color: #f59e0b; }
      .soc-pill {
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
        color: var(--primary-text-color);
      }
      .soc-pill ha-icon { --mdc-icon-size: 16px; color: #10b981; }
      .soc-pill.soc-offline { color: var(--secondary-text-color); }
      .soc-pill.soc-offline ha-icon { color: var(--secondary-text-color); }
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
        background: linear-gradient(135deg, var(--ev-accent-soft) 0%, var(--ev-surface) 100%);
        border: 1px solid color-mix(in srgb, var(--ev-accent) 24%, var(--ev-border));
        cursor: pointer;
        transition: transform 0.15s ease;
      }
      .hero-banner:hover { transform: translateY(-1px); }
      .hero-main { display: flex; align-items: flex-start; gap: 11px; }
      .hero-icon { color: var(--ev-accent); --mdc-icon-size: 22px; margin-top: 1px; flex-shrink: 0; }
      .hero-texts { min-width: 0; }
      .hero-headline { font-size: 0.95rem; font-weight: 700; color: var(--primary-text-color); line-height: 1.35; }
      .hero-subtext { font-size: 0.8rem; color: var(--secondary-text-color); margin-top: 3px; line-height: 1.35; }

      /* Kvartsprisgraf */
      .chart-panel {
        padding: 12px 14px 10px;
        border-radius: 14px;
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
      }
      .chart-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        margin-bottom: 6px;
      }
      .chart-title {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-size: 0.8rem;
        font-weight: 700;
        color: var(--primary-text-color);
        cursor: pointer;
      }
      .chart-title ha-icon { --mdc-icon-size: 17px; color: var(--ev-accent); }
      .chart-span {
        font-weight: 600;
        color: var(--secondary-text-color);
        font-size: 0.73rem;
      }
      .chart-readout {
        font-size: 0.75rem;
        font-weight: 600;
        color: var(--secondary-text-color);
      }
      .price-svg {
        width: 100%;
        height: 100px;
        display: block;
        overflow: visible;
      }
      .midnight-line {
        stroke: var(--secondary-text-color);
        stroke-width: 1;
        stroke-dasharray: 3 3;
        opacity: 0.38;
      }
      .sched-boundary-line {
        stroke: #ef4444;
        stroke-width: 1;
        stroke-dasharray: 2.5 2.5;
        opacity: 0.42;
      }
      .sched-blocked-rail {
        fill: rgba(239, 68, 68, 0.55);
      }
      .chart-bar-group { cursor: pointer; }
      .chart-bar { transition: opacity 0.12s ease; }
      .chart-bar-group:hover .chart-bar { opacity: 0.85; }
      .cap-line {
        stroke: #ef4444;
        stroke-width: 1.4;
        stroke-dasharray: 5 4;
        opacity: 0.85;
      }
      .zero-line {
        stroke: var(--secondary-text-color);
        stroke-width: 0.8;
        opacity: 0.4;
      }
      .chart-xaxis {
        position: relative;
        height: 16px;
        width: 100%;
        margin-top: 3px;
      }
      .xaxis-tick {
        position: absolute;
        top: 0;
        transform: translateX(-50%);
        font-size: 0.69rem;
        font-weight: 600;
        color: var(--secondary-text-color);
        white-space: nowrap;
      }
      .xaxis-tick.tick-start {
        left: 0 !important;
        transform: none;
        color: var(--primary-text-color);
        font-weight: 700;
      }
      .xaxis-tick.tick-end {
        transform: translateX(-100%);
      }
      .xaxis-tick.tick-midnight {
        color: var(--primary-text-color);
        font-weight: 700;
      }
      .chart-legend {
        display: flex;
        align-items: center;
        gap: 12px;
        flex-wrap: wrap;
        margin-top: 5px;
      }
      .legend-selected {
        color: var(--primary-text-color) !important;
        font-weight: 700;
      }
      .legend-item {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        font-size: 0.71rem;
        color: var(--secondary-text-color);
      }
      .legend-item i {
        width: 9px;
        height: 9px;
        border-radius: 3px;
        display: inline-block;
      }
      .legend-item i.cap-swatch {
        width: 12px;
        height: 0;
        border-top: 2px dashed #ef4444;
        border-radius: 0;
      }
      .legend-item i.sched-blocked-swatch {
        width: 10px;
        height: 10px;
        border-radius: 3px;
        border: 1px solid rgba(100, 116, 139, 0.45);
        background: repeating-linear-gradient(
          -45deg,
          rgba(100, 116, 139, 0.65) 0 2px,
          rgba(148, 163, 184, 0.2) 2px 4px
        );
        border-bottom: 2px solid rgba(239, 68, 68, 0.65);
        box-sizing: border-box;
      }

      /* Metrics Grid */
      .metrics-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(142px, 1fr));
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
      .metric-label ha-icon { --mdc-icon-size: 16px; color: var(--ev-accent); }
      .metric-value {
        font-size: 1.2rem;
        font-weight: 750;
        color: var(--primary-text-color);
        line-height: 1.2;
        margin-top: 2px;
      }
      .metric-value small { font-size: 0.78rem; font-weight: 600; color: var(--secondary-text-color); }
      .metric-value.price-ok { color: #10b981; }
      .metric-value.price-high { color: #f59e0b; }
      .metric-foot { font-size: 0.73rem; color: var(--secondary-text-color); line-height: 1.3; }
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
      .section-heading ha-icon { --mdc-icon-size: 17px; color: #6366f1; }
      .quarter-chips { display: flex; flex-wrap: wrap; gap: 6px; }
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
      .quarters-empty { font-size: 0.78rem; color: var(--secondary-text-color); }

      /* Lägesväljare (Dropdown & Segmenterad) + Styrknappar */
      .controls-section {
        display: flex;
        flex-direction: column;
        gap: 9px;
      }
      .mode-dropdown-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        padding: 11px 13px;
        border-radius: 14px;
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
        transition: all 0.18s ease;
      }
      .mode-dropdown-row.mode-tone-smart {
        background: rgba(16, 185, 129, 0.11);
        border-color: rgba(16, 185, 129, 0.38);
      }
      .mode-dropdown-row.mode-tone-solar {
        background: rgba(234, 179, 8, 0.13);
        border-color: rgba(234, 179, 8, 0.42);
      }
      .mode-info {
        display: flex;
        align-items: center;
        gap: 11px;
        min-width: 0;
      }
      .mode-icon-box {
        width: 36px;
        height: 36px;
        border-radius: 10px;
        display: flex;
        align-items: center;
        justify-content: center;
        background: rgba(100, 116, 139, 0.14);
        color: var(--secondary-text-color);
        flex-shrink: 0;
      }
      .mode-tone-smart .mode-icon-box {
        background: rgba(16, 185, 129, 0.2);
        color: #10b981;
      }
      .mode-tone-solar .mode-icon-box {
        background: rgba(234, 179, 8, 0.22);
        color: #eab308;
      }
      .mode-icon-box ha-icon { --mdc-icon-size: 20px; }
      .mode-title {
        font-size: 0.85rem;
        font-weight: 750;
        color: var(--primary-text-color);
        line-height: 1.2;
      }
      .mode-hint {
        font-size: 0.73rem;
        color: var(--secondary-text-color);
        margin-top: 2px;
      }
      .mode-select {
        min-width: 158px;
        max-width: 210px;
        font-size: 0.85rem;
        font-weight: 700;
        padding: 8px 11px;
        background: var(--card-background-color, var(--ha-card-background, #ffffff));
      }

      /* Segmenterad lägesväxlare */
      .mode-segmented-wrap {
        display: flex;
        flex-direction: column;
        gap: 6px;
      }
      .mode-seg-label {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-size: 0.78rem;
        font-weight: 700;
        color: var(--secondary-text-color);
        padding-left: 2px;
      }
      .mode-seg-label ha-icon { --mdc-icon-size: 16px; color: var(--ev-accent); }
      .mode-segmented {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(95px, 1fr));
        gap: 5px;
        padding: 4px;
        border-radius: 13px;
        background: var(--ev-surface);
        border: 1px solid var(--ev-border);
      }
      .seg-btn {
        appearance: none;
        border: 1px solid transparent;
        background: transparent;
        color: var(--secondary-text-color);
        border-radius: 9px;
        padding: 8px 10px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        font-size: 0.8rem;
        font-weight: 700;
        font-family: inherit;
        cursor: pointer;
        transition: all 0.16s ease;
      }
      .seg-btn ha-icon { --mdc-icon-size: 17px; }
      .seg-btn:hover:not(:disabled) {
        color: var(--primary-text-color);
      }
      .seg-btn:disabled {
        opacity: 0.45;
        cursor: not-allowed;
      }
      .seg-btn.seg-active.seg-off {
        background: var(--card-background-color, var(--ha-card-background, #ffffff));
        color: var(--primary-text-color);
        border-color: var(--ev-border);
        box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
      }
      .seg-btn.seg-active.seg-smart {
        background: rgba(16, 185, 129, 0.18);
        color: #10b981;
        border-color: rgba(16, 185, 129, 0.42);
      }
      .seg-btn.seg-active.seg-solar {
        background: rgba(234, 179, 8, 0.2);
        color: #eab308;
        border-color: rgba(234, 179, 8, 0.45);
      }

      .controls-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(158px, 1fr));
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
      .btn-text { display: flex; flex-direction: column; min-width: 0; }
      .btn-title { font-size: 0.8rem; font-weight: 700; line-height: 1.22; }
      .btn-state { font-size: 0.72rem; color: var(--secondary-text-color); margin-top: 2px; }

      .toggle-btn.active-primary { background: rgba(16, 185, 129, 0.14); border-color: rgba(16, 185, 129, 0.42); }
      .toggle-btn.active-primary ha-icon, .toggle-btn.active-primary .btn-state { color: #10b981; font-weight: 700; }

      .toggle-btn.active-amber { background: rgba(245, 158, 11, 0.16); border-color: rgba(245, 158, 11, 0.48); }
      .toggle-btn.active-amber ha-icon, .toggle-btn.active-amber .btn-state { color: #f59e0b; font-weight: 700; }

      .toggle-btn.active-indigo { background: rgba(99, 102, 241, 0.15); border-color: rgba(99, 102, 241, 0.45); }
      .toggle-btn.active-indigo ha-icon, .toggle-btn.active-indigo .btn-state { color: #6366f1; font-weight: 700; }

      .toggle-btn.active-gold { background: rgba(234, 179, 8, 0.16); border-color: rgba(234, 179, 8, 0.45); }
      .toggle-btn.active-gold ha-icon, .toggle-btn.active-gold .btn-state { color: #eab308; font-weight: 700; }

      .toggle-btn.active-sky { background: rgba(14, 165, 233, 0.14); border-color: rgba(14, 165, 233, 0.42); }
      .toggle-btn.active-sky ha-icon, .toggle-btn.active-sky .btn-state { color: #0ea5e9; font-weight: 700; }

      .toggle-btn.active-danger { background: rgba(239, 68, 68, 0.16); border-color: rgba(239, 68, 68, 0.5); }
      .toggle-btn.active-danger ha-icon, .toggle-btn.active-danger .btn-state { color: #ef4444; font-weight: 700; }

      .toggle-btn.btn-disabled { opacity: 0.55; cursor: not-allowed; }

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
      .setting-label { display: flex; align-items: center; gap: 10px; min-width: 0; }
      .setting-label ha-icon { --mdc-icon-size: 19px; color: var(--secondary-text-color); flex-shrink: 0; }
      .setting-title { font-size: 0.83rem; font-weight: 650; color: var(--primary-text-color); }
      .setting-hint { font-size: 0.71rem; color: var(--secondary-text-color); }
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
      .step-btn:hover { background: color-mix(in srgb, var(--primary-text-color) 10%, transparent); }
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
      .empty-state ha-icon { --mdc-icon-size: 32px; }
      .empty-state strong { color: var(--primary-text-color); display: block; margin-bottom: 4px; }
      .empty-state p { margin: 0; font-size: 0.82rem; }
    `;
  }
}

/**
 * Visuell kortredigerare i Home Assistant UI ("Redigera kort" -> kryssrutor för alla show_*-val)
 * Synkar direkt med kortets YAML-kod så man kan växla fritt mellan UI och YAML.
 */
const EDITOR_GROUPS = [
  {
    heading: "Allmänt beteende",
    items: [
      { key: "auto_hide", label: "Smart auto-döljning (göm inaktiva sol-/kvartsval automatiskt)" },
      { key: "compact", label: "Kompakt läge (mindre marginaler)" },
    ],
  },
  {
    heading: "Lägesväljare & knappar i kortet (visa / göm)",
    items: [
      { key: "show_controls", label: "Visa styrsektionen" },
      { key: "show_mode_selector", label: "Lägesväljare (Av / Smartladda / Solenergiladda)" },
      { key: "show_smart_button", label: "Val i lägesväljare: Smartladda" },
      { key: "show_solar_button", label: "Val i lägesväljare: Solenergiladda" },
      { key: "show_boost_button", label: "Knapp: Ladda nu (Boost)" },
      { key: "show_optimize_button", label: "Knapp: Billigaste kvartar" },
      { key: "show_schedule_button", label: "Knapp: Laddningstider veckoschema" },
      { key: "show_main_switch_button", label: "Knapp: Huvudbrytare laddbox (visas alltid om AV)" },
    ],
  },
  {
    heading: "Paneler, graf & siffror (visa / göm)",
    items: [
      { key: "show_header", label: "Sidhuvud med titel & aktivt läge" },
      { key: "show_connection_badge", label: "Anslutningsbricka (Bil ansluten / Ej ansluten)" },
      { key: "show_soc", label: "Bilens batterinivå (SoC % -> mål %)" },
      { key: "show_status_banner", label: "Prognos- & beslutsruta (Planerad laddstart)" },
      { key: "show_price_chart", label: "Kvartsprisgraf med pristakslinje" },
      { key: "show_metrics", label: "Sifferrutor (Elpris, Kostnad, Tid)" },
      { key: "show_price", label: "Ruta: Elpris nu" },
      { key: "show_cost", label: "Ruta: Pågående Laddningskostnad" },
      { key: "show_duration", label: "Ruta: Laddad tid & progressbar" },
      { key: "show_last_cost", label: "Ruta: Senaste laddningskostnad" },
      { key: "show_selected_quarters", label: "Lista med utvalda billigaste kvartar" },
    ],
  },
  {
    heading: "Snabbinställningar längst ner (visa / göm)",
    items: [
      { key: "show_settings", label: "Visa inställningssektionen" },
      { key: "show_max_price", label: "Reglage: Max elpris (pristak)" },
      { key: "show_max_duration", label: "Väljare: Max laddtid" },
      { key: "show_ready_by", label: "Väljare: Färdig senast" },
      { key: "show_solar_settings", label: "Reglage: Solenergibuffert & Minsta solström" },
    ],
  },
];

class SmartEvChargingCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = { ...DEFAULT_CONFIG };
  }

  setConfig(config) {
    this._config = { ...DEFAULT_CONFIG, ...(config || {}) };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
  }

  _emitConfigChanged(updated) {
    this._config = updated;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: updated },
        bubbles: true,
        composed: true,
      })
    );
  }

  _render() {
    if (!this.shadowRoot) return;
    const cfg = this._config;

    const groupsHtml = EDITOR_GROUPS.map(
      (grp) => `
        <div class="ed-group">
          <div class="ed-heading">${escapeHtml(grp.heading)}</div>
          ${grp.items
            .map(
              (item) => `
              <label class="ed-row">
                <span>${escapeHtml(item.label)}</span>
                <input
                  type="checkbox"
                  data-ed-bool="${escapeHtml(item.key)}"
                  ${cfg[item.key] ? "checked" : ""}
                />
              </label>
            `
            )
            .join("")}
        </div>
      `
    ).join("");

    const layoutOrder = normalizeOrder(cfg.layout_order, DEFAULT_LAYOUT_ORDER);
    const orderRows = layoutOrder
      .map(
        (key, idx) => `
        <div class="ed-order-row" draggable="true" data-ed-drag="${escapeHtml(key)}">
          <span class="ed-grip" title="Dra för att flytta">⋮⋮</span>
          <span class="ed-order-label">${idx + 1}. ${escapeHtml(LAYOUT_LABELS[key] || key)}</span>
          <span class="ed-order-btns">
            <button type="button" data-ed-move="${escapeHtml(key)}:-1" ${idx === 0 ? "disabled" : ""} aria-label="Flytta upp">▲</button>
            <button type="button" data-ed-move="${escapeHtml(key)}:1" ${idx === layoutOrder.length - 1 ? "disabled" : ""} aria-label="Flytta ned">▼</button>
          </span>
        </div>`
      )
      .join("");
    const orderHtml = `
      <div class="ed-group">
        <div class="ed-heading">Ordning på varje ruta – dra och släpp raderna (eller använd ▲/▼)</div>
        <div class="ed-order-help">Varje ruta kan placeras före eller efter vilken annan ruta som helst. Sammanhängande rutor av samma typ visas tillsammans.</div>
        ${orderRows}
        <button type="button" class="ed-reset" data-ed-reset-order="1">Återställ standardordning</button>
      </div>
    `;

    this.shadowRoot.innerHTML = `
      <style>
        .ed-order-row { display: flex; align-items: center; gap: 8px; font-size: 0.82rem; color: var(--primary-text-color); padding: 4px 6px; border: 1px solid transparent; border-radius: 8px; }
        .ed-order-row[draggable="true"] { cursor: grab; }
        .ed-order-row.ed-dragging { opacity: 0.4; }
        .ed-order-row.ed-drop-before { border-top: 2px solid #6366f1; }
        .ed-order-row.ed-drop-after { border-bottom: 2px solid #6366f1; }
        .ed-order-row:hover { background: rgba(148, 163, 184, 0.12); }
        .ed-grip { color: var(--secondary-text-color); letter-spacing: -2px; user-select: none; }
        .ed-order-label { flex: 1; }
        .ed-order-help { font-size: 0.76rem; color: var(--secondary-text-color); }
        .ed-order-btns { display: inline-flex; gap: 4px; }
        .ed-order-btns button, .ed-reset {
          border: 1px solid rgba(148, 163, 184, 0.45);
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          border-radius: 7px;
          padding: 3px 9px;
          cursor: pointer;
          font-size: 0.8rem;
        }
        .ed-order-btns button:disabled { opacity: 0.35; cursor: default; }
        .ed-reset { margin-top: 6px; align-self: flex-start; }
        .ed-wrap { display: flex; flex-direction: column; gap: 14px; padding: 6px 2px; font-family: inherit; }
        .ed-top { display: grid; grid-template-columns: 1fr 120px; gap: 10px; }
        .ed-field { display: flex; flex-direction: column; gap: 4px; font-size: 0.82rem; color: var(--primary-text-color); }
        .ed-field input {
          padding: 8px 10px;
          border-radius: 8px;
          border: 1px solid rgba(148, 163, 184, 0.4);
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          font-size: 0.88rem;
        }
        .ed-group {
          border: 1px solid rgba(148, 163, 184, 0.25);
          border-radius: 12px;
          padding: 10px 12px;
          display: flex;
          flex-direction: column;
          gap: 7px;
        }
        .ed-heading { font-size: 0.83rem; font-weight: 700; color: var(--primary-text-color); margin-bottom: 2px; }
        .ed-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          font-size: 0.82rem;
          color: var(--primary-text-color);
          cursor: pointer;
          padding: 2px 0;
        }
        .ed-row input[type="checkbox"] { width: 17px; height: 17px; cursor: pointer; accent-color: #10b981; }
      </style>
      <div class="ed-wrap">
        <div class="ed-top">
          <label class="ed-field">
            <span>Korttitel</span>
            <input type="text" id="ed-title" value="${escapeHtml(cfg.title || "")}" />
          </label>
          <label class="ed-field">
            <span>Prissteg (+/- kr)</span>
            <input type="number" id="ed-step" step="0.05" min="0.01" max="2" value="${Number(cfg.price_step || 0.1)}" />
          </label>
        </div>
        <label class="ed-field">
          <span>Stil på Laddningsläge (Smartladda / Solenergiladda)</span>
          <select id="ed-mode-style" style="padding:8px 10px;border-radius:8px;border:1px solid rgba(148,163,184,0.4);background:var(--card-background-color,#fff);color:var(--primary-text-color);font-size:0.86rem;">
            <option value="dropdown" ${cfg.mode_selector_style !== "segmented" ? "selected" : ""}>Rullgardinsmeny (Dropdown – standard)</option>
            <option value="segmented" ${cfg.mode_selector_style === "segmented" ? "selected" : ""}>Segmenterad växlare (Flikar bredvid varandra)</option>
          </select>
        </label>
        ${orderHtml}
        ${groupsHtml}
      </div>
    `;

    const titleInp = this.shadowRoot.getElementById("ed-title");
    if (titleInp) {
      titleInp.addEventListener("change", (ev) => {
        this._emitConfigChanged({ ...this._config, title: ev.target.value });
      });
    }
    const stepInp = this.shadowRoot.getElementById("ed-step");
    if (stepInp) {
      stepInp.addEventListener("change", (ev) => {
        const val = Number(ev.target.value);
        if (!Number.isNaN(val) && val > 0) {
          this._emitConfigChanged({ ...this._config, price_step: val });
        }
      });
    }
    const modeStyleSel = this.shadowRoot.getElementById("ed-mode-style");
    if (modeStyleSel) {
      modeStyleSel.addEventListener("change", (ev) => {
        this._emitConfigChanged({ ...this._config, mode_selector_style: ev.target.value });
      });
    }
    const commitLayout = (order) => {
      this._emitConfigChanged({ ...this._config, layout_order: order });
      this._render();
    };
    this.shadowRoot.querySelectorAll("[data-ed-move]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [key, deltaStr] = String(btn.getAttribute("data-ed-move")).split(":");
        const order = normalizeOrder(this._config.layout_order, DEFAULT_LAYOUT_ORDER);
        const from = order.indexOf(key);
        const to = from + Number(deltaStr);
        if (from < 0 || to < 0 || to >= order.length) return;
        order.splice(to, 0, order.splice(from, 1)[0]);
        commitLayout(order);
      });
    });

    // Dra och släpp: släpp en rad i övre halvan av målraden = före, i nedre halvan = efter
    let dragKey = null;
    const clearDropMarks = () =>
      this.shadowRoot
        .querySelectorAll(".ed-drop-before, .ed-drop-after")
        .forEach((el) => el.classList.remove("ed-drop-before", "ed-drop-after"));
    this.shadowRoot.querySelectorAll("[data-ed-drag]").forEach((row) => {
      row.addEventListener("dragstart", (ev) => {
        dragKey = row.getAttribute("data-ed-drag");
        row.classList.add("ed-dragging");
        if (ev.dataTransfer) {
          ev.dataTransfer.effectAllowed = "move";
          ev.dataTransfer.setData("text/plain", dragKey || "");
        }
      });
      row.addEventListener("dragend", () => {
        dragKey = null;
        row.classList.remove("ed-dragging");
        clearDropMarks();
      });
      row.addEventListener("dragover", (ev) => {
        if (!dragKey) return;
        ev.preventDefault();
        const rect = row.getBoundingClientRect();
        const after = ev.clientY > rect.top + rect.height / 2;
        clearDropMarks();
        row.classList.add(after ? "ed-drop-after" : "ed-drop-before");
      });
      row.addEventListener("drop", (ev) => {
        ev.preventDefault();
        const targetKey = row.getAttribute("data-ed-drag");
        if (!dragKey || !targetKey || dragKey === targetKey) {
          clearDropMarks();
          return;
        }
        const rect = row.getBoundingClientRect();
        const after = ev.clientY > rect.top + rect.height / 2;
        const order = normalizeOrder(this._config.layout_order, DEFAULT_LAYOUT_ORDER).filter(
          (k) => k !== dragKey
        );
        const targetIdx = order.indexOf(targetKey);
        order.splice(after ? targetIdx + 1 : targetIdx, 0, dragKey);
        dragKey = null;
        commitLayout(order);
      });
    });
    const resetBtn = this.shadowRoot.querySelector("[data-ed-reset-order]");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => commitLayout([...DEFAULT_LAYOUT_ORDER]));
    }
    this.shadowRoot.querySelectorAll("[data-ed-bool]").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const key = cb.getAttribute("data-ed-bool");
        if (key) {
          this._emitConfigChanged({ ...this._config, [key]: Boolean(ev.target.checked) });
        }
      });
    });
  }
}

if (!customElements.get("smart-ev-charging-card-editor")) {
  customElements.define("smart-ev-charging-card-editor", SmartEvChargingCardEditor);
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
      "Komplett styr- och översiktskort med kvartsprisgraf, elpris, laddningskostnad, valda kvartar, veckoschema och visuell/YAML-konfiguration.",
    preview: true,
  });
}

console.info(
  `%c SMART-EV-CHARGING-CARD %c v${CARD_VERSION} `,
  "background:#10b981;color:#fff;font-weight:700;padding:2px 6px;border-radius:4px 0 0 4px;",
  "background:#1e293b;color:#fff;font-weight:600;padding:2px 6px;border-radius:0 4px 4px 0;"
);
