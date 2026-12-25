"""Config flow for Marstek integration."""

import logging
from typing import override

from aiomarstek import MarstekDeviceInfo
from probatio import (
    Optional as VolOptional,
    Required as VolRequired,
    Schema as VolSchema,
)

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_MAC, CONF_PORT
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .const import (
    CONF_BLE_MAC,
    CONF_DEVICE_TYPE,
    CONF_VERSION,
    CONF_WIFI_MAC,
    CONF_WIFI_NAME,
    DEFAULT_PORT,
    DOMAIN,
    SCAN_PORTS,
    SUPPORTED_DEVICE_TYPES,
)
from .helpers import async_client, async_find_port, model_name

_LOGGER = logging.getLogger(__name__)

STEP_MANUAL_DATA_SCHEMA = VolSchema(
    {
        VolRequired(CONF_HOST): TextSelector(),
        VolOptional(CONF_PORT): NumberSelector(
            NumberSelectorConfig(min=1, max=65535, mode=NumberSelectorMode.BOX)
        ),
    }
)


class MarstekConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Marstek."""

    discovered_device_options: dict[str, MarstekDeviceInfo]
    reconfigured_device: tuple[MarstekDeviceInfo, int]

    @override
    async def async_step_user(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["discover", "manual"],
        )

    async def async_step_discover(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Handle broadcast device discovery."""
        if user_input and CONF_DEVICE in user_input:
            return await self._async_step_discover_selected_device(user_input)

        data_schema, errors = await self._async_get_discovery_form()

        return self.async_show_form(
            step_id="discover",
            data_schema=data_schema,
            errors=errors,
        )

    async def _async_step_discover_selected_device(
        self, user_input: dict[str, object]
    ) -> ConfigFlowResult:
        """Handle a selected discovered device."""
        errors: dict[str, str] = {}
        host = self.discovered_device_options[str(user_input[CONF_DEVICE])].ip

        try:
            device = await self._async_get_device_from_host(host, DEFAULT_PORT)
        except TimeoutError, OSError:
            errors["base"] = "cannot_connect"
        except TypeError:
            errors["base"] = "device_not_found"
        else:
            return await self._async_create_entry_from_device(device, DEFAULT_PORT)

        return self.async_show_form(
            step_id="discover",
            data_schema=VolSchema({}),
            errors=errors,
        )

    async def _async_get_discovery_form(
        self,
    ) -> tuple[VolSchema, dict[str, str]]:
        """Discover devices and build the selection form."""
        errors: dict[str, str] = {}
        data_schema = VolSchema({})

        _LOGGER.debug("Starting device discovery")
        supported_devices = await self._async_get_supported_discovered_devices(errors)
        if supported_devices is None:
            return data_schema, errors

        data_schema = self._async_build_discovery_schema(supported_devices)
        return data_schema, errors

    async def _async_get_supported_discovered_devices(
        self, errors: dict[str, str]
    ) -> list[MarstekDeviceInfo] | None:
        """Return supported discovered devices or record an error."""
        try:
            async with async_client(self.hass, DEFAULT_PORT) as udp_client:
                discovered_devices = await udp_client.discover_devices()
        except TimeoutError, OSError, TypeError:
            errors["base"] = "discovery_failed"
            return None

        if not discovered_devices:
            errors["base"] = "no_devices_found"
            return None

        supported_devices = [
            device
            for device in discovered_devices
            if device.device_type in SUPPORTED_DEVICE_TYPES
        ]
        if not supported_devices:
            errors["base"] = "unsupported_device"
            return None

        _LOGGER.debug(
            "Discovered %d supported devices out of %d total",
            len(supported_devices),
            len(discovered_devices),
        )
        return supported_devices

    def _async_build_discovery_schema(
        self, supported_devices: list[MarstekDeviceInfo]
    ) -> VolSchema:
        """Build the discovery form schema from supported devices."""
        self.discovered_device_options = {}

        device_options: list[SelectOptionDict] = []
        for index, device in enumerate(supported_devices):
            device_label = f"Marstek {model_name(device.device_type)} ({device.ip or 'Unknown IP'})"
            if any(option["label"] == device_label for option in device_options):
                device_label = f"{device_label} #{index + 1}"

            device_key = str(index)
            self.discovered_device_options[device_key] = device
            device_options.append(
                SelectOptionDict(value=device_key, label=device_label)
            )

        return VolSchema(
            {
                VolRequired(CONF_DEVICE): SelectSelector(
                    SelectSelectorConfig(options=device_options)
                )
            }
        )

    async def async_step_manual(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Handle manual device setup."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self._async_abort_entries_match({CONF_HOST: str(user_input[CONF_HOST])})
            if found := await self._async_get_device_from_input(user_input, errors):
                return await self._async_create_entry_from_device(*found)

        return self.async_show_form(
            step_id="manual",
            data_schema=STEP_MANUAL_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Handle a changed device address or Open API port."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        known_ble_mac = entry.data.get(CONF_BLE_MAC)

        if user_input is not None and (
            found := await self._async_get_device_from_input(user_input, errors)
        ):
            self.reconfigured_device = found
            ble_mac = found[0].ble_mac
            if known_ble_mac:
                if ble_mac != known_ble_mac:
                    return self.async_abort(reason="unique_id_mismatch")
                return self._async_finish_reconfigure()
            if ble_mac:
                self._async_abort_entries_match({CONF_BLE_MAC: ble_mac})
            return await self.async_step_reconfigure_confirm()

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_MANUAL_DATA_SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )

    async def async_step_reconfigure_confirm(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Confirm the device for an entry that stores no BLE MAC."""
        if user_input is not None:
            return self._async_finish_reconfigure()

        device, _ = self.reconfigured_device
        return self.async_show_form(
            step_id="reconfigure_confirm",
            description_placeholders={
                "model": model_name(device.device_type),
                "host": device.ip,
            },
        )

    def _async_finish_reconfigure(self) -> ConfigFlowResult:
        """Store the new address and reload the entry."""
        entry = self._get_reconfigure_entry()
        device, port = self.reconfigured_device
        return self.async_update_reload_and_abort(
            entry,
            title=entry.title.replace(f"({entry.data[CONF_HOST]})", f"({device.ip})"),
            data_updates={
                CONF_HOST: device.ip,
                CONF_PORT: port,
                CONF_BLE_MAC: device.ble_mac,
            },
        )

    async def _async_get_device_from_input(
        self, user_input: dict[str, object], errors: dict[str, str]
    ) -> tuple[MarstekDeviceInfo, int] | None:
        """Return the supported device at an entered address or record an error."""
        try:
            device, port = await self._async_get_device_on_any_port(
                str(user_input[CONF_HOST]), user_input.get(CONF_PORT)
            )
        except TimeoutError, OSError:
            errors["base"] = "cannot_connect"
        except TypeError:
            errors["base"] = "device_not_found"
        else:
            if device.device_type in SUPPORTED_DEVICE_TYPES:
                return device, port
            errors["base"] = "unsupported_device"
        return None

    async def _async_get_device_on_any_port(
        self, host: str, port: object
    ) -> tuple[MarstekDeviceInfo, int]:
        """Fetch device information on a given port, or find the Open API port."""
        if port is not None:
            port = int(port)
            return await self._async_get_device_from_host(host, port), port
        try:
            device = await self._async_get_device_from_host(host, DEFAULT_PORT)
        except TimeoutError, OSError:
            _LOGGER.debug("No reply from %s on port %s, scanning", host, DEFAULT_PORT)
            if (found := await async_find_port(host, SCAN_PORTS)) is None:
                raise
            return await self._async_get_device_from_host(host, found), found
        return device, DEFAULT_PORT

    async def _async_get_device_from_host(
        self, host: str, port: int
    ) -> MarstekDeviceInfo:
        """Fetch device information from a specific host."""
        async with async_client(self.hass, port) as udp_client:
            return await udp_client.get_device_info(host)

    async def _async_create_entry_from_device(
        self, device: MarstekDeviceInfo, port: int
    ) -> ConfigFlowResult:
        """Create a config entry from normalized Marstek device data."""
        if device.device_type not in SUPPORTED_DEVICE_TYPES:
            return self.async_abort(reason="unsupported_device")

        if not device.ble_mac:
            return self.async_abort(reason="missing_unique_id")

        # wifi_mac is the access point's BSSID; older entries used it as unique ID
        unique_id = next(
            (
                entry.unique_id
                for entry in self._async_current_entries()
                if entry.data.get(CONF_BLE_MAC) == device.ble_mac
            ),
            device.ble_mac,
        )

        _LOGGER.debug(
            "Check device uniqueness: IP=%s, MAC=%s, unique_id=%s",
            device.ip,
            device.mac,
            unique_id,
        )
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: device.ip, CONF_PORT: port}
        )

        return self.async_create_entry(
            title=f"Marstek {model_name(device.device_type)} ({device.ip})",
            data={
                CONF_HOST: device.ip,
                CONF_PORT: port,
                CONF_MAC: device.mac,
                CONF_DEVICE_TYPE: device.device_type,
                CONF_VERSION: device.version,
                CONF_WIFI_NAME: device.wifi_name,
                CONF_WIFI_MAC: device.wifi_mac,
                CONF_BLE_MAC: device.ble_mac,
            },
        )
