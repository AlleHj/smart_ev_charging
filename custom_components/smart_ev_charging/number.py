# Version: 2026-12-10 - Number-plattform med stöd för 0,00 kr och minuspriser samt villkorade solenergi-nummer
"""Number-entiteter för Avancerad Elbilsladdning (smart_ev_charging)."""

from __future__ import annotations

import logging

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberMode,
    RestoreNumber,
)
from homeassistant.const import UnitOfElectricCurrent, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartEVChargingConfigEntry
from .const import (
    DEFAULT_MAX_PRICE_SEK,
    DEFAULT_MIN_SOLAR_CURRENT_A,
    DEFAULT_SOLAR_BUFFER_W,
    DOMAIN,
    ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER,
    ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER,
    ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER,
    MAX_MAX_PRICE_SEK,
    MAX_SOLAR_BUFFER_W,
    MAX_SOLAR_CURRENT_A,
    MIN_MAX_PRICE_SEK,
    MIN_SOLAR_BUFFER_W,
    MIN_SOLAR_CURRENT_A,
    STEP_MAX_PRICE_SEK,
    STEP_SOLAR_BUFFER_W,
    STEP_SOLAR_CURRENT_A,
)
from .coordinator import SmartEVChargingCoordinator
from .entity import SmartEVChargingEntity

_LOGGER = logging.getLogger(f"custom_components.{DOMAIN}")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartEVChargingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sätter upp number-plattformen för en konfigurationspost.

    Args:
        hass: Home Assistant-instansen.
        entry: Aktuell konfigurationspost med runtime_data.
        async_add_entities: Callback för att registrera entiteter.
    """
    del hass
    coordinator = entry.runtime_data.coordinator
    entities: list[SmartChargingBaseNumber] = [
        MaxPriceNumberEntity(coordinator, entry.entry_id),
    ]
    if coordinator.are_solar_entities_enabled:
        entities.extend(
            [
                SolarSurplusBufferNumberEntity(coordinator, entry.entry_id),
                MinSolarChargeCurrentNumberEntity(coordinator, entry.entry_id),
            ]
        )

    async_add_entities(entities)


class SmartChargingBaseNumber(SmartEVChargingEntity, RestoreNumber):
    """Gemensam återställningsbar basklass för number-entiteter i integrationen."""

    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        coordinator: SmartEVChargingCoordinator,
        entry_id: str,
        entity_suffix: str,
        *,
        min_value: float,
        max_value: float,
        step: float,
        default_value: float,
        unit: str,
        icon: str,
        decimals: int = 0,
        device_class: NumberDeviceClass | None = None,
    ) -> None:
        """Initialiserar nummer-entiteten med gränsvärden, enhet och standardvärde.

        Args:
            coordinator: Integrationens huvudkoordinator.
            entry_id: Konfigurationspostens unika ID.
            entity_suffix: Suffix för unique_id och translation_key.
            min_value: Lägsta tillåtna värde.
            max_value: Högsta tillåtna värde.
            step: Stegstorlek i gränssnittet.
            default_value: Standardvärde om inget sparat tillstånd finns.
            unit: Måttenhet.
            icon: MDI-ikon.
            decimals: Antal decimaler vid avrundning.
            device_class: Valfri NumberDeviceClass.
        """
        super().__init__(coordinator, entry_id, entity_suffix)
        self._attr_native_min_value = min_value
        self._attr_native_max_value = max_value
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        if device_class is not None:
            self._attr_device_class = device_class
        self._default_value = default_value
        self._decimals = decimals
        self._attr_native_value: float | None = default_value

    async def async_added_to_hass(self) -> None:
        """Återställer senast sparat numeriskt värde och registrerar entiteten hos koordinatorn."""
        await super().async_added_to_hass()
        last_number_data = await self.async_get_last_number_data()
        if (
            last_number_data is not None
            and last_number_data.native_value is not None
            and self._attr_native_min_value
            <= float(last_number_data.native_value)
            <= self._attr_native_max_value
        ):
            self._attr_native_value = float(last_number_data.native_value)
        else:
            self._attr_native_value = self._default_value

        self.coordinator.register_internal_entity(
            self._entity_suffix,
            self.entity_id,
            lambda: self._attr_native_value,
        )

    async def async_set_native_value(self, value: float) -> None:
        """Uppdaterar det numeriska värdet och triggar omedelbar koordinatoruppdatering.

        Args:
            value: Nytt värde satt av användare eller automation.
        """
        if not (self._attr_native_min_value <= value <= self._attr_native_max_value):
            _LOGGER.warning(
                "Ignorerar värde %s utanför tillåtet intervall [%s, %s] för %s.",
                value,
                self._attr_native_min_value,
                self._attr_native_max_value,
                self.entity_id,
            )
            return

        if self._decimals > 0:
            rounded = round(float(value), self._decimals)
        else:
            rounded = float(
                round(value / self._attr_native_step) * self._attr_native_step
            )

        self._attr_native_value = rounded
        self.async_write_ha_state()
        _LOGGER.info(
            "%s uppdaterad till %s %s.",
            self.entity_id,
            self._attr_native_value,
            self._attr_native_unit_of_measurement,
        )
        await self.coordinator.async_wait_pending_refresh()


class MaxPriceNumberEntity(SmartChargingBaseNumber):
    """Nummer-entitet för högsta tillåtna elpris i SEK/kWh (stödjer 0,00 och minuspriser)."""

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar entiteten för Max elpris."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_MAX_PRICE_NUMBER,
            min_value=MIN_MAX_PRICE_SEK,
            max_value=MAX_MAX_PRICE_SEK,
            step=STEP_MAX_PRICE_SEK,
            default_value=DEFAULT_MAX_PRICE_SEK,
            unit="SEK/kWh",
            icon="mdi:cash-lock",
            decimals=2,
        )


class SolarSurplusBufferNumberEntity(SmartChargingBaseNumber):
    """Villkorad nummer-entitet för solenergibuffert i Watt."""

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar entiteten för Solenergibuffert."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER,
            min_value=MIN_SOLAR_BUFFER_W,
            max_value=MAX_SOLAR_BUFFER_W,
            step=STEP_SOLAR_BUFFER_W,
            default_value=DEFAULT_SOLAR_BUFFER_W,
            unit=UnitOfPower.WATT,
            icon="mdi:solar-power-variant-outline",
            decimals=0,
            device_class=NumberDeviceClass.POWER,
        )


class MinSolarChargeCurrentNumberEntity(SmartChargingBaseNumber):
    """Villkorad nummer-entitet för lägsta laddström i Ampere vid solenergiladdning."""

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar entiteten för Minsta laddström solenergi."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER,
            min_value=MIN_SOLAR_CURRENT_A,
            max_value=MAX_SOLAR_CURRENT_A,
            step=STEP_SOLAR_CURRENT_A,
            default_value=DEFAULT_MIN_SOLAR_CURRENT_A,
            unit=UnitOfElectricCurrent.AMPERE,
            icon="mdi:current-ac",
            decimals=0,
            device_class=NumberDeviceClass.CURRENT,
        )
