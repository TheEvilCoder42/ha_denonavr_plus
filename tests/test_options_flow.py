"""Tests for options_flow.py: the menu and the steps for volume, zones,
connection, entities, sources and sound modes."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.denonavr_plus import move
from custom_components.denonavr_plus import quiet as quiet_mode
from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION, DOMAIN


from custom_components.denonavr_plus.options_flow import DenonAvrOptionsFlow

from .common import options_step

HOST = "192.0.2.10"
MAC = "aa:bb:cc:dd:ee:ff"
MODEL = "AVR-X3600H"

pytestmark = pytest.mark.usefixtures("flow_without_setup")


async def test_options_keep_the_markers_they_do_not_show(hass: HomeAssistant) -> None:
    from homeassistant.helpers import entity_registry as er

    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: "192.0.2.10"}, minor_version=CONFIG_MINOR_VERSION,
        options={"channels_initialized": True},
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for zone in ("main", "zone2"):
        registry.async_get_or_create(
            "media_player", DOMAIN, f"aa:bb:cc:dd:ee:ff_media_player_{zone}", config_entry=entry
        )

    result = await options_step(hass, entry, "volume")
    assert result["type"] is FlowResultType.FORM
    # One section per zone of the receiver, read from the registry.
    fields = [str(key) for key in result["data_schema"].schema]
    assert fields == ["official_volume_scale", "main", "zone2"]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"official_volume_scale": True, "main": {"max_volume": -10.0}, "zone2": {}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        "channels_initialized": True,
        "official_volume_scale": True,
        "main": {"max_volume": -10.0, "volume_per_input": False, "announce_chime": False},
        "zone2": {"volume_per_input": False},
    }


async def test_options_refuse_a_turn_on_volume_above_the_maximum(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, minor_version=CONFIG_MINOR_VERSION, data={CONF_HOST: "192.0.2.10"})
    entry.add_to_hass(hass)
    result = await options_step(hass, entry, "volume")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"official_volume_scale": False, "main": {"max_volume": -30.0, "turn_on_volume": -20.0}},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "turn_on_above_max"}


async def test_steps_that_need_the_receiver_are_offered_only_with_it(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A menu entry that only ends in "not connected" is not offered."""
    from .fakes import FakeTelnet

    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert result["menu_options"] == [
        "volume", "turn_off", "zones", "quiet", "sources", "playback", "activities", "connection", "entities",
        "tests_start",
    ]
    hass.config_entries.options.async_abort(result["flow_id"])
    FakeTelnet.instances[-1].set_available(False)
    entry = MockConfigEntry(domain=DOMAIN, minor_version=CONFIG_MINOR_VERSION, data={CONF_HOST: "192.0.2.11"})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["volume", "turn_off", "zones", "quiet", "connection"]
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert "tests_start" not in result["menu_options"]


async def test_a_step_opened_before_the_receiver_went_away_says_so(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    for step in ("sources", "playback"):
        result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
        with patch.object(DenonAvrOptionsFlow, "_discovery", return_value=None):
            result = await hass.config_entries.options.async_configure(
                result["flow_id"], {"next_step_id": step}
            )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "not_connected"


async def test_sources_are_chosen_per_zone_and_renamed(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    result = await options_step(hass, loaded_entry, "sources")
    assert result["step_id"] == "sources"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"main": {"sources": ["DVD", "TUNER"]}, "zone2": {"sources": ["TUNER"]}},
    )
    assert result["step_id"] == "source_names"
    # Only the chosen sources are offered for renaming.
    assert [str(key) for key in result["data_schema"].schema] == ["DVD", "TUNER"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"DVD": "Player", "TUNER": "Tuner"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options["sources"] == {"main": ["DVD", "TUNER"], "zone2": ["TUNER"]}
    # An unchanged name is not stored.
    assert loaded_entry.options["source_names"] == {"DVD": "Player"}


async def test_choosing_every_source_means_all(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    every = [s.code for s in loaded_entry.runtime_data.device.discovery.visible_sources()]
    result = await options_step(hass, loaded_entry, "sources")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"main": {"sources": every}, "zone2": {"sources": every}}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert loaded_entry.options["sources"] == {"main": [], "zone2": []}


async def test_every_input_chosen_for_zone_2_stays_chosen(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Chosen here while Zone 2 was never preselected (as from the snapshot).

    "Every input" is stored as an empty list; the preselection at the next
    start must not take it for "never chosen".
    """
    from custom_components.denonavr_plus import zone_sources

    loaded_entry.runtime_data.markers.remove(zone_sources.OPT_ZONE2_SOURCES_ASKED)
    every = [s.code for s in loaded_entry.runtime_data.device.discovery.visible_sources()]
    result = await options_step(hass, loaded_entry, "sources")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"main": {"sources": every}, "zone2": {"sources": every}}
    )
    await hass.config_entries.options.async_configure(result["flow_id"], {})
    await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.options["sources"]["zone2"] == []
    # The choice is marked in the store only, not in the options (since 1.8).
    assert loaded_entry.runtime_data.markers.get(zone_sources.OPT_ZONE2_SOURCES_ASKED) is True
    assert zone_sources.OPT_ZONE2_SOURCES_ASKED not in loaded_entry.options


async def test_two_sources_cannot_share_a_name(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    result = await options_step(hass, loaded_entry, "sources")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"main": {"sources": ["DVD", "CD"]}, "zone2": {"sources": []}}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"DVD": "Disc", "CD": "Disc"}
    )
    assert result["errors"] == {"base": "duplicate_name"}


async def test_two_inputs_the_receiver_names_alike_do_not_block_saving(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """An input named "Tuner" on the receiver, next to the tuner's readable name."""
    discovery = loaded_entry.runtime_data.device.discovery
    for source in discovery.sources:
        if source.code == "CD":
            source.name = discovery.source_name("TUNER") or "Tuner"
    result = await options_step(hass, loaded_entry, "sources")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"main": {"sources": ["CD", "TUNER"]}, "zone2": {"sources": []}}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # A name given here still may not clash.
    result = await options_step(hass, loaded_entry, "sources")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"main": {"sources": ["CD", "DVD"]}, "zone2": {"sources": []}}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"DVD": discovery.source_name("CD")}
    )
    assert result["errors"] == {"base": "duplicate_name"}


