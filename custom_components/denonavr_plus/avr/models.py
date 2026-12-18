"""Data models for the Denon AVR client library.

Two kinds of data are represented here:

* Discovery data (DeviceInfo, SourceDescriptor, ChannelDescriptor, Discovery):
  the receiver's own description of how it is configured. This is populated once
  at connect time (and can be refreshed) by parsing the Deviceinfo XML tree and
  the telnet "SS" introspection responses. It is the single source of truth for
  which inputs and channels exist and what they are called. None of it is
  hardcoded; it all comes from the device.

* Volatile state (ZoneState, AvrState): the live values that change while using
  the receiver. These are updated continuously from telnet push events.

All fields are optional and default to None/empty because the receiver reports
its state incrementally. Consumers must treat None as "unknown".
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DeviceInfo:
    """Static device identity, discovered from the receiver."""

    model_name: str | None = None
    # Read from the UPnP description (Denon or Marantz); the HA layer falls back
    # to "Denon" for display when the description is unavailable.
    manufacturer: str | None = None
    mac_address: str | None = None
    serial_number: str | None = None
    firmware_version: str | None = None
    hardware_type: str | None = None
    # CommApiVers from Deviceinfo.xml (e.g. 210 for 2013, 300 for 2014-2015,
    # 301 from 2016); None when the receiver reports none (2010-2012).
    comm_api_version: int | None = None
    # BrandCode from Deviceinfo.xml: 0 Denon, 1 Marantz.
    brand_code: int | None = None
    # ProductCategory from Deviceinfo.xml: 1 AV receiver, 2 system (network
    # CD receivers such as the M-CR510 and the DRA-N4).
    product_category: int | None = None
    # HEOS/AIOS network module identifiers; the module version is the
    # device card's hardware version.
    network_module_version: str | None = None
    firmware_revision: str | None = None
    # The port Denon's AVR Remote app sends AppCommand0300.xml to
    # (DMH:X_WebAPIPort of the UPnP description; claude/apk-analysis.md
    # section 14). 8080 on the recorded AVR-X3600H and AVC-X3900H.
    web_api_port: str | None = None
    # The DTS decoder version, from the setup interface's information page
    # (general, type 12) or the telnet line SSINFFRMDTS; None until either.
    dts_version: str | None = None
    zone_count: int = 1

    @property
    def interface_text(self) -> str | None:
        """The interface level as the device card shows it (its model id).

        CommApiVers names the generation (avr/generation.py); it helps with
        support without opening the diagnostics.
        """

        if self.comm_api_version is None:
            return None
        return f"CommApiVers {self.comm_api_version:04d}"

    @property
    def firmware_text(self) -> str | None:
        """The firmware as the device card shows it, with the DTS decoder where known."""

        if self.firmware_version and self.dts_version:
            return f"{self.firmware_version} (DTS {self.dts_version})"
        return self.firmware_version


@dataclass
class SourceDescriptor:
    """A selectable input source as described by the receiver itself.

    `code` is the identifier the receiver uses on the wire (the token after
    SI... and SSFUN...). `name` is the display name the receiver reports, which
    reflects any rename the user configured. `visible` mirrors the receiver's
    USE/DEL flag so hidden inputs can be left out of the selectable list.
    """

    code: str
    name: str
    visible: bool = True


@dataclass
class ChannelDescriptor:
    """A speaker channel as described by the receiver (code plus display name)."""

    code: str
    name: str


@dataclass
class ZoneDescriptor:
    """A zone as discovered from the receiver.

    `index` is the 1 based zone number (1 is the main zone). `is_main` marks the
    zone that uses the core control tokens; additional zones use the 'Z<index>'
    prefix. `name` is a generic label derived from the index; the main zone uses
    the device name and carries None here.
    """

    id: str
    index: int
    name: str | None = None
    is_main: bool = False


@dataclass(frozen=True)
class KnownAnswers:
    """Which setup queries a receiver answered, from an earlier probe or check.

    With it a start can skip asking them again: the answers of a model with a
    firmware do not change. `asked` are the queries that were put to it, so a
    query added in a later release is still asked.
    """

    model: str | None
    firmware: str | None
    asked: frozenset[str]
    answered: frozenset[str]

    def covers(self, device: DeviceInfo, queries: set[str]) -> bool:
        """Whether these answers are of this receiver and cover these queries."""

        return (
            self.model == device.model_name
            and self.firmware == device.firmware_version
            and queries <= self.asked
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "model": self.model,
            "firmware": self.firmware,
            "asked": sorted(self.asked),
            "answered": sorted(self.answered),
        }

    @classmethod
    def from_dict(cls, data: dict[str, object] | None) -> KnownAnswers | None:
        """Read what as_dict wrote; None for anything else."""

        if not isinstance(data, dict):
            return None
        asked, answered = data.get("asked"), data.get("answered")
        if not isinstance(asked, list) or not isinstance(answered, list):
            return None
        model, firmware = data.get("model"), data.get("firmware")
        return cls(
            model if isinstance(model, str) else None,
            firmware if isinstance(firmware, str) else None,
            frozenset(str(query) for query in asked),
            frozenset(str(query) for query in answered),
        )

    @classmethod
    def from_check(cls, result: dict[str, object] | None) -> KnownAnswers | None:
        """The answers of a capability check (capability_check.py result)."""

        if not isinstance(result, dict) or not isinstance(result.get("queries"), dict):
            return None
        queries: dict[str, dict[str, object]] = result["queries"]  # type: ignore[assignment]
        model, firmware = result.get("model"), result.get("firmware")
        return cls(
            model if isinstance(model, str) else None,
            firmware if isinstance(firmware, str) else None,
            frozenset(queries),
            frozenset(query for query, answer in queries.items() if answer.get("result") == "answered"),
        )


@dataclass
class Discovery:
    """The receiver's self description, assembled from device published data."""

    device: DeviceInfo = field(default_factory=DeviceInfo)
    features: set[str] = field(default_factory=set)
    sources: list[SourceDescriptor] = field(default_factory=list)
    channels: list[ChannelDescriptor] = field(default_factory=list)
    zones: list[ZoneDescriptor] = field(default_factory=list)
    # Quick select presets discovered from the receiver (SSQSNZMA): number -> name.
    quick_select_names: dict[int, str] = field(default_factory=dict)
    # The names given to the zones on the receiver, by zone id, where one is
    # not the default (the setup interface's Zone Rename).
    zone_names: dict[str, str] = field(default_factory=dict)
    # Raw SSSPC speaker configuration (group code -> set of reported values) and
    # the derived set of configured channel codes. Both come from the receiver.
    speaker_config: dict[str, set[str]] = field(default_factory=dict)
    configured_channels: set[str] = field(default_factory=set)
    # All modes the receiver currently offers across every genre group (from
    # OPSMLALL), rebuilt per response in the receiver's own order. This is the
    # flat "all modes" list for the media player. Note it is signal dependent:
    # the receiver only lists modes applicable to the current audio signal.
    all_sound_modes: list[str] = field(default_factory=list)
    # Sound modes grouped by the receiver's genre code (from OPSMLALL), and the
    # display name per genre (correlated with the Deviceinfo genre list). This
    # lets us expose one select per group in addition to the flat list.
    sound_mode_groups: dict[str, list[str]] = field(default_factory=dict)
    sound_mode_genres: dict[str, str] = field(default_factory=dict)
    # The modes actually selectable in the CURRENT context/group (from OPSML).
    # This is context aware and includes modes that OPSMLALL omits, such as Auto.
    current_sound_modes: list[str] = field(default_factory=list)
    # Their numbers in that list (OPSML 030... is 3), as the app picks them
    # (SetSoundModeList, avr/appcommand.py).
    current_sound_mode_numbers: dict[str, int] = field(default_factory=dict)
    # Display title the receiver publishes for a feature, keyed by feature name
    # (for example 'MultEq' -> 'MultEQ XT32'). Used for entity names.
    feature_names: dict[str, str] = field(default_factory=dict)
    # Option display labels the receiver publishes for enum controls, keyed by
    # the receiver feature name (for example 'DynamicCompression'). Ordered.
    option_labels: dict[str, list[str]] = field(default_factory=dict)
    # Numeric metadata (min/max/step/default in dB) the receiver publishes for
    # level style controls, keyed by feature name or channel code.
    numeric_meta: dict[str, dict[str, float]] = field(default_factory=dict)
    # Master volume scale as published by the receiver's Volume block:
    # 'reference' is the absolute value that equals 0.0 dB, 'step' the increment,
    # 'absolute_max' the highest absolute value. Empty when not published.
    volume: dict[str, float] = field(default_factory=dict)
    # Controls of scope "answered" (no Deviceinfo name to gate them), and
    # feature controls whose name Deviceinfo lacks, that the receiver answered
    # at setup; only these get entities.
    answered: set[str] = field(default_factory=set)

    def supports(self, function_name: str) -> bool:
        """Return True when the receiver advertises the given capability."""

        return function_name in self.features

    def has_control(self, scope: str, feature: str | None, control_id: str) -> bool:
        """Whether a profile control applies to this receiver.

        core: always. feature: the receiver names the feature in Deviceinfo,
        or answered the control's query at setup (older receivers name few).
        answered: the receiver answered the control's query at setup.
        """

        if scope == "core":
            return True
        if scope == "answered":
            return control_id in self.answered
        return self.supports(feature or "") or control_id in self.answered

    def visible_sources(self) -> list[SourceDescriptor]:
        """Return the sources that are not hidden by the user."""

        return [source for source in self.sources if source.visible]

    def source_name(self, code: str) -> str | None:
        """Return the display name for a source code, if known."""

        for source in self.sources:
            if source.code == code:
                return source.name
        return None

    def source_code(self, name: str) -> str | None:
        """Return the source code for a display name, if known."""

        for source in self.sources:
            if source.name == name:
                return source.code
        return None

    def channel_name(self, code: str) -> str:
        """Return the display name for a channel code, falling back to the code."""

        for channel in self.channels:
            if channel.code == code:
                return channel.name
        return code


