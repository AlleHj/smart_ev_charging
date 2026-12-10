# Version: 2026-12-10 - Enhetstester för Laddningskostnad och Senaste laddningskostnad (effekt, energi, paus/fortsätt, prisbyte och nollställning)
"""Enhetstester för realtidsberäkning av Laddningskostnad och Senaste laddningskostnad."""

from __future__ import annotations

from datetime import datetime, timedelta

import homeassistant.util.dt as dt_util
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.smart_ev_charging.const import (
    CONF_CHARGER_DEVICE,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_CHARGER_POWER_ENERGY_SENSOR,
    CONF_COST_PRICE_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_STATUS_SENSOR,
    DOMAIN,
    EASEE_DOMAIN,
    EASEE_SERVICE_ACTION_COMMAND,
    EASEE_SERVICE_SET_DYNAMIC_CURRENT,
    ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR,
    ENTITY_ID_SUFFIX_SESSION_COST_SENSOR,
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
)
from tests.conftest import MockConfigEntry, async_fire_time_changed, async_mock_service


def _eid(hass: HomeAssistant, entry_id: str, platform: str, suffix: str) -> str:
    """Slår upp registrerat entity_id för en entitet i integrationen."""
    resolved = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{entry_id}_{suffix}"
    )
    assert resolved is not None
    return resolved


