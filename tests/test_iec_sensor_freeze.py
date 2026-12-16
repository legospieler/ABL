"""Direct regression tests for the IEC sensor freeze during phase switching."""

import importlib
import sys
from enum import Enum
from types import ModuleType, SimpleNamespace


def _install_home_assistant_sensor_stubs():
    """Provide the small Home Assistant surface needed to import sensor.py."""
    ha = sys.modules.setdefault("homeassistant", ModuleType("homeassistant"))
    if not hasattr(ha, "__path__"):
        ha.__path__ = []

    core = sys.modules.setdefault(
        "homeassistant.core", ModuleType("homeassistant.core")
    )
    core.Event = object
    core.HomeAssistant = object
    core.callback = lambda function: function
    ha.core = core

    components = sys.modules.setdefault(
        "homeassistant.components", ModuleType("homeassistant.components")
    )
    components.__path__ = []
    sensor_module = ModuleType("homeassistant.components.sensor")

    class SensorEntity:
        def __init__(self):
            self.write_count = 0

        def async_write_ha_state(self):
            self.write_count = getattr(self, "write_count", 0) + 1

    class SensorDeviceClass:
        CURRENT = "current"
        POWER = "power"

    class SensorStateClass:
        MEASUREMENT = "measurement"

    sensor_module.SensorEntity = SensorEntity
    sensor_module.SensorDeviceClass = SensorDeviceClass
    sensor_module.SensorStateClass = SensorStateClass
    sys.modules["homeassistant.components.sensor"] = sensor_module
    components.sensor = sensor_module

    config_entries = ModuleType("homeassistant.config_entries")
    config_entries.ConfigEntry = object
    sys.modules["homeassistant.config_entries"] = config_entries
    ha.config_entries = config_entries

    const = ModuleType("homeassistant.const")
    const.Platform = Enum("Platform", "SENSOR BINARY_SENSOR NUMBER SWITCH SELECT")
    const.UnitOfElectricCurrent = SimpleNamespace(AMPERE="A")
    const.UnitOfPower = SimpleNamespace(KILO_WATT="kW")
    sys.modules["homeassistant.const"] = const
    ha.const = const

    helpers = sys.modules.setdefault(
        "homeassistant.helpers", ModuleType("homeassistant.helpers")
    )
    helpers.__path__ = []
    event = ModuleType("homeassistant.helpers.event")
    event.async_track_state_change_event = lambda *_args: lambda: None
    sys.modules["homeassistant.helpers.event"] = event
    helpers.event = event

    exceptions = ModuleType("homeassistant.exceptions")
    exceptions.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    sys.modules["homeassistant.exceptions"] = exceptions
    ha.exceptions = exceptions
    entity = ModuleType("homeassistant.helpers.entity")

    class DeviceInfo(dict):
        pass

    class EntityCategory(Enum):
        DIAGNOSTIC = "diagnostic"

    entity.DeviceInfo = DeviceInfo
    entity.EntityCategory = EntityCategory
    sys.modules["homeassistant.helpers.entity"] = entity
    helpers.entity = entity

    entity_platform = ModuleType("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = object
    sys.modules["homeassistant.helpers.entity_platform"] = entity_platform
    helpers.entity_platform = entity_platform


_install_home_assistant_sensor_stubs()
sensor = importlib.import_module("abl.sensor")


class FakeReceiver:
    def __init__(self, status_register):
        self.registers = {0x002E: status_register}
        self.listeners = []

    def add_listener(self, listener):
        self.listeners.append(listener)

    def update_status(self, status_register):
        self.registers[0x002E] = status_register
        for listener in self.listeners:
            listener()


class FakePhaseSwitch:
    def __init__(self):
        self.is_switching = False
        self.listeners = []

    def add_listener(self, listener):
        self.listeners.append(listener)

    def set_switching(self, switching):
        self.is_switching = switching
        for listener in self.listeners:
            listener()


def make_iec_sensor(status_register=0x2EC2):
    receiver = FakeReceiver(status_register)
    phase_switch = FakePhaseSwitch()
    entry = SimpleNamespace(entry_id="test-wallbox", title="Test wallbox")
    entity = sensor.AblIecStateSensor(entry, receiver, phase_switch)
    return entity, receiver, phase_switch


def test_iec_sensor_freezes_last_value_and_resumes_live_updates():
    """Only native IEC state is frozen; latest register value appears on release."""
    iec, receiver, phase_switch = make_iec_sensor(0x2EC2)
    wallbox = sensor.AblWallboxStateSensor(
        SimpleNamespace(entry_id="test-wallbox", title="Test wallbox"), receiver
    )

    assert iec.native_value == "C"
    phase_switch.set_switching(True)
    assert iec.native_value == "C"

    # Polling continues during the switch. The IEC state remains frozen, while
    # another sensor backed by the same live register immediately changes.
    receiver.update_status(0x2EA1)
    assert iec.native_value == "C"
    assert wallbox.native_value == "A1"
    assert iec.extra_state_attributes["ABL_Statuscode"] == "0xA1"

    phase_switch.set_switching(False)
    assert iec.native_value == "A"
    assert iec._frozen is False
    assert iec._frozen_value is None
    assert iec.write_count >= 3


def test_iec_sensor_freezes_unavailable_value_without_leaking_intermediate_state():
    """A missing initial IEC value stays unavailable until switching is over."""
    iec, receiver, phase_switch = make_iec_sensor(None)
    assert iec.native_value is None

    phase_switch.set_switching(True)
    receiver.update_status(0x2EC2)
    assert iec.native_value is None

    phase_switch.set_switching(False)
    assert iec.native_value == "C"


def test_iec_sensor_without_phase_manager_remains_fully_live():
    """Entries without external phase switching retain their original behavior."""
    receiver = FakeReceiver(0x2EC2)
    entry = SimpleNamespace(entry_id="legacy-wallbox", title="Legacy wallbox")
    iec = sensor.AblIecStateSensor(entry, receiver)

    assert iec.native_value == "C"
    receiver.update_status(0x2EA1)
    assert iec.native_value == "A"



def test_current_and_total_power_sensors_use_zero_for_unknown_values():
    """Unknown measurement registers are represented as 0 A and 0 kW."""
    receiver = FakeReceiver(0x2EC2)
    entry = SimpleNamespace(entry_id="test-wallbox", title="Test wallbox")

    hardware_max = sensor.AblHardwareMaxCurrentSensor(entry, receiver)
    phase_currents = [
        sensor.AblPhaseCurrentSensor(entry, receiver, phase)
        for phase in (1, 2, 3)
    ]
    total_power = sensor.AblTotalChargingPowerSensor(entry, receiver)

    assert hardware_max.native_value == 0
    assert [current.native_value for current in phase_currents] == [0.0, 0.0, 0.0]
    assert total_power.native_value == 0.0

    receiver.registers.update(
        {
            0x000F: 0x0F3F,
            0x0030: 6,
            0x0031: 7,
            0x0032: 8,
        }
    )

    assert hardware_max.native_value == 16
    assert [current.native_value for current in phase_currents] == [0.6, 0.7, 0.8]
    assert total_power.native_value == 0.483
