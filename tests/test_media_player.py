"""Tests for media_player.py: the zones stay usable over HTTP without telnet."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.media_player import (
    MediaPlayerEntityFeature,
)
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.denonavr_plus import volume
from custom_components.denonavr_plus.avr.transport import GoformClient

from .common import entity_id
from .common_media import (
    _APPLE_TV_FEATURES,
    _MASS,
    _eventually,
    _heos_state,
    _push,
)
from .fakes import FakeTelnet

MAIN_STATUS: dict[str, Any] = {"power": True, "volume_db": -30.0, "muted": False}
ZONE2_STATUS: dict[str, Any] = {"power": True, "volume_db": -50.0, "source": "TUNER"}


async def _status(path: str) -> dict[str, Any] | None:
    return ZONE2_STATUS if "Zone2" in path else MAIN_STATUS


async def _drop_telnet_and_poll(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    telnet = FakeTelnet.instances[-1]
    telnet.connected = False
    telnet.set_available(False)
    for _ in range(2):
        freezer.tick(timedelta(seconds=11))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


async def test_zones_stay_usable_over_http_without_telnet(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    main = entity_id(hass, loaded_entry, "media_player_main")
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    dynamic_eq = entity_id(hass, loaded_entry, "switch_dynamic_eq")
    with patch.object(GoformClient, "async_get_status", side_effect=_status):
        await _drop_telnet_and_poll(hass, freezer)

    main_state = hass.states.get(main)
    zone2_state = hass.states.get(zone2)
    assert main_state is not None and main_state.state == "on"
    assert zone2_state is not None and zone2_state.state == "on"
    assert zone2_state.attributes["source"] is not None
    # Settings need telnet.
    eq_state = hass.states.get(dynamic_eq)
    assert eq_state is not None and eq_state.state == STATE_UNAVAILABLE


async def test_commands_go_over_http_without_telnet(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    main = entity_id(hass, loaded_entry, "media_player_main")
    send = AsyncMock(return_value=True)
    with (
        patch.object(GoformClient, "async_get_status", side_effect=_status),
        patch.object(GoformClient, "async_send_command", send),
    ):
        await _drop_telnet_and_poll(hass, freezer)
        await hass.services.async_call(
            "media_player", "volume_up", {"entity_id": main}, blocking=True
        )
    send.assert_awaited_once_with("MVUP")
    assert "MVUP" not in FakeTelnet.instances[-1].sent


async def test_unreachable_receiver_makes_the_players_unavailable(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    main = entity_id(hass, loaded_entry, "media_player_main")
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=None)):
        await _drop_telnet_and_poll(hass, freezer)
    state = hass.states.get(main)
    assert state is not None and state.state == STATE_UNAVAILABLE


async def test_official_scale_sets_db_plus_80_over_100(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(
        loaded_entry, options={volume.OPT_OFFICIAL_SCALE: True}
    )
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player",
        "volume_set",
        {"entity_id": main, "volume_level": 0.4},
        blocking=True,
    )
    # 0.4 is -40 dB on the official scale: raw 40.
    assert "MV40" in telnet.sent


async def test_volume_up_stops_at_the_zone_limit(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(
        loaded_entry, options={"main": {volume.OPT_MAX_VOLUME: -30.0}}
    )
    await _push(hass, "MV50")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "volume_up", {"entity_id": main}, blocking=True
    )
    assert telnet.sent == ["MV50"]
    assert "MVUP" not in telnet.sent


async def test_turn_on_applies_the_turn_on_volume(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(
        loaded_entry, options={"main": {volume.OPT_TURN_ON_VOLUME: -35.0}}
    )
    await _push(hass, "ZMOFF")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    with patch("custom_components.denonavr_plus.media_player.TURN_ON_SETTLE", 0):
        await hass.services.async_call(
            "media_player", "turn_on", {"entity_id": main}, blocking=True
        )
        # Nothing before the zone reports that it is on.
        assert "MV45" not in telnet.sent
        await _push(hass, "ZMON")
        await asyncio.sleep(0.3)
        await hass.async_block_till_done()
    assert "MV45" in telnet.sent


async def test_sound_modes_show_readable_names(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """As an AVR-X2600H lists them; the receiver's names still choose a mode."""
    main = entity_id(hass, loaded_entry, "media_player_main")
    await _push(
        hass,
        "PWON",
        "ZMON",
        "OPSMLALL MOV010Stereo",
        "OPSMLALL MOV021Dolby Audio - DD + DSur",
        "OPSMLALL MOV030Multi Ch Stereo",
        "OPSMLALL END",
        "OPSML 010Stereo",
        "OPSML 021Dolby Audio - DD + DSur",
        "OPSML END",
    )
    state = hass.states.get(main)
    assert state.attributes["sound_mode_list"] == ["Stereo", "Dolby Surround", "Multichannel stereo"]
    assert state.attributes["sound_mode"] == "Dolby Surround"
    telnet = FakeTelnet.instances[-1]
    for name in ("Multichannel stereo", "Multi Ch Stereo"):
        telnet.sent.clear()
        await hass.services.async_call(
            "media_player", "select_sound_mode", {"entity_id": main, "sound_mode": name}, blocking=True
        )
        assert "MSMCH STEREO" in telnet.sent

    # Switched off in the options: the receiver's names.
    hass.config_entries.async_update_entry(
        loaded_entry, options={"readable_sound_modes": False}
    )
    await hass.async_block_till_done()
    assert hass.states.get(main).attributes["sound_mode"] == "Dolby Audio - DD + DSur"


