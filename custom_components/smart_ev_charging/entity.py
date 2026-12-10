# Version: 2026-12-10 - Gemensam DeviceInfo-hjälpare och entitetsbas med DeviceEntryType.SERVICE och _attr_has_entity_name
"""Gemensamma basklasser och enhetsinformation för Avancerad Elbilsladdning."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_NAME, DOMAIN, INTEGRATION_VERSION
from .coordinator import SmartEVChargingCoordinator


def build_device_info(entry_id: str) -> DeviceInfo:
    """Bygger enhetlig och typad DeviceInfo för samtliga entiteter i integrationen.

    Args:
        entry_id: Konfigurationspostens unika ID.

    Returns:
        Ett DeviceInfo-objekt konfigurerat som tjänst (DeviceEntryType.SERVICE).
    """
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name=DEFAULT_NAME,
        manufacturer="AlleHj",
        model=DEFAULT_NAME,
        sw_version=INTEGRATION_VERSION,
        entry_type=DeviceEntryType.SERVICE,
    )


class SmartEVChargingEntity(Entity):
    """Gemensam basmixin för fristående styr-entiteter (switch, number, select)."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        coordinator: SmartEVChargingCoordinator,
        entry_id: str,
        entity_suffix: str,
    ) -> None:
        """Initialiserar grundattribut, unique_id, translation_key och enhetskoppling.

        Args:
            coordinator: Integrationens huvudkoordinator.
            entry_id: Konfigurationspostens ID.
            entity_suffix: Suffix som används för unique_id och translation_key.
        """
        self.coordinator = coordinator
        self._entry_id = entry_id
        self._entity_suffix = entity_suffix
        self._attr_unique_id = f"{entry_id}_{entity_suffix}"
        self._attr_translation_key = entity_suffix
        self._attr_device_info = build_device_info(entry_id)


class SmartEVChargingCoordinatorEntity(CoordinatorEntity[SmartEVChargingCoordinator]):
    """Gemensam basklass för koordinatorstyrda sensorer i Avancerad Elbilsladdning."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SmartEVChargingCoordinator,
        entry_id: str,
        entity_suffix: str,
    ) -> None:
        """Initialiserar koordinatorbunden entitet med unique_id och DeviceInfo.

        Args:
            coordinator: Integrationens huvudkoordinator.
            entry_id: Konfigurationspostens ID.
            entity_suffix: Suffix som används för unique_id och translation_key.
        """
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._entity_suffix = entity_suffix
        self._attr_unique_id = f"{entry_id}_{entity_suffix}"
        self._attr_translation_key = entity_suffix
        self._attr_device_info = build_device_info(entry_id)
