"""The sound state and settings over AppCommand.xml and AppCommand0300.xml, while telnet is down.

Telnet brings every setting with push updates; without it (port 23 taken by
another app, blocked, or a receiver that refuses it) the StatusLite poll
reads only power, volume, mute and source. These requests add the settings
that have an entity: the sound mode, tone control, every zone's status and
volume limit, the subwoofer levels, ECO, the dimmer and auto standby
(AppCommand.xml, receivers from level 0210, 2013), and MultEQ, Dynamic EQ,
Dynamic Volume, the audio delay, LFE, the subwoofer output and the speaker
preset (AppCommand0300.xml, from level 0300, 2014). Writes already go over
formiPhoneAppDirect.xml as telnet commands.

Sources: the request and answer formats are those of the denonavr library
(appcommand.py, MIT); the GetToneControl and GetSurroundModeStatus answers are
recorded there (tests/fixtures/denonavr), the rest on an AVR-X1700H
(tests/fixtures/AVR-X1700H). The numbers of GetAudyssey (MultEQ 0-3, Dynamic
Volume 0-3, as the library maps them) are not checked against telnet. The
restorer is not read: no answer format is known.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from typing import NamedTuple

STATUS_PATH = "/goform/AppCommand.xml"
SETUP_PATH = "/goform/AppCommand0300.xml"
#: The CommApiVers level from which a receiver answers each page.
STATUS_FROM = 210
SETUP_FROM = 300

# The line break is required: without it an AVR-X1700H answers every request
# with an empty <rx></rx>. The denonavr library writes it (ElementTree).
_HEADER = '<?xml version="1.0" encoding="utf-8"?>\n'


def sound_mode_list_request(number: int) -> str:
    """Pick the mode with this number in the current group's list, as the app does.

    The request of Denon's app as the denonavr library recorded it
    (doc/XML_data_dump.txt, SetSoundModeList with listno); the number is the
    one OPSML gives the mode (030... is 3).
    """

    return (
        f"{_HEADER}<tx>"
        '<cmd id="3"><name>SetSoundModeList</name><list>'
        f'<param name="listno">{int(number)}</param>'
        "</list></cmd></tx>"
    )


#: The number SetSoundMode takes for each group (genre): the order in which
#: Denon's app asks for the groups (claude/apk-analysis.md section 13), the same
#: as the CmdNo of SoundMode/Genre in Deviceinfo.xml of the AVC-X3700H.
SOUND_MODE_GENRE_NUMBERS = {"MOV": 1, "MUS": 2, "GAM": 3, "PUR": 4}

#: The groups, as Denon's app asks for them before it sets one.
SOUND_MODE_GROUP_QUERY = (
    f"{_HEADER}<tx>"
    '<cmd id="3"><name>GetSoundMode</name><list>'
    '<param name="movie"></param><param name="music"></param><param name="game"></param>'
    '<param name="pure"></param><param name="auro3d"></param>'
    "</list></cmd></tx>"
)


def sound_mode_genre_request(number: int) -> str:
    """Set the group by its number (SetSoundMode genre), as the app does before a pick."""

    return (
        f"{_HEADER}<tx>"
        '<cmd id="3"><name>SetSoundMode</name><list>'
        f'<param name="genre">{int(number)}</param>'
        "</list></cmd></tx>"
    )


#: The current group's list, as Denon's app asks for it before a pick.
SOUND_MODE_LIST_QUERY = (
    f"{_HEADER}<tx>"
    '<cmd id="3"><name>GetSoundModeList</name><list>'
    '<param name="genrelist"></param>'
    "</list></cmd></tx>"
)


def parse_sound_mode_list(text: str | None) -> list[str]:
    """The names in the answer to SOUND_MODE_LIST_QUERY, in its order.

    The app counts the position in this list, not the listno elements, and
    leaves out entries with selected 99 (claude/apk-analysis.md section 13).
    The answer's form is the one the denonavr library recorded.
    """

    root = _root(text)
    if root is None:
        return []
    names: list[str] = []
    for value in root.iter("value"):
        name = (value.findtext("dispname") or "").strip()
        if name and (value.findtext("selected") or "").strip() != "99":
            names.append(name)
    return names


def request_name(body: str) -> str:
    """The command name of a request (SetSoundModeList, say), for the diagnostics."""

    match = re.search(r"<name>([^<]+)</name>", body)
    return match.group(1) if match else ""


#: The text the HTTP library of Denon's AVR Remote app carries (CyberLink);
#: whether the app sends it as its User-Agent is not confirmed.
APP_USER_AGENT = "CyberGarage-HTTP/1.1 DLNADOC/1.50"


def app_format(body: str) -> str:
    """A request as Denon's AVR Remote app writes it (cg_xml_node_tostring).

    The XML header, a line break, then each element on a line of its own,
    indented by one space per level (claude/apk-analysis.md sections 13, 14).
    """

    root = ET.fromstring(body)
    lines: list[str] = []

    def write(element: ET.Element, depth: int) -> None:
        attributes = "".join(f' {key}="{value}"' for key, value in element.attrib.items())
        indent = " " * depth
        if len(element):
            lines.append(f"{indent}<{element.tag}{attributes}>")
            for child in element:
                write(child, depth + 1)
            lines.append(f"{indent}</{element.tag}>")
        else:
            lines.append(f"{indent}<{element.tag}{attributes}>{element.text or ''}</{element.tag}>")

    write(root, 0)
    return _HEADER + "\n".join(lines) + "\n"


def unanswered(text: str | None) -> bool:
    """Whether the answer is an empty <rx></rx>: the receiver knows nothing of it.

    An AVR-X2600H (firmware 3.139.175) answers all four sound mode requests
    of Denon's app this way (diagnostics of 2026-12-05).
    """

    root = _root(text)
    return root is not None and len(root) == 0 and not (root.text or "").strip()


def refused(text: str | None) -> bool:
    """Whether the answer to a set request is NG (the receiver did not take it).

    The app reads the text under <rx>: OK, NG or anything else
    (JNI_setSendCommand, claude/apk-analysis.md section 13). No answer of a
    receiver is recorded yet.
    """

    root = _root(text)
    return root is not None and (root.text or "").strip() == "NG"


#: The numbers AppCommand0300.xml uses, as telnet's tokens.
_MULTEQ = {"0": "OFF", "1": "FLAT", "2": "BYP.LR", "3": "AUDYSSEY"}
_DYNAMIC_VOLUME = {"0": "OFF", "1": "LIT", "2": "MED", "3": "HEV"}
#: The numbers AppCommand.xml uses, as telnet's tokens: the denonavr library's
#: ECO_MODE_MAP_APPCOMMAND, DIMMER_MODE_MAP_APPCOMMAND and
#: AUTO_STANDBY_MAP_APPCOMMAND. ECO 2 and Dimmer 3 read beside ECOAUTO and
#: DIM BRI, standby 15 beside STBY15M, on an AVR-X1700H.
_ECO = {"0": "OFF", "1": "ON", "2": "AUTO"}
_DIMMER = {"0": "OFF", "1": "DAR", "2": "DIM", "3": "BRI"}
_AUTO_STANDBY = {
    "Main": ("auto_standby", {"0": "OFF", "15": "15M", "30": "30M", "60": "60M"}),
    "Zone2": ("zone2_auto_standby", {"0": "OFF", "120": "2H", "240": "4H", "480": "8H"}),
}
_DB = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*dB$", re.IGNORECASE)

# At most five commands per <tx>: with seven or more in one, an AVR-X1700H
# stopped answering HTTP for about 45 s. The denonavr library splits the same
# way, into several <tx> roots in one body.
_PER_TX = 5


def _root(text: str | None) -> ET.Element | None:
    if not text:
        return None
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    return root if root.tag == "rx" else None


def _text(root: ET.Element, path: str) -> str | None:
    node = root.find(path)
    if node is None or node.text is None:
        return None
    return node.text.strip() or None


def _db(text: str | None) -> float | None:
    match = _DB.match(text or "")
    return float(match.group(1)) if match else None


def _params(cmd: ET.Element) -> dict[str, str]:
    return {
        str(node.get("name")): (node.text or "").strip() for node in cmd.iterfind("list/param")
    }


class Getter(NamedTuple):
    """One <cmd> of a request, the value keys it can report and its parser."""

    cmd: str
    keys: frozenset[str]
    parse: Callable[[ET.Element], dict[str, object]]


def request(cmds: Sequence[str]) -> str:
    """A request body for these <cmd> elements, five to a <tx>."""

    chunks = (cmds[start : start + _PER_TX] for start in range(0, len(cmds), _PER_TX))
    return _HEADER + "".join(f"<tx>{''.join(chunk)}</tx>" for chunk in chunks)


def answers(text: str | None, count: int) -> list[ET.Element] | None:
    """The answers in the order of the request, or None unless there is one per command.

    The receiver answers each command with a <cmd> (or an <error>) in the
    order asked, without naming the command, so a short answer cannot be
    matched to its commands.
    """

    root = _root(text)
    if root is None or len(root) != count:
        return None
    if any(child.tag not in ("cmd", "error") for child in root):
        return None
    return list(root)


def answered_short(text: str | None, count: int) -> bool:
    """Whether an answer has commands, but not one for each of the count asked.

    A receiver may leave out a getter it does not know instead of answering
    <error>. An empty or unreadable answer (standby, booting, the network)
    says nothing about which getters it knows.
    """

    root = _root(text)
    if root is None or not len(root):
        return False
    if any(child.tag not in ("cmd", "error") for child in root):
        return False
    return len(root) != count


def parse(getters: Sequence[Getter], text: str | None) -> dict[str, object]:
    """The values of an answer to request() for these getters; {} if unreadable."""

    elements = answers(text, len(getters))
    return {} if elements is None else _values(getters, elements)


def _values(getters: Sequence[Getter], elements: Sequence[ET.Element]) -> dict[str, object]:
    values: dict[str, object] = {}
    for getter, element in zip(getters, elements, strict=True):
        values.update(getter.parse(element))
    return values


def parse_status(
    text: str | None,
) -> tuple[dict[str, object], dict[int, dict[str, object]]]:
    """The values and the zones' status from the answer to STATUS_REQUEST.

    Each zone's status has the keys of a StatusLite page (power, volume_db,
    source, muted), by zone number (1 is the main zone). Both are empty when
    the answer cannot be read.
    """

    elements = answers(text, STATUS_COUNT)
    if elements is None:
        return {}, {}
    lead, zones = len(_LEAD), len(_LEAD) + len(_ZONE_CMDS)
    values = _values(_LEAD, elements[:lead])
    values.update(_values(_TAIL, elements[zones:]))
    values.update(_limits(elements[lead + 1]))
    return values, _zones(elements[lead:zones])


def _limits(volume: ET.Element) -> dict[str, object]:
    """The volume limits from GetAllZoneVolume, as telnet's SSVCTZMALIM tokens.

    The receiver gives the limit relative to 0 dB (-20.0 is 60 on the
    master volume scale, read beside SSVCTZMALIM 60 on an AVR-X1700H). A
    limit the selects do not offer (every whole step from 60 to 80 is
    settable) stays unknown.
    """

    values: dict[str, object] = {}
    for tag, key in (("zone1", "volume_limit"), ("zone2", "zone2_volume_limit")):
        limit = _text(volume, f"{tag}/limit")
        if limit == "OFF":
            values[key] = "OFF"
            continue
        try:
            absolute = float(limit or "") + 80
        except ValueError:
            continue
        token = f"{int(absolute):03d}"
        if absolute.is_integer() and token in _LIMITS:
            values[key] = token
    return values


def _zones(elements: Sequence[ET.Element]) -> dict[int, dict[str, object]]:
    """GetAllZonePowerStatus, -Volume, -Source and -MuteStatus, as StatusLite reads them."""

    power, volume, source, mute = elements
    zones: dict[int, dict[str, object]] = {}

    def zone(tag: str) -> dict[str, object]:
        return zones.setdefault(int(tag.removeprefix("zone")), {})

    for node in power:
        if _ZONE_TAG.match(node.tag) and (node.text or "").strip():
            zone(node.tag)["power"] = (node.text or "").strip().upper() == "ON"
    for node in volume:
        if _ZONE_TAG.match(node.tag):
            try:
                zone(node.tag)["volume_db"] = float(_text(node, "volume") or "")
            except ValueError:
                pass
    for node in source:
        found = _text(node, "source") if _ZONE_TAG.match(node.tag) else None
        if found is not None:
            zone(node.tag)["source"] = found
    for node in mute:
        if _ZONE_TAG.match(node.tag) and (node.text or "").strip():
            zone(node.tag)["muted"] = (node.text or "").strip().lower() == "on"
    return zones


def keys(getters: Sequence[Getter]) -> frozenset[str]:
    """Every value key these getters can report."""

    return frozenset().union(*(getter.keys for getter in getters))


def _surround(cmd: ET.Element) -> dict[str, object]:
    surround = _text(cmd, "surround")
    return {} if surround is None else {"sound_mode_display": surround}


def _tone(cmd: ET.Element) -> dict[str, object]:
    """Tone control, bass and treble (dB) while the receiver offers it (status 1)."""

    if _text(cmd, "status") != "1":
        return {}
    values: dict[str, object] = {}
    adjust = _text(cmd, "adjust")
    if adjust is not None:
        values["tone_control"] = adjust == "1"
    for key, tag in (("bass", "basslevel"), ("treble", "treblelevel")):
        level = _db(_text(cmd, tag))
        if level is not None:
            values[key] = level
    return values


def _subwoofer(cmd: ET.Element) -> dict[str, object]:
    """The subwoofer levels (dB) while they can be set.

    The top-level <status> is 1 only with a signal and the subwoofer output
    on (PSSWR ON); otherwise the levels are empty, as PSSWL goes unanswered.
    """

    if _text(cmd, "status") != "1":
        return {}
    values: dict[str, object] = {}
    for key, tag in (("subwoofer_level", "sw1level"), ("subwoofer_2_level", "sw2level")):
        level = _db(_text(cmd, tag))
        if level is not None:
            values[key] = level
    return values


def _eco(cmd: ET.Element) -> dict[str, object]:
    mode = _ECO.get(_text(cmd, "mode") or "")
    return {} if mode is None else {"eco_mode": mode}


def _dimmer(cmd: ET.Element) -> dict[str, object]:
    dimmer = _DIMMER.get(_text(cmd, "value") or "")
    return {} if dimmer is None else {"dimmer": dimmer}


def _auto_standby(cmd: ET.Element) -> dict[str, object]:
    """Each zone's auto standby, in minutes over HTTP (0 is off)."""

    values: dict[str, object] = {}
    for item in cmd.iterfind("list/listvalue"):
        zone = _AUTO_STANDBY.get(_text(item, "zone") or "")
        if zone is None:
            continue
        key, tokens = zone
        token = tokens.get(_text(item, "value") or "")
        if token is not None:
            values[key] = token
    return values


