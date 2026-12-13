"""EVCC enable switch."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .evcc import AblEvccController
from .serial import AblSerialReceiver, decode_outlet_enabled


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime_data = hass.data[DOMAIN][entry.entry_id]
    controller: AblEvccController = runtime_data["evcc"]
    receiver: AblSerialReceiver = runtime_data["receiver"]
    async_add_entities(
        [
            AblEvccEnableSwitch(entry, controller),
            AblOutletPowerSwitch(entry, receiver),
        ]
    )


class AblEvccEnableSwitch(SwitchEntity):
    """Expose EVCC Enable/Disable independently from physical wallbox state."""

    _attr_has_entity_name = True
    _attr_name = "EVCC-Ladefreigabe"
    _attr_icon = "mdi:ev-station"

    def __init__(self, entry: ConfigEntry, controller: AblEvccController) -> None:
        self.controller = controller
        self._attr_unique_id = f"{entry.entry_id}_evcc_enable"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="ABL",
            model="eMH1",
        )
        controller.add_listener(self._updated)

    @property
    def is_on(self) -> bool:
        return self.controller.enabled

    async def async_turn_on(self, **kwargs: object) -> None:
        await self.controller.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: object) -> None:
        await self.controller.async_set_enabled(False)

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()


class AblOutletPowerSwitch(SwitchEntity):
    """Expose the physical ABL outlet enable state, separate from EVCC intent."""

    _attr_has_entity_name = True
    _attr_translation_key = "outlet_power"
    _attr_icon = "mdi:power"

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        self.receiver = receiver
        self._attr_unique_id = f"{entry.entry_id}_outlet_power"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="ABL",
            model="eMH1",
        )
        receiver.add_listener(self._updated)

    @property
    def is_on(self) -> bool | None:
        """Return the physical state reported by the wallbox, not the last command."""
        return decode_outlet_enabled(self.receiver.registers)

    async def async_turn_on(self, **kwargs: object) -> None:
        """Enable the physical outlet using ABL state command A1A1."""
        if not await self.receiver.async_set_outlet_enabled(True):
            raise OSError("ABL did not confirm the physical outlet enable command")

    async def async_turn_off(self, **kwargs: object) -> None:
        """Disable the physical outlet using ABL state command E0E0."""
        if not await self.receiver.async_set_outlet_enabled(False):
            raise OSError("ABL did not confirm the physical outlet disable command")

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()