async def test_sound_modes_are_chosen_and_renamed(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    import asyncio

    from .fakes import FakeTelnet

    FakeTelnet.instances[-1].push(
        "OPSMLALL MOV071Dolby Surround", "OPSMLALL MUS011Stereo", "OPSMLALL END"
    )
    await asyncio.sleep(0.15)
    result = await options_step(hass, loaded_entry, "sound_modes")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"sound_modes": ["Stereo"]}
    )
    assert result["step_id"] == "sound_mode_names"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"Stereo": "Zwei Kanäle"}
    )
    assert loaded_entry.options["sound_modes"] == ["Stereo"]
    assert loaded_entry.options["sound_mode_names"] == {"Stereo": "Zwei Kanäle"}
    # Readable names are on unless switched off.
    assert loaded_entry.options["readable_sound_modes"] is True


async def test_a_stored_source_no_longer_offered_does_not_block_the_step(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The form's defaults were the stored list, and submitting them failed."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "sources": {"main": ["DVD", "GONE"]}}
    )
    await hass.async_block_till_done()
    result = await options_step(hass, loaded_entry, "sources")
    # The form's own defaults, as a user who changes nothing sends them.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"main": {}, "zone2": {}}
    )
    assert result["step_id"] == "source_names"
    assert [str(key) for key in result["data_schema"].schema][0] == "DVD"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Kept for when the receiver offers it again.
    assert loaded_entry.options["sources"]["main"] == ["DVD", "GONE"]


async def test_a_stored_sound_mode_no_longer_reported_does_not_block_the_step(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    import asyncio

    from .fakes import FakeTelnet

    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "sound_modes": ["Stereo", "Gone"]}
    )
    await hass.async_block_till_done()
    FakeTelnet.instances[-1].push(
        "OPSMLALL MOV071Dolby Surround", "OPSMLALL MUS011Stereo", "OPSMLALL END"
    )
    await asyncio.sleep(0.15)
    result = await options_step(hass, loaded_entry, "sound_modes")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["step_id"] == "sound_mode_names"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert loaded_entry.options["sound_modes"] == ["Stereo", "Gone"]


