"""The sound state over AppCommand.xml and AppCommand0300.xml, while telnet is down.

Telnet brings every setting with push updates; without it (port 23 taken by
another app, blocked, or a receiver that refuses it) the StatusLite poll
reads only power, volume, mute and source. These requests add what the
official integration reads over HTTP: the sound mode and tone control
(AppCommand.xml, receivers from level 0210, 2013) and MultEQ, Dynamic EQ and
Dynamic Volume (AppCommand0300.xml, from level 0300, 2014). Writes already
go over formiPhoneAppDirect.xml as telnet commands.

Sources: the request and answer formats are those of the denonavr library
(appcommand.py, MIT); the GetToneControl and GetSurroundModeStatus answers are
recorded there (tests/fixtures/denonavr). The GetAudyssey answer and its
numbers (MultEQ 0-3, Dynamic Volume 0-3, as the library maps them) are not
recorded. The restorer is not read: no answer format is known.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

STATUS_PATH = "/goform/AppCommand.xml"
SETUP_PATH = "/goform/AppCommand0300.xml"
#: The CommApiVers level from which a receiver answers each page.
STATUS_FROM = 210
SETUP_FROM = 300

# The line break is required: without it an AVR-X1700H answers every request
# with an empty <rx></rx>. The denonavr library writes it (ElementTree).
_HEADER = '<?xml version="1.0" encoding="utf-8"?>\n'
STATUS_REQUEST = (
    f"{_HEADER}<tx>"
    '<cmd id="1">GetSurroundModeStatus</cmd>'
    '<cmd id="1">GetToneControl</cmd>'
    "</tx>"
)
AUDYSSEY_REQUEST = (
    f"{_HEADER}<tx>"
    '<cmd id="3"><name>GetAudyssey</name><list>'
    '<param name="multeq"></param>'
    '<param name="dynamiceq"></param>'
    '<param name="dynamicvol"></param>'
    "</list></cmd></tx>"
)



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


#: The value keys each request can report.
STATUS_KEYS = frozenset({"sound_mode_display", "tone_control", "bass", "treble"})
AUDYSSEY_KEYS = frozenset({"multeq", "dynamic_eq", "dynamic_volume"})

#: The numbers AppCommand0300.xml uses, as telnet's tokens.
_MULTEQ = {"0": "OFF", "1": "FLAT", "2": "BYP.LR", "3": "AUDYSSEY"}
_DYNAMIC_VOLUME = {"0": "OFF", "1": "LIT", "2": "MED", "3": "HEV"}
_DB = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*dB$", re.IGNORECASE)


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


def parse_status(text: str | None) -> dict[str, object]:
    """The sound mode and tone control from the answer to STATUS_REQUEST.

    Keys are the state's value keys: sound_mode_display (the receiver's name
    for the mode), and tone_control, bass and treble (dB) while the receiver
    offers tone control (status 1).
    """

    root = _root(text)
    if root is None:
        return {}
    values: dict[str, object] = {}
    surround = _text(root, ".//cmd/surround")
    if surround is not None:
        values["sound_mode_display"] = surround
    if _text(root, ".//cmd/status") == "1":
        adjust = _text(root, ".//cmd/adjust")
        if adjust is not None:
            values["tone_control"] = adjust == "1"
        for key, tag in (("bass", "basslevel"), ("treble", "treblelevel")):
            level = _db(_text(root, f".//cmd/{tag}"))
            if level is not None:
                values[key] = level
    return values


def parse_audyssey(text: str | None) -> dict[str, object]:
    """MultEQ, Dynamic EQ and Dynamic Volume from the answer to AUDYSSEY_REQUEST."""

    root = _root(text)
    if root is None:
        return {}
    params = {
        node.get("name"): (node.text or "").strip() for node in root.iterfind(".//list/param")
    }
    values: dict[str, object] = {}
    if params.get("multeq") in _MULTEQ:
        values["multeq"] = _MULTEQ[params["multeq"]]
    if params.get("dynamiceq") in ("0", "1"):
        values["dynamic_eq"] = params["dynamiceq"] == "1"
    if params.get("dynamicvol") in _DYNAMIC_VOLUME:
        values["dynamic_volume"] = _DYNAMIC_VOLUME[params["dynamicvol"]]
    return values
