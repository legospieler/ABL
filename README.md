# ABL eMH1

Home Assistant custom integration for monitoring and current-setpoint control of the ABL eMH1.

## Requirements

Home Assistant 2026.5.0 or newer is required for the native serial port selector and `serialx` transport. During setup, choose the RS485 adapter from Home Assistant's serial port selector. It stores the most stable available device identifier and also supports ESPHome serial proxy ports. The transport is asynchronous and the physical RS485 adapter is opened once for all configured wallboxes sharing that port.

## Communication

The integration supports multiple ABL eMH1 wallboxes on one physical RS485 adapter. Add the integration once per wallbox, using the same serial device and baud rate and a distinct Modbus address (1–247) for each wallbox. Each entry creates a separate Home Assistant device with its own measurements, current setpoints and EVCC controls. The adapter is opened only once; requests to configured addresses are serialized and polled in turn. An unresponsive wallbox is bounded by the response timeout and does not permanently stop polling the other addresses. Removing one entry removes only that wallbox from the shared bus; the serial adapter closes when the last wallbox is removed. Removing a config entry also deletes its retained EVCC state. Existing single-wallbox entries are not migrated: remove the old ABL entry and add it again using the new name, serial device, baud rate and Modbus address.\n\nThe integration polls the configured serial device using Modbus ASCII function 03 (Read Holding Registers):

- 0x000F–0x0013 (5 registers) for the hardware current limit
- 0x002E–0x0032 (5 registers)
- 0x0033–0x0035 (3 registers)

The default serial settings are 38400 baud, 8 data bits, even parity and 1 stop bit (8E1). All wallboxes on the same adapter must use the same serial settings; each wallbox must have a unique Modbus address.

Register 0x002E is exposed as the ABL wallbox status. Its low byte is mapped to the IEC A/B/C/D state using the configured ABL status codes. Register 0x002F exposes CP detection (bit 15), reduced duty-cycle (bit 14), EN2 (bit 13), EN1 (bit 12) and duty-cycle (bits 11–0, 0.1 % per unit).

The first value returned by the 0x000F read is decoded as the hardware maximum current using the ABL reference scale (round(raw / 244)). Responses are also checked against the ABL start-register echo in the first register, so a delayed response from another five-register block cannot overwrite the current-limit cache. The Hardware-Maximalstrom sensor is refreshed automatically after each valid response. Missing, zero or implausible values outside 1–32 A are reported as unavailable. The raw register remains available as a diagnostic sensor. The hardware limit is read-only and is never changed by the integration.

Registers 0x0030–0x0032 provide the three phase currents in 0.1 A units. The integration uses these precise values to calculate the `Gesamt-Ladeleistung` sensor, assuming 230 V per phase: (L1 + L2 + L3) × 230 V. The result is displayed in kW and is an estimate, not a directly measured power value. The documented 0x03E8 sentinel (meter unavailable or state A), missing registers and values above 80.0 A make the calculated sensor unavailable; the integration never substitutes missing phases with zero. The per-phase current sensors also use these precise 0.1 A values, so their readings agree with the inputs to the power calculation. Registers 0x0033–0x0035 remain available for raw diagnostics.

### RS485 diagnostics

The serial-port-open state is not treated as proof of communication. The diagnostic sensor separately reports transmitted requests, received bytes, valid frames, invalid frames, non-ASCII noise, adapter echoes, response timeouts and the last raw RX chunk.

The previous 50 ms pre-request drain has been removed. It discarded every byte received during the quiet-window check before the Modbus parser could inspect it. All bytes received after a request are now passed to the parser; exact local request echoes are identified and ignored. ABL request frames start with a colon, but ABL response frames start with a greater-than sign (>); both end with CRLF and responses are checked using LRC. See the official [ABL Modbus ASCII interface specification](https://www.ablmobility.de/global/downloads/anleitungen/emh1/Schnittstellenbeschreibung_Modbus-ASCII.pdf).

## EVCC controls

The integration exposes native entities for EVCC to write directly: EVCC-Ladefreigabe (switch) and EVCC-Stromvorgabe (number). EVCC-Enabled is the corresponding read-only feedback entity. The requested current and enable state are stored across Home Assistant restarts. On disable, 0 A is written to the ABL while the requested EVCC current is retained; on enable, the retained current is restored. The EVCC command and feedback do not change the physical wallbox charging-enable state or the actual IEC A/B/C/D status. The separate **Ein-/Ausschalten** switch physically changes the outlet state using the documented register 0x0005 commands (0xA1A1 to enter A1, 0xE0E0 to enter E0). Its displayed state is derived from the polled wallbox status register 0x002E, not from the last command acknowledgement. Enabling is only requested from the documented E0 or E2 states. The existing Ladestromvorgabe entity remains a separate manual ABL control.

## Safety and scope

The integration also exposes a `Ladestromvorgabe` slider from 0 A to the detected hardware maximum in 1 A steps. It writes one holding register at 0x0014 using Modbus ASCII function 16 and updates its displayed value only after a matching acknowledgement. Normal setpoints are encoded as `int(current × 16.6)`. A setpoint of 0 A uses the ABL-specific raw value `1000` (`0x03E8`); this is only a current setpoint and does not physically disable the wallbox. Reads and writes share a transaction lock so concurrent polling cannot consume a write acknowledgement. The physical outlet enable state is controlled separately through register 0x0005; EVCC current control and the physical outlet switch remain independent. External phase switching is described below.

Enable debug logging with this configuration:

    logger:
      default: warning
      logs:
        custom_components.abl: debug


## External phase switching

Configure an external HA switch and a binary-sensor feedback entity in the integration options. The two mappings can be inverted independently. The integration exposes a **Ladephasen** select with options `1` and `3`; its displayed value always comes from feedback, not from the last request.

A phase change is serialized: disable the ABL EVCC charging enable, wait 5 seconds, command the external switch, then wait up to **5 seconds** for the feedback sensor to confirm the requested phase. Re-enable ABL only after confirmation and only if it was enabled before the operation. On timeout, restore the external switch's original state and leave ABL disabled. No vehicle-unplug or zero-current check is required. After a Home Assistant restart, the select reports observed feedback; an interrupted operation is never automatically re-enabled.
