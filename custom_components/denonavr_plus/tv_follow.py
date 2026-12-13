"""The main zone follows the TV: on with it, off with it.

With a TV chosen (Configure → Zones and power) and an input for it, the
main zone turns on and switches to that input when the TV turns on, and
turns off when the TV turns off while the main zone still plays that input.
Music on another input keeps playing when the TV goes off. Both go through
the main zone's own actions, so the turn-on volume applies and the logbook
shows the TV as the cause.

Only real switches count: a TV that appears with Home Assistant starting,
or comes back from unavailable, switches nothing. HDMI-CEC does the same
on many receivers; this is for where it does not work or is switched off.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER, MediaPlayerState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_STANDBY,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CALLBACK_TYPE, Context, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event

from . import choices, linked_players
from .media_player_const import ATTR_INPUT_SOURCE, SERVICE_SELECT_SOURCE

if TYPE_CHECKING:
    from .coordinator import DenonAvrConfigEntry

_LOGGER = logging.getLogger(__name__)

MAIN_ZONE = "main"
#: A TV in one of these is off.
_OFF = (MediaPlayerState.OFF, STATE_STANDBY)
#: These say nothing about the TV: no switch from or to them.
_GONE = (STATE_UNAVAILABLE, STATE_UNKNOWN)


class TvFollow:
    """Switches the main zone with the TV."""

    def __init__(self, hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._tv: str | None = None
        self._unsub_tv: CALLBACK_TYPE | None = None

    @callback
    def async_start(self) -> Callable[[], None]:
        """Start watching; returns what stops it again."""

        unsub = self._entry.runtime_data.async_add_listener(self._options_maybe_changed)
        self._options_maybe_changed()

        def stop() -> None:
            unsub()
            self._watch(None)

        return stop

    def _setting(self) -> tuple[str | None, str | None]:
        """The TV and its input, both or neither."""

        options = self._entry.options
        tv, code = options.get(choices.OPT_TELEVISION), options.get(choices.OPT_TV_INPUT)
        if not tv or not code:
            return None, None
        return str(tv), str(code)

    @callback
    def _options_maybe_changed(self) -> None:
        self._watch(self._setting()[0])

    @callback
    def _watch(self, tv: str | None) -> None:
        if tv == self._tv:
            return
        if self._unsub_tv is not None:
            self._unsub_tv()
            self._unsub_tv = None
        self._tv = tv
        if tv is not None:
            self._unsub_tv = async_track_state_change_event(self._hass, [tv], self._tv_changed)

    @callback
    def _tv_changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or old.state in _GONE or new.state in _GONE:
            # Appeared, gone or back: no switch of the TV.
            return
        was_on, is_on = old.state not in _OFF, new.state not in _OFF
        if was_on == is_on:
            return
        tv, code = self._setting()
        coordinator = self._entry.runtime_data
        target = self._main_player()
        if tv is None or code is None or target is None or coordinator.announcing:
            return
        if is_on:
            name = choices.source_display(
                coordinator.device.discovery, dict(self._entry.options), code
            )
            _LOGGER.info("The TV turned on; switching %s to %s", target, name)
            calls: list[tuple[str, dict[str, str]]] = []
            if not coordinator.data.zone(MAIN_ZONE).power:
                # On first, with its turn-on volume: selecting an input alone
                # may leave it in standby ("Choose the input in standby").
                calls.append((SERVICE_TURN_ON, {}))
            calls.append((SERVICE_SELECT_SOURCE, {ATTR_INPUT_SOURCE: name}))
            self._call(target, calls, event.context)
            return
        main = coordinator.data.zone(MAIN_ZONE)
        wire = linked_players.wire_code(coordinator.device, code)
        if main.power and coordinator.device.zone_source(MAIN_ZONE) == wire:
            _LOGGER.info("The TV turned off; turning %s off", target)
            self._call(target, [(SERVICE_TURN_OFF, {})], event.context)

    def _main_player(self) -> str | None:
        registry = er.async_get(self._hass)
        return next(
            (
                item.entity_id
                for item in er.async_entries_for_config_entry(registry, self._entry.entry_id)
                if item.domain == MEDIA_PLAYER and item.unique_id.endswith(f"_media_player_{MAIN_ZONE}")
            ),
            None,
        )

    @callback
    def _call(
        self, entity_id: str, calls: list[tuple[str, dict[str, str]]], context: Context
    ) -> None:
        self._entry.async_create_background_task(
            self._hass,
            self._async_calls(entity_id, calls, context),
            f"denonavr_plus tv {entity_id}",
        )

    async def _async_calls(
        self, entity_id: str, calls: list[tuple[str, dict[str, str]]], context: Context
    ) -> None:
        """The zone's actions one after the other; a refused one ends the rest."""

        for service, data in calls:
            try:
                await self._hass.services.async_call(
                    MEDIA_PLAYER,
                    service,
                    {**data, ATTR_ENTITY_ID: entity_id},
                    blocking=True,
                    context=context,
                )
            except HomeAssistantError as err:
                _LOGGER.warning("%s on %s with the TV did not work: %s", service, entity_id, err)
                return
