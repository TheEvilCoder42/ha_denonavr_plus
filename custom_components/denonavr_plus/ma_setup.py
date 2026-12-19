"""Is Music Assistant set up with this receiver? A repair while it is not.

Music Assistant plays to the receiver's network input; to show what it plays
and to switch the right zone, the network input is linked to Music
Assistant's player of the receiver (Configure → Playback), and Music
Assistant takes its power, volume and mute from this integration. When
Music Assistant is loaded and the network input has no linked player, a
repair says what to do, with the exact entities for Music Assistant's
player controls: the receiver's Music switch, Music volume and Music muted
where it offers a choice of zone (music_zone.py), else the main zone's
Network Music switch and media player. *Why no sound?* says the same on the
network input.

Whether Music Assistant's player controls point at these entities is kept
in Music Assistant and cannot be read here; the repair names them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.start import async_at_started

from . import linked_players, music_zone
from .activities import zone_entity_id
from .choices import MAIN_ZONE
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import DenonAvrConfigEntry, DenonAvrCoordinator

MUSIC_ASSISTANT = "music_assistant"
ISSUE = "music_assistant_not_linked"


def issue_id(entry_id: str) -> str:
    return f"{ISSUE}_{entry_id}"


def loaded(hass: HomeAssistant) -> bool:
    """Music Assistant's integration is loaded."""

    return any(
        entry.state is ConfigEntryState.LOADED
        for entry in hass.config_entries.async_entries(MUSIC_ASSISTANT)
    )


def needs_link(hass: HomeAssistant, coordinator: DenonAvrCoordinator) -> bool:
    """Music Assistant is there, the network input has no linked player."""

    return (
        coordinator.device.network_source is not None
        and loaded(hass)
        and not linked_players.network_linked(coordinator)
    )


def control_entities(
    hass: HomeAssistant, coordinator: DenonAvrCoordinator, options: dict[str, Any]
) -> dict[str, str]:
    """The entities for Music Assistant's power, volume and mute controls."""

    if music_zone.offered(coordinator, options):
        keys = {
            "power": ("switch", "switch_music_zones"),
            "volume": ("number", "number_music_volume"),
            "mute": ("switch", "switch_music_muted"),
        }
    else:
        keys = {
            "power": ("switch", f"switch_music_{MAIN_ZONE}"),
            "volume": ("media_player", f"media_player_{MAIN_ZONE}"),
            "mute": ("media_player", f"media_player_{MAIN_ZONE}"),
        }
    return {
        role: zone_entity_id(hass, coordinator, domain, key) or key
        for role, (domain, key) in keys.items()
    }


@callback
def async_update_issue(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """Raise the repair while Music Assistant has no player linked here, else remove it."""

    coordinator = entry.runtime_data
    if not needs_link(hass, coordinator):
        ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id(entry.entry_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE,
        translation_placeholders={
            "title": entry.title,
            **control_entities(hass, coordinator, dict(entry.options)),
        },
    )


@callback
def async_start(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> CALLBACK_TYPE:
    """Check once Home Assistant has started (Music Assistant loads in its own time)."""

    @callback
    def started(_hass: HomeAssistant) -> None:
        async_update_issue(hass, entry)

    unsub = async_at_started(hass, started)

    @callback
    def stop() -> None:
        unsub()
        ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))

    return stop
