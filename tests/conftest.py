# Version: 2026-12-10 - Kompatibilitet med HA Core/CI pytest-plugins + autouse caplog-vakt mot deprecations och ERROR
"""Gemensamma fixturer och loggvakter för tester av Avancerad Elbilsladdning (smart_ev_charging)."""

import importlib.util
import logging
import threading
from collections.abc import AsyncGenerator, Generator
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

if importlib.util.find_spec("pytest_homeassistant") is not None:
    from pytest_homeassistant.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_mock_service,
    )
else:
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_mock_service,
    )

    pytest_plugins = "pytest_homeassistant_custom_component"

__all__ = ["MockConfigEntry", "async_fire_time_changed", "async_mock_service"]


def pytest_configure(config: pytest.Config) -> None:
    """Lägger till riktat varningsfilter för internt HA Core aiohttp-brus utan att röra centrala pytest.ini."""
    config.addinivalue_line(
        "filterwarnings",
        r"ignore:Setting custom ClientSession\.close attribute is discouraged:DeprecationWarning:homeassistant\.helpers\.aiohttp_client",
    )


@pytest.fixture(autouse=True)
def restore_timezone() -> Generator[None]:
    """Återställer Home Assistants standardtidszon efter varje test."""
    default_tz = dt_util.get_default_time_zone()
    yield
    dt_util.set_default_time_zone(default_tz)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations: None,
) -> Generator[None]:
    """Aktiverar laddning av custom_components i testmiljön."""
    yield


@pytest.fixture(name="skip_notifications", autouse=True)
def skip_notifications_fixture() -> Generator[None]:
    """Förhindrar sidoeffekter från persistent_notification under enhetstester."""
    with (
        patch("homeassistant.components.persistent_notification.async_create"),
        patch("homeassistant.components.persistent_notification.async_dismiss"),
    ):
        yield


@pytest.fixture(name="elpris_kvart_setup")
def elpris_kvart_setup_fixture(hass: HomeAssistant) -> str:
    """Registrerar en mockad Elpris Kvart-konfigurationspost och prissensor i EntityRegistry.

    Returns:
        Entitets-ID för den registrerade Elpris Kvart-sensorn.
    """
    elpris_entry = MockConfigEntry(
        domain="elpris_kvart",
        title="Elpris Kvart (SE4)",
        data={"price_area": "SE4"},
        entry_id="mock_elpris_kvart_entry_se4",
    )
    elpris_entry.add_to_hass(hass)

    ent_reg = er.async_get(hass)
    reg_entry = ent_reg.async_get_or_create(
        domain="sensor",
        platform="elpris_kvart",
        unique_id="mock_elpris_kvart_se4_ore_spot_vat",
        config_entry=elpris_entry,
        suggested_object_id="elpris_kvart_se4_spotpris",
    )
    hass.states.async_set(
        reg_entry.entity_id,
        "50.0",
        {"unit_of_measurement": "öre/kWh", "price_area": "SE4", "raw_today": []},
    )
    return reg_entry.entity_id


@pytest.fixture(autouse=True)
def verify_no_deprecations_or_errors(
    caplog: pytest.LogCaptureFixture,
    request: pytest.FixtureRequest,
) -> Generator[None]:
    """Kontrollerar caplog efter varje test och fäller utfasningsvarningar samt oväntade ERROR."""
    yield

    allow_error_logs = request.node.get_closest_marker("allow_error_logs") is not None

    deprecation_markers = (
        "detected that custom integration",
        "deprecated",
        "is using state class",
        "is not a valid unit",
    )

    for record in caplog.records:
        message_lower = record.getMessage().lower()
        for marker in deprecation_markers:
            if marker in message_lower and (
                "smart_ev_charging" in message_lower
                or record.name.startswith("homeassistant")
                or record.name.startswith("custom_components.smart_ev_charging")
            ):
                pytest.fail(
                    f"Utfasnings- eller valideringsvarning loggades i {record.name}: "
                    f"{record.getMessage()}"
                )

        if not allow_error_logs and record.levelno >= logging.ERROR:
            pytest.fail(
                f"Oväntad ERROR loggades under testet ({record.name}): "
                f"{record.getMessage()}"
            )


@pytest.fixture(autouse=True)
async def ensure_cleanup(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Säkerställer att schemalagda timers och bakgrundstrådar städas upp efter test."""
    yield
    await hass.async_block_till_done()

    future = dt_util.utcnow() + timedelta(seconds=300)
    async_fire_time_changed(hass, future)
    await hass.async_block_till_done()

    for thread in threading.enumerate():
        if "_run_safe_shutdown_loop" in thread.name:
            thread.name = f"waitpid-suppressed-{thread.name}"
