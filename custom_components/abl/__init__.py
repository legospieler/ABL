"""The ABL eMH1 integration."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import Event, HomeAssistant

    from .serial import AblSerialReceiver


def _schedule_receiver_start(
    hass: HomeAssistant, receiver: AblSerialReceiver
) -> Callable[[], None] | None:
    """Start RS485 only after HA has completed startup.

    Config-entry reloads happen while HA is already running, in which case the
    receiver is started immediately. During initial startup, a one-shot event
    listener defers opening the serial port until all integrations have loaded.
    """
    if hass.is_running:
        receiver.start(hass.async_create_task)
        return None

    def _start_receiver(_event: Event) -> None:
        receiver.start(hass.async_create_task)

    return hass.bus.async_listen_once("homeassistant_started", _start_receiver)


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
        "start_unsub": None,
    }
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime_data
    try:
        # This must be the first operation that can yield to the event loop.
        # In particular, Store.async_load() below may yield long enough for
        # homeassistant_started to fire during HA startup. Registering after it
        # would miss the one-shot event and leave RS485 idle until a manual reload.
        runtime_data["start_unsub"] = _schedule_receiver_start(hass, receiver)
        await controller.async_load()
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        if runtime_data["start_unsub"] is not None:
            runtime_data["start_unsub"]()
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
    if runtime_data["start_unsub"] is not None:
        runtime_data["start_unsub"]()
    await runtime_data["evcc"].async_stop()
    await runtime_data["receiver"].async_stop()
    if not hass.data[DOMAIN]:
        hass.data.pop(DOMAIN)
    return True