async def test_zones_can_be_switched_off(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    result = await options_step(hass, loaded_entry, "zones")
    assert result["step_id"] == "zones"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"zones": [], "main_off_standby": True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options["zones"] == []
    assert loaded_entry.options["main_off_standby"] is True
    assert loaded_entry.options["settings_turn_on"] is False
    assert loaded_entry.options["source_in_standby"] is False
    # A change of zones reloads the entry; let it finish inside the test, or
    # it runs during teardown without the fake receiver.
    await hass.async_block_till_done()
    assert loaded_entry.state is ConfigEntryState.LOADED
    assert loaded_entry.runtime_data.shown_zones == frozenset({"main"})


async def test_connection_options_open_without_the_receiver(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, minor_version=CONFIG_MINOR_VERSION, data={CONF_HOST: "192.0.2.10"})
    entry.add_to_hass(hass)
    result = await options_step(hass, entry, "connection")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "connection"
    defaults = {
        str(key): key.default() for key in result["data_schema"].schema
    }
    assert defaults == {
        "poll_interval": 60, "heos": True, "http_only": False, "setup_refresh": 15
    }


async def test_connection_options_reload_the_entry(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    result = await options_step(hass, loaded_entry, "connection")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"poll_interval": 120.0, "heos": False, "http_only": False, "setup_refresh": 0.0},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options["poll_interval"] == 120
    assert loaded_entry.options["setup_refresh"] == 0
    # A change of the connection reloads the entry; let it finish here.
    await hass.async_block_till_done()
    assert loaded_entry.state is ConfigEntryState.LOADED
    coordinator = loaded_entry.runtime_data
    assert coordinator.connection == {
        "poll_interval": 120, "heos": False, "http_only": False, "setup_refresh": 0
    }
    assert coordinator.update_interval == timedelta(seconds=120)


async def test_the_move_is_undone_from_the_options(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = MockConfigEntry(domain=move.OFFICIAL, data={CONF_HOST: HOST}, title="Wohnzimmer")
    old.add_to_hass(hass)
    await move.async_move(hass, loaded_entry, old)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert result["menu_options"][-1] == "move_back"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "move_back"}
    )
    assert result["step_id"] == "move_back"
    assert result["description_placeholders"] == {"titles": "Wohnzimmer", "count": "0"}
    with patch.object(move, "async_move_back", AsyncMock()) as back:
        result = await hass.config_entries.options.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "moved_back")
    back.assert_awaited_once_with(hass, loaded_entry)


async def test_a_receiver_with_one_zone_gets_the_power_settings(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from custom_components.denonavr_plus.avr.models import ZoneDescriptor

    discovery = loaded_entry.runtime_data.device.discovery
    with patch.object(discovery, "zones", [ZoneDescriptor(id="main", index=1)]):
        result = await options_step(hass, loaded_entry, "zones")
        assert [str(key) for key in result["data_schema"].schema] == [
            "main_off_standby",
            "settings_turn_on",
            "source_in_standby",
            "television",
            "tv_input",
        ]
        tv_input = next(key for key in result["data_schema"].schema if str(key) == "tv_input")
        offered = [option["value"] for option in result["data_schema"].schema[tv_input].config["options"]]
        assert "TV AUDIO" in offered
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "main_off_standby": False,
                "settings_turn_on": True,
                "source_in_standby": True,
                "television": "media_player.lg_tv",
                "tv_input": "TV AUDIO",
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options["settings_turn_on"] is True
    assert loaded_entry.options["source_in_standby"] is True
    assert loaded_entry.options["television"] == "media_player.lg_tv"
    assert loaded_entry.options["tv_input"] == "TV AUDIO"
    assert "zones" not in loaded_entry.options


async def test_the_tv_input_is_kept_when_the_zones_step_cannot_list_inputs(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Offline the form has no inputs to offer; saving must not clear the TV's input."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "tv_input": "TV AUDIO"}
    )
    with patch(
        "custom_components.denonavr_plus.options_flow.DenonAvrOptionsFlow._discovery",
        return_value=None,
    ):
        result = await options_step(hass, loaded_entry, "zones")
        assert "tv_input" not in [str(key) for key in result["data_schema"].schema]
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {"main_off_standby": False, "settings_turn_on": False, "source_in_standby": False, "zones": ["zone2"]},
        )
    assert loaded_entry.options["tv_input"] == "TV AUDIO"


async def test_the_options_step_sets_it_up(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    result = await options_step(hass, loaded_entry, "quiet")
    fields = [str(key) for key in result["data_schema"].schema]
    assert fields[:3] == [quiet_mode.OPT_QUIET_ZONES, quiet_mode.OPT_QUIET_WHEN, quiet_mode.OPT_QUIET_MAX_VOLUME]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            quiet_mode.OPT_QUIET_ZONES: ["main"],
            quiet_mode.OPT_QUIET_WHEN: ["input_boolean.night"],
            quiet_mode.OPT_QUIET_MAX_VOLUME: -25,
        },
    )
    await hass.async_block_till_done()
    assert loaded_entry.options[quiet_mode.OPT_QUIET_ZONES] == ["main"]
    assert loaded_entry.options[quiet_mode.OPT_QUIET_MAX_VOLUME] == -25.0
    # The switch came with the first zone (a reload).
    assert hass.states.get("switch.avc_x3700h_quiet_mode") is not None


