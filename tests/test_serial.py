"""Tests for ABL Modbus ASCII requests, responses and register decoding."""

import asyncio

import pytest

from abl.serial import (
    AblSerialReceiver,
    ModbusAsciiParser,
    build_read_holding_registers_request,
    build_write_current_request,
    build_write_outlet_state_request,
    decode_outlet_enabled,
    decode_read_holding_registers_response,
    decode_write_multiple_registers_response,
    encode_current_setpoint,
)


def make_response(address: int, values: list[int]) -> bytes:
    """Build a valid function-03 Modbus ASCII response for tests."""
    data = b"".join(value.to_bytes(2, "big") for value in values)
    pdu = bytes((address, 0x03, len(data))) + data
    lrc = (-sum(pdu)) & 0xFF
    return b">" + (pdu + bytes((lrc,))).hex().upper().encode() + b"\r\n"


class FakeReader:
    """Return one prepared response."""

    def __init__(self, response: bytes) -> None:
        self.response = response

    async def read(self, _size: int) -> bytes:
        response, self.response = self.response, b""
        if response:
            return response
        await asyncio.sleep(10)
        return b""


class FakeWriter:
    """Capture writes without a physical serial port."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.writes.append(data)

    async def drain(self) -> None:
        return

    def close(self) -> None:
        return

    async def wait_closed(self) -> None:
        return


def test_abl_response_uses_greater_than_start_marker() -> None:
    """ABL replies use > even though master requests use :."""
    frame = b">0103063300A1646464F6\r\n"
    assert decode_read_holding_registers_response(
        frame, expected_address=1, expected_count=3
    ) == [0x3300, 0xA164, 0x6464]


def test_read_requests_use_documented_register_blocks() -> None:
    """Requests address the exact two documented register ranges."""
    assert build_read_holding_registers_request(0x002E, 5) == b":0103002E0005C9\r\n"
    assert build_read_holding_registers_request(0x0033, 3) == b":010300330003C6\r\n"
    assert build_read_holding_registers_request(0x000F, 5) == b":0103000F0005E8\r\n"


def test_request_rejects_invalid_ranges() -> None:
    with pytest.raises(ValueError):
        build_read_holding_registers_request(0xFFFF, 2)
    with pytest.raises(ValueError):
        build_read_holding_registers_request(0x002E, 0)


def test_decode_register_block_and_example_values() -> None:
    frame = make_response(1, [0x2EC3, 0x810A, 0x0064, 0x0064, 0x0640])
    assert decode_read_holding_registers_response(
        frame, expected_address=1, expected_count=5
    ) == [0x2EC3, 0x810A, 0x0064, 0x0064, 0x0640]


def test_decode_rejects_wrong_count_and_lrc() -> None:
    frame = make_response(1, [0x2EC3])
    with pytest.raises(ValueError, match="byte count"):
        decode_read_holding_registers_response(
            frame, expected_address=1, expected_count=5
        )
    bad = frame[:-4] + b"00\r\n"
    with pytest.raises(ValueError):
        decode_read_holding_registers_response(
            bad, expected_address=1, expected_count=1
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_register", "expected"),
    [(0x2EE0, False), (0x2EA1, True), (0x2EC2, True)],
)
async def test_refresh_outlet_state_reads_fresh_status_register(
    status_register: int, expected: bool
) -> None:
    """The phase interlock uses a fresh 0x002E response, not the cached value."""
    receiver = AblSerialReceiver("/dev/null", 38400)
    receiver.status = "connected"
    receiver.registers[0x002E] = 0x2EA1
    writer = FakeWriter()
    receiver._reader = FakeReader(
        make_response(1, [status_register, 0x810A, 0x0064, 0x0064, 0x0640])
    )
    receiver._writer = writer

    assert await receiver.async_refresh_outlet_state() is expected
    assert receiver.registers[0x002E] == status_register
    assert writer.writes == [build_read_holding_registers_request(0x002E, 5)]


def test_parser_handles_fragmented_and_concatenated_frames() -> None:
    parser = ModbusAsciiParser()
    frame = make_response(1, [0x2EC3, 0x810A])
    assert parser.feed(frame[:7]) == []
    assert parser.feed(frame[7:] + frame) == [frame, frame]
    assert parser.invalid_frames == 0


def test_parser_rejects_bad_lrc_and_recovers() -> None:
    parser = ModbusAsciiParser()
    valid = make_response(1, [0x1234])
    invalid = valid[:-4] + b"00\r\n"
    assert parser.feed(invalid + valid) == [valid]
    assert parser.invalid_frames == 1


def test_parser_counts_noise_instead_of_silently_discarding_it() -> None:
    parser = ModbusAsciiParser()
    frame = make_response(1, [0x1234])
    assert parser.feed(b"\x00\xffgarbage" + frame) == [frame]
    assert parser.noise_bytes == len(b"\x00\xffgarbage")
    assert parser.last_noise_hex is not None


@pytest.mark.asyncio
async def test_receiver_ignores_echo_and_accepts_response() -> None:
    """A local TX echo is ignored while the following slave reply is decoded."""
    values = [0x2EC3, 0x810A, 0x0064, 0x0064, 0x0640]
    request = build_read_holding_registers_request(0x002E, 5)
    response = request + make_response(1, values)
    reader = FakeReader(response)
    writer = FakeWriter()
    receiver = AblSerialReceiver("/dev/null", 38400)

    await receiver._read_register_block(reader, writer, 0x002E, 5)

    assert writer.writes == [request]
    assert receiver.received_bytes == len(response)
    assert receiver.response_bytes == len(response)
    assert receiver.registers[0x002E] == 0x2EC3
    assert receiver.registers[0x002F] == 0x810A
    assert receiver.successful_responses == 1
    assert receiver.echo_count == 1
    assert receiver.response_timeout_count == 0


def test_status_register_example_values() -> None:
    """The documented example is preserved as raw 16-bit register values."""
    values = [0x2EC3, 0x810A, 0x0064, 0x0064, 0x0640]
    assert values[0] & 0xFF == 0xC3
    assert values[1] & 0x8000
    assert values[1] & 0x0FFF == 0x010A
    assert (values[1] & 0x0FFF) / 10 == 26.6


@pytest.mark.asyncio
async def test_receiver_polls_and_updates_hardware_max_current_registers() -> None:
    """A valid 0x000F response updates the full five-register block."""
    values = [0x0F3F, 0x010B, 0x0085, 0x0085, 0x0085]
    request = build_read_holding_registers_request(0x000F, 5)
    reader = FakeReader(request + make_response(1, values))
    writer = FakeWriter()
    receiver = AblSerialReceiver("/dev/null", 38400)
    await receiver._read_register_block(reader, writer, 0x000F, 5)
    assert writer.writes == [request]
    assert [receiver.registers[0x000F + i] for i in range(5)] == values
    assert receiver.successful_responses == 1


@pytest.mark.asyncio
async def test_receiver_skips_late_response_from_another_register_block() -> None:
    """A delayed five-register reply must not overwrite the 0x000F cache."""
    stale = make_response(1, [0x2EC3, 0x810A, 0x0064, 0x0064, 0x0640])
    current = make_response(1, [0x0F3F, 0x010B, 0x0085, 0x0085, 0x0085])
    reader = FakeReader(stale + current)
    writer = FakeWriter()
    receiver = AblSerialReceiver("/dev/null", 38400)

    await receiver._read_register_block(reader, writer, 0x000F, 5)

    assert receiver.registers[0x000F] == 0x0F3F
    assert receiver.successful_responses == 1


def test_current_setpoint_encoding_includes_zero_amp_special_case() -> None:
    """Zero amps maps to ABL's special duty-cycle value, not a UI minimum."""
    assert encode_current_setpoint(0) == 0x03E8
    assert encode_current_setpoint(1) == 16
    assert encode_current_setpoint(10) == 166


