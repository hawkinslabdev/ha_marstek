"""Tests for the Marstek config flow."""

from dataclasses import replace
from unittest.mock import MagicMock, patch

from aiomarstek import MarstekDeviceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import BLE_MAC, HOST
from custom_components.marstek_hacs.const import CONF_BLE_MAC, DOMAIN


async def _manual_flow(hass: HomeAssistant, user_input: dict) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "manual"}
    )
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


async def test_manual_default_port(hass: HomeAssistant, udp_client: MagicMock) -> None:
    """Manual setup without a port uses the default Open API port."""
    result = await _manual_flow(hass, {CONF_HOST: HOST})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PORT] == 30000
    assert result["title"] == f"Marstek Venus E 3.0 ({HOST})"
    assert result["result"].unique_id == BLE_MAC


async def test_manual_venus_mini(hass: HomeAssistant, udp_client: MagicMock) -> None:
    """Venus Mini (VNSEM-0) is a supported device type."""
    udp_client.get_device_info.return_value = MarstekDeviceInfo.from_response(
        {"device": "VNSEM-0", "ver": 147, "ble_mac": BLE_MAC}, HOST
    )
    result = await _manual_flow(hass, {CONF_HOST: HOST})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Marstek Venus Mini ({HOST})"


async def test_manual_finds_custom_port(
    hass: HomeAssistant, udp_client: MagicMock
) -> None:
    """Manual setup scans for the Open API port when the default does not answer."""
    device_info = udp_client.get_device_info.return_value
    udp_client.get_device_info.side_effect = [TimeoutError, device_info]
    with patch(
        "custom_components.marstek_hacs.config_flow.async_find_port", return_value=50123
    ):
        result = await _manual_flow(hass, {CONF_HOST: HOST})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PORT] == 50123


async def test_manual_explicit_port(hass: HomeAssistant, udp_client: MagicMock) -> None:
    """Manual setup with an explicit port skips the scan."""
    with patch("custom_components.marstek_hacs.config_flow.async_find_port") as find:
        result = await _manual_flow(hass, {CONF_HOST: HOST, CONF_PORT: 50200})
    find.assert_not_called()
    assert result["data"][CONF_PORT] == 50200


async def test_manual_port_not_found(
    hass: HomeAssistant, udp_client: MagicMock
) -> None:
    """Manual setup reports a connection error when no port answers."""
    udp_client.get_device_info.side_effect = TimeoutError
    with patch(
        "custom_components.marstek_hacs.config_flow.async_find_port", return_value=None
    ):
        result = await _manual_flow(hass, {CONF_HOST: HOST})
    assert result["errors"] == {"base": "cannot_connect"}


NEW_HOST = "192.168.1.60"
NEW_AP_MAC = "ffeeddccbbaa"
OTHER_BLE_MAC = "665544332211"


async def _reconfigure(
    hass: HomeAssistant, entry: MockConfigEntry, user_input: dict
) -> dict:
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    await hass.async_block_till_done()
    return result


async def test_manual_known_device_on_other_access_point(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """Adding a known device again updates its entry, whatever its access point."""
    udp_client.get_device_info.return_value = replace(
        udp_client.get_device_info.return_value,
        ip=NEW_HOST,
        mac=NEW_AP_MAC,
        wifi_mac=NEW_AP_MAC,
    )
    result = await _manual_flow(hass, {CONF_HOST: NEW_HOST})
    await hass.async_block_till_done()
    assert result["reason"] == "already_configured"
    assert init_integration.data[CONF_HOST] == NEW_HOST


async def test_manual_second_device_on_same_access_point(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """Two devices behind one access point are separate devices."""
    udp_client.get_device_info.return_value = replace(
        udp_client.get_device_info.return_value, ip=NEW_HOST, ble_mac=OTHER_BLE_MAC
    )
    result = await _manual_flow(hass, {CONF_HOST: NEW_HOST})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == OTHER_BLE_MAC


async def test_manual_without_ble_mac(
    hass: HomeAssistant, udp_client: MagicMock
) -> None:
    """A device that only reports its access point has no identity."""
    udp_client.get_device_info.return_value = replace(
        udp_client.get_device_info.return_value, ble_mac=""
    )
    result = await _manual_flow(hass, {CONF_HOST: HOST})
    assert result["reason"] == "missing_unique_id"


async def test_reconfigure(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    udp_client: MagicMock,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    """A device moved to another access point keeps its device and entities."""
    entry_id = init_integration.entry_id
    entities = {
        (entity.entity_id, entity.unique_id)
        for entity in er.async_entries_for_config_entry(entity_registry, entry_id)
    }
    devices = {
        device.id
        for device in dr.async_entries_for_config_entry(device_registry, entry_id)
    }
    hass.config_entries.async_update_entry(
        init_integration, title=f"Marstek Venus E 3.0 ({HOST})"
    )
    udp_client.get_device_info.return_value = replace(
        udp_client.get_device_info.return_value,
        ip=NEW_HOST,
        mac=NEW_AP_MAC,
        wifi_mac=NEW_AP_MAC,
    )
    result = await _reconfigure(
        hass, init_integration, {CONF_HOST: NEW_HOST, CONF_PORT: 50200}
    )
    assert result["reason"] == "reconfigure_successful"
    assert init_integration.data[CONF_HOST] == NEW_HOST
    assert init_integration.data[CONF_PORT] == 50200
    assert init_integration.title == f"Marstek Venus E 3.0 ({NEW_HOST})"
    assert init_integration.runtime_data.device_ip == NEW_HOST
    assert init_integration.runtime_data.port == 50200
    assert entities == {
        (entity.entity_id, entity.unique_id)
        for entity in er.async_entries_for_config_entry(entity_registry, entry_id)
    }
    assert devices == {
        device.id
        for device in dr.async_entries_for_config_entry(device_registry, entry_id)
    }


async def test_reconfigure_other_device(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """Reconfigure refuses another device, even behind the same access point."""
    udp_client.get_device_info.return_value = replace(
        udp_client.get_device_info.return_value, ip=NEW_HOST, ble_mac=OTHER_BLE_MAC
    )
    result = await _reconfigure(hass, init_integration, {CONF_HOST: NEW_HOST})
    assert result["reason"] == "unique_id_mismatch"
    assert init_integration.data[CONF_HOST] == HOST


async def test_reconfigure_confirms_unknown_identity(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """An entry without a BLE MAC asks for confirmation once and stores it."""
    hass.config_entries.async_update_entry(init_integration, data={CONF_HOST: HOST})
    udp_client.get_device_info.return_value = replace(
        udp_client.get_device_info.return_value, ip=NEW_HOST
    )
    result = await _reconfigure(hass, init_integration, {CONF_HOST: NEW_HOST})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure_confirm"
    assert init_integration.data[CONF_HOST] == HOST

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert init_integration.data[CONF_HOST] == NEW_HOST
    assert init_integration.data[CONF_BLE_MAC] == BLE_MAC


async def test_reconfigure_unknown_identity_of_other_entry(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """An entry without a BLE MAC cannot take over the device of another entry."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id="old", data={CONF_HOST: NEW_HOST})
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, {CONF_HOST: HOST})
    assert result["reason"] == "already_configured"


async def test_reconfigure_retry_after_error(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """Reconfigure keeps the form open on a connection error and accepts a retry."""
    user_input = {CONF_HOST: HOST, CONF_PORT: 50200}
    udp_client.get_device_info.side_effect = TimeoutError
    result = await _reconfigure(hass, init_integration, user_input)
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": "cannot_connect"}

    udp_client.get_device_info.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
