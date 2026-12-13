"""Shared EVCC entity helpers."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity import DeviceInfo

from .const import DOMAIN


def evcc_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return the shared ABL device information."""
    return DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="ABL eMH1", manufacturer="ABL", model="eMH1")  # noqa: E501