def test_write_current_request_uses_function_16_and_register_0014() -> None:
    """Current writes use one holding register at 0x0014 with a valid LRC."""
    assert build_write_current_request(0) == b":0110001400010203E8ED\r\n"
    assert build_write_current_request(10) == b":0110001400010200A632\r\n"


def test_write_current_rejects_negative_and_non_integer_values() -> None:
    with pytest.raises(ValueError):
        build_write_current_request(-1)
    with pytest.raises(ValueError):
        build_write_current_request(1.5)  # type: ignore[arg-type]


def test_decode_function_16_acknowledgement() -> None:
    decode_write_multiple_registers_response(
        b">011000140001DA\r\n",
        expected_address=1,
        expected_register=0x0014,
    )
    with pytest.raises(ValueError):
        decode_write_multiple_registers_response(
            b">011000150001D9\r\n",
            expected_address=1,
            expected_register=0x0014,
        )


@pytest.mark.asyncio
async def test_receiver_writes_zero_amp_and_updates_only_after_ack() -> None:
    """The confirmed 0 A command uses the special value and preserves state."""
    receiver = AblSerialReceiver("/dev/null", 38400)
    receiver.registers[0x000F] = 0x0F3F  # 16 A hardware maximum
    receiver.status = "connected"
    reader = FakeReader(b">011000140001DA\r\n")
    writer = FakeWriter()
    receiver._reader, receiver._writer = reader, writer

    assert await receiver.async_write_current(0) is True
    assert writer.writes == [build_write_current_request(0)]
    assert receiver.current_setpoint == 0


