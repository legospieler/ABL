"""Persistent EVCC controls for the ABL eMH1."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .current import decode_hardware_max_current
from .serial import AblSerialReceiver

_LOGGER = logging.getLogger(__name__)


class AblEvccController:
    """Keep EVCC intent separate from the effective ABL current command."""

    def __init__(
        self, hass: HomeAssistant, entry_id: str, receiver: AblSerialReceiver
    ) -> None:
        self.hass = hass
        self.receiver = receiver
        self.store: Store[dict[str, Any]] = Store(hass, 1, f"abl_evcc_{entry_id}")
        self.enabled = False
        self.current = 0
        self.listeners: list[Callable[[], None]] = []
        self.lock = asyncio.Lock()
        self.restore_task: asyncio.Task[None] | None = None
        self.applied_connection = False
        receiver.add_listener(self._receiver_updated)

    async def async_load(self) -> None:
        """Restore EVCC intent from HA storage."""
        data = await self.store.async_load() or {}
        self.enabled = data.get("enabled") is True
        value = data.get("current", 0)
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 32:
            self.current = value

    def add_listener(self, listener: Callable[[], None]) -> None:
        self.listeners.append(listener)

    def notify(self) -> None:
        for listener in tuple(self.listeners):
            listener()

    async def async_set_current(self, current: int) -> None:
        """Save EVCC's requested current; apply only when EVCC is enabled."""
        if (
            isinstance(current, bool)
            or not isinstance(current, int)
            or not 0 <= current <= 32
        ):
            raise ValueError("EVCC current must be a whole value from 0 to 32 A")
        maximum = decode_hardware_max_current(self.receiver.registers)
        if maximum is not None and current > maximum:
            raise ValueError(
                f"EVCC current exceeds the hardware maximum of {maximum} A"
            )
        async with self.lock:
            if self.enabled and not await self.receiver.async_write_current(current):
                raise OSError("ABL did not confirm the EVCC current setpoint")
            self.current = current
            await self._save()
            self.notify()

    async def async_set_enabled(self, enabled: bool) -> None:
        """Write zero on disable and restore the retained current on enable."""
        async with self.lock:
            if enabled == self.enabled:
                return
            target = self.current if enabled else 0
            if not await self.receiver.async_write_current(target):
                raise OSError("ABL did not confirm the EVCC enable/current command")
            self.enabled = enabled
            self.applied_connection = True
            await self._save()
            self.notify()

    async def _save(self) -> None:
        await self.store.async_save({"enabled": self.enabled, "current": self.current})

    def _receiver_updated(self) -> None:
        """Reapply enabled EVCC intent after serial reconnect."""
        if self.receiver.status != "connected":
            self.applied_connection = False
        if (
            self.enabled
            and self.receiver.status == "connected"
            and self.receiver.successful_responses > 0
            and not self.applied_connection
            and self.restore_task is None
        ):
            self.restore_task = self.hass.async_create_task(self._restore())

    async def async_stop(self) -> None:
        """Cancel a pending reconnect restoration during unload."""
        if self.restore_task is not None:
            self.restore_task.cancel()
            try:
                await self.restore_task
            except asyncio.CancelledError:
                pass
            self.restore_task = None

    async def _restore(self) -> None:
        try:
            async with self.lock:
                if self.enabled and self.receiver.status == "connected":
                    if await self.receiver.async_write_current(self.current):
                        self.applied_connection = True
                    else:
                        _LOGGER.warning(
                            "Could not restore EVCC current after reconnect"
                        )
        except (OSError, ValueError):
            _LOGGER.exception("Failed to restore EVCC state after serial reconnect")
        finally:
            self.restore_task = None
