"""High level device API for the Denon AVR client library.

DenonAvrDevice is the public entry point. It combines the telnet transport, the
HTTP transport, the protocol profile and the parser into a single object that:

* discovers the receiver's identity and capabilities,
* keeps a live AvrState updated from telnet push events,
* resynchronises the full state on every (re)connection,
* exposes high level, profile driven control methods,
* notifies a single callback whenever the state or availability changes.

All command encoding uses the profile, so no wire tokens live in this file.
"""

from __future__ import annotations

import asyncio
from functools import partial
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Any

import aiohttp

from .codec import encode_centered, encode_half_step
from .models import (
    AvrState,
    Discovery,
    KnownAnswers,
    SourceDescriptor,
    ZoneDescriptor,
    ZoneSnapshot,
)
from .generation import generation_of
from .parser import (
    TelnetParser,
)
from .profile import (
    ControlSpec,
    ProtocolProfile,
    load_profile,
)
from . import (
    act,
    appcommand,
    capability_check,
    command_test,
    graphic_eq,
    refusals,
    setup_page,
)
from .speaker_layout import SpeakerLayout
from .discovery import DiscoveryMixin
from .http_fallback import HttpFallbackMixin
from .media import MediaMixin
from .refresh import RefreshMixin
from .tuner import TunerMixin
from .waiting import async_wait_for
from .setup_page import SetupPageController
from .const import (
    CHECK_REPLY_FIRST,
    QUEUE_WAIT_MAX,
    REPLY_COLLECT_FIRST,
    REPLY_COLLECT_QUIET,
)
from .errors import CommandNotSent, SettingNotTaken, SourceNotTaken
from .transport.webconfig import HTTP_PORT as HTTP_SETUP_PORT
from .transport import (
    DEFAULT_PORT,
    GoformClient,
    HeosClient,
    TelnetClient,
    UpnpClient,
    WebConfigClient,
    is_query,
)

_LOGGER = logging.getLogger(__name__)

#: How many times the telnet link went down are kept (diagnostics, repair).
LINK_DROPS = 20

#: How often HEOS is asked for a firmware update (seconds).
FIRMWARE_CHECK_INTERVAL = 12 * 3600
#: Recover audio: how long the receiver stays in standby, and how long it may
#: take to report on again.
RECOVER_STANDBY_TIME = 5.0
RECOVER_ON_WAIT = 20.0
#: A zone's source code meaning "the main zone's source" (Z2SOURCE).
FOLLOW_MAIN = "SOURCE"
#: The pause after turning the main zone on for a setting: an AVR-X2000
#: ignored settings while it was starting up (the command test waits 3 s).
#: Not the pause after PWON the documents ask for (avr/const.py).
MAIN_ZONE_SETTLE = 3.0

#: The FuncName of a favorite station in Deviceinfo.xml, before its number.
FAVORITE_STATION = "Favorite Station"
#: How long the main zone, turned on for a setting, may take to report on.
POWER_ON_WAIT = 15.0

#: How long a zone other than the main zone has to confirm a new source.
ZONE_SOURCE_WAIT = 2.0

# Additional zones move in whole dB (see zone_volume_step).
ZONE_VOLUME_STEP = 1.0
#: How long a setting the receiver may refuse has to come back, first as the
#: echo of the command, then as the answer to its query (avr/refusals.py).
CONFIRM_WAIT = 1.5
#: The next and the previous mode in the receiver's sound mode list, as the
#: knob turns (MSRIGHT, MSLEFT; Denon's 2017 and 2020 documents: "same as
#: right/left turn operation of front knob"; an AVR-X2600H went from Dolby
#: Audio - DD to DD + DSur with MSRIGHT).
SOUND_MODE_STEP = "RIGHT"
SOUND_MODE_STEP_BACK = "LEFT"
#: How long the receiver has to report a sound mode command (MS...).
SOUND_MODE_REPLY = 3.0
#: How many sound mode requests over HTTP the diagnostics keep.
SOUND_MODE_HTTP_KEPT = 16
# How long a SetAudioConfig may take to be answered; the pick does not wait
# for it (an AVR-X2600H gave no answer within 8 s, diagnostics of 2026-12-06).
ACT_SET_WAIT = 30.0
#: How long a mode picked over HTTP takes before the list shows it.
SOUND_MODE_SETTLE = 1.0


def _mode_key(name: str) -> str:
    """A sound mode's name or MS token, reduced so that both spellings compare."""

    key = "".join(name.upper().replace("DOLBY SURROUND", "DSUR").split()).replace("-", "")
    return key.removeprefix("DOLBYAUDIO")

def _steps(start: int, target: int) -> list[str]:
    """The knob turns from one position of the sound mode list to another."""

    if target >= start:
        return [SOUND_MODE_STEP] * (target - start)
    return [SOUND_MODE_STEP_BACK] * (start - target)


