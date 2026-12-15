"""Tests for ABL external phase-switch mappings and sequencing."""

# isort: skip_file

import asyncio
import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest


if "homeassistant.core" not in sys.modules:
    homeassistant = ModuleType("homeassistant")
    homeassistant.__path__ = []
    core = ModuleType("homeassistant.core")
    core.Event = object
    core.HomeAssistant = object
    core.callback = lambda function: function
    exceptions = ModuleType("homeassistant.exceptions")
    exceptions.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    helpers = ModuleType("homeassistant.helpers")
    helpers.__path__ = []
    event = ModuleType("homeassistant.helpers.event")
    event.async_track_state_change_event = lambda *_args: lambda: None
    homeassistant.core = core
    homeassistant.exceptions = exceptions
    homeassistant.helpers = helpers
    sys.modules.update(
        {
            "homeassistant": homeassistant,
            "homeassistant.core": core,
            "homeassistant.exceptions": exceptions,
            "homeassistant.helpers": helpers,
            "homeassistant.helpers.event": event,
        }
    )

phase_switch = importlib.import_module("abl.phase_switch")
AblPhaseSwitchManager = phase_switch.AblPhaseSwitchManager
phase_from_state = phase_switch.phase_from_state
state_for_phase = phase_switch.state_for_phase


@pytest.mark.parametrize(
    ("state", "invert", "expected"),
    [
        ("on", False, "3"),
        ("off", False, "1"),
        ("on", True, "1"),
        ("off", True, "3"),
        ("unknown", False, None),
        ("unavailable", True, None),
    ],
)
def test_feedback_mapping(state, invert, expected):
    assert phase_from_state(state, invert) == expected


@pytest.mark.parametrize(
    ("phase", "invert", "expected"),
    [
        ("3", False, "on"),
        ("1", False, "off"),
        ("3", True, "off"),
        ("1", True, "on"),
    ],
)
def test_switch_mapping(phase, invert, expected):
    assert state_for_phase(phase, invert) == expected


@pytest.mark.asyncio
async def test_phase_change_waits_five_seconds_and_confirms_before_enable(
    monkeypatch,
):
    state = {"relay": "off", "feedback": "off"}
    calls = []

    class States:
        def get(self, entity_id):
            return SimpleNamespace(state=state[entity_id.split(".")[1]])

    manager_ref = {}

    class Services:
        async def async_call(self, domain, service, data, blocking):
            calls.append((domain, service, data["entity_id"]))
            if data["entity_id"] == "switch.relay":
                state["relay"] = "on" if service == "turn_on" else "off"
                state["feedback"] = state["relay"]
                manager_ref["manager"]._feedback_changed(
                    SimpleNamespace(
                        data={"new_state": SimpleNamespace(state=state["feedback"])}
                    )
                )

    class Hass:
        states = States()
        services = Services()
        loop = asyncio.get_running_loop()

    controller = SimpleNamespace(
        enabled=True,
        async_set_enabled=AsyncMock(),
    )
    monkeypatch.setattr(
        "abl.phase_switch.async_track_state_change_event",
        lambda *_: lambda: None,
    )

    async def fake_sleep(seconds):
        calls.append(("sleep", seconds, ""))

    monkeypatch.setattr("abl.phase_switch.asyncio.sleep", fake_sleep)
    manager = AblPhaseSwitchManager(
        Hass(),
        controller,
        "switch.relay",
        "binary_sensor.feedback",
        False,
        False,
    )
    manager_ref["manager"] = manager

    await manager.async_set_phase("3")

    assert calls == [
        ("sleep", 5, ""),
        ("switch", "turn_on", "switch.relay"),
    ]
    assert controller.async_set_enabled.await_args_list == [call(False), call(True)]
    assert manager.current_phase == "3"


@pytest.mark.asyncio
async def test_timeout_restores_relay_and_keeps_abl_disabled(monkeypatch):
    state = {"relay": "off", "feedback": "off"}
    calls = []

    class States:
        def get(self, entity_id):
            return SimpleNamespace(state=state[entity_id.split(".")[1]])

    class Services:
        async def async_call(self, domain, service, data, blocking):
            calls.append((domain, service, data["entity_id"]))

    class Hass:
        states = States()
        services = Services()
        loop = asyncio.get_running_loop()

    controller = SimpleNamespace(
        enabled=True,
        async_set_enabled=AsyncMock(),
    )
    monkeypatch.setattr(
        "abl.phase_switch.async_track_state_change_event",
        lambda *_: lambda: None,
    )

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("abl.phase_switch.asyncio.sleep", no_wait)
    manager = AblPhaseSwitchManager(
        Hass(),
        controller,
        "switch.relay",
        "binary_sensor.feedback",
        False,
        False,
    )
    select_updates = []
    manager.add_listener(lambda: select_updates.append(manager.current_phase))
    monkeypatch.setattr(
        "abl.phase_switch.asyncio.wait_for",
        AsyncMock(side_effect=TimeoutError),
    )

    from homeassistant.exceptions import HomeAssistantError

    with pytest.raises(HomeAssistantError, match="No phase feedback"):
        await manager.async_set_phase("3")

    assert calls == [
        ("switch", "turn_on", "switch.relay"),
        ("switch", "turn_off", "switch.relay"),
    ]
    controller.async_set_enabled.assert_awaited_once_with(False)
    # The select is refreshed after rollback and continues to show feedback,
    # which remains at the original single-phase state.
    assert select_updates == ["1"]
    assert manager.current_phase == "1"
