"""Tests for ABL integration setup lifecycle."""

import asyncio
from unittest.mock import Mock

import pytest

from abl import _schedule_receiver_start


class FakeHass:
    """Expose only the Home Assistant APIs used by lifecycle tests."""

    def __init__(self, *, is_running: bool) -> None:
        self.is_running = is_running
        self.async_create_task = asyncio.create_task


@pytest.mark.asyncio
async def test_bus_start_waits_for_running_state_then_stops_watcher() -> None:
    hass = FakeHass(is_running=False)
    bus = Mock()

    cancel_watcher = _schedule_receiver_start(hass, bus, poll_interval=0.001)

    await asyncio.sleep(0.005)
    bus.start.assert_not_called()

    hass.is_running = True
    await asyncio.sleep(0.01)

    bus.start.assert_called_once_with(hass.async_create_task)
    cancel_watcher()


def test_bus_starts_immediately_when_ha_is_already_running() -> None:
    hass = FakeHass(is_running=True)
    bus = Mock()

    cancel_watcher = _schedule_receiver_start(hass, bus)

    bus.start.assert_called_once_with(hass.async_create_task)
    cancel_watcher()


@pytest.mark.asyncio
async def test_pending_start_watcher_can_be_cancelled_on_unload() -> None:
    hass = FakeHass(is_running=False)
    bus = Mock()

    cancel_watcher = _schedule_receiver_start(hass, bus, poll_interval=0.001)
    cancel_watcher()
    await asyncio.sleep(0.005)

    bus.start.assert_not_called()
