"""Media player platform for the Denon AVR Plus integration.

One media player entity is created per discovered zone. The main zone also
exposes the sound mode; additional zones do not. The selectable source list and
the sound mode list are both built from what the receiver reports.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    RepeatMode,
)
from homeassistant.const import (
    Platform,
    ATTR_ENTITY_PICTURE,
    ATTR_SUPPORTED_FEATURES,
    SERVICE_MEDIA_NEXT_TRACK,
    SERVICE_MEDIA_PAUSE,
    SERVICE_MEDIA_PLAY,
    SERVICE_MEDIA_PREVIOUS_TRACK,
    SERVICE_MEDIA_SEEK,
    SERVICE_MEDIA_STOP,
    SERVICE_REPEAT_SET,
    SERVICE_SHUFFLE_SET,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import async_call_later
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from homeassistant.helpers.trigger import PluggableAction
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import activities, artwork, choices, heos_media, linked_players, markers, no_sound, picture_check, sound_modes
from .announcement import Announcement
from . import volume as _volume
from .avr.device import FOLLOW_MAIN
from .avr.errors import CommandNotSent, SourceNotTaken
from .avr.parser import frequency_label
from .avr.waiting import async_wait_for
from .const import DOMAIN
from .avr.models import NowPlaying, ZoneDescriptor, ZoneSnapshot, ZoneState
from .coordinator import DenonAvrConfigEntry, DenonAvrCoordinator
from .device_trigger import turn_on_trigger
from .entity import add_planned, receiver_action, zone_device
from .media_browser import _TUNER_PRESET, MediaBrowserMixin
from .media_player_base import MediaPlayerBase
from .media_player_const import (
    ATTR_APP_ID,
    ATTR_APP_NAME,
    ATTR_MEDIA_ALBUM_ARTIST,
    ATTR_MEDIA_ALBUM_NAME,
    ATTR_MEDIA_ARTIST,
    ATTR_MEDIA_CHANNEL,
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_DURATION,
    ATTR_MEDIA_EPISODE,
    ATTR_MEDIA_PLAYLIST,
    ATTR_MEDIA_POSITION,
    ATTR_MEDIA_POSITION_UPDATED_AT,
    ATTR_MEDIA_REPEAT,
    ATTR_MEDIA_SEASON,
    ATTR_MEDIA_SEEK_POSITION,
    ATTR_MEDIA_SERIES_TITLE,
    ATTR_MEDIA_SHUFFLE,
    ATTR_MEDIA_TITLE,
    ATTR_MEDIA_TRACK,
)
from .media_player_linked import LinkedPlayerMixin
from .media_player_fade import FadeMixin
from . import chime, setup_report

_LOGGER = logging.getLogger(__name__)

_TRANSPORT = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
)
_PLAY_MODES = MediaPlayerEntityFeature.REPEAT_SET | MediaPlayerEntityFeature.SHUFFLE_SET
_SKIP = MediaPlayerEntityFeature.NEXT_TRACK | MediaPlayerEntityFeature.PREVIOUS_TRACK
#: What a linked player adds while its input plays: its own transport.
_LINKED_FEATURES = (
    _TRANSPORT | _PLAY_MODES | MediaPlayerEntityFeature.SEEK
)
#: A linked player's states that the zone shows instead of plain "on".
_LINKED_STATES = {
    MediaPlayerState.PLAYING,
    MediaPlayerState.PAUSED,
    MediaPlayerState.BUFFERING,
    MediaPlayerState.IDLE,
}

# HEOS play modes and Home Assistant's repeat modes.
_REPEAT_FROM_HEOS = {"off": RepeatMode.OFF, "on_all": RepeatMode.ALL, "on_one": RepeatMode.ONE}
_REPEAT_TO_HEOS = {mode: heos for heos, mode in _REPEAT_FROM_HEOS.items()}

# The turn-on volume waits until the zone reports that it is on, then a
# moment longer: a receiver that is still starting can drop the command
# (docs/protocol/02, "Timing": 1 s after PWON, 3 to 5 s for a full boot).
TURN_ON_WAIT = 15.0
#: How long a source the zone refused may still come (a late echo) before
#: it leaves the zone's list for good.
SOURCE_REFUSAL_GRACE = 10.0
TURN_ON_SETTLE = 1.0

# An icon-style picture of the selected input, shown when there is no album art
# to display. Keyed by the receiver's wire source code (what the state holds);
# a keyword fallback matches the display name too so renamed sources still map.
_SOURCE_ICONS = {
    "TV": "mdi:television",
    "CD": "mdi:disc",
    "DVD": "mdi:disc-player",
    "BD": "mdi:disc-player",
    "TUNER": "mdi:radio",
    "PHONO": "mdi:record-player",
    "GAME": "mdi:controller-classic",
    "SAT/CBL": "mdi:satellite-variant",
    "MPLAY": "mdi:cast-audio",
    "NET": "mdi:cast-audio",
    "BT": "mdi:bluetooth",
    "AUX1": "mdi:audio-input-rca",
    "AUX2": "mdi:audio-input-rca",
    "USB/IPOD": "mdi:usb",
}
_SOURCE_ICON_KEYWORDS = (
    ("blu", "mdi:disc-player"),
    ("dvd", "mdi:disc-player"),
    ("cd", "mdi:disc"),
    ("tv", "mdi:television"),
    ("tuner", "mdi:radio"),
    ("radio", "mdi:radio"),
    ("phono", "mdi:record-player"),
    ("game", "mdi:controller-classic"),
    ("sat", "mdi:satellite-variant"),
    ("cbl", "mdi:satellite-variant"),
    ("cable", "mdi:satellite-variant"),
    ("bluet", "mdi:bluetooth"),
    ("heos", "mdi:cast-audio"),
    ("net", "mdi:cast-audio"),
    ("media", "mdi:cast-audio"),
    ("usb", "mdi:usb"),
    ("ipod", "mdi:usb"),
    ("aux", "mdi:audio-input-rca"),
    ("airplay", "mdi:apple"),
    ("spotify", "mdi:spotify"),
)


# Commands queue in the telnet client, which orders and paces them.
PARALLEL_UPDATES = 0

def planned(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> list[DenonAvrMediaPlayer]:
    """Create one media player per discovered zone.

    The plan of this platform (entity_plan.py): what is set up, and what a
    start compares once the receiver has answered everything. Builds the
    entities without side effects.
    """

    # The receiver's players know each other: a zone joins the main zone's
    # group by playing its source.
    players: dict[str, DenonAvrMediaPlayer] = {}
    for zone in coordinator.device.discovery.zones:
        if choices.zone_enabled(options, zone.id):
            players[zone.id] = DenonAvrMediaPlayer(coordinator, zone, players)
    return list(players.values())


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DenonAvrConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the planned entities."""

    coordinator = entry.runtime_data
    async_add_entities(add_planned(coordinator, Platform.MEDIA_PLAYER, planned(coordinator, dict(entry.options))))