@dataclass
class ZoneState:
    """Volatile state of a single zone (main zone or zone 2)."""

    power: bool | None = None
    volume_raw: float | None = None
    volume_max_raw: float | None = None
    muted: bool | None = None
    source: str | None = None


@dataclass(frozen=True)
class ZoneSnapshot:
    """What a zone was doing, to put it back after an announcement.

    The sound mode is not kept: the receiver remembers it per input, so
    restoring the input restores it.
    """

    power: bool | None
    source: str | None
    volume_raw: float | None
    muted: bool | None


@dataclass
class NowPlaying:
    """Now-playing media on the receiver's network player, from the HEOS CLI.

    Populated only while a network/streaming source is active; hardware inputs
    (TV, CD, ...) leave it empty. `state` is the HEOS transport state
    ('play' / 'pause' / 'stop'); `media_type` is 'song' or 'station'.
    """

    state: str | None = None
    media_type: str | None = None
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    image_url: str | None = None
    # Seconds, and the wall clock time (epoch) the position was reported at.
    position: float | None = None
    duration: float | None = None
    position_at: float | None = None
    # off / on_all / on_one, and shuffle on or off.
    repeat: str | None = None
    shuffle: bool | None = None
    # The HEOS music source it comes from (TuneIn, Spotify, Local Music ...),
    # the station of a radio, and its place in the HEOS queue.
    service: str | None = None
    station: str | None = None
    queue_id: int | None = None
    # The last playback error HEOS reported, until something plays again.
    error: str | None = None

    @property
    def active(self) -> bool:
        """True when the network player is actually playing or paused."""

        return self.state in ("play", "pause")


