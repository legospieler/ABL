# Changelog

## 0.1.0-dev4

- Poll holding-register blocks 0x002E–0x0032 and 0x0033–0x0035 using Modbus ASCII function 03.
- Configure the serial connection for 38400 baud, 8E1 by default.
- Add wallbox status, IEC state, CP flags, EN1/EN2 and duty-cycle sensors.
- Expose undocumented engineering values as raw diagnostic registers without assigning guessed units or meanings.
- Keep the communication read-only with respect to wallbox settings; only function-03 read requests are sent.

## 0.1.0-dev3

- Add incremental Modbus ASCII frame parsing and LRC validation.
- Add serial receive diagnostics.
