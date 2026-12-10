# Version: 2026-12-10 - Kontraktstester och tillståndssimulator mot nordicopen/easee_hass (services.py, const.py & pyeasee)
"""Omfattande kontrakts- och simuleringstester mot nordicopen/easee_hass faktiska API-beteende.

Denna testmodul verifierar att Avancerad Elbilsladdning följer exakt:
1. Tjänstescheman (probatio.Exclusive, cv.positive_int, Range 0..40, giltiga action_command) i easee_hass/services.py.
2. Easee Cloud / pyeasee-egenskapen att 'resume' och ny bilinkoppling återställer dynamicChargerCurrent till 32 A,
   vilket kräver att action_command('resume') skickas FÖRE set_charger_dynamic_limit(målström).
3. Samtliga 22 officiella EASEE_STATUS-strängar från easee_hass/const.py utan ogiltiga anrop (BadRequestException).
4. Korrekt samspel med Easee Equalizer (awaiting_load_balancing, paused_due_to_equalizer) och ready_to_charge.
5. Anti-spam vid långsam bilstart (awaiting_start) samt återtagning vid extern paus/tjuvladdning.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import homeassistant.util.dt as dt_util
import probatio
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_DEVICE_ID,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from custom_components.smart_ev_charging.const import (
    CONF_CHARGER_DEVICE,
    CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
    CONF_CHARGER_ENABLED_SWITCH_ID,
    CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_EV_SOC_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_STATUS_SENSOR,
    CONF_TARGET_SOC_LIMIT,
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
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
    ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR,
)
from tests.conftest import MockConfigEntry

# Exakta konstanter och probatio-scheman från nordicopen/easee_hass/custom_components/easee/services.py
EASEE_ACTIONS = {
    "start",
    "stop",
    "pause",
    "resume",
    "toggle",
    "reboot",
    "update_firmware",
    "override_schedule",
    "delete_basic_charge_plan",
    "enable_basic_charge_plan",
    "disable_basic_charge_plan",
    "delete_weekly_charge_plan",
    "enable_weekly_charge_plan",
    "disable_weekly_charge_plan",
}

# Samtliga 22 unika statussträngar i nordicopen/easee_hass/custom_components/easee/const.py -> EASEE_STATUS
ALL_22_OFFICIAL_EASEE_STATUSES: tuple[str, ...] = (
    "disconnected",
    "awaiting_start",
    "charging",
    "completed",
    "error",
    "ready_to_charge",
    "awaiting_authorization",
    "de_authorizing",
    "start_charging",
    "stop_charging",
    "offline",
    "awaiting_load_balancing",
    "awaiting_smart_start",
    "awaiting_scheduled_start",
    "authenticating",
    "paused_due_to_equalizer",
    "searching_for_master",
    "erratic_ev",
    "error_temperature_too_high",
    "error_dead_powerboard",
    "error_overcurrent",
    "error_pen_fault",
)


def _build_easee_hass_schemas() -> tuple[probatio.Schema, probatio.Schema]:
    """Bygger exakta kopior av probatio-schemana i nordicopen/easee_hass/services.py."""
    grp1 = "group_1"

    def _has_at_least_one(keys: list[str]):
        """Validerar att minst ett mål-ID (device_id eller charger_id) skickats med."""

        def _validator(obj: dict[str, object]) -> dict[str, object]:
            for key in obj:
                if key in keys:
                    return obj
            raise probatio.Invalid(f"Must contain one of {keys}")

        return _validator

    target_schema2 = _has_at_least_one([CONF_DEVICE_ID, "charger_id"])
    exclusive_schema2 = probatio.Schema(
        {
            probatio.Exclusive(CONF_DEVICE_ID, grp1): cv.string,
            probatio.Exclusive("charger_id", grp1): cv.string,
        },
        required=True,
    )
    action_schema = probatio.All(
        target_schema2,
        exclusive_schema2.extend(
            {probatio.Required("action_command"): probatio.In(EASEE_ACTIONS)}
        ),
    )
    set_charger_current_schema_ttl = probatio.All(
        target_schema2,
        exclusive_schema2.extend(
            {
                probatio.Required("current", default=16): probatio.All(
                    cv.positive_int, probatio.Range(min=0, max=40)
                ),
                probatio.Optional("time_to_live", default=0): cv.positive_int,
            }
        ),
    )
    return action_schema, set_charger_current_schema_ttl


class StatefulEaseeSimulator:
    """Simulerar en verklig Easee-laddbox + SignalR-uppdateringar enligt nordicopen/easee_hass."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        device_id: str,
        status_entity_id: str,
        dyn_limit_entity_id: str,
        max_limit_entity_id: str,
        enabled_switch_id: str,
        hw_max_amps: int = 16,
    ) -> None:
        """Initialiserar Easee-simulatorn och registrerar tjänsterna med easee_hass-scheman."""
        self.hass = hass
        self.device_id = device_id
        self.status_entity_id = status_entity_id
        self.dyn_limit_entity_id = dyn_limit_entity_id
        self.max_limit_entity_id = max_limit_entity_id
        self.enabled_switch_id = enabled_switch_id

        self.status: str = "disconnected"
        self.dynamic_charger_limit: int = 32
        self.hw_max_amps: int = hw_max_amps
        self.is_enabled: bool = True
        self.car_accepting_power: bool = True

        # Spårar alla anrop i exakt tidsordning samt eventuella protokollbrott
        self.call_log: list[tuple[str, dict[str, object]]] = []
        self.protocol_violations: list[str] = []

        action_schema, current_schema = _build_easee_hass_schemas()
        hass.services.async_register(
            EASEE_DOMAIN,
            EASEE_SERVICE_ACTION_COMMAND,
            self._async_handle_action_command,
            schema=action_schema,
        )
        hass.services.async_register(
            EASEE_DOMAIN,
            EASEE_SERVICE_SET_DYNAMIC_CURRENT,
            self._async_handle_set_dynamic_limit,
            schema=current_schema,
        )
        self.push_signalr_state()

    def push_signalr_state(self) -> None:
        """Pushar laddarens aktuella tillstånd till Home Assistant (motsvarar Easee SignalR)."""
        self.hass.states.async_set(
            self.status_entity_id,
            self.status,
            {
                "circuit.ratedCurrent": self.hw_max_amps,
                "state.cableRating": 32,
                "config.phaseMode": "Auto",
            },
        )
        self.hass.states.async_set(
            self.dyn_limit_entity_id,
            str(self.dynamic_charger_limit),
            {"unit_of_measurement": "A"},
        )
        self.hass.states.async_set(
            self.max_limit_entity_id,
            str(self.hw_max_amps),
            {"unit_of_measurement": "A"},
        )
        self.hass.states.async_set(
            self.enabled_switch_id,
            STATE_ON if self.is_enabled else "off",
        )

    def plug_in_car(self, initial_connected_status: str = "awaiting_start") -> None:
        """Simulerar att laddkabeln sätts i bilen (Easee återställer dynamic_charger_limit till 32 A!)."""
        self.dynamic_charger_limit = 32
        self.status = initial_connected_status
        self.push_signalr_state()

    def unplug_car(self) -> None:
        """Simulerar att laddkabeln kopplas ur bilen."""
        self.dynamic_charger_limit = 32
        self.status = "disconnected"
        self.push_signalr_state()

    async def _async_handle_action_command(self, call: ServiceCall) -> None:
        """Verkställer easee.action_command med exakt samma regler som Easee Cloud API."""
        cmd = str(call.data["action_command"])
        dev = str(call.data[CONF_DEVICE_ID])
        self.call_log.append(("action_command", {"device_id": dev, "command": cmd}))

        if dev != self.device_id:
            self.protocol_violations.append(f"Fel device_id: {dev}")
            raise HomeAssistantError(f"Could not find device_id {dev}")

        non_controllable = {
            "disconnected",
            "completed",
            "offline",
            "error",
            "erratic_ev",
            "error_temperature_too_high",
            "error_dead_powerboard",
            "error_overcurrent",
            "error_pen_fault",
            "searching_for_master",
            "authenticating",
            "de_authorizing",
        }
        if self.status in non_controllable:
            self.protocol_violations.append(
                f"Otillåtet action_command '{cmd}' i status '{self.status}'"
            )
            raise HomeAssistantError(
                f"Bad request: Command '{cmd}' not allowed in status '{self.status}'"
            )

        if cmd == "pause":
            if self.status in {
                "awaiting_authorization",
                "awaiting_scheduled_start",
                "awaiting_load_balancing",
                "paused_due_to_equalizer",
            }:
                self.protocol_violations.append(
                    f"Otillåtet 'pause' i status '{self.status}'"
                )
                raise HomeAssistantError(f"Pause not allowed in {self.status}")
            # Easees pause_charging sätter dynamicChargerCurrent till 0 A och status till awaiting_start
            self.dynamic_charger_limit = 0
            self.status = "awaiting_start"
            self.push_signalr_state()
            return

        if cmd == "resume":
            if self.status in {
                "charging",
                "start_charging",
                "ready_to_charge",
                "awaiting_load_balancing",
                "paused_due_to_equalizer",
                "awaiting_authorization",
                "awaiting_scheduled_start",
            }:
                self.protocol_violations.append(
                    f"Otillåtet 'resume' i status '{self.status}'"
                )
                raise HomeAssistantError(f"Resume not allowed in {self.status}")
            # KRITISK EASEE-DETALJ: Easees resume_charging återställer dynamicChargerCurrent till 32 A!
            self.dynamic_charger_limit = 32
            self.status = "charging" if self.car_accepting_power else "awaiting_start"
            self.push_signalr_state()
            return

        if cmd == "start":
            if self.status != "awaiting_authorization":
                self.protocol_violations.append(
                    f"'start' anropades i status '{self.status}' (ska enbart användas för auktorisering!)"
                )
                raise HomeAssistantError(
                    f"'start' only valid for awaiting_authorization, got {self.status}"
                )
            self.status = "charging" if self.car_accepting_power else "ready_to_charge"
            self.push_signalr_state()
            return

        if cmd == "override_schedule":
            if self.status != "awaiting_scheduled_start":
                self.protocol_violations.append(
                    f"'override_schedule' anropades i status '{self.status}'"
                )
                raise HomeAssistantError(
                    f"'override_schedule' only valid for awaiting_scheduled_start, got {self.status}"
                )
            self.status = "charging" if self.car_accepting_power else "ready_to_charge"
            self.push_signalr_state()
            return

        self.protocol_violations.append(f"Oväntat kommando: {cmd}")

    async def _async_handle_set_dynamic_limit(self, call: ServiceCall) -> None:
        """Verkställer easee.set_charger_dynamic_limit med typ- och intervallkontroll."""
        raw_current = call.data["current"]
        dev = str(call.data[CONF_DEVICE_ID])
        self.call_log.append(
            ("set_charger_dynamic_limit", {"device_id": dev, "current": raw_current})
        )

        if type(raw_current) is not int:
            self.protocol_violations.append(
                f"current måste vara int, fick {type(raw_current).__name__}"
            )
        if not (0 <= int(raw_current) <= 32):
            self.protocol_violations.append(
                f"current utanför Easees 0..32 A-intervall: {raw_current}"
            )

        # Deduplicering precis som controller.check_charger_current i easee_hass
        if int(raw_current) == self.dynamic_charger_limit:
            return

        self.dynamic_charger_limit = int(raw_current)
        if self.dynamic_charger_limit < 6 and self.status == "charging":
            self.status = "awaiting_start"
        elif (
            self.dynamic_charger_limit >= 6
            and self.status == "awaiting_start"
            and self.car_accepting_power
        ):
            self.status = "charging"
        self.push_signalr_state()


