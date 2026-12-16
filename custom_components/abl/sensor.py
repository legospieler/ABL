"""Register-based status and diagnostic sensors for ABL eMH1."""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfElectricCurrent, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .current import (
    decode_hardware_max_current,
    decode_phase_current,
    decode_total_charging_power_kw,
)
from .serial import AblSerialReceiver

STATUS_LABELS = {
    "connecting": "Verbindung wird aufgebaut",
    "connected": "Serieller Port geöffnet",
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
RAW_REGISTER_ADDRESSES = (0x000F, 0x0030, 0x0031, 0x0032, 0x0033, 0x0034, 0x0035)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ABL register status entities."""
    receiver: AblSerialReceiver = hass.data[DOMAIN][entry.entry_id]["receiver"]
    phase_switch = hass.data[DOMAIN][entry.entry_id].get("phase_switch")
    entities: list[SensorEntity] = [
        AblConnectionSensor(entry, receiver),
        AblWallboxStateSensor(entry, receiver),
        AblIecStateSensor(entry, receiver, phase_switch),
        AblDutyCycleSensor(entry, receiver),
        AblHardwareMaxCurrentSensor(entry, receiver),
        AblPhaseCurrentSensor(entry, receiver, 1),
        AblPhaseCurrentSensor(entry, receiver, 2),
        AblPhaseCurrentSensor(entry, receiver, 3),
        AblTotalChargingPowerSensor(entry, receiver),
    ]
    entities.extend(
        AblRawRegisterSensor(entry, receiver, address)
        for address in RAW_REGISTER_ADDRESSES
    )
    async_add_entities(entities)


class AblBaseSensor(SensorEntity):
    """Common ABL sensor behavior."""

    _attr_has_entity_name = True

    def __init__(
        self, entry: ConfigEntry, receiver: AblSerialReceiver, key: str
    ) -> None:
        """Initialize an ABL sensor."""
        self._receiver = receiver
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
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
        if self._receiver.status == "connected":
            if self._receiver.successful_responses:
                return "Verbunden – Datenempfang"
            return "Port geöffnet – keine Antwort"
        return STATUS_LABELS[self._receiver.status]

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "Empfangene_Bytes": self._receiver.received_bytes,
            "Antwort_Bytes": self._receiver.response_bytes,
            "Erkannte_Telegramme": self._receiver.frame_count,
            "Ungueltige_Telegramme": self._receiver.invalid_frame_count,
            "Nicht_ASCII_Bytes": self._receiver.noise_byte_count,
            "Adapter_Echos": self._receiver.echo_count,
            "Antwort_Timeouts": self._receiver.response_timeout_count,
            "Letzter_Empfang": self._receiver.last_received,
            "Letzte_RX_Bytes_hex": self._receiver.last_rx_chunk_hex,
            "Letztes_Telegramm_hex": self._receiver.last_frame_hex,
            "Letztes_TX_Telegramm_hex": self._receiver.last_tx_frame_hex,
            "Letzter_Nicht_ASCII_Block_hex": self._receiver.last_noise_hex,
            "Letzte_gueltige_Antwort": self._receiver.last_valid_response,
            "Erfolgreiche_Antworten": self._receiver.successful_responses,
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

    def __init__(
        self, entry: ConfigEntry, receiver: AblSerialReceiver, phase_switch=None
    ) -> None:
        super().__init__(entry, receiver, "iec_state")
        self._phase_switch = phase_switch
        self._frozen = False
        self._frozen_value: str | None = None
        if phase_switch is not None:
            phase_switch.add_listener(self._handle_phase_switch_update)

    @property
    def native_value(self) -> str | None:
        if self._frozen:
            return self._frozen_value
        value = self._receiver.registers.get(0x002E)
        return IEC_STATES.get(value & 0xFF) if value is not None else None

    @callback
    def _handle_phase_switch_update(self) -> None:
        """Freeze only this sensor's displayed IEC state during phase switching."""
        if self._phase_switch.is_switching:
            if not self._frozen:
                value = self._receiver.registers.get(0x002E)
                self._frozen_value = (
                    IEC_STATES.get(value & 0xFF) if value is not None else None
                )
                self._frozen = True
        else:
            self._frozen = False
            self._frozen_value = None
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        value = self._receiver.registers.get(0x002E)
        return {
            "Quellregister": "0x002E",
            "ABL_Statuscode": f"0x{value & 0xFF:02X}" if value is not None else None,
        }


class AblDutyCycleSensor(AblBaseSensor):
    """Expose the 0.1-percent duty-cycle value from register 0x002F."""

    _attr_name = "CP-Duty-Cycle"
    _attr_icon = "mdi:percent"
    _attr_native_unit_of_measurement = "%"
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


class AblHardwareMaxCurrentSensor(AblBaseSensor):
    """Expose the configured hardware maximum current from register 0x000F."""

    _attr_name = "Hardware-Maximalstrom"
    _attr_icon = "mdi:current-ac"
    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        super().__init__(entry, receiver, "hardware_max_current")

    @property
    def native_value(self) -> int:
        return decode_hardware_max_current(self._receiver.registers) or 0

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        raw = self._receiver.registers.get(0x000F)
        return {
            "Quellregister": "0x000F",
            "Rohwert": f"0x{raw:04X}" if raw is not None else None,
            "Umrechnung": "round(Rohwert / 244)",
            "Aktualisierung": "Automatisch bei jedem RS485-Abfragezyklus",
        }


class AblPhaseCurrentSensor(AblBaseSensor):
    """Expose the measured current for one of the three AC phases.

    The ABL response for registers 0x0033–0x0035 contains the IEC state
    in the high byte of 0x0034, followed by three one-byte current values:
    low(0x0034), high(0x0035), low(0x0035). Values are reported in amperes.
    """

    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE

    def __init__(
        self, entry: ConfigEntry, receiver: AblSerialReceiver, phase: int
    ) -> None:
        super().__init__(entry, receiver, f"phase_current_l{phase}")
        self._phase = phase
        self._attr_name = f"Ist-Strom L{phase}"
        self._attr_icon = "mdi:current-ac"

    @property
    def native_value(self) -> float:
        value = decode_phase_current(self._receiver.registers, self._phase)
        return value if value is not None else 0.0

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "Phase": f"L{self._phase}",
            "Quellregister": "0x0034/0x0035",
            "Rohwert_Einheit": "A",
        }


class AblTotalChargingPowerSensor(AblBaseSensor):
    """Expose estimated total charging power from the precise phase currents."""

    _attr_name = "Gesamt-Ladeleistung"
    _attr_icon = "mdi:ev-station"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT

    def __init__(self, entry: ConfigEntry, receiver: AblSerialReceiver) -> None:
        super().__init__(entry, receiver, "total_charging_power")

    @property
    def native_value(self) -> float:
        value = decode_total_charging_power_kw(self._receiver.registers)
        return value if value is not None else 0.0

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "Quellregister": "0x0030–0x0032",
            "Berechnung": "Summe der drei Phasenströme × 230 V",
            "Messart": "Berechneter Schätzwert, keine direkte Leistungsmessung",
        }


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
