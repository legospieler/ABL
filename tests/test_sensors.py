"""Tests for ABL sensor value decoding."""

import pytest

from abl.current import decode_phase_current


@pytest.mark.parametrize(
    ("phase", "expected"),
    [(1, 6), (2, 7), (3, 8)],
)
def test_decode_phase_current_from_register_bytes(phase: int, expected: int) -> None:
    """Each phase maps to its documented byte in registers 0x0034/0x0035."""
    registers = {
        0x0034: 0xA106,  # state byte A1, followed by L1 current 6 A
        0x0035: 0x0708,  # L2 current 7 A, L3 current 8 A
    }

    assert decode_phase_current(registers, phase) == expected


def test_phase_current_is_unavailable_until_both_registers_are_read() -> None:
    assert decode_phase_current({0x0034: 0xA106}, 1) is None


def test_phase_current_rejects_implausible_measurement() -> None:
    registers = {0x0034: 0xA15A, 0x0035: 0x0708}
    assert decode_phase_current(registers, 1) is None


def test_phase_current_rejects_unknown_phase() -> None:
    with pytest.raises(ValueError, match="Phase"):
        decode_phase_current({0x0034: 0xA106, 0x0035: 0x0708}, 4)
