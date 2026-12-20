"""Tests for ma_setup.py: a repair while Music Assistant is not linked here."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.denonavr_plus import ma_setup
from custom_components.denonavr_plus.const import DOMAIN

from .common import entity_id

LINKED = {"linked_players": {"NETWORK": {"player": "media_player.music_assistant"}}}


def _issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, ma_setup.issue_id(entry.entry_id))


@pytest.fixture
def music_assistant(hass: HomeAssistant) -> Iterator[MockConfigEntry]:
    """A loaded Music Assistant entry; not loaded again at the end (no client here)."""
    entry = MockConfigEntry(domain=ma_setup.MUSIC_ASSISTANT, state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    yield entry
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_without_music_assistant_nothing_is_raised(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    ma_setup.async_update_issue(hass, loaded_entry)
    assert _issue(hass, loaded_entry) is None
    # Set up but not loaded counts as not there.
    MockConfigEntry(domain=ma_setup.MUSIC_ASSISTANT).add_to_hass(hass)
    assert not ma_setup.loaded(hass)


async def test_music_assistant_without_a_link_names_the_entities(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, music_assistant: MockConfigEntry
) -> None:
    ma_setup.async_update_issue(hass, loaded_entry)
    issue = _issue(hass, loaded_entry)
    assert issue is not None and issue.translation_key == ma_setup.ISSUE
    assert issue.translation_placeholders == {
        "title": loaded_entry.title,
        "power": entity_id(hass, loaded_entry, "switch_music_zones"),
        "volume": entity_id(hass, loaded_entry, "number_music_volume"),
        "mute": entity_id(hass, loaded_entry, "switch_music_muted"),
    }

    # Linking the network input in the options removes it.
    hass.config_entries.async_update_entry(loaded_entry, options={**loaded_entry.options, **LINKED})
    await hass.async_block_till_done()
    assert _issue(hass, loaded_entry) is None


async def test_one_zone_only_names_the_main_zone_entities(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    coordinator = loaded_entry.runtime_data
    assert ma_setup.control_entities(hass, coordinator, {"zones": []}) == {
        "power": entity_id(hass, loaded_entry, "switch_music_main"),
        "volume": entity_id(hass, loaded_entry, "media_player_main"),
        "mute": entity_id(hass, loaded_entry, "media_player_main"),
    }


async def test_the_check_runs_at_start_and_goes_with_the_entry(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, music_assistant: MockConfigEntry
) -> None:
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, loaded_entry) is not None
    # Kept over an unload, so that ignoring it lasts; removing the entry takes it.
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    assert _issue(hass, loaded_entry) is not None
    assert await hass.config_entries.async_remove(loaded_entry.entry_id)
    assert _issue(hass, loaded_entry) is None


async def test_music_assistant_loading_later_is_checked_and_an_ignore_lasts(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    music = MockConfigEntry(domain=ma_setup.MUSIC_ASSISTANT, state=ConfigEntryState.SETUP_RETRY)
    music.add_to_hass(hass)
    ma_setup.async_update_issue(hass, loaded_entry)
    assert _issue(hass, loaded_entry) is None

    # Music Assistant loads after Home Assistant has started.
    music.mock_state(hass, ConfigEntryState.LOADED)
    async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, music)
    await hass.async_block_till_done()
    assert _issue(hass, loaded_entry) is not None

    # Ignored, then Music Assistant retries its setup: the ignore is kept.
    ir.async_ignore_issue(hass, DOMAIN, ma_setup.issue_id(loaded_entry.entry_id), True)
    music.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, music)
    music.mock_state(hass, ConfigEntryState.LOADED)
    async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, music)
    await hass.async_block_till_done()
    issue = _issue(hass, loaded_entry)
    assert issue is not None and issue.dismissed_version is not None
    music.mock_state(hass, ConfigEntryState.NOT_LOADED)


def _ma_player(hass: HomeAssistant, unique_id: str, name: str) -> str:
    item = er.async_get(hass).async_get_or_create("media_player", "music_assistant", unique_id)
    hass.states.async_set(item.entity_id, "idle", {"friendly_name": name})
    return item.entity_id


async def test_the_player_found_is_linked_in_one_step(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, music_assistant: MockConfigEntry
) -> None:
    from homeassistant.components.repairs import DOMAIN as REPAIRS, repairs_flow_manager
    from homeassistant.data_entry_flow import FlowResultType
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, REPAIRS, {})
    # Music Assistant's player made of this receiver's own player is never offered.
    _ma_player(hass, entity_id(hass, loaded_entry, "media_player_main"), loaded_entry.title)
    player = _ma_player(hass, "a1b2c3d4e5f6", f"Living room {loaded_entry.title}")
    ma_setup.async_update_issue(hass, loaded_entry)
    issue = _issue(hass, loaded_entry)
    assert issue is not None and issue.is_fixable
    assert issue.translation_key == ma_setup.ISSUE_LINK
    assert issue.translation_placeholders["player"] == player

    manager = repairs_flow_manager(hass)
    assert manager is not None
    result = await manager.async_init(DOMAIN, data={"issue_id": ma_setup.issue_id(loaded_entry.entry_id)})
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "confirm")
    result = await manager.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options["linked_players"]["NETWORK"]["player"] == player
    assert _issue(hass, loaded_entry) is None


async def test_linking_when_the_player_is_gone_points_to_the_options(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    flow = ma_setup.LinkRepairFlow(loaded_entry.entry_id, "media_player.gone")
    flow.hass = hass
    result = await flow.async_step_confirm({})
    assert result["reason"] == "music_assistant_link_not_possible"
    flow = ma_setup.LinkRepairFlow("missing", "media_player.gone")
    flow.hass = hass
    result = await flow.async_step_confirm({})
    assert result["reason"] == "music_assistant_link_not_possible"
