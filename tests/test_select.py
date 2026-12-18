"""Tests for select.py."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.denonavr_plus import volume
from custom_components.denonavr_plus.avr.profile import load_profile
from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION, DOMAIN
from custom_components.denonavr_plus.helpers import enum_options, option_key

from .common import async_enable, entity_id, power_on_entry, registry_entry
from .fakes import HOST, FakeTelnet
from .setup_api import FakeSetupApi, answering_receiver


async def _push(hass: HomeAssistant, *lines: str) -> None:
    FakeTelnet.instances[-1].push(*lines)
    # Device updates are debounced by 0.1 s before they reach the coordinator.
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()


async def test_setup_selects_start_disabled(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    for key in ("select_dynamic_volume", "select_dimmer", "select_sound_mode"):
        assert registry_entry(hass, loaded_entry, key).disabled_by is None, key
    for key in (
        "select_volume_limit",
        "select_lpf_for_lfe",
        "select_aspect_ratio",
        "select_eq_channel",
        "select_eq_speaker_selection",
    ):
        assert registry_entry(hass, loaded_entry, key).disabled_by is not None, key


async def test_choosing_an_option_sends_its_command(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    spec = load_profile().control("dynamic_volume")
    assert spec is not None
    select = entity_id(hass, loaded_entry, "select_dynamic_volume")
    state = hass.states.get(select)
    assert state is not None
    option = state.attributes["options"][-1]
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": select, "option": option},
        blocking=True,
    )
    assert any(line.startswith(spec.prefix) for line in telnet.sent), telnet.sent


async def test_fixed_options_are_keys_shown_translated(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The state is a key; the name on screen comes from the translations."""
    select = entity_id(hass, loaded_entry, "select_dimmer")
    state = hass.states.get(select)
    assert state is not None
    assert state.attributes["options"] == ["bright", "dim", "dark", "off"]
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": select, "option": "dark"},
        blocking=True,
    )
    assert telnet.sent == ["DIM DAR"]
    await _push(hass, "DIM DAR")
    state = hass.states.get(select)
    assert state is not None and state.state == "dark"


async def test_arc_and_earc_are_shown_but_never_sent(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """SDARC and SDEARC are "EVENT only" in every document from 2015 to 2022."""
    await async_enable(hass, loaded_entry, "select_input_mode")
    select = entity_id(hass, loaded_entry, "select_input_mode")
    await _push(hass, "SDEARC")
    state = hass.states.get(select)
    assert state is not None and state.state == "earc"
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "select", "select_option", {"entity_id": select, "option": "arc"}, blocking=True
        )
    assert err.value.translation_key == "reported_only"
    assert not [line for line in telnet.sent if line.startswith("SD")]
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "auto"}, blocking=True
    )
    assert "SDAUTO" in telnet.sent


def test_the_main_zone_auto_standby_has_only_its_documented_times() -> None:
    """2 h, 4 h and 8 h are Zone 2 and Zone 3 values (Z2STBY, Z3STBY) only."""
    spec = load_profile().control("auto_standby")
    assert spec is not None
    assert spec.values == ["OFF", "15M", "30M", "60M"]


def _fixed_options() -> dict[str, list[str]]:
    """Translation key -> option keys of every select with a fixed option set."""
    profile = load_profile()
    found = {
        spec.id: enum_options(spec)[0]
        for spec in profile.controls.values()
        if spec.kind == "enum"
    }
    found["speaker_size"] = [
        option_key(label) for label in profile.speakers["sizes"]["options"].values()
    ]
    found["subwoofer_count"] = [
        option_key(label)
        for label in profile.speakers.get(
            "subwoofer_count", {"NON": "None", "1SP": "1", "2SP": "2"}
        ).values()
    ]
    for section in ("video_web", "speakers_web"):
        for control in profile.grammar[section]["controls"]:
            if control.get("kind") == "select" and control.get("options"):
                found[control["id"]] = [
                    option_key(v) for v in control["options"].values()
                ]
    return found


