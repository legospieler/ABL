# Changelog

## 0.1.0-dev3

- Replace 50 ms idle-gap grouping with an incremental Modbus ASCII frame parser.
- Detect start marker, CRLF terminator, ASCII-hex payload and validate LRC.
- Handle fragmented and concatenated serial reads; reject invalid frames.
- Expose valid and invalid frame counters and the last valid frame.
- Keep serial communication read-only.

## 0.1.0-dev2

- Add read-only RS485 serial reception using Home Assistant's serialx runtime.
- Reconnect automatically after serial connection failures.
- Log received raw data blocks in hexadecimal at debug level.
- Expose connection state, received byte/block counters, last receive time,
  last raw block, and last connection error as diagnostic entity attributes.
- Add automated tests for receive block grouping and raw receive logging.
- No ABL protocol decoding, Modbus register access, or serial writes are implemented.

## 0.1.0-dev1

- Initial Home Assistant integration foundation.
