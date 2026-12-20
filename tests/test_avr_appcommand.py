"""Tests for avr/appcommand.py: the sound state over AppCommand.xml."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from custom_components.denonavr_plus.avr import appcommand

from .conftest import deviceinfo


#: The answers to STATUS_REQUEST's getters after the zones', empty.
TAIL_COUNT = len(appcommand.STATUS_GETTERS) - 2
TAIL = "<cmd/>" * TAIL_COUNT


def x1700h(name: str, answers: int | None = None) -> str:
    """An AVR-X1700H answer (fixtures/AVR-X1700H), cut to its first answers if given."""
    text = (Path(__file__).parent / "fixtures" / "AVR-X1700H" / name).read_text(encoding="utf-8")
    if answers is None:
        return text
    root = ET.fromstring(text)
    for extra in list(root)[answers:]:
        root.remove(extra)
    return ET.tostring(root, encoding="unicode")


def test_tone_control_as_an_avr_x4100w_answers() -> None:
    text = deviceinfo("AVR-X4100W-AppCommand-update-tonecontrol.xml")
    values = appcommand.parse((appcommand.TONE,), text)
    assert values == {"tone_control": True, "bass": 0.0, "treble": 0.0}


def test_no_tone_values_where_the_receiver_offers_no_tone_control() -> None:
    """An AVC-X3700H answers status 0 and empty values (tone control not available)."""
    text = deviceinfo("AVC-X3700H-AppCommand-update-tonecontrol-8080.xml")
    assert appcommand.parse((appcommand.TONE,), text) == {}


@pytest.mark.parametrize(
    ("recording", "mode"),
    [
        ("AVC-X3700H-AppCommand-update-soundmode-8080.xml", "Stereo"),
        ("AVR-X4300H-AppCommand-update-soundmode-8080.xml", "DTS Neo:X Cinema"),
    ],
)
def test_the_sound_mode_by_its_name(recording: str, mode: str) -> None:
    text = deviceinfo(recording)
    assert appcommand.parse((appcommand.SURROUND,), text) == {"sound_mode_display": mode}


def test_levels_other_than_zero() -> None:
    text = (
        "<rx><cmd><status>1</status><adjust>0</adjust><basslevel>-2dB</basslevel>"
        "<treblelevel>+6dB</treblelevel></cmd></rx>"
    )
    values = appcommand.parse((appcommand.TONE,), text)
    assert values == {"tone_control": False, "bass": -2.0, "treble": 6.0}


@pytest.mark.parametrize(
    "text",
    [None, "", "<broken", "<rx><error>2</error></rx>", "<html><body>Form not defined</body></html>"],
)
def test_no_answer_gives_nothing(text: str | None) -> None:
    assert appcommand.parse(appcommand.STATUS_GETTERS, text) == {}
    assert appcommand.parse(appcommand.SETUP_GETTERS, text) == {}


@pytest.mark.assumed(
    "the GetAudyssey answer (list/param by name) and its numbers follow the denonavr "
    "library (appcommand.py, const.py); a recording from a receiver would settle it"
)
def test_audyssey_settings_as_telnet_tokens() -> None:
    text = (
        '<rx><cmd><list><param name="multeq" control="1">2</param>'
        '<param name="dynamiceq" control="1">1</param>'
        '<param name="dynamicvol" control="1">3</param></list></cmd></rx>'
    )
    assert appcommand.parse((appcommand.AUDYSSEY,), text) == {
        "multeq": "BYP.LR",
        "dynamic_eq": True,
        "dynamic_volume": "HEV",
    }
    unknown = '<rx><cmd><list><param name="multeq">9</param></list></cmd></rx>'
    assert appcommand.parse((appcommand.AUDYSSEY,), unknown) == {}


def test_the_requests_ask_for_what_is_parsed() -> None:
    assert "GetSurroundModeStatus" in appcommand.STATUS_REQUEST
    assert "GetToneControl" in appcommand.STATUS_REQUEST
    for name in ("multeq", "dynamiceq", "dynamicvol"):
        assert f'name="{name}"' in appcommand.SETUP_REQUEST


def test_five_commands_to_a_tx() -> None:
    """Seven or more in one <tx> took an AVR-X1700H's HTTP down for about 45 s."""
    cmds = [f"<cmd>{n}</cmd>" for n in range(11)]
    body = appcommand.request(cmds)
    assert body.count("<tx>") == 3
    assert body.count("<?xml") == 1
    tx = body.split("\n", 1)[1].removeprefix("<tx>").removesuffix("</tx>").split("</tx><tx>")
    assert [part.count("<cmd>") for part in tx] == [5, 5, 1]


