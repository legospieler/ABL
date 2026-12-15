"""Shared serial bus coordinator for multiple ABL wallboxes."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import serialx

from .serial import MAX_CONSECUTIVE_EMPTY_CYCLES, AblSerialReceiver

_LOGGER = logging.getLogger(__name__)


class AblSerialBus:
    """Own one serial connection and poll all configured Modbus addresses."""

    def __init__(
        self,
        device: str,
        baudrate: int,
        *,
        connection_factory: Callable[..., Any] = serialx.open_serial_connection,
        reconnect_delay: float = 5.0,
        poll_interval: float = 1.0,
    ) -> None:
        self.device = device
        self.baudrate = baudrate
        self._connection_factory = connection_factory
        self._reconnect_delay = reconnect_delay
        self._poll_interval = poll_interval
        self._receivers: dict[str, AblSerialReceiver] = {}
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._io_lock = asyncio.Lock()
        self._reader: Any | None = None
        self._writer: Any | None = None

    @property
    def receivers(self) -> tuple[AblSerialReceiver, ...]:
        """Return configured wallboxes in stable registration order."""
        return tuple(self._receivers.values())

    def add_receiver(self, key: str, receiver: AblSerialReceiver) -> None:
        """Register one wallbox on this physical RS485 bus."""
        if key in self._receivers:
            raise ValueError(f"Duplicate wallbox registration: {key}")
        if any(
            item.device_address == receiver.device_address
            for item in self._receivers.values()
        ):
            raise ValueError(
                f"Modbus address {receiver.device_address} is already in use"
            )
        receiver._io_lock = self._io_lock
        if self._reader is not None and self._writer is not None:
            receiver._reader = self._reader
            receiver._writer = self._writer
            receiver._set_status("connected")
        self._receivers[key] = receiver

    def remove_receiver(self, key: str) -> None:
        """Remove one wallbox without affecting other devices on the bus."""
        receiver = self._receivers.pop(key, None)
        if receiver is not None:
            receiver._reader = None
            receiver._writer = None
            receiver._set_status("disconnected")

    def start(self, create_task: Callable[..., asyncio.Task[None]]) -> None:
        """Start the shared connection once."""
        if self._task is None and self._receivers:
            self._stopping = False
            self._task = create_task(self.async_run())

    async def async_stop(self) -> None:
        """Stop the shared poller and close the physical serial port."""
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def async_run(self) -> None:
        """Connect once, poll every address in turn, and reconnect on errors."""
        while not self._stopping:
            writer = None
            try:
                for receiver in self.receivers:
                    receiver._set_status("connecting")
                reader, writer = await self._connection_factory(
                    url=self.device,
                    baudrate=self.baudrate,
                    bytesize=8,
                    parity="E",
                    stopbits=1,
                )
                self._reader, self._writer = reader, writer
                for receiver in self.receivers:
                    receiver._reader = reader
                    receiver._writer = writer
                    receiver._set_status("connected")
                consecutive_empty_cycles: dict[str, int] = {
                    key: 0 for key in self._receivers
                }
                while not self._stopping:
                    any_receiver_responded = False
                    for key, receiver in tuple(self._receivers.items()):
                        if self._receivers.get(key) is not receiver:
                            continue
                        try:
                            cycle_ok = await receiver.async_poll_register_blocks(
                                reader, writer
                            )
                        except asyncio.CancelledError:
                            raise
                        except (OSError, TimeoutError, ValueError) as err:
                            _LOGGER.warning(
                                "ABL wallbox at Modbus address %s failed: %s",
                                receiver.device_address,
                                err,
                            )
                            cycle_ok = False
                            receiver._set_status("error", str(err))
                        receiver.last_poll = datetime.now(UTC).isoformat()
                        if cycle_ok:
                            consecutive_empty_cycles[key] = 0
                            any_receiver_responded = True
                            receiver._set_status("connected")
                        else:
                            consecutive_empty_cycles[key] = (
                                consecutive_empty_cycles.get(key, 0) + 1
                            )
                            if (
                                consecutive_empty_cycles[key]
                                >= MAX_CONSECUTIVE_EMPTY_CYCLES
                            ):
                                receiver._set_status(
                                    "error",
                                    "No valid ABL responses in "
                                    f"{MAX_CONSECUTIVE_EMPTY_CYCLES} consecutive poll cycles",
                                )
                        receiver._notify()
                    if self._receivers and not any_receiver_responded and all(
                        consecutive_empty_cycles.get(key, 0)
                        >= MAX_CONSECUTIVE_EMPTY_CYCLES
                        for key in self._receivers
                    ):
                        raise OSError(
                            "No ABL wallbox responded in "
                            f"{MAX_CONSECUTIVE_EMPTY_CYCLES} consecutive bus cycles"
                        )
                    await asyncio.sleep(self._poll_interval)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("ABL shared RS485 bus failed")
                for receiver in self.receivers:
                    receiver._set_status("error", f"{type(err).__name__}: {err}")
            finally:
                self._reader = None
                self._writer = None
                for receiver in self.receivers:
                    receiver._reader = None
                    receiver._writer = None
                if writer is not None:
                    try:
                        writer.close()
                        await writer.wait_closed()
                    except Exception:  # noqa: BLE001
                        _LOGGER.debug(
                            "Error closing shared ABL serial port", exc_info=True
                        )
            if not self._stopping:
                await asyncio.sleep(self._reconnect_delay)
        for receiver in self.receivers:
            receiver._set_status("disconnected")
