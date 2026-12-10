# Version: 2026-12-10 - ConfigFlow & OptionsFlow med val för att inaktivera sol-entiteter, Elpris Kvart-typvalidering och fältförklaringar
"""Konfigurations- och alternativflöde för Avancerad Elbilsladdning (smart_ev_charging)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    BooleanSelectorConfig,
    DeviceSelector,
    DeviceSelectorConfig,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)

if TYPE_CHECKING:
    import probatio as vol
else:
    try:
        import probatio as vol
    except ImportError:  # pragma: no cover
        import voluptuous as vol

from .const import (
    CONF_CHARGER_DEVICE,
    CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR,
    CONF_CHARGER_POWER_ENERGY_SENSOR,
    CONF_COST_PRICE_SENSOR,
    CONF_DEBUG_LOGGING,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_EV_SOC_SENSOR,
    CONF_HOUSE_POWER_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_SOLAR_SCHEDULE_ENTITY,
    CONF_STATUS_SENSOR,
    CONF_TARGET_SOC_LIMIT,
    CONF_TIME_SCHEDULE_ENTITY,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
    EASEE_DOMAIN,
    ELPRIS_KVART_DOMAIN,
    MAX_SCAN_INTERVAL_SECONDS,
    MIN_SCAN_INTERVAL_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

HELP_URL_GLOBAL = "https://github.com/AlleHj/smart_ev_charging"

# Logisk fältordning i UI: Laddbox & Pris -> Smart laddning & Bil -> Solenergi -> System
ALL_CONF_KEYS: tuple[str, ...] = (
    CONF_CHARGER_DEVICE,
    CONF_STATUS_SENSOR,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_PRICE_SENSOR,
    CONF_TIME_SCHEDULE_ENTITY,
    CONF_EV_SOC_SENSOR,
    CONF_TARGET_SOC_LIMIT,
    CONF_CHARGER_POWER_ENERGY_SENSOR,
    CONF_COST_PRICE_SENSOR,
    CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR,
    CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_HOUSE_POWER_SENSOR,
    CONF_SOLAR_SCHEDULE_ENTITY,
    CONF_SCAN_INTERVAL,
    CONF_DEBUG_LOGGING,
)

REQUIRED_CONF_SETUP_KEYS: frozenset[str] = frozenset(
    {
        CONF_CHARGER_DEVICE,
        CONF_STATUS_SENSOR,
        CONF_CHARGER_ENABLED_SWITCH_ID,
        CONF_PRICE_SENSOR,
    }
)

BOOLEAN_CONF_KEYS: frozenset[str] = frozenset(
    {
        CONF_ENABLE_SOLAR_ENTITIES,
        CONF_DEBUG_LOGGING,
    }
)

OPTIONAL_ENTITY_CONF_KEYS: frozenset[str] = frozenset(
    {
        CONF_TIME_SCHEDULE_ENTITY,
        CONF_HOUSE_POWER_SENSOR,
        CONF_SOLAR_PRODUCTION_SENSOR,
        CONF_SOLAR_SCHEDULE_ENTITY,
        CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR,
        CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
        CONF_CHARGER_POWER_ENERGY_SENSOR,
        CONF_COST_PRICE_SENSOR,
        CONF_EV_SOC_SENSOR,
    }
)

MAYBE_SELECTOR_CONF_KEYS: frozenset[str] = OPTIONAL_ENTITY_CONF_KEYS | {
    CONF_TARGET_SOC_LIMIT
}


def is_elpris_kvart_installed(hass: HomeAssistant) -> bool:
    """Kontrollerar om integrationen Elpris Kvart finns konfigurerad i Home Assistant.

    Args:
        hass: Home Assistant-instansen.

    Returns:
        True om minst en konfigurationspost för elpris_kvart finns, annars False.
    """
    return bool(hass.config_entries.async_entries(ELPRIS_KVART_DOMAIN))


def validate_elpris_kvart_sensor(
    hass: HomeAssistant, entity_id: str | None
) -> str | None:
    """Validerar att angiven prissensor är en kvartsuppdaterad prissensor från Elpris Kvart.

    Avvisar både sensorer från andra integrationer ('invalid_price_sensor') och
    hjälpsensorer i Elpris Kvart som visar fast påslag eller dygnssnitt ('invalid_price_sensor_type').

    Args:
        hass: Home Assistant-instansen.
        entity_id: Entitets-ID som valts för elprissensorn.

    Returns:
        None om sensorn är giltig, annars felnyckel för översättning.
    """
    if not entity_id or not isinstance(entity_id, str):
        return "required_field"
    cleaned = entity_id.strip()
    if not cleaned.startswith("sensor."):
        return "invalid_price_sensor"

    ent_reg = er.async_get(hass)
    reg_entry = ent_reg.async_get(cleaned)
    if reg_entry is not None:
        if reg_entry.platform != ELPRIS_KVART_DOMAIN:
            return "invalid_price_sensor"
        uid_lower = (reg_entry.unique_id or "").lower()
        if "surcharge" in uid_lower or "average" in uid_lower:
            return "invalid_price_sensor_type"
        return None

    # Defensiv fallback om en Elpris Kvart-sensor ännu saknar registerpost i test
    state_obj = hass.states.get(cleaned)
    if state_obj is not None and "price_area" in state_obj.attributes:
        if "price_points_today" in state_obj.attributes:
            return "invalid_price_sensor_type"
        return None

    return "invalid_price_sensor"


def is_valid_elpris_kvart_sensor(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Kontrollerar om angiven prissensor är en giltig Elpris Kvart-prissensor.

    Args:
        hass: Home Assistant-instansen.
        entity_id: Entitets-ID att kontrollera.

    Returns:
        True om sensorn är giltig, annars False.
    """
    return validate_elpris_kvart_sensor(hass, entity_id) is None


