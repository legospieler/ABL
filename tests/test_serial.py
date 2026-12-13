"""Tests for the read-only serial receive transport."""

import asyncio
import logging

import pytest

from custom_components.abl.serial import (
    AblSerialReceiver,
    iter_idle_delimited_blocks,
)


class QueueReader:
    """A controllable async reader for serial byte chunks."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()

    async def read(self, size: int) -> bytes:
        return await self.queue.get()


class FakeWriter:
    """Writer that records closure and rejects any outbound serial data."""

    def __init__(self) -> None:
        self.closed = False
        self.closed_event = asyncio.Event()
        self.write_calls = 0

    def write(self, data: bytes) -> None:
        self.write_calls += 1
        raise AssertionError("The ABL receiver must never transmit data")

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        self.closed_event.set()


@pytest.mark.asyncio
async def test_adjacent_reads_are_grouped_into_one_idle_delimited_block() -> None:
    """Reads arriving before the idle gap belong to one capture block."""
    reader = QueueReader()
    task = asyncio.create_task(collect_blocks(reader, idle_gap=0.03))
    await reader.queue.put(b"\x01\x03")
    await asyncio.sleep(0.005)
    await reader.queue.put(b"\x02\x00")
    await asyncio.sleep(0.05)
    await reader.queue.put(b"")
    assert await task == [b"\x01\x03\x02\x00"]


@pytest.mark.asyncio
async def test_idle_gap_splits_capture_blocks() -> None:
    """A quiet line separates blocks without claiming protocol framing."""
    reader = QueueReader()
    task = asyncio.create_task(collect_blocks(reader, idle_gap=0.02))
    await reader.queue.put(b"\xaa\xbb")
    await asyncio.sleep(0.04)
    await reader.queue.put(b"\xcc")
    await asyncio.sleep(0.04)
    await reader.queue.put(b"")
    assert await task == [b"\xaa\xbb", b"\xcc"]


@pytest.mark.asyncio
async def test_receive_updates_counters_and_logs_hex(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Raw receive blocks update diagnostics and are logged in hexadecimal."""
    reader = QueueReader()
    receiver = AblSerialReceiver("/dev/ttyTEST", 9600, idle_gap=0.02)
    task = asyncio.create_task(receiver._receive(reader))
    with caplog.at_level(logging.DEBUG, logger="custom_components.abl.serial"):
        await reader.queue.put(b"\x01\x02\xfe")
        await asyncio.sleep(0.04)
        await reader.queue.put(b"")
    await task
    assert receiver.received_bytes == 3
    assert receiver.block_count == 1
    assert receiver.last_block_hex == "01 02 FE"
    assert receiver.last_received is not None
    assert "01 02 FE" in caplog.text
    assert "protocol not decoded" in caplog.text


@pytest.mark.asyncio
async def test_receiver_closes_port_and_never_transmits() -> None:
    """The read-only loop closes its port when the serial stream ends."""
    reader = QueueReader()
    await reader.queue.put(b"")
    writer = FakeWriter()
    opened = asyncio.Event()

    async def open_fake_serial(**kwargs: object) -> tuple[QueueReader, FakeWriter]:
        opened.set()
        return reader, writer

    receiver = AblSerialReceiver(
        "/dev/ttyTEST",
        9600,
        connection_factory=open_fake_serial,
        reconnect_delay=60,
    )
    task = asyncio.create_task(receiver.async_run())
    await opened.wait()
    await asyncio.wait_for(writer.closed_event.wait(), timeout=1)
    assert writer.closed
    assert writer.write_calls == 0
    assert receiver.status == "error"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert receiver.status == "disconnected"


@pytest.mark.asyncio
async def test_empty_stream_returns_without_creating_a_block() -> None:
    """An empty stream ends cleanly."""
    reader = QueueReader()
    await reader.queue.put(b"")
    assert [
        block
        async for block in iter_idle_delimited_blocks(reader, idle_gap=0.01)
    ] == []


async def collect_blocks(reader: QueueReader, *, idle_gap: float) -> list[bytes]:
    """Collect all blocks from a test reader."""
    return [
        block
        async for block in iter_idle_delimited_blocks(reader, idle_gap=idle_gap)
    ]