def test_answers_are_read_by_their_position() -> None:
    """GetToneControl and GetChLevel both answer a <status>: only the position tells them apart."""
    tone_off_then_on = (
        "<rx><cmd><status>0</status></cmd>"
        "<cmd><status>1</status><adjust>1</adjust><basslevel>+1dB</basslevel></cmd></rx>"
    )
    assert appcommand.parse((appcommand.TONE, appcommand.TONE), tone_off_then_on) == {
        "tone_control": True,
        "bass": 1.0,
    }


@pytest.mark.parametrize(
    "text",
    [
        "<rx><cmd><surround>Stereo</surround></cmd></rx>",
        "<rx><cmd/><cmd/><cmd/></rx>",
        "<rx><cmd/><other/></rx>",
    ],
)
def test_an_answer_without_one_element_per_command_gives_nothing(text: str) -> None:
    """A cut-off answer cannot be matched to the commands it answers."""
    assert appcommand.parse(appcommand.STATUS_GETTERS, text) == {}


def test_an_error_answers_its_command_alone() -> None:
    text = "<rx><error>2</error><cmd><status>0</status></cmd></rx>"
    assert appcommand.answers(text, 2) is not None
    assert appcommand.parse(appcommand.STATUS_GETTERS, text) == {}


@pytest.mark.parametrize(
    ("text", "short"),
    [
        ("<rx><cmd/><error>2</error></rx>", True),
        ("<rx><cmd/><cmd/><cmd/></rx>", False),
        ("<rx></rx>", False),
        ("<rx><cmd/><other/></rx>", False),
        ("not xml", False),
        (None, False),
    ],
)
def test_only_an_answer_with_commands_left_out_is_short(text: str | None, short: bool) -> None:
    """An empty or unreadable answer says nothing about the getters a receiver knows."""
    assert appcommand.answered_short(text, 3) is short


def test_the_fallback_requests_are_the_earlier_ones() -> None:
    """A receiver that answered these before the zones and settings were added keeps them."""
    header = '<?xml version="1.0" encoding="utf-8"?>\n'
    assert appcommand.request([getter.cmd for getter in appcommand.STATUS_FALLBACK]) == (
        f'{header}<tx><cmd id="1">GetSurroundModeStatus</cmd><cmd id="1">GetToneControl</cmd></tx>'
    )
    assert appcommand.request([getter.cmd for getter in appcommand.SETUP_FALLBACK]) == (
        f'{header}<tx><cmd id="3"><name>GetAudyssey</name><list><param name="multeq"></param>'
        '<param name="dynamiceq"></param><param name="dynamicvol"></param></list></cmd></tx>'
    )


@pytest.mark.parametrize(
    "request_body",
    [
        appcommand.STATUS_REQUEST,
        appcommand.SETUP_REQUEST,
        appcommand.SOUND_MODE_GROUP_QUERY,
        appcommand.SOUND_MODE_LIST_QUERY,
        appcommand.sound_mode_genre_request(1),
        appcommand.sound_mode_list_request(3),
    ],
)
def test_a_line_break_follows_the_xml_declaration(request_body: str) -> None:
    """An AVR-X1700H answers an empty <rx></rx> to a request without it."""
    assert request_body.startswith('<?xml version="1.0" encoding="utf-8"?>\n<tx>')