class DenonAvrDevice(DiscoveryMixin, RefreshMixin, MediaMixin, TunerMixin, HttpFallbackMixin):
    """Own, dependency light client for a Denon AVR over telnet and HTTP."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        http_port: int | None = None,
        *,
        heos: bool = True,
        http_only: bool = False,
    ) -> None:
        self._host = host
        # Whether to open the HEOS channel for now playing (connection option).
        self._heos_enabled = heos
        # Never open telnet (connection option): discovery skips its telnet
        # questions and the HTTP poll stands in for good.
        self._http_only = http_only
        self._session = session
        # The goform port; None until it is known (detected at the first
        # Deviceinfo read, or given from the stored config entry).
        self._http_port = http_port
        # The setup answers of this receiver, kept to skip asking at the next start.
        self.known_answers: KnownAnswers | None = None
        self._media_task: asyncio.Future[None] | None = None
        self._tuner_names_asked: set[bool] = set()
        self._profile: ProtocolProfile = load_profile()
        self._discovery = Discovery()
        self._state = AvrState()
        self._parser = TelnetParser(self._profile, self._discovery)

        # Each wire protocol is a separate, isolated transport (see transport/):
        # goform HTTP for discovery/poll, UPnP for firmware/serial, and telnet for
        # live control. The length-framed TCP status channel is used only for a
        # one-shot read at discovery (amp assignment).
        self._goform = GoformClient(session, host, http_port or DEFAULT_PORT)
        # The last good Deviceinfo.xml, kept with the snapshot (discovery.py).
        self._device_info_xml = None
        self._upnp = UpnpClient(session, host)
        # Setup-interface config API (HTTPS 10443 or HTTP 11080), used for the manual graphic
        # EQ per-band values, which are not on the telnet channel. The EQ
        # subsystem is encapsulated in its own controller (read/edit/apply),
        # keeping it off this device's transport-orchestration surface.
        self._webconfig = WebConfigClient(session, host)
        self._firmware_update: bool | None = None
        self._firmware_checked_at: float | None = None
        # None until the setup interface was asked for signal information.
        self._signal_supported: bool | None = None
        self._signal_handle: asyncio.TimerHandle | None = None
        self._graphic_eq = graphic_eq.GraphicEqController(
            self._webconfig,
            self._profile.grammar.get("graphic_eq", {}),
            lambda: self._discovery.supports("GraphicEQ"),
            self._schedule_update,
        )
        # Video setup menus that have no telnet token (HDMI setup/CEC, ARC, OSD,
        # 4K signal format, TV format), read/written via the same config API.
        self._video_config = setup_page.SetupPageController(
            self._webconfig,
            self._profile.grammar.get("video_web", {}),
            self._schedule_update,
        )
        # Speaker-setup settings with no telnet token (amp assign), same /ajax
        # config API, different section.
        self._speaker_config = setup_page.SetupPageController(
            self._webconfig,
            self._profile.grammar.get("speakers_web", {}),
            self._schedule_update,
        )
        self._speaker_layout = SpeakerLayout(
            self._speaker_config,
            lambda control_id: self._state.values.get(control_id),
            self.async_set_control,
            self._profile.grammar.get("speakers_web", {}),
        )
        self._telnet = TelnetClient(
            host,
            on_line=self._handle_line,
            on_connected=self._resynchronise,
            on_availability=self._handle_availability,
        )
        # Auxiliary HEOS channel for network now-playing media and album art.
        # Isolated from control: if it never connects, only now-playing is absent.
        self._heos = HeosClient(host, on_update=self._handle_now_playing)

        self._update_callback: Callable[[], None] | None = None
        # Listeners for raw command replies (async_send_command); see there.
        self._reply_listeners: list[Callable[[str], None]] = []
        # Sources a zone other than the main zone did not switch to, per zone,
        # until Home Assistant restarts (Zone 2 plays no HDMI on many models).
        self._refused_sources: dict[str, set[str]] = {}
        # Values read over AppCommand.xml while telnet is down; their entities
        # stay available then. Cleared when telnet is back.
        self._http_values: set[str] = set()
        # The AppCommand pages that answered short, asked only their fallback
        # getters until Home Assistant restarts (avr/appcommand.py).
        self._http_short_pages: set[str] = set()
        # The reads waiting after a command sent over HTTP, by their delay.
        self._http_reads: dict[float, asyncio.TimerHandle] = {}
        # When the first command of the burst the waiting read covers went out.
        self._http_burst_since = 0.0
        self._http_read_lock = asyncio.Lock()
        self._update_handle: asyncio.TimerHandle | None = None
        # Strong references to fire and forget tasks (delayed queries, OPSML
        # refreshes). Without these, asyncio only keeps a weak reference and the
        # task can be garbage collected before it runs.
        self._pending_tasks: set[asyncio.Task[Any]] = set()
        # Data driven coalesced re-query groups (profile 'refresh' section). The
        # receiver does not push some derived state on every relevant change
        # (audio format on a mode change, channel/speaker layout on a mode or
        # source change, the signal dependent sound mode lists), so when a
        # group's trigger prefix arrives its queries are re-sent after a short
        # debounce. Coalescing avoids a query storm when several triggers arrive
        # at once. A group is scheduled at most once until its re-query fires.
        self._refresh_groups = self._profile.refresh_groups
        self._refresh_scheduled: set[str] = set()
        # The trigger prefixes reported since the link came up. The first
        # report of each after connecting is the answer to the resync, not a
        # change: it starts no re-query (an AVR-X2600H otherwise got the sound
        # mode lists five times in its first seconds).
        self._seen_triggers: set[str] = set()
        # The last sound mode requests over HTTP and their answers (diagnostics).
        self._sound_mode_http: deque[dict[str, str | None]] = deque(maxlen=SOUND_MODE_HTTP_KEPT)
        # False once a way to pick a sound mode turned out not to answer:
        # ACT without a soundMode, AppCommand0300 with an empty <rx>.
        self._sound_mode_act = True
        # The in arguments of SetAudioConfig in the receiver's ACT description,
        # read once (None until then).
        self._act_arguments: list[str] | None = None
        # The form of SetAudioConfig that worked: the SDK's sound mode alone,
        # or the whole configuration as hellOS sends it.
        self._act_form = "SDK"
        self._sound_mode_appcommand = True
        # How AppCommand0300.xml is written for the sound mode: compact, or as
        # Denon's AVR Remote app writes it (label, port, app format, agent).
        self._sound_mode_variant: tuple[str, int | None, bool, bool] = ("", None, False, False)
        # The last line of each `on_new_line` prefix of the refresh groups.
        self._last_lines: dict[str, str] = {}
        # When the full sound mode list was last asked for: its END is then
        # the end of our own answer, which needs no OPSML re-query.
        self._sound_modes_asked_at: float | None = None
        #: Own OPSMLALL queries whose END has not come yet.
        self._sound_modes_pending = 0
        #: How long each part of the discovery took, for the diagnostics.
        self.setup_timings: dict[str, int] = {}
        #: Started from the snapshot (async_discover), and its entity layout.
        self.fast_start = False
        self._available = False
        # Set at the first connection; a later one reads the versions again.
        self._connected_before = False
        # When the telnet link went down, the last LINK_DROPS times: many in a
        # short time mean another program keeps taking the one session over,
        # or the network keeps breaking.
        self._link_drops: deque[datetime] = deque(maxlen=LINK_DROPS)
        # Set while the entry stops: the link going down then is no drop.
        self._stopping = False
        # Whether the last HTTP reconciliation poll got an answer. Tells a
        # blocked or occupied telnet port apart from a receiver that is off.
        self._http_reachable = False
        # Deviceinfo derived source list, used only if telnet introspection
        # yields no sources (see async_discover / async_await_ready).
        self._fallback_sources: list[SourceDescriptor] = []

    # Public properties ----------------------------------------------------

    @property
    def host(self) -> str:
        return self._host

    @property
    def identifier(self) -> str:
        """Stable device identifier: MAC, else serial number, else host."""

        device = self._discovery.device
        return device.mac_address or device.serial_number or self._host

    @property
    def discovery(self) -> Discovery:
        return self._discovery

    @property
    def state(self) -> AvrState:
        return self._state

    @property
    def available(self) -> bool:
        return self._available

    @property
    def telnet_connected(self) -> bool:
        return self._telnet.connected

    @property
    def http_reachable(self) -> bool:
        """Whether the receiver answered the last HTTP reconciliation poll."""

        return self._http_reachable

    @property
    def setup_url(self) -> str:
        """The receiver's setup web page: HTTP 11080 where 10443 is closed."""

        if self._webconfig.port == HTTP_SETUP_PORT:
            return f"http://{self._host}:{HTTP_SETUP_PORT}/"
        return f"https://{self._host}:10443/"

    @property
    def setup_port(self) -> int | None:
        """The port the setup interface answered on last (10443 or 11080)."""

        return self._webconfig.port

    @property
    def telnet_response_time(self) -> float | None:
        """The receiver's average telnet response time in seconds, once measured."""

        return self._telnet.response_time

    @property
    def profile(self) -> ProtocolProfile:
        return self._profile

    # Master volume scale, preferring the values the receiver published in its
    # Volume block and falling back to the protocol defaults from the profile.
    @property
    def volume_reference(self) -> float:
        return self._discovery.volume.get("reference", self._profile.volume_reference)

    @property
    def volume_step(self) -> float:
        return self._discovery.volume.get("step", 0.5)

    def zone_volume_step(self, zone_id: str) -> float:
        """The volume step a zone takes: half steps in the main zone, whole dB elsewhere.

        Zone 2 ignores a half step outright (Z2395 over telnet, 2+-40.5 over
        HTTP; TheEvilCoder42 on an AVR-X1700H), and every protocol document
        gives its volume as two digits. Zone 3 is taken to do the same.
        """

        return self.volume_step if zone_id == "main" else ZONE_VOLUME_STEP

    @property
    def volume_absolute_max(self) -> float:
        return self._discovery.volume.get(
            "absolute_max", self._profile.volume_max_fallback
        )

    def volume_effective_max(self, zone_id: str = "main") -> float:
        """The highest reachable raw volume: the receiver's limit or the scale max.

        In the main zone the Volume Limit setting (SSVCTZMALIM) decides when
        the receiver reports it: MVMAX wanders with limit off (AVR-X2600H
        61.5-98, AVR-X4000 77), so the slider would move under a steady
        volume (ol-iver/denonavr#393). MVMAX stays for receivers without it.
        Zone 2's own limit (SSVCTZ2SLIM) caps the zone when it reports a number.
        """

        limit = self._state.values.get(
            "volume_limit" if zone_id == "main" else f"{zone_id}_volume_limit"
        )
        if limit == "OFF" and zone_id == "main":
            return self.volume_absolute_max
        if isinstance(limit, str) and limit.isdigit():
            return min(float(int(limit)), self.volume_absolute_max)
        raw_max = self._state.zone(zone_id).volume_max_raw
        return raw_max if raw_max else self.volume_absolute_max

    @property
    def volume_display(self) -> str:
        """The receiver's volume display mode; defaults to Relative (dB)."""

        return self._state.volume_display or "Relative"

    def register_update_callback(self, callback: Callable[[], None]) -> None:
        """Register the single callback invoked on state/availability changes."""

        self._update_callback = callback

    # Lifecycle ------------------------------------------------------------

    @property
    def button_commands(self) -> list[str]:
        """The command buttons of the profile (channel level reset, network restart)."""

        return list(self._profile.button_commands)

    async def async_press(self, name: str) -> None:
        """Send a command button's command. Raises KeyError for an unknown name."""

        await self._send(self._profile.button_commands[name])

    @property
    def _quick_select_prefix(self) -> str:
        """MSQUICK, or MSSMART on a Marantz receiver."""

        return str(self._profile.introspection.get("quick_select", {}).get("prefix", "MSQUICK"))

    @property
    def favorite_stations(self) -> list[int]:
        """The favorite stations the receiver lists, by number (2012 to 2014)."""

        numbers = (
            feature.removeprefix(FAVORITE_STATION)
            for feature in self._discovery.features
            if feature.startswith(FAVORITE_STATION)
        )
        return sorted(int(number) for number in numbers if number.isdigit())

    async def async_select_favorite_station(self, number: int) -> None:
        """Recall a favorite station of the main zone (ZMFAVORITE<n>)."""

        prefix = self._profile.introspection.get("favorite_station", {}).get("prefix", "ZMFAVORITE")
        await self._send(f"{prefix}{int(number)}")

    async def async_save_quick_select(self, number: int) -> None:
        """Store the current settings in a main zone quick select preset."""

        await self._send(f"{self._quick_select_prefix}{int(number)} MEMORY")

    async def async_start(self) -> None:
        """Start the telnet transport (which triggers the first resync)."""

        self._stopping = False
        generation = generation_of(self._discovery.device)
        if generation is not None:
            self._telnet.power_on_settle = generation.power_on_settle
        if not self._http_only:
            await self._telnet.async_start()
        # Best effort; the HEOS channel is auxiliary and self-heals on its own.
        # Receivers on port 80 have no HEOS; they report over telnet instead.
        if self._heos_enabled and not self.telnet_media:
            await self._heos.async_start()
        self._media_task = asyncio.ensure_future(self._media_loop())

    @property
    def network_source(self) -> str | None:
        """The receiver's network input (HEOS Music, NET), if it lists one."""

        codes = {source.code for source in self._discovery.sources}
        listed = next(
            (code for code in self._profile.netaudio.get("sources", []) if code in codes), None
        )
        if listed is None and "NETWORK" in codes:
            # The Deviceinfo list names it NETWORK; on the wire it is NET.
            return "NET"
        return listed

    def _wire_source(self, code: str) -> str:
        """The code to send for a listed input.

        Where the Deviceinfo list stands in, the network input is listed as
        NETWORK; the receiver takes and reports it as NET.
        """

        if code == "NETWORK" and self.network_source == "NET":
            return "NET"
        return code

    def plays_network(self, zone_id: str) -> bool:
        """Whether a zone is on and plays the network input."""

        zone = self._state.zone(zone_id)
        sources = self._profile.netaudio.get("sources", [])
        return bool(zone.power) and self.zone_source(zone_id) in sources

    def zone_source(self, zone_id: str) -> str | None:
        """The source a zone plays: the main zone's when it follows it (SOURCE)."""

        source = self._state.zone(zone_id).source
        if zone_id != "main" and source == FOLLOW_MAIN:
            return self._state.zone("main").source
        return source

    async def _async_main_zone_on(self) -> None:
        """Turn the main zone on and wait until it reports on and has settled."""

        zone_id = self._main_zone_id()
        await self.async_set_power(zone_id, True)
        if not await async_wait_for(lambda: bool(self._state.zone(zone_id).power), POWER_ON_WAIT):
            _LOGGER.debug("%s did not report the main zone on in time", self._host)
            return
        await asyncio.sleep(MAIN_ZONE_SETTLE)

    async def async_stop(self) -> None:
        """Stop the telnet transport and cancel any pending notification.

        Stopping reports the link down (the telnet client does on each
        stop); that is neither a drop nor a reason for an update, which
        would run after the entry has cleaned up its repairs.
        """

        self._stopping = True
        if self._update_handle is not None:
            self._update_handle.cancel()
            self._update_handle = None
        if self._signal_handle is not None:
            self._signal_handle.cancel()
            self._signal_handle = None
        for handle in self._http_reads.values():
            handle.cancel()
        self._http_reads.clear()
        for task in list(self._pending_tasks):
            task.cancel()
        self._pending_tasks.clear()
        if self._media_task is not None:
            self._media_task.cancel()
            try:
                await self._media_task
            except asyncio.CancelledError:
                pass
            self._media_task = None
        await self._telnet.async_stop()
        await self._heos.async_stop()

    @property
    def firmware_update(self) -> bool | None:
        """Whether HEOS reports a firmware update; None while it is not known."""

        return self._firmware_update

    async def async_check_firmware(self) -> None:
        """Ask HEOS for a firmware update, at most every FIRMWARE_CHECK_INTERVAL."""

        heos = self.heos
        loop = asyncio.get_running_loop()
        if heos is None or (
            self._firmware_checked_at is not None
            and loop.time() - self._firmware_checked_at < FIRMWARE_CHECK_INTERVAL
        ):
            return
        result = await heos.async_check_update()
        if result is None:
            return
        self._firmware_checked_at = loop.time()
        if result != self._firmware_update:
            self._firmware_update = result
            self._schedule_update()

    async def async_recover_audio(self) -> None:
        """Standby and back on, then the input it had: for a receiver stuck silent.

        As TheFab21/ha-denon-marantz-avr offers it: a soft power cycle, not a
        cut of the power. Waits for the receiver to report on before the input.
        """

        source = self._state.zone("main").source
        await self.async_set_system_power(False)
        await asyncio.sleep(RECOVER_STANDBY_TIME)
        await self.async_set_system_power(True)
        if not await async_wait_for(
            lambda: bool(self._state.zone("main").power), RECOVER_ON_WAIT, 0.25
        ):
            _LOGGER.debug("%s did not report on after the recovery", self._host)
        if source:
            await self.async_select_source("main", source)

    # Telnet callbacks -----------------------------------------------------

    # Notification ---------------------------------------------------------

    def _main_zone_id(self) -> str:
        return str(self._profile.zones.get("main_zone_id", "main"))

    # Control methods ------------------------------------------------------

    async def async_send_command(
        self, command: str, *, collect_replies: bool = False
    ) -> list[str]:
        """Send a raw command exactly as given (the send_command action).

        Unlike the controls, which drop a command they cannot send, this
        raises CommandNotSent: the caller asked for exactly this command.
        While telnet is down a command goes over HTTP; a query cannot, as
        its answer only comes back over telnet.

        With collect_replies, the lines that start with the command's
        two-letter prefix and arrive after it are returned: up to
        REPLY_COLLECT_FIRST seconds for the first, then until none came for
        REPLY_COLLECT_QUIET. A line pushed for another reason with the same
        prefix (a change on the remote) can be among them. Over HTTP nothing
        comes back, so the list is empty.
        """

        if not self._telnet.connected:
            if is_query(command):
                raise CommandNotSent("query_needs_telnet")
            if not self._http_reachable or not await self._goform.async_send_command(command):
                raise CommandNotSent("unreachable")
            self._read_after_http_command(command)
            return []
        if not collect_replies:
            await self._telnet.async_send(command)
            return []

        prefix = command[:2].upper()
        return await self._send_and_collect(
            command, lambda line: line.startswith(prefix), REPLY_COLLECT_FIRST
        )

    async def _send_and_collect(
        self, command: str, wanted: Callable[[str], bool], first: float
    ) -> list[str]:
        """Send over telnet and return the wanted lines that arrive after it.

        Up to `first` seconds for the first line, then until none came for
        REPLY_COLLECT_QUIET; the replies of one command come in a burst.
        """

        return await self.async_collect(wanted, lambda: self._telnet.async_send(command), first)

    async def async_collect(
        self,
        wanted: Callable[[str], bool],
        action: Callable[[], Awaitable[Any]],
        first: float,
        last: Callable[[str], bool] | None = None,
    ) -> list[str]:
        """Run `action` (which sends something) and return the wanted lines after it.

        Up to `first` seconds for the first line, then until none came for
        REPLY_COLLECT_QUIET; the replies of one command come in a burst. A
        wanted line for which `last` holds (a list's END) ends it at once. The
        state is already updated from each line when this returns.
        """

        replies: list[str] = []
        arrived = asyncio.Event()
        ended = False

        def listen(line: str) -> None:
            nonlocal ended
            if wanted(line):
                replies.append(line)
                ended = ended or (last is not None and last(line))
                arrived.set()

        self._reply_listeners.append(listen)
        try:
            await action()
            # The client paces the queue; time the reply from when the command
            # has left it, not from when it was queued (behind a resync, say).
            loop = asyncio.get_running_loop()
            until = loop.time() + QUEUE_WAIT_MAX
            while self._telnet.queued and loop.time() < until and not replies:
                await asyncio.sleep(0.05)
            wait = first
            while True:
                try:
                    async with asyncio.timeout(wait):
                        await arrived.wait()
                except TimeoutError:
                    break
                arrived.clear()
                if ended:
                    break
                wait = REPLY_COLLECT_QUIET
        finally:
            self._reply_listeners.remove(listen)
        return replies

    async def async_check_capabilities(
        self,
        on_progress: Callable[[float], None] | None = None,
        on_current: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Ask every query of the capability check and return what came back.

        Over the existing telnet connection, as queries, so commands from Home
        Assistant still go first. Takes up to about a minute and a half. The
        reply lines are anonymised (MAC, IP and e-mail addresses). Raises
        CommandNotSent when telnet is down: the answers only come that way.
        """

        if not self._telnet.connected:
            raise CommandNotSent("query_needs_telnet")
        results: dict[str, dict[str, Any]] = {}
        current: str | None = None
        for index, (command, group) in enumerate(capability_check.QUERIES):
            if on_current is not None and group != current:
                current = group
                on_current(group)
            lines = await self._send_and_collect(
                command, _reply_or_error(capability_check.reply_prefix(command)), CHECK_REPLY_FIRST
            )
            results[command] = {
                "group": group,
                "result": capability_check.classify(command, lines),
                "lines": lines,
            }
            if on_progress is not None:
                on_progress((index + 1) / len(capability_check.QUERIES))
        device = self._discovery.device
        # Anonymised together, so a name the receiver reports in one reply
        # (NSFRN) is also replaced in every other.
        everything = [line for item in results.values() for line in item["lines"]]
        clean = iter(
            capability_check.anonymise(
                everything, macs=(device.mac_address,), serials=(device.serial_number,)
            )
        )
        for item in results.values():
            item["lines"] = [next(clean) for _ in item["lines"]]
        return {
            "check_version": capability_check.CHECK_VERSION,
            "model": device.model_name,
            "firmware": device.firmware_version,
            "hardware_type": device.hardware_type,
            # The generation decides which of the queries apply (docs/COMPATIBILITY.md).
            "generation": None if (generation := generation_of(device)) is None else generation.key,
            "queries": results,
        }

    async def async_command_test(
        self,
        groups: Sequence[str],
        on_progress: Callable[[float], None] | None = None,
        on_current: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Write settings, check the receiver confirms them, put them back.

        See avr/command_test.py. A main zone that is off is turned on for the
        test and off again afterwards. Raises CommandNotSent when telnet is
        down: the confirmations only come that way.
        """

        if not self._telnet.connected:
            raise CommandNotSent("query_needs_telnet")
        main_on = bool(self._state.zone("main").power)
        snapshot = self.zone_snapshot("main")
        found = command_test.context(self)
        turned_on = await command_test.async_power_on(self)
        try:
            results = await command_test.async_run(self, list(groups), on_progress, on_current)
        finally:
            if turned_on:
                # Off again as it was; also when the test is stopped.
                await self.async_restore("main", snapshot)
        device = self._discovery.device
        return {
            "test_version": command_test.TEST_VERSION,
            "model": device.model_name,
            "firmware": device.firmware_version,
            "groups": [group for group in command_test.GROUPS if group in groups],
            "main_zone_on": main_on,
            "turned_on_for_test": turned_on,
            "context": found,
            "tests": results,
        }

    async def _send(self, command: str) -> None:
        """Send over telnet, or over HTTP while the telnet link is down.

        Over HTTP only commands go out; a query's answer would arrive nowhere.
        A command that reaches the receiver neither way raises CommandNotSent.
        """

        if self._telnet.connected or is_query(command):
            self._note_sent(command)
            await self._telnet.async_send(command)
            return
        if not self._http_reachable or not await self._goform.async_send_command(command):
            # A query is only dropped (it is the integration's own); a command
            # was asked for, so the caller learns that it did not go out.
            raise CommandNotSent("unreachable")
        self._read_after_http_command(command)

    @property
    def graphic_eq(self) -> graphic_eq.GraphicEqController:
        """The manual graphic-EQ subsystem (read/edit/apply). See GraphicEqController."""

        return self._graphic_eq

    @property
    def video_config(self) -> SetupPageController:
        """The /ajax video setup subsystem (HDMI setup, OSD, TV/4K format)."""

        return self._video_config

    @property
    def speaker_config(self) -> SetupPageController:
        """The /ajax speaker setup subsystem (amp assign)."""

        return self._speaker_config

    @property
    def speaker_layout(self) -> SpeakerLayout:
        """The speaker layout of the Web Control generation (staged, with a restore point)."""

        return self._speaker_layout

    def _zone(self, zone_id: str) -> ZoneDescriptor | None:
        """Return the discovered ZoneDescriptor for a zone id, if any."""

        for zone in self._discovery.zones:
            if zone.id == zone_id:
                return zone
        return None

    def _additional_zone_prefix(self, zone_id: str) -> str | None:
        """Return the 'Z<index>' prefix for a non main zone, or None."""

        zone = self._zone(zone_id)
        if zone is None or zone.is_main:
            return None
        base = self._profile.zones.get("additional_prefix", "Z")
        return f"{base}{zone.index}"

    @property
    def remote_commands(self) -> list[str]:
        """The names the remote entity accepts, in the profile's order."""

        return list(self._profile.remote_commands)

    async def async_send_remote(self, name: str) -> None:
        """Send one remote command by name (cursor, enter, setup menu …).

        Raises KeyError for a name the profile does not know.
        """

        await self._send(self._profile.remote_commands[name])

    def zone_snapshot(self, zone_id: str) -> ZoneSnapshot:
        """What the zone is doing now: power, input, volume, mute."""

        zone = self._state.zone(zone_id)
        return ZoneSnapshot(
            power=zone.power, source=zone.source, volume_raw=zone.volume_raw, muted=zone.muted
        )

    async def async_restore(self, zone_id: str, snapshot: ZoneSnapshot) -> None:
        """Put a zone back as the snapshot found it; only what differs is sent."""

        zone = self._state.zone(zone_id)
        if snapshot.power is False:
            if zone.power is not False:
                await self.async_set_power(zone_id, False)
            return
        if snapshot.power and not zone.power:
            await self.async_set_power(zone_id, True)
        if snapshot.source and snapshot.source != zone.source:
            await self.async_select_source(zone_id, snapshot.source)
        if snapshot.volume_raw is not None and snapshot.volume_raw != zone.volume_raw:
            await self.async_set_volume_raw(zone_id, snapshot.volume_raw)
        if snapshot.muted is not None and snapshot.muted != zone.muted:
            await self.async_set_mute(zone_id, snapshot.muted)

    async def async_set_power(self, zone_id: str, on: bool) -> None:
        """Turn a zone on or off using that zone's power control."""

        prefix = self._additional_zone_prefix(zone_id)
        if prefix is None:
            spec = self._profile.control("main_power")
            if spec is None:
                return
            token = (spec.on or "ON") if on else (spec.off or "OFF")
            await self._send(f"{spec.prefix}{token}")
            return
        zones = self._profile.zones
        token = zones.get("power_on", "ON") if on else zones.get("power_off", "OFF")
        await self._send(f"{prefix}{token}")

    async def async_set_system_power(self, on: bool) -> None:
        """Set the overall system standby power."""

        spec = self._profile.control("system_power")
        if spec is None:
            return
        token = (spec.on or "ON") if on else (spec.off or "STANDBY")
        await self._send(f"{spec.prefix}{token}")

    async def async_set_volume_raw(self, zone_id: str, raw: float) -> None:
        """Set a zone's volume to a raw scale value (clamped to the reachable max)."""

        ceiling = self.volume_effective_max(zone_id)
        prefix = self._additional_zone_prefix(zone_id)
        if prefix is not None:
            # Whole dB only; a ceiling on a half step rounds down, not past it.
            raw = min(float(int(raw + 0.5)), float(int(ceiling)))
        raw = max(0.0, min(raw, ceiling))
        encoded = encode_half_step(raw)
        if prefix is None:
            spec = self._profile.control("main_volume")
            if spec is not None:
                await self._send(f"{spec.prefix}{encoded}")
        else:
            # Additional zones set the volume through their overloaded prefix.
            await self._send(f"{prefix}{encoded}")

    async def async_volume_step(self, zone_id: str, up: bool) -> None:
        """Nudge the main zone volume up or down by one step."""

        if zone_id != "main":
            return
        spec = self._profile.control("main_volume")
        if spec is None:
            return
        token = spec.up if up else spec.down
        if token:
            await self._send(token)

    async def async_set_mute(self, zone_id: str, muted: bool) -> None:
        """Mute or unmute a zone."""

        prefix = self._additional_zone_prefix(zone_id)
        if prefix is None:
            spec = self._profile.control("main_mute")
            if spec is None:
                return
            token = (spec.on or "ON") if muted else (spec.off or "OFF")
            await self._send(f"{spec.prefix}{token}")
        else:
            # Additional zones mute through their overloaded prefix (Z2MUON/OFF).
            zones = self._profile.zones
            mute_token = zones.get("mute_token", "MU")
            on_off = zones.get("mute_on", "ON") if muted else zones.get("mute_off", "OFF")
            await self._send(f"{prefix}{mute_token}{on_off}")

    async def async_select_source(self, zone_id: str, name: str) -> None:
        """Select an input source by its display name."""

        code = self._wire_source(self._discovery.source_code(name) or name)
        prefix = self._additional_zone_prefix(zone_id)
        if prefix is None:
            spec = self._profile.control("main_source")
            if spec is not None:
                await self._send(f"{spec.prefix}{code}")
        else:
            await self._send(f"{prefix}{code}")

    async def async_choose_source(self, zone_id: str, name: str) -> None:
        """Select a source someone chose, and report it when the zone refuses it.

        A zone other than the main zone confirms a new source by echoing it.
        Without the echo the zone kept its source (Zone 2 plays no HDMI input
        on many receivers): the source is remembered as refused and
        SourceNotTaken raised. Over HTTP nothing comes back, so nothing is
        checked; following the main zone is always taken.
        """

        listed = self._discovery.source_code(name) or name
        code = self._wire_source(listed)
        prefix = self._additional_zone_prefix(zone_id)
        if prefix is None or code == FOLLOW_MAIN or not self._telnet.connected:
            await self.async_select_source(zone_id, name)
            return
        command = f"{prefix}{code}"
        replies = await self.async_collect(
            lambda line: line == command, lambda: self._send(command), ZONE_SOURCE_WAIT
        )
        # Remembered and reported by the listed code, as the source lists have it.
        refused = self._refused_sources.setdefault(zone_id, set())
        if replies or self._state.zone(zone_id).source == code:
            refused.discard(listed)
            return
        refused.add(listed)
        self._schedule_update()
        raise SourceNotTaken(zone_id, listed)

    @property
    def link_drops(self) -> list[datetime]:
        """When the telnet link went down, the last LINK_DROPS times, oldest first."""

        return list(self._link_drops)

    @property
    def communication_log(self) -> list[str]:
        """The last telnet lines sent and received, for the diagnostics."""

        return self._telnet.log

    @property
    def heos_log(self) -> list[str]:
        """The last HEOS lines sent and received, for the diagnostics."""

        return self._heos.log

    def refused_sources(self, zone_id: str) -> frozenset[str]:
        """The sources a zone did not switch to since Home Assistant started.

        A source the zone plays after all (its echo came late) is no longer
        refused.
        """

        refused = self._refused_sources.get(zone_id)
        if not refused:
            return frozenset()
        refused.difference_update({listed for listed in refused if self.plays_source(zone_id, listed)})
        return frozenset(refused)

    def plays_source(self, zone_id: str, listed: str) -> bool:
        """Whether the zone reports the source (by its listed code) as its own now."""

        return self._state.zone(zone_id).source == self._wire_source(listed)

    async def async_select_sound_mode(self, name: str) -> None:
        """Select a surround / sound mode by its display name.

        The wire token is often not the plain display name (for example
        'Multi Ch Stereo' is sent as 'MCH STEREO'). A mode whose token is one
        of the documents' commands (sound_mode_commands) goes out as it. Any
        other mode the receiver lists ('Dolby Audio - DD + DSur', 'DTS
        Neural:X') has no command: it is set over ACT as Denon's HEOS app
        does, picked by its number as Denon's AVR Remote does, or else stepped
        to with MSRIGHT and MSLEFT, as the knob does (_step_to_sound_mode).
        """

        spec = self._profile.control("sound_mode")
        if spec is None:
            return
        if self._telnet.connected and self._needs_its_group(name):
            # As Denon's app does: the group first, then the mode in its list.
            await self._switch_to_group_of(name, spec.prefix)
        commandless = self._without_sound_mode_command(name)
        if not self._telnet.connected:
            await self._send(f"{spec.prefix}{self._resolve_sound_mode_wire(name)}")
        elif not commandless:
            await self._send_sound_mode_command(name, spec.prefix)
        elif await self._set_sound_mode_by_act(name) or await self._pick_sound_mode(name):
            # The list was just read to see the mode chosen (_chosen_now);
            # reading it twice more cost an AVR-X2600H about 1.1 s of lines
            # per switch (diagnostics of 2026-12-06).
            return
        else:
            await self._step_to_sound_mode(name, spec.prefix)
        await self._refresh_current_sound_modes()

    async def _send_sound_mode_command(self, name: str, prefix: str) -> None:
        """Send a mode's own MS command; where nothing answers it, step there.

        A documented command can still go unanswered where the mode is not
        offered for the signal; the receiver's list then decides.
        """

        command = f"{prefix}{self._resolve_sound_mode_wire(name)}"
        replies = await self._send_and_collect(command, lambda line: line.startswith(prefix), SOUND_MODE_REPLY)
        if replies or self._state.values.get("sound_mode_display") == name:
            return
        _LOGGER.debug("%s did not take %s; stepping to %s", self._host, command, name)
        await self._step_to_sound_mode(name, prefix)

    def _needs_its_group(self, name: str) -> bool:
        """A mode without a command of its own that only another group lists."""

        if name in self._discovery.current_sound_modes or self._has_sound_mode_command(name):
            return False
        return self._group_of(name) is not None

    def _group_of(self, name: str) -> str | None:
        """The genre code of the group whose list holds the mode (OPSMLALL)."""

        for code, modes in self._discovery.sound_mode_groups.items():
            if name in modes and code in self._profile.sound_mode_genre_commands:
                return code
        return None

    async def _switch_to_group_of(self, name: str, prefix: str) -> None:
        """Switch to the mode's group and read its list, so its number is known.

        Denon's app picks a mode of another group the same way: SetSoundMode
        with the group, then the group's list, then SetSoundModeList
        (claude/apk-analysis.md, section 13). The group goes out as telnet's
        MSMOVIE and the like, which the receiver reports back.
        """

        code = self._group_of(name)
        if code is None:
            return
        wire = self._profile.sound_mode_genre_commands[code]
        replies = await self._send_and_collect(f"{prefix}{wire}", lambda line: line.startswith(prefix), SOUND_MODE_REPLY)
        query = self._current_sound_modes_query()
        if replies and query is not None:
            await asyncio.sleep(SOUND_MODE_SETTLE)
            await self._read_current_sound_modes(query)

    async def _read_current_sound_modes(self, query: str) -> None:
        """Ask the current list (OPSML ?) and wait for its END line.

        Only the list's own lines count. After a mode change an AVR-X2600H
        streams OPSMLALL lines for seconds, which start with the same five
        letters; waiting for those to go quiet held each pick back by up to
        8 s (diagnostics of 2026-12-05).
        """

        head = f"{query.removesuffix('?').strip()} "
        end = f"{head}{self._profile.list_terminator}"
        await self.async_collect(
            lambda line: line.startswith(head),
            lambda: self._telnet.async_send(query),
            SOUND_MODE_REPLY,
            last=lambda line: line.strip() == end,
        )

    async def _set_sound_mode_by_act(self, name: str) -> bool:
        """Set a mode as Denon's HEOS app does: ACT SetAudioConfig (port 60006).

        claude/apk-analysis.md section 14. The ID comes from the profile
        (sound_mode_act_values); where it has two, the one the receiver lists
        in availableSoundModes. First as the SDK sends it (the mode alone),
        then the receiver's whole configuration with only the mode changed;
        the form that worked goes first next time. True once the receiver's list marks the mode
        as chosen (OPSML ?). False, and not tried again until the next start,
        where GetAudioConfig gives no soundMode; False for a mode without an
        ID, one the receiver does not list, or a locked control. The answers
        go to the diagnostics.
        """

        values = self._profile.sound_mode_act_values.get(name)
        if not values or not self._sound_mode_act:
            return False
        started = asyncio.get_running_loop().time()
        status, text = await self._upnp.async_act("GetAudioConfig", act.GET_AUDIO_CONFIG)
        config = act.parse_audio_config(text if status == 200 else None)
        self._record_sound_mode_request("ACT GetAudioConfig", act.summary(status, config, text), started)
        if config is None:
            self._sound_mode_act = False
            return False
        if config.disabled:
            return False
        listed = [value for value in values if value in config.available]
        if config.available and not listed:
            return False
        value = (listed or values)[0]
        if self._act_arguments is None:
            arguments = act.input_arguments(await self._upnp.async_get_scpd(), "SetAudioConfig")
            self._act_arguments = arguments or []
            described = "not read" if arguments is None else ", ".join(arguments)
            self._record_sound_mode_request("ACT SCPD SetAudioConfig in", described)
        forms = [("SDK", act.set_audio_config(value))]
        if config.document:
            forms.append(("whole config", act.set_audio_config_document(config.document, value)))
        if self._act_form == "whole config":
            forms.reverse()
        for label, body in forms:
            if not self._sound_mode_act:
                break
            if await self._set_audio_config(name, f"{value} [{label}]", body):
                self._act_form = label
                return True
        return False

    async def _set_audio_config(self, name: str, label: str, body: str) -> bool:
        """Send one SetAudioConfig; True once the receiver's list shows the mode.

        The answer may come late or not at all while the receiver switches
        anyway: the list shows it, and the answer is kept when it comes.
        """

        answer: dict[str, int | None] = {}

        async def send() -> None:
            started = asyncio.get_running_loop().time()
            status, text = await self._upnp.async_act("SetAudioConfig", body, ACT_SET_WAIT)
            self._record_sound_mode_request(f"ACT SetAudioConfig {label}", f"HTTP {status}: {(text or '')[:400]}", started)
            answer["status"] = status
            if status is None:
                # No answer at all (an AVR-X2600H to an earlier form of the
                # request, diagnostics of 2026-12-06; it answers the SDK's form
                # within 80 ms): each try would cost the whole wait again.
                self._sound_mode_act = False

        task = asyncio.ensure_future(send())
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        await asyncio.wait({task}, timeout=SOUND_MODE_REPLY)
        if task.done() and answer.get("status") != 200:
            return False
        return await self._chosen_now(name)

    async def _chosen_now(self, name: str) -> bool:
        """Whether the receiver's list marks the mode as chosen, a moment after a set.

        An MS line does not always follow a mode set over HTTP (an AVR-X2600H
        sent none after a pick on 2026-12-05, one after ACT and after a pick
        on 2026-12-06); OPSML ? shows it either way.
        """

        query = self._current_sound_modes_query()
        if query is None:
            return True
        await asyncio.sleep(SOUND_MODE_SETTLE)
        await self._read_current_sound_modes(query)
        return self._state.values.get("sound_mode_display") == name

    def _record_sound_mode_request(self, request: str, answer: str | None, started: float | None = None) -> None:
        if started is not None:
            took = round((asyncio.get_running_loop().time() - started) * 1000)
            request = f"{request} ({took} ms)"
        self._sound_mode_http.append({"request": request, "answer": answer})

    async def _pick_sound_mode(self, name: str) -> bool:
        """Pick a mode by its number in the current list (SetSoundModeList).

        In the order of Denon's app (claude/apk-analysis.md section 13): the
        groups (GetSoundMode), the group set (SetSoundMode genre), its list
        (GetSoundModeList), and the mode picked by its position in it. An
        AVR-X2600H answered GetSoundModeList with an empty rx while the
        integration left out the first two (diagnostics of 2026-12-05); in
        this order it took the pick (diagnostics of 2026-12-06). True once the
        receiver's list marks the mode as chosen (OPSML ?). False where it has no
        AppCommand0300.xml, the mode has no number, or it did not become the
        chosen one (the caller steps there instead). The answers go to the
        diagnostics.
        """

        level = self._discovery.device.comm_api_version
        if level is None or level < appcommand.SETUP_FROM:
            return False
        if not self._sound_mode_appcommand:
            return False
        groups = await self._post_sound_mode_request(appcommand.SOUND_MODE_GROUP_QUERY)
        if appcommand.unanswered(groups) and not await self._find_answered_sound_mode_request():
            # Nothing to pick from: not asked again until the next start.
            self._sound_mode_appcommand = False
            return False
        group = self._state.values.get("sound_mode_genre") or self._group_of(name)
        genre = appcommand.SOUND_MODE_GENRE_NUMBERS.get(str(group))
        if genre is not None:
            await self._post_sound_mode_request(appcommand.sound_mode_genre_request(genre))
        listed = await self._post_sound_mode_request(appcommand.SOUND_MODE_LIST_QUERY)
        names = appcommand.parse_sound_mode_list(listed)
        number = names.index(name) + 1 if name in names else self._discovery.current_sound_mode_numbers.get(name)
        if number is None:
            return False
        answer = await self._post_sound_mode_request(appcommand.sound_mode_list_request(number))
        if answer is None or appcommand.refused(answer):
            return False
        return await self._chosen_now(name)

    async def _find_answered_sound_mode_request(self) -> bool:
        """Ask GetSoundMode again as Denon's AVR Remote app writes it.

        An AVR-X2600H answered the compact request with an empty rx, while the
        app sets modes on it (claude/apk-analysis.md section 14, T5 to T7):
        first the app's line layout, then also its HTTP library's agent, then
        the port of the UPnP description. The first that answers is kept.
        """

        variants: list[tuple[str, int | None, bool, bool]] = [
            ("app format", None, True, False),
            ("app format, app agent", None, True, True),
        ]
        port = self._discovery.device.web_api_port
        if port and port.isdigit() and int(port) != self._goform.port:
            variants.append((f"app format, app agent, port {port}", int(port), True, True))
        for variant in variants:
            answer = await self._post_sound_mode_request(appcommand.SOUND_MODE_GROUP_QUERY, variant)
            if answer is not None and not appcommand.unanswered(answer):
                self._sound_mode_variant = variant
                return True
        return False

    async def _post_sound_mode_request(
        self, body: str, variant: tuple[str, int | None, bool, bool] | None = None
    ) -> str | None:
        """POST a sound mode request to AppCommand0300.xml and keep the answer."""

        label, port, pretty, agent = variant or self._sound_mode_variant
        client = self._goform if port is None else GoformClient(self._session, self._host, port)
        started = asyncio.get_running_loop().time()
        answer = await client.async_post(
            appcommand.SETUP_PATH,
            appcommand.app_format(body) if pretty else body,
            appcommand.APP_USER_AGENT if agent else None,
        )
        name = appcommand.request_name(body) + (f" [{label}]" if label else "")
        self._record_sound_mode_request(name, (answer or "")[:600] or None, started)
        return answer

    @property
    def sound_mode_http(self) -> list[dict[str, str | None]]:
        """The last sound mode requests over HTTP and their answers, for the diagnostics."""

        return list(self._sound_mode_http)

    async def _step_to_sound_mode(self, name: str, prefix: str) -> None:
        """Step to a mode with MSRIGHT and MSLEFT on the shortest way there.

        Each step waits for the receiver's MS line; one that does not come
        ends the way there.
        """

        path = self._sound_mode_path(name)
        if path is None:
            _LOGGER.debug("%s has no way to %s in its list", self._host, name)
            return
        for command in path:
            replies = await self._send_and_collect(
                f"{prefix}{command}", lambda line: line.startswith(prefix), SOUND_MODE_REPLY
            )
            if not replies:
                _LOGGER.debug("%s did not take %s%s on the way to %s", self._host, prefix, command, name)
                return

    def _without_sound_mode_command(self, name: str) -> bool:
        """A mode the receiver lists now that has no MS command of its own."""

        return name in self._discovery.current_sound_modes and not self._has_sound_mode_command(name)

    def _sound_mode_path(self, name: str) -> list[str] | None:
        """The MS tokens that reach a mode of the receiver's list, fewest first.

        Either steps from the mode the receiver is in, or a mode with a
        command (or a family's way in) and steps from there, forward or back.
        Each token is one change of mode for the receiver, about 1.1 s on an
        AVR-X2600H (diagnostics of 2026-12-05). None for a mode not in the
        list or one with no way there.
        """

        modes = list(self._discovery.current_sound_modes)
        if name not in modes:
            return None
        target = modes.index(name)
        current = self._state.values.get("sound_mode_display")
        ways: list[list[str]] = []
        if current in modes and current != name:
            ways.append(_steps(modes.index(current), target))
        for index, mode in enumerate(modes):
            anchor = None if index == target else self._sound_mode_anchor(mode, modes, current)
            if anchor is not None:
                ways.append([anchor, *_steps(index, target)])
        # Fewest changes of mode; of those, the fewest MSLEFT (MSRIGHT is the
        # step tried on a receiver).
        return min(ways, key=lambda way: (len(way), way.count(SOUND_MODE_STEP_BACK))) if ways else None

    def _sound_mode_anchor(self, mode: str, modes: list[str], current: object) -> str | None:
        """The MS token that brings the receiver to a mode of its list, if one does.

        The mode's own command, or the command of its family where it is the
        family's first mode and the receiver is known to be outside it:
        inside, MSDOLBY DIGITAL goes on to the next mode instead.
        """

        if self._has_sound_mode_command(mode):
            return self._resolve_sound_mode_wire(mode)
        if not isinstance(current, str):
            return None
        for prefix, command in self._profile.sound_mode_family_commands.items():
            family = [listed for listed in modes if listed.startswith(prefix)]
            if family and family[0] == mode and not current.startswith(prefix):
                return command
        return None

    def _has_sound_mode_command(self, name: str) -> bool:
        """Whether a mode's token is one of the documents' MS commands."""

        return self._resolve_sound_mode_wire(name) in self._profile.sound_mode_commands

    def _resolve_sound_mode_wire(self, name: str) -> str:
        """Resolve the MS wire token for a sound mode display name.

        Order: the deterministic profile override, then the upper cased display
        name (which works for the simple modes).
        """

        override = self._profile.sound_mode_wire_overrides.get(name)
        if override:
            return override
        listed = self._profile.listed_sound_modes.get(name)
        if listed:
            return listed
        return name.upper()

    @property
    def fallback_sound_modes(self) -> list[str]:
        """The sound modes of a receiver that does not list them over telnet.

        Older receivers (AVR-X2000) answer neither OPSML nor OPSMLALL. Their
        Deviceinfo lists the modes as function names; those with a documented
        MS command are offered, in the profile's order.
        """

        features = self._discovery.features
        return [name for name in self._profile.listed_sound_modes if name in features]

    def sound_mode_shown(self) -> str | None:
        """The active mode's name: the one OPSML flags, unless MS contradicts it.

        Without an input signal an AVR-X1700H flags Stereo in OPSML and
        OPSMLALL while MS reports DOLBY AUDIO-DSUR, the mode it is in
        (TheEvilCoder42, issue #23). A flagged Stereo mode that MS does not
        confirm is stale; MS's mode is shown then.
        """

        values = self._state.values
        display = values.get("sound_mode_display")
        wire = values.get("sound_mode")
        if (
            isinstance(display, str)
            and isinstance(wire, str)
            and wire
            and "STEREO" in display.upper()
            and "STEREO" not in wire.upper()
        ):
            return self._listed_sound_mode_of(wire) or self.fallback_sound_mode_name(wire) or wire
        return display if isinstance(display, str) else None

    def _listed_sound_mode_of(self, wire: str) -> str | None:
        """The receiver's listed name of a mode it reports with MS, if it lists one.

        MS gives "DOLBY AUDIO-DSUR" or "DOLBY AUDIO-DD+DSUR" where the lists say
        "Dolby Audio - Dolby Surround", "Dolby Surround" or "Dolby Audio - DD +
        DSur": compared without case, spaces, dashes and the "Dolby Audio" in front.
        """

        token = _mode_key(wire)
        listed = [*self._discovery.current_sound_modes, *self._discovery.all_sound_modes]
        for name in listed:
            if self._resolve_sound_mode_wire(name) == wire or _mode_key(name) == token:
                return name
        return None

    def fallback_sound_mode_name(self, wire: str) -> str | None:
        """The listed name of a reported mode token ("MCH STEREO" -> "MULTI CH STEREO")."""

        for name in self.fallback_sound_modes:
            if self._profile.listed_sound_modes[name] == wire:
                return name
        return None

    async def async_select_quick_select(self, number: int, zone_id: str = "main") -> None:
        """Recall a quick select preset of a zone by its number (MSQUICK, Z2QUICK)."""

        spec = None if zone_id == "main" else self._profile.control(f"{zone_id}_quick_select")
        prefix = spec.prefix if spec is not None else self._quick_select_prefix
        await self._send(f"{prefix}{int(number)}")

    async def async_select_sound_mode_group(self, code: str) -> None:
        """Switch the receiver to a sound mode genre group by its code.

        Uses the genre command from the profile (MOVIE/MUSIC/GAME/PURE DIRECT).
        The receiver then auto resolves the actual mode for the current signal.
        """

        wire = self._profile.sound_mode_genre_commands.get(code)
        spec = self._profile.control("sound_mode")
        if wire and spec is not None:
            await self._send(f"{spec.prefix}{wire}")
            await self._refresh_current_sound_modes()

    def menu_status(self, control_id: str) -> str | None:
        """Whether the receiver's Audio menu shows a setting now: hidden, grayed or settable.

        From SSAUDSTS, one digit per menu item; None for a setting it does not
        cover or a receiver that does not report it.
        """

        grammar = self._profile.grammar.get("audio_menu_status", {})
        digits = self._state.values.get("audio_menu_status")
        if not isinstance(digits, str):
            return None
        for item, controls in grammar.get("controls", {}).items():
            if control_id not in controls:
                continue
            position = list(grammar.get("items", [])).index(item)
            if position >= len(digits):
                return None
            return {"0": "hidden", "1": "grayed", "2": "settable"}.get(digits[position])
        return None

    def writability(self, control_id: str) -> refusals.Writability:
        """Whether the receiver takes a change of a telnet control now, as far as it says.

        It says so for the settings of its Audio menu (SSAUDSTS): a grayed or
        hidden item keeps its value. Standby and the contexts of
        refusals.REASONS show only on the write (async_set_control_confirmed).
        """

        if self.menu_status(control_id) in ("hidden", "grayed"):
            return refusals.Writability(settable=False, reason=refusals.MENU_GRAYED)
        return refusals.Writability()

    def own_setting(self, control_id: str) -> str | None:
        """An HDMI setup item as the receiver stores it (SSHOS), also while its menu is grayed."""

        items = self._profile.grammar.get("hdmi_setup", {}).get("items", {})
        code = next((code for code, item in items.items() if item == control_id), None)
        value = self._state.values.get(f"hdmi_setup_{code}") if code else None
        return value.lower() if isinstance(value, str) else None

    async def async_set_control(self, control_id: str, value: object) -> None:
        """Set any profile driven feature control to a new value.

        The `value` interpretation depends on the control kind: a bool for
        on/off, a wire token for enum, a dB offset for level, an int (0 or
        below) for attenuation, and minutes (0 = off) for minutes.
        """

        spec = self._profile.control(control_id)
        if spec is None:
            return
        if (
            spec.widths
            and str(value).isdigit()
            and self._parser.digits.get(spec.id) is None
            and self._telnet.connected
        ):
            await self._async_write_in_either_spelling(spec, str(value))
            return
        argument = self._encode_control_value(spec, value)
        if argument is None:
            return
        await self._send(f"{self._write_prefix(spec)}{argument}")

    async def _async_write_in_either_spelling(self, spec: ControlSpec, value: str) -> None:
        """Write a number whose digit count the receiver has not shown yet.

        The volume limit: three digits on the older receivers, two on the
        newer ones, and a receiver reporting OFF shows neither. Each width in
        turn, the next only when the receiver kept its value.
        """

        prefix = self._write_prefix(spec)
        wanted = _reply_or_error(prefix.strip())
        for width in spec.widths:
            command = f"{prefix}{str(int(value)).zfill(width)}"
            await self.async_collect(wanted, partial(self._send, command), CONFIRM_WAIT)
            if command_test.same(self._state.values.get(spec.id), value):
                return

    def _write_prefix(self, spec: ControlSpec) -> str:
        """The prefix to write with: the variant the receiver answered, if any."""

        return self._parser.variant_prefixes.get(spec.id, spec.prefix or "")

    def _read_query(self, spec: ControlSpec) -> str | None:
        """The query to read with: that of the variant the receiver answered, if any."""

        prefix = self._parser.variant_prefixes.get(spec.id)
        for variant_prefix, query in spec.variants:
            if variant_prefix == prefix:
                return query or spec.query
        return spec.query

    async def async_set_control_confirmed(
        self, control_id: str, value: object, *, turn_on: bool = False
    ) -> None:
        """Set a control; raise SettingNotTaken when the receiver keeps the old value.

        Confirmed only where the receiver may refuse (avr/refusals.py): a
        main-zone setting in standby and the settings it takes only in a
        context. The echo is awaited for CONFIRM_WAIT, then the value is asked
        for once. Over HTTP (telnet down) nothing comes back to confirm by,
        and a value the receiver already has is only sent.
        """

        writability = self.writability(control_id)
        if not writability.settable:
            # The receiver shows the item grayed now: it would keep the value.
            raise SettingNotTaken(control_id, writability.reason or refusals.MENU_GRAYED)
        spec = self._profile.control(control_id)
        reason = None
        if spec is not None:
            reason = refusals.refusal_reason(
                control_id, spec.group, self._state.zone("main").power, value
            )
            if (
                reason == refusals.STANDBY
                and turn_on
                and not command_test.same(self._state.values.get(control_id), value)
            ):
                # Asked to: the main zone on first, then the setting as usual.
                await self._async_main_zone_on()
                reason = refusals.refusal_reason(
                    control_id, spec.group, self._state.zone("main").power, value
                )
        if (
            spec is None
            or reason is None
            or not self._telnet.connected
            or command_test.same(self._state.values.get(control_id), value)
        ):
            await self.async_set_control(control_id, value)
            return
        argument = self._encode_control_value(spec, value)
        if argument is None:
            return
        prefix = self._write_prefix(spec)
        wanted = _reply_or_error(prefix)
        command = f"{prefix}{argument}"
        await self.async_collect(wanted, lambda: self._send(command), CONFIRM_WAIT)
        if command_test.same(self._state.values.get(control_id), value):
            return
        if query := self._read_query(spec):
            await self.async_collect(wanted, lambda: self._send(query), CONFIRM_WAIT)
            if command_test.same(self._state.values.get(control_id), value):
                return
        raise SettingNotTaken(control_id, reason)

    async def async_set_channel_trim(self, code: str, db: float) -> None:
        """Set a per channel volume trim in dB via the CV command."""

        spec = self._profile.control("channel_level")
        if spec is None:
            return
        raw = self._profile.level_reference + db
        set_prefix = spec.set_prefix or "CV"
        await self._send(f"{set_prefix}{code} {encode_half_step(raw)}")

    async def async_set_channel_distance(self, code: str, distance: float) -> None:
        """Set a per channel speaker distance via the SSSDE command.

        In the unit the receiver reports (metres or feet). Not while a Dirac
        Live filter is active: then the values are delays.
        """

        if self.state.distance_unit == "delay":
            return
        spec = self._profile.introspection.get("channel_distances", {})
        set_prefix = spec.get("set_prefix") or spec.get("prefix") or "SSSDE"
        divisor = self._profile.distance.get("divisor", 100) or 100
        raw = max(0, int(round(distance * divisor)))
        await self._send(f"{set_prefix}{code} {raw:04d}")

    async def async_set_crossover(self, group: str, hertz: int) -> None:
        """Set a speaker group's crossover frequency via the SSCFR command.

        The frequency is zero padded to the protocol width (e.g. 80 -> '080').
        The receiver only accepts values from its discrete grid; sending one off
        the grid is silently ignored, so callers pass a value from the profile's
        crossover set.
        """

        spec = self._profile.introspection.get("crossover", {})
        set_prefix = spec.get("set_prefix") or spec.get("prefix") or "SSCFR"
        width = int(self._profile.crossover.get("width", 3) or 3)
        await self._send(f"{set_prefix}{group} {int(hertz):0{width}d}")

    async def async_set_crossover_mode(self, mode: str) -> None:
        """Set the crossover speaker-selection mode ('IDV' per-group / 'ALL').

        Sent as '<prefix> <mode>' (e.g. 'SSCFR IDV'); this gates whether the
        per-group crossovers or the single All crossover applies on the receiver.
        """

        spec = self._profile.introspection.get("crossover", {})
        set_prefix = spec.get("set_prefix") or spec.get("prefix") or "SSCFR"
        await self._send(f"{set_prefix} {mode}")

    async def async_set_speaker_size(self, group: str, token: str) -> None:
        """Set a speaker group's size (Large/Small) via the SSSPC command."""

        spec = self._profile.introspection.get("speaker_config", {})
        set_prefix = spec.get("set_prefix") or spec.get("prefix") or "SSSPC"
        await self._send(f"{set_prefix}{group} {token}")

    # Encoding helpers -----------------------------------------------------

    def _encode_control_value(self, spec: ControlSpec, value: Any) -> str | None:
        """Encode a Python value into the wire argument for a control."""

        kind = spec.kind
        if kind == "onoff":
            return (spec.on or "ON") if value else (spec.off or "OFF")
        if kind == "enum":
            # In the receiver's own spelling, where it has one (see the parser).
            digits = self._parser.digits.get(spec.id)
            if digits is not None and str(value).isdigit():
                return str(int(str(value))).zfill(digits)
            return str(value)
        if kind == "level":
            raw = self._profile.level_reference + float(value)
            return encode_half_step(raw)
        if kind == "centered":
            # Fixed-width integer offset around a centre (picture controls).
            width = spec.width or 3
            return encode_centered(float(value), spec.center or 0, width)
        if kind == "attenuation":
            return f"{abs(int(value)):0{spec.width or 2}d}"
        if kind == "integer":
            # Zero pad to the wire width the receiver expects (e.g. 3 for PSDELAY).
            width = spec.width or 0
            return str(int(value)).zfill(width)
        if kind == "minutes":
            minutes = int(value)
            if minutes <= 0:
                return spec.off or "OFF"
            return f"{minutes:03d}"
        return str(value)


def _reply_or_error(prefix: str) -> Callable[[str], bool]:
    """Match a reply to a query with this prefix, or the receiver's error answer."""

    def wanted(line: str) -> bool:
        return line.startswith(prefix) or line in ("?", "ERR", "ERROR")

    return wanted