@pytest.mark.asyncio
async def test_receiver_rejects_setpoint_above_maximum_without_writing() -> None:
    receiver = AblSerialReceiver("/dev/null", 38400)
    receiver.registers[0x000F] = 0x0F3F  # 16 A hardware maximum
    receiver.status = "connected"
    writer = FakeWriter()
    receiver._reader, receiver._writer = FakeReader(b""), writer

    with pytest.raises(ValueError, match="exceeds hardware maximum"):
        await receiver.async_write_current(17)
    assert writer.writes == []


@pytest.mark.asyncio
async def test_receiver_opens_serial_port_with_matfroh_settings() -> None:
    """Use the same async serial transport settings as Matfroh's integration."""
    called = asyncio.Event()
    connection_args: dict[str, object] = {}

    async def fake_connection_factory(**kwargs):
        connection_args.update(kwargs)
        called.set()
        await asyncio.Future()

    receiver = AblSerialReceiver(
        "/dev/ttyUSB0", 38400, connection_factory=fake_connection_factory
    )
    task = asyncio.create_task(receiver.async_run())
    try:
        await asyncio.wait_for(called.wait(), timeout=1)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert connection_args == {
        "url": "/dev/ttyUSB0",
        "baudrate": 38400,
        "bytesize": 8,
        "parity": "E",
        "stopbits": 1,
    }


def test_physical_outlet_commands_use_documented_register_0005() -> None:
    """ABL's physical enable/disable commands are distinct from current writes."""
    assert build_write_outlet_state_request(True) == b":01100005000102A1A1A5\r\n"
    assert build_write_outlet_state_request(False) == b":01100005000102E0E027\r\n"
    assert build_write_outlet_state_request(True, 2) == b":02100005000102A1A1A4\r\n"


def test_decode_outlet_enabled_uses_confirmed_wallbox_status() -> None:
    """Only normal enabled states and the explicit E0 state are reported."""
    assert decode_outlet_enabled({0x002E: 0x2EA1}) is True
    assert decode_outlet_enabled({0x002E: 0x2EB2}) is True
    assert decode_outlet_enabled({0x002E: 0x2EC4}) is True
    assert decode_outlet_enabled({0x002E: 0x2EE0}) is False
    assert decode_outlet_enabled({0x002E: 0x2EE2}) is None
    assert decode_outlet_enabled({0x002E: 0x2EF2}) is None
    assert decode_outlet_enabled({}) is None


@pytest.mark.asyncio
async def test_receiver_physically_enables_outlet_and_waits_for_ack() -> None:
    """The A1A1 command writes register 0x0005, not the current setpoint."""
    receiver = AblSerialReceiver("/dev/null", 38400, device_address=2)
    receiver.registers[0x002E] = 0x2EE0
    receiver.status = "connected"
    reader = FakeReader(b">021000050001E8\r\n")
    writer = FakeWriter()
    receiver._reader, receiver._writer = reader, writer

    assert await receiver.async_set_outlet_enabled(True) is True
    assert writer.writes == [build_write_outlet_state_request(True, 2)]
    # The switch feedback remains tied to the polled status register.
    assert decode_outlet_enabled(receiver.registers) is False