@pytest.mark.assumed(
    "OK and NG under <rx> are what Denon's app reads (JNI_setSendCommand, "
    "claude/apk-analysis.md section 13); no receiver's answer is recorded, "
    "test T2/T3 there would settle it"
)
def test_a_refused_set_request() -> None:
    assert appcommand.refused('<?xml version="1.0" encoding="utf-8" ?><rx>NG</rx>')
    assert not appcommand.refused("<rx>OK</rx>")
    assert not appcommand.refused("<rx><cmd><name>x</name></cmd></rx>")
    assert not appcommand.refused(None)


#: GetSoundModeList as the denonavr library recorded it (doc/XML_data_dump.txt), shortened.
_SOUND_MODE_LIST = """<?xml version="1.0" encoding="UTF-8"?>
<rx><cmd><name>GetSoundModeList</name><list>
<param name="genrelist" control="2">2</param>
<list>
<value><listno>1</listno><dispname>Stereo</dispname><selected>0</selected></value>
<value><listno>2</listno><dispname>Dolby Audio - Dolby Surround</dispname><selected>0</selected></value>
<value><listno>3</listno><dispname>Hidden</dispname><selected>99</selected></value>
<value><listno>5</listno><dispname>Multi Ch Stereo</dispname><selected>1</selected></value>
</list></list></cmd></rx>"""


def test_the_sound_mode_list_in_its_order() -> None:
    """Positions count as the app counts them: entries with 99 left out."""
    assert appcommand.parse_sound_mode_list(_SOUND_MODE_LIST) == [
        "Stereo",
        "Dolby Audio - Dolby Surround",
        "Multi Ch Stereo",
    ]
    assert appcommand.parse_sound_mode_list(None) == []
    assert appcommand.request_name(appcommand.SOUND_MODE_LIST_QUERY) == "GetSoundModeList"
    assert appcommand.request_name("<tx/>") == ""


def test_the_group_requests_as_the_app_sends_them() -> None:
    """GetSoundMode with the four groups and auro3d, SetSoundMode with genre
    (claude/apk-analysis.md section 13); the numbers are Deviceinfo's CmdNo."""
    assert appcommand.request_name(appcommand.SOUND_MODE_GROUP_QUERY) == "GetSoundMode"
    for name in ("movie", "music", "game", "pure", "auro3d"):
        assert f'<param name="{name}">' in appcommand.SOUND_MODE_GROUP_QUERY
    assert '<param name="genre">4</param>' in appcommand.sound_mode_genre_request(4)
    assert appcommand.SOUND_MODE_GENRE_NUMBERS == {"MOV": 1, "MUS": 2, "GAM": 3, "PUR": 4}


def test_a_request_in_the_layout_of_the_app() -> None:
    """cg_xml_node_tostring: header, line break, one space per level."""
    assert appcommand.app_format(appcommand.sound_mode_genre_request(2)) == (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<tx>\n"
        ' <cmd id="3">\n'
        "  <name>SetSoundMode</name>\n"
        "  <list>\n"
        '   <param name="genre">2</param>\n'
        "  </list>\n"
        " </cmd>\n"
        "</tx>\n"
    )


def test_the_zones_as_an_avr_x1700h_answers_in_standby() -> None:
    """Every zone's power, volume, source and mute in one read, as StatusLite gives them."""
    text = x1700h("AppCommand-standby.xml", answers=6 + TAIL_COUNT)
    values, zones = appcommand.parse_status(text)
    assert values["sound_mode_display"] == "Dolby Audio - Dolby Surround"
    assert (values["volume_limit"], values["zone2_volume_limit"]) == ("060", "OFF")
    assert zones == {
        1: {"power": False, "volume_db": -42.0, "source": "GAME", "muted": False},
        2: {"power": False, "volume_db": -40.0, "source": "SOURCE", "muted": False},
    }


