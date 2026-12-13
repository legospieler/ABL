"""Constants for the ABL eMH1 integration."""

from homeassistant.const import Platform

DOMAIN = "abl"
CONF_DEVICE = "device"
CONF_BAUDRATE = "baudrate"

DEFAULT_BAUDRATE = 9600
BAUDRATES = (9600, 19200, 38400, 57600, 115200)
PLATFORMS = (Platform.SENSOR,)
