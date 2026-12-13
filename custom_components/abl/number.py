"""Number platform for the ABL eMH1 charging current setpoint."""

from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .current import decode_hardware_max_current
from .serial import AblSerialReceiver

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the charging current number entity."""
    receiver: AblSerialReceiver = hass.data[DOMAIN][entry.entry_id]["receiver"]
    async_add_entities([AblChargingCurrentNumber(entry, receiver)])


class AblChargingCurrentNumber(NumberEntity):
    """Set the ABL current limit from zero to the detected hardware maximum."""

    _attr_has_entity_name = True
    _attr_name = "Ladestromvorgabe"
    _attr_icon = "mdi:current-ac"
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        """Initialize the number entity."""
        self._receiver = receiver
        self._attr_unique_id = f"{entry.entry_id}_charging_current"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="ABL eMH1",
            manufacturer="ABL",
            model="eMH1",
        )
        receiver.add_listener(self._handle_receiver_update)

    @property
    def native_max_value(self) -> float:
        """Use the currently decoded hardware maximum as the slider limit."""
        return float(decode_hardware_max_current(self._receiver.registers) or 0)

    @property
    def native_value(self) -> float | None:
        """Return the last value confirmed by the wallbox."""
        value = self._receiver.current_setpoint
        return float(value) if value is not None else None

    @property
    def available(self) -> bool:
        """Do not offer a writable control until the hardware limit is known."""
        return (
            super().available
            and decode_hardware_max_current(self._receiver.registers) is not None
        )

    @callback
    def _handle_receiver_update(self) -> None:
        """Refresh dynamic slider limits and the confirmed value."""
        self.async_write_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        """Write the selected ampere value and wait for the ABL acknowledgement."""
        if not float(value).is_integer():
            raise ValueError("The charging current must use whole ampere steps")
        try:
            success = await self._receiver.async_write_current(int(value))
        except (OSError, ValueError) as err:
            _LOGGER.error("Unable to set ABL charging current: %s", err)
            raise
        if not success:
            raise OSError("ABL did not confirm the charging current setpoint")
