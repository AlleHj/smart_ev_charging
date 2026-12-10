# Version: 2026-12-10 - Huvudkoordinator med realtidsberäkning av Laddningskostnad, Senaste laddningskostnad, Färdig senast och kvartsoptimering
"""Huvudkoordinator för Avancerad Elbilsladdning (smart_ev_charging)."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Protocol

import homeassistant.util.dt as dt_util
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HassJob,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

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
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_SOLAR_SCHEDULE_ENTITY,
    CONF_STATUS_SENSOR,
    CONF_TARGET_SOC_LIMIT,
    CONF_TIME_SCHEDULE_ENTITY,
    CONTROL_MODE_BOOST,
    CONTROL_MODE_MANUAL,
    CONTROL_MODE_PRICE_TIME,
    CONTROL_MODE_SOLAR_SURPLUS,
    DEFAULT_MIN_SOLAR_CURRENT_A,
    DEFAULT_READY_BY_TIME_OPTION,
    DEFAULT_SOLAR_BUFFER_W,
    DOMAIN,
    DURATION_OPTION_UNLIMITED,
    EASEE_ACTION_OVERRIDE_SCHEDULE,
    EASEE_ACTION_PAUSE,
    EASEE_ACTION_RESUME,
    EASEE_ACTION_START,
    EASEE_DOMAIN,
    EASEE_MAX_DYNAMIC_CURRENT_A,
    EASEE_SERVICE_ACTION_COMMAND,
    EASEE_SERVICE_SET_DYNAMIC_CURRENT,
    EASEE_STATUS_AUTH_PENDING_SET,
    EASEE_STATUS_AUTH_REQUIRED_SET,
    EASEE_STATUS_AWAITING_SCHEDULED_START,
    EASEE_STATUS_AWAITING_START,
    EASEE_STATUS_CHARGING,
    EASEE_STATUS_CHARGING_SET,
    EASEE_STATUS_COMPLETED_SET,
    EASEE_STATUS_DISCONNECTED_SET,
    EASEE_STATUS_ERROR_OFFLINE_SET,
    EASEE_STATUS_PASSIVE_READY_SET,
    EASEE_STATUS_PAUSED_AWAITING_SET,
    EASEE_STATUS_READY_TO_CHARGE_STR,
    EASEE_STATUS_START_CHARGING,
    ELPRIS_KVART_DOMAIN,
    ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH,
    ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH,
    ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT,
    ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER,
    ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER,
    ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH,
    ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT,
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
    ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER,
    MAX_CHARGE_CURRENT_A_HW_DEFAULT,
    MIN_CHARGE_CURRENT_A,
    PHASES,
    QUARTER_DURATION_SECONDS,
    READY_BY_OPTION_NO_DEADLINE,
    VOLTAGE_PHASE_NEUTRAL,
)

_LOGGER = logging.getLogger(f"custom_components.{DOMAIN}")

SECONDS_PER_DAY = 86400
SIGNALR_ECHO_GRACE_SECONDS = 15.0
WEEKDAY_NAME_TO_INDEX: dict[str, int] = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


class BoostSwitchResettable(Protocol):
    """Protokoll för Boost-switchen så att koordinatorn kan återställa den vid urkoppling."""

    @property
    def is_on(self) -> bool | None:
        """Returnerar True om Boost-switchen är påslagen."""

    def reset_from_coordinator(self) -> None:
        """Återställer Boost-switchen till AV utan att trigga rekursiv refresh."""


@dataclass(frozen=True, slots=True)
class PricePeriod:
    """Representerar en enskild kvart (eller prisperiod) i SEK/kWh."""

    period_start: datetime
    period_end: datetime
    price_sek: float


@dataclass(frozen=True, slots=True)
class PriceTimeEvaluation:
    """Samlat utvärderingsresultat för Pris/Tid-laddning och start-/återupptagningsprognos."""

    should_charge: bool
    reason: str
    planned_start_summary: str
    cheapest_quarters_active: bool
    next_planned_quarter_iso: str | None
    planned_start_price_sek: float | None
    will_start_or_resume: bool
    selected_quarters: list[str]
    selected_quarters_count: int
    optimization_deadline_utc: datetime | None = None
    selected_start_utcs: frozenset[datetime] = frozenset()


def format_sek_sv(value: float) -> str:
    """Formaterar ett kronbelopp med två decimaler och svenskt kommatecken.

    Args:
        value: Pris i SEK/kWh.

    Returns:
        Formaterad sträng, exempelvis '1,50' eller '-0,12'.
    """
    return f"{value:.2f}".replace(".", ",")


def format_price_period_sv(period: PricePeriod) -> str:
    """Formaterar en enskild fristående kvart med lokal datum-/tidsangivelse och pris på svenska.

    Args:
        period: Prisperiod i UTC.

    Returns:
        Läsbar sträng, t.ex. '2026-12-11 02:00-02:15 (0,15 kr/kWh)'.
    """
    local_start = dt_util.as_local(period.period_start)
    local_end = dt_util.as_local(period.period_end)
    return (
        f"{local_start:%Y-%m-%d %H:%M}-{local_end:%H:%M} "
        f"({format_sek_sv(period.price_sek)} kr/kWh)"
    )


def format_contiguous_price_periods_sv(periods: list[PricePeriod]) -> list[str]:
    """Slår ihop sammanhängande kvartar till läsbara start-slutintervall på svenska.

    Fristående kvartar visas var för sig ('2026-12-11 05:15-05:30 (0,28 kr/kWh)'), medan
    sammanhängande kvartar slås ihop från start till slut ('2026-12-11 02:00-03:00 (4 kvartar, ...)').

    Args:
        periods: Lista av utvalda PricePeriod-objekt.

    Returns:
        Kronologisk lista av formaterade tidsintervall.
    """
    if not periods:
        return []

    sorted_periods = sorted(periods, key=lambda p: p.period_start)
    groups: list[list[PricePeriod]] = [[sorted_periods[0]]]
    for period in sorted_periods[1:]:
        if period.period_start == groups[-1][-1].period_end:
            groups[-1].append(period)
        else:
            groups.append([period])

    formatted_groups: list[str] = []
    for group in groups:
        if len(group) == 1:
            formatted_groups.append(format_price_period_sv(group[0]))
            continue

        local_start = dt_util.as_local(group[0].period_start)
        local_end = dt_util.as_local(group[-1].period_end)
        prices = [p.price_sek for p in group]
        min_str = format_sek_sv(min(prices))
        max_str = format_sek_sv(max(prices))
        avg_str = format_sek_sv(sum(prices) / len(prices))
        if min_str == max_str:
            price_summary = f"{min_str} kr/kWh"
        else:
            price_summary = f"{min_str}–{max_str} kr/kWh, snitt {avg_str} kr/kWh"

        formatted_groups.append(
            f"{local_start:%Y-%m-%d %H:%M}-{local_end:%H:%M} "
            f"({len(group)} kvartar, {price_summary})"
        )

    return formatted_groups


def format_relative_time_sv(
    now: datetime,
    target_utc: datetime,
    *,
    capitalize: bool = True,
) -> str:
    """Formaterar en kommande tidpunkt i lokal tid ('Idag kl. 22:00', 'Imorgon kl. 02:00').

    Args:
        now: Aktuell UTC-tidpunkt.
        target_utc: Kommande UTC-tidpunkt för start eller återupptagning.
        capitalize: True för versal i början ('Idag'), False för gemen mitt i mening ('idag').

    Returns:
        Läsbar svensk tidsangivelse.
    """
    local_now = dt_util.as_local(now)
    local_target = dt_util.as_local(target_utc)
    days_diff = (local_target.date() - local_now.date()).days
    if days_diff == 0:
        prefix = "Idag" if capitalize else "idag"
        return f"{prefix} kl. {local_target:%H:%M}"
    if days_diff == 1:
        prefix = "Imorgon" if capitalize else "imorgon"
        return f"{prefix} kl. {local_target:%H:%M}"
    return f"{local_target:%Y-%m-%d} kl. {local_target:%H:%M}"


def _parse_schedule_time_seconds(raw_time: Any) -> int | None:
    """Konverterar ett tidsvärde från Home Assistants schedule-tjänst till sekunder (0..86400).

    Args:
        raw_time: Ett datetime.time-objekt eller en tidssträng ('HH:MM[:SS]', inkl. '24:00:00').

    Returns:
        Antal sekunder från midnatt (0..86400), eller None om värdet är ogiltigt.
    """
    if isinstance(raw_time, time):
        if raw_time == time.max:
            return SECONDS_PER_DAY
        return raw_time.hour * 3600 + raw_time.minute * 60 + raw_time.second
    if isinstance(raw_time, str):
        cleaned = raw_time.strip()
        if cleaned in ("24:00", "24:00:00"):
            return SECONDS_PER_DAY
        parsed = dt_util.parse_time(cleaned)
        if parsed is not None:
            if parsed == time.max:
                return SECONDS_PER_DAY
            return parsed.hour * 3600 + parsed.minute * 60 + parsed.second
    return None


def format_duration_sv(total_seconds: float) -> str:
    """Formaterar ett antal sekunder till läsbar svensk tidstext (t.ex. '1 h 24 min').

    Args:
        total_seconds: Antal sekunder (negativa värden kläms till 0).

    Returns:
        Läsbar tidstext på svenska.
    """
    clamped_minutes = round(max(0.0, total_seconds) / 60.0)
    hours, minutes = divmod(clamped_minutes, 60)
    if hours > 0 and minutes > 0:
        return f"{hours} h {minutes} min"
    if hours > 0:
        return f"{hours} h"
    return f"{minutes} min"


def parse_duration_option_hours(option: str | None) -> int | None:
    """Tolkar valt alternativ från Max laddtid till antal timmar.

    Args:
        option: Sträng från select-entiteten, t.ex. 'Ingen begränsning' eller '3 h'.

    Returns:
        Antal timmar som heltal (1..8), eller None om ingen begränsning gäller.
    """
    if not option or option == DURATION_OPTION_UNLIMITED:
        return None
    parts = option.strip().split()
    if not parts:
        return None
    try:
        hours = int(parts[0])
        return hours if hours > 0 else None
    except ValueError:
        return None


def parse_ready_by_time_option(option: str | None) -> time | None:
    """Tolkar valt klockslag från Färdig senast till ett datetime.time-objekt.

    Args:
        option: Sträng från select-entiteten, t.ex. '07:00' eller 'Ingen sluttid'.

    Returns:
        Ett time-objekt i lokal tid, eller None om 'Ingen sluttid' är valt.
    """
    if not option or option == READY_BY_OPTION_NO_DEADLINE:
        return None
    return dt_util.parse_time(option.strip())


def compute_ready_by_deadline_utc(
    now_utc: datetime, ready_by_time: time | None
) -> datetime | None:
    """Beräknar nästa infallande Färdig senast-tidpunkt i UTC utifrån aktuell lokal tid.

    Exempel: Är klockan 20:00 den 10 dec och Färdig senast är '07:00' blir sluttiden
    kl. 07:00 den 11 dec. Är klockan 01:30 den 11 dec blir sluttiden också kl. 07:00 den 11 dec.

    Args:
        now_utc: Aktuell UTC-tidpunkt.
        ready_by_time: Måltid på dygnet i lokal tid, eller None.

    Returns:
        Sluttid i UTC, eller None om ingen sluttid valts.
    """
    if ready_by_time is None:
        return None
    local_now = dt_util.as_local(now_utc)
    candidate_local = datetime.combine(
        local_now.date(), ready_by_time, tzinfo=local_now.tzinfo
    )
    if local_now >= candidate_local:
        candidate_local = datetime.combine(
            local_now.date() + timedelta(days=1),
            ready_by_time,
            tzinfo=local_now.tzinfo,
        )
    return dt_util.as_utc(candidate_local)


def compute_schedule_window_end_utc(
    now_utc: datetime,
    schedule_ranges: dict[int, list[tuple[int, int]]] | None,
) -> datetime | None:
    """Hittar sluttiden i UTC för pågående eller närmast kommande sammanhängande schemafönster.

    Följer sammanhängande nattfönster över midnatt (t.ex. torsdag 22:00-24:00 + fredag 00:00-06:00
    -> slutar fredag 06:00), men stannar alltid vid dagsuppehållet så att optimeringen aldrig
    hoppar över till nästa kvälls laddfönster.

    Args:
        now_utc: Aktuell UTC-tidpunkt.
        schedule_ranges: Tillåtna sekundintervall per veckodag (0..6) eller None.

    Returns:
        Sluttid i UTC för aktuellt/nästa sammanhängande schemafönster, eller None om schema saknas.
    """
    if schedule_ranges is None:
        return None

    local_now = dt_util.as_local(now_utc)
    now_sec = local_now.hour * 3600 + local_now.minute * 60 + local_now.second

    for day_offset in range(8):
        check_date = local_now.date() + timedelta(days=day_offset)
        day_windows = schedule_ranges.get(check_date.weekday(), [])
        for _w_start, w_end in day_windows:
            if day_offset == 0 and w_end <= now_sec:
                continue

            cur_date = check_date
            cur_end_sec = w_end
            # Följ fönstret över midnatt om det slutar 24:00 och nästa dag tar vid direkt kl. 00:00
            for _ in range(8):
                if cur_end_sec < SECONDS_PER_DAY:
                    break
                next_date = cur_date + timedelta(days=1)
                next_windows = schedule_ranges.get(next_date.weekday(), [])
                if next_windows and next_windows[0][0] == 0:
                    cur_date = next_date
                    cur_end_sec = next_windows[0][1]
                else:
                    break

            if cur_end_sec >= SECONDS_PER_DAY:
                end_local = datetime.combine(
                    cur_date + timedelta(days=1),
                    time(0, 0),
                    tzinfo=local_now.tzinfo,
                )
            else:
                end_h, rem = divmod(cur_end_sec, 3600)
                end_m, end_s = divmod(rem, 60)
                end_local = datetime.combine(
                    cur_date,
                    time(end_h, end_m, end_s),
                    tzinfo=local_now.tzinfo,
                )
            return dt_util.as_utc(end_local)

    return now_utc


class SmartEVChargingCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Koordinerar pris-, schema-, sol-, tid- och SoC-styrning mot Easee-laddboxen."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry[Any],
        scan_interval_seconds: int,
    ) -> None:
        """Initialiserar koordinatorn med konfiguration och tillståndsvariabler.

        Args:
            hass: Home Assistant-instansen.
            entry: Aktuell konfigurationspost.
            scan_interval_seconds: Uppdateringsintervall i sekunder.
        """
        self.entry = entry
        self.config: dict[str, Any] = {**entry.data, **entry.options}
        self._debug_logging: bool = bool(self.config.get(CONF_DEBUG_LOGGING, False))

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval_seconds),
            request_refresh_debouncer=Debouncer(
                hass,
                _LOGGER,
                cooldown=0.0,
                immediate=True,
            ),
        )

        # Registrerade händelselyssnare, omedelbar refresh-kö samt sluttids- och kvartsskiftes-timers
        self._unsub_state_listeners: list[CALLBACK_TYPE] = []
        self._unsub_duration_cutoff_timer: CALLBACK_TYPE | None = None
        self._unsub_quarter_boundary_timer: CALLBACK_TYPE | None = None
        self._sibling_spot_sensor_id: str | None = None
        self._immediate_refresh_task: asyncio.Task[None] | None = None
        self._refresh_is_executing: bool = False
        self._rerun_refresh_after_current: bool = False

        # Koppling till interna entiteter (entity_id och värde-callbacks)
        self._internal_entity_ids: dict[str, str] = {}
        self._internal_value_getters: dict[str, Callable[[], Any]] = {}
        self._boost_switch_ref: BoostSwitchResettable | None = None

        # Exponerade styrbeslut
        self.active_control_mode: str = CONTROL_MODE_MANUAL
        self.should_charge_flag: bool = False
        self.target_charge_current_a: int = 0
        self.charger_main_switch_state: bool = True
        self.last_update_time: datetime = dt_util.utcnow()
        self.session_start_time_utc: datetime | None = None

        # Paus-tålig ackumulerad laddtid (sekunder i exakt status 'charging')
        self._accumulated_charge_seconds: float = 0.0
        self._last_charging_tick_utc: datetime | None = None
        self._previous_charger_status: str | None = None

        # Paus-tålig ackumulerad elkostnad (SEK) och energi (kWh) + historik för senaste laddning
        self._accumulated_session_cost_sek: float = 0.0
        self._accumulated_session_energy_kwh: float = 0.0
        self._last_power_sample_utc: datetime | None = None
        self._last_power_kw: float = 0.0
        self._last_power_sample_was_charging: bool = False
        self._last_energy_reading_kwh: float | None = None
        self._last_cost_price_sek: float | None = None

        self._last_session_cost_sek: float | None = None
        self._last_session_energy_kwh: float | None = None
        self._last_session_avg_price_sek: float | None = None
        self._last_session_duration_formatted: str | None = None
        self._last_session_ended_at_iso: str | None = None

        # Skyddsflaggor mot upprepade API-anrop mot Easee (inkl. SignalR-ekoskydd) och kvartsminne
        self._charger_paused_by_integration: bool = False
        self._last_sent_dynamic_limit_a: int | None = None
        self._last_start_action_for_status: str | None = None
        self._last_resume_command_utc: datetime | None = None
        self._last_limit_command_utc: datetime | None = None
        self._last_pause_command_utc: datetime | None = None
        self._resume_dyn_confirmed: bool = False
        self._pause_dyn_confirmed: bool = False
        self._committed_quarter_start: datetime | None = None
        self._last_logged_selected_quarters: tuple[datetime, ...] | None = None

    @property
    def accumulated_charge_seconds(self) -> float:
        """Returnerar ackumulerad aktiv laddtid i sekunder för nuvarande inkoppling."""
        return self._accumulated_charge_seconds

    @property
    def accumulated_session_cost_sek(self) -> float:
        """Returnerar ackumulerad elkostnad i SEK för nuvarande inkoppling."""
        return self._accumulated_session_cost_sek

    @property
    def accumulated_session_energy_kwh(self) -> float:
        """Returnerar ackumulerad laddenergi i kWh för nuvarande inkoppling."""
        return self._accumulated_session_energy_kwh

    @property
    def last_session_cost_sek(self) -> float | None:
        """Returnerar slutkostnaden i SEK för senast avslutade laddningssession."""
        return self._last_session_cost_sek

    @property
    def are_solar_entities_enabled(self) -> bool:
        """Returnerar True om användaren aktiverat sol-entiteter i inställningarna."""
        return bool(self.config.get(CONF_ENABLE_SOLAR_ENTITIES, False))

    @property
    def is_solar_configured(self) -> bool:
        """Returnerar True om sol-entiteter är aktiverade OCH en solsensor är angiven."""
        solar_sensor = self.config.get(CONF_SOLAR_PRODUCTION_SENSOR)
        return self.are_solar_entities_enabled and bool(
            isinstance(solar_sensor, str) and solar_sensor.strip()
        )

    def register_internal_entity(
        self,
        suffix: str,
        entity_id: str,
        value_getter: Callable[[], Any],
        boost_ref: BoostSwitchResettable | None = None,
    ) -> None:
        """Registrerar en intern styr-entitet direkt hos koordinatorn vid uppstart.

        Args:
            suffix: Entitetens unika suffix (t.ex. 'smart_charging_enabled').
            entity_id: Entitetens tilldelade entity_id i Home Assistant.
            value_getter: Callback som returnerar entitetens aktuella Python-värde.
            boost_ref: Referens till Boost-switchen för automatisk återställning vid urkoppling.
        """
        self._internal_entity_ids[suffix] = entity_id
        self._internal_value_getters[suffix] = value_getter
        if boost_ref is not None:
            self._boost_switch_ref = boost_ref

    def restore_accumulated_charge_seconds(self, seconds: float) -> None:
        """Återställer sparad aktiv laddtid efter en omstart av Home Assistant.

        Args:
            seconds: Sparat sekundvärde från RestoreSensor.
        """
        if seconds > 0.0 and self._accumulated_charge_seconds == 0.0:
            self._accumulated_charge_seconds = float(seconds)
            _LOGGER.debug(
                "Återställde ackumulerad laddtid till %.1f sekunder.",
                self._accumulated_charge_seconds,
            )

    def restore_session_cost_and_energy(
        self, cost_sek: float, energy_kwh: float
    ) -> None:
        """Återställer pågående sessions elkostnad och energi efter en HA-omstart.

        Args:
            cost_sek: Sparad ackumulerad kostnad i SEK.
            energy_kwh: Sparad ackumulerad energi i kWh.
        """
        if (
            (cost_sek != 0.0 or energy_kwh > 0.0)
            and self._accumulated_session_cost_sek == 0.0
            and self._accumulated_session_energy_kwh == 0.0
        ):
            self._accumulated_session_cost_sek = float(cost_sek)
            self._accumulated_session_energy_kwh = max(0.0, float(energy_kwh))
            _LOGGER.debug(
                "Återställde pågående laddningskostnad till %.4f SEK (%.3f kWh).",
                self._accumulated_session_cost_sek,
                self._accumulated_session_energy_kwh,
            )

    def restore_last_session_summary(
        self,
        *,
        cost_sek: float,
        energy_kwh: float | None,
        avg_price_sek: float | None,
        charged_duration: str | None,
        ended_at_iso: str | None,
    ) -> None:
        """Återställer sammanfattningen för senaste avslutade laddning efter en HA-omstart.

        Args:
            cost_sek: Slutkostnad i SEK för föregående laddning.
            energy_kwh: Laddad energi i kWh eller None.
            avg_price_sek: Volymvägt snittpris i SEK/kWh eller None.
            charged_duration: Formaterad aktiv laddtid eller None.
            ended_at_iso: ISO-tidsstämpel då föregående laddning avslutades.
        """
        if self._last_session_cost_sek is None:
            self._last_session_cost_sek = float(cost_sek)
            self._last_session_energy_kwh = (
                float(energy_kwh) if energy_kwh is not None else None
            )
            self._last_session_avg_price_sek = (
                float(avg_price_sek) if avg_price_sek is not None else None
            )
            self._last_session_duration_formatted = charged_duration
            self._last_session_ended_at_iso = ended_at_iso

    def _resolve_missing_internal_entity_ids(self) -> None:
        """Slår upp eventuella saknade interna entity_id via EntityRegistry."""
        ent_reg = er.async_get(self.hass)
        expected: list[tuple[str, str]] = [
            ("switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH),
            ("switch", ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH),
            ("switch", ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH),
            ("number", ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER),
            ("select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT),
            ("select", ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT),
        ]
        if self.are_solar_entities_enabled:
            expected.extend(
                [
                    ("switch", ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH),
                    ("number", ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER),
                    ("number", ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER),
                ]
            )

        for domain_name, suffix in expected:
            if suffix not in self._internal_entity_ids:
                resolved_id = ent_reg.async_get_entity_id(
                    domain_name,
                    DOMAIN,
                    f"{self.entry.entry_id}_{suffix}",
                )
                if resolved_id:
                    self._internal_entity_ids[suffix] = resolved_id

    def _get_all_registered_entity_ids(self) -> dict[str, str | None]:
        """Returnerar exakta registrerade entity_id för integrationens samtliga egna entiteter.

        Gör att det inbyggda Lovelace-kortet alltid hittar rätt entitet oavsett språk (svenska
        eller engelska entity_id) eller om användaren döpt om entiteten i Home Assistant.
        """
        ent_reg = er.async_get(self.hass)
        mapping_specs: tuple[tuple[str, str, str], ...] = (
            ("smart_switch", "switch", ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH),
            ("boost_switch", "switch", ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH),
            ("optimize_switch", "switch", ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH),
            ("solar_switch", "switch", ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH),
            ("max_price", "number", ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER),
            ("solar_buffer", "number", ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER),
            (
                "min_solar_current",
                "number",
                ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER,
            ),
            ("max_duration", "select", ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT),
            ("ready_by", "select", ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT),
        )
        result: dict[str, str | None] = {}
        for card_key, domain_name, suffix in mapping_specs:
            resolved = self._internal_entity_ids.get(
                suffix
            ) or ent_reg.async_get_entity_id(
                domain_name,
                DOMAIN,
                f"{self.entry.entry_id}_{suffix}",
            )
            result[card_key] = resolved
        return result

    def _resolve_sibling_spot_sensor_id(self) -> str | None:
        """Hittar syskonsensorn för rent spotpris i Elpris Kvart när en påslagssensor är vald.

        I Elpris Kvart exponeras morgondagens prislista ('tomorrow_hourly_prices_*') på
        '_spot'-sensorn medan '_total'-sensorn ('Spotpris + påslag') exponerar påslaget.

        Returns:
            Entity ID för syskonsensorn i Elpris Kvart, eller None om den inte behövs/finns.
        """
        price_entity_id = self.config.get(CONF_PRICE_SENSOR)
        if not isinstance(price_entity_id, str) or not price_entity_id.strip():
            return None
        ent_reg = er.async_get(self.hass)
        reg_entry = ent_reg.async_get(price_entity_id.strip())
        if (
            reg_entry is None
            or reg_entry.platform != ELPRIS_KVART_DOMAIN
            or "_total" not in reg_entry.unique_id
        ):
            return None
        spot_unique_id = reg_entry.unique_id.replace("_total", "_spot", 1)
        return ent_reg.async_get_entity_id(
            "sensor",
            ELPRIS_KVART_DOMAIN,
            spot_unique_id,
        )

    @callback
    def async_setup_listeners(self) -> None:
        """Registrerar händelselyssnare på samtliga externa och interna entiteter."""
        self.async_remove_listeners()
        self.config = {**self.entry.data, **self.entry.options}
        self._resolve_missing_internal_entity_ids()
        self._sibling_spot_sensor_id = self._resolve_sibling_spot_sensor_id()

        external_keys = (
            CONF_STATUS_SENSOR,
            CONF_PRICE_SENSOR,
            CONF_COST_PRICE_SENSOR,
            CONF_CHARGER_POWER_ENERGY_SENSOR,
            CONF_TIME_SCHEDULE_ENTITY,
            CONF_HOUSE_POWER_SENSOR,
            CONF_SOLAR_PRODUCTION_SENSOR,
            CONF_SOLAR_SCHEDULE_ENTITY,
            CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR,
            CONF_CHARGER_DYNAMIC_CURRENT_SENSOR,
            CONF_CHARGER_ENABLED_SWITCH_ID,
            CONF_EV_SOC_SENSOR,
        )
        tracked_entities: set[str] = set()
        for key in external_keys:
            val = self.config.get(key)
            if isinstance(val, str) and val.strip():
                tracked_entities.add(val.strip())

        if self._sibling_spot_sensor_id:
            tracked_entities.add(self._sibling_spot_sensor_id)

        for internal_id in self._internal_entity_ids.values():
            if internal_id:
                tracked_entities.add(internal_id)

        if tracked_entities:
            if self._debug_logging:
                _LOGGER.debug(
                    "Registrerar realtidslyssnare för %d entiteter: %s",
                    len(tracked_entities),
                    sorted(tracked_entities),
                )
            self._unsub_state_listeners.append(
                async_track_state_change_event(
                    self.hass,
                    list(tracked_entities),
                    self._handle_state_change,
                )
            )
            schedule_entities = [
                eid for eid in tracked_entities if eid.startswith("schedule.")
            ]
            if schedule_entities:
                self._unsub_state_listeners.append(
                    async_track_state_report_event(
                        self.hass,
                        schedule_entities,
                        self._handle_schedule_reported,
                    )
                )

    @callback
    def async_remove_listeners(self) -> None:
        """Avregistrerar alla aktiva händelselyssnare och timers utan minnesläckor."""
        while self._unsub_state_listeners:
            unsub = self._unsub_state_listeners.pop()
            unsub()
        self._cancel_duration_cutoff_timer()
        self._cancel_quarter_boundary_timer()
        if (
            self._immediate_refresh_task is not None
            and not self._immediate_refresh_task.done()
        ):
            self._immediate_refresh_task.cancel()
        self._immediate_refresh_task = None
        self._refresh_is_executing = False
        self._rerun_refresh_after_current = False

    @callback
    def async_trigger_immediate_refresh(self) -> None:
        """Schemalägger en omedelbar och sammanslagen koordinatoruppdatering utan fördröjning."""
        if (
            self._immediate_refresh_task is not None
            and not self._immediate_refresh_task.done()
        ):
            if self._refresh_is_executing:
                self._rerun_refresh_after_current = True
            return
        self._immediate_refresh_task = self.hass.async_create_task(
            self._async_run_immediate_refresh()
        )

    async def async_wait_pending_refresh(self) -> None:
        """Inväntar en pågående refresh som triggats av async_write_ha_state utan dubblettkörning."""
        if (
            self._immediate_refresh_task is not None
            and not self._immediate_refresh_task.done()
        ):
            await self._immediate_refresh_task

    async def _async_run_immediate_refresh(self) -> None:
        """Exekverar async_refresh direkt och fångar upp ändringar som skett under körning."""
        try:
            while True:
                self._rerun_refresh_after_current = False
                self._refresh_is_executing = True
                await self.async_refresh()
                self._refresh_is_executing = False
                if not self._rerun_refresh_after_current:
                    break
        finally:
            self._refresh_is_executing = False
            self._immediate_refresh_task = None

    @callback
    def _cancel_duration_cutoff_timer(self) -> None:
        """Avbryter eventuell schemalagd sluttidstimer för Max laddtid."""
        if self._unsub_duration_cutoff_timer is not None:
            self._unsub_duration_cutoff_timer()
            self._unsub_duration_cutoff_timer = None

    @callback
    def _schedule_duration_cutoff_if_needed(
        self, now: datetime, limit_seconds: float | None, charger_status: str
    ) -> None:
        """Schemalägger exakt stopp-kontroll om kvarvarande laddtid är kortare än scan_interval.

        Args:
            now: Aktuell UTC-tid.
            limit_seconds: Konfigurerad max laddtid i sekunder eller None.
            charger_status: Laddarens nuvarande statussträng.
        """
        self._cancel_duration_cutoff_timer()
        if limit_seconds is None or charger_status != EASEE_STATUS_CHARGING:
            return
        remaining = limit_seconds - self._accumulated_charge_seconds
        interval_sec = (
            self.update_interval.total_seconds()
            if self.update_interval is not None
            else 30.0
        )
        if 0.0 < remaining <= interval_sec:
            fire_at = now + timedelta(seconds=remaining + 0.05)
            self._unsub_duration_cutoff_timer = async_track_point_in_utc_time(
                self.hass,
                HassJob(
                    self._handle_duration_cutoff_reached,
                    cancel_on_shutdown=True,
                ),
                fire_at,
            )

    @callback
    def _handle_duration_cutoff_reached(self, _triggered_at: datetime) -> None:
        """Triggar omedelbar omvärdering när Max laddtid uppnås mellan två intervall."""
        self._unsub_duration_cutoff_timer = None
        self.async_trigger_immediate_refresh()

    @callback
    def _cancel_quarter_boundary_timer(self) -> None:
        """Avbryter eventuell schemalagd kvartsskiftestimer."""
        if self._unsub_quarter_boundary_timer is not None:
            self._unsub_quarter_boundary_timer()
            self._unsub_quarter_boundary_timer = None

    @callback
    def _schedule_quarter_boundary_if_needed(
        self, now: datetime, smart_enabled: bool, charger_status: str
    ) -> None:
        """Schemalägger garanterad omvärdering 0,25 s efter nästa kvartsskifte (:00/:15/:30/:45).

        Säkerställer exakt start/stopp på kvartsgränsen även om två på varandra följande kvartar
        har exakt samma spotpris (då ingen state_changed-händelse skickas av prissensorn).

        Args:
            now: Aktuell UTC-tidpunkt.
            smart_enabled: True om Smart laddning är aktiverad.
            charger_status: Laddarens normaliserade statussträng.
        """
        self._cancel_quarter_boundary_timer()
        if (
            not smart_enabled
            or charger_status in EASEE_STATUS_DISCONNECTED_SET
            or charger_status in EASEE_STATUS_COMPLETED_SET
        ):
            return

        quarter_minute = (now.minute // 15) * 15
        next_boundary_utc = now.replace(
            minute=quarter_minute,
            second=0,
            microsecond=0,
        ) + timedelta(minutes=15)
        fire_at = next_boundary_utc + timedelta(milliseconds=250)
        self._unsub_quarter_boundary_timer = async_track_point_in_utc_time(
            self.hass,
            HassJob(
                self._handle_quarter_boundary_reached,
                cancel_on_shutdown=True,
            ),
            fire_at,
        )

    @callback
    def _handle_quarter_boundary_reached(self, _triggered_at: datetime) -> None:
        """Triggar omedelbar omvärdering direkt efter ett kvartsskifte."""
        self._unsub_quarter_boundary_timer = None
        self.async_trigger_immediate_refresh()

    @callback
    def _handle_schedule_reported(self, _event: Event[EventStateReportedData]) -> None:
        """Triggar omedelbar omvärdering när ett schedule.*-objekt sparas om i HA UI."""
        self.async_trigger_immediate_refresh()

    @callback
    def _handle_state_change(self, event: Event[EventStateChangedData]) -> None:
        """Reagerar på tillstånds- och attributförändringar hos övervakade entiteter.

        Args:
            event: Home Assistants tillståndsändringshändelse.
        """
        entity_id = event.data["entity_id"]
        old_state = event.data["old_state"]
        new_state = event.data["new_state"]

        old_val = old_state.state if old_state is not None else None
        new_val = new_state.state if new_state is not None else None

        state_changed = old_val != new_val
        # För prissensorn, statussensorn och tidsschemat vill vi även reagera om attribut ändras
        # (t.ex. när Elpris Kvart publicerar morgondagens kvartspriser eller ett schema redigeras).
        attrs_changed = False
        if entity_id in {
            self.config.get(CONF_PRICE_SENSOR),
            self._sibling_spot_sensor_id,
            self.config.get(CONF_STATUS_SENSOR),
            self.config.get(CONF_TIME_SCHEDULE_ENTITY),
        }:
            old_attrs = old_state.attributes if old_state is not None else {}
            new_attrs = new_state.attributes if new_state is not None else {}
            attrs_changed = old_attrs != new_attrs

        if not state_changed and not attrs_changed:
            return

        if self._debug_logging:
            _LOGGER.debug(
                "Händelse på %s (%s -> %s, attrs_changed=%s). Begär omedelbar refresh.",
                entity_id,
                old_val,
                new_val,
                attrs_changed,
            )
        self.async_trigger_immediate_refresh()

    def _get_internal_switch_on(self, suffix: str) -> bool:
        """Läser aktuellt PÅ/AV-läge för en intern switch-entitet.

        Args:
            suffix: Entitetens suffix.

        Returns:
            True om switchen är PÅ, annars False.
        """
        entity_id = self._internal_entity_ids.get(suffix)
        if entity_id:
            state_obj = self.hass.states.get(entity_id)
            if state_obj is not None and state_obj.state in (STATE_ON, STATE_OFF):
                return state_obj.state == STATE_ON
        getter = self._internal_value_getters.get(suffix)
        if getter is not None:
            return bool(getter())
        return False

    def _get_internal_number_value(self, suffix: str) -> float | None:
        """Läser aktuellt flyttalsvärde från en intern number-entitet (stödjer 0.0 och minusvärden).

        Args:
            suffix: Entitetens suffix.

        Returns:
            Flyttalsvärde, eller None om inget giltigt värde finns.
        """
        entity_id = self._internal_entity_ids.get(suffix)
        if entity_id:
            state_obj = self.hass.states.get(entity_id)
            if state_obj is not None and state_obj.state not in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                try:
                    return float(state_obj.state)
                except (TypeError, ValueError):
                    return None
        getter = self._internal_value_getters.get(suffix)
        if getter is not None:
            val = getter()
            if val is not None:
                try:
                    return float(val)
                except (TypeError, ValueError):
                    return None
        return None

    def _get_internal_select_option(self, suffix: str, default_option: str) -> str:
        """Läser valt alternativ från en intern select-entitet.

        Args:
            suffix: Entitetens suffix.
            default_option: Fallback-alternativ om entiteten inte har ett giltigt tillstånd.

        Returns:
            Vald alternativsträng.
        """
        entity_id = self._internal_entity_ids.get(suffix)
        if entity_id:
            state_obj = self.hass.states.get(entity_id)
            if (
                state_obj is not None
                and state_obj.state
                and state_obj.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            ):
                return state_obj.state
        getter = self._internal_value_getters.get(suffix)
        if getter is not None:
            val = getter()
            if isinstance(val, str) and val:
                return val
        return default_option

    def _get_external_float(self, entity_id: str | None) -> tuple[float | None, bool]:
        """Läser numeriskt värde från en extern sensor defensivt.

        Args:
            entity_id: Entitets-ID att läsa.

        Returns:
            Tupel med (värde_eller_None, är_tillgänglig).
        """
        if not entity_id:
            return None, False
        state_obj = self.hass.states.get(entity_id)
        if state_obj is None or state_obj.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None, False
        try:
            return float(state_obj.state), True
        except (TypeError, ValueError):
            _LOGGER.warning(
                "Kunde inte tolka numeriskt värde '%s' från %s.",
                state_obj.state,
                entity_id,
            )
            return None, False

    def _get_spot_price_in_sek(self) -> tuple[float | None, State | None]:
        """Läser aktuellt elpris från Elpris Kvart-sensorn och omräknar till SEK/kWh.

        Returns:
            Tupel med (pris_i_sek_per_kwh_eller_None, State-objekt_eller_None).
        """
        entity_id = self.config.get(CONF_PRICE_SENSOR)
        if not isinstance(entity_id, str) or not entity_id.strip():
            return None, None
        state_obj = self.hass.states.get(entity_id.strip())
        if state_obj is None or state_obj.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None, state_obj
        try:
            price = float(state_obj.state)
        except (TypeError, ValueError):
            _LOGGER.warning(
                "Kunde inte konvertera elpris '%s' från %s till flyttal.",
                state_obj.state,
                entity_id,
            )
            return None, state_obj

        unit = str(state_obj.attributes.get("unit_of_measurement", "")).lower()
        if "öre" in unit or "/100kwh" in unit:
            price /= 100.0
        elif "mwh" in unit:
            price /= 1000.0
        return price, state_obj

    def _get_cost_price_in_sek(
        self, fallback_spot_price_sek: float | None
    ) -> tuple[float | None, str | None]:
        """Läser aktuellt elpris i SEK/kWh för kostnadsberäkningen.

        Använder CONF_COST_PRICE_SENSOR om användaren valt en särskild kostnadsprissensor,
        annars används den obligatoriska Elpris Kvart-sensorn (CONF_PRICE_SENSOR).

        Args:
            fallback_spot_price_sek: Redan avläst pris i SEK/kWh från CONF_PRICE_SENSOR.

        Returns:
            Tupel med (pris_i_sek_per_kwh_eller_None, använd_entity_id_eller_None).
        """
        cost_entity_id = self.config.get(CONF_COST_PRICE_SENSOR)
        if isinstance(cost_entity_id, str) and cost_entity_id.strip():
            cleaned_id = cost_entity_id.strip()
            state_obj = self.hass.states.get(cleaned_id)
            if state_obj is None or state_obj.state in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                return None, cleaned_id
            try:
                price = float(state_obj.state)
            except (TypeError, ValueError):
                _LOGGER.warning(
                    "Kunde inte tolka kostnadspris '%s' från %s.",
                    state_obj.state,
                    cleaned_id,
                )
                return None, cleaned_id

            unit = str(state_obj.attributes.get("unit_of_measurement", "")).lower()
            if "öre" in unit or "/100kwh" in unit:
                price /= 100.0
            elif "mwh" in unit:
                price /= 1000.0
            return price, cleaned_id

        primary_id = self.config.get(CONF_PRICE_SENSOR)
        cleaned_primary = (
            primary_id.strip()
            if isinstance(primary_id, str) and primary_id.strip()
            else None
        )
        return fallback_spot_price_sek, cleaned_primary

    def _read_charger_power_or_energy(
        self,
    ) -> tuple[str | None, float | None, str | None]:
        """Läser laddboxens effekt- (kW) eller energisensor (kWh) för kostnadsberäkning.

        Identifierar automatiskt om användaren valt en effektsensor (W/kW/MW) eller en
        kumulativ energisensor (Wh/kWh/MWh) via device_class och unit_of_measurement.

        Returns:
            Tupel med ('power' | 'energy' | None, normaliserat_värde_i_kW_eller_kWh, entity_id).
        """
        raw_entity_id = self.config.get(CONF_CHARGER_POWER_ENERGY_SENSOR)
        if not isinstance(raw_entity_id, str) or not raw_entity_id.strip():
            return None, None, None
        cleaned_id = raw_entity_id.strip()
        state_obj = self.hass.states.get(cleaned_id)
        if state_obj is None or state_obj.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None, None, cleaned_id

        try:
            raw_val = float(state_obj.state)
        except (TypeError, ValueError):
            _LOGGER.warning(
                "Kunde inte tolka effekt-/energivärde '%s' från %s.",
                state_obj.state,
                cleaned_id,
            )
            return None, None, cleaned_id

        unit = str(state_obj.attributes.get("unit_of_measurement", "")).strip().lower()
        dev_class = str(state_obj.attributes.get("device_class", "")).strip().lower()

        if dev_class == "energy" or unit in ("wh", "kwh", "mwh") or "wh" in unit:
            if unit == "wh":
                kwh_val = raw_val / 1000.0
            elif unit == "mwh":
                kwh_val = raw_val * 1000.0
            else:
                kwh_val = raw_val
            return "energy", max(0.0, kwh_val), cleaned_id

        if unit == "w":
            kw_val = raw_val / 1000.0
        elif unit == "mw":
            kw_val = raw_val * 1000.0
        else:
            kw_val = raw_val
        return "power", max(0.0, kw_val), cleaned_id

    def _snapshot_last_session_if_nonzero(self, now: datetime) -> None:
        """Sparar undan nyss avslutad laddning i 'Senaste laddningskostnad' före nollställning.

         Sparar endast om faktisk energi (eller kostnad) har registrerats, så att en kort
        i- och urkoppling utan laddning aldrig skriver över föregående natts kostnad.

        Args:
            now: Aktuell UTC-tidpunkt då sessionen avslutas.
        """
        if (
            self._accumulated_session_energy_kwh <= 0.0
            and self._accumulated_session_cost_sek == 0.0
        ):
            return

        self._last_session_cost_sek = round(self._accumulated_session_cost_sek, 4)
        self._last_session_energy_kwh = round(self._accumulated_session_energy_kwh, 3)
        self._last_session_avg_price_sek = (
            round(
                self._accumulated_session_cost_sek
                / self._accumulated_session_energy_kwh,
                4,
            )
            if self._accumulated_session_energy_kwh > 0.0
            else None
        )
        self._last_session_duration_formatted = format_duration_sv(
            self._accumulated_charge_seconds
        )
        self._last_session_ended_at_iso = dt_util.as_local(now).isoformat()
        _LOGGER.info(
            "Sparade avslutad laddningssession: %.2f SEK (%.2f kWh, laddtid %s).",
            self._last_session_cost_sek,
            self._last_session_energy_kwh,
            self._last_session_duration_formatted,
        )

    def _parse_price_periods(self, price_state: State | None) -> list[PricePeriod]:
        """Extraherar alla publicerade kvartspriser (idag + imorgon) från Elpris Kvart i SEK/kWh.

        Args:
            price_state: Tillståndsobjektet för prissensorn.

        Returns:
            Kronologiskt sorterad lista av PricePeriod-objekt i UTC.
        """
        if price_state is None:
            return []

        attrs = price_state.attributes
        sensor_unit_lower = str(attrs.get("unit_of_measurement", "")).lower()
        sensor_is_ore = "öre" in sensor_unit_lower or "/100kwh" in sensor_unit_lower

        # Samla rålistor för idag och imorgon från Elpris Kvart (med stöd för både öre, SEK och påslag)
        # Tupelformat: (rålista, standard_är_öre, extra_påslag_i_sek)
        candidate_sources: list[tuple[Any, bool, float]] = [
            (attrs.get("raw_today"), sensor_is_ore, 0.0),
        ]
        found_tomorrow_on_sensor = False
        for tomorrow_key, force_ore in (
            ("tomorrow_hourly_prices_sek", False),
            ("tomorrow_hourly_prices_ore", True),
            ("raw_tomorrow", sensor_is_ore),
            ("tomorrow", sensor_is_ore),
        ):
            tomorrow_list = attrs.get(tomorrow_key)
            if isinstance(tomorrow_list, list) and tomorrow_list:
                candidate_sources.append((tomorrow_list, force_ore, 0.0))
                found_tomorrow_on_sensor = True
                break

        # Om användaren valt en 'Spotpris + påslag'-sensor i Elpris Kvart saknas morgondagens
        # lista direkt på påslagssensorn – hämta den från syskonsensorn '_spot' + påslaget!
        if not found_tomorrow_on_sensor:
            sibling_id = (
                self._sibling_spot_sensor_id or self._resolve_sibling_spot_sensor_id()
            )
            if sibling_id:
                sibling_state = self.hass.states.get(sibling_id)
                if sibling_state is not None:
                    surcharge_sek = 0.0
                    try:
                        if attrs.get("surcharge_applied_sek") is not None:
                            surcharge_sek = float(attrs["surcharge_applied_sek"])
                        elif attrs.get("surcharge_applied_ore") is not None:
                            surcharge_sek = (
                                float(attrs["surcharge_applied_ore"]) / 100.0
                            )
                    except (TypeError, ValueError):
                        surcharge_sek = 0.0

                    sib_attrs = sibling_state.attributes
                    for tomorrow_key, force_ore in (
                        ("tomorrow_hourly_prices_sek", False),
                        ("tomorrow_hourly_prices_ore", True),
                    ):
                        sib_tomorrow = sib_attrs.get(tomorrow_key)
                        if isinstance(sib_tomorrow, list) and sib_tomorrow:
                            candidate_sources.append(
                                (sib_tomorrow, force_ore, surcharge_sek)
                            )
                            break

        periods_by_start: dict[datetime, PricePeriod] = {}

        for raw_list, default_is_ore, extra_surcharge_sek in candidate_sources:
            if not isinstance(raw_list, list):
                continue
            for item in raw_list:
                if not isinstance(item, dict):
                    continue

                raw_start = item.get("time_start") or item.get("start")
                if raw_start is None:
                    continue
                start_dt = self._coerce_utc_datetime(raw_start)
                if start_dt is None:
                    continue

                raw_end = item.get("time_end") or item.get("end")
                end_dt = (
                    self._coerce_utc_datetime(raw_end) if raw_end is not None else None
                )
                if end_dt is None or end_dt <= start_dt:
                    end_dt = start_dt + timedelta(seconds=QUARTER_DURATION_SECONDS)

                price_sek: float | None = None
                try:
                    if "SEK_per_kWh" in item and item["SEK_per_kWh"] is not None:
                        price_sek = float(item["SEK_per_kWh"])
                    elif "ore_per_kWh" in item and item["ore_per_kWh"] is not None:
                        price_sek = float(item["ore_per_kWh"]) / 100.0
                    elif "value" in item and item["value"] is not None:
                        raw_num = float(item["value"])
                        price_sek = raw_num / 100.0 if default_is_ore else raw_num
                    elif "price" in item and item["price"] is not None:
                        raw_num = float(item["price"])
                        price_sek = raw_num / 100.0 if default_is_ore else raw_num
                except (TypeError, ValueError):
                    continue

                if price_sek is None:
                    continue

                periods_by_start[start_dt] = PricePeriod(
                    period_start=start_dt,
                    period_end=end_dt,
                    price_sek=round(price_sek + extra_surcharge_sek, 6),
                )

        return sorted(periods_by_start.values(), key=lambda p: p.period_start)

    @staticmethod
    def _coerce_utc_datetime(raw_val: Any) -> datetime | None:
        """Konverterar en ISO-sträng eller datetime till timezone-aware UTC datetime.

        Args:
            raw_val: Rått datumvärde från attribut.

        Returns:
            UTC-tidsstämpel eller None om värdet inte är giltigt.
        """
        if isinstance(raw_val, datetime):
            if raw_val.tzinfo is None:
                return dt_util.as_utc(
                    raw_val.replace(tzinfo=dt_util.get_default_time_zone())
                )
            return dt_util.as_utc(raw_val)
        if isinstance(raw_val, str):
            parsed = dt_util.parse_datetime(raw_val)
            if parsed is not None:
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
                return dt_util.as_utc(parsed)
        return None

    def _get_power_watts(self, config_key: str) -> tuple[float | None, bool]:
        """Läser en effektsensor i Watt (med automatisk konvertering från kW).

        Args:
            config_key: Konfigurationsnyckel för effektsensorn.

        Returns:
            Tupel med (effekt_i_watt_eller_None, är_konfigurerad).
        """
        entity_id = self.config.get(config_key)
        if not isinstance(entity_id, str) or not entity_id.strip():
            return None, False
        state_obj = self.hass.states.get(entity_id.strip())
        if state_obj is None or state_obj.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None, True
        try:
            value = float(state_obj.state)
        except (TypeError, ValueError):
            _LOGGER.warning(
                "Kunde inte tolka effektvärde '%s' från %s.",
                state_obj.state,
                entity_id,
            )
            return None, True

        unit = str(state_obj.attributes.get("unit_of_measurement", "")).strip().lower()
        if unit in (UnitOfPower.KILO_WATT.lower(), "kw"):
            return value * 1000.0, True
        return value, True

    def _determine_hw_max_amps(self, status_state: State | None) -> int:
        """Bestämmer laddboxens maximala hårdvaruström i heltals-Ampere (6..32 A).

        Args:
            status_state: Statussensorns State-objekt för eventuell attributläsning.

        Returns:
            Hårdvarans maxström som positivt heltal.
        """
        max_sensor_id = self.config.get(CONF_CHARGER_MAX_CURRENT_LIMIT_SENSOR)
        if isinstance(max_sensor_id, str) and max_sensor_id.strip():
            sensor_val, ok = self._get_external_float(max_sensor_id.strip())
            if ok and sensor_val is not None and sensor_val > 0:
                return max(
                    MIN_CHARGE_CURRENT_A,
                    min(EASEE_MAX_DYNAMIC_CURRENT_A, round(sensor_val)),
                )

        # Fallback: Läs säkrings- och kabelgräns från Easee-statussensorns inbyggda attribut
        if status_state is not None:
            attr_limits: list[int] = []
            for attr_key in (
                "circuit_rated_current",
                "circuit.ratedCurrent",
                "cable_rating",
                "state.cableRating",
            ):
                raw_attr = status_state.attributes.get(attr_key)
                if raw_attr is not None:
                    try:
                        parsed_int = round(float(raw_attr))
                        if parsed_int >= MIN_CHARGE_CURRENT_A:
                            attr_limits.append(parsed_int)
                    except (TypeError, ValueError):
                        continue
            if attr_limits:
                return min(EASEE_MAX_DYNAMIC_CURRENT_A, min(attr_limits))

        return MAX_CHARGE_CURRENT_A_HW_DEFAULT

    def _update_accumulated_charge_time(
        self,
        now: datetime,
        charger_status: str,
        current_cost_price_kr: float | None,
    ) -> None:
        """Uppdaterar paus-tålig aktiv laddtid, energi och elkostnad samt nollställer vid kabel i/ur.

        Energi som förbrukats fram till ett kvartsskifte/prisbyte bokförs alltid till det
        pris som gällde under det föregående tidssteget innan det nya priset tar vid.

        Args:
            now: Aktuell UTC-tidpunkt.
            charger_status: Laddarens normaliserade statussträng.
            current_cost_price_kr: Aktuellt kostnadspris i SEK/kWh eller None.
        """
        # 1. Nollställ åtgärdsminne om laddarens status har bytt tillstånd
        if charger_status != self._previous_charger_status:
            self._last_start_action_for_status = None

        sensor_kind, sensor_val, _ = self._read_charger_power_or_energy()
        effective_prev_price = (
            self._last_cost_price_sek
            if self._last_cost_price_sek is not None
            else current_cost_price_kr
        )

        # 2. Integrera först förfluten tid, energi och kostnad sedan förra mätpunkten
        if self._last_charging_tick_utc is not None:
            delta_sec = max(0.0, (now - self._last_charging_tick_utc).total_seconds())
            self._accumulated_charge_seconds += delta_sec

        if (
            self._last_power_sample_utc is not None
            and self._last_power_sample_was_charging
            and self._last_power_kw > 0.0
        ):
            delta_hours = (
                max(0.0, (now - self._last_power_sample_utc).total_seconds()) / 3600.0
            )
            delta_kwh = self._last_power_kw * delta_hours
            if delta_kwh > 0.0:
                self._accumulated_session_energy_kwh += delta_kwh
                if effective_prev_price is not None:
                    self._accumulated_session_cost_sek += (
                        delta_kwh * effective_prev_price
                    )
        elif (
            sensor_kind == "energy"
            and sensor_val is not None
            and self._last_energy_reading_kwh is not None
            and self._previous_charger_status
            not in (None, *EASEE_STATUS_DISCONNECTED_SET)
        ):
            if sensor_val >= self._last_energy_reading_kwh:
                delta_kwh = sensor_val - self._last_energy_reading_kwh
            else:
                # Hantera Easees återställning av session_energy vid ny laddstart
                delta_kwh = (
                    sensor_val
                    if (
                        charger_status == EASEE_STATUS_CHARGING
                        and 0.0 < sensor_val <= 2.0
                    )
                    else 0.0
                )
            if delta_kwh > 0.0:
                self._accumulated_session_energy_kwh += delta_kwh
                if effective_prev_price is not None:
                    self._accumulated_session_cost_sek += (
                        delta_kwh * effective_prev_price
                    )

        # 3a. Nollställ tid och kostnad när kabeln kopplas ur (spara först Senaste laddningskostnad!)
        if charger_status in EASEE_STATUS_DISCONNECTED_SET:
            self._snapshot_last_session_if_nonzero(now)
            if self._accumulated_charge_seconds > 0.0:
                _LOGGER.info(
                    "Laddkabel frånkopplad – nollställer tid- och kostnadsräknare (var %s).",
                    format_duration_sv(self._accumulated_charge_seconds),
                )
            self._accumulated_charge_seconds = 0.0
            self._accumulated_session_cost_sek = 0.0
            self._accumulated_session_energy_kwh = 0.0
            self._last_charging_tick_utc = None
            self._last_power_sample_utc = None
            self._last_power_kw = 0.0
            self._last_power_sample_was_charging = False
            self._last_energy_reading_kwh = (
                sensor_val if sensor_kind == "energy" else None
            )
            if current_cost_price_kr is not None:
                self._last_cost_price_sek = current_cost_price_kr
            self._charger_paused_by_integration = False
            self._last_sent_dynamic_limit_a = None
            self._last_start_action_for_status = None
            self._last_resume_command_utc = None
            self._last_limit_command_utc = None
            self._last_pause_command_utc = None
            self._resume_dyn_confirmed = False
            self._pause_dyn_confirmed = False
            self._committed_quarter_start = None
            self._last_logged_selected_quarters = None
            self._reset_boost_switch_if_on()
            self._previous_charger_status = charger_status
            return

        # 3b. Nollställ även tid och kostnad vid övergång FRÅN disconnected TILL inkopplat läge
        if (
            self._previous_charger_status in EASEE_STATUS_DISCONNECTED_SET
            and charger_status not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
        ):
            self._snapshot_last_session_if_nonzero(now)
            _LOGGER.info(
                "Ny inkoppling detekterad (%s -> %s) – nollställer tid- och kostnadsräknare.",
                self._previous_charger_status,
                charger_status,
            )
            self._accumulated_charge_seconds = 0.0
            self._accumulated_session_cost_sek = 0.0
            self._accumulated_session_energy_kwh = 0.0
            self._last_power_sample_utc = None
            self._last_power_kw = 0.0
            self._last_power_sample_was_charging = False
            self._last_energy_reading_kwh = (
                sensor_val if sensor_kind == "energy" else None
            )
            self._charger_paused_by_integration = False
            self._last_sent_dynamic_limit_a = None
            self._last_resume_command_utc = None
            self._last_limit_command_utc = None
            self._last_pause_command_utc = None
            self._resume_dyn_confirmed = False
            self._pause_dyn_confirmed = False
            self._committed_quarter_start = None

        # 4. Sätt referensvärden inför NÄSTA tidsintervall (tickar ENBART i status 'charging')
        if charger_status == EASEE_STATUS_CHARGING:
            self._last_charging_tick_utc = now
            self._charger_paused_by_integration = False
            self._last_power_sample_utc = now
            self._last_power_sample_was_charging = sensor_kind == "power"
            self._last_power_kw = (
                sensor_val
                if (sensor_kind == "power" and sensor_val is not None)
                else 0.0
            )
        else:
            self._last_charging_tick_utc = None
            self._last_power_sample_utc = now
            self._last_power_sample_was_charging = False
            self._last_power_kw = 0.0
            if charger_status == EASEE_STATUS_START_CHARGING:
                self._charger_paused_by_integration = False

        if sensor_kind == "energy" and sensor_val is not None:
            self._last_energy_reading_kwh = sensor_val
        if current_cost_price_kr is not None:
            self._last_cost_price_sek = current_cost_price_kr

        self._previous_charger_status = charger_status

    def _reset_boost_switch_if_on(self) -> None:
        """Slår automatiskt AV 'Ladda nu (Boost)' när bilen kopplas ur."""
        if self._boost_switch_ref is not None and self._boost_switch_ref.is_on:
            _LOGGER.info("Återställer 'Ladda nu (Boost)' till AV vid urkoppling.")
            self._boost_switch_ref.reset_from_coordinator()
            return

        boost_entity_id = self._internal_entity_ids.get(
            ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH
        )
        if boost_entity_id and self.hass.states.is_state(boost_entity_id, STATE_ON):
            self.hass.states.async_set(boost_entity_id, STATE_OFF)

    async def _async_get_allowed_schedule_ranges(
        self, schedule_entity_id: str | None
    ) -> dict[int, list[tuple[int, int]]] | None:
        """Hämtar godkända tidsfönster per veckodag (0=måndag..6=söndag) från en schedule-entitet.

        Args:
            schedule_entity_id: Konfigurerat entity_id för tidsschemat eller None.

        Returns:
            Uppslagsverk med sammanslagna tidsintervall i sekunder från midnatt per veckodag,
            eller None om inget veckoschema (t.ex. input_boolean eller inget schema) används.
        """
        if not isinstance(schedule_entity_id, str):
            return None
        cleaned_id = schedule_entity_id.strip()
        if not cleaned_id.startswith("schedule."):
            return None
        if not self.hass.services.has_service("schedule", "get_schedule"):
            return None

        try:
            response = await self.hass.services.async_call(
                "schedule",
                "get_schedule",
                {"entity_id": cleaned_id},
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.debug(
                "Kunde inte läsa veckoschema från %s via schedule.get_schedule: %s",
                cleaned_id,
                err,
            )
            return None

        if not isinstance(response, dict) or cleaned_id not in response:
            return None
        entity_schedule = response[cleaned_id]
        if not isinstance(entity_schedule, dict):
            return None

        allowed_by_weekday: dict[int, list[tuple[int, int]]] = {}
        for day_name, day_idx in WEEKDAY_NAME_TO_INDEX.items():
            raw_blocks = entity_schedule.get(day_name, [])
            parsed_intervals: list[tuple[int, int]] = []
            if isinstance(raw_blocks, list):
                for block in raw_blocks:
                    if not isinstance(block, dict):
                        continue
                    start_sec = _parse_schedule_time_seconds(block.get("from"))
                    end_sec = _parse_schedule_time_seconds(block.get("to"))
                    if (
                        start_sec is not None
                        and end_sec is not None
                        and 0 <= start_sec < end_sec <= SECONDS_PER_DAY
                    ):
                        parsed_intervals.append((start_sec, end_sec))

            # Slå ihop angränsande eller överlappande block på samma veckodag
            parsed_intervals.sort(key=lambda item: item[0])
            merged: list[tuple[int, int]] = []
            for cur_start, cur_end in parsed_intervals:
                if merged and cur_start <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], cur_end))
                else:
                    merged.append((cur_start, cur_end))
            allowed_by_weekday[day_idx] = merged

        return allowed_by_weekday

    @staticmethod
    def _is_period_allowed_by_schedule(
        period: PricePeriod,
        schedule_ranges: dict[int, list[tuple[int, int]]] | None,
    ) -> bool:
        """Kontrollerar att hela prisperioden ligger inom godkända tidsfönster i schemat.

        Args:
            period: Prisperiod att kontrollera (i UTC).
            schedule_ranges: Tillåtna lokala sekundintervall per veckodag eller None.

        Returns:
            True om hela perioden ryms inom godkänt tidsschema (eller inget veckoschema finns).
        """
        if schedule_ranges is None:
            return True
        if period.period_end <= period.period_start:
            return False

        # Kontrollera perioden dygn för dygn i lokal tid (hanterar även midnattspassage korrekt)
        cursor_utc = period.period_start
        while cursor_utc < period.period_end:
            local_cur = dt_util.as_local(cursor_utc)
            next_midnight_local = datetime.combine(
                local_cur.date() + timedelta(days=1),
                time(0, 0),
                tzinfo=local_cur.tzinfo,
            )
            segment_end_utc = min(
                period.period_end, dt_util.as_utc(next_midnight_local)
            )
            if segment_end_utc <= cursor_utc:
                return False

            local_last = dt_util.as_local(segment_end_utc - timedelta(seconds=1))
            start_sec = local_cur.hour * 3600 + local_cur.minute * 60 + local_cur.second
            end_sec = (
                local_last.hour * 3600 + local_last.minute * 60 + local_last.second + 1
            )
            day_windows = schedule_ranges.get(local_cur.weekday(), [])
            if not any(
                w_start <= start_sec and end_sec <= w_end
                for w_start, w_end in day_windows
            ):
                return False

            cursor_utc = segment_end_utc

        return True

    @classmethod
    def _is_period_allowed_by_effective_schedule(
        cls,
        period: PricePeriod,
        *,
        time_schedule_configured: bool,
        time_schedule_active: bool,
        schedule_ranges: dict[int, list[tuple[int, int]]] | None,
    ) -> bool:
        """Kontrollerar strikt (fail-closed) om en kvart tillåts av konfigurerat laddschema.

        Hanterar både veckoscheman (schedule.*) med tidsblock per veckodag och booleanska
        scheman (input_boolean.*) samt skyddar mot att föreslå kvartar om ett konfigurerat
        schema är avstängt eller otillgängligt.

        Args:
            period: Prisperiod att kontrollera (i UTC).
            time_schedule_configured: True om ett laddschema är valt i inställningarna.
            time_schedule_active: True om schemaentiteten är 'on' just nu.
            schedule_ranges: Tillåtna tidsintervall per veckodag från schedule.*, eller None.

        Returns:
            True endast om perioden är tillåten enligt laddschemat (eller inget schema valts).
        """
        if not time_schedule_configured:
            return True
        if schedule_ranges is not None:
            return cls._is_period_allowed_by_schedule(period, schedule_ranges)
        return time_schedule_active

    @staticmethod
    def _resolve_optimization_deadline_utc(
        now: datetime,
        ready_by_time: time | None,
        schedule_ranges: dict[int, list[tuple[int, int]]] | None,
    ) -> datetime | None:
        """Beräknar effektiv sluttidsgräns för kvartsoptimeringen i UTC.

        Om 'Färdig senast' är valt (t.ex. 07:00) används den sluttiden så att flera godkända
        schemafönster före sluttiden kan utnyttjas medan förbjudna tider filtreras bort.
        Om 'Ingen sluttid' är valt begränsas sökningen till slutet av pågående/nästa
        sammanhängande schemafönster så att nattladdning aldrig skjuts upp till nästa kväll.

        Args:
            now: Aktuell UTC-tidpunkt.
            ready_by_time: Vald sluttid i lokal tid eller None ('Ingen sluttid').
            schedule_ranges: Tillåtna sekundintervall per veckodag eller None.

        Returns:
            Sluttid i UTC eller None.
        """
        if ready_by_time is not None:
            return compute_ready_by_deadline_utc(now, ready_by_time)
        return compute_schedule_window_end_utc(now, schedule_ranges)

    def _log_selected_quarters_if_changed(
        self,
        *,
        chronological_selected: list[PricePeriod],
        selected_formatted: list[str],
        remaining_seconds: float,
        max_accepted_price_kr: float,
        has_schedule_filter: bool,
        deadline_utc: datetime | None,
    ) -> None:
        """Loggar de utvalda kvartarna (med sammanhängande block hopslagna) på INFO-nivå när planen ändras.

        Args:
            chronological_selected: Kronologiskt sorterade utvalda kvartar.
            selected_formatted: Läsbara strängar där sammanhängande kvartar slagits ihop från start till slut.
            remaining_seconds: Återstående laddbehov i sekunder.
            max_accepted_price_kr: Inställt pristak i SEK/kWh.
            has_schedule_filter: True om urvalet filtrerats mot ett veckoschema.
            deadline_utc: Beräknad sluttid (Färdig senast / nattfönster) i UTC eller None.
        """
        signature = tuple(p.period_start for p in chronological_selected)
        if signature == self._last_logged_selected_quarters:
            return

        self._last_logged_selected_quarters = signature
        deadline_note = ""
        if deadline_utc is not None:
            local_dl = dt_util.as_local(deadline_utc)
            deadline_note = f", klart senast {local_dl:%Y-%m-%d %H:%M}"

        if chronological_selected:
            schedule_note = (
                "inom godkänt tidsschema och" if has_schedule_filter else "inom"
            )
            _LOGGER.info(
                "Optimering billigaste kvartar: Valde %d kvartar (återstår %s, %s pristak %s kr/kWh%s): %s",
                len(chronological_selected),
                format_duration_sv(remaining_seconds),
                schedule_note,
                format_sek_sv(max_accepted_price_kr),
                deadline_note,
                ", ".join(selected_formatted),
            )
        else:
            _LOGGER.info(
                "Optimering billigaste kvartar: Inga godkända kvartar hittades inom tidsschema och pristak (%s kr/kWh%s).",
                format_sek_sv(max_accepted_price_kr),
                deadline_note,
            )

    def _evaluate_price_time_mode(
        self,
        *,
        now: datetime,
        current_price_kr: float | None,
        max_accepted_price_kr: float | None,
        time_schedule_active: bool,
        schedule_ranges: dict[int, list[tuple[int, int]]] | None,
        optimize_quarters: bool,
        limit_seconds: float | None,
        ready_by_time: time | None,
        price_periods: list[PricePeriod],
    ) -> PriceTimeEvaluation:
        """Utvärderar Pris/Tid-laddning samt prognos för start eller återupptagning.

        Fungerar både med och utan 'Optimera billigaste kvartar', skiljer på första start
        och tillfällig paus under pågående session samt meddelar tydligt om inga kommande
        publicerade priser/tider kommer accepteras.

        Args:
            now: Aktuell UTC-tidpunkt.
            current_price_kr: Aktuellt spotpris i SEK/kWh eller None.
            max_accepted_price_kr: Inställt pristak i SEK/kWh eller None.
            time_schedule_active: True om tidsschemat är PÅ just nu (eller ej konfigurerat).
            schedule_ranges: Godkända tidsfönster per veckodag från schedule.*, eller None.
            optimize_quarters: True om 'Optimera billigaste kvartar' är PÅ.
            limit_seconds: Vald max laddtid i sekunder eller None.
            ready_by_time: Vald sluttid från 'Färdig senast' (lokal tid) eller None.
            price_periods: Publicerade kvartspriser från Elpris Kvart.

        Returns:
            Ett PriceTimeEvaluation-objekt med styrbeslut, förklaring och start-/pausprognos.
        """
        # Vi räknar sessionen som påbörjad/pausad först när faktisk laddning pågått (>= 30 s),
        # så att ett omedelbart avbrutet 2-millisekunders startförsök inte räknas som pågående laddning.
        has_charged = self._accumulated_charge_seconds >= 30.0

        if current_price_kr is None or max_accepted_price_kr is None:
            self._last_logged_selected_quarters = None
            self._committed_quarter_start = None
            return PriceTimeEvaluation(
                should_charge=False,
                reason="Väntar: Elpris saknas",
                planned_start_summary=(
                    "Pausad – elpris saknas" if has_charged else "Okänd – elpris saknas"
                ),
                cheapest_quarters_active=False,
                next_planned_quarter_iso=None,
                planned_start_price_sek=None,
                will_start_or_resume=False,
                selected_quarters=[],
                selected_quarters_count=0,
            )

        # Skyddsspärr: om användaren slår PÅ 'Optimera billigaste kvartar' men har glömt
        # att välja en Max laddtid (1–8 h), starta INTE ooptimerad laddning i tysthet!
        if optimize_quarters and limit_seconds is None:
            self._last_logged_selected_quarters = None
            self._committed_quarter_start = None
            return PriceTimeEvaluation(
                should_charge=False,
                reason="Väntar: Välj Max laddtid (1–8 h) för Optimera billigaste kvartar",
                planned_start_summary="Välj Max laddtid (1–8 h) för kvartsoptimering",
                cheapest_quarters_active=False,
                next_planned_quarter_iso=None,
                planned_start_price_sek=None,
                will_start_or_resume=False,
                selected_quarters=[],
                selected_quarters_count=0,
            )

        # Om vi är utanför tidsschemat och inget framtida veckoschema finns (t.ex. en avstängd
        # input_boolean), vet vi inte när schemat slås på igen.
        if not time_schedule_active and schedule_ranges is None:
            self._last_logged_selected_quarters = None
            self._committed_quarter_start = None
            return PriceTimeEvaluation(
                should_charge=False,
                reason=(
                    "Pausad: Utanför tidsschema"
                    if has_charged
                    else "Väntar: Utanför tidsschema"
                ),
                planned_start_summary=(
                    "Pausad – tidsschema är avstängt"
                    if has_charged
                    else "Startar ej – tidsschema avstängt"
                ),
                cheapest_quarters_active=False,
                next_planned_quarter_iso=None,
                planned_start_price_sek=None,
                will_start_or_resume=False,
                selected_quarters=[],
                selected_quarters_count=0,
            )

        future_or_current_periods = [p for p in price_periods if p.period_end > now]
        future_periods = [p for p in price_periods if p.period_start > now]
        has_published_forecast = bool(future_or_current_periods)
        quarter_plan_computed = (
            optimize_quarters
            and limit_seconds is not None
            and bool(future_or_current_periods)
        )

        selected_starts: set[datetime] = set()
        selected_quarters_formatted: list[str] = []
        selected_count = 0
        current_period: PricePeriod | None = None
        next_target: PricePeriod | None = None
        effective_deadline_utc: datetime | None = None

        if quarter_plan_computed and limit_seconds is not None:
            remaining_seconds = max(
                0.0, limit_seconds - self._accumulated_charge_seconds
            )
            current_period = next(
                (
                    p
                    for p in future_or_current_periods
                    if p.period_start <= now < p.period_end
                ),
                None,
            )

            # Beräkna sluttidsgräns utifrån 'Färdig senast' (eller aktuellt nattschemafönster
            # vid 'Ingen sluttid' så optimeringen aldrig hoppar över till nästa kväll).
            effective_deadline_utc = self._resolve_optimization_deadline_utc(
                now, ready_by_time, schedule_ranges
            )

            # Filtrera bort kvartar över det hårda pristaket, utanför tidsschemat OCH efter sluttidsgränsen!
            eligible_periods = [
                p
                for p in future_or_current_periods
                if p.price_sek <= max_accepted_price_kr
                and self._is_period_allowed_by_schedule(p, schedule_ranges)
                and (
                    effective_deadline_utc is None
                    or p.period_end <= effective_deadline_utc
                )
            ]
            eligible_by_start = {p.period_start: p for p in eligible_periods}

            # Välj de billigaste godkända kvartarna baserat på faktisk återstående leveranskapacitet
            # (så att t.ex. en inkoppling kl. 22:12 med bara 3 min kvar i kvarten inte räknas som 15 min),
            # och håll en redan påbörjad godkänd kvart låst kvartstiden ut för att undvika reläfladder.
            selected_periods: list[PricePeriod] = []
            covered_seconds = 0.0
            if (
                self._committed_quarter_start is not None
                and current_period is not None
                and current_period.period_start == self._committed_quarter_start
                and current_period.period_start in eligible_by_start
                and time_schedule_active
                and current_price_kr <= max_accepted_price_kr
            ):
                selected_periods.append(current_period)
                covered_seconds += max(
                    0.0, (current_period.period_end - now).total_seconds()
                )
            else:
                self._committed_quarter_start = None

            sorted_eligible = sorted(
                eligible_periods,
                key=lambda p: (round(p.price_sek, 6), p.period_start),
            )
            for candidate in sorted_eligible:
                if covered_seconds >= remaining_seconds and selected_periods:
                    break
                if (
                    selected_periods
                    and candidate.period_start == selected_periods[0].period_start
                ):
                    continue
                deliverable = max(
                    0.0,
                    (
                        candidate.period_end - max(now, candidate.period_start)
                    ).total_seconds(),
                )
                if deliverable <= 0.0:
                    continue
                selected_periods.append(candidate)
                covered_seconds += deliverable

            chronological_selected = sorted(
                selected_periods,
                key=lambda p: p.period_start,
            )
            selected_count = len(chronological_selected)
            selected_starts = {p.period_start for p in chronological_selected}
            selected_quarters_formatted = format_contiguous_price_periods_sv(
                chronological_selected
            )

            self._log_selected_quarters_if_changed(
                chronological_selected=chronological_selected,
                selected_formatted=selected_quarters_formatted,
                remaining_seconds=remaining_seconds,
                max_accepted_price_kr=max_accepted_price_kr,
                has_schedule_filter=schedule_ranges is not None,
                deadline_utc=effective_deadline_utc,
            )

            next_target = min(
                (p for p in chronological_selected if p.period_start > now),
                key=lambda p: p.period_start,
                default=None,
            )
        else:
            self._last_logged_selected_quarters = None
            self._committed_quarter_start = None
            # Även UTAN kvartsoptimering söker vi fram första kommande kvart som är
            # både under pristaket och inom godkänt tidsschema!
            next_target = next(
                (
                    p
                    for p in future_periods
                    if p.price_sek <= max_accepted_price_kr
                    and self._is_period_allowed_by_schedule(p, schedule_ranges)
                ),
                None,
            )

        next_iso = (
            dt_util.as_local(next_target.period_start).isoformat()
            if next_target is not None
            else None
        )
        next_price = (
            round(next_target.price_sek, 4) if next_target is not None else None
        )

        # 1. Utanför godkänt tidsschema just nu: ladda ALDRIG nu, visa när den startar/fortsätter
        if not time_schedule_active:
            if next_target is not None:
                when_cap = format_relative_time_sv(
                    now, next_target.period_start, capitalize=True
                )
                when_low = format_relative_time_sv(
                    now, next_target.period_start, capitalize=False
                )
                p_str = format_sek_sv(next_target.price_sek)
                if has_charged:
                    planned_text = (
                        f"Pausad – väntar in {when_low} för fortsatt laddning ({p_str} kr/kWh)"
                        if quarter_plan_computed
                        else f"Pausad – förväntas fortsätta {when_low} ({p_str} kr/kWh)"
                    )
                    reason_text = (
                        f"Pausad: Utanför tidsschema – förväntas fortsätta "
                        f"{when_low} ({p_str} kr/kWh)"
                    )
                else:
                    planned_text = f"Beräknad start: {when_cap} ({p_str} kr/kWh)"
                    reason_text = (
                        f"Väntar: Utanför tidsschema – beräknad start "
                        f"{when_low} ({p_str} kr/kWh)"
                    )
                return PriceTimeEvaluation(
                    should_charge=False,
                    reason=reason_text,
                    planned_start_summary=planned_text,
                    cheapest_quarters_active=quarter_plan_computed,
                    next_planned_quarter_iso=next_iso,
                    planned_start_price_sek=next_price,
                    will_start_or_resume=True,
                    selected_quarters=selected_quarters_formatted,
                    selected_quarters_count=selected_count,
                    optimization_deadline_utc=effective_deadline_utc,
                    selected_start_utcs=frozenset(selected_starts),
                )

            if has_published_forecast:
                planned_no = (
                    "Pausad – återupptas ej (inget godkänt pris/tid)"
                    if has_charged
                    else "Startar ej – inget godkänt pris/tid i prognos"
                )
                reason_no = (
                    "Pausad: Utanför tidsschema – återupptas ej i publicerade priser"
                    if has_charged
                    else "Väntar: Utanför tidsschema – startar ej i publicerade priser"
                )
            else:
                planned_no = (
                    "Pausad – utanför tidsschema"
                    if has_charged
                    else "Väntar på godkänt tidsschema"
                )
                reason_no = (
                    "Pausad: Utanför tidsschema"
                    if has_charged
                    else "Väntar: Utanför tidsschema"
                )
            return PriceTimeEvaluation(
                should_charge=False,
                reason=reason_no,
                planned_start_summary=planned_no,
                cheapest_quarters_active=quarter_plan_computed,
                next_planned_quarter_iso=None,
                planned_start_price_sek=None,
                will_start_or_resume=False,
                selected_quarters=selected_quarters_formatted,
                selected_quarters_count=selected_count,
                optimization_deadline_utc=effective_deadline_utc,
                selected_start_utcs=frozenset(selected_starts),
            )

        # 2. Stenhårt pristak: ladda ALDRIG om aktuellt elpris överstiger Max elpris!
        if current_price_kr > max_accepted_price_kr:
            price_cmp = (
                f"{format_sek_sv(current_price_kr)} > "
                f"{format_sek_sv(max_accepted_price_kr)} kr/kWh"
            )
            if next_target is not None:
                when_cap = format_relative_time_sv(
                    now, next_target.period_start, capitalize=True
                )
                when_low = format_relative_time_sv(
                    now, next_target.period_start, capitalize=False
                )
                p_str = format_sek_sv(next_target.price_sek)
                if has_charged:
                    planned_text = (
                        f"Pausad – förväntas fortsätta {when_low} ({p_str} kr/kWh)"
                    )
                    reason_text = (
                        f"Pausad: Elpris för högt ({price_cmp}) – "
                        f"förväntas fortsätta {when_low} ({p_str} kr/kWh)"
                    )
                else:
                    planned_text = f"Beräknad start: {when_cap} ({p_str} kr/kWh)"
                    reason_text = (
                        f"Väntar: Elpris för högt ({price_cmp}) – "
                        f"beräknad start {when_low} ({p_str} kr/kWh)"
                    )
                return PriceTimeEvaluation(
                    should_charge=False,
                    reason=reason_text,
                    planned_start_summary=planned_text,
                    cheapest_quarters_active=quarter_plan_computed,
                    next_planned_quarter_iso=next_iso,
                    planned_start_price_sek=next_price,
                    will_start_or_resume=True,
                    selected_quarters=selected_quarters_formatted,
                    selected_quarters_count=selected_count,
                    optimization_deadline_utc=effective_deadline_utc,
                    selected_start_utcs=frozenset(selected_starts),
                )

            if has_published_forecast:
                planned_no = (
                    "Pausad – återupptas ej (inget godkänt pris/tid)"
                    if has_charged
                    else "Startar ej – inget godkänt pris/tid i prognos"
                )
                reason_no = (
                    f"Pausad: Elpris för högt ({price_cmp}) – återupptas ej i publicerade priser"
                    if has_charged
                    else f"Väntar: Elpris för högt ({price_cmp}) – startar ej i publicerade priser"
                )
            else:
                planned_no = (
                    "Pausad – elpris för högt (inväntar prisprognos)"
                    if has_charged
                    else "Elpris för högt – inväntar prisprognos"
                )
                reason_no = (
                    f"Pausad: Elpris för högt ({price_cmp})"
                    if has_charged
                    else f"Väntar: Elpris för högt ({price_cmp})"
                )
            return PriceTimeEvaluation(
                should_charge=False,
                reason=reason_no,
                planned_start_summary=planned_no,
                cheapest_quarters_active=quarter_plan_computed,
                next_planned_quarter_iso=None,
                planned_start_price_sek=None,
                will_start_or_resume=False,
                selected_quarters=selected_quarters_formatted,
                selected_quarters_count=selected_count,
                optimization_deadline_utc=effective_deadline_utc,
                selected_start_utcs=frozenset(selected_starts),
            )

        # 3. Kvartsoptimering aktiv (och pris <= pristak samt tidsschema PÅ)
        if quarter_plan_computed:
            if (
                current_period is not None
                and current_period.period_start in selected_starts
            ):
                self._committed_quarter_start = current_period.period_start
                return PriceTimeEvaluation(
                    should_charge=True,
                    reason=(
                        f"Laddar: Optimering billigaste kvart "
                        f"({format_sek_sv(current_price_kr)} <= {format_sek_sv(max_accepted_price_kr)} kr/kWh)"
                    ),
                    planned_start_summary="Laddar nu",
                    cheapest_quarters_active=True,
                    next_planned_quarter_iso=next_iso,
                    planned_start_price_sek=next_price,
                    will_start_or_resume=True,
                    selected_quarters=selected_quarters_formatted,
                    selected_quarters_count=selected_count,
                    optimization_deadline_utc=effective_deadline_utc,
                    selected_start_utcs=frozenset(selected_starts),
                )

            if next_target is not None:
                when_cap = format_relative_time_sv(
                    now, next_target.period_start, capitalize=True
                )
                when_low = format_relative_time_sv(
                    now, next_target.period_start, capitalize=False
                )
                p_str = format_sek_sv(next_target.price_sek)
                if has_charged:
                    planned_text = f"Pausad – väntar in {when_low} för fortsatt laddning ({p_str} kr/kWh)"
                    reason_text = f"Pausad: Väntar in {when_low} för fortsatt laddning ({p_str} kr/kWh)"
                else:
                    planned_text = f"Beräknad start: {when_cap} ({p_str} kr/kWh)"
                    reason_text = f"Väntar på billigare kvart – beräknad start {when_low} ({p_str} kr/kWh)"
                return PriceTimeEvaluation(
                    should_charge=False,
                    reason=reason_text,
                    planned_start_summary=planned_text,
                    cheapest_quarters_active=True,
                    next_planned_quarter_iso=next_iso,
                    planned_start_price_sek=next_price,
                    will_start_or_resume=True,
                    selected_quarters=selected_quarters_formatted,
                    selected_quarters_count=selected_count,
                    optimization_deadline_utc=effective_deadline_utc,
                    selected_start_utcs=frozenset(selected_starts),
                )

            return PriceTimeEvaluation(
                should_charge=False,
                reason=(
                    "Pausad: Återupptas ej – inga godkända kvartar under pristaket"
                    if has_charged
                    else "Väntar: Startar ej – inga godkända kvartar under pristaket"
                ),
                planned_start_summary=(
                    "Pausad – återupptas ej (inga godkända kvartar)"
                    if has_charged
                    else "Startar ej – inget godkänt pris/tid i prognos"
                ),
                cheapest_quarters_active=True,
                next_planned_quarter_iso=None,
                planned_start_price_sek=None,
                will_start_or_resume=False,
                selected_quarters=selected_quarters_formatted,
                selected_quarters_count=selected_count,
                optimization_deadline_utc=effective_deadline_utc,
            )

        # 4. Klassisk Pris/Tid-styrning (aktuellt pris <= pristaket och tidsschema PÅ) -> Ladda nu!
        return PriceTimeEvaluation(
            should_charge=True,
            reason=(
                f"Laddar: Smart laddning "
                f"({format_sek_sv(current_price_kr)} <= {format_sek_sv(max_accepted_price_kr)} kr/kWh)"
            ),
            planned_start_summary="Laddar nu",
            cheapest_quarters_active=False,
            next_planned_quarter_iso=None,
            planned_start_price_sek=None,
            will_start_or_resume=True,
            selected_quarters=[],
            selected_quarters_count=0,
        )

    def _compute_preview_selected_quarters(
        self,
        *,
        now: datetime,
        price_periods: list[PricePeriod],
        max_accepted_price_kr: float | None,
        time_schedule_configured: bool,
        time_schedule_active: bool,
        schedule_ranges: dict[int, list[tuple[int, int]]] | None,
        limit_seconds: float | None,
        ready_by_time: time | None,
    ) -> tuple[frozenset[datetime], list[str], int]:
        """Beräknar förhandsvisning av utvalda billigaste kvartar för prisgrafen även när bilen är urkopplad.

        Påverkar aldrig styrbeslut eller loggar, utan gör att användaren direkt i prisgrafen ser
        vilka kvartar som väljs så fort 'Billigaste kvartar' och en 'Max laddtid' (1–8 h) är valda.
        Föreslår ALDRIG kvartar på tider som laddschemat inte tillåter.

        Args:
            now: Aktuell UTC-tidpunkt.
            price_periods: Publicerade kvartspriser i UTC.
            max_accepted_price_kr: Inställt pristak i SEK/kWh eller None.
            time_schedule_configured: True om ett laddschema är konfigurerat.
            time_schedule_active: True om schemaentiteten är 'on' just nu.
            schedule_ranges: Godkända tidsfönster per veckodag eller None.
            limit_seconds: Vald max laddtid i sekunder eller None.
            ready_by_time: Vald sluttid från 'Färdig senast' eller None.

        Returns:
            Tupel med (valda_starttider_utc, formaterade_kvartsblock, antal_kvartar).
        """
        if limit_seconds is None or max_accepted_price_kr is None:
            return frozenset(), [], 0
        if (
            time_schedule_configured
            and schedule_ranges is None
            and not time_schedule_active
        ):
            return frozenset(), [], 0

        remaining_seconds = max(0.0, limit_seconds - self._accumulated_charge_seconds)
        if remaining_seconds <= 0.0:
            return frozenset(), [], 0

        future_or_current = [p for p in price_periods if p.period_end > now]
        if not future_or_current:
            return frozenset(), [], 0

        effective_deadline_utc = self._resolve_optimization_deadline_utc(
            now, ready_by_time, schedule_ranges
        )

        eligible_periods = [
            p
            for p in future_or_current
            if p.price_sek <= max_accepted_price_kr
            and self._is_period_allowed_by_effective_schedule(
                p,
                time_schedule_configured=time_schedule_configured,
                time_schedule_active=time_schedule_active,
                schedule_ranges=schedule_ranges,
            )
            and (
                effective_deadline_utc is None or p.period_end <= effective_deadline_utc
            )
        ]
        sorted_eligible = sorted(
            eligible_periods,
            key=lambda p: (round(p.price_sek, 6), p.period_start),
        )
        selected_periods: list[PricePeriod] = []
        covered_seconds = 0.0
        for candidate in sorted_eligible:
            if covered_seconds >= remaining_seconds and selected_periods:
                break
            deliverable = max(
                0.0,
                (
                    candidate.period_end - max(now, candidate.period_start)
                ).total_seconds(),
            )
            if deliverable <= 0.0:
                continue
            selected_periods.append(candidate)
            covered_seconds += deliverable

        chronological = sorted(selected_periods, key=lambda p: p.period_start)
        return (
            frozenset(p.period_start for p in chronological),
            format_contiguous_price_periods_sv(chronological),
            len(chronological),
        )

    def _build_price_chart_quarters(
        self,
        *,
        now: datetime,
        price_periods: list[PricePeriod],
        max_accepted_price_kr: float | None,
        time_schedule_configured: bool,
        time_schedule_active: bool,
        schedule_ranges: dict[int, list[tuple[int, int]]] | None,
        optimize_quarters_enabled: bool,
        selected_start_utcs: frozenset[datetime],
    ) -> list[dict[str, Any]]:
        """Bygger kompakt stapeldata från innevarande kvart ('klockan nu') till sista nedladdade priset.

        Args:
            now: Aktuell UTC-tidpunkt.
            price_periods: Alla publicerade kvartspriser i UTC från Elpris Kvart.
            max_accepted_price_kr: Aktuellt pristak i SEK/kWh eller None.
            time_schedule_configured: True om ett laddschema är konfigurerat.
            time_schedule_active: True om schemaentiteten är 'on' just nu.
            schedule_ranges: Godkända tidsfönster per veckodag eller None.
            optimize_quarters_enabled: True endast när 'Billigaste kvartar' är PÅ.
            selected_start_utcs: Starttider i UTC för utvalda billigaste kvartar.

        Returns:
            Kronologisk lista av alla återstående publicerade kvartar från nu och framåt.
        """
        upcoming = [p for p in price_periods if p.period_end > now]
        if not upcoming:
            return []

        local_today = dt_util.as_local(now).date()
        bars: list[dict[str, Any]] = []
        for period in upcoming:
            local_start = dt_util.as_local(period.period_start)
            local_end = dt_util.as_local(period.period_end)
            day_diff = (local_start.date() - local_today).days
            if day_diff == 0:
                day_label = "Idag"
            elif day_diff == 1:
                day_label = "Imorgon"
            else:
                day_label = f"{local_start:%Y-%m-%d}"

            allowed_by_sched = self._is_period_allowed_by_effective_schedule(
                period,
                time_schedule_configured=time_schedule_configured,
                time_schedule_active=time_schedule_active,
                schedule_ranges=schedule_ranges,
            )
            within_cap = (
                max_accepted_price_kr is not None
                and period.price_sek <= max_accepted_price_kr
            )
            # Säkerhetsspärr: en kvart utanför schemat kan ALDRIG markeras som utvald!
            is_selected = bool(
                optimize_quarters_enabled
                and allowed_by_sched
                and period.period_start in selected_start_utcs
            )
            is_now = period.period_start <= now < period.period_end
            flags = (
                (1 if is_selected else 0)
                | (2 if (allowed_by_sched and within_cap) else 0)
                | (4 if allowed_by_sched else 0)
                | (8 if is_now else 0)
            )
            bar_item: dict[str, Any] = {
                "t": f"{local_start:%H:%M}",
                "e": f"{local_end:%H:%M}",
                "day": day_label,
                "p": round(period.price_sek, 3),
                "f": flags,
            }
            if is_selected:
                bar_item["sel"] = True
            bars.append(bar_item)
        return bars

    def _evaluate_solar_mode(self, hw_max_amps: int) -> tuple[bool, int, str]:
        """Beräknar tillgänglig solenergiladdström i heltals-Ampere.

        Args:
            hw_max_amps: Laddboxens maximala hårdvaruström i Ampere.

        Returns:
            Tupel med (ska_ladda, målström_i_ampere, beslutsorsak).
        """
        solar_w, _ = self._get_power_watts(CONF_SOLAR_PRODUCTION_SENSOR)
        house_w, house_configured = self._get_power_watts(CONF_HOUSE_POWER_SENSOR)

        buffer_val = self._get_internal_number_value(
            ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER
        )
        solar_buffer_w = (
            buffer_val if buffer_val is not None else DEFAULT_SOLAR_BUFFER_W
        )

        min_solar_val = self._get_internal_number_value(
            ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER
        )
        min_solar_amps = round(
            min_solar_val if min_solar_val is not None else DEFAULT_MIN_SOLAR_CURRENT_A
        )

        if solar_w is None or (house_configured and house_w is None):
            return False, 0, "Väntar: Effektsensor för solenergi saknar värde"

        net_surplus_w = (
            solar_w - (house_w if house_w is not None else 0.0) - solar_buffer_w
        )
        calculated_amps = math.floor(
            max(0.0, net_surplus_w) / (PHASES * VOLTAGE_PHASE_NEUTRAL)
        )

        if calculated_amps >= min_solar_amps:
            clamped_amps = max(
                min_solar_amps,
                min(calculated_amps, hw_max_amps, EASEE_MAX_DYNAMIC_CURRENT_A),
            )
            return True, clamped_amps, f"Laddar: Solenergi ({clamped_amps} A)"

        return (
            False,
            0,
            f"Väntar: Otillräckligt solöverskott ({calculated_amps} < {min_solar_amps} A)",
        )

    async def _async_call_easee_service(
        self, service_name: str, service_data: dict[str, Any]
    ) -> bool:
        """Anropar en tjänst i nordicopen/easee_hass med blocking=True och felhantering.

        Args:
            service_name: Namnet på Easee-tjänsten ('action_command' eller 'set_charger_dynamic_limit').
            service_data: Tjänstedata (inklusive device_id).

        Returns:
            True om anropet genomfördes utan undantag, annars False.
        """
        if not self.hass.services.has_service(EASEE_DOMAIN, service_name):
            _LOGGER.warning(
                "Easee-tjänsten %s.%s är inte registrerad i Home Assistant just nu.",
                EASEE_DOMAIN,
                service_name,
            )
            return False

        try:
            await self.hass.services.async_call(
                EASEE_DOMAIN,
                service_name,
                service_data,
                blocking=True,
            )
            return True
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Misslyckades att anropa %s.%s med %s: %s",
                EASEE_DOMAIN,
                service_name,
                service_data,
                err,
            )
            return False

    async def _control_easee_charger(
        self,
        *,
        should_charge: bool,
        target_amps: int,
        charger_status: str,
        reason: str,
    ) -> None:
        """Skickar korrekta kommandon till Easee enligt nordicopen/easee_hass-specifikationen.

        Args:
            should_charge: True om laddning ska tillåtas/startas, False om laddning ska pausas.
            target_amps: Önskad dynamisk laddström i heltals-Ampere (0..32).
            charger_status: Laddarens aktuella normaliserade statussträng.
            reason: Svensk beskrivning av aktuellt styrbeslut.
        """
        # Respektera laddboxens huvudströmbrytare som hård säkerhetsbrytare (kill-switch)
        if not self.charger_main_switch_state:
            return

        charger_device_id = self.config.get(CONF_CHARGER_DEVICE)
        if not charger_device_id:
            return

        dyn_sensor_id = self.config.get(CONF_CHARGER_DYNAMIC_CURRENT_SENSOR)
        current_dyn_limit: float | None = None
        if isinstance(dyn_sensor_id, str) and dyn_sensor_id.strip():
            current_dyn_limit, _ = self._get_external_float(dyn_sensor_id.strip())

        now_utc = self.last_update_time

        if should_charge:
            self._last_pause_command_utc = None
            self._pause_dyn_confirmed = False

            # Skicka ALDRIG start/resume om bilen är frånkopplad, i felläge, under auth eller färdigladdad
            if (
                charger_status in EASEE_STATUS_DISCONNECTED_SET
                or charger_status in EASEE_STATUS_ERROR_OFFLINE_SET
                or charger_status in EASEE_STATUS_COMPLETED_SET
                or charger_status in EASEE_STATUS_AUTH_PENDING_SET
            ):
                return

            clamped_int_amps = max(
                0, min(EASEE_MAX_DYNAMIC_CURRENT_A, int(target_amps))
            )
            if (
                current_dyn_limit is not None
                and current_dyn_limit >= MIN_CHARGE_CURRENT_A
            ):
                self._resume_dyn_confirmed = True

            # 1. Skicka eventuellt action_command FÖRST (eftersom Easees 'resume_charging'
            #    återställer dynamicChargerCurrent till 32 A i molnet!).
            action_to_send: str | None = None
            if charger_status in EASEE_STATUS_AUTH_REQUIRED_SET:
                if self._last_start_action_for_status != charger_status:
                    action_to_send = EASEE_ACTION_START
            elif charger_status == EASEE_STATUS_AWAITING_SCHEDULED_START:
                if self._last_start_action_for_status != charger_status:
                    action_to_send = EASEE_ACTION_OVERRIDE_SCHEDULE
            elif charger_status in EASEE_STATUS_PAUSED_AWAITING_SET:
                resume_grace_expired = (
                    self._last_resume_command_utc is None
                    or (now_utc - self._last_resume_command_utc).total_seconds()
                    >= SIGNALR_ECHO_GRACE_SECONDS
                )
                externally_zeroed = (
                    current_dyn_limit is not None
                    and current_dyn_limit < MIN_CHARGE_CURRENT_A
                    and (self._resume_dyn_confirmed or resume_grace_expired)
                )
                if (
                    self._last_start_action_for_status != charger_status
                    or externally_zeroed
                ):
                    action_to_send = EASEE_ACTION_RESUME
            elif (
                charger_status in EASEE_STATUS_PASSIVE_READY_SET
                or charger_status in EASEE_STATUS_CHARGING_SET
            ):
                # I ready_to_charge, awaiting_load_balancing, paused_due_to_equalizer och charging
                # skickas INGET action_command (förhindrar BadRequestException och Equalizer-krock).
                self._charger_paused_by_integration = False

            action_reset_limit_to_32 = False
            if action_to_send is not None:
                _LOGGER.info(
                    "Skickar Easee action_command '%s' för status '%s' (%s).",
                    action_to_send,
                    charger_status,
                    reason,
                )
                if await self._async_call_easee_service(
                    EASEE_SERVICE_ACTION_COMMAND,
                    {
                        "device_id": charger_device_id,
                        "action_command": action_to_send,
                    },
                ):
                    self._charger_paused_by_integration = False
                    self._last_start_action_for_status = charger_status
                    self._last_resume_command_utc = now_utc
                    self._resume_dyn_confirmed = (
                        current_dyn_limit is not None
                        and current_dyn_limit >= MIN_CHARGE_CURRENT_A
                    )
                    if action_to_send == EASEE_ACTION_RESUME:
                        action_reset_limit_to_32 = True

            # 2. Sätt därefter dynamisk strömgräns (så att en ev. 32A-reset från resume skrivs över direkt)
            limit_grace_expired = (
                self._last_limit_command_utc is None
                or (now_utc - self._last_limit_command_utc).total_seconds()
                >= SIGNALR_ECHO_GRACE_SECONDS
            )
            if action_reset_limit_to_32:
                needs_limit_update = clamped_int_amps != EASEE_MAX_DYNAMIC_CURRENT_A
            elif self._last_sent_dynamic_limit_a != clamped_int_amps:
                needs_limit_update = True
            elif current_dyn_limit is not None:
                needs_limit_update = round(current_dyn_limit) != clamped_int_amps and (
                    self._resume_dyn_confirmed or limit_grace_expired
                )
            else:
                needs_limit_update = False

            if needs_limit_update:
                _LOGGER.info(
                    "Sätter Easee dynamisk laddström till %d A (%s).",
                    clamped_int_amps,
                    reason,
                )
                if await self._async_call_easee_service(
                    EASEE_SERVICE_SET_DYNAMIC_CURRENT,
                    {
                        "device_id": charger_device_id,
                        "current": clamped_int_amps,
                    },
                ):
                    self._last_sent_dynamic_limit_a = clamped_int_amps
                    self._last_limit_command_utc = now_utc
            elif action_reset_limit_to_32:
                self._last_sent_dynamic_limit_a = EASEE_MAX_DYNAMIC_CURRENT_A
                self._last_limit_command_utc = now_utc

            if self.session_start_time_utc is None:
                self.session_start_time_utc = dt_util.utcnow()
            return

        # should_charge == False: Nollställ start-minne och pausa aktiv/nyinkopplad laddare direkt
        self._last_start_action_for_status = None
        self._last_resume_command_utc = None
        self._resume_dyn_confirmed = False
        self._committed_quarter_start = None
        if current_dyn_limit is not None and current_dyn_limit < MIN_CHARGE_CURRENT_A:
            self._pause_dyn_confirmed = True
            self._charger_paused_by_integration = True

        should_send_pause = False
        if charger_status in {
            EASEE_STATUS_CHARGING,
            EASEE_STATUS_START_CHARGING,
            EASEE_STATUS_READY_TO_CHARGE_STR,
        }:
            should_send_pause = True
        elif charger_status in {EASEE_STATUS_AWAITING_START, "awaiting_smart_start"}:
            if current_dyn_limit is not None:
                if current_dyn_limit >= MIN_CHARGE_CURRENT_A:
                    pause_grace_expired = (
                        self._last_pause_command_utc is None
                        or (now_utc - self._last_pause_command_utc).total_seconds()
                        >= SIGNALR_ECHO_GRACE_SECONDS
                    )
                    if (
                        not self._charger_paused_by_integration
                        or self._pause_dyn_confirmed
                        or pause_grace_expired
                    ):
                        should_send_pause = True
            elif not self._charger_paused_by_integration:
                should_send_pause = True

        if should_send_pause:
            _LOGGER.info(
                "Pausar Easee-laddning med 'pause' (status=%s, orsak='%s').",
                charger_status,
                reason,
            )
            if await self._async_call_easee_service(
                EASEE_SERVICE_ACTION_COMMAND,
                {
                    "device_id": charger_device_id,
                    "action_command": EASEE_ACTION_PAUSE,
                },
            ):
                self._charger_paused_by_integration = True
                self._last_sent_dynamic_limit_a = None
                self._last_pause_command_utc = now_utc
                self._pause_dyn_confirmed = (
                    current_dyn_limit is not None
                    and current_dyn_limit < MIN_CHARGE_CURRENT_A
                )

        if self.session_start_time_utc is not None:
            self.session_start_time_utc = None

    async def _async_update_data(self) -> dict[str, Any]:
        """Utvärderar samtliga sensorer, tidräknare och regler samt styr Easee-laddaren.

        Returns:
            Uppslagsverk med aktuell styrstatus och diagnostiska attribut för sensorerna.
        """
        self.config = {**self.entry.data, **self.entry.options}
        self._debug_logging = bool(self.config.get(CONF_DEBUG_LOGGING, False))
        self._resolve_missing_internal_entity_ids()

        now = dt_util.utcnow()

        # Läs laddarens statussensor
        status_sensor_id = self.config.get(CONF_STATUS_SENSOR)
        status_state = (
            self.hass.states.get(status_sensor_id.strip())
            if isinstance(status_sensor_id, str) and status_sensor_id.strip()
            else None
        )
        charger_status = (
            status_state.state.strip().lower()
            if status_state is not None and isinstance(status_state.state, str)
            else STATE_UNKNOWN
        )

        # Läs aktuellt styrpris och kostnadspris FÖRE tids-/kostnadsuppdatering
        current_price_kr, price_state = self._get_spot_price_in_sek()
        current_cost_price_kr, cost_price_entity_id = self._get_cost_price_in_sek(
            current_price_kr
        )
        _, _, power_energy_entity_id = self._read_charger_power_or_energy()

        # Uppdatera aktiv laddtids- och kostnadsräknare (och hantera nollställning vid kabel i / kabel ur)
        self._update_accumulated_charge_time(now, charger_status, current_cost_price_kr)

        # Läs laddboxens huvudströmbrytare (kill-switch)
        main_switch_id = self.config.get(CONF_CHARGER_ENABLED_SWITCH_ID)
        main_switch_state = (
            self.hass.states.get(main_switch_id.strip())
            if isinstance(main_switch_id, str) and main_switch_id.strip()
            else None
        )
        self.charger_main_switch_state = (
            main_switch_state.state == STATE_ON
            if main_switch_state is not None
            else True
        )

        # Läs interna reglage
        smart_enabled = self._get_internal_switch_on(
            ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH
        )
        boost_enabled = self._get_internal_switch_on(
            ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH
        )
        optimize_quarters_enabled = self._get_internal_switch_on(
            ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH
        )
        solar_enabled = (
            self._get_internal_switch_on(ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH)
            if self.are_solar_entities_enabled
            else False
        )
        max_accepted_price_kr = self._get_internal_number_value(
            ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER
        )
        duration_option = self._get_internal_select_option(
            ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT,
            DURATION_OPTION_UNLIMITED,
        )
        max_duration_hours = parse_duration_option_hours(duration_option)
        limit_seconds = (
            float(max_duration_hours * 3600) if max_duration_hours is not None else None
        )
        ready_by_option = self._get_internal_select_option(
            ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT,
            DEFAULT_READY_BY_TIME_OPTION,
        )
        ready_by_time = parse_ready_by_time_option(ready_by_option)

        # Läs kvartspriser (alltid så att kortets prisgraf fungerar även i viloläge) och scheman
        price_periods = self._parse_price_periods(price_state)

        time_schedule_id = self.config.get(CONF_TIME_SCHEDULE_ENTITY)
        cleaned_time_schedule_id = (
            time_schedule_id.strip()
            if isinstance(time_schedule_id, str) and time_schedule_id.strip()
            else None
        )
        time_schedule_active = (
            self.hass.states.is_state(cleaned_time_schedule_id, STATE_ON)
            if cleaned_time_schedule_id is not None
            else True
        )
        schedule_ranges = await self._async_get_allowed_schedule_ranges(
            cleaned_time_schedule_id
        )

        solar_schedule_id = self.config.get(CONF_SOLAR_SCHEDULE_ENTITY)
        cleaned_solar_schedule_id = (
            solar_schedule_id.strip()
            if isinstance(solar_schedule_id, str) and solar_schedule_id.strip()
            else None
        )
        solar_schedule_active = (
            self.hass.states.is_state(cleaned_solar_schedule_id, STATE_ON)
            if cleaned_solar_schedule_id is not None
            else True
        )

        hw_max_amps = self._determine_hw_max_amps(status_state)
        dyn_sensor_raw = self.config.get(CONF_CHARGER_DYNAMIC_CURRENT_SENSOR)
        dynamic_current_a: int | None = None
        if isinstance(dyn_sensor_raw, str) and dyn_sensor_raw.strip():
            dyn_val, dyn_ok = self._get_external_float(dyn_sensor_raw.strip())
            if dyn_ok and dyn_val is not None:
                dynamic_current_a = round(dyn_val)

        solar_prod_w: int | None = None
        house_pwr_w: int | None = None
        if self.are_solar_entities_enabled:
            raw_sol_w, _ = self._get_power_watts(CONF_SOLAR_PRODUCTION_SENSOR)
            if raw_sol_w is not None:
                solar_prod_w = round(raw_sol_w)
            raw_house_w, _ = self._get_power_watts(CONF_HOUSE_POWER_SENSOR)
            if raw_house_w is not None:
                house_pwr_w = round(raw_house_w)

        soc_sensor_id = self.config.get(CONF_EV_SOC_SENSOR)
        cleaned_soc_sensor_id = (
            soc_sensor_id.strip()
            if isinstance(soc_sensor_id, str) and soc_sensor_id.strip()
            else None
        )
        soc_configured = cleaned_soc_sensor_id is not None
        ev_soc_percent: float | None = None
        ev_soc_available = False
        if cleaned_soc_sensor_id is not None:
            ev_soc_percent, ev_soc_available = self._get_external_float(
                cleaned_soc_sensor_id
            )

        raw_target_soc = self.config.get(CONF_TARGET_SOC_LIMIT)
        target_soc_limit: float | None = None
        if raw_target_soc is not None:
            try:
                target_soc_limit = float(raw_target_soc)
            except (TypeError, ValueError):
                target_soc_limit = None

        soc_missing_suffix = (
            " (SoC otillgänglig)" if (soc_configured and not ev_soc_available) else ""
        )

        # Utvärdera styrbeslut i strikt prioritetsordning
        mode = CONTROL_MODE_MANUAL
        should_charge = False
        target_amps = 0
        reason = "Inaktiv: Ingen automatisk styrning aktiverad"
        planned_charging_start = "Ingen automatisk styrning aktiv"
        cheapest_quarters_active = False
        next_planned_quarter: str | None = None
        planned_start_price_sek: float | None = None
        will_start_or_resume = False
        is_paused_mid_session = False
        selected_quarters: list[str] = []
        selected_quarters_count = 0
        selected_start_utcs: frozenset[datetime] = frozenset()
        optimization_deadline_iso: str | None = None
        has_charged = self._accumulated_charge_seconds >= 30.0

        if charger_status in EASEE_STATUS_DISCONNECTED_SET:
            reason = "Frånkopplad: Ingen bil ansluten"
            planned_charging_start = "Ingen bil ansluten"

        elif charger_status in EASEE_STATUS_ERROR_OFFLINE_SET:
            reason = f"Blockerad: Laddare offline eller fel ({charger_status})"
            planned_charging_start = "Blockerad: Laddare offline eller fel"

        elif not self.charger_main_switch_state:
            reason = "Blockerad: Laddboxens huvudströmbrytare är AV"
            planned_charging_start = "Blockerad: Huvudströmbrytare AV"

        elif charger_status in EASEE_STATUS_COMPLETED_SET:
            self._last_logged_selected_quarters = None
            reason = "Klar: Laddning avslutad av bilen"
            planned_charging_start = "Klar: Avslutad av bilen"

        elif (
            ev_soc_percent is not None
            and target_soc_limit is not None
            and ev_soc_percent >= target_soc_limit
        ):
            self._last_logged_selected_quarters = None
            reason = f"Klar: Målnivå SoC uppnådd ({ev_soc_percent:.0f} %)"
            planned_charging_start = "Klar: Målnivå SoC uppnådd"

        elif boost_enabled:
            mode = CONTROL_MODE_BOOST
            should_charge = True
            target_amps = hw_max_amps
            will_start_or_resume = True
            reason = f"Laddar: Ladda nu (Boost) aktiv{soc_missing_suffix}"
            planned_charging_start = (
                "Laddar nu (Boost)"
                if charger_status == EASEE_STATUS_CHARGING
                else "Startar laddning nu (Boost)"
            )

        elif (
            limit_seconds is not None
            and self._accumulated_charge_seconds >= limit_seconds
        ):
            self._last_logged_selected_quarters = None
            reason = f"Klar: Max laddtid uppnådd ({max_duration_hours} h)"
            planned_charging_start = (
                f"Klar: Max laddtid uppnådd ({max_duration_hours} h)"
            )

        else:
            price_wait_reason: str | None = None
            price_eval: PriceTimeEvaluation | None = None
            if smart_enabled:
                price_eval = self._evaluate_price_time_mode(
                    now=now,
                    current_price_kr=current_price_kr,
                    max_accepted_price_kr=max_accepted_price_kr,
                    time_schedule_active=time_schedule_active,
                    schedule_ranges=schedule_ranges,
                    optimize_quarters=optimize_quarters_enabled,
                    limit_seconds=limit_seconds,
                    ready_by_time=ready_by_time,
                    price_periods=price_periods,
                )
                cheapest_quarters_active = price_eval.cheapest_quarters_active
                next_planned_quarter = price_eval.next_planned_quarter_iso
                planned_start_price_sek = price_eval.planned_start_price_sek
                will_start_or_resume = price_eval.will_start_or_resume
                selected_quarters = price_eval.selected_quarters
                selected_quarters_count = price_eval.selected_quarters_count
                selected_start_utcs = price_eval.selected_start_utcs
                planned_charging_start = price_eval.planned_start_summary
                if price_eval.optimization_deadline_utc is not None:
                    optimization_deadline_iso = dt_util.as_local(
                        price_eval.optimization_deadline_utc
                    ).isoformat()

                if price_eval.should_charge:
                    mode = CONTROL_MODE_PRICE_TIME
                    should_charge = True
                    target_amps = hw_max_amps
                    reason = f"{price_eval.reason}{soc_missing_suffix}"
                    if charger_status == EASEE_STATUS_CHARGING:
                        planned_charging_start = "Laddar nu"
                    elif charger_status in {
                        "paused_due_to_equalizer",
                        "awaiting_load_balancing",
                    }:
                        planned_charging_start = (
                            "Tillfälligt begränsad av lastbalansering"
                        )
                    else:
                        planned_charging_start = "Startar laddning nu"
                else:
                    price_wait_reason = f"{price_eval.reason}{soc_missing_suffix}"
            else:
                self._last_logged_selected_quarters = None

            if not should_charge and solar_enabled:
                if not solar_schedule_active:
                    solar_wait = "Väntar: Utanför tidsschema för solenergi"
                    solar_planned = (
                        "Pausad – utanför tidsschema för solenergi"
                        if has_charged
                        else "Utanför tidsschema för solenergi"
                    )
                else:
                    solar_ok, solar_amps, solar_reason = self._evaluate_solar_mode(
                        hw_max_amps
                    )
                    if solar_ok:
                        mode = CONTROL_MODE_SOLAR_SURPLUS
                        should_charge = True
                        target_amps = solar_amps
                        will_start_or_resume = True
                        reason = f"{solar_reason}{soc_missing_suffix}"
                        planned_charging_start = (
                            "Laddar nu (Solenergi)"
                            if charger_status == EASEE_STATUS_CHARGING
                            else "Startar laddning nu (Solenergi)"
                        )
                        solar_wait = ""
                        solar_planned = ""
                    else:
                        solar_wait = f"{solar_reason}{soc_missing_suffix}"
                        solar_planned = (
                            "Pausad – inväntar solöverskott"
                            if has_charged
                            else "Inväntar tillräckligt solöverskott"
                        )

                if not should_charge:
                    reason = price_wait_reason or solar_wait
                    if price_eval is None:
                        planned_charging_start = solar_planned
            elif not should_charge and price_wait_reason is not None:
                reason = price_wait_reason

            if not should_charge and has_charged:
                is_paused_mid_session = True

        # Trimma beslutsorsak och planerad start defensivt till Home Assistants 255-teckensgräns
        reason = reason[:255]
        planned_charging_start = planned_charging_start[:255]

        self.active_control_mode = mode
        self.should_charge_flag = should_charge
        self.target_charge_current_a = target_amps if should_charge else 0
        self.last_update_time = now

        # Utför faktisk styrning mot Easee-integrationen
        await self._control_easee_charger(
            should_charge=self.should_charge_flag,
            target_amps=self.target_charge_current_a,
            charger_status=charger_status,
            reason=reason,
        )

        # Schemalägg exakt sluttidstimer samt kvartsskiftestimer vid aktiv session
        self._schedule_duration_cutoff_if_needed(now, limit_seconds, charger_status)
        self._schedule_quarter_boundary_if_needed(now, smart_enabled, charger_status)

        remaining_seconds: float | None = (
            max(0.0, limit_seconds - self._accumulated_charge_seconds)
            if limit_seconds is not None
            else None
        )
        charged_minutes = round(self._accumulated_charge_seconds / 60.0, 1)
        remaining_minutes = (
            round(remaining_seconds / 60.0, 1)
            if remaining_seconds is not None
            else None
        )

        session_avg_price_sek = (
            round(
                self._accumulated_session_cost_sek
                / self._accumulated_session_energy_kwh,
                4,
            )
            if self._accumulated_session_energy_kwh > 0.0
            else None
        )

        # Om 'Billigaste kvartar' är PÅ men bilen t.ex. är urkopplad eller Smartladda är avstängd,
        # beräkna en skrivskyddad förhandsvisning så att grafen ändå markerar vilka kvartar som väljs!
        # Om 'Billigaste kvartar' är AV nollställs markeringarna alltid direkt.
        time_schedule_configured = cleaned_time_schedule_id is not None
        if not optimize_quarters_enabled:
            selected_start_utcs = frozenset()
            selected_quarters = []
            selected_quarters_count = 0
            cheapest_quarters_active = False
        elif (
            not cheapest_quarters_active
            and limit_seconds is not None
            and charger_status not in EASEE_STATUS_COMPLETED_SET
            and self._accumulated_charge_seconds < limit_seconds
        ):
            (
                selected_start_utcs,
                selected_quarters,
                selected_quarters_count,
            ) = self._compute_preview_selected_quarters(
                now=now,
                price_periods=price_periods,
                max_accepted_price_kr=max_accepted_price_kr,
                time_schedule_configured=time_schedule_configured,
                time_schedule_active=time_schedule_active,
                schedule_ranges=schedule_ranges,
                limit_seconds=limit_seconds,
                ready_by_time=ready_by_time,
            )

        price_chart_quarters = self._build_price_chart_quarters(
            now=now,
            price_periods=price_periods,
            max_accepted_price_kr=max_accepted_price_kr,
            time_schedule_configured=time_schedule_configured,
            time_schedule_active=time_schedule_active,
            schedule_ranges=schedule_ranges,
            optimize_quarters_enabled=optimize_quarters_enabled,
            selected_start_utcs=selected_start_utcs,
        )
        raw_price_id = self.config.get(CONF_PRICE_SENSOR)
        cleaned_price_id = (
            raw_price_id.strip()
            if isinstance(raw_price_id, str) and raw_price_id.strip()
            else None
        )
        cleaned_status_id = (
            status_sensor_id.strip()
            if isinstance(status_sensor_id, str) and status_sensor_id.strip()
            else None
        )
        cleaned_main_switch_id = (
            main_switch_id.strip()
            if isinstance(main_switch_id, str) and main_switch_id.strip()
            else None
        )

        return {
            "active_control_mode": self.active_control_mode,
            "should_charge_reason": reason,
            "current_price_sek": (
                round(current_price_kr, 4) if current_price_kr is not None else None
            ),
            "max_price_sek": (
                round(max_accepted_price_kr, 4)
                if max_accepted_price_kr is not None
                else None
            ),
            "price_entity_id": cleaned_price_id,
            "status_entity_id": cleaned_status_id,
            "charger_enabled_switch_id": cleaned_main_switch_id,
            "charger_main_switch_on": self.charger_main_switch_state,
            "charger_status": charger_status,
            "target_current_a": self.target_charge_current_a,
            "hw_max_amps": hw_max_amps,
            "dynamic_current_a": dynamic_current_a,
            "time_schedule_entity_id": cleaned_time_schedule_id,
            "time_schedule_active": time_schedule_active,
            "solar_schedule_entity_id": cleaned_solar_schedule_id,
            "solar_schedule_active": solar_schedule_active,
            "solar_production_w": solar_prod_w,
            "house_power_w": house_pwr_w,
            "ev_soc_entity_id": cleaned_soc_sensor_id,
            "ev_soc_percent": ev_soc_percent,
            "ev_soc_available": ev_soc_available,
            "target_soc_limit": target_soc_limit,
            "accumulated_seconds": round(self._accumulated_charge_seconds),
            "charged_minutes": charged_minutes,
            "formatted_duration": format_duration_sv(self._accumulated_charge_seconds),
            "max_duration_hours": max_duration_hours,
            "max_duration_option": duration_option,
            "ready_by_option": ready_by_option,
            "optimization_deadline": optimization_deadline_iso,
            "remaining_minutes": remaining_minutes,
            "remaining_formatted": (
                format_duration_sv(remaining_seconds)
                if remaining_seconds is not None
                else None
            ),
            "cheapest_quarters_active": cheapest_quarters_active,
            "next_planned_quarter": next_planned_quarter,
            "planned_charging_start": planned_charging_start,
            "planned_start_price_sek": planned_start_price_sek,
            "will_start_or_resume": will_start_or_resume,
            "is_paused_mid_session": is_paused_mid_session,
            "selected_quarters": selected_quarters,
            "selected_quarters_count": selected_quarters_count,
            "price_chart_quarters": price_chart_quarters,
            "solar_entities_enabled": self.are_solar_entities_enabled,
            "internal_entity_ids": self._get_all_registered_entity_ids(),
            "session_cost_sek": round(self._accumulated_session_cost_sek, 2),
            "accumulated_cost_sek": round(self._accumulated_session_cost_sek, 6),
            "session_energy_kwh": round(self._accumulated_session_energy_kwh, 3),
            "session_average_price_sek": session_avg_price_sek,
            "active_cost_price_sek": (
                round(current_cost_price_kr, 4)
                if current_cost_price_kr is not None
                else None
            ),
            "cost_price_entity_id": cost_price_entity_id,
            "power_energy_entity_id": power_energy_entity_id,
            "cost_tracking_configured": power_energy_entity_id is not None,
            "last_session_cost_sek": (
                round(self._last_session_cost_sek, 2)
                if self._last_session_cost_sek is not None
                else None
            ),
            "last_session_raw_cost_sek": self._last_session_cost_sek,
            "last_session_energy_kwh": self._last_session_energy_kwh,
            "last_session_average_price_sek": self._last_session_avg_price_sek,
            "last_session_duration_formatted": self._last_session_duration_formatted,
            "last_session_ended_at": self._last_session_ended_at_iso,
            "session_start_time_utc": (
                self.session_start_time_utc.isoformat()
                if self.session_start_time_utc is not None
                else None
            ),
        }
