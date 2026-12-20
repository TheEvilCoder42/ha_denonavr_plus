"""Tests for avr/device.py."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.denonavr_plus.avr import capability_check
from custom_components.denonavr_plus.avr.errors import (
    CommandNotSent,
    SettingNotTaken,
    SourceNotTaken,
)
from custom_components.denonavr_plus.avr.transport import GoformClient, UpnpClient
from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION, DOMAIN

from .common import (
    x2000_answering,
)
from .fakes import FakeTelnet, audio_config_answer


async def test_a_raw_command_to_an_unreachable_receiver_raises(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    # The media player is unavailable then, so the action never gets here;
    # the device still refuses rather than dropping the command silently.
    telnet = FakeTelnet.instances[-1]
    telnet.connected = False
    telnet.set_available(False)
    send = AsyncMock(return_value=True)
    with (
        patch.object(GoformClient, "async_get_status", AsyncMock(return_value=None)),
        patch.object(GoformClient, "async_send_command", send),
    ):
        freezer.tick(timedelta(seconds=11))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        with pytest.raises(CommandNotSent) as err:
            await loaded_entry.runtime_data.device.async_send_command("PSDYNEQ ON")
    assert err.value.reason == "unreachable"
    send.assert_not_awaited()


async def test_an_own_query_is_dropped_quietly_without_telnet(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Queries are the integration's own; only a command asked for raises."""
    telnet = FakeTelnet.instances[-1]
    telnet.connected = False
    telnet.set_available(False)
    device = loaded_entry.runtime_data.device
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=None)):
        freezer.tick(timedelta(seconds=11))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        await device._send("MV?")
        with pytest.raises(CommandNotSent):
            await device._send("MVUP")


