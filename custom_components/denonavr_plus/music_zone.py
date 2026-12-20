"""Music plays in: one choice of zone for music from the network.

Music Assistant gives a receiver one player, and the receiver plays one
network stream: the HEOS app can switch it to zone 2 while the main zone
stays on the TV (tested on an AVR-X2600H). So the receiver gets three
entities for Music Assistant's player controls, which follow one choice:

- the *Music plays in* select: the main zone, another zone or all zones;
- the receiver's *Music* switch: on puts the chosen zones on the network
  input, off switches off those of them that still play it (never a film);
- the *Music volume* number: the chosen zone's volume in percent, as its
  media player shows it. With all zones it shows the main zone's, and a
  change moves every zone by the same amount;
- the *Music muted* switch: mutes the chosen zones (on while all of them are).

Music Assistant's own AirPlay volume would set the main zone (and the TV
there) whatever the HEOS app chose; the number is the volume to give it.

A change of the choice while music plays moves the music: the zones newly
chosen start it, the zones left out stop it if they still play it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context, HomeAssistant

from . import choices, volume
from .activities import zone_entity_id
from .choices import MAIN_ZONE
from .media_player_const import ATTR_MEDIA_VOLUME_LEVEL, SERVICE_VOLUME_SET

if TYPE_CHECKING:
    from .coordinator import DenonAvrCoordinator

#: The choice that plays in every shown zone.
ALL_ZONES = "all"


def zones_shown(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> list[str]:
    """The receiver's zones the options show, main zone first."""

    return [
        zone.id
        for zone in coordinator.device.discovery.zones
        if choices.zone_enabled(options, zone.id)
    ]


def offered(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> bool:
    """The receiver has a network input and more than one zone to choose from."""

    return coordinator.device.network_source is not None and len(zones_shown(coordinator, options)) > 1


def choices_of(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> list[str]:
    """The select's options: each shown zone, then all of them."""

    return [*zones_shown(coordinator, options), ALL_ZONES]


def chosen_zones(coordinator: DenonAvrCoordinator, options: dict[str, Any], choice: str | None = None) -> list[str]:
    """The zones a choice plays in; one no longer shown falls back to the main zone."""

    choice = coordinator.music_zone if choice is None else choice
    shown = zones_shown(coordinator, options)
    if choice == ALL_ZONES:
        return shown
    return [choice] if choice in shown else [MAIN_ZONE]


def is_on(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> bool:
    """Music plays: a chosen zone is on and on the network input."""

    device = coordinator.device
    return any(device.plays_network(zone_id) for zone_id in chosen_zones(coordinator, options))


async def async_zone_music_on(coordinator: DenonAvrCoordinator, zone_id: str, options: dict[str, Any]) -> None:
    """One zone on and on the network input (the zone's Music switch)."""

    from .media_player import TURN_ON_SETTLE, TURN_ON_WAIT  # noqa: PLC0415 (import cycle)

    device = coordinator.device
    if (stop := coordinator.fading_off.get(zone_id)) is not None:
        # Music during a fade before off: the zone stays on.
        stop()
    await volume.async_zone_on(device, zone_id, options, TURN_ON_WAIT, TURN_ON_SETTLE)
    source = device.network_source
    if source and device.zone_source(zone_id) != source:
        await device.async_select_source(zone_id, source)


async def async_zone_music_off(coordinator: DenonAvrCoordinator, zone_id: str) -> None:
    """One zone off, but only while it plays the network (never ends a film)."""

    device = coordinator.device
    if device.plays_network(zone_id):
        await device.async_set_power(zone_id, False)


async def async_turn_on(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> None:
    for zone_id in chosen_zones(coordinator, options):
        await async_zone_music_on(coordinator, zone_id, options)


async def async_turn_off(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> None:
    for zone_id in chosen_zones(coordinator, options):
        await async_zone_music_off(coordinator, zone_id)


async def async_choose(coordinator: DenonAvrCoordinator, options: dict[str, Any], choice: str) -> None:
    """Take a new choice; music that plays moves with it."""

    playing = is_on(coordinator, options)
    before = chosen_zones(coordinator, options)
    coordinator.music_zone = choice
    if not playing:
        return
    after = chosen_zones(coordinator, options)
    for zone_id in after:
        if zone_id not in before:
            await async_zone_music_on(coordinator, zone_id, options)
    for zone_id in before:
        if zone_id not in after:
            await async_zone_music_off(coordinator, zone_id)


def muted(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> bool:
    """Every chosen zone is muted."""

    return all(coordinator.data.zone(zone_id).muted for zone_id in chosen_zones(coordinator, options))


async def async_mute(coordinator: DenonAvrCoordinator, options: dict[str, Any], mute: bool) -> None:
    for zone_id in chosen_zones(coordinator, options):
        await coordinator.device.async_set_mute(zone_id, mute)


def level(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> float | None:
    """The music volume, 0..1: the first chosen zone's, as its media player shows it."""

    lead = chosen_zones(coordinator, options)[0]
    raw = coordinator.data.zone(lead).volume_raw
    if raw is None:
        return None
    return volume.level_from_raw(coordinator.device, lead, raw, options)


async def async_set_level(
    hass: HomeAssistant,
    coordinator: DenonAvrCoordinator,
    options: dict[str, Any],
    target: float,
    context: Context | None = None,
) -> None:
    """Set the music volume: the first chosen zone to it, the others by as much.

    Through each zone's media player, so its limit, the largest jump up and
    the volume per input hold as for any volume set there.
    """

    device = coordinator.device
    zones = chosen_zones(coordinator, options)
    current = level(coordinator, options)
    change = None if current is None else target - current
    for index, zone_id in enumerate(zones):
        if index == 0:
            wanted = target
        else:
            raw = coordinator.data.zone(zone_id).volume_raw
            here = None if raw is None else volume.level_from_raw(device, zone_id, raw, options)
            if here is None or change is None:
                continue
            wanted = here + change
        wanted = max(0.0, min(1.0, wanted))
        player = zone_entity_id(hass, coordinator, MEDIA_PLAYER, f"media_player_{zone_id}")
        if player is not None and hass.states.get(player) is not None:
            await hass.services.async_call(
                MEDIA_PLAYER,
                SERVICE_VOLUME_SET,
                {ATTR_ENTITY_ID: player, ATTR_MEDIA_VOLUME_LEVEL: wanted},
                blocking=True,
                context=context,
            )
        else:
            # The zone's media player is disabled: the plain volume, within the limit.
            await device.async_set_volume_raw(zone_id, volume.raw_from_level(device, zone_id, wanted, options))
