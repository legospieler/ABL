"""Tests for ABL Modbus ASCII requests, responses and register decoding."""

import pytest

from abl.serial import (
    ModbusAsciiParser,
    build_read_holding_registers_request,
    decode_read_holding_registers_response,
)


def make_response(address: int, values: list[int]) -> bytes:
    """Build a valid function-03 Modbus ASCII response for tests."""
    data = b"".join(value.to_bytes(2, "big") for value in values)
    pdu = bytes((address, 0x03, len(data))) + data
    lrc = (-sum(pdu)) & 0xFF
    return b":" + (pdu + bytes((lrc,))).hex().upper().encode() + b"\\r\\n"


def test_read_requests_use_documented_register_blocks() -> None:
    """Requests address the exact two documented register ranges."""
    assert build_read_holding_registers_request(0x002E, 5) == b":0103002E0005C9\\r\\n"
    assert build_read_holding_registers_request(0x0033, 3) == b":010300330003C6\\r\\n"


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
    bad = frame[:-4] + b"00\\r\\n"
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


def test_status_register_example_values() -> None:
    """The documented example is preserved as raw 16-bit register values."""
    values = [0x2EC3, 0x810A, 0x0064, 0x0064, 0x0640]
    assert values[0] & 0xFF == 0xC3
    assert values[1] & 0x8000
    assert values[1] & 0x0FFF == 0x010A
    assert (values[1] & 0x0FFF) / 10 == 26.6
