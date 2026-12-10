# Version: 2026-12-10 - Sensorplattform med Laddningskostnad och Senaste laddningskostnad i realtid
"""Sensor-entiteter för Avancerad Elbilsladdning (smart_ev_charging)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartEVChargingConfigEntry
from .const import (
    CONTROL_MODE_MANUAL,
    DURATION_OPTION_UNLIMITED,
    ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR,
    ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR,
    ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR,
    ENTITY_ID_SUFFIX_PLANNED_START_SENSOR,
    ENTITY_ID_SUFFIX_SESSION_COST_SENSOR,
    ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR,
)
from .coordinator import SmartEVChargingCoordinator, format_duration_sv
from .entity import SmartEVChargingCoordinatorEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartEVChargingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sätter upp sensorplattformen för en konfigurationspost.

    Args:
        hass: Home Assistant-instansen.
        entry: Aktuell konfigurationspost med runtime_data.
        async_add_entities: Callback för att registrera entiteter.
    """
    del hass
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [
            ActiveControlModeSensor(coordinator, entry.entry_id),
            ChargingStatusReasonSensor(coordinator, entry.entry_id),
            PlannedChargingStartSensor(coordinator, entry.entry_id),
            ChargedDurationSensor(coordinator, entry.entry_id),
            SessionChargingCostSensor(coordinator, entry.entry_id),
            LastSessionChargingCostSensor(coordinator, entry.entry_id),
        ]
    )


class ActiveControlModeSensor(SmartEVChargingCoordinatorEntity, SensorEntity):
    """Sensor som visar aktuellt styrningsläge ('PRIS_TID', 'SOLENERGI', 'BOOST' eller 'AV')."""

    _attr_icon = "mdi:robot-happy-outline"

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar sensorn för aktivt styrningsläge."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_ACTIVE_CONTROL_MODE_SENSOR,
        )

    @property
    def native_value(self) -> str:
        """Returnerar det aktiva styrningsläget från koordinatorn."""
        if self.coordinator.data:
            return str(
                self.coordinator.data.get("active_control_mode", CONTROL_MODE_MANUAL)
            )
        return CONTROL_MODE_MANUAL


class ChargingStatusReasonSensor(SmartEVChargingCoordinatorEntity, SensorEntity):
    """Sensor som i klartext på svenska förklarar aktuellt laddningsbeslut och exponerar diagnostik."""

    _attr_icon = "mdi:information-outline"

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar sensorn för laddningsbeslut och statusorsak."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_STATUS_REASON_SENSOR,
        )

    @property
    def native_value(self) -> str:
        """Returnerar aktuell beslutsorsak på svenska (max 255 tecken)."""
        if self.coordinator.data:
            return str(
                self.coordinator.data.get(
                    "should_charge_reason",
                    "Inaktiv: Ingen automatisk styrning aktiverad",
                )
            )[:255]
        return "Inaktiv: Ingen automatisk styrning aktiverad"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar detaljerade attribut kring pris, ström, SoC, laddtid och kvartsoptimering."""
        data = self.coordinator.data or {}
        return {
            "current_price_sek": data.get("current_price_sek"),
            "max_price_sek": data.get("max_price_sek"),
            "price_entity_id": data.get("price_entity_id"),
            "status_entity_id": data.get("status_entity_id"),
            "charger_enabled_switch_id": data.get("charger_enabled_switch_id"),
            "charger_main_switch_on": data.get("charger_main_switch_on", True),
            "charger_status": data.get("charger_status"),
            "target_current_a": data.get("target_current_a", 0),
            "hw_max_amps": data.get("hw_max_amps"),
            "dynamic_current_a": data.get("dynamic_current_a"),
            "time_schedule_entity_id": data.get("time_schedule_entity_id"),
            "time_schedule_active": data.get("time_schedule_active", True),
            "solar_schedule_entity_id": data.get("solar_schedule_entity_id"),
            "solar_schedule_active": data.get("solar_schedule_active", True),
            "solar_production_w": data.get("solar_production_w"),
            "house_power_w": data.get("house_power_w"),
            "ev_soc_entity_id": data.get("ev_soc_entity_id"),
            "ev_soc_percent": data.get("ev_soc_percent"),
            "ev_soc_available": data.get("ev_soc_available", False),
            "target_soc_limit": data.get("target_soc_limit"),
            "charged_minutes": data.get("charged_minutes", 0.0),
            "remaining_minutes": data.get("remaining_minutes"),
            "max_duration_option": data.get(
                "max_duration_option", DURATION_OPTION_UNLIMITED
            ),
            "ready_by_option": data.get("ready_by_option"),
            "optimization_deadline": data.get("optimization_deadline"),
            "cheapest_quarters_active": data.get("cheapest_quarters_active", False),
            "next_planned_quarter": data.get("next_planned_quarter"),
            "planned_charging_start": data.get("planned_charging_start"),
            "planned_start_price_sek": data.get("planned_start_price_sek"),
            "will_start_or_resume": data.get("will_start_or_resume", False),
            "is_paused_mid_session": data.get("is_paused_mid_session", False),
            "selected_quarters": data.get("selected_quarters", []),
            "selected_quarters_count": data.get("selected_quarters_count", 0),
            "price_chart_quarters": data.get("price_chart_quarters", []),
            "solar_entities_enabled": data.get("solar_entities_enabled", False),
            "internal_entity_ids": data.get("internal_entity_ids", {}),
        }


class PlannedChargingStartSensor(SmartEVChargingCoordinatorEntity, SensorEntity):
    """Sensor som tydligt visar när laddningen beräknas starta, när en paus väntas upphöra eller om ingen tid accepteras."""

    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar sensorn för planerad laddstart och återupptagning."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_PLANNED_START_SENSOR,
        )

    @property
    def native_value(self) -> str:
        """Returnerar aktuell prognostext på svenska för start eller återupptagning."""
        if self.coordinator.data:
            return str(
                self.coordinator.data.get(
                    "planned_charging_start",
                    "Ingen automatisk styrning aktiv",
                )
            )[:255]
        return "Ingen automatisk styrning aktiv"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar tidsstämpel, pris och statusflaggor för planerad start/fortsättning."""
        data = self.coordinator.data or {}
        return {
            "planned_start_iso": data.get("next_planned_quarter"),
            "planned_start_price_sek": data.get("planned_start_price_sek"),
            "will_start_or_resume": data.get("will_start_or_resume", False),
            "is_paused_mid_session": data.get("is_paused_mid_session", False),
            "cheapest_quarters_active": data.get("cheapest_quarters_active", False),
            "ready_by_option": data.get("ready_by_option"),
            "optimization_deadline": data.get("optimization_deadline"),
            "selected_quarters": data.get("selected_quarters", []),
            "selected_quarters_count": data.get("selected_quarters_count", 0),
        }


