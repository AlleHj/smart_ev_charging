# Version: 2026-12-10 - Switch-plattform med Smart laddning, Boost (auto-AV vid urkoppling), Kvartsoptimering och villkorad Solenergi
"""Switch-entiteter för Avancerad Elbilsladdning (smart_ev_charging)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import SmartEVChargingConfigEntry
from .const import (
    DOMAIN,
    ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH,
    ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH,
    ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH,
    ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
)
from .coordinator import SmartEVChargingCoordinator
from .entity import SmartEVChargingEntity

_LOGGER = logging.getLogger(f"custom_components.{DOMAIN}")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartEVChargingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sätter upp switch-plattformen för en konfigurationspost.

    Args:
        hass: Home Assistant-instansen.
        entry: Aktuell konfigurationspost med runtime_data.
        async_add_entities: Callback för att registrera entiteter.
    """
    del hass
    coordinator = entry.runtime_data.coordinator
    entities: list[SmartChargingBaseSwitch] = [
        SmartChargingEnableSwitch(coordinator, entry.entry_id),
        BoostChargeNowSwitch(coordinator, entry.entry_id),
        OptimizeCheapestQuartersSwitch(coordinator, entry.entry_id),
    ]
    if coordinator.are_solar_entities_enabled:
        entities.append(EnableSolarSurplusChargingSwitch(coordinator, entry.entry_id))

    async_add_entities(entities)


class SmartChargingBaseSwitch(SmartEVChargingEntity, SwitchEntity, RestoreEntity):
    """Gemensam återställningsbar basklass för switchar i integrationen."""

    def __init__(
        self,
        coordinator: SmartEVChargingCoordinator,
        entry_id: str,
        entity_suffix: str,
        icon: str,
        *,
        default_on: bool = False,
    ) -> None:
        """Initialiserar basswitchen med standardläge och ikon.

        Args:
            coordinator: Integrationens huvudkoordinator.
            entry_id: Konfigurationspostens unika ID.
            entity_suffix: Suffix för unique_id och translation_key.
            icon: MDI-ikon för switchen.
            default_on: Standardtillstånd vid första start utan historik.
        """
        super().__init__(coordinator, entry_id, entity_suffix)
        self._attr_icon = icon
        self._attr_is_on: bool = default_on

    async def async_added_to_hass(self) -> None:
        """Återställer tidigare PÅ/AV-läge och registrerar switchen hos koordinatorn."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None:
            if last_state.state == STATE_ON:
                self._attr_is_on = True
            elif last_state.state == STATE_OFF:
                self._attr_is_on = False

        self._register_with_coordinator()

    def _register_with_coordinator(self) -> None:
        """Registrerar switchens entity_id och läscallback hos koordinatorn."""
        self.coordinator.register_internal_entity(
            self._entity_suffix,
            self.entity_id,
            lambda: self._attr_is_on,
        )

    @property
    def is_on(self) -> bool | None:
        """Returnerar True om switchen är påslagen."""
        return self._attr_is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Slår PÅ switchen och begär omedelbar koordinatoruppdatering."""
        del kwargs
        if not self._attr_is_on:
            self._attr_is_on = True
            self.async_write_ha_state()
            _LOGGER.info("Switch %s ställd till PÅ.", self.entity_id)
            await self.coordinator.async_wait_pending_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Slår AV switchen och begär omedelbar koordinatoruppdatering."""
        del kwargs
        if self._attr_is_on:
            self._attr_is_on = False
            self.async_write_ha_state()
            _LOGGER.info("Switch %s ställd till AV.", self.entity_id)
            await self.coordinator.async_wait_pending_refresh()


class SmartChargingEnableSwitch(SmartChargingBaseSwitch):
    """Switch som aktiverar eller inaktiverar Smart laddning (Pris/Tid)."""

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar switchen för Smart laddning."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_SMART_ENABLE_SWITCH,
            "mdi:auto-mode",
            default_on=False,
        )


class BoostChargeNowSwitch(SmartChargingBaseSwitch):
    """Switch för omedelbar tvångsladdning (Boost) som återställs automatiskt vid urkoppling."""

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar Boost-switchen."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_BOOST_CHARGE_SWITCH,
            "mdi:lightning-bolt",
            default_on=False,
        )

    def _register_with_coordinator(self) -> None:
        """Registrerar Boost-switchen inklusive återställningsreferens hos koordinatorn."""
        self.coordinator.register_internal_entity(
            self._entity_suffix,
            self.entity_id,
            lambda: self._attr_is_on,
            boost_ref=self,
        )

    def reset_from_coordinator(self) -> None:
        """Återställer Boost-switchen till AV när bilen kopplas ur utan rekursiv refresh."""
        if self._attr_is_on:
            self._attr_is_on = False
            if self.hass is not None:
                self.async_write_ha_state()


class OptimizeCheapestQuartersSwitch(SmartChargingBaseSwitch):
    """Switch som aktiverar dynamiskt val av de billigaste kvartarna inom pristaket."""

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar switchen för kvartsoptimering."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_OPTIMIZE_QUARTERS_SWITCH,
            "mdi:chart-timeline-variant-shimmer",
            default_on=False,
        )


class EnableSolarSurplusChargingSwitch(SmartChargingBaseSwitch):
    """Villkorad switch för solenergiladdning (skapas endast om solsensor är vald)."""

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar switchen för solenergiladdning."""
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH,
            "mdi:solar-panel-large",
            default_on=False,
        )
