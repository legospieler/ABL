"""Tests for the RS485 receiver background startup and first transmission."""

import asyncio

import pytest

from abl.serial import AblSerialReceiver, build_read_holding_registers_request


class WaitingReader:
    """Keep the first response pending until the receiver is cancelled."""

    async def read(self, _size: int) -> bytes:
        await asyncio.sleep(30)
        return b""


class CapturingWriter:
    """Capture the first serial write and signal the test."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self.first_write = asyncio.Event()

    def write(self, data: bytes) -> None:
        self.writes.append(data)
        self.first_write.set()

    async def drain(self) -> None:
        return

    def close(self) -> None:
        return

    async def wait_closed(self) -> None:
        return


@pytest.mark.asyncio
async def test_started_receiver_opens_port_and_transmits_first_poll() -> None:
    """Starting the background task must open serial and send a Modbus request."""
    reader = WaitingReader()
    writer = CapturingWriter()
    connection_calls: list[dict[str, object]] = []

    async def connection_factory(**kwargs: object):
        connection_calls.append(kwargs)
        return reader, writer

    receiver = AblSerialReceiver(
        "/dev/ttyUSB0",
        38400,
        connection_factory=connection_factory,
    )
    receiver.start(asyncio.create_task)

    try:
        await asyncio.wait_for(writer.first_write.wait(), timeout=1)
        assert len(connection_calls) == 1
        assert connection_calls[0]["url"] == "/dev/ttyUSB0"
        assert connection_calls[0]["baudrate"] == 38400
        assert writer.writes == [build_read_holding_registers_request(0x000F, 5)]
        assert receiver.last_tx_frame_hex == writer.writes[0].hex(" ").upper()
    finally:
        await receiver.async_stop()