@pytest.mark.asyncio
async def test_receiver_physically_disables_outlet_with_ack() -> None:
    """The E0E0 command is independent of the current setpoint register."""
    receiver = AblSerialReceiver("/dev/null", 38400)
    receiver.registers[0x002E] = 0x2EC2
    receiver.status = "connected"
    reader = FakeReader(b">011000050001E9\r\n")
    writer = FakeWriter()
    receiver._reader, receiver._writer = reader, writer

    assert await receiver.async_set_outlet_enabled(False) is True
    assert writer.writes == [build_write_outlet_state_request(False)]


@pytest.mark.asyncio
async def test_receiver_can_restore_outlet_before_status_poll_updates() -> None:
    """An acknowledged disable permits re-enable even while status cache is stale."""
    receiver = AblSerialReceiver("/dev/null", 38400)
    receiver.registers[0x002E] = 0x2EC2
    receiver.status = "connected"
    writer = FakeWriter()
    receiver._reader, receiver._writer = (
        FakeReader(b">011000050001E9\r\n"),
        writer,
    )

    assert await receiver.async_set_outlet_enabled(False) is True
    # The polled status still says C2, but the disable command was acknowledged.
    assert receiver.registers[0x002E] == 0x2EC2

    receiver._reader = FakeReader(b">011000050001E9\r\n")
    assert await receiver.async_set_outlet_enabled(True) is True
    assert writer.writes == [
        build_write_outlet_state_request(False),
        build_write_outlet_state_request(True),
    ]


@pytest.mark.asyncio
async def test_receiver_does_not_enable_from_unsupported_state() -> None:
    """A1 is only requested from the documented E0 or E2 states."""
    receiver = AblSerialReceiver("/dev/null", 38400)
    receiver.registers[0x002E] = 0x2EF2
    with pytest.raises(ValueError, match="state is E0 or E2"):
        await receiver.async_set_outlet_enabled(True)


@pytest.mark.asyncio
async def test_receiver_enable_is_idempotent_when_already_enabled() -> None:
    receiver = AblSerialReceiver("/dev/null", 38400)
    receiver.registers[0x002E] = 0x2EB1
    assert await receiver.async_set_outlet_enabled(True) is True


@pytest.mark.asyncio
async def test_poll_retries_failed_block_and_continues_remaining_blocks() -> None:
    """One transient timeout is retried and later blocks are still polled."""
    receiver = AblSerialReceiver("/dev/null", 38400)
    calls: list[int] = []
    attempts = {0x000F: 0}

    async def read_block(_reader, _writer, start, _count):
        calls.append(start)
        if start == 0x000F:
            attempts[start] += 1
            return attempts[start] == 2
        return True

    receiver._read_register_block = read_block
    assert await receiver.async_poll_register_blocks(object(), object()) is True
    assert calls == [0x000F, 0x000F, 0x002E, 0x0033]


@pytest.mark.asyncio
async def test_poll_continues_after_block_fails_both_attempts() -> None:
    """A persistently missing block does not starve other register ranges."""
    receiver = AblSerialReceiver("/dev/null", 38400)
    calls: list[int] = []

    async def read_block(_reader, _writer, start, _count):
        calls.append(start)
        return start != 0x000F

    receiver._read_register_block = read_block
    assert await receiver.async_poll_register_blocks(object(), object()) is True
    assert calls == [0x000F, 0x000F, 0x002E, 0x0033]


@pytest.mark.asyncio
async def test_poll_reports_no_response_when_every_block_fails() -> None:
    receiver = AblSerialReceiver("/dev/null", 38400)

    async def read_block(_reader, _writer, _start, _count):
        return False

    receiver._read_register_block = read_block
    assert await receiver.async_poll_register_blocks(object(), object()) is False


@pytest.mark.asyncio
async def test_receiver_reconnects_after_three_empty_poll_cycles() -> None:
    """The standalone receiver reopens a silent serial connection."""
    opened = 0

    async def connection_factory(**_kwargs):
        nonlocal opened
        opened += 1
        return FakeReader(b""), FakeWriter()

    receiver = AblSerialReceiver(
        "/dev/ttyUSB0",
        38400,
        connection_factory=connection_factory,
        reconnect_delay=0.001,
        poll_interval=0.001,
    )

    async def no_response(_reader, _writer):
        return False

    receiver.async_poll_register_blocks = no_response

    task = asyncio.create_task(receiver.async_run())
    try:
        for _ in range(500):
            if opened >= 2:
                break
            await asyncio.sleep(0.001)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert opened >= 2