def test_every_fixed_option_has_a_name_in_every_language() -> None:
    """A key without a translation would show as the bare key."""
    package = Path(__file__).parent.parent / "custom_components" / "denonavr_plus"
    fixed = _fixed_options()
    assert len(fixed) > 25
    for path in [
        package / "strings.json",
        *sorted((package / "translations").glob("*.json")),
    ]:
        names = json.loads(path.read_text(encoding="utf-8"))["entity"]["select"]
        for key, options in fixed.items():
            state = names[key].get("state", {})
            missing = [option for option in options if option not in state]
            assert not missing, (path.name, key, missing)


@pytest.mark.assumed(
    "TPAN<nn> recalls a preset per the 2015 X-series document; an AVR-X2600H "
    "reports TPAN01, recalling through this select has not been tried"
)
async def test_the_tuner_preset_is_offered_while_the_tuner_plays(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from homeassistant.const import STATE_UNKNOWN

    await async_enable(hass, loaded_entry, "select_tuner_preset")
    select = entity_id(hass, loaded_entry, "select_tuner_preset")
    await _push(hass, "PWON", "ZMON", "SICD")
    # Off the tuner it is unknown, not unavailable: it can still be chosen.
    assert hass.states.get(select).state == STATE_UNKNOWN
    await _push(hass, "SITUNER", "TPAN07")
    state = hass.states.get(select)
    assert state is not None and state.state == "07"
    assert len(state.attributes["options"]) == 56
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "12"}, blocking=True
    )
    assert telnet.sent == ["TPAN12"]


async def test_the_tuner_presets_carry_the_names_the_receiver_gives(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """OPTPN ? names DAB presets (Marantz Cinema 60): the select shows "01 MNM"."""
    await async_enable(hass, loaded_entry, "select_tuner_preset")
    select = entity_id(hass, loaded_entry, "select_tuner_preset")
    await _push(
        hass, "PWON", "ZMON", "SITUNER", "TPAN01", "OPTPN01         MNM     ", "OPTPN14         009010"
    )
    state = hass.states.get(select)
    assert state is not None and state.state == "01 MNM"
    assert state.attributes["options"][:2] == ["01 MNM", "02"]
    assert state.attributes["options"][13] == "14 FM 90.10 MHz"
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "14 FM 90.10 MHz"}, blocking=True
    )
    assert telnet.sent == ["TPAN14"]


