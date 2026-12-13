"""Tests for ABL Modbus ASCII requests, responses and register decoding."""

import asyncio

import pytest

from abl.serial import (
    AblSerialReceiver,
    ModbusAsciiParser,
    build_read_holding_registers_request,
    decode_read_holding_registers_response,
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
    request = build_read_holding_registers_request(0x000F, 5)
    reader = FakeReader(stale + current)
    writer = FakeWriter()
    receiver = AblSerialReceiver("/dev/null", 38400)

    await receiver._read_register_block(reader, writer, 0x000F, 5)

    assert receiver.registers[0x000F] == 0x0F3F
    assert receiver.successful_responses == 1
