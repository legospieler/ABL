"""Modbus ASCII polling and register decoding for the ABL eMH1."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from serialx import Parity, SerialException, StopBits, open_serial_connection

_LOGGER = logging.getLogger(__name__)
READ_SIZE = 256
DEFAULT_DEVICE_ADDRESS = 1
DEFAULT_POLL_INTERVAL = 1.0
REGISTER_BLOCKS = ((0x002E, 5), (0x0033, 3))
RESPONSE_TIMEOUT = 1.0
STALE_INPUT_TIMEOUT = 0.05
FRAME_START = ord(":")
FRAME_END = b"\r\n"
MAX_FRAME_LENGTH = 513


class ModbusAsciiParser:
    """Incrementally extract and validate standard Modbus ASCII frames."""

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
            raw = bytes(self._buffer[: end + len(FRAME_END)])
            del self._buffer[: end + len(FRAME_END)]
            payload = raw[1:-2]
            if not payload or len(payload) % 2:
                self.invalid_frames += 1
                continue
            try:
                decoded = bytes.fromhex(payload.decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                self.invalid_frames += 1
                continue
            if not decoded or sum(decoded) & 0xFF:
                self.invalid_frames += 1
                continue
            frames.append(raw)
        return frames


def build_read_holding_registers_request(
    start_address: int,
    register_count: int,
    device_address: int = DEFAULT_DEVICE_ADDRESS,
) -> bytes:
    """Build a Modbus ASCII function-03 request with a calculated LRC."""
    if not 1 <= device_address <= 247:
        raise ValueError("Invalid Modbus device address")
    if not 1 <= register_count <= 125:
        raise ValueError("Invalid Modbus register count")
    if not 0 <= start_address <= 0xFFFF:
        raise ValueError("Invalid Modbus start address")
    if start_address + register_count > 0x10000:
        raise ValueError("Modbus register range exceeds address space")
    pdu = bytes(
        (
            device_address,
            0x03,
            start_address >> 8,
            start_address & 0xFF,
            register_count >> 8,
            register_count & 0xFF,
        )
    )
    lrc = (-sum(pdu)) & 0xFF
    return b":" + (pdu + bytes((lrc,))).hex().upper().encode("ascii") + b"\r\n"


def decode_read_holding_registers_response(
    frame: bytes,
    *,
    expected_address: int,
    expected_count: int,
) -> list[int]:
    """Decode and validate a function-03 response into unsigned registers."""
    if not frame.startswith(b":") or not frame.endswith(b"\r\n"):
        raise ValueError("Invalid Modbus ASCII frame boundaries")
    try:
        payload = bytes.fromhex(frame[1:-2].decode("ascii"))
    except (UnicodeDecodeError, ValueError) as err:
        raise ValueError("Invalid Modbus ASCII hexadecimal payload") from err
    if len(payload) < 5 or sum(payload) & 0xFF:
        raise ValueError("Invalid Modbus ASCII response LRC or length")
    address, function = payload[0], payload[1]
    if address != expected_address:
        raise ValueError(f"Unexpected Modbus device address: {address}")
    if function == 0x83:
        raise ValueError(f"Modbus exception response: code 0x{payload[2]:02X}")
    if function != 0x03:
        raise ValueError(f"Unexpected Modbus function: 0x{function:02X}")
    byte_count = payload[2]
    data = payload[3:-1]
    if byte_count != expected_count * 2 or len(data) != byte_count:
        raise ValueError(
            f"Unexpected Modbus byte count: {byte_count}, expected {expected_count * 2}"
        )
    return [
        int.from_bytes(data[index : index + 2], "big")
        for index in range(0, byte_count, 2)
    ]


class AblSerialReceiver:
    """Poll documented ABL register blocks over a read/write serial connection."""

    def __init__(
        self,
        device: str,
        baudrate: int,
        *,
        connection_factory: Callable[..., Any] = open_serial_connection,
        reconnect_delay: float = 5.0,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        device_address: int = DEFAULT_DEVICE_ADDRESS,
    ) -> None:
        """Initialize the ABL Modbus client."""
        self.device = device
        self.baudrate = baudrate
        self._connection_factory = connection_factory
        self._reconnect_delay = reconnect_delay
        self._poll_interval = poll_interval
        self.device_address = device_address
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._listeners: list[Callable[[], None]] = []
        self._parser = ModbusAsciiParser()
        self.status = "disconnected"
        self.last_error: str | None = None
        self.received_bytes = 0
        self.frame_count = 0
        self.invalid_frame_count = 0
        self.last_frame_hex: str | None = None
        self.last_received: str | None = None
        self.registers: dict[int, int] = {}
        self.last_poll: str | None = None

    def add_listener(self, listener: Callable[[], None]) -> None:
        """Register a callback for state or register updates."""
        self._listeners.append(listener)

    def start(self, create_task: Callable[..., asyncio.Task[None]]) -> None:
        """Start the background polling task."""
        if self._task is None:
            self._stopping = False
            self._task = create_task(self.async_run())

    async def async_stop(self) -> None:
        """Stop polling and close the serial connection."""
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
        """Connect, poll the documented blocks, and reconnect on transport errors."""
        try:
            while not self._stopping:
                writer = None
                self._parser = ModbusAsciiParser()
                self._set_status("connecting")
                try:
                    reader, writer = await self._connection_factory(
                        url=self.device,
                        baudrate=self.baudrate,
                        byte_size=8,
                        parity=Parity.EVEN,
                        stopbits=StopBits.ONE,
                    )
                    self._set_status("connected")
                    while not self._stopping:
                        for start_address, count in REGISTER_BLOCKS:
                            await self._read_register_block(
                                reader, writer, start_address, count
                            )
                        self.last_poll = datetime.now(UTC).isoformat()
                        self._notify()
                        await asyncio.sleep(self._poll_interval)
                except asyncio.CancelledError:
                    raise
                except (OSError, TimeoutError, SerialException, ValueError) as err:
                    _LOGGER.warning("ABL eMH1 serial communication failed: %s", err)
                    self._set_status("error", str(err))
                finally:
                    if writer is not None:
                        writer.close()
                        try:
                            await writer.wait_closed()
                        except (OSError, SerialException):
                            _LOGGER.debug(
                                "Error closing ABL serial port", exc_info=True
                            )
                if not self._stopping:
                    await asyncio.sleep(self._reconnect_delay)
        finally:
            self._set_status("disconnected")

    async def _read_register_block(
        self, reader: Any, writer: Any, start_address: int, count: int
    ) -> None:
        """Drain stale input for the legacy 50-ms quiet window, then poll a block."""
        while True:
            try:
                stale = await asyncio.wait_for(
                    reader.read(READ_SIZE), timeout=STALE_INPUT_TIMEOUT
                )
            except TimeoutError:
                break
            if not stale:
                raise OSError("Serial stream closed")
            self.received_bytes += len(stale)
            _LOGGER.debug("Discarded stale ABL input before request: %s", stale.hex())

        request = build_read_holding_registers_request(
            start_address, count, self.device_address
        )
        writer.write(request)
        await writer.drain()
        _LOGGER.debug(
            "ABL eMH1 Modbus ASCII TX read request 0x%04X–0x%04X: %s",
            start_address,
            start_address + count - 1,
            request.decode("ascii").strip(),
        )

        deadline = asyncio.get_running_loop().time() + RESPONSE_TIMEOUT
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                _LOGGER.warning(
                    "Timeout reading ABL registers 0x%04X–0x%04X",
                    start_address,
                    start_address + count - 1,
                )
                return
            try:
                chunk = await asyncio.wait_for(reader.read(READ_SIZE), remaining)
            except TimeoutError:
                _LOGGER.warning(
                    "Timeout reading ABL registers 0x%04X–0x%04X",
                    start_address,
                    start_address + count - 1,
                )
                return
            if not chunk:
                raise OSError("Serial stream closed")
            self.received_bytes += len(chunk)
            frames = self._parser.feed(chunk)
            self.invalid_frame_count = self._parser.invalid_frames
            for frame in frames:
                self.frame_count += 1
                self.last_frame_hex = frame.hex(" ").upper()
                self.last_received = datetime.now(UTC).isoformat()
                _LOGGER.debug(
                    "ABL eMH1 RS485 RX frame %d: %s",
                    self.frame_count,
                    self.last_frame_hex,
                )
                try:
                    values = decode_read_holding_registers_response(
                        frame,
                        expected_address=self.device_address,
                        expected_count=count,
                    )
                except ValueError as err:
                    _LOGGER.warning("Ignoring unexpected ABL response: %s", err)
                    continue
                for offset, value in enumerate(values):
                    self.registers[start_address + offset] = value
                self._notify()
                return
