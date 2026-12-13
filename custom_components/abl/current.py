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
