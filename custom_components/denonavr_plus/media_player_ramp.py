"""The volume ramp of the zone media player (action denonavr_plus.volume_ramp).

Steps the zone to a level with MV commands, at most four a second, in the
background. It stops when the volume is set from elsewhere, the zone turns
off, an announcement starts or a snapshot is restored.
"""

from __future__ import annotations

import asyncio
import logging
import math
from homeassistant.exceptions import ServiceValidationError
from . import volume as _volume
from .avr.errors import CommandNotSent
from .const import DOMAIN
from .entity import receiver_action
from .media_player_base import MediaPlayerBase

_LOGGER = logging.getLogger(__name__)

#: The shortest time between two steps of a volume ramp. The receiver takes
#: commands faster, but each answers with MV, and a quicker ramp sounds no
#: smoother than this.
RAMP_MIN_INTERVAL = 0.25


class VolumeRampMixin(MediaPlayerBase):
    """The background volume ramp of one zone."""

    def _cancel_volume_ramp(self) -> None:
        if self._ramp_task is not None:
            self._ramp_task.cancel()
            self._ramp_task = None

    @receiver_action
    async def async_volume_ramp(self, volume: float, duration: float) -> None:
        """Move the volume to `volume` (0-1) over `duration` seconds (denonavr_plus.volume_ramp).

        The steps run in the background, so the action returns at once. A new
        ramp, a volume command or switching the zone off stops a running one;
        a duration of 0 sets the volume at once.
        """

        self._cancel_volume_ramp()
        target = _volume.raw_from_level(self._device, self._zone.id, volume, self._entry_options)
        start = self._zone_state.volume_raw
        if start is None or not self._zone_state.power:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="volume_ramp_zone_off",
                translation_placeholders={"entity": self.entity_id or self._zone.id},
            )
        if duration <= 0 or start == target:
            await self._device.async_set_volume_raw(self._zone.id, target)
            return
        self._ramp_task = self.hass.async_create_background_task(
            self._ramp_volume(start, target, duration),
            f"denonavr_plus volume ramp {self._zone.id}",
        )

    async def _ramp_volume(self, start: float, target: float, duration: float) -> bool:
        """Step from start to target, one device step at a time where time allows.

        True when it got there, False when it stopped on the way.
        """

        step = self._device.zone_volume_step(self._zone.id)
        steps = max(1, round(abs(target - start) / step))
        steps = min(steps, max(1, int(duration / RAMP_MIN_INTERVAL)))
        interval = duration / steps
        sent = before = start
        try:
            for number in range(1, steps + 1):
                await asyncio.sleep(interval)
                if self._ramp_interrupted(sent, before):
                    _LOGGER.debug("Zone %s volume ramp stopped; changed elsewhere", self._zone.id)
                    return False
                raw = (
                    target
                    if number == steps
                    else round((start + (target - start) * number / steps) / step) * step
                )
                if raw != sent:
                    await self._device.async_set_volume_raw(self._zone.id, raw)
                    before, sent = sent, raw
        except CommandNotSent:
            # A background task: the receiver went away; nothing to report to.
            _LOGGER.debug("Zone %s volume ramp stopped; receiver unreachable", self._zone.id)
            return False
        return True

    def _ramp_interrupted(self, sent: float, before: float) -> bool:
        """Whether the zone was switched off or its volume set by something else.

        The power switch, the remote, the volume number, an announcement or
        the receiver's knob: the reported volume is then neither the last
        step sent nor, while its echo is still on the way (over HTTP it comes
        with the next poll), the one before.
        """

        state = self._zone_state
        if not state.power:
            return True
        reported = state.volume_raw
        return reported is not None and not any(
            math.isclose(reported, value, abs_tol=0.01) for value in (sent, before)
        )
