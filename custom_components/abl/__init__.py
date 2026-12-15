"""The ABL eMH1 integration with one shared RS485 bus per serial adapter."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

# Keep this module importable in the lightweight unit-test environment.
# Home Assistant defines this event as the same string value.
EVENT_HOMEASSISTANT_STARTED = "homeassistant_started"

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .bus import AblSerialBus


def _schedule_receiver_start(
    hass: HomeAssistant,
    receiver: AblSerialBus,
) -> Callable[[], None]:
    """Start the shared bus once Home Assistant has completed startup."""
    if hass.is_running:
        receiver.start(hass.async_create_task)
        return lambda: None

    async def _handle_homeassistant_started(_event: object) -> None:
        """Start the bus in Home Assistant's event loop."""
        receiver.start(hass.async_create_task)

    return hass.bus.async_listen_once(
        EVENT_HOMEASSISTANT_STARTED,
        _handle_homeassistant_started,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one wallbox on a shared serial adapter."""
    from .bus import AblSerialBus
    from .const import (
        CONF_BAUDRATE,
        CONF_DEVICE,
        CONF_DEVICE_ADDRESS,
        DOMAIN,
        PLATFORMS,
    )
    from .evcc import AblEvccController
    from .serial import AblSerialReceiver

    domain_data = hass.data.setdefault(DOMAIN, {"buses": {}, "entries": {}})
    device = entry.data[CONF_DEVICE]
    baudrate = entry.data[CONF_BAUDRATE]
    bus_key = device
    bus: AblSerialBus | None = domain_data["buses"].get(bus_key)
    if bus is not None and bus.baudrate != baudrate:
        raise ValueError(
            "All wallboxes on the same RS485 adapter must use the same baud rate"
        )
    if bus is None:
        bus = AblSerialBus(device, baudrate)
        domain_data["buses"][bus_key] = bus

    receiver = AblSerialReceiver(
        device=device,
        baudrate=baudrate,
        device_address=entry.data[CONF_DEVICE_ADDRESS],
    )
    bus.add_receiver(entry.entry_id, receiver)
    controller = AblEvccController(hass, entry.entry_id, receiver)
    runtime_data: dict[str, Any] = {
        "receiver": receiver,
        "evcc": controller,
        "bus": bus,
        "bus_key": bus_key,
        "cancel_start_watch": None,
    }
    domain_data["entries"][entry.entry_id] = runtime_data
    # Keep the platform lookup shape stable while storing shared bus metadata.
    domain_data[entry.entry_id] = runtime_data
    try:
        runtime_data["cancel_start_watch"] = _schedule_receiver_start(hass, bus)
        await controller.async_load()
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        if runtime_data["cancel_start_watch"] is not None:
            runtime_data["cancel_start_watch"]()
        await controller.async_stop()
        bus.remove_receiver(entry.entry_id)
        domain_data["entries"].pop(entry.entry_id, None)
        domain_data.pop(entry.entry_id, None)
        if not bus.receivers:
            await bus.async_stop()
            domain_data["buses"].pop(bus_key, None)
        if not domain_data["entries"] and not domain_data["buses"]:
            hass.data.pop(DOMAIN, None)
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload one wallbox and close the adapter only when its bus becomes empty."""
    from .const import DOMAIN, PLATFORMS

    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    domain_data = hass.data[DOMAIN]
    runtime_data = domain_data["entries"].pop(entry.entry_id)
    domain_data.pop(entry.entry_id, None)
    if runtime_data["cancel_start_watch"] is not None:
        runtime_data["cancel_start_watch"]()
    await runtime_data["evcc"].async_stop()
    bus: AblSerialBus = runtime_data["bus"]
    bus.remove_receiver(entry.entry_id)
    if not bus.receivers:
        await bus.async_stop()
        domain_data["buses"].pop(runtime_data["bus_key"], None)
    if not domain_data["entries"] and not domain_data["buses"]:
        hass.data.pop(DOMAIN)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove retained EVCC data when a wallbox config entry is deleted."""
    from homeassistant.helpers.storage import Store

    await Store(hass, 1, f"abl_evcc_{entry.entry_id}").async_remove()
