# Version: 2026-12-10 - Moderniserad livscykel med SmartEVChargingConfigEntry (runtime_data), Elpris Kvart-kontroll och rätt uppstartsordning
"""Initiering och livscykelhantering för Avancerad Elbilsladdning (smart_ev_charging)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er

from .config_flow import is_elpris_kvart_installed
from .const import (
    CONF_DEBUG_LOGGING,
    CONF_ENABLE_SOLAR_ENTITIES,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
    ELPRIS_KVART_DOMAIN,
    ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH,
    ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER,
    ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER,
    MIN_SCAN_INTERVAL_SECONDS,
)
from .coordinator import SmartEVChargingCoordinator

_LOGGER = logging.getLogger(__name__)
_COMPONENT_LOGGER = logging.getLogger(f"custom_components.{DOMAIN}")

PLATFORMS: list[Platform] = [
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
]


@dataclass
class SmartEVChargingRuntimeData:
    """Typad körningsdata som lagras i entry.runtime_data."""

    coordinator: SmartEVChargingCoordinator


type SmartEVChargingConfigEntry = ConfigEntry[SmartEVChargingRuntimeData]


def _update_logger_level(debug_enabled: bool) -> None:
    """Ställer in loggnivån för integrationens logger baserat på konfigurationen.

    Args:
        debug_enabled: True om utökad debug-loggning är aktiverad.
    """
    if debug_enabled:
        _COMPONENT_LOGGER.setLevel(logging.DEBUG)
    else:
        _COMPONENT_LOGGER.setLevel(logging.INFO)


def _cleanup_disabled_solar_entities(
    hass: HomeAssistant, entry: SmartEVChargingConfigEntry
) -> None:
    """Rensar bort solenergi-entiteter ur EntityRegistry när ingen solsensor är vald.

    Args:
        hass: Home Assistant-instansen.
        entry: Aktuell konfigurationspost.
    """
    ent_reg = er.async_get(hass)
    solar_entities = (
        ("switch", ENTITY_ID_SUFFIX_ENABLE_SOLAR_CHARGING_SWITCH),
        ("number", ENTITY_ID_SUFFIX_SOLAR_BUFFER_NUMBER),
        ("number", ENTITY_ID_SUFFIX_MIN_SOLAR_CHARGE_CURRENT_A_NUMBER),
    )
    for platform_domain, suffix in solar_entities:
        entity_id = ent_reg.async_get_entity_id(
            platform_domain,
            DOMAIN,
            f"{entry.entry_id}_{suffix}",
        )
        if entity_id is not None:
            _COMPONENT_LOGGER.info(
                "Tar bort inaktiverad solenergi-entitet %s då sol-entiteter är avstängda i inställningarna.",
                entity_id,
            )
            ent_reg.async_remove(entity_id)


async def async_options_update_listener(
    hass: HomeAssistant, entry: SmartEVChargingConfigEntry
) -> None:
    """Laddar om konfigurationsposten när användaren sparar ändrade alternativ i UI.

    Args:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten som uppdaterades.
    """
    _LOGGER.info("Alternativ uppdaterade för %s, laddar om integrationen.", entry.title)
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(
    hass: HomeAssistant, entry: SmartEVChargingConfigEntry
) -> bool:
    """Sätter upp Avancerad Elbilsladdning från en konfigurationspost.

    Args:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten som ska laddas.

    Returns:
        True när uppsättningen har slutförts.

    Raises:
        ConfigEntryNotReady: Om den krävda integrationen Elpris Kvart saknas.
    """
    if not is_elpris_kvart_installed(hass):
        raise ConfigEntryNotReady(
            f"Krävd integration 'Elpris Kvart' ({ELPRIS_KVART_DOMAIN}) är inte installerad eller konfigurerad."
        )

    merged_config = {**entry.data, **entry.options}
    _update_logger_level(bool(merged_config.get(CONF_DEBUG_LOGGING, False)))

    raw_interval = merged_config.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS)
    try:
        scan_interval_seconds = max(int(raw_interval), MIN_SCAN_INTERVAL_SECONDS)
    except (TypeError, ValueError):
        scan_interval_seconds = DEFAULT_SCAN_INTERVAL_SECONDS

    if not bool(merged_config.get(CONF_ENABLE_SOLAR_ENTITIES, False)):
        _cleanup_disabled_solar_entities(hass, entry)

    coordinator = SmartEVChargingCoordinator(hass, entry, scan_interval_seconds)
    entry.runtime_data = SmartEVChargingRuntimeData(coordinator=coordinator)

    # 1. Ladda alla plattformar FÖRST så att interna entiteter skapas och återställs via RestoreEntity
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # 2. Koppla in realtidslyssnare på samtliga externa och interna entiteter
    coordinator.async_setup_listeners()
    entry.async_on_unload(coordinator.async_remove_listeners)
    entry.async_on_unload(entry.add_update_listener(async_options_update_listener))

    async def _handle_ha_stop(_event: Event) -> None:
        """Städar upp lyssnare vid nedstängning av Home Assistant."""
        coordinator.async_remove_listeners()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _handle_ha_stop)
    )

    # 3. Kör första utvärdering nu när alla återställda entitetstillstånd är redo
    await coordinator.async_refresh()

    _COMPONENT_LOGGER.info(
        "%s (%s) är nu uppsatt med uppdateringsintervall %d s.",
        DOMAIN,
        entry.entry_id,
        scan_interval_seconds,
    )
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: SmartEVChargingConfigEntry
) -> bool:
    """Avlastar en konfigurationspost och städar upp samtliga plattformar och lyssnare.

    Args:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten som avlastas.

    Returns:
        True om alla plattformar avlastades utan fel.
    """
    entry.runtime_data.coordinator.async_remove_listeners()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
