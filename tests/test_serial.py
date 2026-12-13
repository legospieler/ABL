"""Tests for the read-only Modbus ASCII receive transport."""

import asyncio
from unittest.mock import patch

import pytest

from abl.serial import AblSerialReceiver, ModbusAsciiParser

# :010300000001FB\r\n: address=01, function=03, data=0001, LRC=FB.
VALID_FRAME = b":010300000001FB\r\n"


class QueueReader:
    """A controllable async reader for serial byte chunks."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()

    async def read(self, size: int) -> bytes:
        return await self.queue.get()


class FakeWriter:
    """Writer that rejects outbound serial data."""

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


def test_parser_handles_fragmented_and_concatenated_frames() -> None:
    """Frames are parsed independently of serial read chunk boundaries."""
    parser = ModbusAsciiParser()
    assert parser.feed(VALID_FRAME[:5]) == []
    assert parser.feed(VALID_FRAME[5:] + VALID_FRAME) == [VALID_FRAME, VALID_FRAME]
    assert parser.invalid_frames == 0


def test_parser_rejects_bad_lrc_and_recovers_for_next_frame() -> None:
    """An invalid frame is discarded without losing the following frame."""
    parser = ModbusAsciiParser()
    bad = b":010300000001FA\r\n"
    with patch("abl.serial._LOGGER.warning") as log_warning:
        assert parser.feed(bad + VALID_FRAME) == [VALID_FRAME]
    assert parser.invalid_frames == 1
    log_warning.assert_called_once()
    assert "LRC mismatch" in log_warning.call_args.args[0]


def test_parser_ignores_noise_and_incomplete_frame() -> None:
    """Noise before a start marker is ignored; incomplete frames are buffered."""
    parser = ModbusAsciiParser()
    assert parser.feed(b"noise" + VALID_FRAME[:-2]) == []
    assert parser.feed(VALID_FRAME[-2:]) == [VALID_FRAME]


@pytest.mark.asyncio
async def test_receive_counts_and_logs_valid_frames() -> None:
    """Valid frames update diagnostics and are logged as hexadecimal."""
    reader = QueueReader()
    receiver = AblSerialReceiver("/dev/ttyTEST", 38400)
    task = asyncio.create_task(receiver._receive(reader))
    with patch("abl.serial._LOGGER.debug") as log_debug:
        await reader.queue.put(VALID_FRAME[:7])
        await reader.queue.put(VALID_FRAME[7:])
        await reader.queue.put(b"")
        await asyncio.sleep(0)
        await task
    assert receiver.received_bytes == len(VALID_FRAME)
    assert receiver.frame_count == 1
    assert receiver.invalid_frame_count == 0
    assert receiver.last_frame_hex == VALID_FRAME.hex(" ").upper()
    assert receiver.last_received is not None
    log_debug.assert_called_once_with(
        "ABL eMH1 RS485 Modbus ASCII RX frame %d: %s",
        1,
        receiver.last_frame_hex,
    )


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
        38400,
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
