"""Read-only Modbus ASCII transport for the ABL eMH1."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from serialx import SerialException, open_serial_connection

_LOGGER = logging.getLogger(__name__)

READ_SIZE = 256
RECONNECT_DELAY = 5.0
FRAME_START = ord(":")
FRAME_END = b"\r\n"
MAX_FRAME_LENGTH = 513


class ModbusAsciiParser:
    """Incrementally extract and validate standard Modbus ASCII frames.

    A frame is ':' followed by an even number of ASCII hexadecimal characters
    (address, PDU and LRC), terminated by CRLF. The LRC is valid when the
    low byte of the sum of all decoded bytes is zero.
    """

    def __init__(self) -> None:
        self._buffer = bytearray()
        self.invalid_frames = 0

    def feed(self, data: bytes) -> list[bytes]:
        """Add arbitrary serial chunks and return complete valid frames."""
        self._buffer.extend(data)
        frames: list[bytes] = []

        while True:
            start = self._buffer.find(bytes((FRAME_START,)))
            if start < 0:
                self._buffer.clear()
                break
            if start:
                del self._buffer[:start]

            end = self._buffer.find(FRAME_END, 1)
            if end < 0:
                if len(self._buffer) > MAX_FRAME_LENGTH:
                    del self._buffer[0]
                    self.invalid_frames += 1
                    continue
                break

            raw_frame = bytes(self._buffer[: end + len(FRAME_END)])
            del self._buffer[: end + len(FRAME_END)]
            payload = raw_frame[1:-2]
            if not payload or len(payload) % 2:
                self.invalid_frames += 1
                _LOGGER.warning(
                    "Invalid Modbus ASCII frame length: %s",
                    raw_frame.hex(" ").upper(),
                )
                continue
            try:
                decoded = bytes.fromhex(payload.decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                self.invalid_frames += 1
                _LOGGER.warning(
                    "Non-hexadecimal Modbus ASCII frame: %s",
                    raw_frame.hex(" ").upper(),
                )
                continue
            if sum(decoded) & 0xFF:
                self.invalid_frames += 1
                _LOGGER.warning(
                    "Modbus ASCII LRC mismatch: %s",
                    raw_frame.hex(" ").upper(),
                )
                continue
            frames.append(raw_frame)

        return frames


class AblSerialReceiver:
    """Maintain a read-only serial connection and parse Modbus ASCII frames."""

    def __init__(
        self,
        device: str,
        baudrate: int,
        *,
        connection_factory: Callable[..., Any] = open_serial_connection,
        reconnect_delay: float = RECONNECT_DELAY,
    ) -> None:
        """Initialize the receiver."""
        self.device = device
        self.baudrate = baudrate
        self._connection_factory = connection_factory
        self._reconnect_delay = reconnect_delay
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._listeners: list[Callable[[], None]] = []
        self.status = "disconnected"
        self.last_error: str | None = None
        self.received_bytes = 0
        self.frame_count = 0
        self.invalid_frame_count = 0
        self.last_frame_hex: str | None = None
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
        """Read arbitrary chunks and emit only complete valid ASCII frames."""
        parser = ModbusAsciiParser()
        while data := await reader.read(READ_SIZE):
            self.received_bytes += len(data)
            frames = parser.feed(data)
            self.invalid_frame_count = parser.invalid_frames
            for frame in frames:
                self.frame_count += 1
                self.last_frame_hex = frame.hex(" ").upper()
                self.last_received = datetime.now(UTC).isoformat()
                _LOGGER.debug(
                    "ABL eMH1 RS485 Modbus ASCII RX frame %d: %s",
                    self.frame_count,
                    self.last_frame_hex,
                )
            self._notify()
