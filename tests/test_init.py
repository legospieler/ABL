"""Tests for ABL integration setup lifecycle and shared bus ownership."""

import asyncio
import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from abl import _schedule_receiver_start, async_setup_entry, async_unload_entry


class FakeEventBus:
    """Minimal one-shot event bus for startup lifecycle tests."""

    def __init__(self) -> None:
        self.listeners = {}

    def async_listen_once(self, event_type, callback):
        callbacks = self.listeners.setdefault(event_type, [])
        callbacks.append(callback)

        def unsubscribe():
            # Match Home Assistant's listener remover: a second removal raises.
            callbacks.remove(callback)
            if not callbacks:
                self.listeners.pop(event_type, None)

        return unsubscribe

    async def async_fire(self, event_type):
        callbacks = tuple(self.listeners.pop(event_type, ()))
        for callback in callbacks:
            await callback(None)


class FakeConfigEntries:
    """Minimal config-entry manager for setup tests."""

    async def async_forward_entry_setups(self, _entry: object, _platforms: object):
        return None

    async def async_unload_platforms(self, _entry: object, _platforms: object):
        return True


class FakeHass:
    """Expose only the Home Assistant APIs used by lifecycle tests."""

    def __init__(self, *, is_running: bool) -> None:
        self.is_running = is_running
        self.async_create_task = asyncio.create_task
        self.config_entries = FakeConfigEntries()
        self.bus = FakeEventBus()
        self.data: dict[str, object] = {}


@pytest.mark.asyncio
async def test_bus_start_waits_for_homeassistant_started_event() -> None:
    hass = FakeHass(is_running=False)
    bus = Mock()

    cancel_listener = _schedule_receiver_start(hass, bus)

    bus.start.assert_not_called()
    assert len(hass.bus.listeners["homeassistant_started"]) == 1

    hass.is_running = True
    await hass.bus.async_fire("homeassistant_started")

    bus.start.assert_called_once_with(hass.async_create_task)
    cancel_listener()


def test_bus_starts_immediately_when_ha_is_already_running() -> None:
    hass = FakeHass(is_running=True)
    bus = Mock()

    cancel_listener = _schedule_receiver_start(hass, bus)

    bus.start.assert_called_once_with(hass.async_create_task)
    assert hass.bus.listeners == {}
    cancel_listener()


@pytest.mark.asyncio
async def test_pending_start_listener_can_be_cancelled_on_unload() -> None:
    hass = FakeHass(is_running=False)
    bus = Mock()

    cancel_listener = _schedule_receiver_start(hass, bus)
    cancel_listener()
    await hass.bus.async_fire("homeassistant_started")

    bus.start.assert_not_called()


