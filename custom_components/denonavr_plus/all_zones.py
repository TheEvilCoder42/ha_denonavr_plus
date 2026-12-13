"""All zones at once: mute every zone that plays, or turn every zone off (135).

The receivers list *AllZoneMute* and *AllZonePower* among their functions;
here they are two buttons on the receiver, for a dashboard, Apple Home or a
"goodnight" by voice. Each zone goes through its own media player action, so
the logbook, the limits and the options (main zone off = standby) apply as
for a single zone. Zones that are off are left alone; turning off goes from
the other zones to the main zone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from . import choices
from .activities import zone_entity_id
from .media_player_const import ATTR_MEDIA_VOLUME_MUTED, SERVICE_VOLUME_MUTE

if TYPE_CHECKING:
    from .coordinator import DenonAvrCoordinator

MAIN_ZONE = "main"


def zones_shown(coordinator: DenonAvrCoordinator, options: dict[str, object]) -> list[str]:
    """The zones with a media player, the main zone last."""

    zones = [
        zone.id
        for zone in coordinator.device.discovery.zones
        if choices.zone_enabled(dict(options), zone.id)
    ]
    return sorted(zones, key=lambda zone_id: zone_id == MAIN_ZONE)


def _players_on(
    hass: HomeAssistant, coordinator: DenonAvrCoordinator, options: dict[str, object]
) -> list[str]:
    found = []
    for zone_id in zones_shown(coordinator, options):
        if not coordinator.data.zone(zone_id).power:
            continue
        player = zone_entity_id(hass, coordinator, "media_player", f"media_player_{zone_id}")
        if player is not None:
            found.append(player)
    return found


async def _async_each(
    hass: HomeAssistant,
    players: list[str],
    service: str,
    data: dict[str, object],
    context: Context | None,
) -> None:
    """The service for every player in turn; one that fails stops none of the others.

    The first error is raised once all have had their turn.
    """

    first: HomeAssistantError | None = None
    for player in players:
        try:
            await hass.services.async_call(
                MEDIA_PLAYER, service, {ATTR_ENTITY_ID: player, **data}, blocking=True, context=context
            )
        except HomeAssistantError as err:
            first = first or err
    if first is not None:
        raise first


async def async_mute_all(
    hass: HomeAssistant,
    coordinator: DenonAvrCoordinator,
    options: dict[str, object],
    context: Context | None = None,
) -> None:
    """Mute every zone that is on."""

    players = _players_on(hass, coordinator, options)
    await _async_each(hass, players, SERVICE_VOLUME_MUTE, {ATTR_MEDIA_VOLUME_MUTED: True}, context)


async def async_off_all(
    hass: HomeAssistant,
    coordinator: DenonAvrCoordinator,
    options: dict[str, object],
    context: Context | None = None,
) -> None:
    """Turn every zone that is on off, the main zone last."""

    await _async_each(hass, _players_on(hass, coordinator, options), SERVICE_TURN_OFF, {}, context)