async def test_sources_follow_the_selection_and_names(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from custom_components.denonavr_plus import choices

    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            choices.OPT_SOURCES: {"main": ["DVD", "TUNER"]},
            choices.OPT_SOURCE_NAMES: {"DVD": "Player"},
        },
    )
    await _push(hass, "SIDVD")
    main = entity_id(hass, loaded_entry, "media_player_main")
    state = hass.states.get(main)
    assert state is not None
    assert state.attributes["source_list"] == ["Player", "Tuner"]
    assert state.attributes["source"] == "Player"
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player",
        "select_source",
        {"entity_id": main, "source": "Player"},
        blocking=True,
    )
    assert "SIDVD" in telnet.sent


async def test_a_renamed_sound_mode_is_sent_under_the_receiver_name(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from custom_components.denonavr_plus import choices

    hass.config_entries.async_update_entry(
        loaded_entry, options={choices.OPT_SOUND_MODE_NAMES: {"Stereo": "Two channels"}}
    )
    await _push(hass, "OPSMLALL MUS011Stereo", "OPSMLALL END")
    main = entity_id(hass, loaded_entry, "media_player_main")
    state = hass.states.get(main)
    assert state is not None and "Two channels" in state.attributes["sound_mode_list"]
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player",
        "select_sound_mode",
        {"entity_id": main, "sound_mode": "Two channels"},
        blocking=True,
    )
    assert "MSSTEREO" in telnet.sent


