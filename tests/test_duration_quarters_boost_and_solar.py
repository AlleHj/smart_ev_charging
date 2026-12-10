# Version: 2026-12-10 - Tester för Max laddtid, paus-tålig tidräknare, Optimera billigaste kvartar, Boost och Solenergi (AC-12..AC-15)
"""Enhetstester för Max laddtid, tidräknare, kvartsoptimering med hårt pristak, Boost och Solenergi."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import homeassistant.util.dt as dt_util
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.number import (
    ATTR_VALUE,
    SERVICE_SET_VALUE,
)
from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
)
from homeassistant.components.select import (
    ATTR_OPTION,
    SERVICE_SELECT_OPTION,
)
from homeassistant.components.select import (
    DOMAIN as SELECT_DOMAIN,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.setup import async_setup_component

from custom_components.smart_ev_charging.const import (
    CONF_CHARGER_DEVICE,
    CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_HOUSE_POWER_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_STATUS_SENSOR,
    CONF_TIME_SCHEDULE_ENTITY,
    CONTROL_MODE_BOOST,
    CONTROL_MODE_MANUAL,
    CONTROL_MODE_PRICE_TIME,
    CONTROL_MODE_SOLAR_SURPLUS,
    DOMAIN,
    EASEE_DOMAIN,
    EASEE_SERVICE_ACTION_COMMAND,
    EASEE_SERVICE_SET_DYNAMIC_CURRENT,
    ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR,
    ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH,
    ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR,
    ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH,
    ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT,
    ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER,
    ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH,
    ENTITY_ID_SUFFIX_PLANNED_START_SENSOR,
    ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT,
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
    ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER,
    ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR,
)
from tests.conftest import MockConfigEntry, async_fire_time_changed, async_mock_service


def _eid(hass: HomeAssistant, entry_id: str, platform: str, suffix: str) -> str:
    """Slår upp registrerat entity_id för en entitet i integrationen."""
    resolved = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{entry_id}_{suffix}"
    )
    assert resolved is not None
    return resolved


async def test_max_charge_duration_pause_resilience_and_reset_rules(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-12 och AC-14:
    - Tidräknaren tickar ENBART i status 'charging' och behåller sin tid under pris-pauser.
    - Stoppar laddningen när Max laddtid ('2 h') nås.
    - Nollställer Laddad tid till 0 vid urkoppling ('disconnected') OCH vid ny inkoppling,
      samtidigt som listvalet Max laddtid ('2 h') STÅR KVAR på användarens val!
    - Boost åsidosätter uppnådd maxtid och återställs automatiskt till AV vid urkoppling.
    """
    t0 = datetime(2026, 12, 10, 20, 0, 0, tzinfo=dt_util.UTC)
    freezer.move_to(t0)

    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        elpris_kvart_setup,
        "40.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    entry_id = "entry_duration_test"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_dur_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    boost_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH)
    dur_sel = _eid(
        hass, entry_id, "select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT
    )
    dur_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR)
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)
    planned_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_PLANNED_START_SENSOR)

    # Välj Max laddtid = '2 h' och aktivera Smart laddning
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: dur_sel, ATTR_OPTION: "2 h"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # Steg 1: Koppla i bilen kl. 20:00 -> Easee går till awaiting_start och sedan charging
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()

    # Steg 2: Bilen laddar i 45 minuter (fram till 20:45), därefter stiger priset över taket (220 öre > 1,50 kr)
    t1 = t0 + timedelta(minutes=45)
    freezer.move_to(t1)
    action_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "220.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()

    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "pause"
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    dur_after_45 = hass.states.get(dur_sens)
    assert dur_after_45 is not None
    assert float(dur_after_45.state) == 45.0
    assert dur_after_45.attributes["formatted_duration"] == "45 min"
    assert dur_after_45.attributes["remaining_minutes"] == 75.0
    planned_paused_45 = hass.states.get(planned_sens)
    assert planned_paused_45 is not None
    assert planned_paused_45.state.startswith("Pausad")

    # Steg 3: Bilen står pausad i 2 timmar (20:45 -> 22:45) medan priset är högt -> räknaren får INTE öka eller nollställas!
    t2 = t1 + timedelta(hours=2)
    freezer.move_to(t2)
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    dur_still_45 = hass.states.get(dur_sens)
    assert dur_still_45 is not None
    assert float(dur_still_45.state) == 45.0

    # Steg 4: Kl. 22:45 sjunker elpriset till 30 öre -> laddningen återupptas från 45 min!
    action_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "30.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()

    # Steg 5: 75 minuter senare (kl. 00:00) har total aktiv laddtid nått 120 min (2 h) -> stoppa automatiskt på timern!
    t3 = t2 + timedelta(minutes=75)
    freezer.move_to(t3)
    action_calls.clear()
    async_fire_time_changed(hass, t3)
    await hass.async_block_till_done()

    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "pause"
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    reason_done = hass.states.get(reason_sens)
    assert reason_done is not None
    assert reason_done.state == "Klar: Max laddtid uppnådd (2 h)"
    dur_120 = hass.states.get(dur_sens)
    assert dur_120 is not None
    assert float(dur_120.state) == 120.0
    assert dur_120.attributes["formatted_duration"] == "2 h"
    assert dur_120.attributes["remaining_minutes"] == 0.0

    # Steg 6 (AC-14): Slå PÅ 'Ladda nu (Boost)' -> åsidosätter uppnådd maxtid och tvingar laddning!
    action_calls.clear()
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: boost_sw}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_BOOST)
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"

    # Steg 7 (AC-12 & AC-14): Koppla ur laddkabeln ('disconnected')
    # -> Laddad tid nollställs till 0.0, Boost slås automatiskt AV, MEN Max laddtid STÅR KVAR på '2 h'!
    hass.states.async_set("sensor.easee_status", "disconnected")
    await hass.async_block_till_done()

    assert hass.states.is_state(boost_sw, STATE_OFF)
    assert hass.states.is_state(dur_sel, "2 h")
    dur_reset = hass.states.get(dur_sens)
    assert dur_reset is not None
    assert float(dur_reset.state) == 0.0


