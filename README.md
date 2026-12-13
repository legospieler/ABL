# ABL eMH1

Home Assistant custom integration for read-only monitoring of the ABL eMH1.

## Communication

The integration sends Modbus ASCII function 03 (Read Holding Registers) requests to the configured serial device and polls:

- 0x000F–0x0013 (5 registers) for the hardware current limit
- 0x002E–0x0032 (5 registers)
- 0x0033–0x0035 (3 registers)

The current serial defaults are 38400 baud, 8 data bits, even parity and 1 stop bit (8E1), with Modbus device address 1. These serial parameters must match the ABL protocol configuration.

Register 0x002E is exposed as the ABL wallbox status. Its low byte is mapped to the IEC A/B/C/D state using the configured ABL status codes. Register 0x002F exposes CP detection (bit 15), reduced duty-cycle (bit 14), EN2 (bit 13), EN1 (bit 12) and duty-cycle (bits 11–0, 0.1 % per unit).

The first value returned by the 0x000F read is decoded as the hardware maximum current using the ABL reference scale (round(raw / 244)). Responses are also checked against the ABL start-register echo in the first register, so a delayed response from another five-register block cannot overwrite the current-limit cache. The Hardware-Maximalstrom sensor is refreshed automatically after each valid response. Missing, zero or implausible values outside 1–32 A are reported as unavailable. The raw register remains available as a diagnostic sensor. This is read-only: the integration does not write or change the hardware limit.

Registers 0x0030–0x0035 are currently exposed as raw diagnostic values only. No engineering units or meanings are inferred for these registers until their definitions are verified against the protocol document.

### RS485 diagnostics

The serial-port-open state is not treated as proof of communication. The diagnostic sensor separately reports transmitted requests, received bytes, valid frames, invalid frames, non-ASCII noise, adapter echoes, response timeouts and the last raw RX chunk.

The previous 50 ms pre-request drain has been removed. It discarded every byte received during the quiet-window check before the Modbus parser could inspect it. All bytes received after a request are now passed to the parser; exact local request echoes are identified and ignored. ABL request frames start with a colon, but ABL response frames start with a greater-than sign (>); both end with CRLF and responses are checked using LRC. See the official [ABL Modbus ASCII interface specification](https://www.ablmobility.de/global/downloads/anleitungen/emh1/Schnittstellenbeschreibung_Modbus-ASCII.pdf).

## Safety and scope

The integration currently sends read requests only. It does not write wallbox settings, change the physical charging enable, or implement EVCC control or phase switching. Those features require separately verified protocol definitions and hardware tests.

Enable debug logging with this configuration:

    logger:
      default: warning
      logs:
        custom_components.abl: debug