@dataclass
class GraphicEqState:
    """Manual graphic-EQ state read from the setup config API (port 10443).

    Reflects the currently-selected channel: ``bands`` maps each band's wire tag
    (for example ``Eq63Hz``) to its gain in dB. ``speaker_selection`` is the wire
    code ("1" L/R, "2" Each, "3" All); ``channel_index`` is the selected channel.
    Empty until the first read, and only meaningful while the model has a graphic
    EQ. The on/off state is carried separately by the telnet ``graphic_eq`` value.
    """

    speaker_selection: str | None = None
    channel_index: int | None = None
    bands: dict[str, float] = field(default_factory=dict)
    # Per-index enable flags for the adjustable channels (SelectableSpeaker),
    # one character per channel index ("3" = enabled). Drives the channel list.
    selectable: str = ""


@dataclass
class AvrState:
    """Complete volatile state of the receiver as parsed from telnet events.

    The state is kept generic so it mirrors whatever controls the profile knows
    and the receiver reports, rather than a fixed set of named fields:

    * `zones` holds the per zone power/volume/mute/source (main, zone2).
    * `values` holds every other control keyed by its profile control id
      (for example 'bass', 'multeq', 'sound_mode'); values are already decoded.
    * `readonly` holds the read only audio information keyed by its id
      (for example 'sample_rate', 'decoder').
    * `channel_levels` and `channel_trims` hold per channel dB offsets keyed by
      the receiver channel code.
    * `crossovers` holds the crossover frequency in Hz per speaker group, keyed
      by the receiver's speaker group code.
    """

    system_power: bool | None = None
    # The receiver's master volume display mode ('Relative' shows dB around the
    # 0 dB reference, 'Absolute' shows the raw 0..max scale). From StatusLite.
    volume_display: str | None = None
    zones: dict[str, ZoneState] = field(default_factory=dict)
    values: dict[str, object] = field(default_factory=dict)
    readonly: dict[str, str | None] = field(default_factory=dict)
    # Live video and channel information from the setup interface, keyed as
    # avr/signal_info.py names it; empty on receivers without it.
    signal: dict[str, str | None] = field(default_factory=dict)
    # What the HDMI sink (the TV) takes, from the HDMI diagnosis the receiver
    # sends by itself (SYHDMIDIAG<field> <value>), keyed by field: MAXRES,
    # HDR, DVN (Dolby Vision), HDCP22 … Empty until it sends one.
    hdmi_sink: dict[str, str] = field(default_factory=dict)
    channel_levels: dict[str, float] = field(default_factory=dict)
    channel_trims: dict[str, float] = field(default_factory=dict)
    channel_distances: dict[str, float] = field(default_factory=dict)
    # What the distances are in, from SSSDESTP: "m", "ft", or "delay" while a
    # Dirac Live filter is active (then they are no distances).
    distance_unit: str = "m"
    # Per speaker group crossover frequency in Hz, keyed by the receiver's
    # speaker group code (FRO, CEN, SUA, ...). Crossover is a group setting, not
    # a per channel one, so this is keyed by group rather than channel.
    crossovers: dict[str, int] = field(default_factory=dict)
    # Per speaker group size token from SSSPC, keyed by group code. Regular
    # groups report LAR/SMA (Large/Small) or the absent token; the count groups
    # (subwoofer, surround back) report presence/count tokens instead.
    speaker_sizes: dict[str, str] = field(default_factory=dict)
    # Now-playing media for network sources, from the HEOS CLI (see transport).
    now_playing: NowPlaying = field(default_factory=NowPlaying)
    # Manual graphic-EQ state is owned by the device's GraphicEqController, not
    # here, because it is read from the setup config API rather than telnet.

    def zone(self, zone_id: str) -> ZoneState:
        """Return the ZoneState for a zone id, creating it on first access."""

        if zone_id not in self.zones:
            self.zones[zone_id] = ZoneState()
        return self.zones[zone_id]
