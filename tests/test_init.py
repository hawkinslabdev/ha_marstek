"""Tests for Marstek setup, availability, and repairs."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import MagicMock

from aiomarstek import MarstekDeviceInfo
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.setup import async_setup_component

from .conftest import HOST
from custom_components.marstek_hacs.const import (
    DOMAIN,
    UNAVAILABLE_POLLS,
    UNREACHABLE_POLLS,
)
from custom_components.marstek_hacs.coordinator import SCAN_INTERVAL

ERROR_STATE = "sensor.marstek_venus_e_3_0_error_state"
SOC = "sensor.marstek_venus_e_3_0_state_of_charge"


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_missed_polls_keep_last_values(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    udp_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Entities keep their last values until several polls in a row fail."""
    udp_client.get_device_status.return_value = replace(
        udp_client.get_device_status.return_value, battery_soc=55
    )
    await _poll(hass, freezer)
    udp_client.get_device_status.side_effect = TimeoutError

    for _ in range(UNAVAILABLE_POLLS - 1):
        await _poll(hass, freezer)
    assert hass.states.get(SOC).state == "55"
    assert hass.states.get(ERROR_STATE).state == "no_response"

    await _poll(hass, freezer)
    assert hass.states.get(SOC).state == "unavailable"


async def test_unreachable_repair(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    udp_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A repair issue appears after repeated silent polls and clears on recovery."""
    issue_id = f"open_api_unreachable_{init_integration.entry_id}"
    status = udp_client.get_device_status.return_value
    udp_client.get_device_status.side_effect = TimeoutError

    for _ in range(UNREACHABLE_POLLS - 1):
        await _poll(hass, freezer)
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None
    assert hass.states.get(SOC).state == "unavailable"

    await _poll(hass, freezer)
    issue = issue_registry.async_get_issue(DOMAIN, issue_id)
    assert issue.translation_placeholders == {"host": HOST}

    udp_client.get_device_status.side_effect = None
    udp_client.get_device_status.return_value = status
    await _poll(hass, freezer)
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None


async def test_unreachable_repair_clears_after_reload(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    udp_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
) -> None:
    """The repair issue clears when a reload, such as a reconfigure, restores contact."""
    issue_id = f"open_api_unreachable_{init_integration.entry_id}"
    udp_client.get_device_status.side_effect = TimeoutError
    for _ in range(UNREACHABLE_POLLS):
        await _poll(hass, freezer)
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is not None

    udp_client.get_device_status.side_effect = None
    await hass.config_entries.async_reload(init_integration.entry_id)
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None


async def test_error_state_and_logging(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    udp_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The error state sensor stays available and logs name the device address."""
    status = udp_client.get_device_status.return_value
    assert hass.states.get(ERROR_STATE).state == "none"

    udp_client.get_device_status.side_effect = TimeoutError
    for _ in range(UNAVAILABLE_POLLS):
        await _poll(hass, freezer)
    assert hass.states.get(ERROR_STATE).state == "no_response"
    assert f"{HOST}:30000" in caplog.text
    assert "no response" in caplog.text

    udp_client.get_device_status.side_effect = OSError("Network is unreachable")
    await _poll(hass, freezer)
    assert hass.states.get(ERROR_STATE).state == "network_error"

    udp_client.get_device_status.side_effect = None
    udp_client.get_device_status.return_value = status
    await _poll(hass, freezer)
    assert hass.states.get(ERROR_STATE).state == "none"
    assert f"Marstek {HOST}:30000 data recovered" in caplog.text


async def test_poll_interval_and_timeout(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    udp_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The device is polled once a minute with a 5 second request timeout."""
    await _poll(hass, freezer)
    calls = udp_client.get_device_status.call_count
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert udp_client.get_device_status.call_count == calls

    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert udp_client.get_device_status.call_count == calls + 1
    assert udp_client.get_device_status.call_args.kwargs["timeout"] == 5.0


async def test_firmware_refreshed_after_outage(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    udp_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Device info is re-read after a missed poll and updates the firmware."""
    await _poll(hass, freezer)
    assert udp_client.get_device_info.call_count == 1

    status = udp_client.get_device_status.return_value
    udp_client.get_device_status.side_effect = TimeoutError
    await _poll(hass, freezer)
    udp_client.get_device_status.side_effect = None
    udp_client.get_device_status.return_value = status
    udp_client.get_device_info.return_value = replace(
        udp_client.get_device_info.return_value, version=150
    )
    await _poll(hass, freezer)

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, init_integration.unique_id), init_integration.entry_id
    )
    assert device.sw_version == "150"


async def test_legacy_entity_ids_migrated(
    hass: HomeAssistant,
    udp_client: MagicMock,
    device_info: MarstekDeviceInfo,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Entity IDs carrying the raw device type and firmware are renamed."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=device_info.stable_id, data={CONF_HOST: HOST}
    )
    entry.add_to_hass(hass)
    legacy = entity_registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{device_info.stable_id}_battery_soc",
        config_entry=entry,
        suggested_object_id="marstek_vnse3_0_v147_battery_level",
    )
    custom = entity_registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{device_info.stable_id}_battery_power",
        config_entry=entry,
        suggested_object_id="my_battery_power",
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    migrated = entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{device_info.stable_id}_battery_soc"
    )
    assert legacy.entity_id == "sensor.marstek_vnse3_0_v147_battery_level"
    assert migrated == "sensor.marstek_venus_e_3_0_battery_level"
    assert entity_registry.async_get(custom.entity_id) is not None
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, device_info.stable_id), entry.entry_id
    )
    assert device.name == "Marstek Venus E 3.0"


async def test_brand_icon_served(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """The bundled brand icon is served for the integration domain."""
    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()
    response = await client.get(f"/api/brands/integration/{DOMAIN}/icon.png")
    assert response.status == 200
    assert response.content_type == "image/png"