def _audyssey(cmd: ET.Element) -> dict[str, object]:
    params = _params(cmd)
    values: dict[str, object] = {}
    if params.get("multeq") in _MULTEQ:
        values["multeq"] = _MULTEQ[params["multeq"]]
    if params.get("dynamiceq") in ("0", "1"):
        values["dynamic_eq"] = params["dynamiceq"] == "1"
    if params.get("dynamicvol") in _DYNAMIC_VOLUME:
        values["dynamic_volume"] = _DYNAMIC_VOLUME[params["dynamicvol"]]
    return values


def _audio_delay(cmd: ET.Element) -> dict[str, object]:
    delay = _params(cmd).get("audiodelay", "")
    return {"audio_delay": int(delay)} if delay.isdigit() else {}


def _surround_parameter(cmd: ET.Element) -> dict[str, object]:
    """LFE (dB, signed already: -2 where telnet sends PSLFE 02) and the subwoofer output.

    Each is empty where the receiver does not offer it: LFE only with a
    multichannel signal, the subwoofer output only in Direct and Stereo.
    """

    params = _params(cmd)
    values: dict[str, object] = {}
    lfe = params.get("lfe", "")
    if re.fullmatch(r"-?\d+", lfe) and -10 <= int(lfe) <= 0:
        values["lfe"] = int(lfe)
    if params.get("sw") in ("0", "1"):
        values["subwoofer_switch"] = params["sw"] == "1"
    return values


