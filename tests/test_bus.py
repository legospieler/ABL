"""Tests for shared ABL RS485 bus ownership and multi-address polling."""

import asyncio

import pytest

from abl.bus import AblSerialBus
from abl.serial import AblSerialReceiver


class FakeReader:
    """Reader placeholder; register reads are replaced in these bus tests."""


class FakeWriter:
    """Track closing of the single shared serial writer."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return


@pytest.mark.asyncio
async def test_bus_opens_one_connection_and_polls_each_modbus_address() -> None:
    """All wallboxes share one adapter while retaining separate Modbus IDs."""
    calls: list[tuple[int, int]] = []
    opened: list[tuple[str, int]] = []
    writer = FakeWriter()

    async def connection_factory(**kwargs):
        opened.append((kwargs["url"], kwargs["baudrate"]))
        return FakeReader(), writer

    bus = AblSerialBus(
        "/dev/ttyUSB0",
        38400,
        connection_factory=connection_factory,
        reconnect_delay=0.01,
        poll_interval=0.01,
    )
    first = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=1)
    second = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=2)
    bus.add_receiver("first", first)
    bus.add_receiver("second", second)

    async def record_read(_reader, _writer, start, _count, address):
        calls.append((address, start))

    for receiver in (first, second):

        async def wrapped(
            reader,
            serial_writer,
            start,
            count,
            *,
            _receiver=receiver,
        ):
            await record_read(
                reader,
                serial_writer,
                start,
                count,
                _receiver.device_address,
            )
            return True

        receiver._read_register_block = wrapped

    task = asyncio.create_task(bus.async_run())
    try:
        for _ in range(100):
            if len(calls) >= 6:
                break
            await asyncio.sleep(0.001)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert opened == [("/dev/ttyUSB0", 38400)]
    assert set(calls) == {
        (1, 0x000F),
        (1, 0x002E),
        (1, 0x0033),
        (2, 0x000F),
        (2, 0x002E),
        (2, 0x0033),
    }
    assert writer.closed


def test_wallboxes_share_one_transaction_lock() -> None:
    bus = AblSerialBus("/dev/ttyUSB0", 38400)
    first = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=1)
    second = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=2)

    bus.add_receiver("one", first)
    bus.add_receiver("two", second)

    assert first._io_lock is second._io_lock
    assert first._io_lock is bus._io_lock


def test_duplicate_registration_and_modbus_addresses_are_rejected() -> None:
    bus = AblSerialBus("/dev/ttyUSB0", 38400)
    first = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=1)
    bus.add_receiver("one", first)

    duplicate_key = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=2)
    with pytest.raises(ValueError, match="Duplicate wallbox"):
        bus.add_receiver("one", duplicate_key)

    duplicate_address = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=1)
    with pytest.raises(ValueError, match="already in use"):
        bus.add_receiver("two", duplicate_address)


def test_receiver_added_after_connect_inherits_shared_stream() -> None:
    bus = AblSerialBus("/dev/ttyUSB0", 38400)
    reader = FakeReader()
    writer = FakeWriter()
    bus._reader = reader
    bus._writer = writer

    receiver = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=3)
    bus.add_receiver("late", receiver)

    assert receiver._reader is reader
    assert receiver._writer is writer
    assert receiver.status == "connected"
    assert receiver._io_lock is bus._io_lock


@pytest.mark.asyncio
async def test_unresponsive_wallbox_does_not_skip_other_addresses() -> None:
    """A missing response ends that slave's cycle but polling continues."""
    polled: list[int] = []
    writer = FakeWriter()

    async def connection_factory(**_kwargs):
        return FakeReader(), writer

    bus = AblSerialBus(
        "/dev/ttyUSB0",
        38400,
        connection_factory=connection_factory,
        reconnect_delay=0.01,
        poll_interval=0.01,
    )
    offline = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=1)
    online = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=2)
    bus.add_receiver("offline", offline)
    bus.add_receiver("online", online)

    async def no_response(_reader, _writer, _start, _count):
        polled.append(1)
        return False

    async def successful_response(_reader, _writer, _start, _count):
        polled.append(2)
        return True

    offline._read_register_block = no_response
    online._read_register_block = successful_response

    task = asyncio.create_task(bus.async_run())
    try:
        for _ in range(100):
            if 2 in polled:
                break
            await asyncio.sleep(0.001)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert polled[:7] == [1, 1, 1, 1, 1, 1, 2]
    assert offline.status == "error"
    assert online.status == "connected"


@pytest.mark.asyncio
async def test_serialx_opens_existing_by_id_device_path() -> None:
    """Legacy Linux by-id paths are forwarded unchanged to serialx."""
    legacy_device = "/dev/serial/by-id/usb-ABL_RS485-if00-port0"
    opened = asyncio.Event()
    connection_args: list[dict[str, object]] = []
    writer = FakeWriter()

    async def connection_factory(**kwargs):
        connection_args.append(kwargs)
        opened.set()
        return FakeReader(), writer

    bus = AblSerialBus(
        legacy_device,
        38400,
        connection_factory=connection_factory,
        reconnect_delay=60,
        poll_interval=60,
    )
    receiver = AblSerialReceiver(legacy_device, 38400, device_address=7)
    bus.add_receiver("legacy-box", receiver)

    task = asyncio.create_task(bus.async_run())
    try:
        await asyncio.wait_for(opened.wait(), timeout=1)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert connection_args == [
        {
            "url": legacy_device,
            "baudrate": 38400,
            "bytesize": 8,
            "parity": "E",
            "stopbits": 1,
        }
    ]
    assert writer.closed


@pytest.mark.asyncio
async def test_bus_reconnects_after_three_empty_cycles() -> None:
    """A silent disconnect triggers a fresh serial connection attempt."""
    opened = 0
    writer = FakeWriter()

    async def connection_factory(**_kwargs):
        nonlocal opened
        opened += 1
        return FakeReader(), writer

    bus = AblSerialBus(
        "/dev/ttyUSB0",
        38400,
        connection_factory=connection_factory,
        reconnect_delay=0.001,
        poll_interval=0.001,
    )
    receiver = AblSerialReceiver("/dev/ttyUSB0", 38400, device_address=1)
    bus.add_receiver("box", receiver)

    async def no_response(_reader, _writer, _start, _count):
        return False

    receiver._read_register_block = no_response

    task = asyncio.create_task(bus.async_run())
    try:
        for _ in range(500):
            if opened >= 2:
                break
            await asyncio.sleep(0.001)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert opened >= 2
    assert writer.closed