@pytest.mark.asyncio
async def test_two_entries_share_one_bus_and_unload_independently(monkeypatch) -> None:
    """Two config entries on one adapter share exactly one bus lifecycle."""
    buses = []

    class FakeBus:
        def __init__(self, device, baudrate):
            self.device = device
            self.baudrate = baudrate
            self.items = {}
            self.start_calls = 0
            self.started = False
            self.stop_calls = 0
            buses.append(self)

        @property
        def receivers(self):
            return tuple(self.items.values())

        def add_receiver(self, key, receiver):
            self.items[key] = receiver

        def remove_receiver(self, key):
            self.items.pop(key)

        def start(self, _create_task):
            if not self.started:
                self.started = True
                self.start_calls += 1

        async def async_stop(self):
            self.stop_calls += 1

    class FakeReceiver:
        def __init__(self, device, baudrate, *, device_address):
            self.device = device
            self.baudrate = baudrate
            self.device_address = device_address

    class FakeController:
        def __init__(self, _hass, _entry_id, _receiver):
            self.async_load = AsyncMock()
            self.async_stop = AsyncMock()

    bus_module = importlib.import_module("abl.bus")
    serial_module = importlib.import_module("abl.serial")
    monkeypatch.setattr(bus_module, "AblSerialBus", FakeBus)
    monkeypatch.setattr(serial_module, "AblSerialReceiver", FakeReceiver)

    evcc_module = ModuleType("abl.evcc")
    evcc_module.AblEvccController = FakeController
    ha_const = ModuleType("homeassistant.const")
    ha_const.Platform = SimpleNamespace(
        SENSOR="sensor",
        BINARY_SENSOR="binary_sensor",
        NUMBER="number",
        SWITCH="switch",
        SELECT="select",
    )
    homeassistant = ModuleType("homeassistant")
    homeassistant.const = ha_const
    monkeypatch.setitem(sys.modules, "abl.evcc", evcc_module)
    monkeypatch.setitem(sys.modules, "homeassistant", homeassistant)
    monkeypatch.setitem(sys.modules, "homeassistant.const", ha_const)

    # Both entries are configured before HA fires its started event.
    hass = FakeHass(is_running=False)
    entries = [
        SimpleNamespace(
            entry_id="box-one",
            title="Garage",
            data={
                "device": "/dev/ttyUSB0",
                "baudrate": 38400,
                "device_address": 1,
            },
        ),
        SimpleNamespace(
            entry_id="box-two",
            title="Carport",
            data={
                "device": "/dev/ttyUSB0",
                "baudrate": 38400,
                "device_address": 2,
            },
        ),
    ]

    assert await async_setup_entry(hass, entries[0])
    assert await async_setup_entry(hass, entries[1])

    assert len(buses) == 1
    bus = buses[0]
    assert set(bus.items) == {"box-one", "box-two"}
    assert bus.start_calls == 0
    assert len(hass.bus.listeners["homeassistant_started"]) == 2

    # Unloading one entry must remove only its pending startup listener.
    assert await async_unload_entry(hass, entries[0])
    assert set(bus.items) == {"box-two"}
    assert bus.stop_calls == 0
    assert "box-two" in hass.data["abl"]
    assert len(hass.bus.listeners["homeassistant_started"]) == 1

    # The remaining entry starts the shared bus when HA announces startup.
    hass.is_running = True
    await hass.bus.async_fire("homeassistant_started")
    assert bus.start_calls == 1

    assert await async_unload_entry(hass, entries[1])
    assert bus.items == {}
    assert bus.stop_calls == 1
    assert "abl" not in hass.data


@pytest.mark.asyncio
async def test_setup_failure_cancels_pending_start_listener(monkeypatch) -> None:
    """A failed config-entry setup must not leave a startup callback behind."""

    class FakeBus:
        def __init__(self, _device, _baudrate):
            self.receivers = {}
            self.stop_calls = 0

        def add_receiver(self, key, receiver):
            self.receivers[key] = receiver

        def remove_receiver(self, key):
            self.receivers.pop(key, None)

        def start(self, _create_task):
            raise AssertionError("Bus must not start before HA is running")

        async def async_stop(self):
            self.stop_calls += 1

    class FakeReceiver:
        def __init__(self, *_args, **_kwargs):
            pass

    class FailingController:
        def __init__(self, *_args):
            self.async_load = AsyncMock(side_effect=RuntimeError("restore failed"))
            self.async_stop = AsyncMock()

    bus_module = importlib.import_module("abl.bus")
    serial_module = importlib.import_module("abl.serial")
    monkeypatch.setattr(bus_module, "AblSerialBus", FakeBus)
    monkeypatch.setattr(serial_module, "AblSerialReceiver", FakeReceiver)

    evcc_module = ModuleType("abl.evcc")
    evcc_module.AblEvccController = FailingController
    ha_const = ModuleType("homeassistant.const")
    ha_const.Platform = SimpleNamespace(
        SENSOR="sensor",
        BINARY_SENSOR="binary_sensor",
        NUMBER="number",
        SWITCH="switch",
        SELECT="select",
    )
    homeassistant = ModuleType("homeassistant")
    homeassistant.const = ha_const
    monkeypatch.setitem(sys.modules, "abl.evcc", evcc_module)
    monkeypatch.setitem(sys.modules, "homeassistant", homeassistant)
    monkeypatch.setitem(sys.modules, "homeassistant.const", ha_const)

    hass = FakeHass(is_running=False)
    entry = SimpleNamespace(
        entry_id="failed-box",
        title="Garage",
        data={"device": "/dev/ttyUSB0", "baudrate": 38400, "device_address": 1},
    )

    with pytest.raises(RuntimeError, match="restore failed"):
        await async_setup_entry(hass, entry)

    assert hass.bus.listeners == {}
    assert "abl" not in hass.data


