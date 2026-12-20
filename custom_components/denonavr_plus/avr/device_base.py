"""What the parts of DenonAvrDevice share.

DenonAvrDevice (device.py) is split by topic into mixins: discovery.py,
refresh.py, media.py, tuner.py, http_fallback.py. Each derives from DeviceBase, so
the state and transports they share, and the calls from one part into
another, are declared once and type checked. The device sets every attribute
in its __init__; nothing here runs.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Coroutine
from datetime import datetime
from typing import TYPE_CHECKING, Any

import aiohttp

from .graphic_eq import GraphicEqController
from .models import AvrState, Discovery, KnownAnswers, SourceDescriptor
from .parser import TelnetParser
from .profile import ProtocolProfile
from .transport import GoformClient, HeosClient, TelnetClient, UpnpClient, WebConfigClient
from .setup_page import SetupPageController


class DeviceBase:
    """The state and transports of one receiver, shared by the device's parts."""

    _host: str
    _heos_enabled: bool
    _session: aiohttp.ClientSession
    _http_port: int | None
    known_answers: KnownAnswers | None
    _media_task: asyncio.Future[None] | None
    #: The tuner preset names were asked for (tuner.py): with the tuner idle,
    #: and while it plays.
    _tuner_names_asked: set[bool]
    _profile: ProtocolProfile
    _discovery: Discovery
    _state: AvrState
    _parser: TelnetParser
    _goform: GoformClient
    _upnp: UpnpClient
    _webconfig: WebConfigClient
    _telnet: TelnetClient
    _heos: HeosClient
    _video_config: SetupPageController
    _graphic_eq: GraphicEqController
    _signal_supported: bool | None
    _signal_handle: asyncio.TimerHandle | None
    _speaker_config: SetupPageController
    _update_callback: Callable[[], None] | None
    _reply_listeners: list[Callable[[str], None]]
    _refused_sources: dict[str, set[str]]
    _http_values: set[str]
    _http_short_pages: set[str]
    _http_reads: dict[float, asyncio.TimerHandle]
    _http_burst_since: float
    _http_read_lock: asyncio.Lock
    _update_handle: asyncio.TimerHandle | None
    _pending_tasks: set[asyncio.Task[Any]]
    _refresh_groups: dict[str, dict[str, Any]]
    _refresh_scheduled: set[str]
    _seen_triggers: set[str]
    _last_lines: dict[str, str]
    _sound_modes_asked_at: float | None
    _sound_modes_pending: int
    setup_timings: dict[str, int]
    fast_start: bool
    _available: bool
    _connected_before: bool
    _link_drops: deque[datetime]
    _stopping: bool
    _http_reachable: bool
    _http_only: bool
    _fallback_sources: list[SourceDescriptor]

    if TYPE_CHECKING:
        # Calls from one part into another; each is defined in exactly one
        # of them or in device.py.

        async def _send(self, command: str) -> None: ...

        async def async_set_power(self, zone_id: str, on: bool) -> None: ...

        async def async_select_source(self, zone_id: str, name: str) -> None: ...

        def zone_source(self, zone_id: str) -> str | None: ...

        def _schedule_update(self) -> None: ...

        def _main_zone_id(self) -> str: ...

        async def async_refresh_signal(self) -> None: ...

        async def _refresh_versions_quietly(self) -> None: ...

        def _create_task(self, coro: Coroutine[Any, Any, Any]) -> None: ...
