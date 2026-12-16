"""Modbus ASCII polling and register decoding for the ABL eMH1."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import serialx

from .current import decode_hardware_max_current

_LOGGER = logging.getLogger(__name__)
READ_SIZE = 256
DEFAULT_DEVICE_ADDRESS = 1
DEFAULT_POLL_INTERVAL = 1.0
# Register 0x000F contains the hardware current limit; read its five-register block.
REGISTER_BLOCKS = ((0x000F, 5), (0x002E, 5), (0x0033, 3))
RESPONSE_TIMEOUT = 1.0
REGISTER_BLOCK_RETRIES = 1
MAX_CONSECUTIVE_EMPTY_CYCLES = 3
FRAME_STARTS = (ord(":"), ord(">"))
FRAME_END = b"\r\n"
MAX_FRAME_LENGTH = 513


class ModbusAsciiParser:
    """Incrementally extract and validate standard Modbus ASCII frames."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self.invalid_frames = 0
        self.noise_bytes = 0
        self.last_noise_hex: str | None = None

    def feed(self, data: bytes) -> list[bytes]:
        """Add arbitrary serial chunks and return complete valid frames."""
        self._buffer.extend(data)
        frames: list[bytes] = []
        while True:
            starts = [self._buffer.find(bytes((marker,))) for marker in FRAME_STARTS]
            starts = [position for position in starts if position >= 0]
            start = min(starts) if starts else -1
            if start < 0:
                if self._buffer:
                    self.noise_bytes += len(self._buffer)
                    self.last_noise_hex = bytes(self._buffer[-64:]).hex(" ").upper()
                    self._buffer.clear()
                break
            if start:
                noise = bytes(self._buffer[:start])
                self.noise_bytes += len(noise)
                self.last_noise_hex = noise[-64:].hex(" ").upper()
                del self._buffer[:start]
            end = self._buffer.find(FRAME_END, 1)
            if end < 0:
                if len(self._buffer) > MAX_FRAME_LENGTH:
                    self.invalid_frames += 1
                    del self._buffer[0]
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
    if not frame.startswith(b">") or not frame.endswith(b"\r\n"):
        raise ValueError("Invalid ABL Modbus ASCII response boundaries")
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
        if len(payload) < 4:
            raise ValueError("Truncated Modbus exception response")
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


def encode_current_setpoint(current: int) -> int:
    """Convert an ampere setpoint to the ABL duty-cycle register value."""
    if isinstance(current, bool) or not isinstance(current, int) or current < 0:
        raise ValueError("Current setpoint must be a non-negative integer")
    return 1000 if current == 0 else int(current * 16.6)


def build_write_current_request(
    current: int, device_address: int = DEFAULT_DEVICE_ADDRESS
) -> bytes:
    """Build the ABL function-16 write for current setpoint register 0x0014."""
    if not 1 <= device_address <= 247:
        raise ValueError("Invalid Modbus device address")
    duty_cycle = encode_current_setpoint(current)
    pdu = bytes(
        (
            device_address,
            0x10,
            0x00,
            0x14,
            0x00,
            0x01,
            0x02,
            duty_cycle >> 8,
            duty_cycle & 0xFF,
        )
    )
    lrc = (-sum(pdu)) & 0xFF
    return b":" + (pdu + bytes((lrc,))).hex().upper().encode("ascii") + b"\r\n"


def build_write_outlet_state_request(
    enabled: bool, device_address: int = DEFAULT_DEVICE_ADDRESS
) -> bytes:
    """Build the ABL function-16 command for physical outlet enable/disable."""
    if not isinstance(enabled, bool):
        raise ValueError("Outlet enabled state must be a boolean")
    if not 1 <= device_address <= 247:
        raise ValueError("Invalid Modbus device address")
    state_command = 0xA1A1 if enabled else 0xE0E0
    pdu = bytes(
        (
            device_address,
            0x10,
            0x00,
            0x05,
            0x00,
            0x01,
            0x02,
            state_command >> 8,
            state_command & 0xFF,
        )
    )
    lrc = (-sum(pdu)) & 0xFF
    return b":" + (pdu + bytes((lrc,))).hex().upper().encode("ascii") + b"\r\n"


def decode_outlet_enabled(registers: dict[int, int]) -> bool | None:
    """Decode the physical outlet state from ABL status register 0x002E."""
    status = registers.get(0x002E)
    if status is None:
        return None
    state = status & 0xFF
    if state in (0xA1, 0xB1, 0xB2, 0xC2, 0xC3, 0xC4):
        return True
    if state == 0xE0:
        return False
    # Setup, production, bus-idle and fault states are neither confirmed
    # operational nor the explicit outlet-disabled state.
    return None


