"""Pure helpers for decoding ABL current measurements."""


def decode_phase_current(registers: dict[int, int], phase: int) -> int | None:
    """Decode one phase current from the ABL 0x0033–0x0035 response."""
    if phase not in (1, 2, 3):
        raise ValueError("Phase must be 1, 2 or 3")
    reg34 = registers.get(0x0034)
    reg35 = registers.get(0x0035)
    if reg34 is None or reg35 is None:
        return None
    values = (reg34 & 0xFF, (reg35 >> 8) & 0xFF, reg35 & 0xFF)
    value = values[phase - 1]
    return value if value <= 80 else None


def decode_hardware_max_current(registers: dict[int, int]) -> int | None:
    """Decode ABL register 0x000F into the hardware limit in amperes.

    The ABL reference implementation uses round(raw / 244). Missing, zero
    and out-of-range values are treated as unavailable.
    """
    raw = registers.get(0x000F)
    if raw is None:
        return None
    current = round(raw / 244.0)
    return current if 1 <= current <= 32 else None


def decode_total_charging_power_kw(registers: dict[int, int]) -> float | None:
    """Estimate three-phase charging power from ABL 0.1 A phase registers.

    Registers 0x0030–0x0032 contain phase currents in 0.1 A units. The
    documented 0x03E8 sentinel means that the meter is unavailable or the
    wallbox is in state A. Values above 80.0 A are rejected as implausible.
    The estimate assumes 230 V per phase and does not measure power directly.
    """
    raw_currents = [registers.get(address) for address in (0x0030, 0x0031, 0x0032)]
    if any(value is None for value in raw_currents):
        return None
    if any(value == 0x03E8 or value > 800 for value in raw_currents):
        return None
    total_current_a = sum(raw_currents) / 10
    return round(total_current_a * 230 / 1000, 3)
