"""Tests for ABL sensor value decoding."""

import pytest

from abl.current import (
    decode_hardware_max_current,
    decode_phase_current,
    decode_total_charging_power_kw,
)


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


@pytest.mark.parametrize(("raw", "expected"), [(0x0F3F, 16), (0x1E80, 32), (0x010B, 1)])
def test_decode_hardware_max_current(raw: int, expected: int) -> None:
    """Decode the first register using the ABL 244-counts-per-amp scale."""
    assert decode_hardware_max_current({0x000F: raw}) == expected


@pytest.mark.parametrize("registers", [{}, {0x000F: 0}, {0x000F: 0xFFFF}])
def test_hardware_max_current_rejects_missing_zero_and_implausible_values(
    registers: dict[int, int],
) -> None:
    assert decode_hardware_max_current(registers) is None


@pytest.mark.parametrize(
    ("registers", "expected"),
    [
        ({0x0030: 160, 0x0031: 160, 0x0032: 160}, 11.04),
        ({0x0030: 80, 0x0031: 0, 0x0032: 0}, 1.84),
        ({0x0030: 0, 0x0031: 0, 0x0032: 0}, 0.0),
    ],
)
def test_decode_total_charging_power_kw(
    registers: dict[int, int], expected: float
) -> None:
    """Total power uses the three 0.1 A phase-current values at 230 V."""
    assert decode_total_charging_power_kw(registers) == expected


@pytest.mark.parametrize(
    "registers",
    [
        {},
        {0x0030: 160, 0x0031: 160},
        {0x0030: 160, 0x0031: 0x03E8, 0x0032: 160},
        {0x0030: 160, 0x0031: 801, 0x0032: 160},
    ],
)
def test_total_charging_power_is_unavailable_for_missing_or_invalid_phase_data(
    registers: dict[int, int],
) -> None:
    """Never report a misleading partial sum when a phase is unavailable."""
    assert decode_total_charging_power_kw(registers) is None