def _build_selector_map(hass: HomeAssistant) -> dict[str, Any]:
    """Skapar selektorer för samtliga fält i konfigurations- och alternativflödet.

    Om Easee-integrationen är installerad filtreras enhetsväljaren strikt på 'easee',
    annars tillåts valfri enhet i Home Assistant så att demo-entiteter i Dev Containern kan testas.

    Args:
        hass: Home Assistant-instansen.

    Returns:
        Ett uppslagsverk från konfigurationsnyckel till motsvarande Home Assistant-selektor.
    """
    easee_configured = bool(hass.config_entries.async_entries(EASEE_DOMAIN))
    charger_selector = (
        DeviceSelector(DeviceSelectorConfig(integration=EASEE_DOMAIN))
        if easee_configured
        else DeviceSelector(DeviceSelectorConfig())
    )
    return {
        CONF_CHARGER_DEVICE: charger_selector,
        CONF_STATUS_SENSOR: EntitySelector(
            EntitySelectorConfig(domain="sensor", multiple=False)
        ),
        CONF_CHARGER_ENABLED_SWITCH_ID: EntitySelector(
            EntitySelectorConfig(domain="switch", multiple=False)
        ),
        CONF_PRICE_SENSOR: EntitySelector(
            EntitySelectorConfig(
                integration=ELPRIS_KVART_DOMAIN,
                domain="sensor",
                multiple=False,
            )
        ),
        CONF_TIME_SCHEDULE_ENTITY: EntitySelector(
            EntitySelectorConfig(
                domain=["schedule", "input_boolean"],
                multiple=False,
            )
        ),
        CONF_EV_SOC_SENSOR: EntitySelector(
            EntitySelectorConfig(
                domain="sensor",
                device_class=SensorDeviceClass.BATTERY,
                multiple=False,
            )
        ),
        CONF_TARGET_SOC_LIMIT: NumberSelector(
            NumberSelectorConfig(
                min=0,
                max=100,
                step=0.5,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement="%",
            )
        ),
        CONF_CHARGER_POWER_ENERGY_SENSOR: EntitySelector(
            EntitySelectorConfig(
                domain="sensor",
                device_class=[SensorDeviceClass.POWER, SensorDeviceClass.ENERGY],
                multiple=False,
            )
        ),
        CONF_COST_PRICE_SENSOR: EntitySelector(
            EntitySelectorConfig(domain="sensor", multiple=False)
        ),
        CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR: EntitySelector(
            EntitySelectorConfig(domain="sensor", multiple=False)
        ),
        CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: EntitySelector(
            EntitySelectorConfig(domain="sensor", multiple=False)
        ),
        CONF_ENABLE_SOLAR_ENTITIES: BooleanSelector(BooleanSelectorConfig()),
        CONF_SOLAR_PRODUCTION_SENSOR: EntitySelector(
            EntitySelectorConfig(
                domain="sensor",
                device_class=SensorDeviceClass.POWER,
                multiple=False,
            )
        ),
        CONF_HOUSE_POWER_SENSOR: EntitySelector(
            EntitySelectorConfig(
                domain="sensor",
                device_class=SensorDeviceClass.POWER,
                multiple=False,
            )
        ),
        CONF_SOLAR_SCHEDULE_ENTITY: EntitySelector(
            EntitySelectorConfig(
                domain=["schedule", "input_boolean"],
                multiple=False,
            )
        ),
        CONF_SCAN_INTERVAL: NumberSelector(
            NumberSelectorConfig(
                min=MIN_SCAN_INTERVAL_SECONDS,
                max=MAX_SCAN_INTERVAL_SECONDS,
                step=1,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement="sekunder",
            )
        ),
        CONF_DEBUG_LOGGING: BooleanSelector(BooleanSelectorConfig()),
    }


