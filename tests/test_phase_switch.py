"""Tests for ABL external phase-switch mappings, sequencing, and lifecycle."""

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

    async def refresh_status():
        value = next(status_values)
        calls.append(("status", value, ""))
        return value

    status_values = iter((True, False))
    receiver = SimpleNamespace(
        registers={0x002E: 0x2EA1},
        async_set_outlet_enabled=AsyncMock(return_value=True),
        async_refresh_outlet_state=AsyncMock(side_effect=refresh_status),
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
        receiver,
        "switch.relay",
        "binary_sensor.feedback",
        False,
        False,
    )
    manager_ref["manager"] = manager

    await manager.async_set_phase("3")

    assert calls == [
        ("status", True, ""),
        ("sleep", 0.2, ""),
        ("status", False, ""),
        ("sleep", 5, ""),
        ("switch", "turn_on", "switch.relay"),
    ]
    assert receiver.async_set_outlet_enabled.await_args_list == [
        call(False),
        call(True),
    ]
    assert manager.current_phase == "3"


@pytest.mark.asyncio
async def test_timeout_restores_relay_and_reenables_originally_enabled_abl(monkeypatch):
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

    receiver = SimpleNamespace(
        registers={0x002E: 0x2EA1},
        async_set_outlet_enabled=AsyncMock(return_value=True),
        async_refresh_outlet_state=AsyncMock(return_value=False),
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
        receiver,
        "switch.relay",
        "binary_sensor.feedback",
        False,
        False,
    )
    select_updates = []
    manager.add_listener(lambda: select_updates.append(manager.current_phase))

    async def outlet_already_confirmed():
        return None

    monkeypatch.setattr(manager, "_wait_for_outlet_disabled", outlet_already_confirmed)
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
    assert receiver.async_set_outlet_enabled.await_args_list == [
        call(False),
        call(True),
    ]
    assert select_updates
    assert all(value == "1" for value in select_updates)
    assert manager.current_phase == "1"


@pytest.mark.asyncio
async def test_no_phase_switch_without_fresh_e0_confirmation(monkeypatch):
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

    receiver = SimpleNamespace(
        registers={0x002E: 0x2EA1},
        async_set_outlet_enabled=AsyncMock(return_value=True),
        async_refresh_outlet_state=AsyncMock(return_value=True),
    )
    monkeypatch.setattr(
        "abl.phase_switch.async_track_state_change_event",
        lambda *_: lambda: None,
    )

    async def status_never_reaches_e0(awaitable, timeout):
        await awaitable
        raise TimeoutError

    monkeypatch.setattr(
        "abl.phase_switch.asyncio.wait_for",
        status_never_reaches_e0,
    )
    manager = AblPhaseSwitchManager(
        Hass(),
        receiver,
        "switch.relay",
        "binary_sensor.feedback",
        False,
        False,
    )

    from homeassistant.exceptions import HomeAssistantError

    with pytest.raises(HomeAssistantError, match="state E0"):
        await manager.async_set_phase("3")

    receiver.async_refresh_outlet_state.assert_awaited_once()
    assert calls == []
    assert receiver.async_set_outlet_enabled.await_args_list == [
        call(False),
        call(True),
    ]


@pytest.mark.asyncio
async def test_phase_change_keeps_originally_disabled_abl_outlet_off(monkeypatch):
    state = {"relay": "off", "feedback": "off"}

    class States:
        def get(self, entity_id):
            return SimpleNamespace(state=state[entity_id.split(".")[1]])

    manager_ref = {}

    class Services:
        async def async_call(self, domain, service, data, blocking):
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

    receiver = SimpleNamespace(
        registers={0x002E: 0x2EE0},
        async_set_outlet_enabled=AsyncMock(return_value=True),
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
        receiver,
        "switch.relay",
        "binary_sensor.feedback",
        False,
        False,
    )
    manager_ref["manager"] = manager

    await manager.async_set_phase("3")

    receiver.async_set_outlet_enabled.assert_not_awaited()
    assert manager.current_phase == "3"


def test_each_wallbox_has_an_independent_phase_manager(monkeypatch):
    """Each config entry's manager reads only its own feedback entity."""
    states = {
        "binary_sensor.garage_phase": "off",
        "binary_sensor.carport_phase": "on",
    }

    class States:
        def get(self, entity_id):
            value = states.get(entity_id)
            return SimpleNamespace(state=value) if value is not None else None

    class Hass:
        states = States()
        loop = None

    monkeypatch.setattr(
        "abl.phase_switch.async_track_state_change_event",
        lambda *_args: lambda: None,
    )
    garage = AblPhaseSwitchManager(
        Hass(),
        SimpleNamespace(registers={0x002E: 0x2EA1}),
        "switch.garage_phase",
        "binary_sensor.garage_phase",
        False,
        False,
    )
    carport = AblPhaseSwitchManager(
        Hass(),
        SimpleNamespace(registers={0x002E: 0x2EA1}),
        "switch.carport_phase",
        "binary_sensor.carport_phase",
        False,
        False,
    )

    assert garage is not carport
    assert garage.current_phase == "1"
    assert carport.current_phase == "3"

    states["binary_sensor.garage_phase"] = "on"
    assert garage.current_phase == "3"
    assert carport.current_phase == "3"


def test_phase_select_is_created_and_identified_per_config_entry():
    """The select platform binds its manager and unique ID to one wallbox entry."""
    from pathlib import Path

    source_path = Path(__file__).parents[1] / "custom_components" / "abl" / "select.py"
    source = source_path.read_text(encoding="utf-8")

    assert "hass.data[DOMAIN][entry.entry_id]" in source
    assert 'f"{entry.entry_id}_phase_count"' in source


@pytest.mark.asyncio
async def test_switching_state_is_announced_and_cleared_after_phase_change(monkeypatch):
    state = {"relay": "off", "feedback": "off"}
    switching_states = []

    class States:
        def get(self, entity_id):
            return SimpleNamespace(state=state[entity_id.split(".")[1]])

    manager_ref = {}

    class Services:
        async def async_call(self, domain, service, data, blocking):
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

    receiver = SimpleNamespace(
        registers={0x002E: 0x2EA1},
        async_set_outlet_enabled=AsyncMock(return_value=True),
        async_refresh_outlet_state=AsyncMock(return_value=False),
    )
    monkeypatch.setattr(
        "abl.phase_switch.async_track_state_change_event",
        lambda *_: lambda: None,
    )

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("abl.phase_switch.asyncio.sleep", no_wait)
    manager = AblPhaseSwitchManager(
        Hass(), receiver, "switch.relay", "binary_sensor.feedback", False, False
    )

    async def skip_outlet_wait():
        return None

    monkeypatch.setattr(manager, "_wait_for_outlet_disabled", skip_outlet_wait)
    manager_ref["manager"] = manager
    manager.add_listener(lambda: switching_states.append(manager.is_switching))

    await manager.async_set_phase("3")

    assert switching_states[0] is True
    assert switching_states[-1] is False
    assert manager.is_switching is False
