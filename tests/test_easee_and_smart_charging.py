# Version: 2026-12-10 - Tester för Easee-kommunikation, realtidslyssnare, 0,00 kr/minuspris, kill-switch och SoC unavailable (AC-6..AC-11)
"""Enhetstester för Easee-styrning, prishantering, realtidslyssnare och SoC-hantering."""

from __future__ import annotations

from homeassistant.components.number import (
    ATTR_VALUE,
    SERVICE_SET_VALUE,
)
from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.smart_ev_charging.const import (
    CONF_CHARGER_DEVICE,
    CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR,
    CONF_DEBUG_LOGGING,
    CONF_EV_SOC_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_STATUS_SENSOR,
    CONF_TARGET_SOC_LIMIT,
    CONF_TIME_SCHEDULE_ENTITY,
    CONTROL_MODE_MANUAL,
    CONTROL_MODE_PRICE_TIME,
    DOMAIN,
    EASEE_DOMAIN,
    EASEE_SERVICE_ACTION_COMMAND,
    EASEE_SERVICE_SET_DYNAMIC_CURRENT,
    ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR,
    ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER,
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
    ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR,
)
from tests.conftest import MockConfigEntry, async_mock_service


def _entity_id(hass: HomeAssistant, entry_id: str, platform: str, suffix: str) -> str:
    """Hjälpfunktion för att hämta registrerat entity_id via unique_id."""
    resolved = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{entry_id}_{suffix}"
    )
    assert resolved is not None
    return resolved