def _speaker_preset(cmd: ET.Element) -> dict[str, object]:
    preset = _params(cmd).get("preset")
    return {"speaker_preset": preset} if preset in ("1", "2") else {}


SURROUND = Getter(
    '<cmd id="1">GetSurroundModeStatus</cmd>', frozenset({"sound_mode_display"}), _surround
)
TONE = Getter(
    '<cmd id="1">GetToneControl</cmd>', frozenset({"tone_control", "bass", "treble"}), _tone
)
SUBWOOFER = Getter(
    '<cmd id="1">GetSubwooferLevel</cmd>',
    frozenset({"subwoofer_level", "subwoofer_2_level"}),
    _subwoofer,
)
ECO = Getter('<cmd id="1">GetECO</cmd>', frozenset({"eco_mode"}), _eco)
DIMMER = Getter('<cmd id="1">GetDimmer</cmd>', frozenset({"dimmer"}), _dimmer)
AUTO_STANDBY = Getter(
    '<cmd id="1">GetAutoStandby</cmd>',
    frozenset({"auto_standby", "zone2_auto_standby"}),
    _auto_standby,
)
AUDYSSEY = Getter(
    '<cmd id="3"><name>GetAudyssey</name><list>'
    '<param name="multeq"></param>'
    '<param name="dynamiceq"></param>'
    '<param name="dynamicvol"></param>'
    "</list></cmd>",
    frozenset({"multeq", "dynamic_eq", "dynamic_volume"}),
    _audyssey,
)
AUDIO_DELAY = Getter(
    '<cmd id="3"><name>GetAudioDelay</name><list>'
    '<param name="audiodelay"></param>'
    "</list></cmd>",
    frozenset({"audio_delay"}),
    _audio_delay,
)
SURROUND_PARAMETER = Getter(
    '<cmd id="3"><name>GetSurroundParameter</name><list>'
    '<param name="lfe"></param>'
    '<param name="sw"></param>'
    "</list></cmd>",
    frozenset({"lfe", "subwoofer_switch"}),
    _surround_parameter,
)
SPEAKER_PRESET = Getter(
    '<cmd id="3"><name>GetSpeakerPreset</name><list>'
    '<param name="preset"></param>'
    "</list></cmd>",
    frozenset({"speaker_preset"}),
    _speaker_preset,
)

