"""Config flow for ABL eMH1 wallboxes sharing one RS485 adapter."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import SerialPortSelector, SerialPortSelectorConfig

from .const import (
    BAUDRATES,
    CONF_BAUDRATE,
    CONF_DEVICE,
    CONF_DEVICE_ADDRESS,
    CONF_NAME,
    DEFAULT_BAUDRATE,
    DEFAULT_DEVICE_ADDRESS,
    DOMAIN,
)


class AblConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle one wallbox on a shared physical RS485 bus."""

    VERSION = 2

    async def async_step_user(
        self, user_input: dict[str, str | int] | None = None
    ) -> FlowResult:
        """Configure the serial bus and one Modbus slave."""
        errors: dict[str, str] = {}
        if user_input is not None:
            device = str(user_input[CONF_DEVICE]).strip()
            address = int(user_input[CONF_DEVICE_ADDRESS])
            name = str(user_input[CONF_NAME]).strip()
            if not 1 <= address <= 247:
                errors[CONF_DEVICE_ADDRESS] = "invalid_address"
            elif not name:
                errors[CONF_NAME] = "required"
            elif any(
                existing.data.get(CONF_DEVICE) == device
                and existing.data.get(CONF_BAUDRATE) != user_input[CONF_BAUDRATE]
                for existing in self.hass.config_entries.async_entries(DOMAIN)
            ):
                errors["base"] = "baudrate_mismatch"
            else:
                unique_id = f"{device}:{address}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_DEVICE: device,
                        CONF_BAUDRATE: user_input[CONF_BAUDRATE],
                        CONF_DEVICE_ADDRESS: address,
                        CONF_NAME: name,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default="ABL eMH1"): str,
                vol.Required(CONF_DEVICE): SerialPortSelector(
                    SerialPortSelectorConfig()
                ),
                vol.Required(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): vol.In(
                    BAUDRATES
                ),
                vol.Required(
                    CONF_DEVICE_ADDRESS, default=DEFAULT_DEVICE_ADDRESS
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=247)),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