class ChargedDurationSensor(SmartEVChargingCoordinatorEntity, RestoreSensor):
    """Återställningsbar sensor som visar ackumulerad faktisk aktiv laddtid i minuter."""

    _attr_icon = "mdi:timer-sand"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar tidräknarsensorn för aktiv laddtid."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_CHARGED_DURATION_SENSOR,
        )

    async def async_added_to_hass(self) -> None:
        """Återställer ackumulerad aktiv laddtid från tidigare körning vid HA-omstart."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        restored_seconds: float | None = None

        if last_state is not None:
            raw_acc = last_state.attributes.get("accumulated_seconds")
            if raw_acc is not None:
                try:
                    restored_seconds = float(raw_acc)
                except (TypeError, ValueError):
                    restored_seconds = None

        if restored_seconds is None:
            last_sensor_data = await self.async_get_last_sensor_data()
            if last_sensor_data is not None and isinstance(
                last_sensor_data.native_value, (int, float, str)
            ):
                try:
                    restored_seconds = float(last_sensor_data.native_value) * 60.0
                except (TypeError, ValueError):
                    restored_seconds = None

        if restored_seconds is not None and restored_seconds > 0.0:
            self.coordinator.restore_accumulated_charge_seconds(restored_seconds)

    @property
    def native_value(self) -> float:
        """Returnerar ackumulerad aktiv laddtid i minuter."""
        if self.coordinator.data and "charged_minutes" in self.coordinator.data:
            return float(self.coordinator.data["charged_minutes"])
        return round(self.coordinator.accumulated_charge_seconds / 60.0, 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar sekundvärde samt läsbara strängar för laddad och återstående tid."""
        data = self.coordinator.data or {}
        seconds = self.coordinator.accumulated_charge_seconds
        return {
            "accumulated_seconds": int(data.get("accumulated_seconds", round(seconds))),
            "formatted_duration": data.get(
                "formatted_duration", format_duration_sv(seconds)
            ),
            "max_duration_hours": data.get("max_duration_hours"),
            "remaining_minutes": data.get("remaining_minutes"),
            "remaining_formatted": data.get("remaining_formatted"),
        }


