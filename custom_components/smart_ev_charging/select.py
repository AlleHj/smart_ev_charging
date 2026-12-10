# Version: 2026-12-10 - Select-plattform för Max laddtid och Färdig senast (standard 07:00)
"""Select-entiteter för maximal aktiv laddtid och sluttid ('Färdig senast')."""

from __future__ import annotations

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import SmartEVChargingConfigEntry
from .const import (
    DEFAULT_READY_BY_TIME_OPTION,
    DOMAIN,
    DURATION_OPTION_UNLIMITED,
    ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT,
    ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT,
    MAX_CHARGE_DURATION_OPTIONS,
    READY_BY_TIME_OPTIONS,
)
from .coordinator import SmartEVChargingCoordinator
from .entity import SmartEVChargingEntity

_LOGGER = logging.getLogger(f"custom_components.{DOMAIN}")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartEVChargingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sätter upp select-plattformen för en konfigurationspost.

    Args:
        hass: Home Assistant-instansen.
        entry: Aktuell konfigurationspost med runtime_data.
        async_add_entities: Callback för att registrera entiteter.
    """
    del hass
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [
            MaxChargeDurationSelectEntity(coordinator, entry.entry_id),
            ReadyByTimeSelectEntity(coordinator, entry.entry_id),
        ]
    )


class MaxChargeDurationSelectEntity(SmartEVChargingEntity, SelectEntity, RestoreEntity):
    """Väljare för maximal aktiv laddtid ('Ingen begränsning', '1 h' .. '8 h').

    Valet återställs vid omstart av Home Assistant och står kvar på användarens val
    även när laddkabeln kopplas ur (endast tidräknaren Laddad tid nollställs).
    """

    _attr_icon = "mdi:timer-cog-outline"

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar select-entiteten för Max laddtid.

        Args:
            coordinator: Integrationens huvudkoordinator.
            entry_id: Konfigurationspostens unika ID.
        """
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_MAX_CHARGE_DURATION_SELECT,
        )
        self._attr_options = list(MAX_CHARGE_DURATION_OPTIONS)
        self._attr_current_option: str | None = DURATION_OPTION_UNLIMITED

    async def async_added_to_hass(self) -> None:
        """Återställer senast valda laddtidsgräns och registrerar entiteten hos koordinatorn."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state in MAX_CHARGE_DURATION_OPTIONS:
            self._attr_current_option = last_state.state
        else:
            self._attr_current_option = DURATION_OPTION_UNLIMITED

        self.coordinator.register_internal_entity(
            self._entity_suffix,
            self.entity_id,
            lambda: self._attr_current_option,
        )

    async def async_select_option(self, option: str) -> None:
        """Uppdaterar vald maximal laddtid och triggar omedelbar omvärdering i koordinatorn.

        Args:
            option: Det nya alternativet som valts av användaren.
        """
        if option not in self._attr_options:
            _LOGGER.warning(
                "Ogiltigt alternativ '%s' för %s (tillåtna: %s).",
                option,
                self.entity_id,
                self._attr_options,
            )
            return

        if self._attr_current_option != option:
            self._attr_current_option = option
            self.async_write_ha_state()
            _LOGGER.info("Max laddtid ändrad till '%s'.", option)
            await self.coordinator.async_wait_pending_refresh()


class ReadyByTimeSelectEntity(SmartEVChargingEntity, SelectEntity, RestoreEntity):
    """Väljare för vilket klockslag bilen senast ska vara färdigladdad ('Färdig senast').

    Begränsar kvartsoptimeringens tidshorisont (standard '07:00') så att en nattladdning
    som startas på kvällen aldrig skjuts upp till nästa kväll. Kvarstår över urkoppling.
    """

    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, coordinator: SmartEVChargingCoordinator, entry_id: str) -> None:
        """Initialiserar select-entiteten för Färdig senast.

        Args:
            coordinator: Integrationens huvudkoordinator.
            entry_id: Konfigurationspostens unika ID.
        """
        super().__init__(
            coordinator,
            entry_id,
            ENTITY_ID_SUFFIX_READY_BY_TIME_SELECT,
        )
        self._attr_options = list(READY_BY_TIME_OPTIONS)
        self._attr_current_option: str | None = DEFAULT_READY_BY_TIME_OPTION

    async def async_added_to_hass(self) -> None:
        """Återställer senast valda sluttid och registrerar entiteten hos koordinatorn."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state in READY_BY_TIME_OPTIONS:
            self._attr_current_option = last_state.state
        else:
            self._attr_current_option = DEFAULT_READY_BY_TIME_OPTION

        self.coordinator.register_internal_entity(
            self._entity_suffix,
            self.entity_id,
            lambda: self._attr_current_option,
        )

    async def async_select_option(self, option: str) -> None:
        """Uppdaterar valt klockslag för Färdig senast och triggar omedelbar omvärdering.

        Args:
            option: Det nya sluttidsalternativet (t.ex. '07:00' eller 'Ingen sluttid').
        """
        if option not in self._attr_options:
            _LOGGER.warning(
                "Ogiltigt alternativ '%s' för %s (tillåtna: %s).",
                option,
                self.entity_id,
                self._attr_options,
            )
            return

        if self._attr_current_option != option:
            self._attr_current_option = option
            self.async_write_ha_state()
            _LOGGER.info("Färdig senast ändrad till '%s'.", option)
            await self.coordinator.async_wait_pending_refresh()