async def test_the_capability_check_asks_every_query(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    telnet = FakeTelnet.instances[-1]
    device = loaded_entry.runtime_data.device
    answers = {"PW?": ["PWON"], "MV?": ["MV50", "MVMAX 80"], "PSFOO ?": ["?"]}

    async def answer(command: str) -> None:
        telnet.sent.append(command)
        if command in answers:
            hass.loop.call_soon(telnet.push, *answers[command])

    progress: list[float] = []
    queries = (("PW?", "Power"), ("MV?", "Volume"), ("PSFOO ?", "Test"), ("SSINF ?", "Test"))
    with (
        patch.object(telnet, "async_send", answer),
        patch.object(capability_check, "QUERIES", queries),
        patch("custom_components.denonavr_plus.avr.device.CHECK_REPLY_FIRST", 0.02),
        patch("custom_components.denonavr_plus.avr.device.REPLY_COLLECT_QUIET", 0.02),
    ):
        groups: list[str] = []
        result = await device.async_check_capabilities(progress.append, groups.append)
    # Each part is named once, as it starts.
    assert groups == ["Power", "Volume", "Test"]
    assert {command: item["result"] for command, item in result["queries"].items()} == {
        "PW?": "answered",
        "MV?": "answered",
        "PSFOO ?": "rejected",
        "SSINF ?": "no reply",
    }
    assert result["queries"]["MV?"]["lines"] == ["MV50", "MVMAX 80"]
    assert result["model"] == device.discovery.device.model_name
    assert result["generation"] == "2016"
    assert progress == [0.25, 0.5, 0.75, 1.0]


async def test_the_capability_check_needs_telnet(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    telnet = FakeTelnet.instances[-1]
    telnet.connected = False
    with pytest.raises(CommandNotSent):
        await loaded_entry.runtime_data.device.async_check_capabilities()


async def test_settings_are_encoded_for_their_kind(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()

    await device.async_set_control("lfe", -5)
    await device.async_set_control("auro_matic_strength", 7)
    await device.async_set_control("zone2_sleep_timer", 0)
    await device.async_set_control("zone2_sleep_timer", 30)
    await device.async_set_control("does_not_exist", 1)
    await device.async_select_sound_mode_group("PUR")
    await device.async_volume_step("zone2", up=True)

    # LFE as the documents give it: -5 dB is 05 (an AVR-X2600H ignored -1).
    assert telnet.sent[:5] == ["PSLFE 05", "PSAUROST 07", "Z2SLPOFF", "Z2SLP030", "MSPURE DIRECT"]


_X2600H_DOLBY_LIST = (
    "OPSML 010Stereo",
    "OPSML 020Dolby Audio - Dolby Digital",
    "OPSML 030Dolby Audio - DD + DSur",
    "OPSML 040Dolby Audio - DD + Neural:X",
    "OPSML 051Multi Ch Stereo",
    "OPSML 060Mono Movie",
    "OPSML 070Virtual",
    "OPSML END",
)


def _requests(device: Any) -> list[str]:
    """The sound mode requests of the diagnostics, without their times."""
    return [re.sub(r" \(\d+ ms\)$", "", entry["request"] or "") for entry in device.sound_mode_http]


def _ms(telnet: FakeTelnet) -> list[str]:
    return [line for line in telnet.sent if line.startswith("MS")]


async def _no_http(_self: Any, _path: str, _body: str, _agent: str | None = None) -> None:
    return None


@pytest.mark.assumed(
    "MSRIGHT went one entry on (Dolby Audio - DD to DD + DSur) and MSDOLBY "
    "DIGITAL from Multi Ch Stereo to the first Dolby mode on an AVR-X2600H; "
    "that the list's order is the knob's beyond that is not tried"
)
async def test_a_combined_sound_mode_is_reached_by_steps(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVR-X2600H diagnostics of 2026-12-05: the Dolby modes jumped back.

    The receiver ignored MSDOLBY AUDIO-DD+DSUR, MSDOLBY D+DS and MSDOLBY
    AUDIO-DSUR; it went on one mode with MSRIGHT. From outside the Dolby
    modes MSDOLBY DIGITAL went to the first of them; inside, it went on to
    the next, so it is a way in only from outside.
    """
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.echo = True
    telnet.sent.clear()
    with patch.object(GoformClient, "async_post", _no_http):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
        assert _ms(telnet) == ["MSDOLBY DIGITAL", "MSRIGHT"]
        # From a mode before it, the steps start where the receiver is.
        telnet.push("OPSML 021Dolby Audio - Dolby Digital")
        telnet.sent.clear()
        await device.async_select_sound_mode("Dolby Audio - DD + Neural:X")
        assert _ms(telnet) == ["MSRIGHT", "MSRIGHT"]
        # Modes with a command of their own go out as it.
        telnet.sent.clear()
        await device.async_select_sound_mode("Multi Ch Stereo")
        assert _ms(telnet) == ["MSMCH STEREO"]


@pytest.mark.assumed(
    "SetSoundModeList with the list number is the request of Denon's app as "
    "the denonavr library recorded it (doc/XML_data_dump.txt); an AVR-X2600H "
    "took it in the app's order (MSNEURAL:X, OPSML 041, diagnostics of "
    "2026-12-06); that it refuses a mode with an empty rx is not tried"
)
async def test_a_combined_sound_mode_is_picked_by_its_number_first(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVR-X2600H diagnostics of 2026-12-05 with 2.0.2: the pick took, but no
    MS line came, so the steps went on from it and ended at Multi Ch Stereo.
    Whether the pick took is read from the list, asked again. With 2.0.4 the
    receiver answered GetSoundModeList with an empty rx; the app asks the
    groups and sets the group first (claude/apk-analysis.md section 13)."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push("SSSMG MUS", *_X2600H_DOLBY_LIST)
    posted: list[str] = []
    chosen: dict[str, str] = {}

    async def post(_self: Any, path: str, body: str, _agent: str | None = None) -> str:
        posted.append(body)
        if "<name>GetSoundMode</name>" in body:
            return '<rx><cmd><list><param name="music" control="1">1</param></list></cmd></rx>'
        if "GetSoundModeList" in body:
            # The receiver's own list; its positions count, as in the app,
            # even where they differ from the OPSML numbers (3 there).
            return (
                "<rx><cmd><list><list>"
                + "".join(
                    f"<value><dispname>{name}</dispname><selected>0</selected></value>"
                    for name in ("Stereo", "Dolby Audio - DD + DSur")
                )
                + "</list></list></cmd></rx>"
            )
        chosen["list"] = "030"
        return "<rx></rx>"

    send = telnet.async_send

    async def answer(command: str) -> None:
        await send(command)
        if command == "OPSML ?" and chosen:
            telnet.push(*[line.replace("051", "050").replace("030", "031") for line in _X2600H_DOLBY_LIST])

    telnet.async_send = answer  # type: ignore[method-assign]
    telnet.sent.clear()
    with (
        patch.object(GoformClient, "async_post", post),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    # ACT first (the HEOS app's way); it answers nothing here.
    requests = ["ACT GetAudioConfig", "GetSoundMode", "SetSoundMode", "GetSoundModeList", "SetSoundModeList"]
    assert _requests(device) == requests
    assert '<param name="genre">2</param>' in posted[1]
    assert '<param name="listno">2</param>' in posted[3]
    assert _ms(telnet) == []
    # Not taken: the steps go there instead.
    chosen.clear()
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.echo = True
    with (
        patch.object(GoformClient, "async_post", post),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        posted.clear()
        chosen.clear()

        async def refused(_self: Any, path: str, body: str, _agent: str | None = None) -> str:
            posted.append(body)
            return "<rx></rx>"

        with patch.object(GoformClient, "async_post", refused):
            await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    assert posted and _ms(telnet) == ["MSDOLBY DIGITAL", "MSRIGHT"]


def _act(available: str, *, disabled: bool = False, answers: list[str] | None = None) -> Any:
    """An ACT service with the X2600H's list; SetAudioConfig is answered 200."""

    def config() -> str:
        lock = "<soundModeDisable/>" if disabled else ""
        return audio_config_answer(
            f"<AudioConfig><soundMode>MULTI_CH_STEREO</soundMode>{lock}"
            f"<availableSoundModes>{available}</availableSoundModes></AudioConfig>"
        )

    async def call(_self: Any, action: str, body: str, _wait: float = 0) -> tuple[int, str]:
        if answers is not None:
            answers.append(body)
        if action == "GetAudioConfig":
            return 200, config()
        return 200, "<ok/>"

    return call


@pytest.mark.assumed(
    "SetAudioConfig with DOLBY_AUDIO_DD_DSUR is how Denon's HEOS app sets the mode "
    "(claude/apk-analysis.md section 14); an AVR-X2600H took DOLBY_AUDIO_DD and "
    "DOLBY_AUDIO_SURROUND (diagnostics of 2026-12-06), DOLBY_AUDIO_DD_DSUR with a "
    "Dolby 5.1 signal is not tried"
)
async def test_a_combined_sound_mode_is_set_over_act_first(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """As the HEOS app: no telnet step and no AppCommand0300 request."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    send = telnet.async_send
    calls: list[str] = []

    async def answer(command: str) -> None:
        await send(command)
        if command == "OPSML ?" and any("SetAudioConfig" in body for body in calls):
            telnet.push(*[line.replace("051", "050").replace("030", "031") for line in _X2600H_DOLBY_LIST])

    telnet.async_send = answer  # type: ignore[method-assign]
    telnet.sent.clear()
    posted = AsyncMock(return_value=None)
    with (
        patch.object(UpnpClient, "async_act", _act("STEREO,DOLBY_AUDIO_DD_DSUR_FY23,DOLBY_AUDIO_DD_DSUR", answers=calls)),
        patch.object(GoformClient, "async_post", posted),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    assert _ms(telnet) == []
    posted.assert_not_called()
    # The first ID of the profile that the receiver lists.
    assert "DOLBY_AUDIO_DD_DSUR&lt;" in calls[-1]
    assert _requests(device) == [
        "ACT GetAudioConfig",
        "ACT SCPD SetAudioConfig in",
        "ACT SetAudioConfig DOLBY_AUDIO_DD_DSUR [SDK]",
    ]


async def test_act_takes_the_id_the_receiver_lists(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Only the FY23 variant listed: that one is sent."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.echo = True
    calls: list[str] = []
    with (
        patch.object(UpnpClient, "async_act", _act("DOLBY_AUDIO_DD_DSUR_FY23", answers=calls)),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    assert "DOLBY_AUDIO_DD_DSUR_FY23" in calls[1]


async def test_dts_neural_x_is_set_over_act_with_the_id_the_receiver_lists(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVR-X2600H diagnostics of 2026-12-06: without an ID, DTS Neural:X went
    the app's way, about 1.5 s of requests more than over ACT. With 2.0.10 it
    took NEURAL_X (MSNEURAL:X, OPSML 041). The list is read once, to see the
    mode chosen; two more reads cost about 1.1 s of lines per switch."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DSUR_LIST)
    send = telnet.async_send
    calls: list[str] = []

    async def answer(command: str) -> None:
        await send(command)
        if command == "OPSML ?" and any("SetAudioConfig" in body for body in calls):
            telnet.push(*[line.replace("051", "050").replace("030", "031") for line in _X2600H_DSUR_LIST])

    telnet.async_send = answer  # type: ignore[method-assign]
    telnet.sent.clear()
    posted = AsyncMock(return_value=None)
    with (
        patch.object(UpnpClient, "async_act", _act("STEREO,DOLBY_AUDIO_SURROUND,NEURAL_X,VIRTUAL_X", answers=calls)),
        patch.object(GoformClient, "async_post", posted),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
    ):
        await device.async_select_sound_mode("DTS Neural:X")
    assert _ms(telnet) == []
    posted.assert_not_called()
    assert "&gt;NEURAL_X&lt;" in calls[-1]
    assert telnet.sent.count("OPSML ?") == 1


@pytest.mark.parametrize(
    ("available", "disabled"),
    [("STEREO,DOLBY_AUDIO_DD", False), ("DOLBY_AUDIO_DD_DSUR", True)],
)
async def test_act_is_not_set_where_the_receiver_does_not_offer_it(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, available: str, disabled: bool
) -> None:
    """A mode it does not list, or a locked control: on to the other ways."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.echo = True
    calls: list[str] = []
    telnet.sent.clear()
    with (
        patch.object(UpnpClient, "async_act", _act(available, disabled=disabled, answers=calls)),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    assert len(calls) == 1
    assert _ms(telnet) == ["MSDOLBY DIGITAL", "MSRIGHT"]


async def test_ways_that_answer_nothing_are_not_asked_again(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVR-X2600H diagnostics of 2026-12-05 with 2.0.5: AppCommand0300 answered
    every sound mode request with an empty rx, four requests, a second of waiting
    and a list read for each choice before the steps."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.echo = True
    acted = AsyncMock(return_value=(500, "<fault/>"))
    posted = AsyncMock(return_value='<?xml version="1.0" encoding="utf-8" ?><rx></rx>')
    with (
        patch.object(UpnpClient, "async_act", acted),
        patch.object(GoformClient, "async_post", posted),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
        await device.async_select_sound_mode("Dolby Audio - DD + Neural:X")
    assert acted.await_count == 1
    # Compact, then twice as Denon's AVR Remote writes it; then not again.
    assert posted.await_count == 3
    assert _requests(device) == [
        "ACT GetAudioConfig",
        "GetSoundMode",
        "GetSoundMode [app format]",
        "GetSoundMode [app format, app agent]",
    ]
    assert device.sound_mode_http[0]["answer"] == "HTTP 500: no soundMode <fault/>"


_X2600H_DSUR_LIST = (
    "OPSML 010Stereo",
    "OPSML 020Dolby Audio - Dolby Surround",
    "OPSML 030DTS Neural:X",
    "OPSML 040DTS Virtual:X",
    "OPSML 051Multi Ch Stereo",
    "OPSML 060Mono Movie",
    "OPSML 070Virtual",
    "OPSML END",
)


@pytest.mark.assumed(
    "that MSLEFT goes back one mode of the receiver's list is Denon's 2017 and "
    "2020 documents ('same as left turn operation of front knob'); not tried "
    "on a receiver"
)
async def test_a_mode_without_a_documented_command_is_not_sent_as_its_name(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """MSNEURAL:X and MSDTS VIRTUAL:X are reports in every document 2013-2022.

    An AVR-X2600H with a Dolby 2.0 signal answered neither (diagnostics of
    2026-12-06); the mode is reached the shortest way through the list.
    """
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DSUR_LIST)
    telnet.echo = True
    telnet.sent.clear()
    with patch.object(GoformClient, "async_post", _no_http):
        await device.async_select_sound_mode("DTS Virtual:X")
        assert _ms(telnet) == ["MSLEFT"]
        telnet.push("OPSML 011Stereo", "OPSML 020Dolby Audio - Dolby Surround", "OPSML 030DTS Neural:X", "OPSML END")
        telnet.sent.clear()
        await device.async_select_sound_mode("DTS Neural:X")
    assert _ms(telnet) == ["MSRIGHT", "MSRIGHT"]


async def test_a_mode_whose_command_is_not_answered_is_stepped_to(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A documented command can go unanswered for a signal; the list decides."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DSUR_LIST)
    send = telnet.async_send

    async def answer(command: str) -> None:
        await send(command)
        if command in ("MSSTEREO", "MSRIGHT"):
            telnet.push(command)

    telnet.async_send = answer  # type: ignore[method-assign]
    telnet.sent.clear()
    with patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05):
        await device.async_select_sound_mode("Virtual")
        assert _ms(telnet) == ["MSVIRTUAL", "MSRIGHT", "MSRIGHT"]
        # Answered, or already chosen: no steps.
        telnet.sent.clear()
        await device.async_select_sound_mode("Stereo")
        telnet.push("OPSML 011Stereo", "OPSML 020Dolby Audio - Dolby Surround", "OPSML 030DTS Neural:X", "OPSML END")
        await device.async_select_sound_mode("Stereo")
    assert _ms(telnet) == ["MSSTEREO", "MSSTEREO"]


@pytest.mark.assumed(
    "MSLEFT as the documents give it (2017, 2020), not tried on a receiver; "
    "MSDOLBY DIGITAL went on to the next Dolby mode from DD + DSur on an "
    "AVR-X2600H (diagnostics of 2026-12-05)"
)
async def test_a_mode_before_the_current_one_is_reached_backwards(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Inside the Dolby modes MSDOLBY DIGITAL cycles, so it is no way back."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(
        "OPSML 010Stereo",
        "OPSML 020Dolby Audio - Dolby Digital",
        "OPSML 031Dolby Audio - DD + DSur",
        "OPSML 040Dolby Audio - DD + Neural:X",
        "OPSML 050Multi Ch Stereo",
        "OPSML END",
    )
    telnet.echo = True
    telnet.sent.clear()
    with patch.object(GoformClient, "async_post", _no_http):
        await device.async_select_sound_mode("Dolby Audio - Dolby Digital")
        assert _ms(telnet) == ["MSLEFT"]
        # Far inside the Dolby modes the way starts at Stereo, not at MSDOLBY DIGITAL.
        telnet.push(
            "OPSML 010Stereo",
            "OPSML 020Dolby Audio - Dolby Digital",
            "OPSML 030Dolby Audio - DD + DSur",
            "OPSML 040Dolby Audio - Dolby Digital Plus",
            "OPSML 050Dolby Audio - DD+ + Neural:X",
            "OPSML 061Dolby Audio - DD+ + DSur",
            "OPSML END",
        )
        telnet.sent.clear()
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    assert _ms(telnet) == ["MSSTEREO", "MSRIGHT", "MSRIGHT"]


@pytest.mark.assumed(
    "that an AVR-X2600H switches on SetAudioConfig without answering it is not "
    "tried; it gave no answer within 8 s (diagnostics of 2026-12-06)"
)
async def test_act_counts_when_the_list_shows_the_mode_before_the_answer(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The pick does not wait the whole answer time; the answer is kept when it comes."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DSUR_LIST)
    send = telnet.async_send
    late = asyncio.Event()
    config = audio_config_answer(
        "<AudioConfig><soundMode>MULTI_CH_STEREO</soundMode>"
        "<availableSoundModes>STEREO,DOLBY_AUDIO_SURROUND</availableSoundModes></AudioConfig>"
    )

    async def act_call(_self: Any, action: str, body: str, _wait: float = 0) -> tuple[int | None, str]:
        if action == "GetAudioConfig":
            return 200, config
        await late.wait()
        return 200, "<late/>"

    async def answer(command: str) -> None:
        await send(command)
        if command == "OPSML ?":
            telnet.push(*[line.replace("051", "050").replace("020", "021") for line in _X2600H_DSUR_LIST])

    telnet.async_send = answer  # type: ignore[method-assign]
    telnet.sent.clear()
    with (
        patch.object(UpnpClient, "async_act", act_call),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        async with asyncio.timeout(5):
            await device.async_select_sound_mode("Dolby Audio - Dolby Surround")
        assert _ms(telnet) == []
        late.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    assert _requests(device)[-1] == "ACT SetAudioConfig DOLBY_AUDIO_SURROUND [SDK]"
    assert device.sound_mode_http[-1]["answer"] == "HTTP 200: <late/>"


@pytest.mark.assumed(
    "the whole configuration with only the mode changed is how the hellOS app "
    "sets the mode on the original Denon HEOS AVR; an AVR-X2600H took the SDK's "
    "form (diagnostics of 2026-12-06), the whole configuration is not tried"
)
async def test_act_sends_the_whole_config_when_the_mode_alone_does_not_take(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DSUR_LIST)
    send = telnet.async_send
    sets: list[str] = []
    config = audio_config_answer(
        "<AudioConfig><soundMode>MULTI_CH_STEREO</soundMode><highpass>80</highpass>"
        "<availableSoundModes>STEREO,DOLBY_AUDIO_SURROUND</availableSoundModes></AudioConfig>"
    )

    async def act_call(_self: Any, action: str, body: str, _wait: float = 0) -> tuple[int | None, str]:
        if action == "GetAudioConfig":
            return 200, config
        sets.append(body)
        return 200, "<ok/>"

    async def answer(command: str) -> None:
        await send(command)
        # Only the whole configuration takes.
        if command == "OPSML ?" and any("highpass" in body for body in sets):
            telnet.push(*[line.replace("051", "050").replace("020", "021") for line in _X2600H_DSUR_LIST])

    telnet.async_send = answer  # type: ignore[method-assign]
    with (
        patch.object(UpnpClient, "async_act", act_call),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        telnet.sent.clear()
        await device.async_select_sound_mode("Dolby Audio - Dolby Surround")
        assert _ms(telnet) == []
        assert "&lt;highpass&gt;80" in sets[1] and "DOLBY_AUDIO_SURROUND" in sets[1]
        assert "highpass" not in sets[0]
        # The form that worked goes first next time.
        sets.clear()
        await device.async_select_sound_mode("Dolby Audio - Dolby Surround")
    assert "highpass" in sets[0]


async def test_act_without_an_answer_to_the_set_is_not_tried_again(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVR-X2600H diagnostics of 2026-12-06: GetAudioConfig answered,
    SetAudioConfig did not; each try would wait for the whole timeout."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DSUR_LIST)
    telnet.echo = True
    calls: list[str] = []
    config = audio_config_answer(
        "<AudioConfig><soundMode>MULTI_CH_STEREO</soundMode>"
        "<availableSoundModes>STEREO,DOLBY_AUDIO_SURROUND</availableSoundModes></AudioConfig>"
    )

    async def act_call(_self: Any, action: str, body: str, _wait: float = 0) -> tuple[int | None, str]:
        calls.append(action)
        return (200, config) if action == "GetAudioConfig" else (None, "TimeoutError")

    with (
        patch.object(UpnpClient, "async_act", act_call),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        await device.async_select_sound_mode("Dolby Audio - Dolby Surround")
        await device.async_select_sound_mode("Dolby Audio - Dolby Surround")
    assert calls == ["GetAudioConfig", "SetAudioConfig"]
    assert device.sound_mode_http[1]["answer"] == "not read"
    assert device.sound_mode_http[2]["answer"] == "HTTP None: TimeoutError"


@pytest.mark.assumed(
    "an AVR-X2600H answered the compact request with an empty rx and the app's "
    "layout in full (diagnostics of 2026-12-06), so the layout makes the "
    "difference; that agent or port would where the layout does not is not tried"
)
async def test_a_request_written_as_the_app_writes_it_is_kept(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    device.discovery.device.web_api_port = "80"
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.echo = True
    calls: list[tuple[str, str, str | None]] = []

    async def post(client: Any, path: str, body: str, agent: str | None = None) -> str:
        calls.append((client._base, body, agent))
        if client._base.endswith(":80"):
            return '<rx><cmd><list><param name="music" control="1">1</param></list></cmd></rx>'
        return "<rx></rx>"

    with (
        patch.object(GoformClient, "async_post", post),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    labels = _requests(device)[1:5]
    assert labels == [
        "GetSoundMode",
        "GetSoundMode [app format]",
        "GetSoundMode [app format, app agent]",
        "GetSoundMode [app format, app agent, port 80]",
    ]
    # The app's layout: header, line break, one space per level.
    assert calls[1][1].startswith('<?xml version="1.0" encoding="utf-8"?>\n<tx>\n <cmd id="3">\n  <name>GetSoundMode</name>')
    assert '   <param name="movie"></param>\n' in calls[1][1]
    assert calls[1][2] is None and calls[2][2] == "CyberGarage-HTTP/1.1 DLNADOC/1.50"
    # The way that answered is kept for the rest of the pick.
    assert all(base.endswith(":80") for base, _, _ in calls[3:])
    assert _requests(device)[5] == "GetSoundModeList [app format, app agent, port 80]"


async def test_the_list_read_after_a_pick_ends_at_its_end_line(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVR-X2600H diagnostics of 2026-12-05 with 2.0.4: after a mode change the
    receiver streamed OPSMLALL lines for seconds; the read of OPSML ? counted
    them (same five letters) and each pick waited up to 8 s for quiet."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    send = telnet.async_send
    streams: list[asyncio.Task[None]] = []

    async def stream() -> None:
        for number in range(30):
            await asyncio.sleep(0.1)
            telnet.push(f"OPSMLALL MUS{number:02d}0Stereo")

    async def answer(command: str) -> None:
        await send(command)
        if command == "OPSML ?":
            telnet.push(*_X2600H_DOLBY_LIST)
            streams.append(asyncio.ensure_future(stream()))

    async def ok(_self: Any, path: str, body: str, _agent: str | None = None) -> str:
        return "<rx>OK</rx>"

    telnet.async_send = answer  # type: ignore[method-assign]
    loop = asyncio.get_running_loop()
    with (
        patch.object(GoformClient, "async_post", ok),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
    ):
        started = loop.time()
        assert not await device._pick_sound_mode("Dolby Audio - DD + DSur")
        took = loop.time() - started
    for task in streams:
        task.cancel()
    assert took < 1.5


async def test_a_refused_pick_steps_at_once(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """An NG answer is no reason to wait and ask the list (section 13)."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.echo = True

    async def refused(_self: Any, path: str, body: str, _agent: str | None = None) -> str:
        return "<rx>NG</rx>"

    telnet.sent.clear()
    with (
        patch.object(GoformClient, "async_post", refused),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 30),
    ):
        async with asyncio.timeout(10):
            await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    assert "OPSML ?" not in telnet.sent[: telnet.sent.index("MSDOLBY DIGITAL")]
    assert _ms(telnet) == ["MSDOLBY DIGITAL", "MSRIGHT"]


@pytest.mark.assumed(
    "the order group, list, number is Denon's app's (claude/apk-analysis.md "
    "section 13); that MSMUSIC answers as SetSoundMode genre=2 does and the "
    "list follows at once is not tried on an AVR-X2600H (tests T4, T5 there)"
)
async def test_a_mode_of_another_group_is_picked_in_its_group(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The app sets the group, reads its list, then picks the number."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(
        "OPSMLALL MOV010Stereo",
        "OPSMLALL MOV021Multi Ch Stereo",
        "OPSMLALL MUS030Stereo",
        "OPSMLALL MUS040Dolby Audio - DD + DSur",
        "OPSMLALL END",
        "OPSML 010Stereo",
        "OPSML 021Multi Ch Stereo",
        "OPSML END",
    )
    posted: list[str] = []

    async def post(_self: Any, path: str, body: str, _agent: str | None = None) -> str:
        posted.append(body)
        return "<rx>OK</rx>"

    send = telnet.async_send

    async def answer(command: str) -> None:
        await send(command)
        if command == "MSMUSIC":
            telnet.push("MSMCH STEREO")
        elif command == "OPSML ?":
            chosen = "1" if posted else "0"
            telnet.push("OPSML 011Stereo", f"OPSML 02{chosen}Dolby Audio - DD + DSur", "OPSML END")

    telnet.async_send = answer  # type: ignore[method-assign]
    telnet.sent.clear()
    with (
        patch.object(GoformClient, "async_post", post),
        patch(f"{type(device).__module__}.SOUND_MODE_SETTLE", 0),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + DSur")
    assert _ms(telnet) == ["MSMUSIC"]
    # No list over HTTP: the number from OPSML.
    assert '<param name="listno">2</param>' in posted[-1]


async def test_steps_stop_where_the_receiver_stops(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A step without a report is not followed by the next one."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push(*_X2600H_DOLBY_LIST)
    telnet.sent.clear()
    with (
        patch.object(GoformClient, "async_post", _no_http),
        patch(f"{type(device).__module__}.SOUND_MODE_REPLY", 0.05),
    ):
        await device.async_select_sound_mode("Dolby Audio - DD + Neural:X")
    assert _ms(telnet) == ["MSLEFT"]


async def test_receiver_facts_for_the_ui(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    assert device.host == "192.0.2.10"
    assert device.volume_display == "Relative"
    assert device.setup_url == "https://192.0.2.10:10443/"


async def test_channel_trims_and_distances_are_sent_in_wire_units(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()

    await device.async_set_channel_trim("FL", -1.5)
    await device.async_set_channel_distance("FL", 3.45)

    assert telnet.sent[:2] == ["CVFL 485", "SSSDEFL 0345"]


async def test_a_source_zone_2_does_not_take(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """An AVR-X2600H gave no reply to Z2AUX2 and kept its source."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push("Z2ON", "Z2NET")
    with (
        patch("custom_components.denonavr_plus.avr.device.ZONE_SOURCE_WAIT", 0.05),
        pytest.raises(SourceNotTaken),
    ):
        await device.async_choose_source("zone2", "DVD")
    assert device.refused_sources("zone2") == {"DVD"}

    # Taken: the receiver echoes it, and a later success clears the mark.
    async def echo(command: str) -> None:
        telnet.sent.append(command)
        telnet.push(command)

    with patch.object(telnet, "async_send", echo):
        await device.async_choose_source("zone2", "DVD")
    assert device.refused_sources("zone2") == frozenset()
    assert device.zone_source("zone2") == "DVD"


async def test_the_network_input_listed_as_network_is_sent_as_net(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The Deviceinfo list names it NETWORK; the protocol has SINET only.

    Zone 2 confirms by echoing Z2NET: with Z2NETWORK sent, the echo never
    matched and the input was taken out of zone 2's list as refused.
    """
    device = loaded_entry.runtime_data.device
    assert device.network_source == "NET"
    telnet = FakeTelnet.instances[-1]
    telnet.push("Z2ON", "Z2CD")
    telnet.sent.clear()
    await device.async_select_source("main", "NETWORK")
    assert telnet.sent == ["SINET"]

    async def echo(command: str) -> None:
        telnet.sent.append(command)
        telnet.push(command)

    with patch.object(telnet, "async_send", echo):
        await device.async_choose_source("zone2", "NETWORK")
    assert telnet.sent[-1] == "Z2NET"
    assert device.refused_sources("zone2") == frozenset()

    # Refused, it is remembered and reported by the listed code.
    telnet.push("Z2CD")
    with (
        patch("custom_components.denonavr_plus.avr.device.ZONE_SOURCE_WAIT", 0.05),
        pytest.raises(SourceNotTaken) as refused,
    ):
        await device.async_choose_source("zone2", "NETWORK")
    assert refused.value.source == "NETWORK"
    assert device.refused_sources("zone2") == {"NETWORK"}


@pytest.mark.assumed(
    "the AVC-X3900H answers both ways (LaserGuruGuy's recording); an AVR-X2700H "
    "answered SSVCTZMALIM 60 and took SSVCTZMALIM 70 and 60 in its command test "
    "(tests/fixtures/command_test). OPALSSET ON and OFF round-tripped on an "
    "AVR-X1700H (TheEvilCoder42/denonavr), not yet on a receiver of ours"
)
async def test_a_newer_receiver_is_written_in_its_own_spelling(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVC-X3900H (recorded): a two-digit volume limit and OPALSSET for auto lip sync."""
    telnet = FakeTelnet.instances[-1]
    device = loaded_entry.runtime_data.device
    telnet.push("SSVCTZMALIM 70", "OPALSSET ON")
    await asyncio.sleep(0.05)
    telnet.sent.clear()
    await device.async_set_control("volume_limit", "060")
    await device.async_set_control("auto_lip_sync", False)
    assert telnet.sent == ["SSVCTZMALIM 60", "OPALSSET OFF"]


@pytest.mark.assumed(
    "the AVC-X4700H kept OFF on SSVCTZMALIM 060 (tests/fixtures/command_test); "
    "that it takes SSVCTZMALIM 60 is assumed from the AVC-X3700H, which took "
    "SSVCTZMALIM 70 (pixelpusher15/denon-connect), and the AVR-X2700H, which "
    "reports two digits. A command test on an AVC-X4700H would settle it"
)
async def test_a_volume_limit_is_tried_in_two_digits_when_three_are_ignored(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A receiver reporting OFF shows no digit count: three, then two."""
    telnet = FakeTelnet.instances[-1]
    device = loaded_entry.runtime_data.device
    telnet.push("SSVCTZMALIM OFF")
    await asyncio.sleep(0.05)
    sent = telnet.async_send

    async def two_digits_only(command: str) -> None:
        await sent(command)
        if command == "SSVCTZMALIM 60":
            telnet.push("SSVCTZMALIM 60")

    telnet.sent.clear()
    with (
        patch.object(telnet, "async_send", two_digits_only),
        patch("custom_components.denonavr_plus.avr.device.CONFIRM_WAIT", 0.05),
    ):
        await device.async_set_control("volume_limit", "060")
        assert device.state.values["volume_limit"] == "060"
        # From now on in the receiver's spelling, straight away.
        await device.async_set_control("volume_limit", "070")
    assert telnet.sent == ["SSVCTZMALIM 060", "SSVCTZMALIM 60", "SSVCTZMALIM 70"]


async def test_a_volume_limit_taken_in_three_digits_is_sent_once(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """AVR-X2600H and AVR-X4000 (command tests): 060 taken and reported as 060."""
    telnet = FakeTelnet.instances[-1]
    device = loaded_entry.runtime_data.device
    telnet.push("SSVCTZMALIM OFF")
    await asyncio.sleep(0.05)
    sent = telnet.async_send

    async def three_digits(command: str) -> None:
        await sent(command)
        if command == "SSVCTZMALIM 060":
            telnet.push("SSVCTZMALIM 060")

    telnet.sent.clear()
    with (
        patch.object(telnet, "async_send", three_digits),
        patch("custom_components.denonavr_plus.avr.device.CONFIRM_WAIT", 0.05),
    ):
        await device.async_set_control("volume_limit", "060")
    assert telnet.sent == ["SSVCTZMALIM 060"]
    assert device.state.values["volume_limit"] == "060"


async def test_a_marantz_recalls_and_stores_smart_select(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """SR6012 (BrandCode 1): MSSMART<n> and Z2SMART<n>, as Marantz's 2019 document gives them."""
    from homeassistant.const import CONF_PORT

    from .conftest import deviceinfo

    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", x2000_answering),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("SR6012-Deviceinfo-8080.xml")),
        ),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.13", CONF_PORT: 8080},
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    device = entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await device.async_select_quick_select(2)
    await device.async_select_quick_select(3, "zone2")
    await device.async_save_quick_select(4)
    assert "MSSMART2" in telnet.sent
    assert "Z2SMART3" in telnet.sent
    assert "MSSMART4 MEMORY" in telnet.sent
    assert not any(line.startswith(("MSQUICK", "Z2QUICK")) for line in telnet.sent)


async def test_a_setting_the_receiver_keeps_is_reported_with_its_reason(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The echo confirms a setting; without one, its query answers the old value."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push("ZMON", "PSSWR ON", "PSDYNEQ ON")
    with patch("custom_components.denonavr_plus.avr.device.CONFIRM_WAIT", 0.05):
        telnet.echo = True
        telnet.sent.clear()
        await device.async_set_control_confirmed("subwoofer_switch", False)
        assert telnet.sent == ["PSSWR OFF"]

        # Outside Direct and Stereo the receiver keeps the subwoofer on.
        telnet.echo = False
        telnet.push("PSSWR ON")
        telnet.sent.clear()
        with pytest.raises(SettingNotTaken) as err:
            await device.async_set_control_confirmed("subwoofer_switch", False)
        assert (err.value.control_id, err.value.reason) == ("subwoofer_switch", "two_channel")
        assert telnet.sent == ["PSSWR OFF", "PSSWR ?"]

        # In standby any main-zone setting may be kept.
        telnet.push("ZMOFF")
        with pytest.raises(SettingNotTaken) as err:
            await device.async_set_control_confirmed("dynamic_eq", False)
        assert err.value.reason == "standby"

        # Taken anywhere, or the value it already has: only sent.
        telnet.push("ZMON")
        telnet.sent.clear()
        await device.async_set_control_confirmed("dynamic_eq", False)
        await device.async_set_control_confirmed("subwoofer_switch", True)
        await device.async_set_control_confirmed("no_such_control", True)
        assert telnet.sent == ["PSDYNEQ OFF", "PSSWR ON"]


async def test_a_setting_over_http_is_not_confirmed(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """With telnet down nothing comes back to confirm by: sent, not waited for."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push("ZMOFF", "PSSWR ON")
    telnet.connected = False
    with patch.object(type(device), "async_set_control", AsyncMock()) as send:
        await device.async_set_control_confirmed("subwoofer_switch", False)
    send.assert_awaited_once_with("subwoofer_switch", False)




async def test_a_setting_in_standby_can_turn_the_main_zone_on_first(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """With the option, ZMON first; the setting goes out once the zone reports on."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push("ZMOFF", "PSDYNEQ OFF")
    telnet.echo = True
    telnet.sent.clear()
    with (
        patch("custom_components.denonavr_plus.avr.device.MAIN_ZONE_SETTLE", 0),
        patch("custom_components.denonavr_plus.avr.device.CONFIRM_WAIT", 0.05),
    ):
        await device.async_set_control_confirmed("dynamic_eq", True, turn_on=True)
    assert telnet.sent == ["ZMON", "PSDYNEQ ON"]

    # A value the receiver already has turns nothing on.
    telnet.push("ZMOFF")
    telnet.sent.clear()
    await device.async_set_control_confirmed("dynamic_eq", True, turn_on=True)
    assert telnet.sent == ["PSDYNEQ ON"]

    # A zone that never reports on: the setting reports standby as before.
    telnet.echo = False
    telnet.push("ZMOFF")
    with (
        patch("custom_components.denonavr_plus.avr.device.POWER_ON_WAIT", 0.05),
        patch("custom_components.denonavr_plus.avr.device.CONFIRM_WAIT", 0.05),
        pytest.raises(SettingNotTaken) as err,
    ):
        await device.async_set_control_confirmed("dynamic_eq", False, turn_on=True)
    assert err.value.reason == "standby"


@pytest.mark.assumed(
    "the order of the SSAUDSTS digits follows LaserGuruGuy/denon_avr, which settings each "
    "item covers and that the receiver refuses a grayed one are ours; an AVR-X3600H answer "
    "with a grayed item (the graphic EQ with MultEQ on) and the write refused would settle it"
)
async def test_a_setting_its_menu_shows_grayed_is_refused_before_it_is_sent(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    # CenterLevelAdjust settable, SubwooferLevelAdjust grayed, ... Audyssey hidden.
    telnet.push("PWON", "ZMON", "SSAUDSTS 212222200")
    await asyncio.sleep(0.15)
    assert device.menu_status("dialog_level") == "settable"
    assert device.menu_status("subwoofer_level") == "grayed"
    assert device.menu_status("multeq") == "hidden"
    assert device.menu_status("bass") is None
    # GraphicEQ is the tenth item, past the digits sent: unknown.
    assert device.menu_status("graphic_eq") is None
    # The same answer for every entity: settable or not, and why.
    assert device.writability("dialog_level").settable
    grayed = device.writability("subwoofer_level")
    assert grayed.present and not grayed.settable and grayed.reason == "menu_grayed"
    assert device.writability("bass").settable
    telnet.sent.clear()
    with pytest.raises(SettingNotTaken) as err:
        await device.async_set_control_confirmed("subwoofer_level", 3.0)
    assert err.value.reason == "menu_grayed" and telnet.sent == []
    # Hidden counts too; asked for and answered again, it is settable.
    with pytest.raises(SettingNotTaken):
        await device.async_set_control_confirmed("multeq", "AUDYSSEY")
    assert "SSAUDSTS ?" in device._resync_queries() and "SSHOS ?" in device._resync_queries()


async def test_the_stored_hdmi_setup_is_the_own_setting(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    FakeTelnet.instances[-1].push("SSHOSPAS ON")
    await asyncio.sleep(0.15)
    assert device.own_setting("hdmi_pass_through") == "on"
    assert device.own_setting("arc") is None
    assert device.own_setting("bass") is None



async def test_a_receiver_of_2011_gets_4_s_after_power_on(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The documents of 2011 (AVR-1912 to AVR-3312) ask for 4 s, later ones 1 s."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    assert telnet.power_on_settle == 1.0
    # Without Deviceinfo.xml (no interface level): the generation of 2010 to 2012.
    device.discovery.device = replace(device.discovery.device, comm_api_version=None)
    await device.async_stop()
    await device.async_start()
    assert telnet.power_on_settle == 4.0


@pytest.mark.assumed(
    "that the receiver takes a volume above a wandering MVMAX with the limit off "
    "is not confirmed; setting MV above MVMAX on the AVR-X2600H would settle it"
)
async def test_the_volume_limit_not_mvmax_tops_the_main_scale() -> None:
    """MVMAX wanders with Volume Limit off (AVR-X2600H MVMAX 695 at MV16)."""
    import aiohttp

    from custom_components.denonavr_plus.avr import DenonAvrDevice

    async with aiohttp.ClientSession() as session:
        device = DenonAvrDevice(session, "192.0.2.10")
        top = device.volume_absolute_max
        parser_lines = ("MV16", "MVMAX 695")
        for line in parser_lines:
            device._parser.feed(line, device.state)
        # A receiver without the setting: MVMAX as before.
        assert device.volume_effective_max("main") == 69.5
        device._parser.feed("SSVCTZMALIM OFF", device.state)
        assert device.volume_effective_max("main") == top
        device._parser.feed("SSVCTZMALIM 060", device.state)
        assert device.volume_effective_max("main") == 60.0
        device._parser.feed("SSVCTZMALIM 70", device.state)
        assert device.volume_effective_max("main") == 70.0
        # Zone 2 is not limited by the main zone's setting.
        assert device.volume_effective_max("zone2") == top


@pytest.mark.assumed(
    "zone 2 ignoring a half step (Z2395 over telnet, 2+-40.5 over HTTP) is "
    "TheEvilCoder42's measurement on an AVR-X1700H; zone 3 is taken to do the "
    "same. A command test of Z2xx5 on another receiver would settle it"
)
async def test_an_additional_zone_is_sent_whole_db(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The main zone keeps its half step; zone 2 gets two digits, never past its ceiling."""
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()

    await device.async_set_volume_raw("main", 32.5)
    await device.async_set_volume_raw("zone2", 39.5)
    await device.async_set_volume_raw("zone2", 39.4)

    assert telnet.sent[:3] == ["MV325", "Z240", "Z239"]

    # A ceiling on a half step rounds down, never past it.
    telnet.sent.clear()
    with patch.object(device, "volume_effective_max", return_value=60.5):
        await device.async_set_volume_raw("zone2", 70)
    assert telnet.sent[:1] == ["Z260"]
    assert device.zone_volume_step("main") == 0.5
    assert device.zone_volume_step("zone2") == 1.0


async def test_zone2_has_its_own_volume_limit(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Zone 2's limit caps the zone, written zero padded; the main zone keeps its own.

    An AVR-X1700H answers SSVCTZ2S ? with SSVCTZ2SLIM OFF, takes only
    SSVCTZ2SLIM 070 (three digits) and pushes it without a Z2 prefix
    (TheEvilCoder42, issue #23 and his denonavr fork).
    """
    device = loaded_entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    # The whole answer to SSVCTZ2S ?; only the limit is read.
    telnet.push("SSVCTZ2SLEV VAR", "SSVCTZ2SLIM 060", "SSVCTZ2SMLV MUT", "SSVCTZ2SPON LAS")
    await asyncio.sleep(0.05)
    telnet.sent.clear()

    assert device.volume_effective_max("zone2") == 60.0
    await device.async_set_volume_raw("zone2", 75)
    await device.async_set_control("zone2_volume_limit", "070")

    assert telnet.sent[:2] == ["Z260", "SSVCTZ2SLIM 070"]
