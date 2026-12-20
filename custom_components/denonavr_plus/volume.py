"""Volume options and scales, shared by the media players and the dB numbers.

The receiver counts volume on a raw scale (0 to about 98, 0.5 steps) with
0 dB at the reference (80). Home Assistant's media player wants 0 to 1.
Two mappings are offered:

- by default 0..1 spans the reachable range, from minimum to the receiver's
  Volume Limit (the top of the scale with the limit off; MVMAX on receivers
  without the setting), so the slider uses its whole length;
- with the option "volume scale of the official integration", 1 is +20 dB
  and 0 is −80 dB, as the official Denon AVR integration computes it
  ((dB + 80) / 100). `volume_set` values in automations then sound the same
  after moving over.

Per zone the options can set a maximum (Home Assistant never sets the volume
above it), a turn-on volume (applied when Home Assistant switches the zone
on), the step of volume up and down and, for the main zone, the volume of
announcements.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any
from weakref import WeakKeyDictionary

from .avr import DenonAvrDevice
from .avr.waiting import async_wait_for

_LOGGER = logging.getLogger(__name__)

OPT_OFFICIAL_SCALE = "official_volume_scale"
OPT_MAX_VOLUME = "max_volume"
OPT_TURN_ON_VOLUME = "turn_on_volume"
OPT_VOLUME_STEP = "volume_step"
OPT_ANNOUNCE_VOLUME = "announce_volume"
#: Each input gets back the volume it was last played at (input_volume.py).
OPT_VOLUME_PER_INPUT = "volume_per_input"

#: The official integration's mapping: level = (dB + 80) / 100.
_OFFICIAL_OFFSET_DB = 80.0
_OFFICIAL_SPAN_DB = 100.0


@dataclass(frozen=True)
class ZoneVolumeOptions:
    """The volume options of one zone, in dB relative to the reference."""

    max_db: float | None = None
    turn_on_db: float | None = None
    #: dB per volume up or down; None: the receiver's own step.
    step_db: float | None = None
    #: dB an announcement plays at; None: the volume as it is.
    announce_db: float | None = None
    #: Each input gets back the volume it was last played at.
    per_input: bool = False


def zone_options(options: dict[str, Any], zone_id: str) -> ZoneVolumeOptions:
    section = options.get(zone_id)
    if not isinstance(section, dict):
        return ZoneVolumeOptions()
    max_db = section.get(OPT_MAX_VOLUME)
    turn_on_db = section.get(OPT_TURN_ON_VOLUME)
    step_db = section.get(OPT_VOLUME_STEP)
    announce_db = section.get(OPT_ANNOUNCE_VOLUME)
    return ZoneVolumeOptions(
        announce_db=float(announce_db) if announce_db is not None else None,
        max_db=float(max_db) if max_db is not None else None,
        turn_on_db=float(turn_on_db) if turn_on_db is not None else None,
        step_db=float(step_db) if step_db else None,
        per_input=bool(section.get(OPT_VOLUME_PER_INPUT, False)),
    )


#: The largest raise at once; more is ramped (media_player_fade.py).
OPT_LARGEST_JUMP = "largest_jump"
#: The options of fading and turning off, per zone: {"main": {...}}.
OPT_TURN_OFF = "turn_off"
OPT_FADE_OUT = "fade_out"
OPT_SLEEP_FADE = "sleep_fade"


def largest_jump(options: dict[str, Any], zone_id: str) -> float | None:
    section = options.get(zone_id)
    value = section.get(OPT_LARGEST_JUMP) if isinstance(section, dict) else None
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def turn_off_options(options: dict[str, Any], zone_id: str) -> dict[str, Any]:
    """The zone's section of Configure → Fade and turn off."""

    sections = options.get(OPT_TURN_OFF)
    section = sections.get(zone_id) if isinstance(sections, dict) else None
    return section if isinstance(section, dict) else {}


def fade_seconds(options: dict[str, Any], zone_id: str, key: str) -> float:
    value = turn_off_options(options, zone_id).get(key)
    return float(value) if isinstance(value, (int, float)) and value > 0 else 0.0


