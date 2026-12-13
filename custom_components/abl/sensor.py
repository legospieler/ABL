"""Sensor platform for ABL eMH1."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ABL eMH1 sensors."""
    async_add_entities([AblProtocolStatusSensor(entry)])


class AblProtocolStatusSensor(SensorEntity):
    """Expose whether protocol support has been implemented."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Protokollstatus"
    _attr_icon = "mdi:serial-port"
    _attr_native_value = "Treiber noch nicht implementiert"

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the diagnostic sensor."""
        self._attr_unique_id = f"{entry.entry_id}_protocol_status"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="ABL eMH1",
            manufacturer="ABL",
            model="eMH1",
        )