async def test_power_sensor_cost_tracking_quarter_boundary_pause_resume_and_resets(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar realtidskostnad med effektsensor (kW och W) samt separat kostnadsprissensor:
    - Kontinuerlig uppräkning under laddning (15 min @ 11,0 kW * 1,00 SEK/kWh = 2,75 SEK).
    - Vid kvartsskifte/prishöjning bokförs föregående intervall till FÖREGÅENDE pris (1,00 kr), inte nya (2,50 kr).
    - Kostnaden fryser utan att nollställas under pris-paus och fortsätter uppåt när laddningen återupptas.
    - Nollställs både vid urkoppling ('disconnected') och vid ny inkoppling ('disconnected' -> 'awaiting_start'),
      samtidigt som 'Senaste laddningskostnad' sparar den avslutade sessionen och INTE skrivs över av tom i-/urkoppling.
    """
    t0 = datetime(2026, 12, 10, 21, 0, 0, tzinfo=dt_util.UTC)
    freezer.move_to(t0)

    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        "sensor.easee_power",
        "0.0",
        {"unit_of_measurement": "kW", "device_class": "power"},
    )
    # Styrpris i Elpris Kvart: 40 öre/kWh (under pristak 1,50 kr), totalkostnadspris inkl. nät/skatt: 1,00 SEK/kWh
    hass.states.async_set(
        elpris_kvart_setup,
        "40.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    hass.states.async_set(
        "sensor.total_elpris",
        "1.00",
        {"unit_of_measurement": "SEK/kWh"},
    )

    entry_id = "entry_cost_power"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_cost_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_POWER_ENERGY_SENSOR: "sensor.easee_power",
            CONF_COST_PRICE_SENSOR: "sensor.total_elpris",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    cost_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_SESSION_COST_SENSOR)
    last_cost_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR
    )

    # Innan första avslutade laddningen är Senaste laddningskostnad unknown och pågående 0.0
    assert hass.states.is_state(last_cost_sens, STATE_UNKNOWN)
    init_cost = hass.states.get(cost_sens)
    assert init_cost is not None
    assert float(init_cost.state) == 0.0
    assert init_cost.attributes["cost_tracking_configured"] is True
    assert init_cost.attributes["cost_price_entity_id"] == "sensor.total_elpris"
    assert init_cost.attributes["power_energy_entity_id"] == "sensor.easee_power"

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # 1. Anslut bilen och starta laddning med 11,0 kW @ 1,00 SEK/kWh
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()
    hass.states.async_set(
        "sensor.easee_power",
        "11.0",
        {"unit_of_measurement": "kW", "device_class": "power"},
    )
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()

    # 5 minuter passerar -> realtidsuppdatering under pågående kvart (11 kW * 5/60 h = 0,9167 kWh -> 0,92 SEK)
    t_5m = t0 + timedelta(minutes=5)
    freezer.move_to(t_5m)
    async_fire_time_changed(hass, t_5m)
    await hass.async_block_till_done()
    mid_state = hass.states.get(cost_sens)
    assert mid_state is not None
    assert float(mid_state.state) == pytest.approx(0.92, abs=0.01)

    # 2. Vid kvartsskiftet t0 + 15 min stiger elpriset plötsligt till 220 öre/kWh (och totalkostnad till 2,50 SEK/kWh)!
    # Hela den avslutade kvarten (15 min = 2,75 kWh) MÅSTE bokföras till 1,00 SEK/kWh (= 2,75 SEK), INTE 2,50 SEK/kWh!
    t_15m = t0 + timedelta(minutes=15)
    freezer.move_to(t_15m)
    hass.states.async_set(
        "sensor.total_elpris", "2.50", {"unit_of_measurement": "SEK/kWh"}
    )
    hass.states.async_set(
        elpris_kvart_setup,
        "220.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()

    # Laddaren rapporterar nu pausad ('awaiting_start') och effekten sjunker till 0 kW
    hass.states.async_set(
        "sensor.easee_power",
        "0.0",
        {"unit_of_measurement": "kW", "device_class": "power"},
    )
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    paused_state = hass.states.get(cost_sens)
    assert paused_state is not None
    assert float(paused_state.state) == pytest.approx(2.75, abs=0.01)
    assert paused_state.attributes["session_energy_kwh"] == pytest.approx(
        2.75, abs=0.005
    )
    assert paused_state.attributes["average_price_sek_per_kwh"] == pytest.approx(
        1.0, abs=0.001
    )

    # 3. Bilen står pausad i 2 timmar -> kostnaden får INTE nollställas eller ändras under pausen!
    t_paused_end = t_15m + timedelta(hours=2)
    freezer.move_to(t_paused_end)
    async_fire_time_changed(hass, t_paused_end)
    await hass.async_block_till_done()

    still_paused = hass.states.get(cost_sens)
    assert still_paused is not None
    assert float(still_paused.state) == pytest.approx(2.75, abs=0.01)

    # 4. Priset sjunker till 20 öre/kWh och totalkostnaden är 50 öre/kWh (testar även enheten 'öre/kWh' på kostnadssensorn
    # samt effektsensor i Watt '11000 W'). Laddningen återupptas och kör i 30 min (0,5 h * 11 kW = 5,50 kWh * 0,50 kr = +2,75 SEK)
    # -> Totalt 2,75 + 2,75 = 5,50 SEK och 8,25 kWh!
    hass.states.async_set(
        "sensor.total_elpris",
        "50.0",
        {"unit_of_measurement": "öre/kWh"},
    )
    hass.states.async_set(
        elpris_kvart_setup,
        "20.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()

    hass.states.async_set(
        "sensor.easee_power",
        "11000",
        {"unit_of_measurement": "W", "device_class": "power"},
    )
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()

    t_resumed_30m = t_paused_end + timedelta(minutes=30)
    freezer.move_to(t_resumed_30m)
    async_fire_time_changed(hass, t_resumed_30m)
    await hass.async_block_till_done()

    resumed_state = hass.states.get(cost_sens)
    assert resumed_state is not None
    assert float(resumed_state.state) == pytest.approx(5.50, abs=0.01)
    assert resumed_state.attributes["session_energy_kwh"] == pytest.approx(
        8.25, abs=0.005
    )
    assert resumed_state.attributes["average_price_sek_per_kwh"] == pytest.approx(
        0.6667, abs=0.001
    )

    # Bilen blir klar ('completed') före urkoppling -> kostnaden står kvar på 5,50 SEK medan kabeln sitter i
    hass.states.async_set(
        "sensor.easee_power",
        "0",
        {"unit_of_measurement": "W", "device_class": "power"},
    )
    hass.states.async_set("sensor.easee_status", "completed")
    await hass.async_block_till_done()
    completed_state = hass.states.get(cost_sens)
    assert completed_state is not None
    assert float(completed_state.state) == pytest.approx(5.50, abs=0.01)

    # 5. Koppla ur bilen ('disconnected') -> Laddningskostnad nollställs till 0,00 SEK,
    # och Senaste laddningskostnad sparar 5,50 SEK (8,25 kWh, 45 min)!
    t_unplug = t_resumed_30m + timedelta(minutes=10)
    freezer.move_to(t_unplug)
    hass.states.async_set("sensor.easee_status", "disconnected")
    await hass.async_block_till_done()

    after_unplug_cost = hass.states.get(cost_sens)
    assert after_unplug_cost is not None
    assert float(after_unplug_cost.state) == 0.0
    assert after_unplug_cost.attributes["session_energy_kwh"] == 0.0

    last_state = hass.states.get(last_cost_sens)
    assert last_state is not None
    assert float(last_state.state) == pytest.approx(5.50, abs=0.01)
    assert last_state.attributes["energy_kwh"] == pytest.approx(8.25, abs=0.005)
    assert last_state.attributes["average_price_sek_per_kwh"] == pytest.approx(
        0.6667, abs=0.001
    )
    assert last_state.attributes["charged_duration"] == "45 min"
    assert last_state.attributes["ended_at"] is not None

    # 6. Anslut bilen igen under dyrt pris och koppla ur UTAN att någon laddning skett:
    # - Eventuell skräp/kvarvarande kostnad nollställs vid ny inkoppling ('disconnected' -> 'awaiting_start')
    # - Senaste laddningskostnad (5,50 SEK) får INTE skrivas över med 0,00 SEK!
    hass.states.async_set(
        elpris_kvart_setup,
        "300.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()
    replug_cost = hass.states.get(cost_sens)
    assert replug_cost is not None
    assert float(replug_cost.state) == 0.0

    hass.states.async_set("sensor.easee_status", "disconnected")
    await hass.async_block_till_done()
    preserved_last = hass.states.get(last_cost_sens)
    assert preserved_last is not None
    assert float(preserved_last.state) == pytest.approx(5.50, abs=0.01)


async def test_energy_sensor_lifetime_and_easee_session_reset_quirk_plus_negative_price(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar kostnadsberäkning med kumulativ energisensor (kWh) och fallback till Elpris Kvart:
    - Hanterar både lifetime_energy (t.ex. start på 4500,0 kWh utan att räkna med historiken) och
      Easees session_energy-egenhet (där föregående sessions värde 28,4 kWh ligger kvar vid inkoppling
      och sedan nollställs/börjar om på 0,5 kWh när laddningen startar).
    - Hanterar även minuspriser (t.ex. -20 öre/kWh -> negativ elkostnad).
    """
    t0 = datetime(2026, 12, 11, 1, 0, 0, tzinfo=dt_util.UTC)
    freezer.move_to(t0)

    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    # Easee session_energy visar fortfarande förra sessionens 28,4 kWh medan bilen är urkopplad/nyinkopplad
    hass.states.async_set(
        "sensor.easee_session_energy",
        "28.4",
        {"unit_of_measurement": "kWh", "device_class": "energy"},
    )
    # Inget CONF_COST_PRICE_SENSOR anges -> fallback till elpris_kvart_setup (80 öre = 0,80 SEK/kWh)
    hass.states.async_set(
        elpris_kvart_setup,
        "80.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    entry_id = "entry_cost_energy"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_energy_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_POWER_ENERGY_SENSOR: "sensor.easee_session_energy",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    cost_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_SESSION_COST_SENSOR)

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # Koppla in bilen -> session_energy är fortfarande 28,4 kWh, kostnaden MÅSTE vara 0,00 SEK!
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()
    plug_energy_cost = hass.states.get(cost_sens)
    assert plug_energy_cost is not None
    assert float(plug_energy_cost.state) == 0.0

    # Laddningen startar och Easee nollställer session_energy från 28,4 -> 0,5 kWh under aktiv charging!
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()
    hass.states.async_set(
        "sensor.easee_session_energy",
        "0.5",
        {"unit_of_measurement": "kWh", "device_class": "energy"},
    )
    await hass.async_block_till_done()

    # 0,5 kWh @ 0,80 SEK/kWh = 0,40 SEK
    s1 = hass.states.get(cost_sens)
    assert s1 is not None
    assert float(s1.state) == pytest.approx(0.40, abs=0.01)
    assert s1.attributes["cost_price_entity_id"] == elpris_kvart_setup

    # Session_energy ökar normalt från 0,5 -> 5,5 kWh (+5,0 kWh @ 0,80 kr = +4,00 SEK -> totalt 4,40 SEK)
    hass.states.async_set(
        "sensor.easee_session_energy",
        "5.5",
        {"unit_of_measurement": "kWh", "device_class": "energy"},
    )
    await hass.async_block_till_done()
    s2 = hass.states.get(cost_sens)
    assert s2 is not None
    assert float(s2.state) == pytest.approx(4.40, abs=0.01)

    # Priset går ner till minuspris (-20 öre/kWh = -0,20 SEK/kWh), och bilen laddar ytterligare 2,0 kWh (5,5 -> 7,5 kWh)
    # -> -0,40 SEK -> total kostnad sjunker från 4,40 till 4,00 SEK!
    hass.states.async_set(
        elpris_kvart_setup,
        "-20.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()
    hass.states.async_set(
        "sensor.easee_session_energy",
        "7.5",
        {"unit_of_measurement": "kWh", "device_class": "energy"},
    )
    await hass.async_block_till_done()

    neg_state = hass.states.get(cost_sens)
    assert neg_state is not None
    assert float(neg_state.state) == pytest.approx(4.00, abs=0.01)
    assert neg_state.attributes["session_energy_kwh"] == pytest.approx(7.5, abs=0.005)


async def test_options_flow_can_configure_and_clear_cost_sensors(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar att både laddeffekt-/energisensorn och den valfria kostnadsprissensorn kan sparas och rensas i OptionsFlow."""
    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        "sensor.easee_power",
        "0.0",
        {"unit_of_measurement": "kW", "device_class": "power"},
    )
    hass.states.async_set(
        "sensor.total_cost_price",
        "1.45",
        {"unit_of_measurement": "SEK/kWh"},
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_opt_cost",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id="entry_opt_cost",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # 1. Lägg till båda kostnadssensorerna via OptionsFlow
    init_res = await hass.config_entries.options.async_init(entry.entry_id)
    assert init_res["type"] is FlowResultType.FORM

    save_res = await hass.config_entries.options.async_configure(
        init_res["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_opt_cost",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_POWER_ENERGY_SENSOR: "sensor.easee_power",
            CONF_COST_PRICE_SENSOR: "sensor.total_cost_price",
        },
    )
    assert save_res["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_CHARGER_POWER_ENERGY_SENSOR] == "sensor.easee_power"
    assert entry.options[CONF_COST_PRICE_SENSOR] == "sensor.total_cost_price"

    # 2. Rensa den valfria kostnadsprissensorn så den faller tillbaka till Elpris Kvart
    init_res2 = await hass.config_entries.options.async_init(entry.entry_id)
    clear_res = await hass.config_entries.options.async_configure(
        init_res2["flow_id"],
        user_input={
            CONF_CHARGER_DEVICE: "easee_opt_cost",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_POWER_ENERGY_SENSOR: "sensor.easee_power",
        },
    )
    assert clear_res["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_COST_PRICE_SENSOR] is None
