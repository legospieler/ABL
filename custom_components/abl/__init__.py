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

    listener_active = True

    async def _handle_homeassistant_started(_event: object) -> None:
        """Start the bus in Home Assistant's event loop."""
        nonlocal listener_active
        # async_listen_once removes itself before invoking this callback. Mark
        # it inactive so later unload/cleanup does not unsubscribe it twice.
        listener_active = False
        receiver.start(hass.async_create_task)

    unsubscribe = hass.bus.async_listen_once(
        EVENT_HOMEASSISTANT_STARTED,
        _handle_homeassistant_started,
    )

    def cancel_listener() -> None:
        """Unsubscribe only while the one-shot listener is still registered."""
        nonlocal listener_active
        if listener_active:
            listener_active = False
            unsubscribe()

    return cancel_listener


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
    from .phase_switch import AblPhaseSwitchManager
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

    opts = getattr(entry, "options", {})
    phase_switch = None
    if opts.get("phase_switch_entity") and opts.get("phase_feedback_entity"):
        phase_switch = AblPhaseSwitchManager(
            hass,
            controller,
            opts["phase_switch_entity"],
            opts["phase_feedback_entity"],
            opts.get("phase_switch_inverted", False),
            opts.get("phase_feedback_inverted", False),
        )

    runtime_data: dict[str, Any] = {
        "receiver": receiver,
        "evcc": controller,
        "phase_switch": phase_switch,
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
        if phase_switch is not None:
            await phase_switch.async_stop()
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

    add_update_listener = getattr(entry, "add_update_listener", None)
    if add_update_listener is not None:
        entry.async_on_unload(add_update_listener(async_reload_entry))
    return True


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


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
    if runtime_data["phase_switch"] is not None:
        await runtime_data["phase_switch"].async_stop()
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
