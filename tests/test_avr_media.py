"""Tests for avr/media.py."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
)

from custom_components.denonavr_plus.const import DOMAIN

from .common import item_id, x2000_entry
from .fakes import FakeHeos, FakeTelnet


@pytest.mark.assumed(
    "NS9A-NS9E and NSE are documented for the AVR-X2000 generation; not yet "
    "tried on the user's AVR-X2000"
)
async def test_an_older_receiver_plays_over_telnet(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """No HEOS on an AVR-X2000: now playing is asked with NSE, transport is NS9x."""
    entry = await x2000_entry(hass)
    device = entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.connected = True
    assert device.telnet_media and device.transport_available
    telnet.push("PWON", "ZMON", "SINET")
    telnet.sent.clear()
    await device.async_poll_media()
    assert telnet.sent == ["NSE"]

    telnet.push("NSE0Now Playing Internet Radio", "NSE1\x01Song")
    assert device.state.now_playing.title == "Song"
    url = device.media_art_url()
    assert url is not None and url.startswith("http://192.0.2.11:80/NetAudio/art.asp-jpg?")

    await device.async_media_pause()
    assert telnet.sent[-1] == "NS9B"
    assert device.state.now_playing.state == "pause"

    # The tuner: frequency and name are asked instead.
    telnet.push("SITUNER")
    telnet.sent.clear()
    await device.async_poll_media()
    assert telnet.sent == ["TFAN?", "TFANNAME?", "TPAN?", "TMAN?"]
    # Off the network source, what played is cleared.
    assert device.state.now_playing.state is None


async def test_an_older_receiver_refuses_a_url(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """No HEOS on an AVR-X2000: a URL cannot play, and the user learns why."""
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er

    entry = await x2000_entry(hass)
    main = er.async_get(hass).async_get_entity_id(
        "media_player", DOMAIN, f"{item_id(entry)}_media_player_main"
    )
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "media_player",
            "play_media",
            {"entity_id": main, "media_content_type": "music", "media_content_id": "http://example.com/a.mp3"},
            blocking=True,
        )
    assert err.value.translation_key == "play_url_unsupported"


async def test_media_transport_goes_over_heos_where_there_is_heos(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    for action in (
        device.async_media_play,
        device.async_media_pause,
        device.async_media_stop,
        device.async_media_next,
        device.async_media_previous,
    ):
        await action()
    assert [call for call, _ in FakeHeos.instances[-1].calls] == [
        "play",
        "pause",
        "stop",
        "next",
        "previous",
    ]


@pytest.mark.assumed(
    "NS9A-NS9E are documented for the AVR-X2000 generation; not yet tried on "
    "the user's AVR-X2000"
)
async def test_every_transport_button_goes_over_telnet_without_heos(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """On an AVR-X2000 none of them reaches HEOS; play, pause and stop set the state."""
    entry = await x2000_entry(hass)
    device = entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.connected = True
    telnet.push("PWON", "ZMON", "SINET", "NSE0Now Playing Internet Radio", "NSE1\x01Song")
    telnet.sent.clear()
    await device.async_media_stop()
    assert device.state.now_playing.state == "stop"
    await device.async_media_play()
    assert device.state.now_playing.state == "play"
    await device.async_media_next()
    await device.async_media_previous()
    assert telnet.sent == ["NS9C", "NS9A", "NS9D", "NS9E"]
    assert FakeHeos.instances[-1].calls == []


async def test_a_failing_now_playing_round_is_only_logged(
    hass: HomeAssistant, receiver_network: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The background loop keeps going; a round that raises is a debug line."""
    entry = await x2000_entry(hass)
    device = entry.runtime_data.device
    failing = AsyncMock(side_effect=[OSError("gone"), asyncio.CancelledError()])
    with (
        patch("custom_components.denonavr_plus.avr.media.MEDIA_POLL_INTERVAL", 0),
        patch.object(device, "async_poll_media", failing),
        caplog.at_level(logging.DEBUG),
        pytest.raises(asyncio.CancelledError),
    ):
        await device._media_loop()
    assert failing.await_count == 2
    assert "for now playing failed: gone" in caplog.text


async def test_the_tuner_on_dab_is_asked_for_its_station(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """TMAN? gives the band; DA ? follows on DAB (Marantz Cinema 60)."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.connected = True
    telnet.push("PWON", "ZMON", "SITUNER", "TMANFM")
    telnet.sent.clear()
    await device.async_poll_media()
    assert "TMAN?" in telnet.sent and "DA ?" not in telnet.sent
    telnet.push("TMANDAB")
    telnet.sent.clear()
    await device.async_poll_media()
    assert telnet.sent[-1] == "DA ?"


async def test_the_tuner_presets_names_are_asked_once_idle_and_once_playing(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.connected = True
    telnet.push("PWON", "ZMON", "SIDVD")
    telnet.sent.clear()
    for _ in range(2):
        await device.async_poll_media()
    assert telnet.sent.count("OPTPN ?") == 1
    # Not answered idle: asked again once the tuner plays.
    telnet.push("SITUNER")
    telnet.sent.clear()
    for _ in range(2):
        await device.async_poll_media()
    assert telnet.sent.count("OPTPN ?") == 1
    # A preset stored with another station: its name is asked anew.
    telnet.push("OPTPN01         MNM")
    await device.async_store_tuner_preset("01")
    telnet.sent.clear()
    await device.async_poll_media()
    assert telnet.sent.count("OPTPN ?") == 1


async def test_names_known_are_not_asked_again_while_idle(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.connected = True
    telnet.push("PWON", "ZMON", "SIDVD", "OPTPN01         MNM")
    telnet.sent.clear()
    await device.async_poll_media()
    assert "OPTPN ?" not in telnet.sent


async def test_a_receiver_without_a_tuner_is_not_asked_for_preset_names(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    entry = await x2000_entry(hass)
    device = entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.connected = True
    telnet.push("PWON", "ZMON", "SICD")
    telnet.sent.clear()
    await device.async_poll_media()
    assert "OPTPN ?" not in telnet.sent


async def test_the_heos_player_id_only_with_heos_on(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    FakeHeos.instances[-1].player_id = 202
    assert device.heos_player_id == 202
    with patch.object(type(device), "heos_enabled", new=property(lambda self: False)):
        assert device.heos_player_id is None
