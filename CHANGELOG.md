# Changelog

## 0.1.0-dev6

- Poll holding registers 0x000F–0x0013 and expose the hardware maximum current from 0x000F.
- Decode the hardware limit using the ABL reference scale (raw value / 244), with validation for unavailable or implausible values.
- Refresh the value automatically after every successful RS485 response and retain raw diagnostic data.
- Keep the hardware limit read-only; no write command is sent.

## 0.1.0-dev4

- Poll holding-register blocks 0x002E–0x0032 and 0x0033–0x0035 using Modbus ASCII function 03.
- Configure the serial connection for 38400 baud, 8E1 by default.
- Add wallbox status, IEC state, CP flags, EN1/EN2 and duty-cycle sensors.
- Expose undocumented engineering values as raw diagnostic registers without assigning guessed units or meanings.
- Keep the communication read-only with respect to wallbox settings; only function-03 read requests are sent.

## 0.1.0-dev3

- Add incremental Modbus ASCII frame parsing and LRC validation.
- Add serial receive diagnostics.
