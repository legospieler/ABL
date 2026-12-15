"""Config flow for ABL eMH1 wallboxes sharing one RS485 adapter."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SerialPortSelector,
    SerialPortSelectorConfig,
)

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
                await self.async_set_unique_id(f"{device}:{address}")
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

    @staticmethod
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Return the external phase-switch options flow."""
        return AblOptionsFlow(config_entry)


class AblOptionsFlow(config_entries.OptionsFlow):
    """Configure the external phase relay and its independent feedback mapping."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, str | bool] | None = None
    ) -> FlowResult:
        """Select external relay and feedback entities."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        switch_field = (
            vol.Required(
                "phase_switch_entity",
                default=options["phase_switch_entity"],
            )
            if options.get("phase_switch_entity")
            else vol.Required("phase_switch_entity")
        )
        feedback_field = (
            vol.Required(
                "phase_feedback_entity",
                default=options["phase_feedback_entity"],
            )
            if options.get("phase_feedback_entity")
            else vol.Required("phase_feedback_entity")
        )
        schema = vol.Schema(
            {
                switch_field: EntitySelector(EntitySelectorConfig(domain="switch")),
                feedback_field: EntitySelector(
                    EntitySelectorConfig(domain="binary_sensor")
                ),
                vol.Optional(
                    "phase_switch_inverted",
                    default=options.get("phase_switch_inverted", False),
                ): bool,
                vol.Optional(
                    "phase_feedback_inverted",
                    default=options.get("phase_feedback_inverted", False),
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
