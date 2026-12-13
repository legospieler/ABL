"""Shared serial bus coordinator for multiple ABL wallboxes."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import serial_asyncio_fast as serial_asyncio
from serial import SerialException

from .serial import AblSerialReceiver, REGISTER_BLOCKS

_LOGGER = logging.getLogger(__name__)


class AblSerialBus:
    """Own one serial connection and poll all configured Modbus addresses."""

    def __init__(
        self,
        device: str,
        baudrate: int,
        *,
        connection_factory: Callable[..., Any] = serial_asyncio.open_serial_connection,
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

    @property
    def receivers(self) -> tuple[AblSerialReceiver, ...]:
        """Return configured wallboxes in stable registration order."""
        return tuple(self._receivers.values())

    def add_receiver(self, key: str, receiver: AblSerialReceiver) -> None:
        """Register one wallbox on this physical RS485 bus."""
        if key in self._receivers:
            raise ValueError(f"Duplicate wallbox registration: {key}")
        receiver._io_lock = self._io_lock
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
                _, writer = await self._connection_factory(
                    url=self.device,
                    baudrate=self.baudrate,
                    bytesize=8,
                    parity="E",
                    stopbits=1,
                    timeout=1,
                )
                reader = _[0] if isinstance(_, tuple) else None
                # open_serial_connection returns (reader, writer).
                if reader is None:
                    raise OSError("Serial backend returned no reader")
                for receiver in self.receivers:
                    receiver._reader = reader
                    receiver._writer = writer
                    receiver._set_status("connected")
                while not self._stopping:
                    for receiver in self.receivers:
                        if receiver not in self.receivers:
                            continue
                        for start, count in REGISTER_BLOCKS:
                            try:
                                await receiver._read_register_block(
                                    reader, writer, start, count
                                )
                            except asyncio.CancelledError:
                                raise
                            except (OSError, TimeoutError, SerialException, ValueError) as err:
                                _LOGGER.warning(
                                    "ABL wallbox at Modbus address %s failed: %s",
                                    receiver.device_address,
                                    err,
                                )
                                receiver._set_status("error", str(err))
                                # A failed slave must not prevent the next address
                                # from being polled during this cycle.
                                break
                        receiver.last_poll = __import__("datetime").datetime.now(
                            __import__("datetime").UTC
                        ).isoformat()
                        receiver._notify()
                    await asyncio.sleep(self._poll_interval)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("ABL shared RS485 bus failed")
                for receiver in self.receivers:
                    receiver._set_status("error", f"{type(err).__name__}: {err}")
            finally:
                for receiver in self.receivers:
                    receiver._reader = None
                    receiver._writer = None
                if writer is not None:
                    try:
                        writer.close()
                        await writer.wait_closed()
                    except Exception:  # noqa: BLE001
                        _LOGGER.debug("Error closing shared ABL serial port", exc_info=True)
            if not self._stopping:
                await asyncio.sleep(self._reconnect_delay)
        for receiver in self.receivers:
            receiver._set_status("disconnected")
