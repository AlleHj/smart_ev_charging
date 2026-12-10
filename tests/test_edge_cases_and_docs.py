# Version: 2026-12-10 - Kantfalls-, kodkvalitets-, kommentars- och dokumentationstester (AC-6..AC-20)
"""Verifierar kantfall i koordinatorn samt versionsstämplar, svenska docstrings, README.md och LICENSE."""

from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import homeassistant.util.dt as dt_util
from freezegun.api import FrozenDateTimeFactory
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
    SERVICE_TURN_OFF,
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
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_PRICE_SENSOR,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_SOLAR_SCHEDULE_ENTITY,
    CONF_STATUS_SENSOR,
    CONF_TIME_SCHEDULE_ENTITY,
    CONTROL_MODE_MANUAL,
    CONTROL_MODE_PRICE_TIME,
    CONTROL_MODE_SOLAR_SURPLUS,
    DOMAIN,
    EASEE_DOMAIN,
    EASEE_SERVICE_ACTION_COMMAND,
    EASEE_SERVICE_SET_DYNAMIC_CURRENT,
    ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR,
    ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR,
    ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH,
    ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT,
    ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH,
    ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT,
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
    ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR,
)
from custom_components.smart_ev_charging.coordinator import (
    PricePeriod,
    format_contiguous_price_periods_sv,
    format_duration_sv,
    parse_duration_option_hours,
)
from tests.conftest import MockConfigEntry, async_mock_service

PROJECT_ROOT = Path(__file__).resolve().parents[1]
COMPONENT_DIR = PROJECT_ROOT / "custom_components" / "smart_ev_charging"


def test_duration_formatting_and_parsing_helpers() -> None:
    """Verifierar hjälpmetoder för svensk tidsformatering och tolkning av timval."""
    assert format_duration_sv(0) == "0 min"
    assert format_duration_sv(2700) == "45 min"
    assert format_duration_sv(3600) == "1 h"
    assert format_duration_sv(5040) == "1 h 24 min"
    assert parse_duration_option_hours(None) is None
    assert parse_duration_option_hours("Ingen begränsning") is None
    assert parse_duration_option_hours("ogiltig") is None
    assert parse_duration_option_hours("4 h") == 4
    assert format_contiguous_price_periods_sv([]) == []

    base = datetime(2026, 12, 11, 1, 0, 0, tzinfo=dt_util.UTC)
    periods = [
        PricePeriod(base, base + timedelta(minutes=15), 0.25),
        PricePeriod(base + timedelta(minutes=15), base + timedelta(minutes=30), 0.25),
        PricePeriod(base + timedelta(minutes=45), base + timedelta(minutes=60), 0.40),
    ]
    grouped = format_contiguous_price_periods_sv(periods)
    assert len(grouped) == 2
    assert "(2 kvartar, 0,25 kr/kWh)" in grouped[0]
    assert "(0,40 kr/kWh)" in grouped[1]