async def test_easee_commands_realtime_listeners_completed_and_anti_spam(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-6, AC-7 och AC-8: realtidslyssnare, resume/start/override/pause, int-ström och completed-skydd."""
    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    limit_calls = async_mock_service(
        hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT
    )

    hass.states.async_set(
        "sensor.easee_status",
        "disconnected",
        {"circuit.ratedCurrent": 16, "state.cableRating": 20},
    )
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set("schedule.laddschema", STATE_ON)
    # Högt pris initialt: 258,26 öre/kWh (2,5826 kr > 1,50 kr default pristak)
    hass.states.async_set(
        elpris_kvart_setup,
        "258.26",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    entry_id = "entry_easee_test"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_box_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_TIME_SCHEDULE_ENTITY: "schedule.laddschema",
            CONF_DEBUG_LOGGING: True,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _entity_id(
        hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH
    )
    mode_sens = _entity_id(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _entity_id(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR
    )

    # Slå PÅ Smart laddning via tjänsteanrop (utan manuell coordinator.async_refresh!)
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # AC-8: Bilen kopplas in under högt elpris -> Easee går till awaiting_start (32A reset i Easee)
    # Koordinatorn ska OMEDELBART via realtidslyssnaren skicka EN 'pause'!
    action_calls.clear()
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    assert len(action_calls) == 1
    assert action_calls[0].data == {
        "device_id": "easee_box_1",
        "action_command": "pause",
    }
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    reason_state = hass.states.get(reason_sens)
    assert reason_state is not None
    assert "2,58 > 1,50 kr/kWh" in reason_state.state

    # AC-8: En extra refresh i samma viloläge får INTE spamma ett nytt pause-kommando
    action_calls.clear()
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(action_calls) == 0

    # AC-6 & AC-7: Elpriset sjunker vid kvartsskifte till 45,0 öre/kWh (0,45 kr <= 1,50 kr)
    # Ska omedelbart skicka set_charger_dynamic_limit med int(16) OCH action_command 'resume' (ej 'start'!)
    limit_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "45.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()

    assert len(limit_calls) == 1
    assert limit_calls[0].data["device_id"] == "easee_box_1"
    assert limit_calls[0].data["current"] == 16
    assert type(limit_calls[0].data["current"]) is int
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)

    # AC-7: Om Easee kräver RFID-autentisering ('awaiting_authorization') skickas 'start'
    action_calls.clear()
    hass.states.async_set("sensor.easee_status", "awaiting_authorization")
    await hass.async_block_till_done()
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "start"

    # AC-7: Om Easee hålls av ett lokalt Easee-schema ('awaiting_scheduled_start') skickas 'override_schedule'
    action_calls.clear()
    hass.states.async_set("sensor.easee_status", "awaiting_scheduled_start")
    await hass.async_block_till_done()
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "override_schedule"

    # AC-7: När bilen själv meddelar att batteriet är fullt ('completed') skickas ALDRIG några kommandon!
    action_calls.clear()
    limit_calls.clear()
    hass.states.async_set("sensor.easee_status", "completed")
    await hass.async_block_till_done()
    assert len(action_calls) == 0
    assert len(limit_calls) == 0
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    completed_reason = hass.states.get(reason_sens)
    assert completed_reason is not None
    assert completed_reason.state == "Klar: Laddning avslutad av bilen"


async def test_zero_price_negative_price_kill_switch_and_soc_unavailable(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-9, AC-10 och AC-11: 0,00 kr, minuspris, kill-switch och EV9 SoC unavailable."""
    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    limit_calls = async_mock_service(
        hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT
    )

    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set("sensor.easee_max_amps", "16")
    hass.states.async_set("sensor.easee_dyn_amps", "0")
    # EV9 Batterinivå är Otillgänglig (som på användarens skärmdump!)
    hass.states.async_set("sensor.ev9_battery", STATE_UNAVAILABLE)

    entry_id = "entry_zero_and_soc"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_box_2",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR: "sensor.easee_max_amps",
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: "sensor.easee_dyn_amps",
            CONF_EV_SOC_SENSOR: "sensor.ev9_battery",
            CONF_TARGET_SOC_LIMIT: 80.0,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _entity_id(
        hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH
    )
    max_price_num = _entity_id(
        hass, entry_id, "number", ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER
    )
    mode_sens = _entity_id(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _entity_id(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR
    )

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    # AC-10: Sätt Max elpris till exakt 0.00 SEK/kWh! (Gamla koden föll här tillbaka till 999.0 kr!)
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: max_price_num, ATTR_VALUE: 0.0},
        blocking=True,
    )
    await hass.async_block_till_done()

    # Vid 50 öre (0,50 kr > 0,00 kr) får den INTE ladda!
    action_calls.clear()
    limit_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "50.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    state_50 = hass.states.get(reason_sens)
    assert state_50 is not None
    assert "0,50 > 0,00 kr/kWh" in state_50.state
    assert "(SoC otillgänglig)" in state_50.state
    assert state_50.attributes["ev_soc_available"] is False

    # Vid minuspris -12,0 öre/kWh (-0,12 <= 0,00 kr) SKA den ladda TROTS att EV9 SoC är unavailable (AC-10, AC-11)!
    action_calls.clear()
    limit_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "-12.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"
    state_neg = hass.states.get(reason_sens)
    assert state_neg is not None
    assert "(SoC otillgänglig)" in state_neg.state

    # Simulera att laddningen nu pågår och EV9 vaknar med 80 % SoC -> ska omedelbart pausa (AC-11)!
    hass.states.async_set("sensor.easee_status", "charging")
    hass.states.async_set("sensor.easee_dyn_amps", "16")
    await hass.async_block_till_done()

    action_calls.clear()
    hass.states.async_set("sensor.ev9_battery", "80")
    await hass.async_block_till_done()
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "pause"
    soc_done = hass.states.get(reason_sens)
    assert soc_done is not None
    assert soc_done.state == "Klar: Målnivå SoC uppnådd (80 %)"
    assert soc_done.attributes["ev_soc_available"] is True

    # AC-9: Stäng AV laddboxens huvudströmbrytare -> hård kill-switch, inga kommandon skickas
    hass.states.async_set("sensor.ev9_battery", "50")
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    action_calls.clear()
    limit_calls.clear()
    hass.states.async_set("switch.easee_enabled", STATE_OFF)
    await hass.async_block_till_done()
    assert len(action_calls) == 0
    assert len(limit_calls) == 0
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    kill_reason = hass.states.get(reason_sens)
    assert kill_reason is not None
    assert kill_reason.state == "Blockerad: Laddboxens huvudströmbrytare är AV"

    # AC-10: Om elprissensorn blir unavailable avvaktar komponenten säkert
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(elpris_kvart_setup, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    missing_price = hass.states.get(reason_sens)
    assert missing_price is not None
    assert "Väntar: Elpris saknas" in missing_price.state


async def test_easee_service_exception_is_handled_gracefully(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar defensiv felhantering om Easee-tjänsten kastar HomeAssistantError."""

    async def _failing_service(_call: ServiceCall) -> None:
        """Simulerar tillfälligt API-fel från Easee Cloud."""
        raise HomeAssistantError("Easee cloud timeout")

    hass.services.async_register(
        EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND, _failing_service
    )
    hass.services.async_register(
        EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT, _failing_service
    )

    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        elpris_kvart_setup,
        "30.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_err_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id="entry_err_handling",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _entity_id(
        hass, entry.entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.coordinator.last_update_success is True
