"""The ABL eMH1 integration."""

from __future__ import annotations

from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ABL eMH1 without waiting for the wallbox serial connection."""
    from .const import CONF_BAUDRATE, CONF_DEVICE, DOMAIN, PLATFORMS
    from .evcc import AblEvccController
    from .serial import AblSerialReceiver

    receiver = AblSerialReceiver(
        device=entry.data[CONF_DEVICE], baudrate=entry.data[CONF_BAUDRATE]
    )
    controller = AblEvccController(hass, entry.entry_id, receiver)
    await controller.async_load()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "receiver": receiver,
        "evcc": controller,
    }
    receiver.start(hass.async_create_task)
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await receiver.async_stop()
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN)
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an ABL eMH1 config entry."""
    from .const import DOMAIN, PLATFORMS

    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    runtime_data = hass.data[DOMAIN].pop(entry.entry_id)
    await runtime_data["evcc"].async_stop()
    await runtime_data["receiver"].async_stop()
    if not hass.data[DOMAIN]:
        hass.data.pop(DOMAIN)
    return True
