"""ABL phase selection entity."""

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .phase_switch import AblPhaseSwitchManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the selector when external phase switching is configured."""
    manager: AblPhaseSwitchManager | None = hass.data[DOMAIN][entry.entry_id].get(
        "phase_switch"
    )
    if manager is not None:
        async_add_entities([AblPhaseSelect(entry, manager)])


class AblPhaseSelect(SelectEntity):
    """Select one or three phases; show only confirmed feedback."""

    _attr_has_entity_name = True
    _attr_translation_key = "phase_count"
    _attr_icon = "mdi:ev-plug-type2"
    _attr_options = ["1", "3"]

    def __init__(self, entry: ConfigEntry, manager: AblPhaseSwitchManager) -> None:
        self.manager = manager
        self._attr_unique_id = f"{entry.entry_id}_phase_count"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="ABL",
            model="eMH1",
        )
        manager.add_listener(self._updated)

    @property
    def current_option(self) -> str | None:
        return self.manager.current_phase

    async def async_select_option(self, option: str) -> None:
        await self.manager.async_set_phase(option)

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()
