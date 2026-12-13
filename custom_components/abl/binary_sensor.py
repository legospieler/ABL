"""Binary status entities for documented ABL eMH1 register flags."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .serial import AblSerialReceiver


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ABL flag entities from holding register 0x002F."""
    receiver: AblSerialReceiver = hass.data[DOMAIN][entry.entry_id]["receiver"]
    async_add_entities(
        [
            AblRegisterFlag(entry, receiver, "cp_detected", "CP-Erkennung", 0x8000),
            AblRegisterFlag(
                entry, receiver, "duty_reduced", "Duty-Cycle reduziert", 0x4000
            ),
            AblRegisterFlag(entry, receiver, "en1", "EN1", 0x1000),
            AblRegisterFlag(entry, receiver, "en2", "EN2", 0x2000),
        ]
    )


class AblRegisterFlag(BinarySensorEntity):
    """Expose one documented bit in holding register 0x002F."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        entry: ConfigEntry,
        receiver: AblSerialReceiver,
        key: str,
        name: str,
        mask: int,
    ) -> None:
        """Initialize a register-backed binary sensor."""
        self._receiver = receiver
        self._mask = mask
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_icon = "mdi:ev-plug-type2" if key == "cp_detected" else "mdi:flag"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="ABL eMH1",
            manufacturer="ABL",
            model="eMH1",
        )
        receiver.add_listener(self._handle_receiver_update)

    @property
    def is_on(self) -> bool | None:
        """Return the bit state, or unknown before the first register read."""
        value = self._receiver.registers.get(0x002F)
        if value is None:
            return None
        if self._mask == 0x8000:
            status = self._receiver.registers.get(0x002E)
            if status is not None and (status & 0xFF) >> 4 in (0xE, 0xF):
                return None
        return bool(value & self._mask)

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Expose the register and bit mask used by this entity."""
        return {"Quellregister": "0x002F", "Bitmaske": f"0x{self._mask:04X}"}

    @callback
    def _handle_receiver_update(self) -> None:
        """Write new register state to Home Assistant."""
        self.async_write_ha_state()
