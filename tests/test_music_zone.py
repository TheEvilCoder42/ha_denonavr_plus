"""Tests for music_zone.py: Music plays in, the Music switch and the Music volume."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_restore_cache

from custom_components.denonavr_plus import music_zone

from .common import async_enable, entity_id
from .fakes import FakeTelnet

KEYS = ("select_music_zone", "switch_music_zones", "switch_music_muted", "number_music_volume")


@pytest.fixture(autouse=True)
def _quick_turn_on() -> Iterator[None]:
    # A zone that does not report on in time still gets the network input.
    with (
        patch("custom_components.denonavr_plus.media_player.TURN_ON_WAIT", 0.05),
        patch("custom_components.denonavr_plus.media_player.TURN_ON_SETTLE", 0),
    ):
        yield


async def _push(hass: HomeAssistant, telnet: FakeTelnet, *lines: str) -> None:
    telnet.push(*lines)
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()


async def _choose(hass: HomeAssistant, entry: MockConfigEntry, option: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, entry, "select_music_zone"), "option": option},
        blocking=True,
    )


async def test_the_entities_start_hidden_without_a_linked_player(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    registry = er.async_get(hass)
    for key in KEYS:
        assert registry.async_get(entity_id(hass, loaded_entry, key)).disabled_by is not None


async def test_music_in_zone_2_leaves_the_main_zone_on_the_tv(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The HEOS app's zone 2 (AVR-X2600H, 19.12.2026): the main zone keeps the TV."""
    await async_enable(hass, loaded_entry, *KEYS)
    telnet = FakeTelnet.instances[-1]
    await _push(hass, telnet, "PWON", "ZMON", "SITV", "MV50", "Z2OFF", "Z240")
    select = entity_id(hass, loaded_entry, "select_music_zone")
    music = entity_id(hass, loaded_entry, "switch_music_zones")
    music_volume = entity_id(hass, loaded_entry, "number_music_volume")
    assert hass.states.get(select).attributes["options"] == ["main", "zone2", "all"]
    assert hass.states.get(select).state == "main"
    assert hass.states.get(music).state == "off"

    await _choose(hass, loaded_entry, "zone2")
    # Nothing played: the choice alone sends nothing.
    assert hass.states.get(select).state == "zone2"
    telnet.sent.clear()
    await hass.services.async_call("switch", "turn_on", {"entity_id": music}, blocking=True)
    assert telnet.sent == ["Z2ON", "Z2NET"]
    await _push(hass, telnet, "Z2ON", "Z2NET")
    assert hass.states.get(music).state == "on"

    # The volume is zone 2's, as its media player shows it.
    player = hass.states.get(entity_id(hass, loaded_entry, "media_player_zone2"))
    assert float(hass.states.get(music_volume).state) == round(player.attributes["volume_level"] * 100)
    telnet.sent.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": music_volume, "value": 30}, blocking=True
    )
    assert telnet.sent and all(line.startswith("Z2") for line in telnet.sent), telnet.sent

    # Mute is zone 2's too.
    muted = entity_id(hass, loaded_entry, "switch_music_muted")
    telnet.sent.clear()
    await hass.services.async_call("switch", "turn_on", {"entity_id": muted}, blocking=True)
    assert telnet.sent == ["Z2MUON"]
    await _push(hass, telnet, "Z2MUON")
    assert hass.states.get(muted).state == "on"
    telnet.sent.clear()
    await hass.services.async_call("switch", "turn_off", {"entity_id": muted}, blocking=True)
    assert telnet.sent == ["Z2MUOFF"]

    # Off ends the music in zone 2, never the TV in the main zone.
    telnet.sent.clear()
    await hass.services.async_call("switch", "turn_off", {"entity_id": music}, blocking=True)
    assert telnet.sent == ["Z2OFF"]