async def test_a_command_that_does_not_reach_the_receiver_is_reported(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Over HTTP the receiver refused: the user learns it, nothing is lost silently."""
    main = entity_id(hass, loaded_entry, "media_player_main")
    with (
        patch.object(GoformClient, "async_get_status", side_effect=_status),
        patch.object(GoformClient, "async_send_command", AsyncMock(return_value=False)),
    ):
        await _drop_telnet_and_poll(hass, freezer)
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                "media_player", "volume_up", {"entity_id": main}, blocking=True
            )
    assert err.value.translation_key == "receiver_unreachable"


async def test_without_heos_there_is_no_transport(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    from homeassistant.const import CONF_HOST

    from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION, DOMAIN

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.10"},
        options={"heos": False},
        minor_version=CONFIG_MINOR_VERSION,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id(hass, entry, "media_player_main"))
    assert state is not None
    features = MediaPlayerEntityFeature(state.attributes["supported_features"])
    assert not features & MediaPlayerEntityFeature.PLAY
    assert features & MediaPlayerEntityFeature.SELECT_SOUND_MODE


@pytest.mark.assumed(
    "the MS tokens come from the AVR-X2000/E400 protocol document (v03); that the "
    "receiver takes them from a Home Assistant select has not been tried on one"
)
async def test_an_avr_x2000_offers_the_sound_modes_it_lists(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """An AVR-X2000 answers no OPSML: its list came out empty but for the active mode."""
    from homeassistant.const import CONF_HOST, CONF_PORT

    from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION, DOMAIN

    from .conftest import deviceinfo

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.11", CONF_PORT: 80},
        minor_version=CONFIG_MINOR_VERSION,
    )
    entry.add_to_hass(hass)
    with patch.object(
        GoformClient,
        "async_get_device_info",
        AsyncMock(return_value=deviceinfo("AVR-X2000-Deviceinfo.xml")),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.device.discovery.device.hardware_type == "avr-x"
    await _push(hass, "MSMCH STEREO")
    main = entity_id(hass, entry, "media_player_main")
    state = hass.states.get(main)
    assert state is not None
    # Shown as words; the receiver's capitals stay valid for choosing.
    assert state.attributes["sound_mode"] == "Multichannel stereo"
    modes = state.attributes["sound_mode_list"]
    assert {"Stereo", "Pure Direct", "Multichannel stereo", "Movie"} <= set(modes)
    assert "Pure" not in modes and "MCH STEREO" not in modes
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player",
        "select_sound_mode",
        {"entity_id": main, "sound_mode": "MULTI CH STEREO"},
        blocking=True,
    )
    assert "MSMCH STEREO" in telnet.sent


async def test_position_repeat_and_shuffle_come_from_heos(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:

    from .fakes import FakeHeos

    heos_client = FakeHeos.instances[-1]
    heos_client.on_update(
        {
            "state": "play",
            "media_type": "song",
            "title": "Track",
            "artist": None,
            "album": None,
            "image_url": None,
            "position": 42.0,
            "duration": 240.0,
            "position_at": 1_700_000_000.0,
            "repeat": "on_one",
            "shuffle": True,
        }
    )
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    main = entity_id(hass, loaded_entry, "media_player_main")
    state = hass.states.get(main)
    assert state is not None
    assert state.attributes["media_position"] == 42
    assert state.attributes["media_duration"] == 240
    assert state.attributes["repeat"] == "one"
    assert state.attributes["shuffle"] is True
    features = MediaPlayerEntityFeature(state.attributes["supported_features"])
    assert features & MediaPlayerEntityFeature.REPEAT_SET
    await hass.services.async_call(
        "media_player",
        "repeat_set",
        {"entity_id": main, "repeat": "all"},
        blocking=True,
    )
    await hass.services.async_call(
        "media_player",
        "shuffle_set",
        {"entity_id": main, "shuffle": False},
        blocking=True,
    )
    assert heos_client.calls == [("repeat", "on_all"), ("shuffle", False)]


async def test_the_tuner_shows_its_station_or_frequency(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await _push(hass, "PWON", "ZMON", "SITUNER", "TFAN009290")
    main = entity_id(hass, loaded_entry, "media_player_main")
    state = hass.states.get(main)
    assert state is not None
    assert state.attributes["media_title"] == "FM 92.90 MHz"
    await _push(hass, "TFANNAMEBayern 3")
    assert hass.states.get(main).attributes["media_title"] == "Bayern 3"
    # The station is the channel, as other receiver integrations report it.
    assert hass.states.get(main).attributes["media_channel"] == "Bayern 3"


async def test_an_input_shows_its_name_and_the_sound_mode(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Nothing plays on the network: the card names the input instead of staying empty."""
    await _push(hass, "PWON", "ZMON", "SIDVD", "MSDOLBY ATMOS")
    main = entity_id(hass, loaded_entry, "media_player_main")
    state = hass.states.get(main)
    assert state is not None
    assert state.attributes["media_title"] == state.attributes["source"]
    assert state.attributes["media_artist"] == state.attributes["sound_mode"]
    assert state.attributes["media_artist"]

    await _push(hass, "ZMOFF")
    state = hass.states.get(main)
    assert state is not None and "media_title" not in state.attributes


async def test_zone_2_shows_what_the_main_zone_plays(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Zone 2 on SOURCE hears the main zone's network player, and can pause it."""

    from .fakes import FakeHeos

    await _push(hass, "PWON", "ZMON", "SINET", "Z2ON", "Z2CD")
    FakeHeos.instances[-1].on_update(
        {
            "state": "play",
            "media_type": "song",
            "title": "Track",
            "artist": "Band",
            "album": None,
            "image_url": "http://example.com/cover.jpg",
            "position": None,
            "duration": None,
            "position_at": None,
            "repeat": None,
            "shuffle": None,
        }
    )
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    state = hass.states.get(zone2)
    assert state is not None
    # On its own input it shows that input, not the main zone's track.
    assert state.attributes["media_title"] == state.attributes["source"]
    assert not MediaPlayerEntityFeature(state.attributes["supported_features"]) & (
        MediaPlayerEntityFeature.PAUSE
    )

    await _push(hass, "Z2SOURCE")
    state = hass.states.get(zone2)
    assert state is not None
    assert state.attributes["media_title"] == "Track"
    assert state.attributes["entity_picture"]
    features = MediaPlayerEntityFeature(state.attributes["supported_features"])
    assert features & MediaPlayerEntityFeature.PAUSE
    assert features & MediaPlayerEntityFeature.REPEAT_SET
    await hass.services.async_call(
        "media_player", "media_pause", {"entity_id": zone2}, blocking=True
    )
    assert ("pause", None) in FakeHeos.instances[-1].calls


async def test_skip_steps_through_the_tuner_presets(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:

    await _push(hass, "PWON", "ZMON", "SITUNER", "TPAN07", "Z2ON", "Z2SOURCE")
    telnet = FakeTelnet.instances[-1]
    for zone in ("media_player_main", "media_player_zone2"):
        player = entity_id(hass, loaded_entry, zone)
        state = hass.states.get(player)
        assert state is not None
        assert state.attributes["media_content_id"] == "tuner_preset/07"
        assert MediaPlayerEntityFeature(state.attributes["supported_features"]) & (
            MediaPlayerEntityFeature.NEXT_TRACK
        )
        telnet.sent.clear()
        await hass.services.async_call(
            "media_player", "media_next_track", {"entity_id": player}, blocking=True
        )
        await hass.services.async_call(
            "media_player", "media_previous_track", {"entity_id": player}, blocking=True
        )
        assert telnet.sent == ["TPANUP", "TPANDOWN"]


async def test_zone_2_joins_the_main_zone_as_a_group(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """join puts zone 2 on the main zone's source (Z2SOURCE), unjoin keeps the input.

    Z2SOURCE is confirmed on an AVR-X2600H, which turned zone 2 on with it
    (tests/fixtures/command_test).
    """
    from homeassistant.exceptions import ServiceValidationError

    await _push(hass, "PWON", "ZMON", "SIDVD", "Z2ON", "Z2CD")
    main = entity_id(hass, loaded_entry, "media_player_main")
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    state = hass.states.get(main)
    assert state is not None
    assert MediaPlayerEntityFeature(state.attributes["supported_features"]) & (
        MediaPlayerEntityFeature.GROUPING
    )
    assert state.attributes["group_members"] == [main]
    assert hass.states.get(zone2).attributes["group_members"] == [zone2]

    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    # A zone that follows nothing has nothing to leave.
    await hass.services.async_call(
        "media_player", "unjoin", {"entity_id": zone2}, blocking=True
    )
    assert telnet.sent == []
    await hass.services.async_call(
        "media_player",
        "join",
        {"entity_id": main, "group_members": [main, zone2]},
        blocking=True,
    )
    assert telnet.sent == ["Z2SOURCE"]
    await _push(hass, "Z2SOURCE")
    for player in (main, zone2):
        assert hass.states.get(player).attributes["group_members"] == [main, zone2]

    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "unjoin", {"entity_id": zone2}, blocking=True
    )
    assert telnet.sent == ["Z2DVD"]
    await _push(hass, "Z2SOURCE")
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "unjoin", {"entity_id": main}, blocking=True
    )
    assert telnet.sent == ["Z2DVD"]

    # Only the main zone leads, and only the receiver's own zones join.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "media_player",
            "join",
            {"entity_id": zone2, "group_members": [main]},
            blocking=True,
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "media_player",
            "join",
            {"entity_id": main, "group_members": ["media_player.kitchen"]},
            blocking=True,
        )


async def test_transport_only_while_the_network_plays(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """On a TV input play and pause would reach nothing, so they are not offered."""

    main = entity_id(hass, loaded_entry, "media_player_main")
    await _push(hass, "PWON", "ZMON", "SIDVD")
    features = MediaPlayerEntityFeature(
        hass.states.get(main).attributes["supported_features"]
    )
    assert not features & MediaPlayerEntityFeature.PAUSE
    await _push(hass, "SINET")
    features = MediaPlayerEntityFeature(
        hass.states.get(main).attributes["supported_features"]
    )
    assert features & MediaPlayerEntityFeature.PAUSE


async def test_volume_steps_by_the_zones_option(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            "main": {volume.OPT_VOLUME_STEP: 2.0},
            "zone2": {volume.OPT_VOLUME_STEP: 1.0},
        },
    )
    await hass.async_block_till_done()
    await _push(hass, "PWON", "ZMON", "MV50", "Z2ON", "Z240")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    main = entity_id(hass, loaded_entry, "media_player_main")
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    await hass.services.async_call(
        "media_player", "volume_up", {"entity_id": main}, blocking=True
    )
    await hass.services.async_call(
        "media_player", "volume_down", {"entity_id": main}, blocking=True
    )
    await hass.services.async_call(
        "media_player", "volume_down", {"entity_id": zone2}, blocking=True
    )
    assert telnet.sent == ["MV52", "MV48", "Z239"]


async def test_a_stale_stereo_flag_gives_way_to_the_reported_mode(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Without a signal an AVR-X1700H flags Stereo while MS says Dolby Surround (#23)."""
    main = entity_id(hass, loaded_entry, "media_player_main")
    select = entity_id(hass, loaded_entry, "select_sound_mode")
    await _push(
        hass,
        "PWON",
        "ZMON",
        "MSDOLBY AUDIO-DSUR",
        "OPSMLALL MOV011Stereo",
        "OPSMLALL END",
        "OPSML 011Stereo",
        "OPSML END",
    )
    assert hass.states.get(main).attributes["sound_mode"] == "Dolby Surround"
    assert hass.states.get(select).state != "Stereo"

    # A real Stereo, confirmed by MS, stays.
    await _push(hass, "MSSTEREO")
    assert hass.states.get(main).attributes["sound_mode"] == "Stereo"
    assert hass.states.get(select).state == "Stereo"


@pytest.mark.assumed(
    "That an AVR-X1700H lists Dolby Surround as 'Dolby Audio - Dolby Surround' beside "
    "the stale Stereo flag; its full OPSML list without a signal would settle it"
)
async def test_the_reported_mode_reads_as_its_listed_name(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """MS's token is matched to the receiver's listed name, so the select finds it too."""
    main = entity_id(hass, loaded_entry, "media_player_main")
    select = entity_id(hass, loaded_entry, "select_sound_mode")
    await _push(
        hass,
        "PWON",
        "ZMON",
        "MSDOLBY AUDIO-DSUR",
        "OPSMLALL MOV011Stereo",
        "OPSMLALL MOV020Dolby Audio - Dolby Surround",
        "OPSMLALL END",
        "OPSML 011Stereo",
        "OPSML 020Dolby Audio - Dolby Surround",
        "OPSML END",
    )
    assert hass.states.get(main).attributes["sound_mode"] == "Dolby Surround"
    assert hass.states.get(select).state == "Dolby Surround"


async def test_a_zone_steps_whole_db_without_an_option(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Zone 2 takes whole dB only: a half step down would round back up to where it was."""
    await _push(hass, "PWON", "ZMON", "Z2ON", "Z240")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    await hass.services.async_call(
        "media_player", "volume_down", {"entity_id": zone2}, blocking=True
    )
    await hass.services.async_call(
        "media_player", "volume_up", {"entity_id": zone2}, blocking=True
    )
    assert telnet.sent == ["Z239", "Z241"]


async def test_choosing_a_source_turns_the_zone_on_first(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await _push(hass, "PWON", "ZMOFF")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    with patch("custom_components.denonavr_plus.media_player.TURN_ON_WAIT", 0.05):
        await hass.services.async_call(
            "media_player",
            "select_source",
            {"entity_id": main, "source": "CD"},
            blocking=True,
        )
    assert telnet.sent[0] == "ZMON" and telnet.sent[-1] == "SICD"


async def test_an_input_in_standby_leaves_the_receiver_in_standby(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """With the option, as the remote does; an AVR-X2700H takes SIGAME in
    standby and answers SI? with SIGAME, PW? with PWSTANDBY."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "source_in_standby": True}
    )
    await hass.async_block_till_done()
    await _push(hass, "PWSTANDBY", "ZMOFF")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": main, "source": "CD"}, blocking=True
    )
    assert telnet.sent == ["SICD"]
    # A quick select plays, so it still turns the zone on.
    loaded_entry.runtime_data.device.discovery.quick_select_names = {3: "Radio"}
    telnet.sent.clear()
    with patch("custom_components.denonavr_plus.media_player.TURN_ON_WAIT", 0.05):
        await hass.services.async_call(
            "media_player", "select_source", {"entity_id": main, "source": "Radio"},
            blocking=True,
        )
    assert telnet.sent[0] == "ZMON" and telnet.sent[-1] == "MSQUICK3"


async def test_quick_selects_sit_in_the_source_menu(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """As the HEOS integration lists its favorites: pick "Kino" from the source menu."""
    device = loaded_entry.runtime_data.device
    device.discovery.quick_select_names = {1: "Kino", 2: "CD", 3: "Radio"}
    await _push(hass, "PWON", "ZMON", "SICD")
    main = entity_id(hass, loaded_entry, "media_player_main")
    sources = hass.states.get(main).attributes["source_list"]
    # A quick select named like an input stays out: the input wins.
    assert sources[-2:] == ["Kino", "Radio"] and sources.count("CD") == 1
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    assert "Kino" not in hass.states.get(zone2).attributes["source_list"]

    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player",
        "select_source",
        {"entity_id": main, "source": "Radio"},
        blocking=True,
    )
    assert telnet.sent == ["MSQUICK3"]


async def test_favorite_stations_sit_in_the_source_menu(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """An AVR-X4000 (2013, no HEOS) lists Favorite Station1-4 in Deviceinfo.xml.

    The documents of AVR-1713, AVR-2113 and AVR-X2000 give ZMFAVORITE1-3; the
    tester's AVR-X4000 recalled all four with 2.0.9, the fourth included
    (Discussion #5)."""
    discovery = loaded_entry.runtime_data.device.discovery
    stations = {f"Favorite Station{n}" for n in range(1, 5)}
    with patch.object(discovery, "features", discovery.features | stations):
        await _push(hass, "PWON", "ZMON", "SICD")
        main = entity_id(hass, loaded_entry, "media_player_main")
        sources = hass.states.get(main).attributes["source_list"]
        assert sources[-4:] == [f"Favorite Station {n}" for n in range(1, 5)]
        zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
        assert "Favorite Station 1" not in hass.states.get(zone2).attributes["source_list"]

        telnet = FakeTelnet.instances[-1]
        telnet.sent.clear()
        await hass.services.async_call(
            "media_player",
            "select_source",
            {"entity_id": main, "source": "Favorite Station 4"},
            blocking=True,
        )
    assert telnet.sent == ["ZMFAVORITE4"]


async def test_an_input_shows_its_signal_below(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await _push(
        hass, "PWON", "ZMON", "SIDVD", "SYSDA DOLBY TRUEHD   ", "SSINFAISFSV48K"
    )
    main = entity_id(hass, loaded_entry, "media_player_main")
    assert (
        hass.states.get(main).attributes["media_album_name"] == "DOLBY TRUEHD · 48 kHz"
    )
    await _push(hass, "SSINFAISFSVNON")
    assert hass.states.get(main).attributes["media_album_name"] == "DOLBY TRUEHD"
    await _push(hass, "SSINFAISFSV2.8M")
    assert hass.states.get(main).attributes["media_album_name"] == "DOLBY TRUEHD · 2.8M"


@pytest.mark.assumed(
    "an AVR-X2600H answered SSINFAISFSV 441 to a PCM signal; that bare digits are "
    "the rate (44.1 kHz) is read from marantz-denon-mqtt, settled by a 48 kHz signal"
)
async def test_a_sample_rate_in_bare_digits(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await _push(hass, "PWON", "ZMON", "SIDVD", "SYSDA PCM   ", "SSINFAISFSV 441")
    main = entity_id(hass, loaded_entry, "media_player_main")
    assert hass.states.get(main).attributes["media_album_name"] == "PCM · 44.1 kHz"


@pytest.mark.assumed(
    "PWSTANDBY puts the whole receiver in standby per the documents; not yet sent "
    "from the option on a receiver"
)
async def test_main_off_can_put_the_whole_receiver_in_standby(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await _push(hass, "PWON", "ZMON", "Z2ON")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": main}, blocking=True
    )
    assert telnet.sent == ["ZMOFF"]

    hass.config_entries.async_update_entry(
        loaded_entry, options={"main_off_standby": True}
    )
    await hass.async_block_till_done()
    await _push(hass, "PWON", "ZMON", "Z2ON")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": main}, blocking=True
    )
    assert telnet.sent == ["PWSTANDBY"]


async def test_snapshot_and_restore_actions(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from homeassistant.exceptions import ServiceValidationError

    from custom_components.denonavr_plus.const import DOMAIN

    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "restore", {"entity_id": zone2}, blocking=True
        )
    await _push(hass, "PWON", "Z2OFF")
    await hass.services.async_call(
        DOMAIN, "snapshot", {"entity_id": zone2}, blocking=True
    )
    await _push(hass, "Z2ON", "Z2CD", "Z240")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        DOMAIN, "restore", {"entity_id": zone2}, blocking=True
    )
    assert telnet.sent == ["Z2OFF"]

    await hass.services.async_call(
        DOMAIN, "snapshot", {"entity_id": zone2}, blocking=True
    )
    await _push(hass, "Z2OFF")
    telnet.sent.clear()
    await hass.services.async_call(
        DOMAIN, "restore", {"entity_id": zone2}, blocking=True
    )
    assert telnet.sent == ["Z2ON"]


async def test_an_input_gets_its_own_artwork(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_client: Any
) -> None:
    """The media control card paints the picture as background: a TV input gets one too."""
    main = entity_id(hass, loaded_entry, "media_player_main")
    await _push(hass, "PWON", "ZMOFF")
    assert "entity_picture" not in hass.states.get(main).attributes
    await _push(hass, "ZMON", "SITV")
    picture = hass.states.get(main).attributes["entity_picture"]
    client = await hass_client()
    response = await client.get(picture)
    assert response.status == 200
    assert response.headers["Content-Type"].startswith("image/svg+xml")
    assert (await response.text()).startswith("<svg")
    await _push(hass, "SICD")
    assert hass.states.get(main).attributes["entity_picture"] != picture


async def test_the_source_menu_can_leave_out_quick_selects_and_favorites(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    device.discovery.quick_select_names = {1: "Kino"}
    hass.config_entries.async_update_entry(
        loaded_entry, options={"source_shortcuts": False}
    )
    await hass.async_block_till_done()
    await _push(hass, "PWON", "ZMON")
    main = entity_id(hass, loaded_entry, "media_player_main")
    assert "Kino" not in hass.states.get(main).attributes["source_list"]


async def test_the_turn_on_volume_applies_however_a_zone_is_turned_on(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Not only turn_on: picking a source in standby turns on at the turn-on volume too."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={"main": {volume.OPT_TURN_ON_VOLUME: -30.0}}
    )
    await hass.async_block_till_done()
    await _push(hass, "PWON", "ZMOFF")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()

    async def answer() -> None:
        await _eventually(lambda: "ZMON" in telnet.sent)
        telnet.push("ZMON")

    task = asyncio.create_task(answer())
    with patch("custom_components.denonavr_plus.media_player.TURN_ON_SETTLE", 0):
        await hass.services.async_call(
            "media_player",
            "select_source",
            {"entity_id": main, "source": "CD"},
            blocking=True,
        )
    await task
    assert telnet.sent == ["ZMON", "MV50", "SICD"]


async def test_heos_features_wait_for_the_heos_link(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A receiver whose HEOS does not answer (a 2015 X-series has none) offers no HEOS features."""

    from custom_components.denonavr_plus.const import DOMAIN

    from .fakes import FakeHeos

    heos = FakeHeos.instances[-1]
    heos.connected = False
    await _push(hass, "PWON", "ZMON", "SINET")
    main = entity_id(hass, loaded_entry, "media_player_main")
    features = MediaPlayerEntityFeature(
        hass.states.get(main).attributes["supported_features"]
    )
    for feature in (
        MediaPlayerEntityFeature.MEDIA_ANNOUNCE,
        MediaPlayerEntityFeature.MEDIA_ENQUEUE,
        MediaPlayerEntityFeature.CLEAR_PLAYLIST,
        MediaPlayerEntityFeature.PAUSE,
    ):
        assert not features & feature, feature
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "media_player",
            "play_media",
            {
                "entity_id": main,
                "media_content_type": "music",
                "media_content_id": "http://example.com/a.mp3",
            },
            blocking=True,
        )
    assert err.value.translation_key == "heos_unavailable"
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "get_queue",
            {"entity_id": main},
            blocking=True,
            return_response=True,
        )
    assert err.value.translation_key == "heos_unavailable"


async def test_a_source_zone_2_does_not_take_leaves_its_list(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Zone 2 of an AVR-X2600H plays no HDMI input: it says so and drops it."""
    await _push(hass, "PWON", "Z2ON", "Z2NET")
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    source = "CD"
    assert source in hass.states.get(zone2).attributes["source_list"]
    with (
        patch("custom_components.denonavr_plus.avr.device.ZONE_SOURCE_WAIT", 0.05),
        patch("custom_components.denonavr_plus.media_player.SOURCE_REFUSAL_GRACE", 0.1),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            "media_player", "select_source", {"entity_id": zone2, "source": source}, blocking=True
        )
    assert err.value.translation_key == "source_not_taken"
    assert err.value.translation_placeholders["source"] == source
    await _push(hass)
    assert source not in hass.states.get(zone2).attributes["source_list"]
    # For good once no late echo came: out of the zone's list in the options,
    # where it can come back.
    await asyncio.sleep(0.2)
    await hass.async_block_till_done()
    chosen = loaded_entry.options["sources"]["zone2"]
    assert "CD" not in chosen and "TUNER" in chosen


@pytest.mark.parametrize(("echo", "zone_on"), [("Z2CD", True), (None, False)])
async def test_a_late_echo_or_a_waking_zone_does_not_hide_a_source_for_good(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, echo: str | None, zone_on: bool
) -> None:
    """One missed echo removed the input from the options, though the zone took it."""
    await _push(hass, "PWON", "Z2ON" if zone_on else "Z2OFF", "Z2NET")
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    with (
        patch("custom_components.denonavr_plus.avr.device.ZONE_SOURCE_WAIT", 0.05),
        patch("custom_components.denonavr_plus.media_player.SOURCE_REFUSAL_GRACE", 0.1),
        patch("custom_components.denonavr_plus.media_player.TURN_ON_WAIT", 0.05),
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call(
            "media_player", "select_source", {"entity_id": zone2, "source": "CD"}, blocking=True
        )
    if echo:
        await _push(hass, echo)
        assert hass.states.get(zone2).attributes["source"] == "CD"
        assert "CD" in hass.states.get(zone2).attributes["source_list"]
    await asyncio.sleep(0.2)
    await hass.async_block_till_done()
    assert "sources" not in loaded_entry.options or "CD" in (
        loaded_entry.options["sources"].get("zone2") or ["CD"]
    )


async def test_a_source_or_sound_mode_is_found_in_any_case(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A typo gets an error that names the choices, instead of a silent no."""
    from homeassistant.exceptions import ServiceValidationError

    await _push(hass, "PWON", "ZMON", "SIDVD")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": main, "source": " cd "}, blocking=True
    )
    assert "SICD" in telnet.sent
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "media_player", "select_source", {"entity_id": main, "source": "Kassette"}, blocking=True
        )
    assert err.value.translation_key == "unknown_source"
    assert "CD" in err.value.translation_placeholders["options"]

    telnet.sent.clear()
    await hass.services.async_call(
        "media_player", "select_sound_mode", {"entity_id": main, "sound_mode": "stereo"}, blocking=True
    )
    assert "MSSTEREO" in telnet.sent
    # In capitals it is the receiver's own token, as automations sent it before.
    await hass.services.async_call(
        "media_player", "select_sound_mode", {"entity_id": main, "sound_mode": "DOLBY ATMOS"}, blocking=True
    )
    assert "MSDOLBY ATMOS" in telnet.sent
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "media_player", "select_sound_mode", {"entity_id": main, "sound_mode": "Stero"}, blocking=True
        )
    assert err.value.translation_key == "unknown_sound_mode"


# Linked player (linked_players.py) ----------------------------------------

async def test_seek_needs_a_linked_player(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from homeassistant.components.media_player import DATA_COMPONENT
    from homeassistant.exceptions import ServiceValidationError

    await _push(hass, "PWON", "ZMON", "SIDVD")
    main = entity_id(hass, loaded_entry, "media_player_main")
    player = hass.data[DATA_COMPONENT].get_entity(main)
    assert player is not None
    with pytest.raises(ServiceValidationError) as raised:
        await player.async_media_seek(10)
    assert raised.value.translation_key == "no_linked_player"


@pytest.mark.assumed(
    "that the receiver reports SSINFAISFSV NON when an input's signal stops is read "
    "from the protocol notes, not seen on a receiver; a stopped player on an input settles it"
)
async def test_the_input_signal_tells_playing_from_idle(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    main = entity_id(hass, loaded_entry, "media_player_main")
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    await _push(hass, "PWON", "ZMON", "SIDVD", "SSINFAISFSV48K", "Z2ON", "Z2CD")
    # Off by default: the zone is simply on.
    assert hass.states.get(main).state == "on"
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "signal_state": True}
    )
    await hass.async_block_till_done()
    assert hass.states.get(main).state == "playing"
    await _push(hass, "SSINFAISFSVNON")
    assert hass.states.get(main).state == "idle"
    # Zone 2 plays another input, whose signal the receiver does not report.
    assert hass.states.get(zone2).state == "on"
    # The same input as the main zone: the main zone's signal.
    await _push(hass, "Z2DVD")
    assert hass.states.get(zone2).state == "idle"
    # The tuner has no signal to go by.
    await _push(hass, "SITUNER")
    assert hass.states.get(main).state == "on"


async def test_without_a_signal_report_the_zone_stays_on(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    main = entity_id(hass, loaded_entry, "media_player_main")
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "signal_state": True}
    )
    await _push(hass, "PWON", "ZMON", "SIDVD")
    loaded_entry.runtime_data.data.readonly.pop("sample_rate", None)
    loaded_entry.runtime_data.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get(main).state == "on"


# Music Assistant on the network input -----------------------------------------

async def test_music_assistant_on_the_network_input(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Its title and queue on the receiver's player; HEOS's own details step aside."""
    from homeassistant.components.media_player import DATA_COMPONENT

    from .fakes import FakeHeos

    await _push(hass, "PWON", "ZMON", "SINET")
    main = entity_id(hass, loaded_entry, "media_player_main")
    FakeHeos.instances[-1].on_update(_heos_state("play"))
    hass.states.async_set(
        _MASS,
        "playing",
        {"media_title": "Track from the queue", "supported_features": _APPLE_TV_FEATURES},
    )
    # The receiver lists the input as NETWORK and reports it as NET.
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            **loaded_entry.options,
            "linked_players": {"NETWORK": {"player": _MASS, "follow": False, "full_volume": False}},
        },
    )
    await hass.async_block_till_done()
    state = hass.states.get(main)
    assert state.attributes["media_title"] == "Track from the queue"
    assert state.attributes["linked_player"] == _MASS
    calls = async_mock_service(hass, "media_player", "media_next_track")
    player = hass.data[DATA_COMPONENT].get_entity(main)
    assert player is not None
    await player.async_media_next_track()
    # Skip goes to Music Assistant's queue, not to HEOS.
    assert [call.data["entity_id"] for call in calls] == [_MASS]


async def test_heos_speaks_on_the_network_input_while_music_assistant_is_idle(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A HEOS favorite or a phone's stream on NET keeps its title and transport."""
    from homeassistant.components.media_player import DATA_COMPONENT

    from .fakes import FakeHeos

    await _push(hass, "PWON", "ZMON", "SINET")
    main = entity_id(hass, loaded_entry, "media_player_main")
    hass.states.async_set(_MASS, "idle", {"supported_features": _APPLE_TV_FEATURES})
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            **loaded_entry.options,
            "linked_players": {"NETWORK": {"player": _MASS, "follow": False, "full_volume": False}},
        },
    )
    await hass.async_block_till_done()
    FakeHeos.instances[-1].on_update(_heos_state("play"))
    await _eventually(lambda: hass.states.get(main).state == "playing")
    state = hass.states.get(main)
    assert state.attributes["media_title"] == "Announcement"
    # The link stays visible for cards and automations.
    assert state.attributes["linked_player"] == _MASS
    calls = async_mock_service(hass, "media_player", "media_pause")
    player = hass.data[DATA_COMPONENT].get_entity(main)
    assert player is not None
    await player.async_media_pause()
    assert calls == []
    # Music Assistant starts: its queue speaks again.
    hass.states.async_set(
        _MASS, "playing", {"media_title": "Queue", "supported_features": _APPLE_TV_FEATURES}
    )
    await hass.async_block_till_done()
    assert hass.states.get(main).attributes["media_title"] == "Queue"


async def test_heos_speaks_while_music_assistant_is_paused_and_heos_plays(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A phone's stream started on NET while Music Assistant's queue is paused."""
    from .fakes import FakeHeos

    await _push(hass, "PWON", "ZMON", "SINET")
    main = entity_id(hass, loaded_entry, "media_player_main")
    hass.states.async_set(
        _MASS, "paused", {"media_title": "Queue", "supported_features": _APPLE_TV_FEATURES}
    )
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            **loaded_entry.options,
            "linked_players": {"NETWORK": {"player": _MASS, "follow": False, "full_volume": False}},
        },
    )
    await hass.async_block_till_done()
    assert hass.states.get(main).attributes["media_title"] == "Queue"
    heos = FakeHeos.instances[-1]
    heos.on_update(_heos_state("play"))
    await _eventually(lambda: hass.states.get(main).attributes.get("media_title") == "Announcement")
    # Music Assistant paused through HEOS (HEOS paused too): its queue again.
    heos.on_update(_heos_state("pause"))
    await _eventually(lambda: hass.states.get(main).attributes.get("media_title") == "Queue")


async def test_an_activity_is_started_by_its_name(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from custom_components.denonavr_plus import activities

    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            activities.OPT_ACTIVITIES: [
                {"name": "Film", "zone": "main", "source": "DVD"},
                {"name": "Kitchen", "zone": "zone2", "source": "CD"},
            ]
        },
    )
    await hass.async_block_till_done()
    await _push(hass, "PWON", "ZMON", "SICD")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "denonavr_plus", "start_activity", {"entity_id": main, "activity": "film"}, blocking=True
    )
    assert telnet.sent == ["SIDVD"]
    # Each zone starts its own activities only.
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "denonavr_plus",
            "start_activity",
            {"entity_id": main, "activity": "Kitchen"},
            blocking=True,
        )
    assert err.value.translation_key == "unknown_activity"
    assert err.value.translation_placeholders["options"] == "Film"


async def test_the_tuner_on_dab_shows_station_programme_type_and_ensemble(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """As a Marantz Cinema 60 answers on DAB: TMANDAB and DA ?."""
    await _push(
        hass,
        "PWON",
        "ZMON",
        "SITUNER",
        "MSSTEREO",
        "TMANDAB",
        "DASTN TOP     ",
        "DAPTY Pop  ",
        "DAENL DAB+ nationaal ",
    )
    main = entity_id(hass, loaded_entry, "media_player_main")
    attributes = hass.states.get(main).attributes
    assert attributes["media_title"] == "TOP"
    assert attributes["media_channel"] == "TOP"
    assert attributes["media_artist"] == "Pop"
    assert attributes["media_album_name"] == "DAB+ nationaal"
    # Back on FM the DAB details no longer apply.
    await _push(hass, "TMANFM", "TFAN009290")
    attributes = hass.states.get(main).attributes
    assert attributes["media_title"] == "FM 92.90 MHz"
    assert attributes["media_artist"] == attributes["sound_mode"] == "Stereo"
    assert "media_album_name" not in attributes


async def test_a_named_preset_titles_the_tuner_without_a_station_name(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await _push(hass, "PWON", "ZMON", "SITUNER", "TFAN009290", "OPTPN07         NOSTLGIE")
    main = entity_id(hass, loaded_entry, "media_player_main")
    assert hass.states.get(main).attributes["media_title"] == "FM 92.90 MHz"
    await _push(hass, "TPAN07")
    assert hass.states.get(main).attributes["media_title"] == "NOSTLGIE"
    # The station's own name wins.
    await _push(hass, "TFANNAMEBayern 3")
    assert hass.states.get(main).attributes["media_title"] == "Bayern 3"
