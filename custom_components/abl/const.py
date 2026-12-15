"""Constants for the ABL eMH1 integration."""

from homeassistant.const import Platform

DOMAIN = "abl"
CONF_DEVICE = "device"
CONF_BAUDRATE = "baudrate"
CONF_DEVICE_ADDRESS = "device_address"
CONF_NAME = "name"
DEFAULT_BAUDRATE = 38400
BAUDRATES = (9600, 19200, 38400, 57600, 115200)
DEFAULT_DEVICE_ADDRESS = 1
DEFAULT_POLL_INTERVAL = 1.0
RESPONSE_TIMEOUT = 1.0
REGISTER_BLOCKS = ((0x000F, 5), (0x002E, 5), (0x0033, 3))
PLATFORMS = (
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SWITCH,
    Platform.SELECT,
)
