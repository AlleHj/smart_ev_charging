# Version: 2026-12-10 - Tester för ConfigFlow och OptionsFlow inklusive hårt krav på Elpris Kvart (AC-3, AC-4)
"""Enhetstester för konfigurations- och alternativflödet i Avancerad Elbilsladdning."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import entity_registry as er

from custom_components.smart_ev_charging.const import (
    CONF_CHARGER_DEVICE,
    CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_DEBUG_LOGGING,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_EV_SOC_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_STATUS_SENSOR,
    CONF_TARGET_SOC_LIMIT,
    CONF_TIME_SCHEDULE_ENTITY,
    DOMAIN,
)
from tests.conftest import MockConfigEntry


async def test_config_flow_aborts_when_elpris_kvart_missing(
    hass: HomeAssistant,
) -> None:
    """Verifierar AC-3: ConfigFlow avbryter direkt om Elpris Kvart inte är installerad."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "elpris_kvart_not_installed"


async def test_config_flow_rejects_non_elpris_kvart_sensor(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-3: ConfigFlow avvisar prissensorer från andra integrationer."""
    del elpris_kvart_setup
    other_entry = MockConfigEntry(domain="nordpool", data={}, entry_id="nordpool_1")
    other_entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    wrong_sensor = ent_reg.async_get_or_create(
        domain="sensor",
        platform="nordpool",
        unique_id="nordpool_se4",
        config_entry=other_entry,
        suggested_object_id="nordpool_kwh_se4",
    )
    hass.states.async_set(wrong_sensor.entity_id, "1.25")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_device_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
            CONF_PRICE_SENSOR: wrong_sensor.entity_id,
        },
    )
    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {CONF_PRICE_SENSOR: "invalid_price_sensor"}

    # Testa även att påslags-/snittprissensor inom Elpris Kvart avvisas med tydligt typfel
    elpris_entry = hass.config_entries.async_entries("elpris_kvart")[0]
    avg_sensor = ent_reg.async_get_or_create(
        domain="sensor",
        platform="elpris_kvart",
        unique_id="mock_elpris_kvart_se4_daily_average_ore",
        config_entry=elpris_entry,
        suggested_object_id="elpris_kvart_se4_dagens_snittpris",
    )
    hass.states.async_set(avg_sensor.entity_id, "85.0")

    result3 = await hass.config_entries.flow.async_configure(
        result2["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_device_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
            CONF_PRICE_SENSOR: avg_sensor.entity_id,
        },
    )
    assert result3["type"] is FlowResultType.FORM
    assert result3["errors"] == {CONF_PRICE_SENSOR: "invalid_price_sensor_type"}


async def test_config_flow_validation_and_success_plus_single_instance(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-3 och AC-4: valideringsfel, lyckat skapande och skydd mot dubblettinstans."""
    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_is_enabled", "on")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    # Testa att NumberSelector avvisar värden utanför [0, 100] resp. [10, 3600] i schemat
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={
                CONF_CHARGER_DEVICE: "easee_device_1",
                CONF_STATUS_SENSOR: "sensor.easee_status",
                CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
                CONF_PRICE_SENSOR: elpris_kvart_setup,
                CONF_TARGET_SOC_LIMIT: 120,
                CONF_SCAN_INTERVAL: 5,
            },
        )

    # Giltig inmatning: fyll i solsensor men låt enable_solar_entities vara False (inaktivt)
    ok_result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_device_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_EV_SOC_SENSOR: "sensor.ev9_battery",
            CONF_TARGET_SOC_LIMIT: 80.0,
            CONF_ENABLE_SOLAR_ENTITIES: False,
            CONF_SOLAR_PRODUCTION_SENSOR: "sensor.solar_power",
            CONF_SCAN_INTERVAL: 30,
            CONF_DEBUG_LOGGING: True,
        },
    )
    assert ok_result["type"] is FlowResultType.CREATE_ENTRY
    assert ok_result["title"] == "Avancerad Elbilsladdning"
    assert ok_result["data"][CONF_PRICE_SENSOR] == elpris_kvart_setup
    assert ok_result["data"][CONF_TARGET_SOC_LIMIT] == 80.0
    assert ok_result["data"][CONF_ENABLE_SOLAR_ENTITIES] is False
    assert ok_result["data"][CONF_SOLAR_PRODUCTION_SENSOR] == "sensor.solar_power"
    assert ok_result["data"][CONF_TIME_SCHEDULE_ENTITY] is None

    # Försök lägga till en andra instans -> already_configured
    dup_init = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    dup_res = await hass.config_entries.flow.async_configure(
        dup_init["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_device_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
    )
    assert dup_res["type"] is FlowResultType.ABORT
    assert dup_res["reason"] == "already_configured"


async def test_options_flow_modify_and_clear_optional_fields(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-3 och AC-4: OptionsFlow validerar Elpris Kvart och kan rensa valfria fält till None."""
    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_is_enabled", "on")
    hass.states.async_set("sensor.ev9_battery", "65")
    hass.states.async_set("sensor.solar_power", "0")

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Avancerad Elbilsladdning",
        data={
            CONF_CHARGER_DEVICE: "easee_device_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_EV_SOC_SENSOR: "sensor.ev9_battery",
            CONF_SOLAR_PRODUCTION_SENSOR: "sensor.solar_power",
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: "sensor.easee_dyn_limit",
            CONF_TARGET_SOC_LIMIT: 80.0,
            CONF_SCAN_INTERVAL: 30,
            CONF_DEBUG_LOGGING: False,
        },
        entry_id="test_options_entry_1",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    opt_init = await hass.config_entries.options.async_init(entry.entry_id)
    assert opt_init["type"] is FlowResultType.FORM

    # Testa ogiltig prissensor i OptionsFlow
    bad_opt = await hass.config_entries.options.async_configure(
        opt_init["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_device_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
            CONF_PRICE_SENSOR: "sensor.finns_ej_alls",
        },
    )
    assert bad_opt["type"] is FlowResultType.FORM
    assert bad_opt["errors"] == {CONF_PRICE_SENSOR: "invalid_price_sensor"}

    # Rensa valfria fält (SOLAR, EV_SOC och TARGET_SOC_LIMIT utelämnas/tomma som HA UI gör vid rensning)
    ok_opt = await hass.config_entries.options.async_configure(
        bad_opt["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_device_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_is_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_SCAN_INTERVAL: 45,
            CONF_DEBUG_LOGGING: True,
        },
    )
    assert ok_opt["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert entry.options[CONF_SOLAR_PRODUCTION_SENSOR] is None
    assert entry.options[CONF_EV_SOC_SENSOR] is None
    assert entry.options[CONF_TARGET_SOC_LIMIT] is None
    assert entry.options[CONF_SCAN_INTERVAL] == 45
    assert entry.options[CONF_DEBUG_LOGGING] is True