def uses_official_scale(options: dict[str, Any]) -> bool:
    return bool(options.get(OPT_OFFICIAL_SCALE, False))


#: Lower limits that hold for a while, per device and zone: the quiet mode
#: (quiet.py) sets them while it is on.
_TEMPORARY_CEILINGS: WeakKeyDictionary[DenonAvrDevice, dict[tuple[str, str], float]] = (
    WeakKeyDictionary()
)


def set_temporary_ceiling(
    device: DenonAvrDevice, zone_id: str, raw: float | None, owner: str = "quiet"
) -> None:
    """A lower limit for a zone until its owner sets it to None again.

    Owners (quiet mode, a running activity) hold their limits side by side;
    the lowest applies.
    """

    ceilings = _TEMPORARY_CEILINGS.setdefault(device, {})
    if raw is None:
        ceilings.pop((zone_id, owner), None)
    else:
        ceilings[(zone_id, owner)] = raw


def ceiling_raw(
    device: DenonAvrDevice, zone_id: str, options: dict[str, Any], *, temporary: bool = True
) -> float:
    """The highest raw volume Home Assistant may set for a zone.

    `temporary=False` leaves out the limits that hold for a while (quiet
    mode): for settings kept in the receiver, such as its Power On Level.
    """

    ceiling = device.volume_effective_max(zone_id)
    max_db = zone_options(options, zone_id).max_db
    if max_db is not None:
        ceiling = min(ceiling, device.volume_reference + max_db)
    if temporary:
        for (zone, _owner), lower in _TEMPORARY_CEILINGS.get(device, {}).items():
            if zone == zone_id:
                ceiling = min(ceiling, lower)
    return max(0.0, ceiling)


def level_from_raw(
    device: DenonAvrDevice, zone_id: str, raw: float, options: dict[str, Any]
) -> float | None:
    """The 0..1 media player level for a raw volume."""

    if uses_official_scale(options):
        level = (raw - device.volume_reference + _OFFICIAL_OFFSET_DB) / _OFFICIAL_SPAN_DB
    else:
        top = device.volume_effective_max(zone_id)
        if not top:
            return None
        level = raw / top
    return max(0.0, min(1.0, level))


def raw_from_level(
    device: DenonAvrDevice, zone_id: str, level: float, options: dict[str, Any]
) -> float:
    """The raw volume for a 0..1 media player level, within the zone's limit."""

    if uses_official_scale(options):
        raw = level * _OFFICIAL_SPAN_DB - _OFFICIAL_OFFSET_DB + device.volume_reference
    else:
        raw = level * device.volume_effective_max(zone_id)
    return clamp_raw(device, zone_id, raw, options)


def clamp_raw(
    device: DenonAvrDevice,
    zone_id: str,
    raw: float,
    options: dict[str, Any],
    *,
    temporary: bool = True,
) -> float:
    """A raw volume kept between the minimum and the zone's limit, on the zone's steps."""

    step = device.zone_volume_step(zone_id) or 0.5
    raw = round(raw / step) * step
    return max(0.0, min(raw, ceiling_raw(device, zone_id, options, temporary=temporary)))


async def async_zone_on(
    device: DenonAvrDevice,
    zone_id: str,
    options: dict[str, Any],
    wait: float,
    settle: float,
) -> None:
    """Turn a zone in standby on, wait until it reports so, set the turn-on volume.

    For everything that switches a zone on on the way (a source, play_media,
    a group, the Music switch), so the turn-on volume applies there too. A
    zone that does not report on within `wait` gets the commands anyway.
    """

    zone = device.state.zone(zone_id)
    if zone.power is not False:
        return
    await device.async_set_power(zone_id, True)
    if not await async_wait_for(lambda: bool(zone.power), wait, 0.25):
        _LOGGER.debug("Zone %s did not report on; going on anyway", zone_id)
        return
    await asyncio.sleep(settle)
    turn_on_db = zone_options(options, zone_id).turn_on_db
    if turn_on_db is not None:
        raw = clamp_raw(device, zone_id, device.volume_reference + turn_on_db, options)
        await device.async_set_volume_raw(zone_id, raw)
