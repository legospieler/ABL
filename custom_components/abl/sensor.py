"""Register-based status and diagnostic sensors for ABL eMH1."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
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
IEC_STATES = {
    0xA1: "A",
    0xB1: "B",
    0xB2: "B",
    0xC2: "C",
    0xC3: "C",
    0xC4: "C",
    0xF7: "D",
}
RAW_REGISTER_ADDRESSES = (0x0030, 0x0031, 0x0032, 0x0033, 0x0034, 0x0035)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ABL register status entities."""
    receiver: AblSerialReceiver = hass.data[DOMAIN][entry.entry_id]["receiver"]
    entities: list[SensorEntity] = [
        AblConnectionSensor(entry, receiver),
        AblWallboxStateSensor(entry, receiver),
        AblIecStateSensor(entry, receiver),
        AblBitSensor(entry, receiver, "cp_detected", "CP-Erkennung", 0x8000, "mdi:ev-plug-type2"),
        AblBitSensor(entry, receiver, "duty_reduced", "Duty-Cycle reduziert", 0x4000, "mdi:current-dc"),
        AblBitSensor(entry, receiver, "en1", "EN1", 0x1000, "mdi:electric-switch"),
        AblBitSensor(entry, receiver, "en2", "EN2", 0x2000, "mdi:electric-switch"),
        AblDutyCycleSensor(entry, receiver),
    ]
    entities.extend(
        AblRawRegisterSensor(entry, receiver, address)
        for address in RAW_REGISTER_ADDRESSES
    )
    async_add_entities(entities)


class AblBaseSensor(SensorEntity):
    """Common ABL sensor behavior."""

    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver, key: str) -> None:
        """Initialize an ABL sensor."""
        self._receiver = receiver
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="ABL eMH1",
            manufacturer="ABL",
            model="eMH1",
        )
        receiver.add_listener(self._handle_receiver_update)

    @callback
    def _handle_receiver_update(self) -> None:
        self.async_write_ha_state()


class AblConnectionSensor(AblBaseSensor):
    """Expose serial connection state and poll diagnostics."""

    _attr_name = "RS485-Verbindungsstatus"
    _attr_icon = "mdi:serial-port"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        super().__init__(entry, receiver, "rs485_status")

    @property
    def native_value(self) -> str:
        return STATUS_LABELS[self._receiver.status]

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "Empfangene_Bytes": self._receiver.received_bytes,
            "Erkannte_Telegramme": self._receiver.frame_count,
            "Ungueltige_Telegramme": self._receiver.invalid_frame_count,
            "Letzter_Empfang": self._receiver.last_received,
            "Letztes_Telegramm_hex": self._receiver.last_frame_hex,
            "Letzter_Fehler": self._receiver.last_error,
            "Letzter_Abfragezyklus": self._receiver.last_poll,
        }


class AblWallboxStateSensor(AblBaseSensor):
    """Expose the status word from holding register 0x002E."""

    _attr_name = "Wallbox-Status"
    _attr_icon = "mdi:ev-station"

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        super().__init__(entry, receiver, "wallbox_status")

    @property
    def native_value(self) -> str | None:
        value = self._receiver.registers.get(0x002E)
        return f"{value & 0xFF:02X}" if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        value = self._receiver.registers.get(0x002E)
        return {
            "Register": "0x002E",
            "Rohwert": f"0x{value:04X}" if value is not None else None,
        }


class AblIecStateSensor(AblBaseSensor):
    """Map the documented ABL status suffix to IEC A/B/C/D."""

    _attr_name = "IEC-Ladezustand"
    _attr_icon = "mdi:ev-plug-type2"

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        super().__init__(entry, receiver, "iec_state")

    @property
    def native_value(self) -> str | None:
        value = self._receiver.registers.get(0x002E)
        return IEC_STATES.get(value & 0xFF) if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        value = self._receiver.registers.get(0x002E)
        return {
            "Quellregister": "0x002E",
            "ABL_Statuscode": f"0x{value & 0xFF:02X}" if value is not None else None,
        }


class AblBitSensor(AblBaseSensor):
    """Expose a documented flag from holding register 0x002F."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        entry: ConfigEntry,
        receiver: AblSerialReceiver,
        key: str,
        name: str,
        mask: int,
        icon: str,
    ) -> None:
        super().__init__(entry, receiver, key)
        self._attr_name = name
        self._attr_icon = icon
        self._mask = mask

    @property
    def native_value(self) -> bool | None:
        value = self._receiver.registers.get(0x002F)
        if value is None:
            return None
        status = self._receiver.registers.get(0x002E)
        if self._mask == 0x8000 and status is not None:
            code = status & 0xFF
            if code >> 4 in (0xE, 0xF):
                return None
        return bool(value & self._mask)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {"Quellregister": "0x002F", "Bitmaske": f"0x{self._mask:04X}"}


class AblDutyCycleSensor(AblBaseSensor):
    """Expose the 0.1-percent duty-cycle value from register 0x002F."""

    _attr_name = "CP-Duty-Cycle"
    _attr_icon = "mdi:percent"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        super().__init__(entry, receiver, "cp_duty_cycle")

    @property
    def native_value(self) -> float | None:
        value = self._receiver.registers.get(0x002F)
        return (value & 0x0FFF) / 10 if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {"Quellregister": "0x002F", "Skalierung": "0,1 % pro Bitwert"}


class AblRawRegisterSensor(AblBaseSensor):
    """Expose a register whose engineering meaning is not decoded here."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, entry: ConfigEntry, receiver: AblSerialReceiver, address: int
    ) -> None:
        super().__init__(entry, receiver, f"register_{address:04x}")
        self._address = address
        self._attr_name = f"Register 0x{address:04X}"
        self._attr_icon = "mdi:counter"

    @property
    def native_value(self) -> int | None:
        return self._receiver.registers.get(self._address)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        value = self._receiver.registers.get(self._address)
        return {
            "Registeradresse": f"0x{self._address:04X}",
            "Rohwert_hex": f"0x{value:04X}" if value is not None else None,
        }
