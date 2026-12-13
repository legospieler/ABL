# ABL eMH1

Home Assistant custom integration foundation for the ABL eMH1 wallbox.

## Communication

The integration uses Modbus ASCII over RS485. The documented default serial settings are 38400 baud, 8 data bits, even parity and 1 stop bit (8E1), with Modbus device address 1.

Only Modbus function 03 (Read Holding Registers) is used. The integration polls:

- 0x002E–0x0032 (5 registers)
- 0x0033–0x0035 (3 registers)

Register 0x002E is exposed as the ABL wallbox status. Its low byte is mapped to the IEC A/B/C/D state using the documented ABL status codes. Register 0x002F exposes CP detection (bit 15), reduced duty-cycle (bit 14), EN2 (bit 13), EN1 (bit 12) and duty-cycle (bits 11–0, 0.1 % per unit).

Registers 0x0030–0x0035 are currently exposed as raw diagnostic values only. No engineering units or meanings are inferred for these registers until their definitions are verified against the protocol document.

A 50 ms quiet window is used only to discard stale serial input before a new request. It is not used to determine telegram boundaries; Modbus ASCII framing and LRC validation do that.

## Safety and scope

The integration currently sends read requests only. It does not write wallbox settings, change the physical charging enable, or implement EVCC control or phase switching. Those features require separately verified protocol definitions and hardware tests.

Enable debug logging with:

```yaml
logger:
  default: warning
  logs:
    custom_components.abl: debug
```
