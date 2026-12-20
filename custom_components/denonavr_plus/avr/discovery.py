"""The discovery part of DenonAvrDevice: who the receiver is and what it has.

Reads Deviceinfo.xml (or, on 2010-2012 receivers, the main zone page and
the UPnP description), asks the receiver over a short telnet session what
it answers, and restores or stores the snapshot a later start is built from
(the fast start). Everything the entities are built from comes from here.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import re
from collections.abc import Awaitable, Sequence
from dataclasses import asdict, fields
from typing import Any
from xml.etree import ElementTree as ET
from .models import (
    ChannelDescriptor,
    DeviceInfo,
    Discovery,
    KnownAnswers,
    SourceDescriptor,
    ZoneDescriptor,
)
from .generation import legacy_device_info
from .parser import (
    TelnetParser,
    parse_device_info,
    parse_main_zone,
    parse_upnp_description,
    readable_sources,
)
from .profile import (
    OLDER,
    ControlSpec,
    profile_for_receiver,
    range_paths,
)
from .const import (
    REPLY_WAIT_OLDER,
)
from .transport.upnp import OLDER_DESCRIPTION_PATH, OLDER_PORT
from .transport import (
    GoformClient,
    UpnpClient,
    async_detect_port,
    async_probe,
    is_without_deviceinfo,
)
from .device_base import DeviceBase
_LOGGER = logging.getLogger(__name__)

#: A ModelName element with a name in it.
_MODEL_NAME = re.compile(r"<ModelName>\s*\*?\s*[^<\s]")


def _kept_device_info(snapshot: dict[str, Any] | None) -> str | None:
    """The last good Deviceinfo.xml of the snapshot, if it names the snapshot's model."""

    if not snapshot:
        return None
    kept = snapshot.get("device_info_xml")
    model = (snapshot.get("device") or {}).get("model_name")
    if not isinstance(kept, str) or not model or model not in kept:
        return None
    return kept

#: What a firmware update changes in the UPnP description (the device card
#: and the update entity show them).
VERSION_FIELDS = ("firmware_version", "firmware_revision", "network_module_version")
#: Asked first by the setup probe: answers kept from a receiver in standby
#: may be incomplete, so only those of a receiver that is on are kept.
POWER_QUERY = "PW?"
CHANNEL_TRIMS_QUERY = "CV?"
#: Asked of a receiver without Deviceinfo.xml (2010-2012) for its zones: a
#: zone that exists answers its power, source and volume.
LEGACY_ZONE_QUERIES = ("Z2?", "Z3?")
#: After the resync's last query: the time its answers take.
RESYNC_QUIET = 1.0
#: The snapshot holds everything the entities are built from; a start can
#: then skip asking (async_discover). Raised when that content changes.
LAYOUT_VERSION = 2


#: Zone names the receiver gives by default, as words without spaces.
_DEFAULT_ZONE_NAMES = frozenset({"main", "mainzone", "zone1", "zone2", "zone3", "zone4"})


def parse_zone_names(text: str | None, zones: dict[str, str]) -> dict[str, str]:
    """The names given to the zones, by zone id, from the setup interface's answer.

    A name the receiver gives by default (Main Zone, Zone2) is no name given,
    and is left out.
    """

    if not text:
        return {}
    try:
        root = ET.fromstring(text)  # noqa: S314 - the receiver on the local network
    except ET.ParseError:
        return {}
    names: dict[str, str] = {}
    for element in root.iter():
        zone = zones.get(element.tag)
        name = " ".join((element.text or "").split())
        if zone and name and name.replace(" ", "").lower() not in _DEFAULT_ZONE_NAMES:
            names[zone] = name
    return names