@pytest.mark.asyncio
async def test_existing_config_entry_keeps_legacy_serial_device_path(
    monkeypatch,
) -> None:
    """An existing entry's stored by-id path is passed unchanged to serialx bus."""
    legacy_device = "/dev/serial/by-id/usb-ABL_RS485-if00-port0"

    class CapturingBus:
        def __init__(self, device, baudrate):
            self.device = device
            self.baudrate = baudrate
            self.receivers = {}

        def add_receiver(self, key, receiver):
            self.receivers[key] = receiver

        def start(self, _create_task):
            return

        async def async_stop(self):
            return

        def remove_receiver(self, receiver_id):
            self.receivers.pop(receiver_id, None)

    class CapturingReceiver:
        def __init__(self, device, baudrate, *, device_address):
            self.device = device
            self.baudrate = baudrate
            self.device_address = device_address

    class FakeController:
        def __init__(self, _hass, _entry_id, _receiver):
            self.async_load = AsyncMock()
            self.async_stop = AsyncMock()

    bus_module = importlib.import_module("abl.bus")
    serial_module = importlib.import_module("abl.serial")
    monkeypatch.setattr(bus_module, "AblSerialBus", CapturingBus)
    monkeypatch.setattr(serial_module, "AblSerialReceiver", CapturingReceiver)

    evcc_module = ModuleType("abl.evcc")
    evcc_module.AblEvccController = FakeController
    ha_const = ModuleType("homeassistant.const")
    ha_const.Platform = SimpleNamespace(
        SENSOR="sensor",
        BINARY_SENSOR="binary_sensor",
        NUMBER="number",
        SWITCH="switch",
        SELECT="select",
    )
    homeassistant = ModuleType("homeassistant")
    homeassistant.const = ha_const
    monkeypatch.setitem(sys.modules, "abl.evcc", evcc_module)
    monkeypatch.setitem(sys.modules, "homeassistant", homeassistant)
    monkeypatch.setitem(sys.modules, "homeassistant.const", ha_const)

    hass = FakeHass(is_running=True)
    entry = SimpleNamespace(
        entry_id="legacy-box",
        title="Garage",
        data={
            "device": legacy_device,
            "baudrate": 38400,
            "device_address": 7,
        },
    )

    assert await async_setup_entry(hass, entry)

    runtime = hass.data["abl"]["entries"]["legacy-box"]
    assert runtime["bus"].device == legacy_device
    assert runtime["receiver"].device == legacy_device
    assert runtime["receiver"].device_address == 7

    assert await async_unload_entry(hass, entry)


def test_config_flow_uses_home_assistant_entrypoint_name() -> None:
    """Home Assistant requires the integration flow class to be named ConfigFlow."""
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).parents[1] / "custom_components" / "abl" / "config_flow.py"
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"))
    flow_classes = [
        node
        for node in module.body
        if isinstance(node, ast.ClassDef)
        and any(
            isinstance(base, ast.Attribute)
            and base.attr == "ConfigFlow"
            and isinstance(base.value, ast.Name)
            and base.value.id == "config_entries"
            for base in node.bases
        )
    ]

    assert [node.name for node in flow_classes] == ["ConfigFlow"]


def test_options_flow_initializes_read_only_config_entry_via_base_class() -> None:
    """OptionsFlow must pass its entry to the HA base-class constructor."""
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).parents[1] / "custom_components" / "abl" / "config_flow.py"
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"))
    options_flow = next(
        node
        for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "AblOptionsFlow"
    )
    constructor = next(
        node
        for node in options_flow.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )

    base_initialization = [
        node
        for node in ast.walk(constructor)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "__init__"
        and isinstance(node.func.value, ast.Call)
        and isinstance(node.func.value.func, ast.Name)
        and node.func.value.func.id == "super"
    ]
    config_entry_assignments = [
        node
        for node in ast.walk(constructor)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
            and target.attr == "config_entry"
            for target in node.targets
        )
    ]

    assert len(base_initialization) == 1
    assert len(base_initialization[0].args) == 1
    assert isinstance(base_initialization[0].args[0], ast.Name)
    assert base_initialization[0].args[0].id == "config_entry"
    assert not config_entry_assignments
