"""Tests for ABL integration setup lifecycle."""

import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from abl import _schedule_receiver_start, async_setup_entry


class FakeBus:
    """Minimal one-shot event bus for lifecycle tests."""

    def __init__(self) -> None:
        self.listeners: dict[str, object] = {}

    def async_listen_once(self, event: str, callback: object):
        self.listeners[event] = callback

        def unsubscribe() -> None:
            self.listeners.pop(event, None)

        return unsubscribe

    def fire(self, event: str) -> None:
        callback = self.listeners.pop(event)
        callback(None)  # type: ignore[operator]


class FakeConfigEntries:
    """Minimal config-entry manager for setup tests."""

    async def async_forward_entry_setups(self, _entry: object, _platforms: object):
        return None


class FakeHass:
    """Expose only the Home Assistant APIs used by lifecycle tests."""

    def __init__(self, *, is_running: bool) -> None:
        self.is_running = is_running
        self.bus = FakeBus()
        self.async_create_task = Mock()
        self.config_entries = FakeConfigEntries()
        self.data: dict[str, object] = {}


def test_receiver_start_is_deferred_until_homeassistant_started() -> None:
    hass = FakeHass(is_running=False)
    receiver = Mock()

    unsubscribe = _schedule_receiver_start(hass, receiver)

    receiver.start.assert_not_called()
    assert "homeassistant_started" in hass.bus.listeners

    hass.bus.fire("homeassistant_started")

    receiver.start.assert_called_once_with(hass.async_create_task)
    assert "homeassistant_started" not in hass.bus.listeners
    assert unsubscribe is not None


def test_receiver_starts_immediately_after_homeassistant_started() -> None:
    hass = FakeHass(is_running=True)
    receiver = Mock()

    unsubscribe = _schedule_receiver_start(hass, receiver)

    receiver.start.assert_called_once_with(hass.async_create_task)
    assert unsubscribe is None
    assert hass.bus.listeners == {}


def test_pending_receiver_start_can_be_cancelled_on_unload() -> None:
    hass = FakeHass(is_running=False)
    receiver = Mock()

    unsubscribe = _schedule_receiver_start(hass, receiver)

    assert unsubscribe is not None
    unsubscribe()

    assert hass.bus.listeners == {}
    receiver.start.assert_not_called()


@pytest.mark.asyncio
async def test_setup_registers_started_listener_before_storage_load() -> None:
    """The one-shot event must be registered before Store.async_load yields."""
    hass = FakeHass(is_running=False)
    entry = Mock()
    entry.entry_id = "test-entry"
    entry.data = {"device": "/dev/ttyUSB0", "baudrate": 38400}
    receiver = Mock()
    controller = Mock()
    controller.async_load = AsyncMock(
        side_effect=lambda: (
            hass.bus.fire("homeassistant_started")
            if "homeassistant_started" in hass.bus.listeners
            else pytest.fail("startup listener was not registered before storage load")
        )
    )
    controller.async_stop = AsyncMock()
    receiver.async_stop = AsyncMock()

    serial_module = importlib.import_module("abl.serial")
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

    receiver.start.assert_called_once_with(hass.async_create_task)
    assert "homeassistant_started" not in hass.bus.listeners
