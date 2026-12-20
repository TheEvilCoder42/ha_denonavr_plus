"""Tests for avr/appcommand.py: the sound state over AppCommand.xml."""

from __future__ import annotations

import pytest

from custom_components.denonavr_plus.avr import appcommand

from .conftest import deviceinfo


def test_tone_control_as_an_avr_x4100w_answers() -> None:
    values = appcommand.parse_status(deviceinfo("AVR-X4100W-AppCommand-update-tonecontrol.xml"))
    assert values == {"tone_control": True, "bass": 0.0, "treble": 0.0}


def test_no_tone_values_where_the_receiver_offers_no_tone_control() -> None:
    """An AVC-X3700H answers status 0 and empty values (tone control not available)."""
    text = deviceinfo("AVC-X3700H-AppCommand-update-tonecontrol-8080.xml")
    assert appcommand.parse_status(text) == {}


@pytest.mark.parametrize(
    ("recording", "mode"),
    [
        ("AVC-X3700H-AppCommand-update-soundmode-8080.xml", "Stereo"),
        ("AVR-X4300H-AppCommand-update-soundmode-8080.xml", "DTS Neo:X Cinema"),
    ],
)
def test_the_sound_mode_by_its_name(recording: str, mode: str) -> None:
    assert appcommand.parse_status(deviceinfo(recording)) == {"sound_mode_display": mode}


def test_levels_other_than_zero() -> None:
    text = (
        "<rx><cmd><status>1</status><adjust>0</adjust><basslevel>-2dB</basslevel>"
        "<treblelevel>+6dB</treblelevel></cmd></rx>"
    )
    assert appcommand.parse_status(text) == {"tone_control": False, "bass": -2.0, "treble": 6.0}


@pytest.mark.parametrize(
    "text",
    [None, "", "<broken", "<rx><error>2</error></rx>", "<html><body>Form not defined</body></html>"],
)
def test_no_answer_gives_nothing(text: str | None) -> None:
    assert appcommand.parse_status(text) == {}
    assert appcommand.parse_audyssey(text) == {}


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
    assert appcommand.parse_audyssey(text) == {
        "multeq": "BYP.LR",
        "dynamic_eq": True,
        "dynamic_volume": "HEV",
    }
    unknown = '<rx><cmd><list><param name="multeq">9</param></list></cmd></rx>'
    assert appcommand.parse_audyssey(unknown) == {}


def test_the_requests_ask_for_what_is_parsed() -> None:
    assert "GetSurroundModeStatus" in appcommand.STATUS_REQUEST
    assert "GetToneControl" in appcommand.STATUS_REQUEST
    for name in ("multeq", "dynamiceq", "dynamicvol"):
        assert f'name="{name}"' in appcommand.AUDYSSEY_REQUEST


@pytest.mark.parametrize(
    "request_body",
    [
        appcommand.STATUS_REQUEST,
        appcommand.AUDYSSEY_REQUEST,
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
