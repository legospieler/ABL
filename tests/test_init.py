"""Tests for ABL integration setup lifecycle."""

import asyncio
import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from abl import _schedule_receiver_start, async_setup_entry


class FakeConfigEntries:
    """Minimal config-entry manager for setup tests."""

    async def async_forward_entry_setups(self, _entry: object, _platforms: object):
        return None


class FakeHass:
    """Expose only the Home Assistant APIs used by lifecycle tests."""

    def __init__(self, *, is_running: bool) -> None:
        self.is_running = is_running
        self.async_create_task = asyncio.create_task
        self.config_entries = FakeConfigEntries()
        self.data: dict[str, object] = {}


@pytest.mark.asyncio
async def test_receiver_start_waits_for_running_state_then_stops_watcher() -> None:
    hass = FakeHass(is_running=False)
    receiver = Mock()

    cancel_watcher = _schedule_receiver_start(hass, receiver, poll_interval=0.001)

    await asyncio.sleep(0.005)
    receiver.start.assert_not_called()

    hass.is_running = True
    await asyncio.sleep(0.01)

    fake_bus.start.assert_called_once_with(hass.async_create_task)
    cancel_watcher()
    await asyncio.sleep(0)
    receiver.start.assert_called_once()


def test_receiver_starts_immediately_when_ha_is_already_running() -> None:
    hass = FakeHass(is_running=True)
    receiver = Mock()

    cancel_watcher = _schedule_receiver_start(hass, receiver)

    receiver.start.assert_called_once_with(hass.async_create_task)
    cancel_watcher()


@pytest.mark.asyncio
async def test_pending_start_watcher_can_be_cancelled_on_unload() -> None:
    hass = FakeHass(is_running=False)
    receiver = Mock()

    cancel_watcher = _schedule_receiver_start(hass, receiver, poll_interval=0.001)
    cancel_watcher()
    await asyncio.sleep(0.005)

    receiver.start.assert_not_called()


@pytest.mark.asyncio
async def test_setup_starts_receiver_when_ha_becomes_running() -> None:
    """The startup watcher is scheduled before storage load yields."""
    hass = FakeHass(is_running=False)
    entry = Mock()
    entry.entry_id = "test-entry"
    entry.data = {"device": "/dev/ttyUSB0", "baudrate": 38400, "device_address": 1}
    receiver = Mock()
    controller = Mock()

    async def load_and_finish_startup() -> None:
        hass.is_running = True

    controller.async_load = AsyncMock(side_effect=load_and_finish_startup)
    controller.async_stop = AsyncMock()
    receiver.async_stop = AsyncMock()

    serial_module = importlib.import_module("abl.serial")
    bus_module = importlib.import_module("abl.bus")
    fake_bus = Mock()
    fake_evcc_module = ModuleType("abl.evcc")
    fake_evcc_module.AblEvccController = Mock(return_value=controller)
    fake_ha_const = ModuleType("homeassistant.const")
    fake_ha_const.Platform = SimpleNamespace(
        SENSOR="sensor", BINARY_SENSOR="binary_sensor", NUMBER="number", SWITCH="switch"
    )
    fake_homeassistant = ModuleType("homeassistant")
    fake_homeassistant.const = fake_ha_const
    with (
        patch.object(serial_module, "AblSerialReceiver", return_value=receiver),
        patch.object(bus_module, "AblSerialBus", return_value=fake_bus),
        patch.dict(
            sys.modules,
            {
                "abl.evcc": fake_evcc_module,
                "homeassistant": fake_homeassistant,
                "homeassistant.const": fake_ha_const,
            },
        ),
    ):
        assert await async_setup_entry(hass, entry)
        await asyncio.sleep(0.01)

    receiver.start.assert_called_once_with(hass.async_create_task)
