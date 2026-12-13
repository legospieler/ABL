"""Config flow for ABL eMH1."""

from pathlib import PurePosixPath

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult

from .const import BAUDRATES, CONF_BAUDRATE, CONF_DEVICE, DEFAULT_BAUDRATE, DOMAIN


class AblConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ABL eMH1."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, str | int] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            device = str(user_input[CONF_DEVICE]).strip()
            if not PurePosixPath(device).is_absolute():
                errors["base"] = "invalid_path"
            else:
                await self.async_set_unique_id(device)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"ABL eMH1 ({device.rsplit('/', maxsplit=1)[-1]})",
                    data={
                        CONF_DEVICE: device,
                        CONF_BAUDRATE: user_input[CONF_BAUDRATE],
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE, default="/dev/ttyUSB0"): str,
                vol.Required(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): vol.In(
                    BAUDRATES
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
