# Version: 2026-12-10 - Moderniserade konstanter för v1.0.0 med Easee-statusmängder, Elpris Kvart, Max laddtid, Kvartsoptimering och Boost
"""Konstanter för Home Assistant-integrationen Avancerad Elbilsladdning (smart_ev_charging)."""

from typing import Final

DOMAIN: Final[str] = "smart_ev_charging"
INTEGRATION_VERSION: Final[str] = "1.0.0"
DEFAULT_NAME: Final[str] = "Avancerad Elbilsladdning"

# Externa integrationsdomäner som komponenten samverkar med
EASEE_DOMAIN: Final[str] = "easee"
ELPRIS_KVART_DOMAIN: Final[str] = "elpris_kvart"

# Konfigurationsnycklar i ConfigFlow och OptionsFlow (behålls för 100 % bakåtkompatibilitet)
CONF_CHARGER_DEVICE: Final[str] = "charger_device_id"
CONF_STATUS_SENSOR: Final[str] = "status_sensor_id"
CONF_CHARGER_ENABLED_SWITCH_ID: Final[str] = "charger_enabled_switch_id"
CONF_PRICE_SENSOR: Final[str] = "price_sensor_id"
CONF_TIME_SCHEDULE_ENTITY: Final[str] = "time_schedule_entity_id"
CONF_ENABLE_SOLAR_ENTITIES: Final[str] = "enable_solar_entities"
CONF_HOUSE_POWER_SENSOR: Final[str] = "house_power_sensor_id"
CONF_SOLAR_PRODUCTION_SENSOR: Final[str] = "solar_production_sensor_id"
CONF_SOLAR_SCHEDULE_ENTITY: Final[str] = "solar_schedule_entity_id"
CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR: Final[str] = (
    "charger_max_current_limit_sensor_id"
)
CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: Final[str] = "charger_dynamic_current_sensor_id"
CONF_CHARGER_POWER_ENERGY_SENSOR: Final[str] = "charger_power_energy_sensor_id"
CONF_COST_PRICE_SENSOR: Final[str] = "cost_price_sensor_id"
CONF_EV_SOC_SENSOR: Final[str] = "ev_soc_sensor_id"
CONF_TARGET_SOC_LIMIT: Final[str] = "target_soc_limit"
CONF_SCAN_INTERVAL: Final[str] = "scan_interval_seconds"
CONF_DEBUG_LOGGING: Final[str] = "debug_logging_enabled"

# Tidsintervall
DEFAULT_SCAN_INTERVAL_SECONDS: Final[int] = 30
MIN_SCAN_INTERVAL_SECONDS: Final[int] = 10
MAX_SCAN_INTERVAL_SECONDS: Final[int] = 3600
QUARTER_DURATION_SECONDS: Final[float] = 900.0

# Entitetssuffix för unique_id och translation_key
ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH: Final[str] = "smart_charging_enabled"
ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH: Final[str] = "boost_charge_now"
ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH: Final[str] = "optimize_cheapest_quarters"
ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH: Final[str] = (
    "solar_surplus_charging_enabled"
)

ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER: Final[str] = "max_charging_price"
ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER: Final[str] = "solar_charging_buffer"
ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER: Final[str] = (
    "min_solar_charging_current"
)

ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT: Final[str] = "max_charge_duration"
ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT: Final[str] = "ready_by_time"

ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR: Final[str] = "active_control_mode"
ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR: Final[str] = "charging_status_reason"
ENTITY_ID_SUFFIX_PLANNED_START_SENSOR: Final[str] = "planned_charging_start"
ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR: Final[str] = "charged_duration"
ENTITY_ID_SUFFIX_SESSION_COST_SENSOR: Final[str] = "session_charging_cost"
ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR: Final[str] = "last_session_charging_cost"

# Valbara laddtidsgränser för Max laddtid (select)
DURATION_OPTION_UNLIMITED: Final[str] = "Ingen begränsning"
MAX_CHARGE_DURATION_OPTIONS: Final[list[str]] = [
    DURATION_OPTION_UNLIMITED,
    "1 h",
    "2 h",
    "3 h",
    "4 h",
    "5 h",
    "6 h",
    "7 h",
    "8 h",
]

# Valbara sluttider för Färdig senast (select) vid kvartsoptimering
READY_BY_OPTION_NO_DEADLINE: Final[str] = "Ingen sluttid"
DEFAULT_READY_BY_TIME_OPTION: Final[str] = "07:00"
READY_BY_TIME_OPTIONS: Final[list[str]] = [
    READY_BY_OPTION_NO_DEADLINE,
    "05:00",
    "05:30",
    "06:00",
    "06:30",
    "07:00",
    "07:30",
    "08:00",
    "08:30",
    "09:00",
    "10:00",
    "12:00",
    "15:00",
    "17:00",
    "19:00",
    "22:00",
]

# Styrningslägen som exponeras i active_control_mode
CONTROL_MODE_PRICE_TIME: Final[str] = "PRIS_TID"
CONTROL_MODE_SOLAR_SURPLUS: Final[str] = "SOLENERGI"
CONTROL_MODE_BOOST: Final[str] = "BOOST"
CONTROL_MODE_MANUAL: Final[str] = "AV"

