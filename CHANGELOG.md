# Changelog

## 0.1.0-dev10

- Use the same precise 0.1 A registers 0x0030–0x0032 for per-phase current sensors and total power calculation.
- Display sub-ampere phase currents instead of truncating them to whole amperes.
- Treat the ABL 0x03E8 sentinel and values above 80.0 A as unavailable for each phase.


## 0.1.0-dev9

- Add the calculated Gesamt-Ladeleistung sensor in kW using the precise 0.1 A phase-current registers 0x0030–0x0032.
- Mark the estimate unavailable if any phase is missing, reports the ABL 0x03E8 sentinel, or exceeds the documented 80.0 A range.
- Document the nominal 230 V-per-phase assumption; no direct power measurement is claimed.


## 0.1.0-dev8

- Add native EVCC enable switch, retained current setpoint and enabled feedback.
- Persist EVCC state across Home Assistant restarts.
- Write 0 A to the ABL on EVCC disable without overwriting the retained requested current.
- Restore the requested current on EVCC enable and after serial reconnect.
- Keep EVCC command state separate from physical wallbox enable and IEC status.


## 0.1.0-dev7

- Add a slider to set charging current from 0 A to the detected hardware maximum in 1 A steps.
- Write the setpoint to register 0x0014 using Modbus ASCII function 16 and confirm the acknowledgement before updating the displayed value.
- Encode 0 A internally as the ABL special value 1000 (0x03E8); normal values use int(current × 16.6).
- Serialize reads and writes on the RS485 connection and reject values above the detected hardware maximum.
- Keep the separate wallbox charging-enable state unchanged; a 0 A setpoint does not physically disable the wallbox.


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