async def test_a_tuner_preset_switches_to_the_tuner_first(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await async_enable(hass, loaded_entry, "select_tuner_preset")
    select = entity_id(hass, loaded_entry, "select_tuner_preset")
    await _push(hass, "PWON", "ZMON", "SICD")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()

    async def choose() -> None:
        await hass.services.async_call(
            "select", "select_option", {"entity_id": select, "option": "12"}, blocking=True
        )

    task = asyncio.ensure_future(choose())
    await asyncio.sleep(0.05)
    telnet.push("SITUNER")
    await task
    assert telnet.sent == ["SITUNER", "TPAN12"]


async def test_a_preset_from_standby_waits_for_the_zone(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Nothing but ZMON until the zone reports on: a waking receiver drops commands."""
    from unittest.mock import patch

    await async_enable(hass, loaded_entry, "select_tuner_preset")
    select = entity_id(hass, loaded_entry, "select_tuner_preset")
    await _push(hass, "PWON", "ZMOFF", "SITUNER")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()

    async def choose() -> None:
        await hass.services.async_call(
            "select", "select_option", {"entity_id": select, "option": "12"}, blocking=True
        )

    with patch("custom_components.denonavr_plus.avr.tuner.TUNER_POWER_SETTLE", 0):
        task = asyncio.ensure_future(choose())
        await asyncio.sleep(0.3)
        assert telnet.sent == ["ZMON"]
        telnet.push("ZMON")
        await task
    assert telnet.sent == ["ZMON", "SITUNER", "TPAN12"]


# The speaker and /ajax selects, on a receiver that answers ----------------------


@pytest.fixture
async def setup_api(
    hass: HomeAssistant, receiver_network: Any
) -> AsyncIterator[FakeSetupApi]:
    api = FakeSetupApi()
    with answering_receiver(api):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: HOST}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        api.entry = entry  # type: ignore[attr-defined]
        yield api


async def _choose(
    hass: HomeAssistant, entry: MockConfigEntry, key: str, option: str
) -> list[str]:
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, entry, key), "option": option},
        blocking=True,
    )
    return list(telnet.sent)


def _state(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    state = hass.states.get(entity_id(hass, entry, key))
    assert state is not None
    return state.state


async def test_speaker_selects_show_and_set_the_receivers_values(
    hass: HomeAssistant, setup_api: FakeSetupApi
) -> None:
    entry = setup_api.entry  # type: ignore[attr-defined]
    assert _state(hass, entry, "select_crossover_FRO") == "80 Hz"
    assert _state(hass, entry, "select_speaker_size_FRO") == "small"
    assert _state(hass, entry, "select_speaker_size_CEN") == "large"
    assert _state(hass, entry, "select_subwoofer_count") == "1"

    assert await _choose(hass, entry, "select_crossover_FRO", "100 Hz") == [
        "SSCFRFRO 100"
    ]
    assert await _choose(hass, entry, "select_speaker_size_FRO", "large") == [
        "SSSPCFRO LAR"
    ]
    assert await _choose(hass, entry, "select_subwoofer_count", "2") == ["SSSPCSWF 2SP"]


@pytest.mark.assumed(
    "SSSPCSWF YES/NO is confirmed as an answer (AVR-X2000, AVR-X2600H), not "
    "as a command; switching the subwoofer on the receiver would settle it"
)
async def test_a_subwoofer_answered_yes_or_no_is_shown_and_set_that_way(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """The AVR-X2000 with its subwoofer set to None."""

    from .setup_api import TELNET_ANSWERS

    api = FakeSetupApi()
    answer = ["SSSPCFRO LAR", "SSSPCCEN NON", "SSSPCSWF NO", "SSSPCSBK NON", "SSSPCSBK 2SP"]
    with answering_receiver(api), patch.dict(TELNET_ANSWERS, {"SSSPC ?": answer}):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: HOST}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        state = hass.states.get(entity_id(hass, entry, "select_subwoofer_count"))
        assert state is not None
        assert state.state == "none"
        assert state.attributes["options"] == ["none", "1"]
        assert await _choose(hass, entry, "select_subwoofer_count", "1") == ["SSSPCSWF YES"]
        assert entry.runtime_data.device.discovery.configured_channels == {"FL", "FR"}
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_crossover_mode_decides_which_crossover_applies(
    hass: HomeAssistant, setup_api: FakeSetupApi
) -> None:
    entry = setup_api.entry  # type: ignore[attr-defined]
    assert _state(hass, entry, "select_crossover_speaker_selection") == "Individual"
    assert _state(hass, entry, "select_crossover_all") == "unavailable"

    assert await _choose(hass, entry, "select_crossover_speaker_selection", "All") == [
        "SSCFR ALL"
    ]
    await _push(hass, "SSCFR ALL")

    assert _state(hass, entry, "select_crossover_FRO") == "unavailable"
    assert _state(hass, entry, "select_crossover_all") == "80 Hz"
    assert await _choose(hass, entry, "select_crossover_all", "120 Hz") == [
        "SSCFRALL 120"
    ]


async def test_quick_select_recalls_a_preset_by_name(
    hass: HomeAssistant, setup_api: FakeSetupApi
) -> None:
    entry = setup_api.entry  # type: ignore[attr-defined]
    assert _state(hass, entry, "select_quick_select") == "TV"

    assert await _choose(hass, entry, "select_quick_select", "Music") == ["MSQUICK2"]
    await _push(hass, "MSQUICK0")

    assert _state(hass, entry, "select_quick_select") == "unknown"


async def test_graphic_eq_selects_switch_mode_and_channel(
    hass: HomeAssistant, setup_api: FakeSetupApi
) -> None:
    entry = setup_api.entry  # type: ignore[attr-defined]
    # The curve is read by the poll after setup; read it now.
    await entry.runtime_data.device.graphic_eq.refresh()
    await _push(hass)
    state = hass.states.get(entity_id(hass, entry, "select_eq_channel"))
    assert state is not None
    # Flags 3303: channels 0, 1 and 3 are adjustable.
    assert state.attributes["options"] == ["Front L", "Front R", "Surround L"]
    assert _state(hass, entry, "select_eq_speaker_selection") == "Each"

    await _choose(hass, entry, "select_eq_channel", "Surround L")
    assert setup_api.reads[-1] == ("audio", 10, {"opt1": "3", "opt2": "0"})

    await _choose(hass, entry, "select_eq_speaker_selection", "All")
    assert setup_api.writes[-1] == (
        "audio",
        10,
        "<GraphicEQ><SpeakerSelection>1</SpeakerSelection></GraphicEQ>",
    )


async def test_setup_api_selects_write_the_chosen_value(
    hass: HomeAssistant, setup_api: FakeSetupApi
) -> None:
    entry = setup_api.entry  # type: ignore[attr-defined]
    # Fixed options are keys; receiver-supplied ones keep the receiver's names.
    assert _state(hass, entry, "select_hdmi_power_off_control") == "video"
    assert _state(hass, entry, "select_pass_through_source") == "Apple TV"
    assert _state(hass, entry, "select_amp_assign") == "7.1ch + ZONE2"
    assert _state(hass, entry, "select_height_speaker") == "unknown"

    await _choose(hass, entry, "select_hdmi_power_off_control", "all")
    await _choose(hass, entry, "select_pass_through_source", "Blu-ray")
    await _choose(hass, entry, "select_amp_assign", "9.1ch")

    assert setup_api.writes == [
        ("video", 3, "<PowerOffControl>1</PowerOffControl>"),
        ("video", 3, "<PassThroughSource><Source>2</Source></PassThroughSource>"),
        ("speakers", 2, "<AmpAssign><AssignMode>1</AssignMode></AmpAssign>"),
    ]


@pytest.mark.assumed(
    "VSSCH8K comes from Denon's 2020 command list; no receiver has taken it yet"
)
async def test_the_resolution_follows_the_receivers_list(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """An AVC-X3700H lists its HDMI resolutions as Resolution, with 8K and
    without 1080p:24Hz and 4K (60/50); it answers VSSCH ? as an AVR-X2600H does."""
    from unittest.mock import AsyncMock, patch

    from homeassistant.const import CONF_HOST
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.denonavr_plus.avr.transport import GoformClient
    from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION, DOMAIN

    from .conftest import deviceinfo

    async def answering(
        host: str, queries: list[str], on_line: Any, is_complete: Any, **kwargs: Any
    ) -> None:
        if "VSSCH ?" in queries:
            on_line("VSSCHAUTO")

    with (
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVC-X3700H-Deviceinfo-8080.xml")),
        ),
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", answering),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: "192.0.2.10"}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        select = entity_id(hass, entry, "select_resolution_hdmi")
        er.async_get(hass).async_update_entity(select, disabled_by=None)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    state = hass.states.get(select)
    assert state is not None
    assert state.attributes["options"] == ["auto", "480p_576p", "1080i", "720p", "1080p", "4k", "8k"]


async def test_the_dirac_slots_carry_the_names_of_their_filters(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """A Marantz AV 20 sends OPDLSSL<n>NAME by itself (mauko/MarantzHA protocol notes).

    Slot 3 is empty; the plain option still selects (an older automation).
    """

    async def answering(
        host: str, queries: list[str], on_line: Any, is_complete: Any, **kwargs: Any
    ) -> None:
        if "PSDIRAC ?" in queries:
            on_line("PSDIRAC 1")

    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", answering):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: "192.0.2.10"}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await async_enable(hass, entry, "select_dirac_filter")
    select = entity_id(hass, entry, "select_dirac_filter")
    plain = hass.states.get(select).attributes["options"]
    assert len(plain) == 4
    await _push(
        hass,
        "PSDIRAC 1",
        "OPDLSSL1NAME ALeft-HigherLowerShelfs  ",
        "OPDLSSL1IMP ON",
        "OPDLSSL1TYP ART",
        "OPDLSSL2NAME ArendalLeft",
        "OPDLSSL3NAME ",
        "OPDLSSL3IMP OFF",
        "OPDLS END",
    )
    state = hass.states.get(select)
    assert state.attributes["options"] == ["1 ALeft-HigherLowerShelfs", "2 ArendalLeft", plain[3]]
    assert state.state == "1 ALeft-HigherLowerShelfs"
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "2 ArendalLeft"}, blocking=True
    )
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": plain[3]}, blocking=True
    )
    assert telnet.sent == ["PSDIRAC 2", "PSDIRAC OFF"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_sound_mode_select_shows_readable_names(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    select = entity_id(hass, loaded_entry, "select_sound_mode")
    await _push(hass, "OPSML 010Stereo", "OPSML 021Dolby Audio - DD + DSur", "OPSML END")
    state = hass.states.get(select)
    assert state.attributes["options"] == ["Stereo", "Dolby Surround"]
    assert state.state == "Dolby Surround"
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    # The receiver reports each step, so the way there waits for nothing.
    telnet.echo = True
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "Dolby Surround"}, blocking=True
    )
    assert telnet.sent and telnet.sent[0].startswith("MS")


async def test_a_mode_has_the_same_name_in_the_select_and_the_player(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Two modes the receiver listed would both read Dolby Surround: both keep their names."""
    select = entity_id(hass, loaded_entry, "select_sound_mode")
    main = entity_id(hass, loaded_entry, "media_player_main")
    await _push(
        hass,
        "PWON",
        "ZMON",
        "OPSMLALL MOV021Dolby Audio - DD + DSur",
        "OPSMLALL MOV030Multi In + DSur",
        "OPSMLALL END",
        "OPSML 021Dolby Audio - DD + DSur",
        "OPSML END",
    )
    assert hass.states.get(select).attributes["options"] == ["Dolby Audio - DD + DSur"]
    assert hass.states.get(main).attributes["sound_mode"] == "Dolby Audio - DD + DSur"


async def test_the_sound_mode_select_takes_the_receiver_s_names_too(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The receiver's name, in any case, chooses the mode shown under its short name."""
    from homeassistant.exceptions import ServiceValidationError

    select = entity_id(hass, loaded_entry, "select_sound_mode")
    await _push(hass, "OPSML 010Stereo", "OPSML 021Dolby Audio - DD + DSur", "OPSML END")
    device = loaded_entry.runtime_data.device
    with patch.object(type(device), "async_select_sound_mode", AsyncMock()) as choose:
        for name in ("Dolby Audio - DD + DSur", "dolby audio - dd + dsur", "DOLBY SURROUND"):
            await hass.services.async_call(
                "select", "select_option", {"entity_id": select, "option": name}, blocking=True
            )
            choose.assert_awaited_with("Dolby Audio - DD + DSur")
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                "select", "select_option", {"entity_id": select, "option": "Jazz Club"}, blocking=True
            )


async def test_a_name_shown_wins_over_another_mode_s_receiver_name(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Mode A (receiver name Dolby Surround) renamed, mode B shown as Dolby Surround:
    any spelling of Dolby Surround chooses B, in the select and in the media player."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={"sound_mode_names": {"Dolby Surround": "DSur upmix"}}
    )
    select = entity_id(hass, loaded_entry, "select_sound_mode")
    main = entity_id(hass, loaded_entry, "media_player_main")
    await _push(
        hass, "PWON", "ZMON", "OPSML 010Dolby Surround", "OPSML 021Dolby Audio - DD + DSur", "OPSML END"
    )
    assert hass.states.get(select).attributes["options"] == ["DSur upmix", "Dolby Surround"]
    device = loaded_entry.runtime_data.device
    with patch.object(type(device), "async_select_sound_mode", AsyncMock()) as choose:
        for name in ("Dolby Surround", "dolby surround"):
            await hass.services.async_call(
                "select", "select_option", {"entity_id": select, "option": name}, blocking=True
            )
            choose.assert_awaited_with("Dolby Audio - DD + DSur")
            await hass.services.async_call(
                "media_player", "select_sound_mode", {"entity_id": main, "sound_mode": name},
                blocking=True,
            )
            choose.assert_awaited_with("Dolby Audio - DD + DSur")
        # The renamed mode by its new name.
        await hass.services.async_call(
            "select", "select_option", {"entity_id": select, "option": "dsur UPMIX"}, blocking=True
        )
        choose.assert_awaited_with("Dolby Surround")


async def test_the_sound_mode_select_is_never_empty(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Without the group lists (OPSML, OPSMLALL), every mode the receiver has."""
    discovery = loaded_entry.runtime_data.device.discovery
    discovery.current_sound_modes = []
    discovery.sound_mode_groups = {}
    loaded_entry.runtime_data.async_update_listeners()
    await hass.async_block_till_done()
    state = hass.states.get(entity_id(hass, loaded_entry, "select_sound_mode"))
    assert state is not None
    # The recording lists no modes either: the ones its device description names.
    assert state.attributes["options"] == ["Game"]
    # And the current mode, which the receiver reports as its token only.
    loaded_entry.runtime_data.data.values.pop("sound_mode_display", None)
    loaded_entry.runtime_data.data.values["sound_mode"] = "GAME"
    loaded_entry.runtime_data.async_update_listeners()
    await hass.async_block_till_done()
    state = hass.states.get(entity_id(hass, loaded_entry, "select_sound_mode"))
    assert state is not None and state.state == "Game"


async def test_each_zone_with_activities_gets_a_select_to_start_them(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from custom_components.denonavr_plus import activities

    with pytest.raises(AssertionError):
        registry_entry(hass, loaded_entry, "select_activity_main")
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            activities.OPT_ACTIVITIES: [
                {"name": "Film", "zone": "main", "source": "DVD"},
                {"name": "Music", "zone": "main", "source": "CD"},
            ]
        },
    )
    await hass.async_block_till_done()
    # The entry reloads for the new select; only the main zone has activities.
    select = entity_id(hass, loaded_entry, "select_activity_main")
    with pytest.raises(AssertionError):
        registry_entry(hass, loaded_entry, "select_activity_zone2")
    # The id the example dashboard uses (with the recorded receiver's name).
    assert select == "select.avc_x3700h_activity"
    state = hass.states.get(select)
    assert state.attributes["options"] == ["Film", "Music"]
    assert state.state == "unknown"
    telnet = FakeTelnet.instances[-1]
    telnet.push("PWON", "ZMON", "SICD")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    telnet.sent.clear()
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "Film"}, blocking=True
    )
    assert telnet.sent == ["SIDVD"]
    telnet.push("SIDVD")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert hass.states.get(select).state == "Film"
    # Another input by hand ends the activity.
    telnet.push("SICD")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert hass.states.get(select).state == "unknown"



@pytest.mark.parametrize(("source", "restored"), [("SIDVD", "Film"), ("SICD", "unknown")])
async def test_the_activity_select_restores_an_activity_still_on_its_input(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, source: str, restored: str
) -> None:
    """After a restart: Film again while the zone is on DVD; ended otherwise."""
    from pytest_homeassistant_custom_component.common import mock_restore_cache

    from custom_components.denonavr_plus import activities

    hass.config_entries.async_update_entry(
        loaded_entry,
        options={activities.OPT_ACTIVITIES: [{"name": "Film", "zone": "main", "source": "DVD"}]},
    )
    await hass.async_block_till_done()
    select = entity_id(hass, loaded_entry, "select_activity_main")
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    mock_restore_cache(hass, [State(select, "Film")])
    start = FakeTelnet.async_start

    async def reporting(self: FakeTelnet) -> None:
        await start(self)
        self.push("PWON", "ZMON", source)

    with patch.object(FakeTelnet, "async_start", reporting):
        assert await hass.config_entries.async_setup(loaded_entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get(select).state == restored
    expected = {"main": "Film"} if restored == "Film" else {}
    assert loaded_entry.runtime_data.started_activities == expected


async def test_the_activity_select_shows_an_activity_started_by_the_action(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from custom_components.denonavr_plus import activities

    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            activities.OPT_ACTIVITIES: [
                {"name": "Film", "zone": "main", "source": "DVD"},
                {"name": "Late film", "zone": "main", "source": "DVD"},
            ]
        },
    )
    await hass.async_block_till_done()
    select = entity_id(hass, loaded_entry, "select_activity_main")
    main = entity_id(hass, loaded_entry, "media_player_main")
    telnet = FakeTelnet.instances[-1]
    telnet.push("PWON", "ZMON", "SIDVD")
    await asyncio.sleep(0.15)
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "Film"}, blocking=True
    )
    await hass.services.async_call(
        DOMAIN, "start_activity", {"entity_id": main, "activity": "late film"}, blocking=True
    )
    await hass.async_block_till_done()
    # The same input: the select follows what was started last.
    assert hass.states.get(select).state == "Late film"


async def test_each_input_has_its_4k_8k_format_and_hdcp(
    hass: HomeAssistant, web_control: FakeSetupApi
) -> None:
    """The AVC-X3900H's inputs on the Inputs device, named as the receiver names them."""
    entry = web_control.entry  # type: ignore[attr-defined]
    entity = entity_id(hass, entry, "select_input_signal_format_1")
    state = hass.states.get(entity)
    assert state.state == "enhanced"
    # Custom only where the input allows it.
    assert state.attributes["options"] == ["standard", "enhanced", "8k_enhanced"]
    assert state.attributes["settable"] is True
    item = registry_entry(hass, entry, "select_input_signal_format_1")
    device = dr.async_get(hass).async_get(item.device_id)
    assert device.name.endswith("Inputs")
    assert entity.endswith("aap_4k_8k_signal_format")
    with patch("custom_components.denonavr_plus.avr.setup_page.SetupPageController.async_set_item") as write:
        await hass.services.async_call(
            "select", "select_option", {"entity_id": entity, "option": "8k_enhanced"}, blocking=True
        )
    write.assert_awaited_once_with("input_signal_format", "1", "4")
    # TV Audio is grayed on the receiver: shown, not changed.
    tv_audio = entity_id(hass, entry, "select_input_hdcp_6")
    assert hass.states.get(tv_audio).attributes["settable"] is False
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "select", "select_option", {"entity_id": tv_audio, "option": "hdcp_2_3"}, blocking=True
        )
    assert err.value.translation_key == "setting_not_taken_menu_grayed"
    # Refused as grayed before the option is looked at, also when called directly.
    # Named once, with its sub-device: "AVC-X3700H shows Inputs TV Audio HDCP grayed out …".
    assert err.value.translation_placeholders == {
        "model": "AVC-X3700H",
        "setting": "Inputs TV Audio HDCP",
    }
    grayed = hass.data["entity_components"]["select"].get_entity(tv_audio)
    with pytest.raises(HomeAssistantError) as err:
        await grayed.async_select_option("not_an_option")
    assert err.value.translation_key == "setting_not_taken_menu_grayed"


async def test_a_speaker_layout_is_only_prepared_by_its_select(
    hass: HomeAssistant, web_control: FakeSetupApi
) -> None:
    entry = web_control.entry  # type: ignore[attr-defined]
    entity = entity_id(hass, entry, "select_speaker_layout")
    state = hass.states.get(entity)
    assert state.state == "7_1ch_front_b"
    assert "preamplifier" in state.attributes["options"]
    assert state.attributes["prepared"] is False
    await hass.services.async_call(
        "select", "select_option", {"entity_id": entity, "option": "preamplifier"}, blocking=True
    )
    state = hass.states.get(entity)
    assert state.state == "preamplifier" and state.attributes["prepared"] is True
    assert web_control.writes == []


async def test_a_speaker_layout_chosen_while_one_is_written_is_refused(
    hass: HomeAssistant, web_control: FakeSetupApi
) -> None:
    """It was silently dropped: the select kept showing the old layout."""
    from unittest.mock import PropertyMock, patch

    import pytest
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.denonavr_plus.avr.speaker_layout import SpeakerLayout

    entry = web_control.entry  # type: ignore[attr-defined]
    entity = entity_id(hass, entry, "select_speaker_layout")
    with patch.object(SpeakerLayout, "busy", new_callable=PropertyMock, return_value=True):
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                "select", "select_option", {"entity_id": entity, "option": "preamplifier"}, blocking=True
            )
    assert err.value.translation_key == "speaker_layout_busy"


@pytest.mark.assumed(
    "an AVR-X2000 and an AVR-X2600H answered SSVCTZMAPON LAS, an AVR-X2700H "
    "SSVCTZMAPON 36; MUT and writing any of them come from the receivers' menu "
    "(Last, Mute, a level) and Denon Advanced Audio, not yet sent to a receiver"
)
async def test_the_power_on_level_is_last_muted_or_a_level(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    entry = await power_on_entry(hass, "LAS")
    select = entity_id(hass, entry, "select_power_on_volume")
    assert hass.states.get(select).state == "last"
    telnet = FakeTelnet.instances[-1]
    await _push(hass, "ZMON", "MV455", "SSVCTZMAPON 36")
    assert hass.states.get(select).state == "level"
    await _push(hass, "SSVCTZMAPON MUT")
    assert hass.states.get(select).state == "mute"
    telnet.sent.clear()
    for option in ("last", "mute"):
        await hass.services.async_call(
            "select", "select_option", {"entity_id": select, "option": option}, blocking=True
        )
    # A level: the main zone's volume now (-34.5 dB).
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "level"}, blocking=True
    )
    assert telnet.sent == ["SSVCTZMAPON LAS", "SSVCTZMAPON MUT", "SSVCTZMAPON 455"]
    # A level the receiver has already stays.
    await _push(hass, "SSVCTZMAPON 36")
    telnet.sent.clear()
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "level"}, blocking=True
    )
    assert telnet.sent == []
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_power_on_level_from_the_volume_keeps_the_main_zone_limit(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    entry = await power_on_entry(hass, "LAS")
    hass.config_entries.async_update_entry(entry, options={"main": {volume.OPT_MAX_VOLUME: -40.0}})
    await hass.async_block_till_done()
    select = entity_id(hass, entry, "select_power_on_volume")
    telnet = FakeTelnet.instances[-1]
    # The volume was turned up on the receiver, above the limit (-34.5 dB).
    await _push(hass, "ZMON", "MV455")
    telnet.sent.clear()
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "level"}, blocking=True
    )
    assert telnet.sent == ["SSVCTZMAPON 40"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_power_on_level_is_offered_only_where_answered(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    keys = [item.unique_id for item in er.async_entries_for_config_entry(registry, loaded_entry.entry_id)]
    assert not any(key.endswith("_power_on_volume") for key in keys)