async def test_sek_price_attributes_schedules_offline_and_solar_without_house(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar SEK/kWh-attribut, tidsscheman, offline/error-skydd, switch turn_off och sol utan hussensor."""
    t0 = datetime(2026, 12, 10, 12, 0, 0, tzinfo=dt_util.UTC)
    freezer.move_to(t0)

    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    hass.states.async_set("sensor.easee_status", "offline")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set("schedule.smart_sched", STATE_OFF)
    hass.states.async_set("schedule.solar_sched", STATE_OFF)
    hass.states.async_set("sensor.solar_only_w", "1500", {"unit_of_measurement": "W"})
    hass.states.async_set(
        elpris_kvart_setup,
        "0.85",
        {
            "unit_of_measurement": "SEK/kWh",
            "price_area": "SE4",
            "raw_today": [
                {
                    "SEK_per_kWh": 0.85,
                    "time_start": t0.isoformat(),
                    "time_end": (t0 + timedelta(minutes=15)).isoformat(),
                }
            ],
        },
    )

    entry_id = "entry_edge_cases"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_edge_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_TIME_SCHEDULE_ENTITY: "schedule.smart_sched",
            CONF_ENABLE_SOLAR_ENTITIES: True,
            CONF_SOLAR_PRODUCTION_SENSOR: "sensor.solar_only_w",
            CONF_SOLAR_SCHEDULE_ENTITY: "schedule.solar_sched",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    smart_sw = ent_reg.async_get_entity_id(
        "switch", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH}"
    )
    solar_sw = ent_reg.async_get_entity_id(
        "switch", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH}"
    )
    mode_sens = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR}"
    )
    reason_sens = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR}"
    )
    dur_sens = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR}"
    )
    assert smart_sw and solar_sw and mode_sens and reason_sens and dur_sens

    # Offline-laddare blockeras säkert
    reason_offline = hass.states.get(reason_sens)
    assert reason_offline is not None
    assert "offline" in reason_offline.state

    # Laddare kommer online i awaiting_start, slå PÅ Smart laddning men tidsschemat är AV
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()
    reason_sched_off = hass.states.get(reason_sens)
    assert reason_sched_off is not None
    assert reason_sched_off.state == "Väntar: Utanför tidsschema"

    # Slå AV Smart laddning och slå PÅ Solenergi med solschema AV -> sedan solschema PÅ (1500 W < 6 A -> för lite överskott)
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: solar_sw}, blocking=True
    )
    await hass.async_block_till_done()
    reason_sol_sched = hass.states.get(reason_sens)
    assert reason_sol_sched is not None
    assert reason_sol_sched.state == "Väntar: Utanför tidsschema för solenergi"

    hass.states.async_set("schedule.solar_sched", STATE_ON)
    await hass.async_block_till_done()
    reason_low_sol = hass.states.get(reason_sens)
    assert reason_low_sol is not None
    assert "Otillräckligt solöverskott" in reason_low_sol.state
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)

    # Öka solproduktionen till 5600 W (utan hussensor -> floor((5600 - 50) / 690) = 8 A) -> SOLENERGI aktiv
    hass.states.async_set("sensor.solar_only_w", "5600", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_SOLAR_SURPLUS)

    # Uppdatera bara attributen på prissensorn (morgondagens SEK-priser publiceras kl. 13) medan värdet är oförändrat
    hass.states.async_set("schedule.smart_sched", STATE_ON)
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    hass.states.async_set(
        elpris_kvart_setup,
        "0.85",
        {
            "unit_of_measurement": "SEK/kWh",
            "price_area": "SE4",
            "raw_today": [
                {
                    "SEK_per_kWh": 0.85,
                    "time_start": t0.isoformat(),
                    "time_end": (t0 + timedelta(minutes=15)).isoformat(),
                }
            ],
            "tomorrow_hourly_prices_sek": [
                {
                    "SEK_per_kWh": 0.25,
                    "time_start": (t0 + timedelta(days=1)).isoformat(),
                    "time_end": (t0 + timedelta(days=1, minutes=15)).isoformat(),
                }
            ],
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)
    reason_chart_state = hass.states.get(reason_sens)
    assert reason_chart_state is not None
    chart_bars = reason_chart_state.attributes["price_chart_quarters"]
    assert isinstance(chart_bars, list) and len(chart_bars) == 2
    assert chart_bars[0]["p"] == 0.85
    assert chart_bars[1]["day"] == "Imorgon"
    assert (
        reason_chart_state.attributes["time_schedule_entity_id"]
        == "schedule.smart_sched"
    )
    assert (
        reason_chart_state.attributes["charger_enabled_switch_id"]
        == "switch.easee_enabled"
    )

    # Verifiera nollställning även vid övergång FRÅN disconnected TILL charging
    entry.runtime_data.coordinator._accumulated_charge_seconds = 900.0
    hass.states.async_set("sensor.easee_status", "disconnected")
    await hass.async_block_till_done()
    entry.runtime_data.coordinator._accumulated_charge_seconds = 600.0
    hass.states.async_set("sensor.easee_status", "awaiting_start")
    await hass.async_block_till_done()
    dur_state = hass.states.get(dur_sens)
    assert dur_state is not None
    assert float(dur_state.state) == 0.0


async def test_price_chart_spans_all_downloaded_quarters_from_now_and_toggles_selection_markers(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar att prisgrafen sträcker sig från nu till sista nedladdade priset och markerar/avmarkerar kvartar direkt."""
    t_now = datetime(2026, 12, 10, 14, 0, 0, tzinfo=dt_util.UTC)
    freezer.move_to(t_now)

    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", STATE_ON)

    # Skapa 4 historiska kvartar (före t_now -> ska EJ vara med) + 120 kommande kvartar (30 timmar framåt -> ALLA ska vara med!)
    raw_today = []
    for idx in range(-4, 40):
        q_start = t_now + timedelta(minutes=15 * idx)
        raw_today.append(
            {
                "SEK_per_kWh": 0.20 if idx in (10, 11, 12, 13) else 0.90,
                "time_start": q_start.isoformat(),
                "time_end": (q_start + timedelta(minutes=15)).isoformat(),
            }
        )
    raw_tomorrow = []
    for idx in range(40, 120):
        q_start = t_now + timedelta(minutes=15 * idx)
        raw_tomorrow.append(
            {
                "SEK_per_kWh": 0.95,
                "time_start": q_start.isoformat(),
                "time_end": (q_start + timedelta(minutes=15)).isoformat(),
            }
        )

    hass.states.async_set(
        elpris_kvart_setup,
        "0.90",
        {
            "unit_of_measurement": "SEK/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
            "tomorrow_hourly_prices_sek": raw_tomorrow,
        },
    )

    entry_id = "entry_chart_span"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_chart_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    opt_sw = ent_reg.async_get_entity_id(
        "switch", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH}"
    )
    dur_sel = ent_reg.async_get_entity_id(
        "select", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT}"
    )
    ready_sel = ent_reg.async_get_entity_id(
        "select", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT}"
    )
    reason_sens = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR}"
    )
    assert opt_sw and dur_sel and ready_sel and reason_sens

    # 1. Grafen sträcker sig från exakt nu (kl. 14:00, första stapeln har now-biten 8) över alla 120 nedladdade kvartar!
    st0 = hass.states.get(reason_sens)
    assert st0 is not None
    bars0 = st0.attributes["price_chart_quarters"]
    assert len(bars0) == 120
    assert (bars0[0]["f"] & 8) != 0
    assert all("sel" not in b and (b["f"] & 1) == 0 for b in bars0)

    # 2. Välj Max laddtid '1 h' (4 kvartar), Färdig senast 'Ingen sluttid' och slå PÅ 'Billigaste kvartar'
    #    (även medan bilen är urkopplad!) -> exakt de 4 billigaste kvartarna (0,20 kr) markeras direkt i grafen!
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: dur_sel, ATTR_OPTION: "1 h"},
        blocking=True,
    )
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ready_sel, ATTR_OPTION: "Ingen sluttid"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: opt_sw},
        blocking=True,
    )
    await hass.async_block_till_done()

    st_on = hass.states.get(reason_sens)
    assert st_on is not None
    bars_on = st_on.attributes["price_chart_quarters"]
    selected_bars = [b for b in bars_on if b.get("sel") is True and (b["f"] & 1) != 0]
    assert len(selected_bars) == 4
    assert all(b["p"] == 0.2 for b in selected_bars)

    # 3. Slå AV 'Billigaste kvartar' -> alla markeringar tas omedelbart bort ur grafen!
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: opt_sw},
        blocking=True,
    )
    await hass.async_block_till_done()

    st_off = hass.states.get(reason_sens)
    assert st_off is not None
    bars_off = st_off.attributes["price_chart_quarters"]
    assert all("sel" not in b and (b["f"] & 1) == 0 for b in bars_off)
    assert st_off.attributes["selected_quarters"] == []