#: What each page is asked on every read (AppCommand.xml, AppCommand0300.xml).
#: The zones' commands sit between _LEAD and _TAIL, in the order an AVR-X1700H
#: was recorded answering them (tests/fixtures/AVR-X1700H).
_LEAD = (SURROUND, TONE)
_TAIL = (SUBWOOFER, ECO, DIMMER, AUTO_STANDBY)
STATUS_GETTERS = _LEAD + _TAIL
SETUP_GETTERS = (AUDYSSEY, AUDIO_DELAY, SURROUND_PARAMETER, SPEAKER_PRESET)
#: Every zone's power, volume, source and mute, in place of a StatusLite page per zone.
_ZONE_CMDS = (
    '<cmd id="1">GetAllZonePowerStatus</cmd>',
    '<cmd id="1">GetAllZoneVolume</cmd>',
    '<cmd id="1">GetAllZoneSource</cmd>',
    '<cmd id="1">GetAllZoneMuteStatus</cmd>',
)
_ZONE_TAG = re.compile(r"^zone\d$")
_LIMITS = ("060", "070", "080")
#: The value keys STATUS_REQUEST can report.
STATUS_KEYS = keys(STATUS_GETTERS) | {"volume_limit", "zone2_volume_limit"}
STATUS_REQUEST = request(
    [getter.cmd for getter in _LEAD] + list(_ZONE_CMDS) + [getter.cmd for getter in _TAIL]
)
STATUS_COUNT = len(STATUS_GETTERS) + len(_ZONE_CMDS)
SETUP_REQUEST = request([getter.cmd for getter in SETUP_GETTERS])
#: What each page is asked instead, for the rest of the session, once it
#: answered the requests above short: the getters read before the zones and
#: the settings were added, so such a receiver keeps them.
STATUS_FALLBACK = (SURROUND, TONE)
SETUP_FALLBACK = (AUDYSSEY,)
