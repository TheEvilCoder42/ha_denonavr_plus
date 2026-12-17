"""Diagnostics support for the Denon AVR Plus integration.

Dumps the discovery model and the current state so issues can be debugged
without direct access to the receiver. No credentials are involved. The MAC
address and the serial number are redacted, and the host address is never
included (AGENTS.md rule 6). The logs of what the receiver said are
anonymised like the receiver check, the name given to the receiver too.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import ATTR_SUPPORTED_FEATURES, CONF_HOST
from homeassistant.core import HomeAssistant

from . import chime, linked_players, markers, setup_report

from .avr import capability_check
from .avr.device import DenonAvrDevice
from .avr.generation import generation_of
from .avr.models import DeviceInfo
from .coordinator import DenonAvrConfigEntry

TO_REDACT = {"mac_address", "serial_number"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: DenonAvrConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""

    coordinator = entry.runtime_data
    device = coordinator.device
    discovery = device.discovery
    state = device.state

    return {
        "available": device.available,
        "start_path": coordinator.start_path,
        "http_port": device.http_port,
        "setup_port": device.setup_port,
        # The receiver generation (docs/COMPATIBILITY.md); None: not described.
        "generation": (
            None if (generation := generation_of(discovery.device)) is None else generation.key
        ),
        # The capability check, with addresses already replaced (None: not run).
        "capability_check": coordinator.capabilities.result,
        # The command test (None: not run).
        "command_test": coordinator.command_test.result,
        # How long each part of the discovery at the last start took.
        "setup_timings_ms": device.setup_timings,
        # Started from the last start's discovery without asking (fast start).
        "telnet_response_ms": (
            None
            if device.telnet_response_time is None
            else round(device.telnet_response_time * 1000)
        ),
        # When the telnet link went down (UTC, oldest first): many in a short
        # time mean another program takes the one session over, or the network.
        "telnet_link_drops": [drop.isoformat() for drop in device.link_drops],
        # The speaker and room setup as the receiver reports it (setup_report.py).
        "setup_report": setup_report.report(device),
        "device": async_redact_data(asdict(discovery.device), TO_REDACT),
        "features": sorted(discovery.features),
        "zones": [asdict(zone) for zone in discovery.zones],
        # The names given to the zones on the receiver, for their rooms (zone_rooms.py).
        "zone_names": dict(discovery.zone_names),
        "sources": [asdict(source) for source in discovery.sources],
        "channels": [asdict(channel) for channel in discovery.channels],
        "feature_names": discovery.feature_names,
        "option_labels": discovery.option_labels,
        "numeric_meta": discovery.numeric_meta,
        "all_sound_modes": discovery.all_sound_modes,
        "current_sound_modes": discovery.current_sound_modes,
        "media": _media(device),
        # Sources a zone did not switch to since Home Assistant started.
        "refused_sources": {
            zone.id: sorted(device.refused_sources(zone.id)) for zone in discovery.zones
        },
        # The last telnet lines, "<" received, ">" sent: what the receiver said.
        "communication_log": _anonymised(device.communication_log, discovery.device),
        # The same for HEOS, without payloads, account, password or URLs.
        "heos_log": _anonymised(device.heos_log, discovery.device),
        "state": {
            "system_power": state.system_power,
            "zones": {zone_id: asdict(zone) for zone_id, zone in state.zones.items()},
            "values": state.values,
            "readonly": state.readonly,
            "signal": state.signal,
            # Whether the setup interface answers for the live signal (the
            # input channels): without it, the signal values come from telnet.
            "signal_supported": device.signal_supported,
            # The last sound mode requests over HTTP and the receiver's answers.
            "sound_mode_http": device.sound_mode_http,
            "hdmi_sink": state.hdmi_sink,
            "channel_levels": state.channel_levels,
            "channel_trims": state.channel_trims,
        },
        # What is set in the options (zones, sources, names, playback), and
        # the linked players as Home Assistant has them now. The markers that
        # were options before 1.7 (still there for going back) are left out:
        # the unique ids a group turned on carry the MAC address.
        "options": async_redact_data(
            {
                key: value
                for key, value in entry.options.items()
                if key not in markers.PERSISTENT + markers.PENDING
            },
            TO_REDACT | {CONF_HOST, chime.OPT_CHIME_URL},
        ),
        "markers": _markers(coordinator),
        "linked_players": _linked_players(hass, entry),
    }


def _markers(coordinator: Any) -> dict[str, Any]:
    """The integration's own markers, the entities a group turned on as a count."""

    kept = coordinator.markers
    return {
        "channels_applied": kept.get(markers.CHANNELS_APPLIED),
        "channels_initialized": kept.get(markers.CHANNELS_INITIALIZED),
        "zone2_sources_asked": kept.get(markers.ZONE2_SOURCES_ASKED),
        "entities_a_group_turned_on": len(kept.get(markers.GROUP_ENABLED) or []),
        "pending": [key for key in markers.PENDING if kept.get(key)],
    }


def _linked_players(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> dict[str, Any]:
    """Each linked input: its player, the player's state and features, who plays it.

    No titles or artwork: the diagnostics are attached to public issues.
    """

    coordinator = entry.runtime_data
    found: dict[str, Any] = {}
    for code, link in linked_players.links(dict(entry.options)).items():
        state = hass.states.get(link.entity_id)
        found[code] = {
            "player": link.entity_id,
            "follow": link.follow,
            "full_volume": link.full_volume,
            "player_state": state.state if state is not None else None,
            "player_features": (
                int(state.attributes.get(ATTR_SUPPORTED_FEATURES, 0)) if state is not None else None
            ),
            "played_by": [
                zone
                for zone in coordinator.shown_zones
                if coordinator.data.zone(zone).power
                and coordinator.device.zone_source(zone) == code
            ],
        }
    return found


def _media(device: DenonAvrDevice) -> dict[str, Any]:
    """How now playing and playback reach the receiver, and how it answered.

    Which now-playing fields are filled, not what they say: the diagnostics
    are attached to public issues, and the cover URL holds an address.
    """

    now = device.state.now_playing
    return {
        "heos_enabled": device.heos_enabled,
        "heos_connected": device.heos_connected,
        "telnet_media": device.telnet_media,
        "transport_available": device.transport_available,
        "can_play_url": device.can_play_url,
        "heos_command_results": device.heos_command_results,
        "now_playing": {
            "state": now.state,
            "media_type": now.media_type,
            "repeat": now.repeat,
            "shuffle": now.shuffle,
            "duration": now.duration,
            "has_position": now.position is not None,
            "has": [
                name
                for name in ("title", "artist", "album", "image_url")
                if getattr(now, name)
            ],
        },
    }


def _anonymised(log: list[str], device: DeviceInfo) -> list[str]:
    """Log lines with what identifies the receiver or its owner replaced.

    As in the receiver check: the name given to the receiver (NSFRN) wherever
    it appears, MAC, serial number, addresses and e-mail addresses. Each line
    is "time < reply" or "time > command"; only the part after the arrow is
    the receiver's.
    """

    heads, bodies = [], []
    for line in log:
        head, arrow, body = line.partition(" < ") if " < " in line else line.partition(" > ")
        heads.append(head + arrow if arrow else "")
        bodies.append(body if arrow else line)
    clean = capability_check.anonymise(
        bodies, macs=(device.mac_address,), serials=(device.serial_number,)
    )
    return [head + body for head, body in zip(heads, clean, strict=True)]
