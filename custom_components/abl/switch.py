"""EVCC enable switch."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .evcc import AblEvccController


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    controller: AblEvccController = hass.data[DOMAIN][entry.entry_id]["evcc"]
    async_add_entities([AblEvccEnableSwitch(entry, controller)])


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
