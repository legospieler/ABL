"""The ABL eMH1 integration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .serial import AblSerialReceiver


STARTUP_POLL_INTERVAL = 1.0


def _schedule_receiver_start(
    hass: HomeAssistant,
    receiver: AblSerialReceiver,
    *,
    poll_interval: float = STARTUP_POLL_INTERVAL,
) -> Callable[[], None]:
    """Poll HA startup without blocking setup, then start RS485 exactly once.

    The watcher is used instead of relying solely on the one-shot startup event:
    it also covers cases where setup yields while HA is transitioning to RUNNING.
    It exits immediately after starting the receiver and is cancelled on unload.
    """
    if hass.is_running:
        receiver.start(hass.async_create_task)
        return lambda: None

    async def _wait_for_homeassistant() -> None:
        try:
            while not hass.is_running:
                await asyncio.sleep(poll_interval)
            receiver.start(hass.async_create_task)
        except asyncio.CancelledError:
            raise

    task = hass.async_create_task(_wait_for_homeassistant())

    def _cancel_watcher() -> None:
        if not task.done():
            task.cancel()

    return _cancel_watcher


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ABL eMH1 without waiting for the wallbox serial connection."""
    from .const import CONF_BAUDRATE, CONF_DEVICE, DOMAIN, PLATFORMS
    from .evcc import AblEvccController
    from .serial import AblSerialReceiver

    receiver = AblSerialReceiver(
        device=entry.data[CONF_DEVICE], baudrate=entry.data[CONF_BAUDRATE]
    )
    controller = AblEvccController(hass, entry.entry_id, receiver)
    runtime_data: dict[str, Any] = {
        "receiver": receiver,
        "evcc": controller,
        "cancel_start_watch": None,
    }
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime_data
    try:
        # The watcher is scheduled before any operation that can yield. It never
        # waits for HA startup or for the serial device, so setup remains non-blocking.
        runtime_data["cancel_start_watch"] = _schedule_receiver_start(hass, receiver)
        await controller.async_load()
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        if runtime_data["cancel_start_watch"] is not None:
            runtime_data["cancel_start_watch"]()
        await controller.async_stop()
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
    if runtime_data["cancel_start_watch"] is not None:
        runtime_data["cancel_start_watch"]()
    await runtime_data["evcc"].async_stop()
    await runtime_data["receiver"].async_stop()
    if not hass.data[DOMAIN]:
        hass.data.pop(DOMAIN)
    return True
