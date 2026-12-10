# Version: 2026-12-10 - Tester för __init__.py, runtime_data, RestoreEntity, DeviceInfo och villkorade sol-entiteter (AC-3, AC-5, AC-15, AC-16)
"""Enhetstester för livscykel, runtime_data, tillståndsåterställning och entitetsstruktur."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import restore_state as rs
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.helpers.json import JSONEncoder
from homeassistant.util import dt as dt_util

from custom_components.smart_ev_charging import SmartEVChargingRuntimeData
from custom_components.smart_ev_charging.const import (
    CONF_CHARGER_DEVICE,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_HOUSE_POWER_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_SOLAR_SCHEDULE_ENTITY,
    CONF_STATUS_SENSOR,
    DOMAIN,
    ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR,
    ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH,
    ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR,
    ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH,
    ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR,
    ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT,
    ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER,
    ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER,
    ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH,
    ENTITY_ID_SUFFIX_PLANNED_START_SENSOR,
    ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT,
    ENTITY_ID_SUFFIX_SESSION_COST_SENSOR,
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
    ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER,
    ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR,
    FRONTEND_CARD_URL,
    INTEGRATION_VERSION,
)
from tests.conftest import MockConfigEntry


def _seed_restore_cache(
    hass: HomeAssistant,
    states: list[tuple[State, dict[str, Any] | None]],
) -> None:
    """Fyller RestoreStateData-cachen kompatibelt med både äldre och 2026+ HA Core (Stable & Dev).

    Nyare Home Assistant Core indexerar återställda tillstånd per `entity_registry_id` via
    `_async_load_stored_states`, medan `pytest-homeassistant-custom-component` på PyPI enbart
    sätter det utfasade attributet `data.last_states`.
    """
    data = rs.async_get(hass)
    now = dt_util.utcnow()
    serialized_items: list[dict[str, Any]] = []
    stored_by_entity_id: dict[str, rs.StoredState] = {}

    for state, extra_data in states:
        restored_state = {
            **state.as_dict(),
            "attributes": json.loads(
                json.dumps(dict(state.attributes), cls=JSONEncoder)
            ),
        }
        item: dict[str, Any] = {
            "state": restored_state,
            "extra_data": extra_data,
            "last_seen": now,
        }
        serialized_items.append(item)
        stored_by_entity_id[state.entity_id] = rs.StoredState.from_dict(item)

    if hasattr(data, "_async_load_stored_states"):
        data._async_load_stored_states(serialized_items)
    if hasattr(data, "last_states"):
        data.last_states = stored_by_entity_id


async def test_setup_fails_with_entry_not_ready_without_elpris_kvart(
    hass: HomeAssistant,
) -> None:
    """Verifierar AC-3: async_setup_entry försätter posten i SETUP_RETRY om Elpris Kvart saknas."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_dev_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: "sensor.elpris_kvart_se4_spotpris",
        },
        entry_id="entry_no_elpris",
    )
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_runtime_data_device_info_conditional_solar_and_unload(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-5, AC-15 och AC-16: runtime_data, DeviceInfo, villkorade sol-entiteter och avlastning."""
    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", "on")
    hass.states.async_set("sensor.solar_w", "3500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.house_w", "1200", {"unit_of_measurement": "W"})
    hass.states.async_set("schedule.solar_sched", "on")

    # Alla solfälten är ifyllda, MEN enable_solar_entities är False -> inga sol-entiteter ska skapas!
    entry_id = "entry_smart_only"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_dev_1",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_ENABLE_SOLAR_ENTITIES: False,
            CONF_SOLAR_PRODUCTION_SENSOR: "sensor.solar_w",
            CONF_HOUSE_POWER_SENSOR: "sensor.house_w",
            CONF_SOLAR_SCHEDULE_ENTITY: "schedule.solar_sched",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # AC-5: runtime_data används istället för hass.data[DOMAIN]
    assert isinstance(entry.runtime_data, SmartEVChargingRuntimeData)
    assert DOMAIN not in hass.data

    ent_reg = er.async_get(hass)
    expected_non_solar = [
        ("switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH),
        ("switch", ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH),
        ("switch", ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH),
        ("number", ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER),
        ("select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT),
        ("select", ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT),
        ("sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR),
        ("sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR),
        ("sensor", ENTITY_ID_SUFFIX_PLANNED_START_SENSOR),
        ("sensor", ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR),
        ("sensor", ENTITY_ID_SUFFIX_SESSION_COST_SENSOR),
        ("sensor", ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR),
    ]
    for domain_name, suffix in expected_non_solar:
        assert (
            ent_reg.async_get_entity_id(domain_name, DOMAIN, f"{entry_id}_{suffix}")
            is not None
        )

    # AC-15: Inga sol-entiteter skapade när solsensor saknas
    for domain_name, suffix in (
        ("switch", ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH),
        ("number", ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER),
        ("number", ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER),
    ):
        assert (
            ent_reg.async_get_entity_id(domain_name, DOMAIN, f"{entry_id}_{suffix}")
            is None
        )

    # AC-16: Kontrollera DeviceInfo (DeviceEntryType.SERVICE) med modern 2026-metod
    dev_reg = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
    assert len(devices) == 1
    device = devices[0]
    assert device.entry_type is DeviceEntryType.SERVICE
    assert device.manufacturer == "AlleHj"
    assert device.sw_version == INTEGRATION_VERSION

    # Aktivera sol-entiteter i options -> sol-entiteter skapas med redan sparade solfält!
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.data, CONF_ENABLE_SOLAR_ENTITIES: True},
    )
    await hass.async_block_till_done()

    for domain_name, suffix in (
        ("switch", ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH),
        ("number", ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER),
        ("number", ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER),
    ):
        assert (
            ent_reg.async_get_entity_id(domain_name, DOMAIN, f"{entry_id}_{suffix}")
            is not None
        )

    # Slå AV enable_solar_entities igen (MEDAN alla solfälten ligger kvar ifyllda!)
    # -> sol-entiteterna ska städas bort ur EntityRegistry men solfälten vara kvar i options!
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.data, CONF_ENABLE_SOLAR_ENTITIES: False},
    )
    await hass.async_block_till_done()

    assert entry.options[CONF_SOLAR_PRODUCTION_SENSOR] == "sensor.solar_w"
    assert entry.options[CONF_HOUSE_POWER_SENSOR] == "sensor.house_w"
    for domain_name, suffix in (
        ("switch", ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH),
        ("number", ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER),
        ("number", ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER),
    ):
        assert (
            ent_reg.async_get_entity_id(domain_name, DOMAIN, f"{entry_id}_{suffix}")
            is None
        )

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_restore_state_across_restart_while_connected(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-5 och AC-12: RestoreEntity/RestoreSensor återställer tid och val vid omstart."""
    entry_id = "entry_restore_test"
    ent_reg = er.async_get(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_dev_restore",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)

    # Förregistrera entiteter så vi vet exakta entity_id för restore-cachen
    smart_sw = ent_reg.async_get_or_create(
        "switch",
        DOMAIN,
        f"{entry_id}_{ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH}",
        config_entry=entry,
    )
    dur_sel = ent_reg.async_get_or_create(
        "select",
        DOMAIN,
        f"{entry_id}_{ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT}",
        config_entry=entry,
    )
    dur_sens = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry_id}_{ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR}",
        config_entry=entry,
    )
    cost_sens = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry_id}_{ENTITY_ID_SUFFIX_SESSION_COST_SENSOR}",
        config_entry=entry,
    )
    last_cost_sens = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry_id}_{ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR}",
        config_entry=entry,
    )

    _seed_restore_cache(
        hass,
        [
            (State(smart_sw.entity_id, STATE_ON), None),
            (State(dur_sel.entity_id, "3 h"), None),
            (
                State(
                    dur_sens.entity_id,
                    "45.0",
                    {"accumulated_seconds": 2700, "unit_of_measurement": "min"},
                ),
                None,
            ),
            (
                State(
                    cost_sens.entity_id,
                    "14.85",
                    {
                        "accumulated_cost_sek": 14.8525,
                        "session_energy_kwh": 8.25,
                        "unit_of_measurement": "SEK",
                    },
                ),
                None,
            ),
            (
                State(
                    last_cost_sens.entity_id,
                    "32.40",
                    {
                        "last_session_cost_sek": 32.401,
                        "energy_kwh": 24.0,
                        "average_price_sek_per_kwh": 1.35,
                        "charged_duration": "2 h 15 min",
                        "ended_at": "2026-12-10T06:30:00+01:00",
                        "unit_of_measurement": "SEK",
                    },
                ),
                None,
            ),
        ],
    )

    # Bilen är fortfarande inkopplad men pausad vid högt elpris (250 öre > 1,50 kr)
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", "on")
    hass.states.async_set(
        elpris_kvart_setup,
        "250.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.is_state(smart_sw.entity_id, STATE_ON)
    assert hass.states.is_state(dur_sel.entity_id, "3 h")
    restored_dur_state = hass.states.get(dur_sens.entity_id)
    assert restored_dur_state is not None
    assert float(restored_dur_state.state) == 45.0
    assert restored_dur_state.attributes["accumulated_seconds"] == 2700
    assert restored_dur_state.attributes["remaining_minutes"] == 135.0

    restored_cost_state = hass.states.get(cost_sens.entity_id)
    assert restored_cost_state is not None
    assert float(restored_cost_state.state) == 14.85
    assert restored_cost_state.attributes["session_energy_kwh"] == 8.25

    restored_last_cost_state = hass.states.get(last_cost_sens.entity_id)
    assert restored_last_cost_state is not None
    assert float(restored_last_cost_state.state) == 32.40
    assert restored_last_cost_state.attributes["energy_kwh"] == 24.0
    assert restored_last_cost_state.attributes["charged_duration"] == "2 h 15 min"


async def test_frontend_custom_card_registration_is_idempotent_and_preserves_clean_hass_data(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-22: Lovelace-kortet registreras automatiskt en enda gång utan att röra hass.data[DOMAIN]."""
    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", "on")

    mock_http = MagicMock()
    mock_http.async_register_static_paths = AsyncMock()
    hass.http = mock_http

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_dev_card",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id="entry_card_reg",
    )
    entry.add_to_hass(hass)

    with patch("custom_components.smart_ev_charging.add_extra_js_url") as mock_add_js:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert DOMAIN not in hass.data
        assert mock_http.async_register_static_paths.await_count == 1
        static_cfgs = mock_http.async_register_static_paths.await_args[0][0]
        assert len(static_cfgs) == 1
        assert static_cfgs[0].url_path == FRONTEND_CARD_URL
        assert mock_add_js.call_count == 1
        registered_js_url = mock_add_js.call_args[0][1]
        assert registered_js_url.startswith(
            f"{FRONTEND_CARD_URL}?v={INTEGRATION_VERSION}-"
        )

        # Vid omladdning av integrationen får varken rutten eller JS-modulen dubbelregistreras
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert mock_http.async_register_static_paths.await_count == 1
        assert mock_add_js.call_count == 1
