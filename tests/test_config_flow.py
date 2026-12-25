"""Tests for the Marstek config flow."""

from unittest.mock import MagicMock, patch

from aiomarstek import MarstekDeviceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import HOST
from custom_components.marstek_hacs.const import DOMAIN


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


async def test_manual_venus_mini(hass: HomeAssistant, udp_client: MagicMock) -> None:
    """Venus Mini (VNSEM-0) is a supported device type."""
    udp_client.get_device_info.return_value = MarstekDeviceInfo.from_response(
        {"device": "VNSEM-0", "ver": 147, "wifi_mac": "aabbccddeeff"}, HOST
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


async def test_reconfigure(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """Reconfigure moves the entry to a new host and port and reloads it."""
    hass.config_entries.async_update_entry(
        init_integration, title=f"Marstek Venus E 3.0 ({HOST})"
    )
    result = await init_integration.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    udp_client.get_device_info.return_value = MarstekDeviceInfo.from_response(
        {"device": "VNSE3-0", "ver": 147, "wifi_mac": "aabbccddeeff"}, NEW_HOST
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: 50200}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert init_integration.data == {CONF_HOST: NEW_HOST, CONF_PORT: 50200}
    assert init_integration.title == f"Marstek Venus E 3.0 ({NEW_HOST})"
    assert init_integration.runtime_data.device_ip == NEW_HOST
    assert init_integration.runtime_data.port == 50200


async def test_reconfigure_other_device(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """Reconfigure refuses an address that belongs to another device."""
    udp_client.get_device_info.return_value = MarstekDeviceInfo.from_response(
        {"device": "VNSE3-0", "ver": 147, "wifi_mac": "112233445566"}, NEW_HOST
    )
    result = await init_integration.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    assert result["reason"] == "unique_id_mismatch"
    assert init_integration.data[CONF_HOST] == HOST


async def test_reconfigure_retry_after_error(
    hass: HomeAssistant, init_integration: MockConfigEntry, udp_client: MagicMock
) -> None:
    """Reconfigure keeps the form open on a connection error and accepts a retry."""
    result = await init_integration.start_reconfigure_flow(hass)
    udp_client.get_device_info.side_effect = TimeoutError
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PORT: 50200}
    )
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": "cannot_connect"}

    udp_client.get_device_info.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PORT: 50200}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
