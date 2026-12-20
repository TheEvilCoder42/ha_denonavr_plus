"""The media part of DenonAvrDevice: now playing and the transport buttons.

Receivers with HEOS report now playing and take play, pause and skip over
the HEOS channel; older ones (AVR-X2000) only over telnet (NSE lines, asked
every few seconds while a network source plays, and the NS commands).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from .models import (
    NowPlaying,
)
from .profile import (
    OLDER,
)
from .errors import CommandNotSent
from .transport import (
    HeosClient,
)
from .device_base import DeviceBase

_LOGGER = logging.getLogger(__name__)

#: How often the now playing list and the tuner are asked while they play.
MEDIA_POLL_INTERVAL = 5.0


class MediaMixin(DeviceBase):
    """Now playing, album art and transport over HEOS or telnet."""

    @property
    def telnet_media(self) -> bool:
        """Now playing and transport over telnet: receivers without HEOS (port 80)."""

        return self._profile.variant == OLDER

    @property
    def transport_available(self) -> bool:
        """Whether play, pause and skip can reach the network player."""

        return self.telnet_media or self.heos is not None

    def media_art_url(self) -> str | None:
        """The cover of what plays, on receivers without HEOS (changes with the track)."""

        now = self._state.now_playing
        path = self._profile.netaudio.get("art_path")
        if not (self.telnet_media and path and now.active):
            return None
        stamp = abs(hash((now.title, now.artist, now.album)))
        return f"http://{self._host}:{self._http_port or 80}{path}?{stamp}"

    async def _media_loop(self) -> None:
        """Ask for now playing (no HEOS) and the tuner while they are the source."""

        while True:
            await asyncio.sleep(MEDIA_POLL_INTERVAL)
            try:
                await self.async_poll_media()
            except Exception as err:  # noqa: BLE001 - a background task must not raise
                _LOGGER.debug("Asking %s for now playing failed: %s", self._host, err)

    async def async_poll_media(self) -> None:
        """One round: NSE for a network source, the tuner queries for the tuner.

        For every zone that is on: zone 2 can play the tuner or the network
        while the main zone plays something else.
        """

        if not self._telnet.connected:
            return
        grammar = self._profile.netaudio
        if not grammar:
            return
        playing = {
            self.zone_source(zone_id)
            for zone_id, zone in self._state.zones.items()
            if zone.power
        }
        network = bool(playing & set(grammar.get("sources", [])))
        if self.telnet_media and not network and self._state.now_playing.state is not None:
            # Off the network source: nothing plays there any more.
            self._state.now_playing = NowPlaying()
            self._schedule_update()
        tuners = set(grammar.get("tuner_sources", []))
        if playing & tuners:
            for query in grammar.get("tuner_queries", []):
                await self._telnet.async_send(query)
            dab = grammar.get("dab", {})
            if dab and self._state.values.get("tuner_band") == dab.get("band"):
                await self._telnet.async_send(dab["query"])
        await self._async_ask_tuner_names(bool(playing & tuners))
        if self.telnet_media and network:
            await self._telnet.async_send(grammar["query"])

    async def _async_ask_tuner_names(self, tuner_plays: bool) -> None:
        """Ask for the tuner presets' names once idle and once while it plays.

        Whether a receiver answers only while the tuner plays is not known: a
        receiver that does not answer at all is asked twice per start.
        """

        names = self._profile.netaudio.get("tuner_preset_names", {})
        tuners = set(self._profile.netaudio.get("tuner_sources", []))
        if (
            not names
            or tuner_plays in self._tuner_names_asked
            or self._state.values.get("tuner_preset_names")
            and not tuner_plays
            or not any(source.code in tuners for source in self._discovery.sources)
        ):
            return
        self._tuner_names_asked.add(tuner_plays)
        await self._telnet.async_send(names["query"])

    # Network media transport: over HEOS, or over telnet (NS9A-NS9E) on
    # receivers without HEOS. No-ops when nothing can take them.
    async def async_media_play(self) -> None:
        if await self._telnet_transport("play", state="play"):
            return
        await self._heos.async_play()

    async def async_media_pause(self) -> None:
        if await self._telnet_transport("pause", state="pause"):
            return
        await self._heos.async_pause()

    async def async_media_stop(self) -> None:
        if await self._telnet_transport("stop", state="stop"):
            return
        await self._heos.async_stop_playback()

    async def async_media_next(self) -> None:
        if await self._telnet_transport("next"):
            return
        await self._heos.async_next()

    async def async_media_previous(self) -> None:
        if await self._telnet_transport("previous"):
            return
        await self._heos.async_previous()

    async def _telnet_transport(self, action: str, state: str | None = None) -> bool:
        """Send a transport command over telnet where there is no HEOS.

        The on-screen list cannot tell play from pause, so the state follows
        the command.
        """

        command = self._profile.netaudio.get("transport", {}).get(action)
        if not (self.telnet_media and command):
            return False
        await self._send(command)
        if state is not None and self._state.now_playing.state is not None:
            self._state.now_playing = replace(self._state.now_playing, state=state)
            self._schedule_update()
        return True

    @property
    def heos(self) -> HeosClient | None:
        """The HEOS connection, where it browses and plays (HEOS receivers)."""

        if not self.heos_enabled or self.telnet_media or not self._heos.connected:
            return None
        return self._heos

    @property
    def heos_player_id(self) -> int | None:
        """The receiver's HEOS player id, once the HEOS connection knows it."""

        return self._heos.player_id if self.heos_enabled else None

    @property
    def heos_connected(self) -> bool:
        """Whether the HEOS connection is up and knows the receiver's player."""

        return self._heos.connected

    @property
    def heos_command_results(self) -> dict[str, dict[str, str]]:
        """The receiver's last answer to each HEOS command sent (for diagnostics)."""

        return dict(self._heos.command_results)

    @property
    def can_play_url(self) -> bool:
        """Whether a URL can be played: over HEOS, not on receivers without it."""

        return self._heos_enabled and not self.telnet_media

    async def async_play_url(self, url: str) -> None:
        """Play a stream URL over HEOS. Raises CommandNotSent if it cannot go out."""

        if not self.can_play_url or not await self._heos.async_play_url(url):
            raise CommandNotSent("unreachable")

    async def async_media_repeat(self, repeat: str) -> None:
        """Repeat off, all or one (HEOS off / on_all / on_one)."""

        await self._heos.async_set_repeat(repeat)

    async def async_media_shuffle(self, shuffle: bool) -> None:
        await self._heos.async_set_shuffle(shuffle)

    @property
    def heos_enabled(self) -> bool:
        """Whether now playing over HEOS is on (a connection option)."""

        return self._heos_enabled
