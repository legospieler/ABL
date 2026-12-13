"""Binary status entities for ABL registers and EVCC feedback."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .evcc import AblEvccController
from .serial import AblSerialReceiver


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="ABL eMH1",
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
            AblRegisterFlag(entry, receiver, "cp_detected", "CP-Erkennung", 0x8000),
            AblRegisterFlag(
                entry, receiver, "duty_reduced", "Duty-Cycle reduziert", 0x4000
            ),
            AblRegisterFlag(entry, receiver, "en1", "EN1", 0x1000),
            AblRegisterFlag(entry, receiver, "en2", "EN2", 0x2000),
            AblEvccEnabledBinarySensor(entry, controller),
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
        self.receiver = receiver
        self.mask = mask
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_icon = "mdi:ev-plug-type2" if key == "cp_detected" else "mdi:flag"
        self._attr_device_info = _device_info(entry)
        receiver.add_listener(self._updated)

    @property
    def is_on(self) -> bool | None:
        value = self.receiver.registers.get(0x002F)
        if value is None:
            return None
        if self.mask == 0x8000:
            status = self.receiver.registers.get(0x002E)
            if status is not None and (status & 0xFF) >> 4 in (0xE, 0xF):
                return None
        return bool(value & self.mask)

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return {"Quellregister": "0x002F", "Bitmaske": f"0x{self.mask:04X}"}

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()


class AblEvccEnabledBinarySensor(BinarySensorEntity):
    """Report EVCC command state, not the physical IEC state."""

    _attr_has_entity_name = True
    _attr_name = "EVCC-Enabled"
    _attr_icon = "mdi:ev-check"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: ConfigEntry, controller: AblEvccController) -> None:
        self.controller = controller
        self._attr_unique_id = f"{entry.entry_id}_evcc_enabled"
        self._attr_device_info = _device_info(entry)
        controller.add_listener(self._updated)

    @property
    def is_on(self) -> bool:
        return self.controller.enabled

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()