# Tjänster och action-kommandon i nordicopen/easee_hass
EASEE_SERVICE_ACTION_COMMAND: Final[str] = "action_command"
EASEE_SERVICE_SET_DYNAMIC_CURRENT: Final[str] = "set_charger_dynamic_limit"
EASEE_ACTION_PAUSE: Final[str] = "pause"
EASEE_ACTION_RESUME: Final[str] = "resume"
EASEE_ACTION_START: Final[str] = "start"
EASEE_ACTION_OVERRIDE_SCHEDULE: Final[str] = "override_schedule"

# Enskilda Easee-statussträngar
EASEE_STATUS_AWAITING_START: Final[str] = "awaiting_start"
EASEE_STATUS_READY_TO_CHARGE_STR: Final[str] = "ready_to_charge"
EASEE_STATUS_AWAITING_SCHEDULED_START: Final[str] = "awaiting_scheduled_start"
EASEE_STATUS_AWAITING_AUTHORIZATION: Final[str] = "awaiting_authorization"
EASEE_STATUS_START_CHARGING: Final[str] = "start_charging"
EASEE_STATUS_CHARGING: Final[str] = "charging"
EASEE_STATUS_STOP_CHARGING: Final[str] = "stop_charging"
EASEE_STATUS_PAUSED: Final[str] = "paused"
EASEE_STATUS_COMPLETED: Final[str] = "completed"
EASEE_STATUS_ERROR: Final[str] = "error"
EASEE_STATUS_OFFLINE: Final[str] = "offline"

# Kompletta statusmängder enligt nordicopen/easee_hass (const.py -> EASEE_STATUS)
EASEE_STATUS_DISCONNECTED_SET: Final[frozenset[str]] = frozenset(
    {
        "disconnected",
        "car_disconnected",
    }
)

EASEE_STATUS_PAUSED_AWAITING_SET: Final[frozenset[str]] = frozenset(
    {
        "awaiting_start",
        "awaiting_smart_start",
        "stop_charging",
        "paused",
        "charger_ready",
        "awaiting_schedule",
        "standby",
    }
)

EASEE_STATUS_PASSIVE_READY_SET: Final[frozenset[str]] = frozenset(
    {
        "ready_to_charge",
        "awaiting_load_balancing",
        "paused_due_to_equalizer",
    }
)

EASEE_STATUS_AWAITING_SET: Final[frozenset[str]] = (
    EASEE_STATUS_PAUSED_AWAITING_SET
    | EASEE_STATUS_PASSIVE_READY_SET
    | frozenset({"awaiting_scheduled_start"})
)

EASEE_STATUS_AUTH_REQUIRED_SET: Final[frozenset[str]] = frozenset(
    {
        "awaiting_authorization",
    }
)

EASEE_STATUS_AUTH_PENDING_SET: Final[frozenset[str]] = frozenset(
    {
        "authenticating",
        "de_authorizing",
    }
)

EASEE_STATUS_CHARGING_SET: Final[frozenset[str]] = frozenset(
    {
        "charging",
        "start_charging",
    }
)

EASEE_STATUS_COMPLETED_SET: Final[frozenset[str]] = frozenset(
    {
        "completed",
    }
)

EASEE_STATUS_ERROR_OFFLINE_SET: Final[frozenset[str]] = frozenset(
    {
        "offline",
        "error",
        "erratic_ev",
        "error_temperature_too_high",
        "error_dead_powerboard",
        "error_overcurrent",
        "error_pen_fault",
        "searching_for_master",
    }
)

# Fysiska och elektriska gränsvärden
MIN_CHARGE_CURRENT_A: Final[int] = 6
MAX_CHARGE_CURRENT_A_HW_DEFAULT: Final[int] = 16
EASEE_MAX_DYNAMIC_CURRENT_A: Final[int] = 32
POWER_MARGIN_W: Final[float] = 50.0
PHASES: Final[int] = 3
VOLTAGE_PHASE_NEUTRAL: Final[int] = 230

# Standardvärden och gränser för Number-entiteter
DEFAULT_MAX_PRICE_SEK: Final[float] = 1.5
MIN_MAX_PRICE_SEK: Final[float] = -5.0
MAX_MAX_PRICE_SEK: Final[float] = 20.0
STEP_MAX_PRICE_SEK: Final[float] = 0.01

DEFAULT_SOLAR_BUFFER_W: Final[float] = 50.0
MIN_SOLAR_BUFFER_W: Final[float] = 0.0
MAX_SOLAR_BUFFER_W: Final[float] = 5000.0
STEP_SOLAR_BUFFER_W: Final[float] = 10.0

DEFAULT_MIN_SOLAR_CURRENT_A: Final[float] = 6.0
MIN_SOLAR_CURRENT_A: Final[float] = 1.0
MAX_SOLAR_CURRENT_A: Final[float] = 16.0
STEP_SOLAR_CURRENT_A: Final[float] = 1.0

# Inbyggt Lovelace-kort (frontend)
FRONTEND_CARD_FILENAME: Final[str] = "smart-ev-charging-card.js"
FRONTEND_CARD_URL: Final[str] = f"/{DOMAIN}_static/{FRONTEND_CARD_FILENAME}"