def _eid(hass: HomeAssistant, entry_id: str, platform: str, suffix: str) -> str:
    """Slår upp registrerat entity_id via EntityRegistry."""
    resolved = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{entry_id}_{suffix}"
    )
    assert resolved is not None
    return resolved


async def test_easee_resume_32a_reset_order_preserves_exact_solar_and_smart_limits(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Säkerställer att Easees 32A-återställning vid 'resume' ALDRIG skriver över vår målström (t.ex. 8 A eller 16 A)."""
    sim = StatefulEaseeSimulator(
        hass,
        device_id="easee_sim_order",
        status_entity_id="sensor.easee_sim_status",
        dyn_limit_entity_id="sensor.easee_sim_dyn",
        max_limit_entity_id="sensor.easee_sim_max",
        enabled_switch_id="switch.easee_sim_enabled",
        hw_max_amps=16,
    )
    hass.states.async_set("sensor.solar_sim_w", "5600", {"unit_of_measurement": "W"})
    # Högt pris (250 öre > 1,50 kr) så att bilen först pausas vid inkoppling
    hass.states.async_set(
        elpris_kvart_setup,
        "250.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    entry_id = "entry_sim_order"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_sim_order",
            CONF_STATUS_SENSOR: "sensor.easee_sim_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_sim_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR: "sensor.easee_sim_max",
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: "sensor.easee_sim_dyn",
            CONF_ENABLE_SOLAR_ENTITIES: True,
            CONF_SOLAR_PRODUCTION_SENSOR: "sensor.solar_sim_w",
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
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # 1. Koppla i bilen under högt pris -> Easee sätter 32 A, koordinatorn pausar direkt -> 0 A!
    sim.call_log.clear()
    sim.plug_in_car("awaiting_start")
    await hass.async_block_till_done()
    assert sim.dynamic_charger_limit == 0
    assert sim.status == "awaiting_start"
    assert sim.protocol_violations == []

    # 2. Slå PÅ Solenergi (5600 W - 50 W = 5550 W -> 8 A).
    #    Eftersom Easees 'resume' återställer strömmen till 32 A MÅSTE 'resume' skickas FÖRST
    #    och 'set_charger_dynamic_limit(8)' EFTERÅT så att slutgränsen i Easee är exakt 8 A (ej 32 A)!
    sim.call_log.clear()
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: solar_sw}, blocking=True
    )
    await hass.async_block_till_done()

    assert hass.states.is_state(mode_sens, CONTROL_MODE_SOLAR_SURPLUS)
    assert sim.status == "charging"
    assert sim.dynamic_charger_limit == 8
    assert [c[0] for c in sim.call_log] == [
        "action_command",
        "set_charger_dynamic_limit",
    ]
    assert sim.call_log[0][1]["command"] == "resume"
    assert sim.call_log[1][1]["current"] == 8
    assert sim.protocol_violations == []


@pytest.mark.parametrize("easee_status", ALL_22_OFFICIAL_EASEE_STATUSES)
async def test_all_22_official_easee_hass_statuses_under_low_and_high_price(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    easee_status: str,
) -> None:
    """Testar SAMTLIGA 22 officiella statusar från nordicopen/easee_hass/const.py vid både lågt och högt elpris."""
    sim = StatefulEaseeSimulator(
        hass,
        device_id="easee_all_22",
        status_entity_id="sensor.easee_22_status",
        dyn_limit_entity_id="sensor.easee_22_dyn",
        max_limit_entity_id="sensor.easee_22_max",
        enabled_switch_id="switch.easee_22_enabled",
        hw_max_amps=16,
    )

    entry_id = f"entry_22_{easee_status}"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_all_22",
            CONF_STATUS_SENSOR: "sensor.easee_22_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_22_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR: "sensor.easee_22_max",
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: "sensor.easee_22_dyn",
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # Del A: Högt elpris (250 öre > 1,50 kr -> should_charge == False)
    hass.states.async_set(
        elpris_kvart_setup,
        "250.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await hass.async_block_till_done()
    sim.call_log.clear()
    sim.protocol_violations.clear()
    sim.status = easee_status
    sim.dynamic_charger_limit = 16
    sim.push_signalr_state()
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    # Inga protokollbrott får ske i NÅGON av de 22 statusarna!
    assert sim.protocol_violations == [], (
        f"Protokollbrott vid högt pris i status '{easee_status}': {sim.protocol_violations}"
    )

    # Del B: Lågt elpris (35 öre <= 1,50 kr -> should_charge == True)
    sim.status = easee_status
    sim.dynamic_charger_limit = 0 if easee_status == "awaiting_start" else 16
    sim.push_signalr_state()
    await hass.async_block_till_done()
    sim.call_log.clear()
    sim.protocol_violations.clear()
    hass.states.async_set(
        elpris_kvart_setup,
        "35.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    assert sim.protocol_violations == [], (
        f"Protokollbrott vid lågt pris i status '{easee_status}': {sim.protocol_violations}"
    )


async def test_equalizer_load_balancing_and_slow_car_handshake_never_spam_easee(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar samspel med Easee Equalizer, ready_to_charge, långsam bilstart och extern app-paus."""
    t0 = datetime(2026, 12, 10, 21, 0, 0, tzinfo=dt_util.UTC)
    freezer.move_to(t0)

    sim = StatefulEaseeSimulator(
        hass,
        device_id="easee_eq_box",
        status_entity_id="sensor.easee_eq_status",
        dyn_limit_entity_id="sensor.easee_eq_dyn",
        max_limit_entity_id="sensor.easee_eq_max",
        enabled_switch_id="switch.easee_eq_enabled",
        hw_max_amps=16,
    )
    hass.states.async_set("sensor.ev9_soc", STATE_UNAVAILABLE)
    hass.states.async_set(
        elpris_kvart_setup,
        "40.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    entry_id = "entry_eq_contract"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_eq_box",
            CONF_STATUS_SENSOR: "sensor.easee_eq_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_eq_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR: "sensor.easee_eq_max",
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: "sensor.easee_eq_dyn",
            CONF_EV_SOC_SENSOR: "sensor.ev9_soc",
            CONF_TARGET_SOC_LIMIT: 80.0,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    dur_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR)
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # 1. Bilen kopplas in men förvärmer batteriet (car_accepting_power=False -> ligger kvar i awaiting_start med 16 A).
    #    Koordinatorn ska skicka 'resume' + 'set_charger_dynamic_limit(16)' EN gång – och INTE spamma under nästa 4 cykler!
    sim.car_accepting_power = False
    sim.call_log.clear()
    sim.plug_in_car("awaiting_start")
    await hass.async_block_till_done()

    assert sim.dynamic_charger_limit == 16
    assert len([c for c in sim.call_log if c[0] == "action_command"]) == 1

    sim.call_log.clear()
    for tick in range(1, 5):
        freezer.move_to(t0 + timedelta(seconds=30 * tick))
        await entry.runtime_data.coordinator.async_refresh()
        await hass.async_block_till_done()
    assert sim.call_log == [], "Får inte spamma Easee medan bilen förbereder start!"

    # 2. Någon pausar manuellt i Easee-appen (dyn_limit blir 0 A i awaiting_start) -> koordinatorn tar tillbaka kontrollen!
    sim.car_accepting_power = True
    sim.dynamic_charger_limit = 0
    sim.push_signalr_state()
    await hass.async_block_till_done()
    assert sim.status == "charging"
    assert sim.dynamic_charger_limit == 16

    # 3. Ladda aktivt i 20 minuter -> Equalizer pausar i 15 minuter (paused_due_to_equalizer -> awaiting_load_balancing -> ready_to_charge)
    #    Under Equalizer-pausen får INGA action_command skickas och Laddad tid får INTE ticka!
    t_after_20m = t0 + timedelta(minutes=22)
    t_charge_start = dt_util.utcnow()
    freezer.move_to(t_charge_start + timedelta(minutes=20))
    sim.call_log.clear()
    sim.status = "paused_due_to_equalizer"
    sim.push_signalr_state()
    await hass.async_block_till_done()
    del t_after_20m

    assert [c for c in sim.call_log if c[0] == "action_command"] == []
    dur_at_eq = hass.states.get(dur_sens)
    assert dur_at_eq is not None
    assert float(dur_at_eq.state) == 20.0

    freezer.move_to(t_charge_start + timedelta(minutes=30))
    sim.status = "awaiting_load_balancing"
    sim.push_signalr_state()
    await hass.async_block_till_done()

    freezer.move_to(t_charge_start + timedelta(minutes=35))
    sim.status = "ready_to_charge"
    sim.push_signalr_state()
    await hass.async_block_till_done()

    # Fortfarande exakt 20.0 min laddad tid och 0 otillåtna kommandon mot Equalizer/ready_to_charge!
    assert [c for c in sim.call_log if c[0] == "action_command"] == []
    assert sim.protocol_violations == []
    dur_after_eq = hass.states.get(dur_sens)
    assert dur_after_eq is not None
    assert float(dur_after_eq.state) == 20.0
    assert hass.states.is_state(mode_sens, CONTROL_MODE_PRICE_TIME)

    # 4. Equalizer släpper på strömmen igen i 10 min ('charging') -> sedan meddelar EV9 'completed'
    sim.status = "charging"
    sim.push_signalr_state()
    await hass.async_block_till_done()

    freezer.move_to(t_charge_start + timedelta(minutes=45))
    sim.call_log.clear()
    sim.status = "completed"
    sim.push_signalr_state()
    await hass.async_block_till_done()

    assert sim.call_log == []
    assert sim.protocol_violations == []
    dur_final = hass.states.get(dur_sens)
    assert dur_final is not None
    assert float(dur_final.state) == 30.0
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    reason_final = hass.states.get(reason_sens)
    assert reason_final is not None
    assert reason_final.state == "Klar: Laddning avslutad av bilen"


async def test_manual_start_in_easee_mobile_app_is_immediately_aborted_when_price_too_high(
    hass: HomeAssistant,
    elpris_kvart_setup: str,
) -> None:
    """Verifierar användarscenariot:
    1. Bilen kopplas in när elpriset är för högt (258,26 öre > 1,50 kr) -> vår app pausar direkt.
    2. Användaren öppnar Easee-mobilappen och startar laddningen manuellt (både med och utan
       konfigurerad dynamic_charger_limit-sensor).
    3. Vår integration känner omedelbart av ändringen och skickar 'pause' så laddningen avbryts direkt!
    """
    sim = StatefulEaseeSimulator(
        hass,
        device_id="easee_mobile_override",
        status_entity_id="sensor.easee_mob_status",
        dyn_limit_entity_id="sensor.easee_mob_dyn",
        max_limit_entity_id="sensor.easee_mob_max",
        enabled_switch_id="switch.easee_mob_enabled",
        hw_max_amps=16,
    )
    hass.states.async_set(
        elpris_kvart_setup,
        "258.26",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4"},
    )

    # Testa även UTAN konfigurerad dynamic_current_sensor för att bevisa att enbart statussensorn räcker!
    entry_id = "entry_mobile_app_override"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CHARGER_DEVICE: "easee_mobile_override",
            CONF_STATUS_SENSOR: "sensor.easee_mob_status",
            CONF_CHARGER_ENABLED_SWITCH_ID: "switch.easee_mob_enabled",
            CONF_PRICE_SENSOR: elpris_kvart_setup,
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR: None,
        },
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    smart_sw = _eid(hass, entry_id, "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH)
    mode_sens = _eid(
        hass, entry_id, "sensor", ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR
    )
    reason_sens = _eid(hass, entry_id, "sensor", ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR)

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: smart_sw}, blocking=True
    )
    await hass.async_block_till_done()

    # Steg 1: Bilen kopplas in under dyrt pris -> appen pausar direkt till 0 A
    sim.call_log.clear()
    sim.plug_in_car("awaiting_start")
    await hass.async_block_till_done()

    assert sim.status == "awaiting_start"
    assert sim.dynamic_charger_limit == 0
    assert len(sim.call_log) == 1
    assert sim.call_log[0] == (
        "action_command",
        {"device_id": "easee_mobile_override", "command": "pause"},
    )

    # Steg 2a: Användaren trycker "Starta / Resume" i Easee-mobilappen -> laddaren går till 'charging' (32 A)
    sim.call_log.clear()
    sim.dynamic_charger_limit = 32
    sim.status = "charging"
    sim.push_signalr_state()
    await hass.async_block_till_done()

    # Vår app ska OMEDELBART känna av detta och avbryta laddningen med 'pause'!
    assert sim.status == "awaiting_start"
    assert sim.dynamic_charger_limit == 0
    assert len(sim.call_log) == 1
    assert sim.call_log[0] == (
        "action_command",
        {"device_id": "easee_mobile_override", "command": "pause"},
    )
    assert hass.states.is_state(mode_sens, CONTROL_MODE_MANUAL)
    reason_state = hass.states.get(reason_sens)
    assert reason_state is not None
    assert "Väntar: Elpris för högt (2,58 > 1,50 kr/kWh)" in reason_state.state

    # Steg 2b: Användaren försöker igen i Easee-mobilappen och Easee hinner bara till 'ready_to_charge'
    sim.call_log.clear()
    sim.dynamic_charger_limit = 32
    sim.status = "ready_to_charge"
    sim.push_signalr_state()
    await hass.async_block_till_done()

    # Även 'ready_to_charge' avbryts omedelbart med 'pause' innan bilen ens hinner dra ström!
    assert sim.status == "awaiting_start"
    assert sim.dynamic_charger_limit == 0
    assert len(sim.call_log) == 1
    assert sim.call_log[0] == (
        "action_command",
        {"device_id": "easee_mobile_override", "command": "pause"},
    )
    assert sim.protocol_violations == []
