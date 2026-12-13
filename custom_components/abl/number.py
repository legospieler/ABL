"""Number entities for direct ABL and EVCC current setpoints."""

from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .current import decode_hardware_max_current
from .evcc import AblEvccController
from .serial import AblSerialReceiver

_LOGGER = logging.getLogger(__name__)


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="ABL",
        model="eMH1",
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    receiver: AblSerialReceiver = hass.data[DOMAIN][entry.entry_id]["receiver"]
    controller: AblEvccController = hass.data[DOMAIN][entry.entry_id]["evcc"]
    async_add_entities(
        [
            AblChargingCurrentNumber(entry, receiver),
            AblEvccCurrentNumber(entry, controller, receiver),
        ]
    )


class AblChargingCurrentNumber(NumberEntity):
    """Direct manual current command to the wallbox."""

    _attr_has_entity_name = True
    _attr_name = "Ladestromvorgabe"
    _attr_icon = "mdi:current-ac"
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        self._receiver = receiver
        self._attr_unique_id = f"{entry.entry_id}_charging_current"
        self._attr_device_info = _device_info(entry)
        receiver.add_listener(self._updated)

    @property
    def native_max_value(self) -> float:
        return float(decode_hardware_max_current(self._receiver.registers) or 0)

    @property
    def native_value(self) -> float | None:
        value = self._receiver.current_setpoint
        return float(value) if value is not None else None

    @property
    def available(self) -> bool:
        return (
            super().available
            and decode_hardware_max_current(self._receiver.registers) is not None
        )

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        if not float(value).is_integer():
            raise ValueError("The charging current must use whole ampere steps")
        try:
            success = await self._receiver.async_write_current(int(value))
        except (OSError, ValueError) as err:
            _LOGGER.error("Unable to set ABL charging current: %s", err)
            raise
        if not success:
            raise OSError("ABL did not confirm the charging current setpoint")


class AblEvccCurrentNumber(NumberEntity):
    """EVCC's retained desired current, separate from the effective ABL value."""

    _attr_has_entity_name = True
    _attr_name = "EVCC-Stromvorgabe"
    _attr_icon = "mdi:current-ac"
    _attr_native_min_value = 0
    _attr_native_max_value = 32
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        entry: ConfigEntry,
        controller: AblEvccController,
        receiver: AblSerialReceiver,
    ) -> None:
        self.controller = controller
        self.receiver = receiver
        self._attr_unique_id = f"{entry.entry_id}_evcc_current"
        self._attr_device_info = _device_info(entry)
        controller.add_listener(self._updated)
        receiver.add_listener(self._updated)

    @property
    def native_max_value(self) -> float:
        return float(decode_hardware_max_current(self.receiver.registers) or 32)

    @property
    def native_value(self) -> float:
        return float(self.controller.current)

    @property
    def available(self) -> bool:
        return (
            super().available
            and decode_hardware_max_current(self.receiver.registers) is not None
        )

    async def async_set_native_value(self, value: float) -> None:
        if not float(value).is_integer():
            raise ValueError("EVCC current must use whole ampere steps")
        await self.controller.async_set_current(int(value))

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()
