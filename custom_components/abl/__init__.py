"""The ABL eMH1 integration."""
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_BAUDRATE, CONF_DEVICE, DOMAIN, PLATFORMS
from .serial import AblSerialReceiver


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ABL eMH1 from a config entry."""
    receiver = AblSerialReceiver(
        device=entry.data[CONF_DEVICE],
        baudrate=entry.data[CONF_BAUDRATE],
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"receiver": receiver}
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    receiver.start(hass.async_create_task)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an ABL eMH1 config entry."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    runtime_data = hass.data[DOMAIN].pop(entry.entry_id)
    await runtime_data["receiver"].async_stop()
    if not hass.data[DOMAIN]:
        hass.data.pop(DOMAIN)
    return True