async def test_the_quiet_step_keeps_speech_clarity_it_does_not_show(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Without the field (no speech clarity to switch now) the choice made earlier stays."""
    from unittest.mock import patch

    from custom_components.denonavr_plus import clarity

    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, quiet_mode.OPT_QUIET_CLARITY: True}
    )
    with patch.object(clarity, "controls", return_value=[]):
        result = await options_step(hass, loaded_entry, "quiet")
        assert quiet_mode.OPT_QUIET_CLARITY not in [str(key) for key in result["data_schema"].schema]
        await hass.config_entries.options.async_configure(
            result["flow_id"], {quiet_mode.OPT_QUIET_MAX_VOLUME: -25}
        )
    assert loaded_entry.options[quiet_mode.OPT_QUIET_CLARITY] is True


#: The sound modes as an AVR-X2600H lists them.
SOUND_MODES = (
    "OPSMLALL MOV010Stereo",
    "OPSMLALL MOV021Dolby Audio - DD + DSur",
    "OPSMLALL MOV030Multi Ch Stereo",
    "OPSMLALL END",
    "OPSML 010Stereo",
    "OPSML 021Dolby Audio - DD + DSur",
    "OPSML END",
)


async def test_the_options_step_stores_the_rules(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Sound by signal (sound_rules.py)."""
    from .fakes import FakeTelnet

    FakeTelnet.instances[-1].push("PWON", "ZMON", *SOUND_MODES)
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    # Without the decoder (an AVR-X2000 never names it) the rules could never act.
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert "sound_modes" in result["menu_options"]
    assert "sound_rules" not in result["menu_options"]
    hass.config_entries.options.async_abort(result["flow_id"])
    FakeTelnet.instances[-1].push("SYSDA PCM")
    await asyncio.sleep(0.15)
    result = await options_step(hass, loaded_entry, "sound_rules")
    assert [str(key) for key in result["data_schema"].schema] == [
        "sound_for_stereo",
        "sound_for_multichannel",
        "sound_for_atmos",
        "sound_for_dts_x",
        "sound_rules_skip",
    ]
    modes = hass.states.get("media_player.avc_x3700h").attributes["sound_mode_list"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"sound_for_atmos": modes[0], "sound_rules_skip": ["PHONO"]}
    )
    assert loaded_entry.options["sound_for_atmos"] == modes[0]
    assert loaded_entry.options["sound_for_stereo"] is None
    assert loaded_entry.options["sound_rules_skip"] == ["PHONO"]


async def test_fading_and_turning_off_are_kept_per_zone(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Configure → Fade and turn off: empty fields are left out, other options stay."""
    from custom_components.denonavr_plus import empty_room, volume

    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "main": {volume.OPT_MAX_VOLUME: -10}}
    )
    result = await options_step(hass, loaded_entry, "turn_off")
    assert result["step_id"] == "turn_off"
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "main": {
                volume.OPT_FADE_OUT: 8,
                volume.OPT_SLEEP_FADE: 60,
                empty_room.OPT_EMPTY_ROOM: ["binary_sensor.living_room"],
                empty_room.OPT_EMPTY_MINUTES: 20,
            },
            "zone2": {empty_room.OPT_EMPTY_ROOM: [], empty_room.OPT_EMPTY_MINUTES: 15},
        },
    )
    assert loaded_entry.options[volume.OPT_TURN_OFF] == {
        "main": {
            volume.OPT_FADE_OUT: 8,
            volume.OPT_SLEEP_FADE: 60,
            empty_room.OPT_EMPTY_ROOM: ["binary_sensor.living_room"],
            empty_room.OPT_EMPTY_MINUTES: 20,
        },
        "zone2": {empty_room.OPT_EMPTY_MINUTES: 15},
    }
    # The volume options of the zone are another step's.
    assert loaded_entry.options["main"] == {volume.OPT_MAX_VOLUME: -10}
    # Shown again with what was chosen.
    result = await options_step(hass, loaded_entry, "turn_off")
    schema = result["data_schema"].schema
    main = next(value for key, value in schema.items() if str(key) == "main")
    fade = next(key for key in main.schema.schema if str(key) == volume.OPT_FADE_OUT)
    assert fade.description == {"suggested_value": 8}


async def test_the_largest_jump_is_a_volume_option(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from custom_components.denonavr_plus import volume

    result = await options_step(hass, loaded_entry, "volume")
    schema = result["data_schema"].schema
    main = next(value for key, value in schema.items() if str(key) == "main")
    assert volume.OPT_LARGEST_JUMP in [str(key) for key in main.schema.schema]


async def test_only_zones_with_a_sleep_timer_offer_its_fade(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from unittest.mock import patch

    from custom_components.denonavr_plus import volume

    with patch(
        "custom_components.denonavr_plus.options_flow.zones_of",
        return_value=["main", "zone2", "zone3"],
    ):
        result = await options_step(hass, loaded_entry, "turn_off")
    schema = result["data_schema"].schema
    fields = {
        str(key): [str(field) for field in value.schema.schema] for key, value in schema.items()
    }
    assert volume.OPT_SLEEP_FADE in fields["main"]
    assert volume.OPT_SLEEP_FADE in fields["zone2"]
    # Zone 3 has no sleep timer to fade before.
    assert volume.OPT_SLEEP_FADE not in fields["zone3"]
    assert volume.OPT_FADE_OUT in fields["zone3"]