async def test_a_new_choice_moves_the_music(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await async_enable(hass, loaded_entry, *KEYS)
    telnet = FakeTelnet.instances[-1]
    await _push(hass, telnet, "PWON", "ZMON", "SINET", "Z2OFF")
    telnet.sent.clear()
    await _choose(hass, loaded_entry, "zone2")
    assert telnet.sent == ["Z2ON", "Z2NET", "ZMOFF"]
    await _push(hass, telnet, "Z2ON", "Z2NET", "ZMOFF")

    # Back to all zones: the main zone joins (still on the network input),
    # zone 2 keeps playing.
    telnet.sent.clear()
    await _choose(hass, loaded_entry, "all")
    assert telnet.sent == ["ZMON"]
    assert not any(line.startswith("Z2") for line in telnet.sent), telnet.sent


async def test_all_zones_move_their_volume_together(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The main zone's volume shows; a change moves each zone by as much."""
    await async_enable(hass, loaded_entry, *KEYS)
    telnet = FakeTelnet.instances[-1]
    coordinator = loaded_entry.runtime_data
    await _push(hass, telnet, "PWON", "ZMON", "SINET", "MV40", "Z2ON", "Z2NET", "Z230")
    await _choose(hass, loaded_entry, "all")
    options = dict(loaded_entry.options)
    device = coordinator.device
    main_before = music_zone.level(coordinator, options)
    assert main_before is not None
    zone2_before = device.state.zone("zone2").volume_raw

    calls: list[tuple[str, float]] = []

    async def record(zone_id: str, raw: float) -> None:
        calls.append((zone_id, raw))

    with patch.object(device, "async_set_volume_raw", side_effect=record):
        await music_zone.async_set_level(hass, coordinator, options, main_before + 0.1)
    by_zone = dict(calls)
    step = by_zone["main"] - 40
    assert step > 0
    assert by_zone["zone2"] - zone2_before == pytest.approx(step, abs=0.5)

    # A zone that has not reported its volume is left alone.
    device.state.zone("zone2").volume_raw = None
    calls.clear()
    with patch.object(device, "async_set_volume_raw", side_effect=record):
        await music_zone.async_set_level(hass, coordinator, options, main_before)
    assert [zone for zone, _raw in calls] == ["main"]


async def test_a_disabled_zone_player_still_gets_its_volume(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    telnet = FakeTelnet.instances[-1]
    await _push(hass, telnet, "PWON", "Z2ON", "Z240")
    registry = er.async_get(hass)
    registry.async_update_entity(
        entity_id(hass, loaded_entry, "media_player_zone2"),
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    telnet = FakeTelnet.instances[-1]
    await _push(hass, telnet, "PWON", "Z2ON", "Z240")
    coordinator = loaded_entry.runtime_data
    coordinator.music_zone = "zone2"
    telnet.sent.clear()
    await music_zone.async_set_level(hass, coordinator, dict(loaded_entry.options), 0.0)
    assert telnet.sent == ["Z200"]


async def test_the_choice_comes_back_after_a_restart(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await async_enable(hass, loaded_entry, *KEYS)
    select = entity_id(hass, loaded_entry, "select_music_zone")
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    mock_restore_cache(hass, [State(select, "zone2")])
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.runtime_data.music_zone == "zone2"
    assert hass.states.get(select).state == "zone2"


async def test_a_zone_no_longer_shown_falls_back_to_the_main_zone(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    coordinator = loaded_entry.runtime_data
    options = {"zones": []}
    assert music_zone.chosen_zones(coordinator, options, "zone2") == ["main"]
    assert music_zone.chosen_zones(coordinator, options, "all") == ["main"]
    assert music_zone.chosen_zones(coordinator, {}, "all") == ["main", "zone2"]
    # Only the main zone shown: its own Music switch does it all.
    assert not music_zone.offered(coordinator, options)
    assert music_zone.offered(coordinator, {})
    # Unknown while the zone has not reported a volume.
    coordinator.data.zone("main").volume_raw = None
    assert music_zone.level(coordinator, {}) is None


async def test_linking_the_network_input_shows_the_music_entities(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """They start hidden; a player linked to the network input brings them."""
    from .common import registry_entry

    keys = ("select_music_zone", "number_music_volume", "switch_music_zones", "switch_music_muted")
    for key in keys:
        assert registry_entry(hass, loaded_entry, key).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            **loaded_entry.options,
            "linked_players": {"NETWORK": {"player": "media_player.music_assistant"}},
        },
    )
    await hass.async_block_till_done()
    for key in keys:
        assert registry_entry(hass, loaded_entry, key).disabled_by is None, key
