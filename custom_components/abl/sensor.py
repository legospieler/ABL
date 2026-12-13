"""Diagnostic sensor platform for ABL eMH1."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .serial import AblSerialReceiver

STATUS_LABELS = {
    "connecting": "Verbindung wird aufgebaut",
    "connected": "Verbunden",
    "disconnected": "Getrennt",
    "error": "Verbindungsfehler",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ABL eMH1 diagnostic sensors."""
    receiver: AblSerialReceiver = hass.data[DOMAIN][entry.entry_id]["receiver"]
    async_add_entities([AblProtocolStatusSensor(entry, receiver)])


class AblProtocolStatusSensor(SensorEntity):
    """Expose serial connection and Modbus ASCII frame diagnostics."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "RS485-Verbindungsstatus"
    _attr_icon = "mdi:serial-port"

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        """Initialize the diagnostic sensor."""
        self._receiver = receiver
        self._attr_unique_id = f"{entry.entry_id}_rs485_status"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="ABL eMH1",
            manufacturer="ABL",
            model="eMH1",
        )
        self._update_state()
        receiver.add_listener(self._handle_receiver_update)

    @callback
    def _handle_receiver_update(self) -> None:
        self._update_state()
        self.async_write_ha_state()

    def _update_state(self) -> None:
        self._attr_native_value = STATUS_LABELS[self._receiver.status]
        self._attr_extra_state_attributes = {
            "Empfangene_Bytes": self._receiver.received_bytes,
            "Erkannte_Telegramme": self._receiver.frame_count,
            "Ungueltige_Telegramme": self._receiver.invalid_frame_count,
            "Letzter_Empfang": self._receiver.last_received,
            "Letztes_Telegramm_hex": self._receiver.last_frame_hex,
            "Letzter_Fehler": self._receiver.last_error,
        }