def _build_common_schema(
    hass: HomeAssistant,
    current_settings: dict[str, Any],
    user_input_for_repopulating: dict[str, Any] | None = None,
    *,
    is_options_flow: bool = False,
) -> vol.Schema:
    """Bygger ett gemensamt formulärschema för både ConfigFlow och OptionsFlow.

    Args:
        hass: Home Assistant-instansen.
        current_settings: Befintliga sparade inställningar (data sammanslaget med options).
        user_input_for_repopulating: Senast inskickad användarinmatning vid valideringsfel.
        is_options_flow: True om schemat byggs för OptionsFlow, False för ConfigFlow.

    Returns:
        Ett probatio/voluptuous-schema anpassat för aktuellt formulärsteg.
    """
    selectors = _build_selector_map(hass)
    schema_dict: dict[Any, Any] = {}
    is_initial_setup_display = (
        not is_options_flow and user_input_for_repopulating is None
    )

    for conf_key in ALL_CONF_KEYS:
        selector_orig = selectors[conf_key]
        if (
            user_input_for_repopulating is not None
            and conf_key in user_input_for_repopulating
        ):
            val_for_ui: Any = user_input_for_repopulating[conf_key]
        elif conf_key == CONF_SCAN_INTERVAL:
            val_for_ui = current_settings.get(conf_key, DEFAULT_SCAN_INTERVAL_SECONDS)
        elif conf_key in BOOLEAN_CONF_KEYS:
            val_for_ui = current_settings.get(conf_key, False)
        else:
            val_for_ui = current_settings.get(conf_key)

        if is_options_flow:
            field_validator: Any = (
                vol.Maybe(selector_orig)
                if conf_key in MAYBE_SELECTOR_CONF_KEYS
                else selector_orig
            )
            if conf_key in BOOLEAN_CONF_KEYS:
                schema_dict[vol.Optional(conf_key, default=bool(val_for_ui))] = (
                    field_validator
                )
            elif conf_key == CONF_SCAN_INTERVAL:
                schema_dict[
                    vol.Optional(
                        conf_key,
                        default=int(val_for_ui or DEFAULT_SCAN_INTERVAL_SECONDS),
                    )
                ] = field_validator
            else:
                ui_suggestion = (
                    ""
                    if conf_key in OPTIONAL_ENTITY_CONF_KEYS and val_for_ui is None
                    else (val_for_ui if val_for_ui is not None else "")
                )
                schema_dict[
                    vol.Optional(
                        conf_key, description={"suggested_value": ui_suggestion}
                    )
                ] = field_validator

        elif is_initial_setup_display:
            if conf_key in REQUIRED_CONF_SETUP_KEYS:
                schema_dict[vol.Required(conf_key, default=vol.UNDEFINED)] = (
                    selector_orig
                )
            elif conf_key in MAYBE_SELECTOR_CONF_KEYS:
                schema_dict[vol.Optional(conf_key, default=None)] = vol.Maybe(
                    selector_orig
                )
            elif conf_key == CONF_SCAN_INTERVAL:
                schema_dict[
                    vol.Optional(conf_key, default=DEFAULT_SCAN_INTERVAL_SECONDS)
                ] = selector_orig
            elif conf_key in BOOLEAN_CONF_KEYS:
                schema_dict[vol.Optional(conf_key, default=False)] = selector_orig
            else:
                schema_dict[vol.Optional(conf_key, default=val_for_ui)] = selector_orig

        else:
            repop_validator: Any = (
                vol.Maybe(selector_orig)
                if conf_key in MAYBE_SELECTOR_CONF_KEYS
                else selector_orig
            )
            if conf_key in REQUIRED_CONF_SETUP_KEYS:
                schema_dict[vol.Required(conf_key, default=val_for_ui)] = (
                    repop_validator
                )
            else:
                schema_dict[vol.Optional(conf_key, default=val_for_ui)] = (
                    repop_validator
                )

    return vol.Schema(schema_dict)


