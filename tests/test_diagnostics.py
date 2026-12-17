"""Tests for diagnostics.py."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.denonavr_plus.avr.transport import UpnpClient
from custom_components.denonavr_plus.const import DOMAIN

from .fakes import HOST, FakeHeos, FakeTelnet


async def test_diagnostics_redact_the_mac(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    FakeTelnet.instances[-1].push("PWON", "ZMON", "MV40")
    result: dict[str, Any] = await get_diagnostics_for_config_entry(
        hass, hass_client, loaded_entry
    )
    assert result["device"]["model_name"] == "AVC-X3700H"
    assert result["device"]["mac_address"] == "**REDACTED**"
    assert result["available"] is True
    assert result["telnet_response_ms"] == 42
    # The setup interface was not read in this test.
    assert result["setup_port"] is None
    assert result["start_path"] == "full"
    assert result["generation"] == "2016"
    # Where the start spent its time, part by part.
    assert {"deviceinfo", "description", "setup_interface", "introspection", "discovery", "ready"} <= set(
        result["setup_timings_ms"]
    )
    assert [zone["id"] for zone in result["zones"]] == ["main", "zone2"]
    assert result["state"]["zones"]["main"]["volume_raw"] == 40.0


SERIAL = "SERIAL0000000"
UPNP_DESCRIPTION = (
    '<root xmlns="urn:schemas-upnp-org:device-1-0"><device>'
    "<manufacturer>Denon</manufacturer>"
    f"<serialNumber>{SERIAL}</serialNumber>"
    "</device></root>"
)


async def test_diagnostics_contain_no_address_mac_or_serial(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    receiver_network: Any,
) -> None:
    """AGENTS.md rule 6: no address, MAC or serial number anywhere in the dump."""
    with patch.object(
        UpnpClient, "async_get_description", AsyncMock(return_value=UPNP_DESCRIPTION)
    ):
        entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST})
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.device.discovery.device.serial_number == SERIAL

    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    dump = json.dumps(result).lower()
    assert result["device"]["serial_number"] == "**REDACTED**"
    for private in (SERIAL, HOST, "0123456789ab", "01:23:45:67:89:ab"):
        assert private.lower() not in dump


async def test_diagnostics_show_how_media_reaches_the_receiver(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """Which now-playing fields are filled and how HEOS answered, not what plays."""
    heos = FakeHeos.instances[-1]
    heos.connected = True
    heos.command_results = {"browse/play_stream": {"result": "success"}}
    heos.on_update(
        {
            "state": "play",
            "media_type": "station",
            "title": "Private Title",
            "artist": "Someone",
            "album": None,
            "image_url": f"http://{HOST}/art.jpg",
            "position": 3.0,
            "duration": None,
            "position_at": 1000.0,
            "repeat": "off",
            "shuffle": False,
        }
    )
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)

    media = result["media"]
    assert media["heos_connected"] is True
    assert media["telnet_media"] is False
    assert media["can_play_url"] is True
    assert media["heos_command_results"] == {"browse/play_stream": {"result": "success"}}
    assert media["now_playing"] == {
        "state": "play",
        "media_type": "station",
        "repeat": "off",
        "shuffle": False,
        "duration": None,
        "has_position": True,
        "has": ["title", "artist", "image_url"],
    }
    dump = json.dumps(result)
    assert "Private Title" not in dump and HOST not in dump


async def test_diagnostics_hold_the_telnet_lines_and_refused_sources(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """What went over telnet explains a result the state alone does not."""
    FakeTelnet.instances[-1].log = ["12:00:00.000 > MS?", "12:00:00.060 < MSSTEREO"]
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert result["communication_log"] == ["12:00:00.000 > MS?", "12:00:00.060 < MSSTEREO"]
    assert result["refused_sources"] == {"main": [], "zone2": []}
    # Whether the input channels come from the setup interface explains the
    # kind of signal (sound_rules.py); the AVR-X2600H's diagnostics could not say.
    assert result["state"]["signal_supported"] is loaded_entry.runtime_data.device.signal_supported
    # What the receiver answered to sound mode requests over HTTP.
    assert result["state"]["sound_mode_http"] == []


async def test_the_logs_do_not_name_the_receiver_or_its_owner(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """An AVR-X3400H's diagnostics showed the name given to it (issue #13).

    The receiver check had replaced it; the log of the same session had not.
    """
    device = loaded_entry.runtime_data.device.discovery.device
    FakeTelnet.instances[-1].log = [
        "03:06:29.634 > NSFRN ?",
        "03:06:29.692 < NSFRN Living Room Receiver",
        f"03:06:30.000 < NSE1 owner@example.org {device.mac_address or ''}",
    ]
    FakeHeos.instances[-1].log = ["03:06:31.000 < system/check_account success un=owner@example.org"]
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    log = result["communication_log"]
    assert log[:2] == ["03:06:29.634 > NSFRN ?", "03:06:29.692 < NSFRN Denon AVR"]
    assert log[2] == "03:06:30.000 < NSE1 user@example.com aa:bb:cc:dd:ee:ff"
    assert result["heos_log"] == ["03:06:31.000 < system/check_account success un=user@example.com"]


async def test_diagnostics_hold_when_the_link_went_down(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """Many drops in a short time point to another program or the network."""
    telnet = FakeTelnet.instances[-1]
    telnet.set_available(False)
    telnet.set_available(True)
    # Going down twice in a row is one drop.
    telnet.set_available(False)
    telnet.set_available(False)
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    drops = result["telnet_link_drops"]
    assert len(drops) == 2
    assert all(datetime.fromisoformat(drop).tzinfo is not None for drop in drops)


async def test_diagnostics_hold_the_heos_lines(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    FakeHeos.instances[-1].log = ["12:00:00.000 < event/player_state_changed pid=202&state=play"]
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert result["heos_log"] == ["12:00:00.000 < event/player_state_changed pid=202&state=play"]


async def test_diagnostics_show_the_options_and_the_linked_players(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """What is set, and each linked player as Home Assistant has it, not what it plays."""
    FakeTelnet.instances[-1].push("PWON", "ZMON", "SIDVD")
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    hass.states.async_set(
        "media_player.apple_tv",
        "playing",
        {"supported_features": 1, "media_title": "Severance"},
    )
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            **loaded_entry.options,
            "signal_state": True,
            "main": {"announce_chime": True, "chime_url": "http://192.0.2.5:8123/local/bell.mp3?token=x"},
            "linked_players": {
                "DVD": {"player": "media_player.apple_tv", "follow": True, "full_volume": False}
            },
        },
    )
    await hass.async_block_till_done()

    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)

    assert result["options"]["signal_state"] is True
    # An own chime's address (and any token in it) is the user's.
    assert result["options"]["main"]["chime_url"] == "**REDACTED**"
    assert result["linked_players"] == {
        "DVD": {
            "player": "media_player.apple_tv",
            "follow": True,
            "full_volume": False,
            "player_state": "playing",
            "player_features": 1,
            "played_by": ["main"],
        }
    }
    assert "Severance" not in json.dumps(result)


async def test_the_diagnostics_hold_no_unique_id_of_a_group(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, loaded_entry: MockConfigEntry
) -> None:
    """The unique ids a group turned on carry the MAC; before 1.7 they were options."""
    from custom_components.denonavr_plus import markers

    mac_id = "01:23:45:67:89:ab_number_bass"
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, markers.GROUP_ENABLED: [mac_id]}
    )
    loaded_entry.runtime_data.markers.set(markers.GROUP_ENABLED, [mac_id])
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert "01:23:45:67:89:ab" not in str(result)
    assert result["markers"]["entities_a_group_turned_on"] == 1
