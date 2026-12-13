"""Tests for ABL integration setup lifecycle."""

from unittest.mock import Mock

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED

from abl import _schedule_receiver_start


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


class FakeHass:
    """Expose only the Home Assistant APIs used by the start scheduler."""

    def __init__(self, *, is_running: bool) -> None:
        self.is_running = is_running
        self.bus = FakeBus()
        self.async_create_task = Mock()


def test_receiver_start_is_deferred_until_homeassistant_started() -> None:
    hass = FakeHass(is_running=False)
    receiver = Mock()

    unsubscribe = _schedule_receiver_start(hass, receiver)

    receiver.start.assert_not_called()
    assert EVENT_HOMEASSISTANT_STARTED in hass.bus.listeners

    hass.bus.fire(EVENT_HOMEASSISTANT_STARTED)

    receiver.start.assert_called_once_with(hass.async_create_task)
    assert EVENT_HOMEASSISTANT_STARTED not in hass.bus.listeners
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