def _validate_and_normalize_input(
    hass: HomeAssistant,
    user_input: dict[str, Any],
    fallback_settings: dict[str, Any] | None = None,
    *,
    is_options_flow: bool = False,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validerar och normaliserar formulärdata för både ConfigFlow och OptionsFlow.

    Args:
        hass: Home Assistant-instansen för kontroll mot EntityRegistry.
        user_input: Mottagna värden från användargränssnittet.
        fallback_settings: Befintliga inställningar för fält som ej ändrats i OptionsFlow.
        is_options_flow: True om anropet kommer från OptionsFlow.

    Returns:
        En tupel med (normaliserad_data, feluppslagsverk).
    """
    normalized: dict[str, Any] = {}
    errors: dict[str, str] = {}
    existing = fallback_settings or {}

    for conf_key in ALL_CONF_KEYS:
        raw_val = user_input.get(conf_key)

        if conf_key in BOOLEAN_CONF_KEYS:
            if conf_key in user_input:
                normalized[conf_key] = bool(isinstance(raw_val, bool) and raw_val)
            else:
                normalized[conf_key] = bool(existing.get(conf_key, False))
            continue

        if conf_key in OPTIONAL_ENTITY_CONF_KEYS:
            if raw_val is None or (isinstance(raw_val, str) and not raw_val.strip()):
                normalized[conf_key] = None
            else:
                normalized[conf_key] = str(raw_val).strip()
            continue

        if conf_key == CONF_TARGET_SOC_LIMIT:
            if raw_val is None or str(raw_val).strip() == "":
                normalized[conf_key] = None
            else:
                try:
                    soc_val = float(raw_val)
                    if not (0.0 <= soc_val <= 100.0):
                        errors[conf_key] = "invalid_target_soc"
                    else:
                        normalized[conf_key] = soc_val
                except (TypeError, ValueError):
                    errors[conf_key] = "invalid_target_soc"
            continue

        if conf_key == CONF_SCAN_INTERVAL:
            if raw_val is None or str(raw_val).strip() == "":
                normalized[conf_key] = DEFAULT_SCAN_INTERVAL_SECONDS
            else:
                try:
                    scan_val = int(raw_val)
                    if not (
                        MIN_SCAN_INTERVAL_SECONDS
                        <= scan_val
                        <= MAX_SCAN_INTERVAL_SECONDS
                    ):
                        errors[conf_key] = "invalid_scan_interval"
                    else:
                        normalized[conf_key] = scan_val
                except (TypeError, ValueError):
                    errors[conf_key] = "invalid_scan_interval"
            continue

        if conf_key in REQUIRED_CONF_SETUP_KEYS:
            effective_val = raw_val
            if (
                is_options_flow
                and (
                    effective_val is None
                    or (isinstance(effective_val, str) and not effective_val.strip())
                )
                and conf_key not in user_input
            ):
                effective_val = existing.get(conf_key)

            if effective_val is None or (
                isinstance(effective_val, str) and not effective_val.strip()
            ):
                errors[conf_key] = "required_field"
            else:
                cleaned_str = str(effective_val).strip()
                if conf_key == CONF_PRICE_SENSOR:
                    price_error = validate_elpris_kvart_sensor(hass, cleaned_str)
                    if price_error is not None:
                        errors[conf_key] = price_error
                    else:
                        normalized[conf_key] = cleaned_str
                else:
                    normalized[conf_key] = cleaned_str
            continue

        normalized[conf_key] = raw_val

    return normalized, errors


class SmartEVChargingOptionsFlowHandler(OptionsFlow):
    """Hanterar alternativflödet (OptionsFlow) för Avancerad Elbilsladdning."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visar och sparar uppdaterade alternativ för integrationen.

        Args:
            user_input: Inskickade alternativ från formuläret eller None vid öppning.

        Returns:
            ConfigFlowResult som antingen visar formuläret eller sparar posten.
        """
        current_settings: dict[str, Any] = {
            **self.config_entry.data,
            **self.config_entry.options,
        }

        if user_input is not None:
            _LOGGER.debug("OptionsFlow: Mottaget user_input: %s", user_input)
            options_to_save, errors = _validate_and_normalize_input(
                self.hass,
                user_input,
                current_settings,
                is_options_flow=True,
            )
            if errors:
                return self.async_show_form(
                    step_id="init",
                    data_schema=_build_common_schema(
                        self.hass,
                        current_settings,
                        user_input,
                        is_options_flow=True,
                    ),
                    errors=errors,
                    description_placeholders={"help_url": HELP_URL_GLOBAL},
                )

            _LOGGER.debug("OptionsFlow: Sparar options: %s", options_to_save)
            return self.async_create_entry(title="", data=options_to_save)

        return self.async_show_form(
            step_id="init",
            data_schema=_build_common_schema(
                self.hass,
                current_settings,
                None,
                is_options_flow=True,
            ),
            errors={},
            description_placeholders={"help_url": HELP_URL_GLOBAL},
        )


class SmartEVChargingConfigFlow(ConfigFlow, domain=DOMAIN):
    """Hanterar nyinstallation via konfigurationsflödet för Avancerad Elbilsladdning."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Hanterar användarens initiala konfigurationssteg och kräver Elpris Kvart.

        Args:
            user_input: Inmatade konfigurationsvärden eller None vid första visning.

        Returns:
            ConfigFlowResult som avbryter om Elpris Kvart saknas, visar formulär eller skapar post.
        """
        if not is_elpris_kvart_installed(self.hass):
            _LOGGER.warning(
                "Avbryter konfiguration av %s: Elpris Kvart (%s) är inte installerad.",
                DOMAIN,
                ELPRIS_KVART_DOMAIN,
            )
            return self.async_abort(reason="elpris_kvart_not_installed")

        if user_input is not None:
            _LOGGER.debug("ConfigFlow: Mottaget user_input: %s", user_input)
            data_to_save, errors = _validate_and_normalize_input(
                self.hass,
                user_input,
                is_options_flow=False,
            )
            if errors:
                return self.async_show_form(
                    step_id="user",
                    data_schema=_build_common_schema(
                        self.hass,
                        {},
                        user_input,
                        is_options_flow=False,
                    ),
                    errors=errors,
                    description_placeholders={"help_url": HELP_URL_GLOBAL},
                )

            await self.async_set_unique_id(f"{DOMAIN}_smart_charger_main_instance")
            self._abort_if_unique_id_configured()

            return self.async_create_entry(title=DEFAULT_NAME, data=data_to_save)

        return self.async_show_form(
            step_id="user",
            data_schema=_build_common_schema(
                self.hass, {}, None, is_options_flow=False
            ),
            errors={},
            description_placeholders={"help_url": HELP_URL_GLOBAL},
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry[Any],
    ) -> SmartEVChargingOptionsFlowHandler:
        """Returnerar hanteraren för integrationens alternativflöde.

        Args:
            config_entry: Aktuell konfigurationspost (krävs av Home Assistants signatur).

        Returns:
            En ny instans av SmartEVChargingOptionsFlowHandler.
        """
        del config_entry
        return SmartEVChargingOptionsFlowHandler()