async def test_optimize_cheapest_quarters_with_hard_price_cap(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-13:
    - Väljer de billigaste kvartarna från Elpris Kvart (raw_today + tomorrow_hourly_prices_ore).
    - Avvaktar under halvbilliiga kvartar (1,10 kr <= 1,50 kr) när billigare kvartar (0,15 kr) finns senare.
    - Överskrider ALDRIG Max elpris-taket även om det saknas tillräckligt många kvartar under taket.
    """
    t0 = datetime(2026, 12, 10, 22, 0, 0, tzinfo=dt_util.UTC)
    freezer.move_to(t0)

    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    # Bygg 4 kvartar ikväll (22:00-23:00 @ 110 öre) och 4 kvartar efter midnatt (00:00-01:00):
    # - 00:00-00:15 @ 15 öre
    # - 00:15-00:30 @ 20 öre
    # - 00:30-00:45 @ 190 öre (ÖVER pristaket 1,50 kr -> får ALDRIG väljas!)
    # - 00:45-01:00 @ 25 öre
    raw_today: list[dict[str, Any]] = []
    for i in range(4):
        qs = t0 + timedelta(minutes=15 * i)
        qe = qs + timedelta(minutes=15)
        raw_today.append(
            {
                "ore_per_kWh": 110.0,
                "time_start": qs.isoformat(),
                "time_end": qe.isoformat(),
            }
        )

    midnight = datetime(2026, 12, 11, 0, 0, 0, tzinfo=dt_util.UTC)
    tomorrow_prices_ore = [
        {
            "ore_per_kWh": 15.0,
            "time_start": midnight.isoformat(),
            "time_end": (midnight + timedelta(minutes=15)).isoformat(),
        },
        {
            "ore_per_kWh": 20.0,
            "time_start": (midnight + timedelta(minutes=15)).isoformat(),
            "time_end": (midnight + timedelta(minutes=30)).isoformat(),
        },
        {
            "ore_per_kWh": 190.0,
            "time_start": (midnight + timedelta(minutes=30)).isoformat(),
            "time_end": (midnight + timedelta(minutes=45)).isoformat(),
        },
        {
            "ore_per_kWh": 25.0,
            "time_start": (midnight + timedelta(minutes=45)).isoformat(),
            "time_end": (midnight + timedelta(minutes=60)).isoformat(),
        },
    ]

    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        elpris_kvart_setup,
        "110.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
            "tomorrow_hourly_prices_ore": tomorrow_prices_ore,
        },
    )

    entry_id = "entry_quarters_opt"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_q_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    opt_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH)
    dur_sel = _eid(
        hass, entry_id, "select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT
    )
    max_price_num = _eid(hass, entry_id, "number", ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER)
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)
    planned_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_PLANNED_START_SENSOR)

    # Sätt Max laddtid = '1 h' (4 kvartar), Max elpris = 1.50 kr, Smart laddning = PÅ, Optimera kvartar = PÅ.
    # De 4 billigaste kvartarna <= 1.50 kr är: 00:00 (0,15), 00:15 (0,20), 00:45 (0,25) samt 22:00 (1,10 - tidigast bland 1,10-kvartarna)!
    # Så vi väljer först Max elpris = 1.50 kr och testar kl. 22:15 (andra 1,10-kvarten, som INTE är bland de 4 billigaste!).
    freezer.move_to(t0 + timedelta(minutes=15))

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: dur_sel, ATTR_OPTION: "1 h"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: opt_sw}, blocking=True
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # Kl. 22:15 är återstående 1,10-kvartar [22:15, 22:30, 22:45] och nattkvartarna [00:00@0,15, 00:15@0,20, 00:45@0,25].
    # För 4 kvartar väljs alltså 00:00, 00:15, 00:45 OCH 22:15! Låt oss ladda 22:15-22:30 (15 min) och verifiera att den kl. 22:30 VÄNTAR på 00:00!
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()

    # Gå till kl. 22:30: nu har 15 min laddats (3 kvartar återstår = exakt 00:00, 00:15 och 00:45!).
    # Därför ska 22:30 (@ 1,10 kr) PAUSAS och vänta på 00:00 (@ 0,15 kr)!
    freezer.move_to(t0 + timedelta(minutes=30))
    action_calls.clear()
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "pause"
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    wait_state = hass.states.get(reason_sens)
    assert wait_state is not None
    assert "Pausad: Väntar in" in wait_state.state
    assert "för fortsatt laddning" in wait_state.state
    assert "0,15 kr/kWh" in wait_state.state
    assert wait_state.attributes["cheapest_quarters_active"] is True
    assert wait_state.attributes["is_paused_mid_session"] is True
    assert wait_state.attributes["will_start_or_resume"] is True
    assert wait_state.attributes["selected_quarters_count"] == 3
    assert len(wait_state.attributes["selected_quarters"]) == 2
    assert (
        "2 kvartar, 0,15–0,20 kr/kWh" in wait_state.attributes["selected_quarters"][0]
    )
    assert "(0,25 kr/kWh)" in wait_state.attributes["selected_quarters"][1]

    planned_wait = hass.states.get(planned_sens)
    assert planned_wait is not None
    assert "Pausad – väntar in" in planned_wait.state
    assert "för fortsatt laddning (0,15 kr/kWh)" in planned_wait.state
    assert planned_wait.attributes["is_paused_mid_session"] is True
    assert planned_wait.attributes["will_start_or_resume"] is True
    assert wait_state.attributes["selected_quarters_count"] == 3
    assert len(wait_state.attributes["selected_quarters"]) == 2
    assert (
        "2 kvartar, 0,15–0,20 kr/kWh" in wait_state.attributes["selected_quarters"][0]
    )
    assert "(0,25 kr/kWh)" in wait_state.attributes["selected_quarters"][1]

    # Gå till kl. 00:00 (@ 15 öre) -> startar laddning!
    freezer.move_to(midnight)
    action_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "15.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": tomorrow_prices_ore,
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"

    # Gå till kl. 00:30 (@ 190 öre = 1,90 kr > 1,50 kr pristak) -> MÅSTE blockeras av det hårda pristaket!
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()
    freezer.move_to(midnight + timedelta(minutes=30))
    action_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "190.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": tomorrow_prices_ore,
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "pause"
    cap_state = hass.states.get(reason_sens)
    assert cap_state is not None
    assert "1,90 > 1,50 kr/kWh" in cap_state.state

    # Sänk pristaket till 0,10 kr -> även 00:45 (@ 0,25 kr) måste nu nekas av pristaket!
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: max_price_num, ATTR_VALUE: 0.10},
        blocking=True,
    )
    freezer.move_to(midnight + timedelta(minutes=45))
    action_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "25.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": tomorrow_prices_ore,
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert len(action_calls) == 0


async def test_optimize_cheapest_quarters_respects_schedule_and_logs_selection(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifierar att Optimera billigaste kvartar:
    - ALDRIG väljer eller laddar kvartar utanför godkänt tidsschema (schedule.*), även om de är billigast.
    - Loggar utvalda kvartar tydligt på svenska på INFO-nivå (utan dubblettspam vid oförändrad plan).
    - Exponerar utvalda kvartar i attributen selected_quarters och selected_quarters_count.
    """
    caplog.set_level(logging.INFO, logger=f"custom_components.{DOMAIN}")
    await hass.config.async_set_time_zone("Europe/Stockholm")
    stockholm_tz = ZoneInfo("Europe/Stockholm")

    # Torsdag 2026-12-10 kl. 19:00 lokal svensk tid (utanför nattschemat 22:00-06:00)
    t_evening = datetime(2026, 12, 10, 19, 0, 0, tzinfo=stockholm_tz)
    freezer.move_to(t_evening)

    # Sätt upp en riktig Home Assistant schedule-entitet som ENBART tillåter nattladdning:
    # Torsdag 22:00-24:00 samt Fredag 00:00-02:00 + 02:00-06:00 (testar även hopslagning + 24:00:00)
    assert await async_setup_component(
        hass,
        "schedule",
        {
            "schedule": {
                "nattladdning": {
                    "name": "Nattladdning",
                    "thursday": [{"from": "22:00:00", "to": "24:00:00"}],
                    "friday": [
                        {"from": "00:00:00", "to": "02:00:00"},
                        {"from": "02:00:00", "to": "06:00:00"},
                    ],
                    "saturday": [{"from": "00:00:00", "to": "06:00:00"}],
                }
            }
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state("schedule.nattladdning", STATE_OFF)

    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    # Prisbild:
    # - Torsdag 19:00-20:00 (UTANFÖR schema): 2,0 öre/kWh -> superbilligt men FÖRBJUDEN tid!
    # - Torsdag 22:00-23:00 (INOM schema): 80,0 öre/kWh -> godkänd men dyrare än kl. 02:00
    # - Fredag 02:00-03:00 (INOM schema): 30, 35, 40, 45 öre/kWh -> godkänd och billigast inom schema!
    # - Fredag 13:00-14:00 (UTANFÖR schema): 1,0 öre/kWh -> billigast på dygnet men FÖRBJUDEN tid!
    raw_today: list[dict[str, Any]] = []
    for i in range(4):
        qs = t_evening + timedelta(minutes=15 * i)
        raw_today.append(
            {
                "ore_per_kWh": 2.0,
                "time_start": qs.isoformat(),
                "time_end": (qs + timedelta(minutes=15)).isoformat(),
            }
        )
    t_22 = datetime(2026, 12, 10, 22, 0, 0, tzinfo=stockholm_tz)
    for i in range(4):
        qs = t_22 + timedelta(minutes=15 * i)
        raw_today.append(
            {
                "ore_per_kWh": 80.0,
                "time_start": qs.isoformat(),
                "time_end": (qs + timedelta(minutes=15)).isoformat(),
            }
        )

    t_02 = datetime(2026, 12, 11, 2, 0, 0, tzinfo=stockholm_tz)
    t_13 = datetime(2026, 12, 11, 13, 0, 0, tzinfo=stockholm_tz)
    tomorrow_prices_ore: list[dict[str, Any]] = []
    for i, ore in enumerate((30.0, 35.0, 40.0, 45.0)):
        qs = t_02 + timedelta(minutes=15 * i)
        tomorrow_prices_ore.append(
            {
                "ore_per_kWh": ore,
                "time_start": qs.isoformat(),
                "time_end": (qs + timedelta(minutes=15)).isoformat(),
            }
        )
    for i in range(4):
        qs = t_13 + timedelta(minutes=15 * i)
        tomorrow_prices_ore.append(
            {
                "ore_per_kWh": 1.0,
                "time_start": qs.isoformat(),
                "time_end": (qs + timedelta(minutes=15)).isoformat(),
            }
        )

    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        elpris_kvart_setup,
        "2.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
            "tomorrow_hourly_prices_ore": tomorrow_prices_ore,
        },
    )

    entry_id = "entry_quarters_schedule_test"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_sched_q_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_TIME_SCHEDULE_ENTITY: "schedule.nattladdning",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    opt_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH)
    dur_sel = _eid(
        hass, entry_id, "select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT
    )
    max_price_num = _eid(hass, entry_id, "number", ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER)
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)
    planned_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_PLANNED_START_SENSOR)

    caplog.clear()
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: dur_sel, ATTR_OPTION: "1 h"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: opt_sw}, blocking=True
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # 1. Kl. 19:00 (utanför schemat, trots att priset är 2 öre): får ALDRIG ladda!
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert all(c.data.get("action_command") != "resume" for c in action_calls)

    # Sammanhängande kvartar (02:00-03:00 = 4 st i följd) slås ihop till ETT start-slutintervall!
    expected_merged_block = (
        "2026-12-11 02:00-03:00 (4 kvartar, 0,30–0,45 kr/kWh, snitt 0,38 kr/kWh)"
    )
    evening_reason = hass.states.get(reason_sens)
    assert evening_reason is not None
    assert (
        evening_reason.state
        == "Väntar: Utanför tidsschema – beräknad start imorgon kl. 02:00 (0,30 kr/kWh)"
    )
    assert evening_reason.attributes["selected_quarters_count"] == 4
    assert evening_reason.attributes["selected_quarters"] == [expected_merged_block]
    evening_planned = hass.states.get(planned_sens)
    assert evening_planned is not None
    assert evening_planned.state == "Beräknad start: Imorgon kl. 02:00 (0,30 kr/kWh)"
    assert evening_planned.attributes["will_start_or_resume"] is True
    assert evening_planned.attributes["is_paused_mid_session"] is False

    # 2. Verifiera att det hopslagna tidsblocket loggats i Home Assistant-loggen på INFO-nivå,
    #    och att en oförändrad refresh INTE skriver dubblettrader i loggen!
    matching_logs = [
        rec.message
        for rec in caplog.records
        if "Optimering billigaste kvartar: Valde 4 kvartar" in rec.message
    ]
    assert len(matching_logs) == 1
    assert "inom godkänt tidsschema och pristak 1,50 kr/kWh" in matching_logs[0]
    assert expected_merged_block in matching_logs[0]
    assert "02:15-02:30" not in matching_logs[0]
    assert "13:00" not in matching_logs[0]
    assert "19:00" not in matching_logs[0]

    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    matching_logs_after = [
        rec.message
        for rec in caplog.records
        if "Optimering billigaste kvartar: Valde 4 kvartar" in rec.message
    ]
    assert len(matching_logs_after) == 1

    # 3. Gå till kl. 22:00 (nu är tidsschemat PÅ, pris 80 öre): ska vänta på 02:00 @ 0,30 kr!
    freezer.move_to(t_22)
    async_fire_time_changed(hass, dt_util.as_utc(t_22))
    hass.states.async_set(
        elpris_kvart_setup,
        "80.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
            "tomorrow_hourly_prices_ore": tomorrow_prices_ore,
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state("schedule.nattladdning", STATE_ON)
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    night_wait_reason = hass.states.get(reason_sens)
    assert night_wait_reason is not None
    assert (
        night_wait_reason.state
        == "Väntar på billigare kvart – beräknad start imorgon kl. 02:00 (0,30 kr/kWh)"
    )

    # 4. Gå till fredag kl. 02:00 (godkänd tid i schemat OCH utvald billigaste kvart @ 30 öre) -> LADDAR!
    action_calls.clear()
    freezer.move_to(t_02)
    async_fire_time_changed(hass, dt_util.as_utc(t_02))
    hass.states.async_set(
        elpris_kvart_setup,
        "30.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": tomorrow_prices_ore,
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state("schedule.nattladdning", STATE_ON)
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"

    # 5. Ladda bara 15 minuter (02:00 -> 02:15) så att 45 min återstår, gå till 06:00 (schemat slutar -> pausar)
    #    och vidare till kl. 13:00 där priset är 1,0 öre/kWh (UTANFÖR tidsschemat!) -> får ALDRIG ladda!
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()
    t_0215 = t_02 + timedelta(minutes=15)
    freezer.move_to(t_0215)
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    action_calls.clear()
    freezer.move_to(t_13)
    async_fire_time_changed(hass, dt_util.as_utc(t_13))
    hass.states.async_set(
        elpris_kvart_setup,
        "1.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": tomorrow_prices_ore,
            "tomorrow_hourly_prices_ore": [
                {
                    "ore_per_kWh": 40.0,
                    "time_start": (t_02 + timedelta(days=1)).isoformat(),
                    "time_end": (t_02 + timedelta(days=1, minutes=15)).isoformat(),
                }
            ],
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state("schedule.nattladdning", STATE_OFF)
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert all(c.data.get("action_command") != "resume" for c in action_calls)

    # 6. Om pristaket sänks till 0,10 kr så att inga godkända kvartar alls finns kvar loggas detta tydligt
    #    (lägg till fredag/lördag i ett nattblock så att framtida godkänd tid finns men ligger på 0,40 kr > 0,10 kr)
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: max_price_num, ATTR_VALUE: 0.10},
        blocking=True,
    )
    await hass.async_block_till_done()
    empty_reason = hass.states.get(reason_sens)
    assert empty_reason is not None
    assert "återupptas ej i publicerade priser" in empty_reason.state
    assert empty_reason.attributes["selected_quarters"] == []
    assert empty_reason.attributes["selected_quarters_count"] == 0
    assert empty_reason.attributes["will_start_or_resume"] is False
    assert empty_reason.attributes["is_paused_mid_session"] is True
    empty_planned = hass.states.get(planned_sens)
    assert empty_planned is not None
    assert empty_planned.state == "Pausad – återupptas ej (inget godkänt pris/tid)"
    assert any(
        "Inga godkända kvartar hittades inom tidsschema och pristak" in rec.message
        for rec in caplog.records
    )

    # Städa upp schedule-entitetens interna timer före test-teardown
    await hass.data[DATA_INSTANCES]["schedule"].async_remove_entity(
        "schedule.nattladdning"
    )
    await hass.async_block_till_done()


async def test_planned_start_and_resume_without_quarter_optimization(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar Planerad laddstart och Laddningsbeslut UTAN kvartsoptimering:
    1. Urkopplad bil -> 'Ingen bil ansluten'.
    2. Nyansluten bil under högt pris -> visar exakt när laddningen beräknas starta.
    3. Aktiv laddning -> 'Laddar nu'.
    4. Priset blir tillfälligt för dyrt mitt i laddningen -> pausar och visar när den förväntas fortsätta.
    5. Inget kommande pris accepteras efter paus -> visar tydligt att den INTE kommer återupptas.
    6. Ny inkoppling när inget kommande pris accepteras -> visar tydligt att den INTE kommer starta.
    """
    await hass.config.async_set_time_zone("Europe/Stockholm")
    stockholm_tz = ZoneInfo("Europe/Stockholm")
    t_1800 = datetime(2026, 12, 10, 18, 0, 0, tzinfo=stockholm_tz)
    freezer.move_to(t_1800)

    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    # Prisprofil utan kvartsoptimering (Max elpris = 1,50 kr):
    # - 18:00-20:00: 240 öre (2,40 kr > 1,50 kr -> för dyrt)
    # - 20:00-20:15: 90 öre  (0,90 kr <= 1,50 kr -> första godkända starttid!)
    # - 20:15-20:30: 220 öre (2,20 kr > 1,50 kr -> tillfällig pristopp som pausar laddningen)
    # - 20:30-20:45: 80 öre  (0,80 kr <= 1,50 kr -> förväntad återupptagning!)
    t_2000 = datetime(2026, 12, 10, 20, 0, 0, tzinfo=stockholm_tz)
    t_2015 = datetime(2026, 12, 10, 20, 15, 0, tzinfo=stockholm_tz)
    t_2030 = datetime(2026, 12, 10, 20, 30, 0, tzinfo=stockholm_tz)

    raw_today: list[dict[str, Any]] = []
    for i in range(8):
        qs = t_1800 + timedelta(minutes=15 * i)
        raw_today.append(
            {
                "ore_per_kWh": 240.0,
                "time_start": qs.isoformat(),
                "time_end": (qs + timedelta(minutes=15)).isoformat(),
            }
        )
    raw_today.extend(
        [
            {
                "ore_per_kWh": 90.0,
                "time_start": t_2000.isoformat(),
                "time_end": t_2015.isoformat(),
            },
            {
                "ore_per_kWh": 220.0,
                "time_start": t_2015.isoformat(),
                "time_end": t_2030.isoformat(),
            },
            {
                "ore_per_kWh": 80.0,
                "time_start": t_2030.isoformat(),
                "time_end": (t_2030 + timedelta(minutes=15)).isoformat(),
            },
        ]
    )

    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        elpris_kvart_setup,
        "240.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
        },
    )

    entry_id = "entry_no_opt_forecast"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_no_opt_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    max_price_num = _eid(hass, entry_id, "number", ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER)
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)
    planned_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_PLANNED_START_SENSOR)

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # 1. Frånkopplad bil
    assert hass.states.is_state(planned_sens, "Ingen bil ansluten")

    # 2. Anslut bilen kl. 18:00 (utan kvartsoptimering!) -> beräknad start idag kl. 20:00 (0,90 kr/kWh)
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    p_1800 = hass.states.get(planned_sens)
    r_1800 = hass.states.get(reason_sens)
    assert p_1800 is not None and r_1800 is not None
    assert p_1800.state == "Beräknad start: Idag kl. 20:00 (0,90 kr/kWh)"
    assert p_1800.attributes["will_start_or_resume"] is True
    assert p_1800.attributes["is_paused_mid_session"] is False
    assert p_1800.attributes["planned_start_price_sek"] == 0.9
    assert (
        r_1800.state
        == "Väntar: Elpris för högt (2,40 > 1,50 kr/kWh) – beräknad start idag kl. 20:00 (0,90 kr/kWh)"
    )

    # 3. Kl. 20:00 sjunker priset till 90 öre -> laddningen startar och övergår till 'Laddar nu'
    freezer.move_to(t_2000)
    hass.states.async_set(
        elpris_kvart_setup,
        "90.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(planned_sens, "Startar laddning nu")
    hass.states.async_set("sensor.easee_status", "charging")
    await hass.async_block_till_done()
    assert hass.states.is_state(planned_sens, "Laddar nu")

    # 4. Kl. 20:15 sticker priset tillfälligt upp till 220 öre (efter 15 min laddning)
    #    -> pausar och visar att den förväntas fortsätta idag kl. 20:30 (0,80 kr/kWh)!
    freezer.move_to(t_2015)
    hass.states.async_set(
        elpris_kvart_setup,
        "220.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
        },
    )
    await hass.async_block_till_done()
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    p_2015 = hass.states.get(planned_sens)
    r_2015 = hass.states.get(reason_sens)
    assert p_2015 is not None and r_2015 is not None
    assert p_2015.state == "Pausad – förväntas fortsätta idag kl. 20:30 (0,80 kr/kWh)"
    assert p_2015.attributes["will_start_or_resume"] is True
    assert p_2015.attributes["is_paused_mid_session"] is True
    assert (
        r_2015.state
        == "Pausad: Elpris för högt (2,20 > 1,50 kr/kWh) – förväntas fortsätta idag kl. 20:30 (0,80 kr/kWh)"
    )

    # 5. Sänk Max elpris till 0,50 kr så att inga kommande kvartar accepteras alls -> återupptas EJ!
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: max_price_num, ATTR_VALUE: 0.50},
        blocking=True,
    )
    await hass.async_block_till_done()

    p_no_resume = hass.states.get(planned_sens)
    r_no_resume = hass.states.get(reason_sens)
    assert p_no_resume is not None and r_no_resume is not None
    assert p_no_resume.state == "Pausad – återupptas ej (inget godkänt pris/tid)"
    assert p_no_resume.attributes["will_start_or_resume"] is False
    assert p_no_resume.attributes["is_paused_mid_session"] is True
    assert (
        r_no_resume.state
        == "Pausad: Elpris för högt (2,20 > 0,50 kr/kWh) – återupptas ej i publicerade priser"
    )

    # 6. Koppla ur och koppla in på nytt (0 min laddad tid, inget kommande pris <= 0,50 kr) -> startar EJ!
    hass.states.async_set("sensor.easee_status", "disconnected")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()

    p_no_start = hass.states.get(planned_sens)
    r_no_start = hass.states.get(reason_sens)
    assert p_no_start is not None and r_no_start is not None
    assert p_no_start.state == "Startar ej – inget godkänt pris/tid i prognos"
    assert p_no_start.attributes["will_start_or_resume"] is False
    assert p_no_start.attributes["is_paused_mid_session"] is False
    assert (
        r_no_start.state
        == "Väntar: Elpris för högt (2,20 > 0,50 kr/kWh) – startar ej i publicerade priser"
    )


async def test_surcharge_sibling_tomorrow_mid_quarter_guard_and_signalr_grace(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar de 4 produktionsspärrarna:
    1. 'Spotpris + påslag inkl. moms' (_total_vat) läser morgondagens priser från syskonsensorn
       (_spot_vat) + surcharge_applied_ore i Elpris Kvart!
    2. Om 'Optimera billigaste kvartar' är PÅ men 'Max laddtid' står på 'Ingen begränsning'
       startar den ALDRIG ooptimerad laddning i tysthet utan visar tydlig uppmaning.
    3. Vid inkoppling sent i en kvart (22:12 -> bara 3 min kvar) räknas kvarten som 3 min
       (inte 15 min), och kvartsskiftestimern (+0,25 s) pausar exakt på kvartsgränsen även
       när två på varandra följande kvartar har EXAKT samma elpris!
    4. SignalR-ekoskydd förhindrar dubblett-API-anrop mot Easee under 1-5 s fördröjning,
       men reagerar på 0,0 s vid extern ändring i Easee-appen efter bekräftelse!
    """
    await hass.config.async_set_time_zone("Europe/Stockholm")
    stockholm_tz = ZoneInfo("Europe/Stockholm")
    t_2212 = datetime(2026, 12, 10, 22, 12, 0, tzinfo=stockholm_tz)
    freezer.move_to(t_2212)

    # Skapa en realistisk Elpris Kvart-instans med BÅDE _ore_total_vat och _ore_spot_vat
    ek_entry = MockConfigEntry(
        domain="elpris_kvart",
        data={"price_area": "SE4", "surcharge_ore": 10.0},
        entry_id="ek_surcharge_entry",
    )
    ek_entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    total_reg = ent_reg.async_get_or_create(
        "sensor",
        "elpris_kvart",
        "ek_surcharge_entry_elpris_kvart_se4_ore_total_vat",
        suggested_object_id="elpris_kvart_se4_total_vat",
        config_entry=ek_entry,
    )
    spot_reg = ent_reg.async_get_or_create(
        "sensor",
        "elpris_kvart",
        "ek_surcharge_entry_elpris_kvart_se4_ore_spot_vat",
        suggested_object_id="elpris_kvart_se4_spot_vat",
        config_entry=ek_entry,
    )

    t_2200 = datetime(2026, 12, 10, 22, 0, 0, tzinfo=stockholm_tz)
    t_2215 = datetime(2026, 12, 10, 22, 15, 0, tzinfo=stockholm_tz)
    t_2230 = datetime(2026, 12, 10, 22, 30, 0, tzinfo=stockholm_tz)
    t_0200 = datetime(2026, 12, 11, 2, 0, 0, tzinfo=stockholm_tz)

    # Påslag inkl. moms = 10 * 1.25 = 12.5 öre (0.125 kr).
    # Ikväll (raw_today på _total_vat):
    # - 22:00-22:15 (3 min kvar!): 60.0 öre totalt (0,60 kr)
    # - 22:15-22:30: EXAKT SAMMA PRIS 60.0 öre totalt (0,60 kr)!
    # Imorgon (tomorrow_hourly_prices_ore på _spot_vat, UTAN påslag = 17.5 öre -> +12.5 = 30.0 öre totalt!):
    # - 02:00-02:45: 3 kvartar (45 min) @ 17.5 öre spot_vat -> 30.0 öre (0,30 kr) totalt!
    # Eftersom Max laddtid = 1 h (60 min) och 02:00-02:45 bara ger 45 min + 22:12-22:15 bara ger 3 min (48 min < 60 min!),
    # MÅSTE kapacitetsalgoritmen välja BÅDE 02:00-02:45 (3 st), 22:00-22:15 (3 min) OCH 22:15-22:30 (15 min) = 5 kvartar!
    # Men om vi istället har 4 kvartar kl. 02:00-03:00 (60 min @ 0,30 kr), räcker de 4 kvartarna (60 min >= 60 min),
    # så om 02:00-02:45 har 3 kvartar @ 0,30 kr (45 min), 22:00-22:15 @ 0,60 kr (3 min) och 03:00-03:15 @ 0,50 kr (15 min):
    # Då väljs 02:00-02:45 (45 min @ 0,30) + 03:00-03:15 (15 min @ 0,50) = 60 min -> 22:12-22:15 laddas INTE!
    # Och om 03:00-03:15 istället kostar 0,70 kr: då väljs 02:00-02:45 (45 min @ 0,30) + 22:00-22:15 (3 min @ 0,60)
    # + 22:15-22:30 (15 min @ 0,60) = 63 min >= 60 min (5 kvartar!), medan gamla 4-kvartarsregeln hade stannat vid 48 min!
    raw_today_total = [
        {
            "ore_per_kWh": 60.0,
            "time_start": t_2200.isoformat(),
            "time_end": t_2215.isoformat(),
        },
        {
            "ore_per_kWh": 60.0,
            "time_start": t_2215.isoformat(),
            "time_end": t_2230.isoformat(),
        },
    ]
    tomorrow_spot_vat = [
        {
            "ore_per_kWh": 17.5,
            "time_start": (t_0200 + timedelta(minutes=15 * i)).isoformat(),
            "time_end": (t_0200 + timedelta(minutes=15 * (i + 1))).isoformat(),
        }
        for i in range(3)
    ]

    # Notera: _total_vat har ENBART raw_today + surcharge_applied_ore (precis som riktiga Elpris Kvart!),
    # medan _spot_vat har tomorrow_hourly_prices_ore!
    hass.states.async_set(
        total_reg.entity_id,
        "60.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "surcharge_applied_ore": 12.5,
            "raw_today": raw_today_total,
        },
    )
    hass.states.async_set(
        spot_reg.entity_id,
        "47.5",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": [],
            "tomorrow_hourly_prices_ore": tomorrow_spot_vat,
        },
    )

    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    limit_calls = async_mock_service(
        hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT
    )
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set("sensor.easee_dyn", "0")
    hass.states.async_set("sensor.house_meter_w", "1200", {"unit_of_measurement": "W"})

    entry_id = "entry_four_guards"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_guard_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: total_reg.entity_id,
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: "sensor.easee_dyn",
            CONF_HOUSE_POWER_SENSOR: "sensor.house_meter_w",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    opt_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH)
    dur_sel = _eid(
        hass, entry_id, "select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT
    )
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)
    planned_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_PLANNED_START_SENSOR)

    # Spärr 2: Slå PÅ 'Optimera billigaste kvartar' och 'Smart laddning' MEDAN Max laddtid = 'Ingen begränsning'!
    # Den får INTE börja ladda ooptimerat utan ska visa tydlig varning!
    action_calls.clear()
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: opt_sw}, blocking=True
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert all(c.data.get("action_command") != "resume" for c in action_calls)
    assert hass.states.is_state(
        reason_sens,
        "Väntar: Välj Max laddtid (1–8 h) för Optimera billigaste kvartar",
    )
    assert hass.states.is_state(
        planned_sens, "Välj Max laddtid (1–8 h) för kvartsoptimering"
    )

    # Spärr 1 & 3: Välj nu Max laddtid = '1 h' kl. 22:12 ->
    # Läser morgondagens 3 kvartar från _spot_vat + 12,5 öre påslag (= 0,30 kr/kWh, 45 min)
    # OCH ser att 22:12-22:15 bara rymmer 3 min, så den väljer totalt 5 kvartar (22:00-22:30 + 02:00-02:45 = 63 min)!
    action_calls.clear()
    limit_calls.clear()
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: dur_sel, ATTR_OPTION: "1 h"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)
    r_2212 = hass.states.get(reason_sens)
    assert r_2212 is not None
    assert r_2212.attributes["selected_quarters_count"] == 5
    assert r_2212.attributes["selected_quarters"] == [
        "2026-12-10 22:00-22:30 (2 kvartar, 0,60 kr/kWh)",
        "2026-12-11 02:00-02:45 (3 kvartar, 0,30 kr/kWh)",
    ]
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"
    assert len(limit_calls) == 1

    # Spärr 4: SignalR-ekoskydd – 2 sekunder senare tickar husmätaren INNAN Easee SignalR hunnit
    # uppdatera sensor.easee_dyn från '0' till '16' -> får skicka 0 extra API-anrop!
    action_calls.clear()
    limit_calls.clear()
    freezer.move_to(t_2212 + timedelta(seconds=2))
    hass.states.async_set("sensor.house_meter_w", "1350", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert len(action_calls) == 0
    assert len(limit_calls) == 0

    # När SignalR väl bekräftat '16' A och någon därefter externt nollställer till '0' A i Easee-appen
    # skickas däremot 'resume' OMEDELBART (0,0 s)!
    hass.states.async_set("sensor.easee_dyn", "16")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.easee_dyn", "0")
    await hass.async_block_till_done()
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"

    # Spärr 3b: Verifiera kvartsskiftestimern (+0,25 s) när 22:30 nås och priset på sensorn
    # är OFÖRÄNDRAT '60.0' (så ingen state_changed triggas av Elpris Kvart!) -> timern pausar kl. 22:30:00.250!
    hass.states.async_set("sensor.easee_status", "charging")
    hass.states.async_set("sensor.easee_dyn", "16")
    raw_today_with_2230 = [
        *raw_today_total,
        {
            "ore_per_kWh": 60.0,
            "time_start": t_2230.isoformat(),
            "time_end": (t_2230 + timedelta(minutes=15)).isoformat(),
        },
    ]
    hass.states.async_set(
        total_reg.entity_id,
        "60.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "surcharge_applied_ore": 12.5,
            "raw_today": raw_today_with_2230,
        },
    )
    await hass.async_block_till_done()

    # Vid 22:15:00.250 fortsätter laddningen i kvart 2 (22:15-22:30), och schemalägger nästa timer till 22:30:00.250
    t_2215_tick = t_2215 + timedelta(milliseconds=250)
    freezer.move_to(t_2215_tick)
    async_fire_time_changed(hass, dt_util.as_utc(t_2215_tick))
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)

    # Vid 22:30:00.250 (UTAN någon ändring på prissensorn!) löser kvartsskiftestimern ut
    # och pausar laddningen för att vänta in 02:00 @ 0,30 kr/kWh!
    action_calls.clear()
    t_2230_tick = t_2230 + timedelta(milliseconds=250)
    freezer.move_to(t_2230_tick)
    async_fire_time_changed(hass, dt_util.as_utc(t_2230_tick))
    await hass.async_block_till_done()

    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "pause"