class DiscoveryMixin(DeviceBase):
    """Identity, capabilities, the snapshot and the wait for the first answers."""

    #: The last good Deviceinfo.xml, kept with the snapshot.
    _device_info_xml: str | None = None

    async def async_fetch_identity(self) -> DeviceInfo:
        """Fetch just the device identity (model name, MAC) over HTTP.

        Used by the config flow (including SSDP discovery) to validate the
        receiver and obtain the unique id without the heavier telnet probe that
        full discovery performs. Raises ConnectionError when unreachable.
        """

        text = await self._async_device_info()
        if is_without_deviceinfo(text):
            return await self._async_legacy_identity()
        return parse_device_info(text).device

    async def _async_legacy_identity(self) -> DeviceInfo:
        """The identity of a receiver without Deviceinfo.xml (2010-2012).

        Model, manufacturer and serial number come from the UPnP description
        on port 8080, as the denonavr library reads them for these receivers.
        Its main zone document must answer, or it is no receiver this
        integration can control. Raises ConnectionError otherwise.
        """

        if await self._goform.async_get_main_zone() is None:
            raise ConnectionError(f"No main zone document from {self._host}")
        xml_text = await UpnpClient(
            self._session, self._host, port=OLDER_PORT, path=OLDER_DESCRIPTION_PATH
        ).async_get_description()
        found = parse_upnp_description(xml_text) if xml_text else {}
        return legacy_device_info(
            found.get("model_name"), found.get("manufacturer"), found.get("serial_number")
        )

    async def _async_legacy_discovery(self) -> Discovery:
        """Discovery of a receiver without Deviceinfo.xml (2010-2012).

        Inputs, their names and sound modes from the main zone document; the
        zones from the answers to Z2? and Z3? over telnet. Every setting is
        then gated by its telnet answer, as on the AVR-X2000.
        """

        main_zone = await self._goform.async_get_main_zone()
        if main_zone is None:
            raise ConnectionError(f"No main zone document from {self._host}")
        discovered = parse_main_zone(main_zone, self._profile.listed_sound_modes)
        discovered.device = await self._async_legacy_identity()
        answered: set[str] = set()

        def feed(line: str) -> None:
            answered.update(zone for zone in ("Z2", "Z3") if line.startswith(zone))

        if not self._http_only:
            await async_probe(
                self._host,
                list(LEGACY_ZONE_QUERIES),
                feed,
                lambda: answered == {"Z2", "Z3"},
                deadline=1.5,
                reply_wait=REPLY_WAIT_OLDER,
            )
        for index in (2, 3):
            if f"Z{index}" not in answered:
                break
            discovered.zones.append(
                ZoneDescriptor(id=f"zone{index}", index=index, name=f"Zone {index}")
            )
        discovered.device.zone_count = len(discovered.zones)
        return discovered

    @property
    def http_port(self) -> int | None:
        """The goform port in use, once known (8080, or 80 on older receivers)."""

        return self._http_port

    async def _async_device_info(self) -> str:
        """Read Deviceinfo.xml, detecting the goform port the first time.

        Raises ConnectionError when the receiver cannot be reached.
        """

        if self._http_port is None:
            port, xml_text = await async_detect_port(self._session, self._host)
            self._http_port = port
            self._goform = GoformClient(self._session, self._host, port)
            return xml_text
        text = await self._goform.async_get_device_info()
        if text is None:
            raise ConnectionError(f"No Deviceinfo response from {self._host}")
        return text

    async def _async_device_info_or_kept(self, snapshot: dict[str, Any] | None) -> str:
        """Deviceinfo.xml, or the one of the last start for the receiver it came from.

        A receiver that has run for weeks can answer it garbled or without its
        model (an AVR-X2000 did) while telnet works. A receiver known from the
        last start is no problem then: its last good document stands in, and
        the setup goes on as usual. Raises ConnectionError when nothing
        answered (the receiver off), as before.
        """

        try:
            text = await self._async_device_info()
        except ConnectionError:
            kept = _kept_device_info(snapshot)
            if kept is None or not self._goform.last_garbled:
                raise
            _LOGGER.info(
                "%s answered its device description garbled; using the one from the last start",
                self._host,
            )
            self._device_info_xml = kept
            return kept
        if is_without_deviceinfo(text):
            return text
        if _MODEL_NAME.search(text):
            self._device_info_xml = text
            return text
        kept = _kept_device_info(snapshot)
        if kept is None:
            return text
        _LOGGER.info(
            "%s answered its device description without its model; using the one from the last start",
            self._host,
        )
        self._device_info_xml = kept
        return kept

    async def async_discover(
        self,
        known_answers: Sequence[KnownAnswers] = (),
        snapshot: dict[str, Any] | None = None,
    ) -> Discovery:
        """Fetch the Deviceinfo document and populate the discovery model.

        With a snapshot of the last start that fits (same model, its answers
        known), the rest comes from it instead of being asked, and fast_start
        is set: the caller starts at once and runs async_complete_fast_start.
        Raises ConnectionError when the receiver cannot be reached, so the
        config flow can report a clear failure.
        """

        started = asyncio.get_running_loop().time()
        xml_text = await self._async_device_info_or_kept(snapshot)
        self.setup_timings["deviceinfo"] = self._ms_since(started)
        # Tell the parser which feature blocks to read titles/labels from, using
        # the feature names the profile associates with its controls.
        feature_names = {
            spec.feature for spec in self._profile.controls.values() if spec.feature
        }
        enum_features = {
            spec.feature
            for spec in self._profile.controls.values()
            if spec.kind == "enum" and spec.feature
        }
        # Option lists published under another name (Resolution on an AVC-X3700H).
        for spec in self._profile.controls.values():
            for feature in spec.published_from:
                feature_names.add(feature)
                enum_features.add(feature)
        if is_without_deviceinfo(xml_text):
            discovered = await self._async_legacy_discovery()
        else:
            discovered = parse_device_info(
                xml_text,
                feature_names,
                enum_features,
                receiver_type=self._profile.receiver_type,
                value_ranges={
                    path
                    for spec in self._profile.controls.values()
                    for path in range_paths(spec)
                },
            )
        self._fit_profile(discovered.device)
        # Copy discovered data into our shared discovery object so the parser and
        # entities keep referencing a single instance.
        self._discovery.device = discovered.device
        # Like the denonavr library: an AVR-X answering on port 80 is the older
        # "avr-x" type (AVR-X2000), on 8080 "avr-x-2016".
        receiver_type = self._profile.receiver_type
        if self._http_port == 80 and discovered.device.hardware_type == receiver_type.get(
            "avr_x_type"
        ):
            discovered.device.hardware_type = receiver_type.get("avr_x_port80_type")
        self._discovery.features = discovered.features
        self._discovery.channels = discovered.channels
        self._discovery.zones = discovered.zones
        self._discovery.feature_names = discovered.feature_names
        self._discovery.option_labels = discovered.option_labels
        self._discovery.numeric_meta = discovered.numeric_meta
        self._discovery.volume = discovered.volume
        self._discovery.sound_mode_genres = discovered.sound_mode_genres
        # The authoritative source list comes from the telnet SSFUN/SSSOD
        # introspection (correct codes, names and visibility). Keep the Deviceinfo
        # source list only as a fallback for models without that introspection.
        self._fallback_sources = readable_sources(
            discovered.sources, self._profile.source_names
        )
        self._discovery.sources = []
        described = False
        if snapshot and snapshot.get("layout_version") == LAYOUT_VERSION:
            # The UPnP document (a few ms) first: its firmware version decides
            # whether the answers of the last start still hold.
            await self._timed("description", self._async_fetch_version_info())
            described = True
            if self._restore_layout(snapshot, known_answers):
                # Started from what the last start learned; the setup interface
                # and the receiver's own answers follow in the background
                # (async_complete_fast_start).
                self.fast_start = True
                self.setup_timings["discovery"] = self._ms_since(started)
                return self._discovery
        # Three independent reads, asked together so the setup waits for the
        # slowest instead of their sum: the UPnP description (firmware, serial
        # number), the setup interface (video, speakers, signal) and the telnet
        # introspection over its own short connection (sources, channels,
        # speaker configuration, sound modes, quick selects), which builds the
        # entities regardless of the persistent connection's later timing.
        await asyncio.gather(
            *([] if described else [self._timed("description", self._async_fetch_version_info())]),
            self._timed("setup_interface", self._async_discover_setup_interface()),
            *(
                []
                if self._http_only
                else [self._timed("introspection", self._async_probe_introspection())]
            ),
        )
        self._add_network_source()
        self._add_bluetooth_source()
        specs = self._answer_gated_controls()
        queries = {spec.query for spec in specs if spec.query}
        known = next(
            (item for item in known_answers if item.covers(self._discovery.device, queries)),
            None,
        )
        if known is not None:
            # Asked before (the capability check or an earlier start): no need
            # to ask again; an older receiver takes 10-15 s for it.
            self._discovery.answered = {spec.id for spec in specs if spec.query in known.answered}
            self.known_answers = known
        elif not self._http_only:
            await self._timed("answers", self._async_probe_answered(specs))
        self.setup_timings["discovery"] = self._ms_since(started)
        return self._discovery

    async def _async_discover_setup_interface(self) -> None:
        """Read what the setup interface (HTTPS 10443 or HTTP 11080) offers.

        The video setup's availability and values, whose present menus become
        discovery features (the telnet picture controls are gated on
        "PictureAdjust"), the speaker setup (amp assign) and the live signal.
        """

        await self._video_config.discover()
        self._discovery.features |= self._video_config.feature_flags()
        await self._speaker_config.discover()
        await self._read_dts_version()
        await self._read_zone_names()
        await self.async_refresh_signal()

    async def _read_dts_version(self) -> None:
        """The DTS decoder version from the setup interface's information page."""

        page = self._profile.grammar.get("information", {})
        if not page:
            return
        text = await self._webconfig.async_get(page["section"], int(page["type"]))
        if not text:
            return
        try:
            root = ET.fromstring(text)  # noqa: S314 - the receiver on the local network
        except ET.ParseError:
            return
        version = (root.findtext(page.get("dts_path", "Firmware/DTSVersion")) or "").strip()
        if version:
            self._discovery.device.dts_version = version

    async def _read_zone_names(self) -> None:
        """The names given to the zones on the receiver (setup interface).

        Read at each start, never taken from the last one: a name reset on
        the receiver must not place a zone (zone_rooms.py).
        """

        page = self._profile.grammar.get("zone_names", {})
        if not page:
            return
        text = await self._webconfig.async_get(page["section"], int(page["type"]))
        self._discovery.zone_names = parse_zone_names(text, page.get("zones", {}))

    def _restore_layout(
        self, snapshot: dict[str, Any] | None, known_answers: Sequence[KnownAnswers]
    ) -> bool:
        """Take the telnet and setup interface part of the discovery from a snapshot.

        Only a snapshot with the layout (LAYOUT_VERSION) of the same model, and
        only when the answers of the answer-gated controls are known; otherwise
        nothing is changed and the setup asks as before.
        """

        if not snapshot or snapshot.get("layout_version") != LAYOUT_VERSION:
            return False
        if (snapshot.get("device") or {}).get("model_name") != self._discovery.device.model_name:
            return False
        if not snapshot.get("sources") or not snapshot.get("configured_channels"):
            return False
        self._video_config.restore(snapshot.get("video_config"))
        self._speaker_config.restore(snapshot.get("speaker_setup"))
        features = self._discovery.features | self._video_config.feature_flags()
        specs = [
            spec
            for spec in self._answer_gated_controls()
            if not (spec.scope == "feature" and spec.feature in features)
        ]
        queries = {spec.query for spec in specs if spec.query}
        known = next(
            (item for item in known_answers if item.covers(self._discovery.device, queries)),
            None,
        )
        if known is None:
            self._video_config.restore({"avail": {}, "fields": {}, "collections": {}})
            self._speaker_config.restore({"avail": {}, "fields": {}, "collections": {}})
            return False
        discovery = self._discovery
        discovery.features = features
        discovery.answered = {spec.id for spec in specs if spec.query in known.answered}
        # A control answered once stays (as the coordinator keeps it).
        discovery.answered |= set(snapshot.get("answered") or [])
        self.known_answers = known
        self.preload_discovery(snapshot)
        # A snapshot from before the Bluetooth input was added to the list.
        self._add_bluetooth_source()
        self._webconfig.remember_port(snapshot.get("setup_port"))
        signal = snapshot.get("signal_supported")
        self._signal_supported = signal if isinstance(signal, bool) else None
        discovery.speaker_config = {
            group: set(values) for group, values in (snapshot.get("speaker_config") or {}).items()
        }
        if snapshot.get("channels"):
            names = {item.name for item in fields(ChannelDescriptor)}
            discovery.channels = [
                ChannelDescriptor(**{key: value for key, value in channel.items() if key in names})
                for channel in snapshot["channels"]
            ]
        state = self._state
        state.channel_levels = dict(snapshot.get("channel_levels") or {})
        state.channel_trims = dict(snapshot.get("channel_trims") or {})
        state.crossovers = dict(snapshot.get("crossovers") or {})
        state.speaker_sizes = dict(snapshot.get("speaker_sizes") or {})
        return True

    async def async_complete_fast_start(self) -> None:
        """After a start from the snapshot: read what was taken from it.

        The setup interface over HTTP now; the telnet part comes with the
        resync of the persistent connection. Waits until that has answered.
        """

        await self._async_discover_setup_interface()
        await self.async_await_ready()
        await self.async_await_resync()

    async def _timed(self, name: str, step: Awaitable[None]) -> None:
        """Run a discovery step and keep how long it took."""

        started = asyncio.get_running_loop().time()
        await step
        self.setup_timings[name] = self._ms_since(started)

    @staticmethod
    def _ms_since(started: float) -> int:
        return round((asyncio.get_running_loop().time() - started) * 1000)

    def discovery_snapshot(self) -> dict[str, Any]:
        """The part of the discovery the media players need, as plain data.

        Kept by the caller after every successful discovery, so the media
        players can be set up from it while the receiver does not answer.
        """

        discovery = self._discovery
        return {
            "device": asdict(discovery.device),
            "zones": [asdict(zone) for zone in discovery.zones],
            "sources": [asdict(source) for source in discovery.sources],
            "answered": sorted(discovery.answered),
            "known_answers": self.known_answers.as_dict() if self.known_answers else None,
            # What the resync brings and the entities are built from, so the
            # next start need not wait for it (preload_discovery).
            "configured_channels": sorted(discovery.configured_channels),
            "quick_select_names": {str(number): name for number, name in discovery.quick_select_names.items()},
            # The rest of what the entities are built from, for a start that
            # does not ask first (async_discover with the snapshot).
            "layout_version": LAYOUT_VERSION,
            # The last good Deviceinfo.xml, for a start where the receiver
            # answers it garbled or without its model.
            "device_info_xml": self._device_info_xml,
            "speaker_config": {
                group: sorted(values) for group, values in discovery.speaker_config.items()
            },
            "channels": [asdict(channel) for channel in discovery.channels],
            "channel_levels": dict(self._state.channel_levels),
            "channel_trims": dict(self._state.channel_trims),
            "crossovers": dict(self._state.crossovers),
            "speaker_sizes": dict(self._state.speaker_sizes),
            "video_config": self._video_config.snapshot(),
            "speaker_setup": self._speaker_config.snapshot(),
            "signal_supported": self._signal_supported,
            "setup_port": self._webconfig.port,
        }

    def preload_discovery(self, snapshot: dict[str, Any] | None) -> bool:
        """Take what the last start learned over telnet, for the same model.

        The speaker configuration, the quick select names and the sources
        come with the resync, several seconds after connecting; the entities
        are built from them. Taken from the last start, the setup only waits
        for the receiver's first answer; the resync then brings the current
        values, and the snapshot is saved again. Returns whether it applied.
        """

        if not snapshot or not snapshot.get("configured_channels"):
            return False
        device = snapshot.get("device") or {}
        if device.get("model_name") != self._discovery.device.model_name:
            return False
        # Only what the setup's own probe did not bring: its answers are newer.
        discovery = self._discovery
        if not discovery.configured_channels:
            discovery.configured_channels = set(snapshot["configured_channels"])
        if not discovery.quick_select_names:
            discovery.quick_select_names = {
                int(number): str(name)
                for number, name in (snapshot.get("quick_select_names") or {}).items()
            }
        if not discovery.sources:
            fields = {field.name for field in dataclasses.fields(SourceDescriptor)}
            discovery.sources = readable_sources(
                [
                    SourceDescriptor(**{key: value for key, value in source.items() if key in fields})
                    for source in snapshot.get("sources", [])
                ],
                self._profile.source_names,
            )
        return True

    async def async_await_resync(self, timeout: float = 60.0) -> None:
        """Wait until the queries of the resync are out and answered (quiet for a second)."""

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while self._telnet.queued and loop.time() < deadline:
            await asyncio.sleep(0.2)
        await asyncio.sleep(RESYNC_QUIET)

    def _fit_profile(self, device: DeviceInfo) -> None:
        """Apply the profile variants that fit the receiver, once.

        Older receivers encode some values differently, and Marantz names a
        few commands its own way; the profile's variants say how, by
        generation (port 80 until 2015, the 2013 encodings below CommApiVers
        0250) and by brand.
        """

        if self._profile.variants:
            return
        fitted = profile_for_receiver(
            self._profile,
            self._http_port,
            device.comm_api_version,
            device.brand_code,
            device.model_name,
        )
        if fitted is not self._profile:
            self._profile = fitted
            self._parser = TelnetParser(self._profile, self._discovery)

    def restore_discovery(self, snapshot: dict[str, Any]) -> None:
        """Fill the discovery from a snapshot, for a start without the receiver.

        Unknown keys are ignored, so a snapshot from another version still
        loads.
        """

        def known(cls: type, data: dict[str, Any]) -> dict[str, Any]:
            names = {item.name for item in fields(cls)}
            return {key: value for key, value in data.items() if key in names}

        discovery = self._discovery
        kept = snapshot.get("device_info_xml")
        self._device_info_xml = kept if isinstance(kept, str) else None
        discovery.device = DeviceInfo(**known(DeviceInfo, snapshot.get("device", {})))
        # The same variants as with the receiver answering: commands sent
        # once it does, and the values read, use its encodings.
        self._fit_profile(discovery.device)
        discovery.zones = [
            ZoneDescriptor(**known(ZoneDescriptor, zone)) for zone in snapshot.get("zones", [])
        ]
        discovery.sources = readable_sources(
            [
                SourceDescriptor(**known(SourceDescriptor, source))
                for source in snapshot.get("sources", [])
            ],
            self._profile.source_names,
        )

    async def _async_fetch_version_info(self) -> None:
        """Read firmware/serial and AIOS module versions from the UPnP document.

        Best effort: the goform Deviceinfo document omits these, but the UPnP
        (AIOS) description carries them. Any failure or missing field is left
        unset rather than guessed.
        """

        xml_text = await self._upnp.async_get_description()
        wanted: set[str] | None = None
        if not xml_text and self._http_port == 80:
            xml_text = await UpnpClient(
                self._session, self._host, port=OLDER_PORT, path=OLDER_DESCRIPTION_PATH
            ).async_get_description()
            # Only the identity: its model number is no network module version.
            wanted = {"manufacturer", "serial_number"}
        if not xml_text:
            return
        device = self._discovery.device
        for attr, value in parse_upnp_description(xml_text).items():
            if wanted is not None and attr not in wanted:
                continue
            if getattr(device, attr, None) is None:
                setattr(device, attr, value)

    async def _async_probe_introspection(self) -> None:
        """Populate the telnet-discovered model over a short lived connection.

        Separate from the persistent connection so discovery is deterministic at
        setup time. The raw socket handling lives in the telnet transport; this
        just supplies the queries and feeds the replies to the parser, stopping
        once the sources and speaker configuration have arrived.
        """

        queries = [
            spec["query"]
            for spec in self._profile.introspection.values()
            if spec.get("query")
        ]
        # The channel trims, for receivers without the SSLEV list (AVR-X2000):
        # their channels are known only from these.
        queries.append(CHANNEL_TRIMS_QUERY)
        def feed(line: str) -> None:
            self._parser.feed(line, self._state)

        await async_probe(
            self._host,
            queries,
            feed,
            lambda: bool(
                self._discovery.configured_channels and self._discovery.sources
            ),
        )

    def _add_network_source(self) -> None:
        """Offer the network source (SINET) where the source lists leave it out.

        An AVR-X2000 lists its network services (Favorites, Internet Radio …)
        in SSSOD but not NET itself, although it reports SINET when playing
        from the network and names NETWORK in Deviceinfo.
        """

        discovery = self._discovery
        # Only next to a list the receiver gave: without one, the Deviceinfo
        # list stands in later (async_await_ready).
        if (
            discovery.sources
            and discovery.supports("NETWORK")
            and not any(source.code == "NET" for source in discovery.sources)
        ):
            name = self._profile.source_names.get("NET", "NETWORK")
            discovery.sources.append(SourceDescriptor(code="NET", name=name))

    def _add_bluetooth_source(self) -> None:
        """Offer the Bluetooth input (SIBT) the source lists leave out.

        Receivers with Bluetooth list it among the inputs of Deviceinfo.xml,
        but none of those recorded here (AVR-X2600H, X2700H, X3600H,
        AVC-X3900H) names BT in SSFUN or SSSOD, nor did an AVR-X3400H
        (issue #13). The official integration offers it from the Deviceinfo
        list.
        """

        discovery = self._discovery
        # Only next to a list the receiver gave: without one, the Deviceinfo
        # list stands in later (async_await_ready) and has it already.
        if (
            discovery.sources
            and any(source.code == "Bluetooth" for source in self._fallback_sources)
            and not any(source.code == "BT" for source in discovery.sources)
        ):
            name = self._profile.source_names.get("BT", "Bluetooth")
            discovery.sources.append(SourceDescriptor(code="BT", name=name))

    def _answer_gated_controls(self) -> list[ControlSpec]:
        """The controls that exist on this receiver only if it answers their query."""

        return self._profile.controls_by_scope("answered") + [
            spec
            for spec in self._profile.feature_controls()
            if spec.scope == "feature"
            and not self._discovery.supports(spec.feature or "")
            # Picture levels: an answer says the encoding fits only where the
            # profile knows the receiver's generation (the older variant has
            # the AVR-X2000 scale); a newer receiver names PictureAdjust.
            and (spec.kind != "centered" or self._profile.variant == OLDER)
        ]

    async def _async_probe_answered(self, specs: list[ControlSpec]) -> None:
        """Ask the queries of the "answered" controls; keep those that answer.

        These controls (auto standby, triggers, IMAX, Auro-3D, Dirac …) have
        no Deviceinfo name to gate them, so the receiver's answer decides.
        So does it for a feature control whose name the receiver does not
        list: older receivers (AVR-X2000) name few features in Deviceinfo but
        answer MultEQ, Dynamic EQ, tone and the like over telnet.
        """

        queries = list(dict.fromkeys(spec.query for spec in specs if spec.query))
        if not queries:
            return
        # The power state tells whether the answers can be kept: in standby
        # some receivers do not answer every query.
        queries.insert(0, POWER_QUERY)
        # All queries are sent before reading; the receiver answers within
        # 200 ms. So the first pause of 0.4 s without a line ends it: a model
        # without these controls stays silent, and waiting for answers that
        # never come would only delay every start.
        # Older receivers (port 80, AVR-X2000) drop queries sent while they
        # still answer one: wait for each answer (the protocol promises one
        # within 200 ms). They are also the ones that name few functions, so
        # their probe is long.
        await async_probe(
            self._host,
            queries,
            self._feed_quietly,
            _answers_done,
            deadline=2.0,
            reply_wait=REPLY_WAIT_OLDER if self._http_port == 80 else 0.0,
        )
        self._discovery.answered = {spec.id for spec in specs if spec.id in self._state.values}
        if self._state.system_power:
            asked = frozenset(query for query in queries if query != POWER_QUERY)
            device = self._discovery.device
            self.known_answers = KnownAnswers(
                device.model_name,
                device.firmware_version,
                asked,
                frozenset(spec.query for spec in specs if spec.id in self._discovery.answered and spec.query),
            )

    def _feed_quietly(self, line: str) -> None:
        """Feed a line to the state without notifying (setup is not done yet)."""

        self._parser.feed(line, self._state)

    async def async_await_ready(self, timeout: float = 8.0, *, preloaded: bool = False) -> None:
        """Wait, best effort, until the initial resync has populated state.

        This lets the platforms build the right entities at setup time. We wait
        for the core state, the channel calibration list (SSLEV) AND the speaker
        configuration (SSSPC), because the latter decides which channel entities
        are enabled by default. It never raises; on timeout it returns with
        whatever has arrived so far (falling back to "all channels enabled").
        """

        loop = asyncio.get_running_loop()
        started = loop.time()
        # Without telnet nothing of the resync will come.
        deadline = started + (0 if self._http_only else timeout)
        while loop.time() < deadline:
            # Channel levels come from SSLEV, or from CV on receivers without it
            # (AVR-X2000), which waited the whole timeout on every start.
            levels = self._state.channel_levels or self._state.channel_trims
            if self._state.system_power is not None and (
                # Preloaded: the channels are known; only the first answer.
                (preloaded and (self._discovery.channels or levels))
                or (levels and self._discovery.configured_channels)
            ):
                break
            await asyncio.sleep(0.1)
        self.setup_timings["ready" if not preloaded else "ready_preloaded"] = self._ms_since(started)
        # If the telnet introspection produced no sources, fall back to the
        # Deviceinfo source list so the media player still has a source list.
        if not self._discovery.sources and self._fallback_sources:
            self._discovery.sources = self._fallback_sources

    async def async_refresh_versions(self) -> bool:
        """Read the firmware versions again; True when one changed."""

        xml_text = await self._upnp.async_get_description()
        if not xml_text:
            return False
        parsed = parse_upnp_description(xml_text)
        device = self._discovery.device
        changed = False
        for attr in VERSION_FIELDS:
            value = parsed.get(attr)
            if value is not None and value != getattr(device, attr):
                setattr(device, attr, value)
                changed = True
        return changed

    async def _refresh_versions_quietly(self) -> None:
        """async_refresh_versions as a background task: report, never raise."""

        try:
            if await self.async_refresh_versions():
                self._schedule_update()
        except Exception as err:  # noqa: BLE001 - a background task must not raise
            _LOGGER.debug("Reading the versions of %s failed: %s", self._host, err)

def _answers_done() -> bool:
    """For the setup probe of the model-dependent controls: done at the first pause."""

    return True