class SessionChargingCostSensor(SmartEVChargingCoordinatorEntity, RestoreSensor):
    """Återställningsbar sensor som i realtid visar ackumulerad elkostnad i SEK för pågående laddning."""

    _attr_icon = "mdi:currency-sek"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "SEK"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar kostnadssensorn för pågående laddning."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_SESSION_COST_SENSOR,
        )

    async def async_added_to_hass(self) -> None:
        """Återställer pågående sessions elkostnad och energi vid en omstart av Home Assistant."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        restored_cost: float | None = None
        restored_kwh = 0.0

        if last_state is not None:
            raw_cost = last_state.attributes.get("accumulated_cost_sek")
            if raw_cost is not None:
                try:
                    restored_cost = float(raw_cost)
                except (TypeError, ValueError):
                    restored_cost = None
            raw_kwh = last_state.attributes.get("session_energy_kwh")
            if raw_kwh is not None:
                try:
                    restored_kwh = float(raw_kwh)
                except (TypeError, ValueError):
                    restored_kwh = 0.0

        if restored_cost is None:
            last_sensor_data = await self.async_get_last_sensor_data()
            if last_sensor_data is not None and isinstance(
                last_sensor_data.native_value, (int, float, str)
            ):
                try:
                    restored_cost = float(last_sensor_data.native_value)
                except (TypeError, ValueError):
                    restored_cost = None

        if restored_cost is not None and (restored_cost != 0.0 or restored_kwh > 0.0):
            self.coordinator.restore_session_cost_and_energy(
                restored_cost, restored_kwh
            )

    @property
    def native_value(self) -> float:
        """Returnerar pågående laddnings ackumulerade elkostnad i SEK."""
        if self.coordinator.data and "session_cost_sek" in self.coordinator.data:
            return float(self.coordinator.data["session_cost_sek"])
        return round(self.coordinator.accumulated_session_cost_sek, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar förbrukad energi i kWh, snittpris, aktivt elpris och källentiteter."""
        data = self.coordinator.data or {}
        return {
            "accumulated_cost_sek": data.get(
                "accumulated_cost_sek",
                round(self.coordinator.accumulated_session_cost_sek, 6),
            ),
            "session_energy_kwh": data.get(
                "session_energy_kwh",
                round(self.coordinator.accumulated_session_energy_kwh, 3),
            ),
            "average_price_sek_per_kwh": data.get("session_average_price_sek"),
            "active_cost_price_sek_per_kwh": data.get("active_cost_price_sek"),
            "cost_price_entity_id": data.get("cost_price_entity_id"),
            "power_energy_entity_id": data.get("power_energy_entity_id"),
            "cost_tracking_configured": data.get("cost_tracking_configured", False),
        }


class LastSessionChargingCostSensor(SmartEVChargingCoordinatorEntity, RestoreSensor):
    """Återställningsbar sensor som sparar vad den senast avslutade laddningen kostade i SEK."""

    _attr_icon = "mdi:receipt-text-clock-outline"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "SEK"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar sensorn för senast avslutade laddningskostnad."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_LAST_SESSION_COST_SENSOR,
        )

    async def async_added_to_hass(self) -> None:
        """Återställer sparad kostnad, energi och snittpris för föregående laddning vid HA-omstart."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        restored_cost: float | None = None
        energy_kwh: float | None = None
        avg_price: float | None = None
        duration_str: str | None = None
        ended_at: str | None = None

        if last_state is not None:
            raw_cost = last_state.attributes.get("last_session_cost_sek")
            if raw_cost is not None:
                try:
                    restored_cost = float(raw_cost)
                except (TypeError, ValueError):
                    restored_cost = None
            raw_kwh = last_state.attributes.get("energy_kwh")
            if raw_kwh is not None:
                try:
                    energy_kwh = float(raw_kwh)
                except (TypeError, ValueError):
                    energy_kwh = None
            raw_avg = last_state.attributes.get("average_price_sek_per_kwh")
            if raw_avg is not None:
                try:
                    avg_price = float(raw_avg)
                except (TypeError, ValueError):
                    avg_price = None
            raw_dur = last_state.attributes.get("charged_duration")
            if isinstance(raw_dur, str):
                duration_str = raw_dur
            raw_end = last_state.attributes.get("ended_at")
            if isinstance(raw_end, str):
                ended_at = raw_end

        if restored_cost is None:
            last_sensor_data = await self.async_get_last_sensor_data()
            if last_sensor_data is not None and isinstance(
                last_sensor_data.native_value, (int, float, str)
            ):
                try:
                    restored_cost = float(last_sensor_data.native_value)
                except (TypeError, ValueError):
                    restored_cost = None

        if restored_cost is not None:
            self.coordinator.restore_last_session_summary(
                cost_sek=restored_cost,
                energy_kwh=energy_kwh,
                avg_price_sek=avg_price,
                charged_duration=duration_str,
                ended_at_iso=ended_at,
            )

    @property
    def native_value(self) -> float | None:
        """Returnerar slutkostnaden i SEK för den senast avslutade laddningen (eller None innan första)."""
        if self.coordinator.data and "last_session_cost_sek" in self.coordinator.data:
            val = self.coordinator.data["last_session_cost_sek"]
            return float(val) if val is not None else None
        raw = self.coordinator.last_session_cost_sek
        return round(raw, 2) if raw is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar kWh, volymvägt snittpris, laddtid och avslutningstid för föregående laddning."""
        data = self.coordinator.data or {}
        return {
            "last_session_cost_sek": data.get("last_session_raw_cost_sek"),
            "energy_kwh": data.get("last_session_energy_kwh"),
            "average_price_sek_per_kwh": data.get("last_session_average_price_sek"),
            "charged_duration": data.get("last_session_duration_formatted"),
            "ended_at": data.get("last_session_ended_at"),
        }