async def test_overnight_charging_never_defers_to_tomorrow_evening_and_respects_ready_by(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar användarens nattscenario (inkoppling 2026-12-10 kl. 20:00):
    - Om 2026-12-11 kl. 21:00 har extremt billiga kvartar (3 öre/kWh) får optimeringen
      ALDRIG skjuta upp nattens laddning till nästa kväll, varken utan schema (tack vare
      'Färdig senast' = 07:00) eller med nattschema (tack vare stopp vid schemafönstrets slut 06:00,
      även om 'Färdig senast' ställs på 'Ingen sluttid')!
    """
    await hass.config.async_set_time_zone("Europe/Stockholm")
    stockholm_tz = ZoneInfo("Europe/Stockholm")
    t_2000 = datetime(2026, 12, 10, 20, 0, 0, tzinfo=stockholm_tz)
    freezer.move_to(t_2000)

    assert await async_setup_component(
        hass,
        "schedule",
        {
            "schedule": {
                "nattfonster": {
                    "name": "Nattfönster",
                    "thursday": [{"from": "21:00:00", "to": "24:00:00"}],
                    "friday": [
                        {"from": "00:00:00", "to": "06:00:00"},
                        {"from": "21:00:00", "to": "24:00:00"},
                    ],
                }
            }
        },
    )
    await hass.async_block_till_done()

    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    # Priser:
    # - Ikväll 20:00-22:00: 90 öre
    # - Inatt 02:00-03:00 (före 06:00 & 07:00): 45 öre -> RÄTT val för natten!
    # - Imorgon bitti 07:00-08:00 (efter 07:00, före 08:00): 20 öre
    # - Imorgon kväll 21:00-22:00 (2026-12-11 21:00): 3 öre -> FÄLLA nästa kväll!
    raw_today = [
        {
            "ore_per_kWh": 90.0,
            "time_start": (t_2000 + timedelta(minutes=15 * i)).isoformat(),
            "time_end": (t_2000 + timedelta(minutes=15 * (i + 1))).isoformat(),
        }
        for i in range(8)
    ]
    t_0200 = datetime(2026, 12, 11, 2, 0, 0, tzinfo=stockholm_tz)
    t_0700 = datetime(2026, 12, 11, 7, 0, 0, tzinfo=stockholm_tz)
    t_2100_next = datetime(2026, 12, 11, 21, 0, 0, tzinfo=stockholm_tz)

    tomorrow_ore: list[dict[str, Any]] = []
    for base_dt, ore in ((t_0200, 45.0), (t_0700, 20.0), (t_2100_next, 3.0)):
        for i in range(4):
            qs = base_dt + timedelta(minutes=15 * i)
            tomorrow_ore.append(
                {
                    "ore_per_kWh": ore,
                    "time_start": qs.isoformat(),
                    "time_end": (qs + timedelta(minutes=15)).isoformat(),
                }
            )

    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        elpris_kvart_setup,
        "90.0",
        {
            "unit_of_measurement": "öre/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
            "tomorrow_hourly_prices_ore": tomorrow_ore,
        },
    )

    # Fall A: UTAN tidsschema – standard 'Färdig senast' = '07:00' skyddar mot 21:00 nästa kväll!
    entry_id = "entry_ready_by_test"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_ready_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    opt_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH)
    dur_sel = _eid(
        hass, entry_id, "select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT
    )
    ready_sel = _eid(hass, entry_id, "select", ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT)
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)
    planned_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_PLANNED_START_SENSOR)

    # Kontrollera att Färdig senast har '07:00' som standardval
    assert hass.states.is_state(ready_sel, "07:00")

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: dur_sel, ATTR_OPTION: "1 h"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: opt_sw}, blocking=True
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    r_0700 = hass.states.get(reason_sens)
    p_0700 = hass.states.get(planned_sens)
    assert r_0700 is not None and p_0700 is not None
    assert r_0700.attributes["ready_by_option"] == "07:00"
    assert r_0700.attributes["optimization_deadline"] == "2026-12-11T07:00:00+01:00"
    assert r_0700.attributes["selected_quarters"] == [
        "2026-12-11 02:00-03:00 (4 kvartar, 0,45 kr/kWh)"
    ]
    assert p_0700.state == "Beräknad start: Imorgon kl. 02:00 (0,45 kr/kWh)"

    # Fall B: Ändra 'Färdig senast' till '08:00' -> tillåter 07:00-08:00 (0,20 kr), men ALDRIG 21:00 nästa kväll!
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ready_sel, ATTR_OPTION: "08:00"},
        blocking=True,
    )
    await hass.async_block_till_done()

    r_0800 = hass.states.get(reason_sens)
    assert r_0800 is not None
    assert r_0800.attributes["optimization_deadline"] == "2026-12-11T08:00:00+01:00"
    assert r_0800.attributes["selected_quarters"] == [
        "2026-12-11 07:00-08:00 (4 kvartar, 0,20 kr/kWh)"
    ]

    # Fall C: Koppla på nattschemat (21:00-06:00) och sätt Färdig senast = 'Ingen sluttid'
    # -> Nattfönstret slutar kl. 06:00 på morgonen, så 2026-12-11 kl. 21:00 väljs FORTFARANDE ALDRIG!
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ready_sel, ATTR_OPTION: "Ingen sluttid"},
        blocking=True,
    )
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.data, CONF_TIME_SCHEDULE_ENTITY: "schedule.nattfonster"},
    )
    await hass.async_block_till_done()

    r_sched = hass.states.get(reason_sens)
    assert r_sched is not None
    assert r_sched.attributes["ready_by_option"] == "Ingen sluttid"
    assert r_sched.attributes["optimization_deadline"] == "2026-12-11T06:00:00+01:00"
    assert r_sched.attributes["selected_quarters"] == [
        "2026-12-11 02:00-03:00 (4 kvartar, 0,45 kr/kWh)"
    ]

    await hass.data[DATA_INSTANCES]["schedule"].async_remove_entity(
        "schedule.nattfonster"
    )
    await hass.async_block_till_done()


async def test_solar_surplus_charging_and_priority_below_price_time(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar AC-15: solenergiladdning med husets effektsensor i kW och lägre prioritet än Pris/Tid."""
    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    limit_calls = async_mock_service(
        hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT
    )

    hass.states.async_set("sensor.easee_status", "awaiting_start")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set("sensor.easee_dyn_amps", "0")
    hass.states.async_set("sensor.solar_prod", "7.5", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.house_load", "1.2", {"unit_of_measurement": "kW"})
    hass.states.async_set(
        elpris_kvart_setup,
        "250.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    entry_id = "entry_solar_test"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_sol_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_ENABLE_SOLAR_ENTITIES: True,
            CONF_SOLAR_PRODUCTION_SENSOR: "sensor.solar_prod",
            CONF_HOUSE_POWER_SENSOR: "sensor.house_load",
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: "sensor.easee_dyn_amps",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    solar_sw = _eid(
        hass, entry_id, "switch", ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH
    )
    buffer_num = _eid(hass, entry_id, "number", ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER)
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )

    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: buffer_num, ATTR_VALUE: 100},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    limit_calls.clear()
    action_calls.clear()
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: solar_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # Nettoöverskott = 7500 - 1200 - 100 = 6200 W -> floor(6200 / 690) = 8 A
    assert hass.states.is_state(mode_sens, CONTROL_MODE_SOLAR_SURPLUS)
    assert len(limit_calls) == 1
    assert limit_calls[0].data["current"] == 8
    assert type(limit_calls[0].data["current"]) is int
    assert len(action_calls) == 1
    assert action_calls[0].data["action_command"] == "resume"

    # När elpriset sjunker under pristaket tar Pris/Tid över på full ström (16 A)!
    hass.states.async_set("sensor.easee_status", "charging")
    hass.states.async_set("sensor.easee_dyn_amps", "8")
    await hass.async_block_till_done()

    limit_calls.clear()
    action_calls.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "40.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()

    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)
    assert len(limit_calls) == 1
    assert limit_calls[0].data["current"] == 16
    # Redan i status 'charging' -> inget nytt action_command behövs!
    assert len(action_calls) == 0