def decode_write_multiple_registers_response(
    frame: bytes, *, expected_address: int, expected_register: int
) -> None:
    """Validate a Modbus function-16 acknowledgement for one register."""
    if not frame.startswith(b">") or not frame.endswith(b"\r\n"):
        raise ValueError("Invalid ABL Modbus ASCII response boundaries")
    try:
        payload = bytes.fromhex(frame[1:-2].decode("ascii"))
    except (UnicodeDecodeError, ValueError) as err:
        raise ValueError("Invalid Modbus ASCII hexadecimal payload") from err
    if len(payload) != 7 or sum(payload) & 0xFF:
        raise ValueError("Invalid Modbus function-16 acknowledgement LRC or length")
    if payload[0] != expected_address or payload[1] != 0x10:
        raise ValueError("Unexpected Modbus function-16 acknowledgement")
    register = int.from_bytes(payload[2:4], "big")
    count = int.from_bytes(payload[4:6], "big")
    if register != expected_register or count != 1:
        raise ValueError("Acknowledgement does not match current setpoint register")


class AblSerialReceiver:
    """Poll documented ABL register blocks over a read/write serial connection."""

    def __init__(
        self,
        device: str,
        baudrate: int,
        *,
        connection_factory: Callable[..., Any] = serialx.open_serial_connection,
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
        self.response_bytes = 0
        self.frame_count = 0
        self.invalid_frame_count = 0
        self.noise_byte_count = 0
        self.echo_count = 0
        self.response_timeout_count = 0
        self.last_frame_hex: str | None = None
        self.last_rx_chunk_hex: str | None = None
        self.last_tx_frame_hex: str | None = None
        self.last_noise_hex: str | None = None
        self.last_received: str | None = None
        self.last_valid_response: str | None = None
        self.successful_responses = 0
        self.registers: dict[int, int] = {}
        self.last_poll: str | None = None
        self.current_setpoint: int | None = None
        # Track acknowledged outlet commands separately from polled status, which
        # may remain stale until the next register poll completes.
        self._outlet_commanded_enabled: bool | None = None
        self._reader: Any | None = None
        self._writer: Any | None = None
        self._io_lock = asyncio.Lock()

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
        if status != "connected":
            self._outlet_commanded_enabled = None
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
                        bytesize=8,
                        parity="E",
                        stopbits=1,
                    )
                    self._reader, self._writer = reader, writer
                    self._set_status("connected")
                    consecutive_empty_cycles = 0
                    while not self._stopping:
                        cycle_ok = await self.async_poll_register_blocks(reader, writer)
                        if cycle_ok:
                            consecutive_empty_cycles = 0
                        else:
                            consecutive_empty_cycles += 1
                            if consecutive_empty_cycles >= MAX_CONSECUTIVE_EMPTY_CYCLES:
                                raise OSError(
                                    "No valid ABL responses in "
                                    f"{MAX_CONSECUTIVE_EMPTY_CYCLES} consecutive "
                                    "poll cycles"
                                )
                        self.last_poll = datetime.now(UTC).isoformat()
                        self._notify()
                        await asyncio.sleep(self._poll_interval)
                except asyncio.CancelledError:
                    raise
                except (OSError, TimeoutError, ValueError) as err:
                    _LOGGER.warning("ABL eMH1 serial communication failed: %s", err)
                    self._set_status("error", str(err))
                except Exception as err:  # noqa: BLE001
                    # Serial backends can raise implementation-specific exceptions.
                    # Never let one unexpected transport error kill the background
                    # task permanently; report it and retry like other connection
                    # failures so HA setup remains independent of wallbox state.
                    _LOGGER.exception("Unexpected ABL eMH1 transport error")
                    self._set_status("error", f"{type(err).__name__}: {err}")
                finally:
                    self._reader = None
                    self._writer = None
                    if writer is not None:
                        try:
                            writer.close()
                            await writer.wait_closed()
                        except Exception:  # noqa: BLE001
                            _LOGGER.debug(
                                "Error closing ABL serial port", exc_info=True
                            )
                if not self._stopping:
                    await asyncio.sleep(self._reconnect_delay)
        finally:
            self._set_status("disconnected")

    async def async_poll_register_blocks(self, reader: Any, writer: Any) -> bool:
        """Poll every block, retrying an isolated timeout once.

        Return whether at least one block responded during this cycle. A failed
        block must not prevent fresh data from the remaining blocks.
        """
        received_response = False
        for start_address, count in REGISTER_BLOCKS:
            block_ok = False
            for attempt in range(REGISTER_BLOCK_RETRIES + 1):
                if await self._read_register_block(
                    reader, writer, start_address, count
                ):
                    block_ok = True
                    received_response = True
                    break
                if attempt < REGISTER_BLOCK_RETRIES:
                    _LOGGER.warning(
                        "Retrying ABL register block 0x%04X–0x%04X (attempt %d/%d)",
                        start_address,
                        start_address + count - 1,
                        attempt + 2,
                        REGISTER_BLOCK_RETRIES + 1,
                    )
            if not block_ok:
                _LOGGER.warning(
                    "ABL register block 0x%04X–0x%04X failed after %d attempts; "
                    "continuing with the remaining blocks",
                    start_address,
                    start_address + count - 1,
                    REGISTER_BLOCK_RETRIES + 1,
                )
        return received_response

    async def _read_register_block(
        self, reader: Any, writer: Any, start_address: int, count: int
    ) -> bool:
        """Serialize a register read against all other serial transactions."""
        async with self._io_lock:
            return await self._read_register_block_unlocked(
                reader, writer, start_address, count
            )

    async def async_write_current(self, current: int) -> bool:
        """Write and confirm a current setpoint without disabling the wallbox."""
        if isinstance(current, bool) or not isinstance(current, int) or current < 0:
            raise ValueError("Current setpoint must be a non-negative integer")
        max_current = decode_hardware_max_current(self.registers)
        if max_current is None:
            raise ValueError("Hardware maximum current is not available")
        if current > max_current:
            raise ValueError(
                f"Current setpoint exceeds hardware maximum of {max_current} A"
            )

        async with self._io_lock:
            reader, writer = self._reader, self._writer
            if self.status != "connected" or reader is None or writer is None:
                raise OSError("ABL serial connection is not available")
            request = build_write_current_request(current, self.device_address)
            self.last_tx_frame_hex = request.hex(" ").upper()
            writer.write(request)
            await writer.drain()
            _LOGGER.info("Setting ABL charging current to %d A", current)
            deadline = asyncio.get_running_loop().time() + RESPONSE_TIMEOUT
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    self.response_timeout_count += 1
                    self._notify()
                    return False
                try:
                    chunk = await asyncio.wait_for(reader.read(READ_SIZE), remaining)
                except TimeoutError:
                    self.response_timeout_count += 1
                    self._notify()
                    return False
                if not chunk:
                    raise OSError(
                        "Serial stream closed while confirming current setpoint"
                    )
                self.received_bytes += len(chunk)
                self.response_bytes += len(chunk)
                self.last_rx_chunk_hex = chunk.hex(" ").upper()
                frames = self._parser.feed(chunk)
                self.invalid_frame_count = self._parser.invalid_frames
                self.noise_byte_count = self._parser.noise_bytes
                self.last_noise_hex = self._parser.last_noise_hex
                for frame in frames:
                    self.frame_count += 1
                    self.last_frame_hex = frame.hex(" ").upper()
                    self.last_received = datetime.now(UTC).isoformat()
                    if frame == request:
                        self.echo_count += 1
                        continue
                    try:
                        decode_write_multiple_registers_response(
                            frame,
                            expected_address=self.device_address,
                            expected_register=0x0014,
                        )
                    except ValueError:
                        _LOGGER.debug(
                            "Ignoring unrelated frame during current write: %s",
                            self.last_frame_hex,
                        )
                        continue
                    self.current_setpoint = current
                    self.last_valid_response = datetime.now(UTC).isoformat()
                    self._notify()
                    return True

    async def async_refresh_outlet_state(self) -> bool | None:
        """Read register 0x002E from the wallbox and return its outlet state."""
        async with self._io_lock:
            reader, writer = self._reader, self._writer
            if self.status != "connected" or reader is None or writer is None:
                raise OSError("ABL serial connection is not available")
            if not await self._read_register_block_unlocked(
                reader, writer, 0x002E, 5
            ):
                return None
            return decode_outlet_enabled(self.registers)

    async def async_set_outlet_enabled(self, enabled: bool) -> bool:
        """Physically enable or disable the ABL outlet through register 0x0005."""
        if not isinstance(enabled, bool):
            raise ValueError("Outlet enabled state must be a boolean")

        async with self._io_lock:
            current_state = self.registers.get(0x002E)
            state_code = current_state & 0xFF if current_state is not None else None
            if (
                enabled
                and state_code in (0xA1, 0xB1, 0xB2, 0xC2, 0xC3, 0xC4)
                and self._outlet_commanded_enabled is not False
            ):
                return True
            if (
                enabled
                and state_code not in (0xE0, 0xE2)
                and self._outlet_commanded_enabled is not False
            ):
                raise ValueError(
                    "Cannot enable the outlet unless its current ABL state is E0 or E2"
                )
            if (
                not enabled
                and state_code == 0xE0
                and self._outlet_commanded_enabled is not True
            ):
                return True

            reader, writer = self._reader, self._writer
            if self.status != "connected" or reader is None or writer is None:
                raise OSError("ABL serial connection is not available")
            request = build_write_outlet_state_request(enabled, self.device_address)
            self.last_tx_frame_hex = request.hex(" ").upper()
            writer.write(request)
            await writer.drain()
            _LOGGER.info(
                "Physically %s ABL outlet at Modbus address %s",
                "enabling" if enabled else "disabling",
                self.device_address,
            )
            deadline = asyncio.get_running_loop().time() + RESPONSE_TIMEOUT
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    self.response_timeout_count += 1
                    self._notify()
                    return False
                try:
                    chunk = await asyncio.wait_for(reader.read(READ_SIZE), remaining)
                except TimeoutError:
                    self.response_timeout_count += 1
                    self._notify()
                    return False
                if not chunk:
                    raise OSError(
                        "Serial stream closed while confirming outlet state command"
                    )
                self.received_bytes += len(chunk)
                self.response_bytes += len(chunk)
                self.last_rx_chunk_hex = chunk.hex(" ").upper()
                frames = self._parser.feed(chunk)
                self.invalid_frame_count = self._parser.invalid_frames
                self.noise_byte_count = self._parser.noise_bytes
                self.last_noise_hex = self._parser.last_noise_hex
                for frame in frames:
                    self.frame_count += 1
                    self.last_frame_hex = frame.hex(" ").upper()
                    self.last_received = datetime.now(UTC).isoformat()
                    if frame == request:
                        self.echo_count += 1
                        continue
                    try:
                        decode_write_multiple_registers_response(
                            frame,
                            expected_address=self.device_address,
                            expected_register=0x0005,
                        )
                    except ValueError:
                        _LOGGER.debug(
                            "Ignoring unrelated frame during outlet state write: %s",
                            self.last_frame_hex,
                        )
                        continue
                    self._outlet_commanded_enabled = enabled
                    self.last_valid_response = datetime.now(UTC).isoformat()
                    self._notify()
                    return True

    async def _read_register_block_unlocked(
        self, reader: Any, writer: Any, start_address: int, count: int
    ) -> bool:
        """Send a request and parse received bytes without a destructive pre-read."""
        request = build_read_holding_registers_request(
            start_address, count, self.device_address
        )
        self.last_tx_frame_hex = request.hex(" ").upper()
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
                self.response_timeout_count += 1
                _LOGGER.warning(
                    "Timeout waiting for ABL response for registers 0x%04X–0x%04X",
                    start_address,
                    start_address + count - 1,
                )
                self._notify()
                return False
            try:
                chunk = await asyncio.wait_for(reader.read(READ_SIZE), remaining)
            except TimeoutError:
                self.response_timeout_count += 1
                _LOGGER.warning(
                    "Timeout waiting for ABL response for registers 0x%04X–0x%04X",
                    start_address,
                    start_address + count - 1,
                )
                self._notify()
                return False
            if not chunk:
                raise OSError("Serial stream closed")

            self.received_bytes += len(chunk)
            self.response_bytes += len(chunk)
            self.last_rx_chunk_hex = chunk.hex(" ").upper()
            _LOGGER.debug(
                "ABL eMH1 RS485 RX chunk (%d bytes): %s",
                len(chunk),
                self.last_rx_chunk_hex,
            )
            frames = self._parser.feed(chunk)
            self.invalid_frame_count = self._parser.invalid_frames
            self.noise_byte_count = self._parser.noise_bytes
            self.last_noise_hex = self._parser.last_noise_hex

            for frame in frames:
                self.frame_count += 1
                self.last_frame_hex = frame.hex(" ").upper()
                self.last_received = datetime.now(UTC).isoformat()
                if frame == request:
                    self.echo_count += 1
                    _LOGGER.debug(
                        "Ignoring local RS485 adapter echo: %s", self.last_frame_hex
                    )
                    continue
                _LOGGER.debug(
                    "ABL eMH1 RS485 RX Modbus ASCII frame %d: %s",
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
                # ABL echoes the low byte of the requested start address
                # in the high byte of the first returned register (for example
                # 0x0F3F for a read beginning at 0x000F). This distinguishes
                # delayed replies from the other five-register block.
                if values[0] >> 8 != start_address & 0xFF:
                    _LOGGER.warning(
                        "Ignoring ABL response for unexpected register block "
                        "0x%04X (first register 0x%04X)",
                        start_address,
                        values[0],
                    )
                    continue
                for offset, value in enumerate(values):
                    self.registers[start_address + offset] = value
                self.successful_responses += 1
                self.last_valid_response = datetime.now(UTC).isoformat()
                self._notify()
                return True
            self._notify()
