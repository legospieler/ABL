# ABL eMH1

Home Assistant custom integration for monitoring and current-setpoint control of the ABL eMH1.

## Requirements

Home Assistant 2026.5.0 or newer is required for the native serial port selector and `serialx` transport. Select the RS485 adapter during setup. The transport is asynchronous and the adapter is opened once for all configured wallboxes sharing that port.

## Communication

Add the integration once per wallbox, using the same serial device and baud rate and a distinct Modbus address (1–247). Each entry creates a separate Home Assistant device. Requests to configured addresses are serialized; an unresponsive wallbox does not permanently stop polling other addresses. The adapter closes when its last wallbox is removed.

The integration polls Modbus ASCII function 03 register blocks 0x000F–0x0013, 0x002E–0x0032 and 0x0033–0x0035. Defaults are 38400 baud, 8E1. Registers 0x0030–0x0032 provide phase currents in 0.1 A units; total charging power is estimated at 230 V per phase.

## EVCC controls

The integration exposes EVCC-Ladefreigabe (switch) and EVCC-Stromvorgabe (number). EVCC enable intent and requested current are retained across restarts. Disabling writes 0 A while retaining the requested current; enabling restores it. The physical outlet switch remains separate. A 0 A setpoint uses ABL raw value 1000 (0x03E8) and does not physically disable the wallbox.

## External phase switching

Configure an external HA switch and a binary-sensor feedback entity in the integration options. The two mappings can be inverted independently. The integration exposes a **Ladephasen** select with options `1` and `3`; its displayed value always comes from feedback, not from the last request.

A phase change is serialized: disable the ABL EVCC charging enable, wait 5 seconds, command the external switch, then wait up to **5 seconds** for the feedback sensor to confirm the requested phase. Re-enable ABL only after confirmation and only if it was enabled before the operation. On timeout, restore the external switch's original state and leave ABL disabled. No vehicle-unplug or zero-current check is required. After a Home Assistant restart, the select reports observed feedback; an interrupted operation is never automatically re-enabled.

## Debug logging

    logger:
      default: warning
      logs:
        custom_components.abl: debug