class DenonAvrMediaPlayer(MediaBrowserMixin, LinkedPlayerMixin, FadeMixin, MediaPlayerBase):
    """A media player representing one zone of the receiver."""

    _attr_device_class = MediaPlayerDeviceClass.RECEIVER

    def __init__(
        self,
        coordinator: DenonAvrCoordinator,
        zone: ZoneDescriptor,
        players: dict[str, DenonAvrMediaPlayer],
    ) -> None:
        super().__init__(coordinator, f"media_player_{zone.id}", sub_device=zone_device(zone))
        self._zone = zone
        self._players = players
        self._announcement = Announcement(coordinator, zone.id)
        self._snapshot: ZoneSnapshot | None = None
        self._ramp_task: asyncio.Task[Any] | None = None
        self._sound_mode_words: dict[str, str] = dict(sound_modes.WORDS)
        self._linked_tracked: frozenset[str] = frozenset()
        self._unsub_linked: CALLBACK_TYPE | None = None
        # The device's own entity: the receiver for the main zone, the zone's
        # device ("AVR-X2600H Zone 2") for the others.
        self._attr_name = None

        features = (
            MediaPlayerEntityFeature.TURN_ON
            | MediaPlayerEntityFeature.TURN_OFF
            | MediaPlayerEntityFeature.VOLUME_SET
            | MediaPlayerEntityFeature.VOLUME_STEP
            | MediaPlayerEntityFeature.VOLUME_MUTE
            | MediaPlayerEntityFeature.SELECT_SOURCE
        )
        # Every zone browses its quick selects, sources and tuner presets;
        # only the main zone carries the surround / sound mode. Transport is
        # added while a network source plays (see supported_features).
        features |= (
            MediaPlayerEntityFeature.BROWSE_MEDIA
            | MediaPlayerEntityFeature.PLAY_MEDIA
            | MediaPlayerEntityFeature.SEARCH_MEDIA
        )
        if zone.is_main:
            features |= MediaPlayerEntityFeature.SELECT_SOUND_MODE
        self._attr_supported_features = features
        # Automations with the "Turn on requested" device trigger; see
        # device_trigger.py.
        self._turn_on_action = PluggableAction(self.async_write_ha_state)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (entry := self.registry_entry) and entry.device_id:
            self.async_on_remove(
                self._turn_on_action.async_register(
                    self.hass, turn_on_trigger(entry.device_id)
                )
            )
        self.async_on_remove(self._cancel_volume_ramp)
        self.async_on_remove(self._cancel_duck_end)
        self.async_on_remove(self._cancel_sleep_fade)
        self.async_on_remove(self._untrack_linked)
        self.async_on_remove(self._announcement.cancel)
        self._track_linked()
        if self._zone.is_main:
            self._sound_mode_words = await sound_modes.async_words(self.hass)

    @callback
    def _handle_coordinator_update(self) -> None:
        # Options are applied through an update: the linked players may change.
        self._track_linked()
        if self._duck is not None and not self._zone_state.power:
            # Switched off while ducked: nothing to bring back.
            self._end_duck()
        self._follow_power_and_sleep()
        super()._handle_coordinator_update()

    # Linked player (linked_players.py) ------------------------------------

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The linked player of the input that plays, for cards and automations."""

        entity_id = self._input_link
        return {"linked_player": entity_id} if entity_id else None

    # State ----------------------------------------------------------------

    @property
    def _reachable(self) -> bool:
        return self.coordinator.available or self._device.http_reachable

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Only on and off while the receiver does not answer.

        The player is shown then only with a turn-on automation; volume, mute
        and source could not reach the receiver.
        """

        if not self._reachable:
            return MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
        features = self._attr_supported_features
        if len(self._players) > 1:
            features |= MediaPlayerEntityFeature.GROUPING
        if (linked := self._linked) is not None:
            # The device on the input plays: its transport, as far as it has one.
            features |= _LINKED_FEATURES & MediaPlayerEntityFeature(
                int(linked.attributes.get(ATTR_SUPPORTED_FEATURES, 0))
            )
        elif self._network_media:
            # Play, pause and skip only where they reach what plays.
            features |= self._media_features(self.coordinator)
        if self._zone.is_main and self._device.heos is not None:
            # HEOS queues albums and playlists now, next or at the end, and
            # plays announcements, after which the zone is put back. Only
            # while HEOS answers: a receiver without HEOS never offers them.
            features |= (
                MediaPlayerEntityFeature.MEDIA_ENQUEUE
                | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
                | MediaPlayerEntityFeature.CLEAR_PLAYLIST
            )
        if linked is None and self._device.is_tuner(self._source_code):
            # Skip steps through the tuner presets.
            features |= _SKIP
        return features

    @property
    def _network_media(self) -> bool:
        """Whether this zone hears the network player (playing, or its source)."""

        now = self._now_playing
        if now is None:
            return False
        return now.active or self._source_code in self._device.profile.netaudio.get("sources", [])

    @staticmethod
    def _media_features(coordinator: DenonAvrCoordinator) -> MediaPlayerEntityFeature:
        """Transport, and the HEOS play modes, where they reach the network player."""

        device = coordinator.device
        if not device.transport_available:
            return MediaPlayerEntityFeature(0)
        if device.heos_enabled and not device.telnet_media:
            return _TRANSPORT | _PLAY_MODES
        return _TRANSPORT

    @property
    def available(self) -> bool:
        """Stay usable over HTTP while the telnet link is down.

        Power, volume, mute and source then come from the HTTP poll and
        commands go over HTTP. The other entities need telnet and go
        unavailable. With a "Turn on requested" automation the player also
        stays usable while the receiver does not answer at all, shown as off,
        so it can be turned on through that automation.
        """

        if self._turn_on_action and not self._reachable:
            return True
        return self.coordinator.last_update_success and self._reachable

    @property
    def _zone_state(self) -> ZoneState:
        return self.coordinator.data.zone(self._zone.id)

    @property
    def _now_playing(self) -> NowPlaying | None:
        """The network player's now playing, where this zone hears it.

        The main zone always; another zone while it plays a network source or
        the same source as the main zone (Z2SOURCE included). Never on an
        input with a linked player: that player decides what is shown, and a
        paused network session must not lend it a title or cover.
        """

        if self._linked_entity_id is not None:
            return None
        if self._zone.is_main:
            return self.coordinator.data.now_playing
        if not self._zone_state.power:
            return None
        source = self._source_code
        main = self.coordinator.data.zone("main")
        network = source in self._device.profile.netaudio.get("sources", [])
        if network or (source is not None and main.power and source == main.source):
            return self.coordinator.data.now_playing
        return None

    @property
    def _source_code(self) -> str | None:
        """The source this zone plays (the main zone's when it follows it)."""

        return self._device.zone_source(self._zone.id)

    @property
    def state(self) -> MediaPlayerState | None:
        if not self._reachable:
            # Only reached with a turn-on automation; the last state is stale.
            return MediaPlayerState.OFF
        power = self._zone_state.power
        if power is None:
            return None
        if not power:
            return MediaPlayerState.OFF
        if (linked := self._linked) is not None:
            # The device on the input decides: a streamer often keeps a
            # digital signal while it is paused.
            return (
                MediaPlayerState(linked.state)
                if linked.state in _LINKED_STATES
                else MediaPlayerState.ON
            )
        # When a network source is playing, reflect the transport state so the
        # card shows play/pause; otherwise the receiver is simply on.
        now = self._now_playing
        if now and now.active:
            return (
                MediaPlayerState.PAUSED
                if now.state == "pause"
                else MediaPlayerState.PLAYING
            )
        if self._entry_options.get(linked_players.OPT_SIGNAL_STATE):
            signal = self._input_signal
            if signal is not None:
                return MediaPlayerState.PLAYING if signal else MediaPlayerState.IDLE
        return MediaPlayerState.ON

    @property
    def _input_signal(self) -> bool | None:
        """Whether the input this zone plays carries a signal; None when unknown.

        The receiver reports the signal of the main zone's input (SSINFAISFSV,
        NON without one). Another zone knows it only while it plays the same
        input. Network sources and the tuner have no signal to go by.
        """

        source = self._source_code
        if source is None or self._device.is_tuner(source):
            return None
        if source in self._device.profile.netaudio.get("sources", []):
            return None
        main = self.coordinator.data.zone("main")
        if not self._zone.is_main and not (main.power and main.source == source):
            return None
        readonly = self.coordinator.data.readonly
        if "sample_rate" not in readonly:
            return None
        return readonly["sample_rate"] is not None

    @property
    def volume_level(self) -> float | None:
        raw = self._zone_state.volume_raw
        if raw is None:
            return None
        return _volume.level_from_raw(self._device, self._zone.id, raw, self._entry_options)

    @property
    def is_volume_muted(self) -> bool | None:
        return bool(self._zone_state.muted) if self._zone_state.muted is not None else None

    @property
    def source(self) -> str | None:
        code = self._zone_state.source
        if code is None:
            return None
        return choices.source_display(self._device.discovery, self._entry_options, code)

    @property
    def icon(self) -> str | None:
        """Icon-style picture of the selected input.

        HA shows the album art (media image) when one is available; when there
        is none - a hardware input, or an idle network source - the entity icon
        reflects the selected input instead. Match the wire code first, then
        fall back to a keyword match on the display name so a renamed source
        (e.g. "Chromecast" on the NET input) still gets a sensible icon.
        """

        code = self._zone_state.source
        if not code:
            return None
        key = code.strip().upper()
        if key in _SOURCE_ICONS:
            return _SOURCE_ICONS[key]
        name = choices.source_display(self._device.discovery, self._entry_options, code).lower()
        for keyword, icon in _SOURCE_ICON_KEYWORDS:
            if keyword in name or keyword in key.lower():
                return icon
        return None

    @property
    def source_list(self) -> list[str]:
        """The zone's inputs, then the main zone's shortcuts by name.

        Quick selects, favorite stations (2012 to 2014) and HEOS favorites:
        picking one from the source menu recalls it, as the HEOS integration
        does with its favorites.
        """

        discovery, options = self._device.discovery, self._entry_options
        # Inputs the zone did not switch to (no HDMI in Zone 2 on many models).
        refused = self._device.refused_sources(self._zone.id)
        sources = [
            choices.source_display(discovery, options, code)
            for code in choices.source_codes(discovery, options, self._zone.id)
            if code not in refused
        ]
        if not self._entry_options.get(choices.OPT_SOURCE_SHORTCUTS, True):
            return sources
        extra = [*self._quick_select_sources(), *self._favorite_station_sources(), *self._favorite_sources()]
        return sources + [name for name in dict.fromkeys(extra) if name not in sources]

    def _favorite_sources(self) -> dict[str, int]:
        """HEOS favorite name -> number (from 1), for the main zone's source menu.

        As the HEOS integration lists them; a name already taken by an input
        or a quick select stays out.
        """

        heos = self._device.heos
        if not self._zone.is_main or heos is None:
            return {}
        taken = set(choices.source_list(self._device.discovery, self._entry_options, self._zone.id))
        taken |= set(self._quick_select_sources())
        named: dict[str, int] = {}
        for number, name in enumerate(heos.favorites, start=1):
            if name and name not in taken:
                named.setdefault(name, number)
        return named

    def _favorite_station_sources(self) -> dict[str, int]:
        """Favorite station name -> number, for the main zone's source menu.

        The receivers of 2012 to 2014 keep favorite stations of their own
        (no HEOS); a name already taken by an input or a quick select stays out.
        """

        if not self._zone.is_main:
            return {}
        taken = set(choices.source_list(self._device.discovery, self._entry_options, self._zone.id))
        taken |= set(self._quick_select_sources())
        named = {f"Favorite Station {number}": number for number in self._device.favorite_stations}
        return {name: number for name, number in named.items() if name not in taken}

    def _quick_select_sources(self) -> dict[str, int]:
        """Quick select name -> number, for the main zone's source menu."""

        if not self._zone.is_main:
            return {}
        sources = set(choices.source_list(self._device.discovery, self._entry_options, self._zone.id))
        named: dict[str, int] = {}
        for number, name in sorted(self._device.discovery.quick_select_names.items()):
            if name and name not in sources:
                named.setdefault(name, number)
        return named

    @property
    def sound_mode(self) -> str | None:
        if not self._zone.is_main:
            return None
        # Prefer the receiver's display name for the active mode; fall back to
        # the raw wire token when the display name is not known yet.
        mode = self._current_sound_mode
        if not mode:
            return None
        return self._shown_sound_modes().get(mode, mode)

    @property
    def _current_sound_mode(self) -> str | None:
        """The active mode under the receiver's name for it, before renaming."""

        values = self.coordinator.data.values
        mode = values.get("sound_mode_display") or values.get("sound_mode")
        if not mode:
            return None
        discovery = self._device.discovery
        if not (discovery.all_sound_modes or discovery.current_sound_modes):
            # A receiver without its own list reports the wire token only.
            return self._device.fallback_sound_mode_name(str(mode)) or str(mode)
        return str(mode)

    @property
    def sound_mode_list(self) -> list[str] | None:
        if not self._zone.is_main:
            return None
        # All modes the receiver currently offers across groups (OPSMLALL), in
        # the receiver's own order, plus any current-context extras (e.g. Auto)
        # and the active mode. Not sorted, to keep a sensible order. The set is
        # signal dependent: the receiver only lists modes valid for the signal.
        shown = list(dict.fromkeys(self._shown_sound_modes().values()))
        return shown or None

    def _shown_sound_modes(self) -> dict[str, str]:
        """The modes of the main zone's list, each with the name shown for it."""

        discovery = self._device.discovery
        modes = list(discovery.all_sound_modes)
        for mode in discovery.current_sound_modes:
            if mode not in modes:
                modes.append(mode)
        if not modes:
            modes = self._device.fallback_sound_modes
        return choices.shown_sound_modes(
            self._entry_options, modes, self._current_sound_mode, self._readable()
        )

    def _readable(self) -> choices.Readable | None:
        """Readable sound mode names, unless the options switched them off."""

        if not self._entry_options.get(sound_modes.OPT_READABLE_SOUND_MODES, True):
            return None
        return sound_modes.readable_with(self._sound_mode_words)

    # Now-playing media (network sources, via HEOS) ------------------------

    @property
    def _tuner_title(self) -> str | None:
        """Station name, else the frequency, while the main zone plays the tuner."""

        if not self._device.is_tuner(self._source_code):
            return None
        values = self.coordinator.data.values
        if station := self._dab_value("dab_station"):
            return station
        if values.get("tuner_station"):
            return str(values["tuner_station"])
        names = values.get("tuner_preset_names")
        preset = values.get("tuner_preset")
        if isinstance(names, dict) and preset and names.get(preset):
            return str(names[preset])
        frequency = values.get("tuner_frequency")
        if not isinstance(frequency, int) or frequency <= 0:
            return None
        return frequency_label(frequency)

    def _dab_value(self, key: str) -> str | None:
        """A DAB detail while the tuner plays on DAB (profile netaudio.dab)."""

        if not self._device.is_tuner(self._source_code):
            return None
        values = self.coordinator.data.values
        if values.get("tuner_band") != "DAB" or not values.get(key):
            return None
        return str(values[key])

    @property
    def media_content_id(self) -> str | None:
        """The recalled tuner preset, as the browser names it."""

        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_CONTENT_ID)
        if not self._device.is_tuner(self._source_code):
            return None
        preset = self.coordinator.data.values.get("tuner_preset")
        return f"{_TUNER_PRESET}{preset}" if preset else None

    @property
    def media_content_type(self) -> str | None:
        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_CONTENT_TYPE)
        now = self._now_playing
        if now and now.active:
            # A radio station is a channel, the rest music.
            return MediaType.CHANNEL if now.media_type == "station" else MediaType.MUSIC
        return MediaType.CHANNEL if self._tuner_title else None

    @property
    def media_image_url(self) -> str | None:
        if (picture := self._linked_attr(ATTR_ENTITY_PICTURE)) is not None:
            # Already served through Home Assistant's own image proxy.
            return str(picture)
        now = self._now_playing
        if now and now.active and now.image_url:
            return now.image_url
        return self._device.media_art_url() if now is not None else None

    @property
    def _artwork_kind(self) -> str | None:
        """The kind of artwork to show for an input without cover art."""

        if not self._zone_state.power or self.media_image_url:
            return None
        return artwork.kind_for_icon(self.icon)

    @property
    def media_image_hash(self) -> str | None:
        if kind := self._artwork_kind:
            return f"artwork-{kind}-{artwork.VERSION}"
        return super().media_image_hash

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """The cover, or else the artwork of the input (served by the image proxy)."""

        if kind := self._artwork_kind:
            return artwork.svg(kind).encode(), "image/svg+xml"
        return await super().async_get_media_image()

    @property
    def media_title(self) -> str | None:
        """The track, the station, or else the input that plays."""

        if title := self._linked_attr(ATTR_MEDIA_TITLE):
            # A linked player without a title shows the input, as without one.
            return str(title)
        now = self._now_playing
        if now and now.active:
            return now.title
        if tuner := self._tuner_title:
            return tuner
        source = self._source_code
        if not self._zone_state.power or not source:
            return None
        return choices.source_display(self._device.discovery, self._entry_options, source)

    @property
    def media_artist(self) -> str | None:
        """The artist, or else the main zone's sound mode under the input."""

        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_ARTIST)
        now = self._now_playing
        if now and now.active:
            return now.artist
        if not self._zone_state.power:
            return None
        return self._dab_value("dab_programme_type") or self.sound_mode

    @property
    def media_album_name(self) -> str | None:
        """The album, or else the signal of an input: decoder and sample rate.

        Only for inputs: on a network source the album is the album.
        """

        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_ALBUM_NAME)
        now = self._now_playing
        if now and now.active:
            return now.album
        if ensemble := self._dab_value("dab_ensemble"):
            return ensemble
        if not self._zone.is_main or not self._zone_state.power or self._tuner_title:
            return None
        readonly = self.coordinator.data.readonly
        parts = [
            str(value).strip()
            for value in (readonly.get("decoder"), _sample_rate(readonly.get("sample_rate")))
            if value
        ]
        return " · ".join(parts) or None

    @property
    def media_channel(self) -> str | None:
        """The radio station: over HEOS, or the tuner's station or frequency."""

        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_CHANNEL)
        now = self._now_playing
        if now and now.active and now.station:
            return now.station
        return self._tuner_title

    @property
    def app_name(self) -> str | None:
        """The HEOS music source it plays from (TuneIn, Spotify, a media server)."""

        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_APP_NAME)
        now = self._now_playing
        return now.service if now and now.active else None

    @property
    def media_album_artist(self) -> str | None:
        return self._linked_attr(ATTR_MEDIA_ALBUM_ARTIST)  # type: ignore[no-any-return]

    @property
    def media_track(self) -> int | None:
        return self._linked_attr(ATTR_MEDIA_TRACK)  # type: ignore[no-any-return]

    @property
    def media_series_title(self) -> str | None:
        return self._linked_attr(ATTR_MEDIA_SERIES_TITLE)  # type: ignore[no-any-return]

    @property
    def media_season(self) -> str | None:
        return self._linked_attr(ATTR_MEDIA_SEASON)  # type: ignore[no-any-return]

    @property
    def media_episode(self) -> str | None:
        return self._linked_attr(ATTR_MEDIA_EPISODE)  # type: ignore[no-any-return]

    @property
    def media_playlist(self) -> str | None:
        return self._linked_attr(ATTR_MEDIA_PLAYLIST)  # type: ignore[no-any-return]

    @property
    def app_id(self) -> str | None:
        return self._linked_attr(ATTR_APP_ID)  # type: ignore[no-any-return]

    @property
    def entity_picture(self) -> str | None:
        """The linked player's artwork as it is, already behind Home Assistant's proxy."""

        if (picture := self._linked_attr(ATTR_ENTITY_PICTURE)) is not None:
            return str(picture)
        return super().entity_picture

    @property
    def media_position(self) -> int | None:
        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_POSITION)
        now = self._now_playing
        if now and now.active and now.position is not None:
            return int(now.position)
        return None

    @property
    def media_duration(self) -> int | None:
        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_DURATION)
        now = self._now_playing
        if now and now.active and now.duration:
            return int(now.duration)
        return None

    @property
    def media_position_updated_at(self) -> datetime | None:
        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_POSITION_UPDATED_AT)
        now = self._now_playing
        if now and now.active and now.position_at is not None:
            return dt_util.utc_from_timestamp(now.position_at)
        return None

    @property
    def repeat(self) -> RepeatMode | None:
        if (linked := self._linked_media) is not None:
            value = linked.attributes.get(ATTR_MEDIA_REPEAT)
            return RepeatMode(value) if value in tuple(RepeatMode) else None
        now = self._now_playing
        if now is None or now.repeat is None:
            return None
        return _REPEAT_FROM_HEOS.get(now.repeat)

    @property
    def shuffle(self) -> bool | None:
        if (linked := self._linked_media) is not None:
            return linked.attributes.get(ATTR_MEDIA_SHUFFLE)
        now = self._now_playing
        return now.shuffle if now is not None else None

    # Commands -------------------------------------------------------------

    @receiver_action
    async def async_turn_on(self) -> None:
        # Switched on during a fade before off: it stays on.
        self._stop_fading_off()
        if not self._reachable and self._turn_on_action:
            _LOGGER.debug("%s is unreachable; running the turn-on automation", self.entity_id)
            await self._turn_on_action.async_run(self.hass, self._context)
            return
        await self._device.async_set_power(self._zone.id, True)
        target = _volume.zone_options(self._entry_options, self._zone.id).turn_on_db
        entry = self.coordinator.config_entry
        if target is not None and entry is not None:
            entry.async_create_background_task(
                self.hass,
                self._apply_turn_on_volume(target),
                f"denonavr_plus turn-on volume {self._zone.id}",
            )

    async def _apply_turn_on_volume(self, db: float) -> None:
        """Set the turn-on volume once the zone reports that it is on."""

        if not await async_wait_for(lambda: bool(self._zone_state.power), TURN_ON_WAIT, 0.25):
            _LOGGER.debug("Zone %s did not report on; turn-on volume skipped", self._zone.id)
            return
        await asyncio.sleep(TURN_ON_SETTLE)
        raw = _volume.clamp_raw(
            self._device, self._zone.id, self._device.volume_reference + db, self._entry_options
        )
        try:
            await self._device.async_set_volume_raw(self._zone.id, raw)
        except CommandNotSent:
            # A background task: the receiver went away again; nothing to report to.
            _LOGGER.debug("Zone %s turn-on volume not sent; receiver unreachable", self._zone.id)

    @receiver_action
    async def async_turn_off(self) -> None:
        # A fade that runs (a second off, a sleep fade) hands on the volume
        # to bring back later (media_player_fade.py).
        before = self._fade_before()
        self._cancel_volume_ramp()
        self._announcement.cancel()
        if not self._reachable:
            # Shown as off already (only with a turn-on automation): an
            # automation that switches everything off must not fail here.
            return
        whole = bool(self._zone.is_main and self._entry_options.get(choices.OPT_MAIN_OFF_STANDBY))
        if self._start_fade(self._fade_seconds(), lambda: self._async_switch_off(whole), before):
            # Off once the fade has run (media_player_fade.py).
            return
        if before is not None and (volume := self._zone_state.volume_raw) is not None:
            # Off in the middle of a fade: it starts where the fade got to.
            self._remember_fade(before, volume)
        await self._async_switch_off(whole)

    async def _async_switch_off(self, whole: bool) -> None:
        left = self._linked_left_playing(whole)
        if whole:
            # The whole receiver: no other zone keeps playing.
            await self._device.async_set_system_power(False)
        else:
            await self._device.async_set_power(self._zone.id, False)
        for state in left:
            await self._async_pause_left(state)

    @receiver_action
    async def async_set_volume_level(self, volume: float) -> None:
        self._cancel_volume_ramp()
        raw = _volume.raw_from_level(self._device, self._zone.id, volume, self._entry_options)
        if self._jump_ramp(raw):
            # Too far up at once: a ramp (media_player_fade.py).
            return
        await self._device.async_set_volume_raw(self._zone.id, raw)

    @receiver_action
    async def async_volume_up(self) -> None:
        self._cancel_volume_ramp()
        if await self._step_by_option(up=True):
            return
        current = self._zone_state.volume_raw
        ceiling = _volume.ceiling_raw(self._device, self._zone.id, self._entry_options)
        if current is not None and current + self._device.zone_volume_step(self._zone.id) > ceiling:
            # At the zone's limit: never step past it.
            await self._device.async_set_volume_raw(self._zone.id, ceiling)
        elif self._zone.is_main:
            await self._device.async_volume_step(self._zone.id, up=True)
        else:
            await self._step_zone_volume(up=True)

    @receiver_action
    async def async_volume_down(self) -> None:
        self._cancel_volume_ramp()
        if await self._step_by_option(up=False):
            return
        if self._zone.is_main:
            await self._device.async_volume_step(self._zone.id, up=False)
        else:
            # Additional zones have no dedicated up/down command, so step by one
            # device volume step on the raw scale.
            await self._step_zone_volume(up=False)

    async def _step_by_option(self, up: bool) -> bool:
        """Step by the zone's step from the options, if one is set (and known volume)."""

        step = _volume.zone_options(self._entry_options, self._zone.id).step_db
        current = self._zone_state.volume_raw
        if step is None or current is None:
            return False
        raw = _volume.clamp_raw(
            self._device, self._zone.id, current + step if up else current - step, self._entry_options
        )
        await self._device.async_set_volume_raw(self._zone.id, raw)
        return True

    async def _step_zone_volume(self, up: bool) -> None:
        current = self._zone_state.volume_raw
        if current is None:
            return
        step = self._device.zone_volume_step(self._zone.id)
        raw = _volume.clamp_raw(
            self._device, self._zone.id, current + step if up else current - step, self._entry_options
        )
        await self._device.async_set_volume_raw(self._zone.id, raw)

    @receiver_action
    async def async_mute_volume(self, mute: bool) -> None:
        await self._device.async_set_mute(self._zone.id, mute)

    def _source_target(self, source: str) -> tuple[str | None, Any, Any, Any]:
        """What a source name means: an input code, a quick select, a favorite
        station or a HEOS favorite; raises when it is none of them."""

        code = choices.source_code_for(self._device.discovery, self._entry_options, source)
        key = choices.normalized(source)
        if code is None and not self._zone.is_main and key == choices.normalized(FOLLOW_MAIN):
            code = FOLLOW_MAIN
        quick = _named(self._quick_select_sources(), key) if code is None else None
        station = (
            _named(self._favorite_station_sources(), key) if code is None and quick is None else None
        )
        heos = self._device.heos
        favorite = (
            _named(self._favorite_sources(), key)
            if code is None and quick is None and station is None
            else None
        )
        if code is None and quick is None and station is None and (favorite is None or heos is None):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_source",
                translation_placeholders={
                    "model": self._model_name,
                    "source": source,
                    "options": ", ".join(self.source_list),
                },
            )
        return code, quick, station, favorite

    @receiver_action
    async def async_select_source(self, source: str) -> None:
        code, quick, station, favorite = self._source_target(source)
        # A source chosen during a fade before off: the zone stays on.
        self._stop_fading_off()
        heos = self._device.heos
        if code is None or not self._input_in_standby:
            await self._ensure_on()
        if quick is not None:
            await self._device.async_select_quick_select(quick)
            return
        if station is not None:
            await self._device.async_select_favorite_station(station)
            return
        if favorite is not None and heos is not None:
            await heos_media.async_play(heos, f"heos_favorite/{favorite}", None)
            return
        assert code is not None
        try:
            await self._device.async_choose_source(self._zone.id, code)
        except SourceNotTaken:
            self._hide_source_later(code)
            raise

    @property
    def _input_in_standby(self) -> bool:
        """The main zone is off and takes an input without turning on (option).

        Only inputs: a quick select, a favorite station or a HEOS favorite
        plays, so it turns on.
        """

        return (
            self._zone.is_main
            and not self._zone_state.power
            and bool(self._entry_options.get(choices.OPT_SOURCE_IN_STANDBY, False))
        )

    @property
    def _model_name(self) -> str:
        return self._device.discovery.device.model_name or "Denon AVR"

    @callback
    def _hide_source_later(self, code: str) -> None:
        """Take a refused source out of the zone's list for good, unless it comes after all.

        Only when the zone was on: one that is waking up drops commands. And
        only after a grace time: a late echo (slow HDMI or CEC switching, a
        busy link) shows the zone took it after all.
        """

        zone_id = self._zone.id
        if not self.coordinator.data.zone(zone_id).power:
            return

        @callback
        def _decide(_now: Any) -> None:
            if code in self._device.refused_sources(zone_id):
                self._hide_source(code)

        self.async_on_remove(async_call_later(self.hass, SOURCE_REFUSAL_GRACE, _decide))

    def _hide_source(self, code: str) -> None:
        """Take a source the zone refused out of its list, for good.

        Under Configure → Sources, where it can be put back.
        """

        entry = self.coordinator.config_entry
        if entry is None:
            return
        selection = dict(entry.options.get(choices.OPT_SOURCES) or {})
        chosen = selection.get(self._zone.id) or [
            source.code for source in self._device.discovery.visible_sources()
        ]
        selection[self._zone.id] = [item for item in chosen if item != code]
        markers.update_options(self.hass, entry, changes={choices.OPT_SOURCES: selection})

    def _sound_mode_for(self, sound_mode: str) -> str | None:
        """The receiver's mode a name stands for, or None."""

        # The names the list shows first, so a name chooses what the list
        # shows under it; then every name and token the receiver knows.
        mode = choices.match_mode(sound_mode, self._shown_sound_modes()) or choices.sound_mode_match(
            self._entry_options, sound_mode, self._known_sound_modes(), self._readable()
        )
        if mode is None and sound_mode.isupper():
            # In capitals: the receiver's own token (MSDOLBY ATMOS), as before.
            mode = sound_mode
        return mode

    def shown_sound_mode(self, sound_mode: str) -> str:
        """The name the list shows for what a name chooses (the name itself if none)."""

        mode = self._sound_mode_for(sound_mode)
        return self._shown_sound_modes().get(mode, mode) if mode else sound_mode

    @receiver_action
    async def async_select_sound_mode(self, sound_mode: str) -> None:
        mode = self._sound_mode_for(sound_mode)
        if mode is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_sound_mode",
                translation_placeholders={
                    "model": self._model_name,
                    "sound_mode": sound_mode,
                    "options": ", ".join(self.sound_mode_list or []),
                },
            )
        await self._ensure_on()
        await self._device.async_select_sound_mode(mode)

    def _known_sound_modes(self) -> list[str]:
        """Every mode name and token a sound mode may be chosen by.

        The lists the receiver gave and the modes the profile knows, whose
        tokens older automations may use; the lists depend on the signal.
        """

        discovery, profile = self._device.discovery, self._device.profile
        return [
            *discovery.all_sound_modes,
            *discovery.current_sound_modes,
            *self._device.fallback_sound_modes,
            *profile.listed_sound_modes,
            *profile.listed_sound_modes.values(),
            *profile.sound_mode_wire_overrides,
            *profile.sound_mode_wire_overrides.values(),
        ]

    @receiver_action
    async def async_media_play(self) -> None:
        if await self._async_call_linked(SERVICE_MEDIA_PLAY):
            return
        await self._device.async_media_play()

    @receiver_action
    async def async_media_pause(self) -> None:
        if await self._async_call_linked(SERVICE_MEDIA_PAUSE):
            return
        await self._device.async_media_pause()

    @receiver_action
    async def async_media_stop(self) -> None:
        if await self._async_call_linked(SERVICE_MEDIA_STOP):
            return
        await self._device.async_media_stop()

    @receiver_action
    async def async_media_next_track(self) -> None:
        if await self._async_call_linked(SERVICE_MEDIA_NEXT_TRACK):
            return
        if self._device.is_tuner(self._source_code):
            await self._device.async_tuner_preset_step(up=True)
            return
        await self._device.async_media_next()

    @receiver_action
    async def async_media_previous_track(self) -> None:
        if await self._async_call_linked(SERVICE_MEDIA_PREVIOUS_TRACK):
            return
        if self._device.is_tuner(self._source_code):
            await self._device.async_tuner_preset_step(up=False)
            return
        await self._device.async_media_previous()

    async def async_media_seek(self, position: float) -> None:
        """Only offered while a linked player that can seek plays."""

        if not await self._async_call_linked(
            SERVICE_MEDIA_SEEK, {ATTR_MEDIA_SEEK_POSITION: position}
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_linked_player",
                translation_placeholders={"entity": self.entity_id},
            )

    # Media browser and play_media (main zone) -----------------------------

    # The linked players' media ---------------------------------------------

    # Media classes give each kind its own icon in the browser: a quick select
    # a playlist, an input a channel, a tuner preset music.

    @property
    def _model(self) -> str:
        return self._device.discovery.device.model_name or "receiver"

    # Why no sound? (action) ----------------------------------------------------

    async def async_why_no_sound(
        self, fix: bool, language: str | None = None
    ) -> list[dict[str, Any]]:
        """What may keep this zone silent, and, with fix, what was put right."""

        return await no_sound.async_check(
            self.hass, self.coordinator, self._zone.id, self._entry_options, fix=fix, language=language
        )

    async def async_setup_report(self) -> dict[str, Any]:
        """The receiver's speaker and room setup, with a readable text (104)."""

        found = setup_report.report(self._device)
        return {"report": found, "text": setup_report.text(found)}

    async def async_picture_check(self, language: str | None = None) -> list[dict[str, Any]]:
        """Whether the picture leaves the receiver as it arrives (one video path)."""

        return await picture_check.async_check(
            self.hass, self.coordinator, self._entry_options, language=language
        )

    @property
    def zone_id(self) -> str:
        """The zone this player is (main, zone2, zone3)."""

        return self._zone.id

    @property
    def zone_activities(self) -> list[activities.Activity]:
        """This zone's activities."""

        return activities.activities(self._entry_options, self._zone.id)

    def activity(self, name: str) -> activities.Activity | None:
        """One of this zone's activities by its name, case and spaces ignored."""

        return activities.find(self._entry_options, name, self._zone.id)

    @receiver_action
    async def async_start_activity(self, name: str, context: Context | None = None) -> None:
        """Start one of this zone's activities by its name (denonavr_plus.start_activity)."""

        activity = self.activity(name)
        if activity is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_activity",
                translation_placeholders={
                    "activity": name,
                    "options": ", ".join(
                        item.name for item in activities.activities(self._entry_options, self._zone.id)
                    ),
                },
            )
        await activities.async_start(self.hass, self.coordinator, activity, context or self._context)

    # Volume ramp (action) ------------------------------------------------------

    # Snapshot and restore (actions) -------------------------------------------

    def take_snapshot(self) -> None:
        """Keep what the zone does now (denonavr_plus.snapshot)."""

        self._snapshot = self._device.zone_snapshot(self._zone.id)

    async def async_restore_snapshot(self) -> None:
        """Put the zone back as the last snapshot found it (denonavr_plus.restore)."""

        self._cancel_volume_ramp()
        if self._snapshot is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_snapshot",
                translation_placeholders={"entity": self.entity_id or self._zone.id},
            )
        try:
            await self._device.async_restore(self._zone.id, self._snapshot)
        except CommandNotSent as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="receiver_unreachable",
                translation_placeholders={"model": self._model},
            ) from err

    # Announcements -----------------------------------------------------------

    async def _async_announce(self, media_id: str, extra: dict[str, Any]) -> None:
        """Play an announcement, then put the zone back as it was.

        The zone's power, input, volume and mute are kept before; the
        announcement plays over HEOS at the announcement volume (the
        `volume` of the call's extra data, 0 to 1, or the option), and once
        it has played they are restored in the background. A second
        announcement before then keeps the first snapshot.
        """

        if self._device.heos is not None and self._fading_off:
            # Going off anyway: off now, so the announcement puts it back off.
            await self._async_off_now()
        self._cancel_volume_ramp()

        if self._device.heos is None:
            # Nothing would play: say so before switching anything.
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="heos_unavailable",
                translation_placeholders={"model": self._model},
            )

        async def play() -> None:
            url = media_id
            if media_source.is_media_source_id(url):
                item = await media_source.async_resolve_media(self.hass, url, self.entity_id)
                url = item.url
            if self._zone.is_main and (bell := chime.url(self.hass, self._entry_options)):
                # The chime first (138), the announcement once it has played;
                # a chime that cannot play holds nothing up.
                was_playing = self.coordinator.data.now_playing.state == "play"
                try:
                    await self._async_play_url(bell)
                except (HomeAssistantError, CommandNotSent) as err:
                    _LOGGER.debug("The chime could not play: %s", err)
                else:
                    await chime.async_wait_played(self.coordinator, was_playing)
            await self._async_play_url(url)

        await self._announcement.async_play(
            self._ensure_on, lambda: self._announce_volume(extra), play
        )

    def _announce_volume(self, extra: dict[str, Any]) -> float | None:
        level = extra.get("volume")
        if isinstance(level, (int, float)) and 0 <= level <= 1:
            return _volume.raw_from_level(self._device, self._zone.id, float(level), self._entry_options)
        announce_db = _volume.zone_options(self._entry_options, self._zone.id).announce_db
        if announce_db is None:
            return None
        return _volume.clamp_raw(
            self._device,
            self._zone.id,
            self._device.volume_reference + announce_db,
            self._entry_options,
        )

    async def _ensure_on(self) -> None:
        """Turn the zone on and wait until it reports so.

        A receiver in standby ignores a quick select, a source or a preset.
        """

        await _volume.async_zone_on(
            self._device, self._zone.id, self._entry_options, TURN_ON_WAIT, TURN_ON_SETTLE
        )

    # Zones as a group: a zone joins the main zone by playing its source ----

    @property
    def _follows_main(self) -> bool:
        return (
            not self._zone.is_main
            and bool(self._zone_state.power)
            and self._zone_state.source == FOLLOW_MAIN
        )

    @property
    def group_members(self) -> list[str] | None:
        """The main zone first, then the zones that play its source."""

        if len(self._players) < 2 or self.entity_id is None:
            return None
        main = self._players.get("main")
        followers = [player for player in self._players.values() if player._follows_main]
        if main is None or main.entity_id is None or not (self._zone.is_main or self._follows_main):
            return [self.entity_id]
        if not followers:
            return [main.entity_id]
        return [main.entity_id] + [player.entity_id for player in followers if player.entity_id]

    @receiver_action
    async def async_join_players(self, group_members: list[str]) -> None:
        """Let the receiver's other zones play the main zone's source."""

        model = self._device.discovery.device.model_name or "receiver"
        members = []
        for entity in group_members:
            if entity == self.entity_id:
                continue
            player = next(
                (item for item in self._players.values() if item.entity_id == entity), None
            )
            if player is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="join_other_device",
                    translation_placeholders={"entity": entity, "model": model},
                )
            members.append(player)
        if members and not self._zone.is_main:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="join_only_main",
                translation_placeholders={"model": model},
            )
        await self._ensure_on()
        for player in members:
            await player._ensure_on()
            await self._device.async_select_source(player._zone.id, FOLLOW_MAIN)

    @receiver_action
    async def async_unjoin_player(self) -> None:
        """A zone keeps the main zone's input but no longer follows it.

        Unjoining the main zone lets every zone go.
        """

        leaving = (
            [player for player in self._players.values() if player._follows_main]
            if self._zone.is_main
            else [self] if self._follows_main else []
        )
        # Unknown before the main zone first reports its input: nothing to switch to.
        if source := self.coordinator.data.zone("main").source:
            for player in leaving:
                await self._device.async_select_source(player._zone.id, source)

    @receiver_action
    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        if await self._async_call_linked(SERVICE_REPEAT_SET, {ATTR_MEDIA_REPEAT: repeat}):
            return
        await self._device.async_media_repeat(_REPEAT_TO_HEOS[repeat])

    @receiver_action
    async def async_set_shuffle(self, shuffle: bool) -> None:
        if await self._async_call_linked(SERVICE_SHUFFLE_SET, {ATTR_MEDIA_SHUFFLE: shuffle}):
            return
        await self._device.async_media_shuffle(shuffle)


#: Sample rates some receivers report as bare digits (an AVR-X2600H sends
#: SSINFAISFSV 441 for 44.1 kHz).
_BARE_RATES = {"32": "32", "441": "44.1", "48": "48", "882": "88.2", "96": "96", "1764": "176.4", "192": "192"}


def _sample_rate(token: object) -> str | None:
    """'48K' -> '48 kHz', '44.1K' or '441' -> '44.1 kHz'; other tokens as they are."""

    if not isinstance(token, str) or not token.strip():
        return None
    token = token.strip()
    if token.upper().endswith("K") and token[:-1].replace(".", "", 1).isdigit():
        return f"{token[:-1]} kHz"
    if token in _BARE_RATES:
        return f"{_BARE_RATES[token]} kHz"
    return token


def _named(named: dict[str, int], key: str) -> int | None:
    """The number of the entry whose name matches `key` (normalized)."""

    return next((number for name, number in named.items() if choices.normalized(name) == key), None)
