"""The ABL eMH1 integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ABL eMH1 without waiting for the wallbox serial connection."""
    from .const import CONF_BAUDRATE, CONF_DEVICE, DOMAIN, PLATFORMS
    from .serial import AblSerialReceiver

    receiver = AblSerialReceiver(
        device=entry.data[CONF_DEVICE],
        baudrate=entry.data[CONF_BAUDRATE],
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"receiver": receiver}

    # Start polling as a background task before forwarding platforms. Opening
    # the serial port and waiting for replies must never be part of HA setup.
    receiver.start(hass.async_create_task)
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        # A platform setup failure must not leave a serial task running in the
        # background or a stale runtime-data entry behind.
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
    await runtime_data["receiver"].async_stop()
    if not hass.data[DOMAIN]:
        hass.data.pop(DOMAIN)
    return True
