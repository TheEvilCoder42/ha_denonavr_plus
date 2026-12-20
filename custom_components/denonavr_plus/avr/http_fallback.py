"""The HTTP part of DenonAvrDevice: the safety net poll and telnet's stand-in.

With telnet connected the poll only confirms that the receiver answers
(which tells a blocked telnet port apart from a receiver that is off). With
telnet down it keeps power, volume, mute and source of every zone, and on
receivers that have AppCommand(0300).xml the sound mode and the settings
avr/appcommand.py lists, so these entities stay usable.
"""

from __future__ import annotations

import asyncio
import logging

from . import appcommand
from .device_base import DeviceBase

# After a command sent over HTTP (telnet down) nothing is pushed back, so the
# zone status is read again once the receiver has had a moment to apply it.
_HTTP_COMMAND_SETTLE = 0.5
# A burst of commands (a slider, volume steps) is read once it pauses, but no
# later than this after its first command.
_HTTP_COMMAND_FOLD_MAX = 2.0
# The subwoofer output and LFE follow a new input or sound mode only 1.9 to
# 3.2 s later (AVR-X1700H), so such a command is read once more after this.
_HTTP_MODE_SETTLE = 5.0
_MODE_COMMANDS = ("SI", "MS")

_LOGGER = logging.getLogger(__name__)


