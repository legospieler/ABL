"""Read-only serial transport for the ABL eMH1.

Idle-gap grouping is a capture aid, not a validated ABL frame parser.
No bytes are ever written to the serial transport.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

from serialx import SerialException, open_serial_connection

_LOGGER = logging.getLogger(__name__)
READ_SIZE = 256
# This quiet-line delimiter is for readable captures only. It is not a
# validated ABL protocol timing constant.
CAPTURE_IDLE_GAP = 0.05
RECONNECT_DELAY = 5.0


async def iter_idle_delimited_blocks(
    reader: Any,
    *,
    idle_gap: float = CAPTURE_IDLE_GAP,
    read_size: int = READ_SIZE,
) -> AsyncIterator[bytes]:
    """Yield byte blocks separated by a period of line silence."""
    while data := await reader.read(read_size):
        block = bytearray(data)
        while True:
            try:
                data = await asyncio.wait_for(reader.read(read_size), timeout=idle_gap)
            except TimeoutError:
                break
            if not data:
                yield bytes(block)
                return
            block.extend(data)
        yield bytes(block)


class AblSerialReceiver:
    """Maintain a read-only serial connection and capture incoming data."""

    def __init__(
        self,
        device: str,
        baudrate: int,
        *,
        connection_factory: Callable[..., Any] = open_serial_connection,
        reconnect_delay: float = RECONNECT_DELAY,
        idle_gap: float = CAPTURE_IDLE_GAP,
    ) -> None:
        """Initialize the receiver."""
        self.device = device
        self.baudrate = baudrate
        self._connection_factory = connection_factory
        self._reconnect_delay = reconnect_delay
        self._idle_gap = idle_gap
        self._writer: Any | None = None
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._listeners: list[Callable[[], None]] = []
        self.status = "disconnected"
        self.last_error: str | None = None
        self.received_bytes = 0
        self.block_count = 0
        self.last_block_hex: str | None = None
        self.last_received: str | None = None

    def add_listener(self, listener: Callable[[], None]) -> None:
        """Register a callback for state or receive updates."""
        self._listeners.append(listener)

    def start(self, create_task: Callable[..., asyncio.Task[None]]) -> None:
        """Start the background connection task."""
        if self._task is None:
            self._stopping = False
            self._task = create_task(self.async_run())

    async def async_stop(self) -> None:
        """Stop the receiver and close the serial connection."""
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def _notify(self) -> None:
        for listener in tuple(self._listeners):
            listener()

    def _set_status(self, status: str, error: str | None = None) -> None:
        self.status = status
        self.last_error = error
        self._notify()

    async def async_run(self) -> None:
        """Connect, receive bytes, and retry after transport failures."""
        try:
            while not self._stopping:
                writer = None
                self._set_status("connecting")
                try:
                    reader, writer = await self._connection_factory(
                        url=self.device,
                        baudrate=self.baudrate,
                    )
                    self._writer = writer
                    self._set_status("connected")
                    await self._receive(reader)
                    if not self._stopping:
                        raise OSError("Serial stream closed")
                except asyncio.CancelledError:
                    raise
                except (OSError, TimeoutError, SerialException) as err:
                    _LOGGER.warning(
                        "ABL eMH1 RS485 connection on %s failed: %s",
                        self.device,
                        err,
                    )
                    self._set_status("error", str(err))
                finally:
                    self._writer = None
                    if writer is not None:
                        writer.close()
                        try:
                            await writer.wait_closed()
                        except (OSError, SerialException):
                            _LOGGER.debug(
                                "Error while closing ABL serial port %s",
                                self.device,
                                exc_info=True,
                            )
                if not self._stopping:
                    await asyncio.sleep(self._reconnect_delay)
        finally:
            self._set_status("disconnected")

    async def _receive(self, reader: Any) -> None:
        """Capture incoming data blocks without interpreting their contents."""
        async for block in iter_idle_delimited_blocks(reader, idle_gap=self._idle_gap):
            self.received_bytes += len(block)
            self.block_count += 1
            self.last_block_hex = block.hex(" ").upper()
            self.last_received = datetime.now(UTC).isoformat()
            _LOGGER.debug(
                "ABL eMH1 RS485 RX block %d (%d bytes, idle-delimited; "
                "protocol not decoded): %s",
                self.block_count,
                len(block),
                self.last_block_hex,
            )
            self._notify()
