"""Safe external 1-/3-phase switching for ABL eMH1."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event

from .serial import decode_outlet_enabled

if TYPE_CHECKING:
    from .serial import AblSerialReceiver

_LOGGER = logging.getLogger(__name__)
DISABLE_SETTLE_SECONDS = 5
FEEDBACK_TIMEOUT_SECONDS = 5


def phase_from_state(state: str | None, inverted: bool) -> str | None:
    """Map a switch or binary-sensor state to a phase count."""
    if state not in ("on", "off"):
        return None
    three_phase = state == "on"
    if inverted:
        three_phase = not three_phase
    return "3" if three_phase else "1"


def state_for_phase(phase: str, inverted: bool) -> str:
    """Map a desired phase count to an external switch state."""
    if phase not in ("1", "3"):
        raise ValueError("Phase must be '1' or '3'")
    is_on = (phase == "3") != inverted
    return "on" if is_on else "off"


class AblPhaseSwitchManager:
    """Serialize external phase switching and require physical feedback."""

    def __init__(
        self,
        hass: HomeAssistant,
        receiver: AblSerialReceiver,
        switch_entity: str,
        feedback_entity: str,
        switch_inverted: bool,
        feedback_inverted: bool,
    ) -> None:
        self.hass = hass
        self.receiver = receiver
        self.switch_entity = switch_entity
        self.feedback_entity = feedback_entity
        self.switch_inverted = switch_inverted
        self.feedback_inverted = feedback_inverted
        self.lock = asyncio.Lock()
        self.listeners: list[Callable[[], None]] = []
        self._waiter: asyncio.Future[str] | None = None
        self._target_phase: str | None = None
        self._unsub = async_track_state_change_event(
            hass, [feedback_entity], self._feedback_changed
        )

    @property
    def current_phase(self) -> str | None:
        """Return confirmed feedback, never the last requested value."""
        state = self.hass.states.get(self.feedback_entity)
        return phase_from_state(
            state.state if state is not None else None, self.feedback_inverted
        )

    def add_listener(self, listener: Callable[[], None]) -> None:
        self.listeners.append(listener)

    @callback
    def _feedback_changed(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        phase = phase_from_state(
            new_state.state if new_state is not None else None,
            self.feedback_inverted,
        )
        if (
            phase == self._target_phase
            and self._waiter is not None
            and not self._waiter.done()
        ):
            self._waiter.set_result(phase)
        self._notify_listeners()

    def _notify_listeners(self) -> None:
        """Refresh entities from the authoritative feedback state."""
        for listener in tuple(self.listeners):
            listener()

    async def async_set_phase(self, phase: str) -> None:
        """Disable the physical ABL outlet, switch, verify, then restore its state."""
        if phase not in ("1", "3"):
            raise ValueError("Phase must be '1' or '3'")

        async with self.lock:
            if self.current_phase == phase:
                return
            original = self.hass.states.get(self.switch_entity)
            if original is None or original.state not in ("on", "off"):
                raise HomeAssistantError("External phase switch state is unavailable")

            outlet_was_enabled = decode_outlet_enabled(self.receiver.registers)
            if outlet_was_enabled is None:
                raise HomeAssistantError("ABL physical outlet state is unavailable")

            # Remember that a disable was attempted so the original state is
            # restored even if the command acknowledgement or phase change fails.
            outlet_disable_attempted = False
            try:
                if outlet_was_enabled:
                    outlet_disable_attempted = True
                    if not await self.receiver.async_set_outlet_enabled(False):
                        raise HomeAssistantError(
                            "ABL did not confirm the physical outlet disable command"
                        )

                # The physical outlet is disabled before the external relay moves.
                await asyncio.sleep(DISABLE_SETTLE_SECONDS)
                desired_switch_state = state_for_phase(phase, self.switch_inverted)
                self._waiter = self.hass.loop.create_future()
                self._target_phase = phase
                try:
                    await self.hass.services.async_call(
                        "switch",
                        "turn_on" if desired_switch_state == "on" else "turn_off",
                        {"entity_id": self.switch_entity},
                        blocking=True,
                    )
                    if self.current_phase != phase:
                        confirmed = await asyncio.wait_for(
                            self._waiter, timeout=FEEDBACK_TIMEOUT_SECONDS
                        )
                        if confirmed != phase:
                            raise HomeAssistantError("Unexpected phase feedback")
                except TimeoutError as err:
                    _LOGGER.error(
                        "No feedback for phase %s within %s seconds; restoring relay",
                        phase,
                        FEEDBACK_TIMEOUT_SECONDS,
                    )
                    await self._restore_switch(original.state)
                    # The select reads the feedback sensor, so refresh it after rollback.
                    self._notify_listeners()
                    raise HomeAssistantError(
                        f"No phase feedback within {FEEDBACK_TIMEOUT_SECONDS} seconds"
                    ) from err
                finally:
                    self._waiter = None
                    self._target_phase = None
            finally:
                # Restore the actual ABL outlet state on success, timeout, or
                # another failure. This is register 0x0005 (A1A1/E0E0), not 0 A.
                if outlet_disable_attempted:
                    if not await self.receiver.async_set_outlet_enabled(True):
                        raise HomeAssistantError(
                            "ABL did not confirm restoration of the physical outlet"
                        )

    async def _restore_switch(self, original_state: str) -> None:
        """Restore the relay to its exact original state."""
        await self.hass.services.async_call(
            "switch",
            "turn_on" if original_state == "on" else "turn_off",
            {"entity_id": self.switch_entity},
            blocking=True,
        )

    async def async_stop(self) -> None:
        """Remove the feedback listener on unload."""
        self._unsub()
        self.listeners.clear()
        if self._waiter is not None and not self._waiter.done():
            self._waiter.cancel()