async def test_schedule_never_proposes_or_charges_forbidden_times_and_marks_chart(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar att laddscheman (både schedule.* och input_boolean.*) strikt respekteras:
    - Föreslår ALDRIG kvartar på tider som schemat inte tillåter (vare sig urkopplad eller inkopplad).
    - Laddar ALDRIG under förbjudna tider, även utan kvartsoptimering och vid superlågt pris.
    - Markerar otillåtna kvartar i price_chart_quarters ((f & 4) == 0) endast när schema blockerar.
    """
    await hass.config.async_set_time_zone("Europe/Stockholm")
    stockholm_tz = ZoneInfo("Europe/Stockholm")
    t_start = datetime(2026, 12, 10, 19, 0, 0, tzinfo=stockholm_tz)
    freezer.move_to(t_start)

    # Veckoschema med TVÅ godkända block före kl. 07:00: 19:00-20:00 samt 23:00-06:00.
    # Tiden 20:00-23:00 samt 06:00-24:00 nästa dag är FÖRBJUDEN!
    assert await async_setup_component(
        hass,
        "schedule",
        {
            "schedule": {
                "strikt_schema": {
                    "name": "Strikt schema",
                    "thursday": [
                        {"from": "19:00:00", "to": "20:00:00"},
                        {"from": "23:00:00", "to": "24:00:00"},
                    ],
                    "friday": [
                        {"from": "00:00:00", "to": "06:00:00"},
                    ],
                }
            }
        },
    )
    await hass.async_block_till_done()

    action_calls = async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_ACTION_COMMAND)
    async_mock_service(hass, EASEE_DOMAIN, EASEE_SERVICE_SET_DYNAMIC_CURRENT)

    # Bygg 60 kvartar från 19:00 torsdag till 10:00 fredag:
    # Förbjudna tider (20:00-23:00 & 06:00-10:00) har extremt lågt pris (0,01 kr),
    # medan tillåtna tider har 0,80 kr (19:00-20:00) och 0,35 kr (01:00-02:00) resp. 0,60 kr.
    raw_today: list[dict[str, Any]] = []
    raw_tomorrow: list[dict[str, Any]] = []
    for i in range(60):
        qs = t_start + timedelta(minutes=15 * i)
        qe = qs + timedelta(minutes=15)
        is_allowed = (qs.day == 10 and (qs.hour == 19 or qs.hour == 23)) or (
            qs.day == 11 and 0 <= qs.hour < 6
        )
        if not is_allowed:
            price = 0.01
        elif qs.day == 11 and qs.hour == 1:
            price = 0.35
        elif qs.day == 10 and qs.hour == 19:
            price = 0.80
        else:
            price = 0.60
        item = {
            "SEK_per_kWh": price,
            "time_start": qs.isoformat(),
            "time_end": qe.isoformat(),
        }
        if qs.day == 10:
            raw_today.append(item)
        else:
            raw_tomorrow.append(item)

    hass.states.async_set("sensor.easee_status", "disconnected")
    hass.states.async_set("switch.easee_enabled", STATE_ON)
    hass.states.async_set(
        elpris_kvart_setup,
        "0.80",
        {
            "unit_of_measurement": "SEK/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
            "tomorrow_hourly_prices_sek": raw_tomorrow,
        },
    )

    entry_id = "entry_strict_sched"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_sched_box",
            CONF_STATUS_SENSOR: "sensor.easee_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_TIME_SCHEDULE_ENTITY: "schedule.strikt_schema",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    smart_sw = ent_reg.async_get_entity_id(
        "switch", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH}"
    )
    opt_sw = ent_reg.async_get_entity_id(
        "switch", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH}"
    )
    dur_sel = ent_reg.async_get_entity_id(
        "select", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT}"
    )
    reason_sens = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR}"
    )
    mode_sens = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_{ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR}"
    )
    assert smart_sw and opt_sw and dur_sel and reason_sens and mode_sens

    # 1. Förhandsvisning (urkopplad bil) med Max laddtid '1 h' + Billigaste kvartar PÅ:
    #    Måste välja 01:00-02:00 (0,35 kr) trots att 20:00-23:00 har 0,01 kr, och markera förbjudna staplar!
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: dur_sel, ATTR_OPTION: "1 h"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: opt_sw}, blocking=True
    )
    await hass.async_block_till_done()

    st_preview = hass.states.get(reason_sens)
    assert st_preview is not None
    assert st_preview.attributes["selected_quarters"] == [
        "2026-12-11 01:00-02:00 (4 kvartar, 0,35 kr/kWh)"
    ]
    bars_preview = st_preview.attributes["price_chart_quarters"]
    # Ingen otillåten kvart får någonsin vara utvald ('sel')!
    for bar in bars_preview:
        is_sched = (bar["f"] & 4) != 0
        if not is_sched:
            assert "sel" not in bar and (bar["f"] & 1) == 0 and (bar["f"] & 2) == 0
    assert any((b["f"] & 4) == 0 for b in bars_preview)
    assert [b["t"] for b in bars_preview if b.get("sel")] == [
        "01:00",
        "01:15",
        "01:30",
        "01:45",
    ]

    # 2. Utan optimering (Billigaste kvartar AV, Smartladda PÅ) under FÖRBJUDEN tid kl. 20:15 @ 0,01 kr:
    #    Får ALDRIG ladda – och om laddaren rapporterar 'charging' pausas den direkt!
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: opt_sw}, blocking=True
    )
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    t_2015 = datetime(2026, 12, 10, 20, 15, 0, tzinfo=stockholm_tz)
    freezer.move_to(t_2015)
    hass.states.async_set("schedule.strikt_schema", STATE_OFF)
    action_calls.clear()
    hass.states.async_set("sensor.easee_status", "charging")
    hass.states.async_set(
        elpris_kvart_setup,
        "0.01",
        {
            "unit_of_measurement": "SEK/kWh",
            "price_area": "SE4",
            "raw_today": raw_today,
            "tomorrow_hourly_prices_sek": raw_tomorrow,
        },
    )
    await hass.async_block_till_done()

    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    assert any(c.data.get("action_command") == "pause" for c in action_calls)

    # 3. Booleanskt laddschema (input_boolean.*) som är AV:
    #    0 kvartar får föreslås och samtliga staplar i grafen ska markeras som spärrade ((f & 4) == 0)!
    hass.states.async_set("input_boolean.laddschema_knapp", STATE_OFF)
    hass.states.async_set("sensor.easee_status", "disconnected")
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: opt_sw}, blocking=True
    )
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.data,
            CONF_TIME_SCHEDULE_ENTITY: "input_boolean.laddschema_knapp",
        },
    )
    await hass.async_block_till_done()

    st_bool_off = hass.states.get(reason_sens)
    assert st_bool_off is not None
    assert st_bool_off.attributes["selected_quarters"] == []
    assert st_bool_off.attributes["selected_quarters_count"] == 0
    bars_bool_off = st_bool_off.attributes["price_chart_quarters"]
    assert all((b["f"] & 4) == 0 and "sel" not in b for b in bars_bool_off)

    # Slå PÅ input_boolean.laddschema_knapp -> direkt tillåts tider och kvartar väljs!
    hass.states.async_set("input_boolean.laddschema_knapp", STATE_ON)
    await hass.async_block_till_done()
    st_bool_on = hass.states.get(reason_sens)
    assert st_bool_on is not None
    assert st_bool_on.attributes["selected_quarters_count"] == 4
    assert all((b["f"] & 4) != 0 for b in st_bool_on.attributes["price_chart_quarters"])

    await hass.data[DATA_INSTANCES]["schedule"].async_remove_entity(
        "schedule.strikt_schema"
    )
    await hass.async_block_till_done()


def test_card_supports_reorderable_sections_with_default_order() -> None:
    """Verifierar att kortet har omordningsbara sektioner/rutor med nuvarande layout som standard."""
    js = (COMPONENT_DIR / "frontend" / "smart-ev-charging-card.js").read_text(
        encoding="utf-8"
    )
    assert (
        'const DEFAULT_LAYOUT_ORDER = [\n  "header",\n  "banner",\n  "chart",\n' in js
    )
    for key in (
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
    ):
        assert f'"{key}"' in js
    assert "normalizeOrder(cfg.layout_order" in js
    assert "data-ed-move" in js
    assert "data-ed-drag" in js
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "layout_order" in readme


def test_python_files_have_version_stamps_and_docstrings() -> None:
    """Verifierar AC-18: alla .py-filer i komponenten har versionsstämpel och docstrings på allt."""
    py_files = sorted(COMPONENT_DIR.glob("*.py"))
    assert len(py_files) == 9

    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        first_line = source.splitlines()[0]
        assert first_line.startswith("# Version: 2026-"), (
            f"Saknar giltig versionsstämpel högst upp i {py_file.name}: {first_line}"
        )

        tree = ast.parse(source, filename=str(py_file))
        assert ast.get_docstring(tree), f"Modul-docstring saknas i {py_file.name}"

        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                assert ast.get_docstring(node), (
                    f"Docstring saknas på {node.name} i {py_file.name}"
                )


def test_readme_swedish_and_license_mit() -> None:
    """Verifierar AC-19: README.md är på svenska med synkad versions-badge och LICENSE är MIT."""
    manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
    version = manifest["version"]

    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert f"version-{version}-blue.svg" in readme
    assert "Avancerad Elbilsladdning" in readme
    assert "Elpris Kvart" in readme
    assert "Max laddtid" in readme
    assert "Optimera billigaste kvartar" in readme
    assert "Ladda nu (Boost)" in readme

    license_text = (PROJECT_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 AlleHj" in license_text