def test_an_unreadable_status_answer_gives_no_zones() -> None:
    """Six commands in one <tx> got <error>1</error> from an AVR-X1700H."""
    assert appcommand.parse_status("<rx><error>1</error></rx>") == ({}, {})


def test_a_zone_value_the_receiver_leaves_out_stays_out() -> None:
    text = (
        "<rx><cmd/><cmd/>"
        "<cmd><zone1>ON</zone1><zone2></zone2></cmd>"
        "<cmd><zone1><volume>--</volume></zone1><zone2><volume>-30.5</volume></zone2></cmd>"
        "<cmd><zone1><source></source></zone1><other/></cmd>"
        f"<cmd><zone1>on</zone1></cmd>{TAIL}</rx>"
    )
    assert appcommand.parse_status(text)[1] == {
        1: {"power": True, "muted": True},
        2: {"volume_db": -30.5},
    }


@pytest.mark.parametrize(
    ("limit", "token"),
    [("-20.0", "060"), ("-10.0", "070"), ("0.0", "080"), ("OFF", "OFF"), ("-15.0", None),
     ("-19.5", None), ("", None)],
)
def test_the_volume_limit_as_telnet_gives_it(limit: str, token: str | None) -> None:
    """Relative to 0 dB over HTTP, 060/070/080 or OFF in the select; other limits unknown."""
    text = (
        "<rx><cmd/><cmd/><cmd/>"
        f"<cmd><zone1><volume>-40.0</volume><limit>{limit}</limit></zone1></cmd>"
        f"<cmd/><cmd/>{TAIL}</rx>"
    )
    values = appcommand.parse_status(text)[0]
    assert values.get("volume_limit") == token
    assert "zone2_volume_limit" not in values


def test_zone_2s_volume_limit_on_the_main_zones_scale() -> None:
    """An AVR-X1700H read SSVCTZ2SLIM 070 back as -10.0 (060 and 080 as -20.0 and 0.0)."""
    text = (
        "<rx><cmd/><cmd/><cmd/>"
        "<cmd><zone2><volume>-40</volume><limit>-10.0</limit></zone2></cmd>"
        f"<cmd/><cmd/>{TAIL}</rx>"
    )
    assert appcommand.parse_status(text)[0] == {"zone2_volume_limit": "070"}


def test_the_subwoofer_level_while_it_can_be_set() -> None:
    """As an AVR-X1700H answered while playing, with the subwoofer output on."""
    playing = (
        "<rx><cmd><status>1</status><sw1status>1</sw1status>"
        "<sw1dispname>Subwoofer 1</sw1dispname><sw1level>-10.0dB</sw1level>"
        "<sw1value>4</sw1value></cmd></rx>"
    )
    assert appcommand.parse((appcommand.SUBWOOFER,), playing) == {"subwoofer_level": -10.0}


def test_no_subwoofer_level_while_it_cannot_be_set() -> None:
    """In standby (status 0) the levels are empty, as PSSWL goes unanswered."""
    standby = x1700h("AppCommand-standby.xml")
    sub = appcommand.answers(standby, 10)[6]  # type: ignore[index]
    assert appcommand.SUBWOOFER.parse(sub) == {}
    held = "<rx><cmd><status>0</status><sw1level>-10.0dB</sw1level></cmd></rx>"
    assert appcommand.parse((appcommand.SUBWOOFER,), held) == {}


def test_eco_dimmer_and_auto_standby_as_an_avr_x1700h_answers() -> None:
    """Read beside ECOAUTO, DIM BRI, STBY15M and Z2STBYOFF over telnet, in standby."""
    values, _ = appcommand.parse_status(x1700h("AppCommand-standby.xml"))
    assert values == {
        "sound_mode_display": "Dolby Audio - Dolby Surround",
        "volume_limit": "060",
        "zone2_volume_limit": "OFF",
        "eco_mode": "AUTO",
        "dimmer": "BRI",
        "auto_standby": "15M",
        "zone2_auto_standby": "OFF",
    }


