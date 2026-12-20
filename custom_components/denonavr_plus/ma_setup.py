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

Where exactly one Music Assistant player is named after the receiver
(linked_players.suggest_player), the repair offers it: submitting links it
to the network input. Never linked without that: a wrong player would be
paused whenever the zone turns off.

Whether Music Assistant's player controls point at these entities is kept
in Music Assistant and cannot be read here; the repair names them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.repairs import ConfirmRepairFlow
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.start import async_at_started

from . import linked_players, markers, music_zone
from .activities import zone_entity_id
from .choices import MAIN_ZONE
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import DenonAvrConfigEntry, DenonAvrCoordinator

MUSIC_ASSISTANT = "music_assistant"
ISSUE = "music_assistant_not_linked"
#: The same, with a player found to link in one step.
ISSUE_LINK = "music_assistant_link"
#: Seconds after Music Assistant has loaded until its players are there.
PLAYERS_SETTLE = 30


def issue_id(entry_id: str) -> str:
    return f"{ISSUE}_{entry_id}"


def loaded(hass: HomeAssistant) -> bool:
    """Music Assistant's integration is loaded."""

    return any(
        entry.state is ConfigEntryState.LOADED
        for entry in hass.config_entries.async_entries(MUSIC_ASSISTANT)
    )


def starting(hass: HomeAssistant) -> bool:
    """Music Assistant is set up but not loaded yet (starting, or retrying)."""

    return not loaded(hass) and any(
        entry.state
        in (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.SETUP_RETRY, ConfigEntryState.NOT_LOADED)
        and entry.disabled_by is None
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


def suggestion(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> str | None:
    """The one Music Assistant player named after the receiver, if there is one."""

    model = entry.runtime_data.device.discovery.device.model_name
    return linked_players.suggest_player(
        hass,
        "",
        exclude=linked_players.own_players(hass, entry.entry_id),
        network=True,
        receiver_names=[entry.title, *([model] if model else [])],
    )


@callback
def async_update_issue(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """Raise the repair while Music Assistant has no player linked here, else remove it."""

    coordinator = entry.runtime_data
    if starting(hass):
        # Left as it is: deleting would forget that the user ignored it.
        return
    if not needs_link(hass, coordinator):
        ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))
        return
    placeholders = {"title": entry.title, **control_entities(hass, coordinator, dict(entry.options))}
    if (player := suggestion(hass, entry)) is not None:
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id(entry.entry_id),
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_LINK,
            translation_placeholders={**placeholders, "player": player},
            data={"entry_id": entry.entry_id, "player": player},
        )
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id(entry.entry_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE,
        translation_placeholders=placeholders,
    )


class LinkRepairFlow(ConfirmRepairFlow):
    """The repair "Music Assistant is not linked": links the player found."""

    def __init__(self, entry_id: str, player: str) -> None:
        self._entry_id = entry_id
        self._player = player

    async def async_step_confirm(self, user_input: dict[str, str] | None = None) -> FlowResult:
        if user_input is None:
            return await super().async_step_confirm()
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="music_assistant_link_not_possible")
        device = entry.runtime_data.device
        network = device.network_source
        if network is None or self.hass.states.get(self._player) is None:
            return self.async_abort(reason="music_assistant_link_not_possible")
        code = linked_players.listed_code(device, network)
        markers.update_options(
            self.hass,
            entry,
            changes={
                linked_players.OPT_LINKED_PLAYERS: linked_players.with_link(
                    dict(entry.options), code, linked_players.Link(self._player)
                )
            },
        )
        return self.async_create_entry(data={})


@callback
def async_start(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> CALLBACK_TYPE:
    """Check once Home Assistant has started, and whenever Music Assistant loads.

    Music Assistant loads in its own time (a slow server retries setup), and
    its players appear a moment after it has loaded, so the check runs again
    then and once more after PLAYERS_SETTLE seconds. The repair is left in
    place on unload, so that ignoring it lasts; async_remove deletes it.
    """

    pending: dict[str, CALLBACK_TYPE] = {}

    @callback
    def check(_now: Any = None) -> None:
        if entry.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS):
            async_update_issue(hass, entry)

    @callback
    def changed(change: ConfigEntryChange, changed_entry: ConfigEntry) -> None:
        if changed_entry.domain != MUSIC_ASSISTANT:
            return
        check()
        if (cancel := pending.pop("later", None)) is not None:
            cancel()
        pending["later"] = async_call_later(hass, PLAYERS_SETTLE, check)

    unsubs = [
        async_at_started(hass, check),
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, changed),
    ]

    @callback
    def stop() -> None:
        for unsub in (*unsubs, *pending.values()):
            unsub()

    return stop


@callback
def async_remove(hass: HomeAssistant, entry_id: str) -> None:
    """The receiver is removed: its repair goes too."""

    ir.async_delete_issue(hass, DOMAIN, issue_id(entry_id))