class HttpFallbackMixin(DeviceBase):
    """The goform poll and the values read over HTTP while telnet is down."""

    async def async_poll(self) -> None:
        """HTTP reconciliation poll, used by the coordinator as a safety net.

        When telnet is connected this only confirms reachability. When telnet is
        down it recovers the zones' power, volume, mute and source, so the media
        players stay usable over HTTP.
        """

        status = await self._goform.async_get_status(self._zone_status_path(1))
        self._http_reachable = status is not None
        if status is None:
            # HTTP unreachable; rely on the telnet availability signal.
            return
        # The volume display mode (Absolute/Relative) is only exposed over HTTP,
        # so always capture it, even while telnet is the source for everything else.
        display = status.get("volume_display")
        if display is not None and display != self._state.volume_display:
            self._state.volume_display = str(display)
            self._schedule_update()
        if not self._telnet.connected:
            self._apply_http_status(self._main_zone_id(), status)
            zones = await self._async_read_app_commands()
            await self._poll_additional_zones(zones)
            self._schedule_update()

    @property
    def http_values(self) -> frozenset[str]:
        """The values read over HTTP while telnet is down (avr/appcommand.py)."""

        return frozenset(self._http_values)

    async def _async_read_app_commands(self) -> dict[int, dict[str, object]]:
        """Read the sound mode, the settings and the zones over AppCommand(0300).xml.

        Only while telnet is down, and only on receivers whose level has the
        page; a receiver that does not answer is simply not read. Returns
        each zone's status by its number, empty when the page was not read.
        """

        level = self._discovery.device.comm_api_version
        if self._telnet.connected or level is None or level < appcommand.STATUS_FROM:
            return {}
        # The poll and a read after a command can come due together; one
        # request at a time, as the receiver answers them.
        async with self._http_read_lock:
            return await self._async_post_app_commands(level)

    async def _async_post_app_commands(self, level: int) -> dict[int, dict[str, object]]:
        status, setup = appcommand.STATUS_PATH, appcommand.SETUP_PATH
        zones: dict[int, dict[str, object]] = {}
        if status in self._http_short_pages:
            values = await self._async_post_getters(status, appcommand.STATUS_FALLBACK)
        else:
            answer = await self._goform.async_post(status, appcommand.STATUS_REQUEST)
            values, zones = appcommand.parse_status(answer)
            if appcommand.answered_short(answer, appcommand.STATUS_COUNT):
                values = await self._async_fall_back(status, appcommand.STATUS_FALLBACK)
        self._apply_http_values(appcommand.STATUS_KEYS, values)
        if level < appcommand.SETUP_FROM:
            return zones
        if setup in self._http_short_pages:
            values = await self._async_post_getters(setup, appcommand.SETUP_FALLBACK)
        else:
            answer = await self._goform.async_post(setup, appcommand.SETUP_REQUEST)
            values = appcommand.parse(appcommand.SETUP_GETTERS, answer)
            if appcommand.answered_short(answer, len(appcommand.SETUP_GETTERS)):
                values = await self._async_fall_back(setup, appcommand.SETUP_FALLBACK)
        self._apply_http_values(appcommand.keys(appcommand.SETUP_GETTERS), values)
        return zones

    async def _async_fall_back(
        self, path: str, getters: tuple[appcommand.Getter, ...]
    ) -> dict[str, object]:
        """Ask this page only its fallback getters, from this read until a restart."""

        _LOGGER.debug("%s answered short; asking it only its fallback getters", path)
        self._http_short_pages.add(path)
        return await self._async_post_getters(path, getters)

    async def _async_post_getters(
        self, path: str, getters: tuple[appcommand.Getter, ...]
    ) -> dict[str, object]:
        body = appcommand.request([getter.cmd for getter in getters])
        return appcommand.parse(getters, await self._goform.async_post(path, body))

    def _apply_http_values(self, keys: frozenset[str], values: dict[str, object]) -> None:
        """Take one page's values; a value it no longer reports is no longer known.

        Tone control off the list (Direct, say) leaves bass and treble
        unknown instead of showing what they were. Telnet may have come back
        while the page was read: then telnet's values stand.
        """

        if self._telnet.connected:
            return
        for key in keys - values.keys():
            if key in self._http_values:
                self._state.values.pop(key, None)
                self._http_values.discard(key)
        self._state.values.update(values)
        self._http_values.update(values)

    def _zone_status_path(self, index: int) -> str:
        """The StatusLite page of a zone (1 is the main zone)."""

        zones = self._profile.zones
        if index == 1:
            return str(
                zones.get(
                    "status_lite_main", "/goform/formMainZone_MainZoneXmlStatusLite.xml"
                )
            )
        template = zones.get(
            "status_lite_additional",
            "/goform/formZone{index}_Zone{index}XmlStatusLite.xml",
        )
        return str(template).format(index=index)

    async def _poll_additional_zones(self, read: dict[int, dict[str, object]]) -> None:
        """Take every zone but the main one from the AppCommand read.

        A zone that read lacks comes from its StatusLite page instead.
        """

        for zone in self._discovery.zones:
            if zone.is_main:
                continue
            status = read.get(zone.index) or await self._goform.async_get_status(
                self._zone_status_path(zone.index)
            )
            if status is not None:
                self._apply_http_status(zone.id, status)

    def _read_after_http_command(self, command: str) -> None:
        """Read again once the receiver has applied a command sent over HTTP.

        Commands in quick succession share one read, 0.5 s after the last of
        them and at most 2 s after the first. An input or sound mode change is
        read a second time once the settings that follow it have settled; a
        later command does not move that read.
        """

        loop = asyncio.get_running_loop()
        now = loop.time()
        waiting = self._http_reads.get(_HTTP_COMMAND_SETTLE)
        if waiting is None:
            self._http_burst_since = now
        elif now + _HTTP_COMMAND_SETTLE - self._http_burst_since <= _HTTP_COMMAND_FOLD_MAX:
            waiting.cancel()
            waiting = None
        if waiting is None:
            self._http_reads[_HTTP_COMMAND_SETTLE] = loop.call_later(
                _HTTP_COMMAND_SETTLE, self._start_http_read, _HTTP_COMMAND_SETTLE
            )
        if command[:2].upper() in _MODE_COMMANDS and _HTTP_MODE_SETTLE not in self._http_reads:
            self._http_reads[_HTTP_MODE_SETTLE] = loop.call_later(
                _HTTP_MODE_SETTLE, self._start_http_read, _HTTP_MODE_SETTLE
            )

    def _start_http_read(self, delay: float) -> None:
        self._http_reads.pop(delay, None)
        self._create_task(self._refresh_after_http_command())

    async def _refresh_after_http_command(self) -> None:
        """Read the zones and settings again after a command sent over HTTP.

        Telnet may be back by the time the read is due: then its values stand.
        """

        if self._telnet.connected:
            return
        status = await self._goform.async_get_status(self._zone_status_path(1))
        if status is not None:
            self._apply_http_status(self._main_zone_id(), status)
        zones = await self._async_read_app_commands()
        await self._poll_additional_zones(zones)
        self._schedule_update()

    def _apply_http_status(self, zone_id: str, status: dict[str, object]) -> None:
        """Apply a parsed StatusLite snapshot to a zone (fallback path)."""

        zone = self._state.zone(zone_id)
        if "power" in status:
            zone.power = bool(status["power"])
        if "muted" in status:
            zone.muted = bool(status["muted"])
        if "source" in status:
            zone.source = str(status["source"])
        if "volume_db" in status:
            zone.volume_raw = self._profile.volume_reference + float(
                status["volume_db"]  # type: ignore[arg-type]
            )