@pytest.mark.parametrize(
    ("answer", "values"),
    [
        ("<cmd><mode>0</mode></cmd>", {"eco_mode": "OFF"}),
        ("<cmd><mode>9</mode></cmd>", {}),
        ("<cmd><value>1</value></cmd>", {"dimmer": "DAR"}),
        ("<cmd><value></value></cmd>", {}),
    ],
)
def test_eco_and_dimmer_numbers(answer: str, values: dict[str, object]) -> None:
    """An AVR-X1700H read ECOOFF back as 0 and DIM DAR as 1."""
    getters = (appcommand.ECO,) if "mode" in answer else (appcommand.DIMMER,)
    assert appcommand.parse(getters, f"<rx>{answer}</rx>") == values


def test_each_zone_keeps_its_own_standby_choices() -> None:
    """2 h is a zone 2 choice; the main zone offers 15, 30 and 60 min only.

    An AVR-X1700H read Z2STBY4H back as 240.
    """
    text = (
        "<rx><cmd><list>"
        "<listvalue><zone>Main</zone><value>120</value></listvalue>"
        "<listvalue><zone>Zone2</zone><value>240</value></listvalue>"
        "<listvalue><zone>Zone3</zone><value>0</value></listvalue>"
        "</list></cmd></rx>"
    )
    assert appcommand.parse((appcommand.AUTO_STANDBY,), text) == {"zone2_auto_standby": "4H"}


def test_the_0300_settings_as_an_avr_x1700h_answers_in_standby() -> None:
    """LFE and the subwoofer output are empty (control 0) without a signal."""
    values = appcommand.parse(appcommand.SETUP_GETTERS, x1700h("AppCommand0300-standby.xml"))
    assert values == {
        "multeq": "AUDYSSEY",
        "dynamic_eq": True,
        "dynamic_volume": "OFF",
        "audio_delay": 0,
        "speaker_preset": "2",
    }


@pytest.mark.parametrize(
    ("params", "values"),
    [
        ('<param name="lfe" control="2">-2</param><param name="sw" control="0"></param>',
         {"lfe": -2}),
        ('<param name="lfe" control="0"></param><param name="sw" control="2">1</param>',
         {"subwoofer_switch": True}),
        ('<param name="lfe" control="2">0</param><param name="sw" control="2">0</param>',
         {"lfe": 0, "subwoofer_switch": False}),
        ('<param name="lfe" control="2">-11</param><param name="sw">ON</param>', {}),
    ],
)
def test_lfe_and_the_subwoofer_output(params: str, values: dict[str, object]) -> None:
    """LFE comes signed (telnet's PSLFE 02 is -2); sw is 1 or 0, not ON or OFF."""
    text = f"<rx><cmd><list>{params}</list></cmd></rx>"
    assert appcommand.parse((appcommand.SURROUND_PARAMETER,), text) == values


@pytest.mark.parametrize(
    ("getter", "param", "value", "values"),
    [
        (appcommand.AUDIO_DELAY, "audiodelay", "120", {"audio_delay": 120}),
        (appcommand.AUDIO_DELAY, "audiodelay", "", {}),
        (appcommand.SPEAKER_PRESET, "preset", "1", {"speaker_preset": "1"}),
        (appcommand.SPEAKER_PRESET, "preset", "3", {}),
    ],
)
def test_audio_delay_and_speaker_preset(
    getter: appcommand.Getter, param: str, value: str, values: dict[str, object]
) -> None:
    text = f'<rx><cmd><list><param name="{param}" control="2">{value}</param></list></cmd></rx>'
    assert appcommand.parse((getter,), text) == values
