"""Readable sound mode names (package 55).

Receivers name their modes for a small display: "Dolby Audio - DD + DSur" is
Dolby Surround upmixing a Dolby Digital signal, "Multi Ch Stereo" plays
stereo on every speaker. Home Assistant shows a short name instead: the
upmixer where the mode has one, the Dolby format spelled out, the two
multichannel modes in the user's language. A name in capitals (older
receivers) of plain words is written as words, abbreviations such as DTS
kept; one with a sign or a digit is an MS token and stays. Every other
name stays as the receiver gives it. The receiver's name stays valid for choosing a mode, and
the options can switch the readable names off or rename a mode.

The names follow from the receivers' lists (an AVR-X2600H's diagnostics),
not from a table of the manufacturers' apps.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN

#: Option: show readable names (default on).
OPT_READABLE_SOUND_MODES = "readable_sound_modes"

#: Words translated under selector.sound_mode_word.
MULTICHANNEL_STEREO = "multichannel_stereo"
MULTICHANNEL_INPUT = "multichannel_input"
WORDS = {MULTICHANNEL_STEREO: "Multichannel stereo", MULTICHANNEL_INPUT: "Multichannel input"}

#: An upmixer after " + " names what is heard.
_UPMIXERS = {
    "DSur": "Dolby Surround",
    "Dolby Surround": "Dolby Surround",
    "Neural:X": "DTS Neural:X",
    "Virtual:X": "DTS Virtual:X",
}
#: Short Dolby formats after "Dolby Audio - ".
_DOLBY = {
    "DD": "Dolby Digital",
    "DD+": "Dolby Digital Plus",
    "TrueHD": "Dolby TrueHD",
    "Atmos": "Dolby Atmos",
    "DSur": "Dolby Surround",
}
_DOLBY_AUDIO = "Dolby Audio - "
#: Words that stay in capitals when an all-capitals name is written normally.
_ACRONYMS = {
    "DTS", "PCM", "LPCM", "DSD", "IMAX", "THX", "HD", "ES", "MA", "AAC", "MPEG", "DSP",
    "DD", "EX", "DSX", "MSTR", "PLII", "PLIIX", "PLIIZ", "NEO", "CH", "D", "X",
}
#: Words with a capital inside.
_SPELLED = {"TRUEHD": "TrueHD"}
#: All-capitals names (older receivers, the tokens of MS) of the two multichannel modes.
_CAPS_STEREO = {"MCH STEREO", "MULTI CH STEREO"}
_CAPS_INPUT = "MULTI CH IN"
#: The Dolby modes as MS reports them: "DOLBY AUDIO-" and the format or upmixer.
_CAPS_DOLBY_AUDIO = "DOLBY AUDIO-"
_CAPS_DOLBY = {key.upper(): value for key, value in _DOLBY.items()}


def _written(text: str) -> str:
    """An all-capitals name as words: "PURE DIRECT" -> "Pure Direct", "DTS:X" stays."""

    return " ".join(
        _SPELLED.get(word) or (word if word in _ACRONYMS else word.capitalize())
        for word in text.split(" ")
    )


def readable(name: str, words: Mapping[str, str] = WORDS) -> str:
    """The short name for a receiver's sound mode name; unknown ones unchanged."""

    text = " ".join(name.split())
    if " + " in text:
        upmixer = _UPMIXERS.get(text.rsplit(" + ", 1)[1])
        if upmixer is not None:
            return upmixer
    if text.startswith(_DOLBY_AUDIO):
        rest = text[len(_DOLBY_AUDIO) :]
        if rest in _DOLBY:
            return _DOLBY[rest]
        if rest.startswith("Dolby "):
            return rest
    if text == "Multi Ch Stereo":
        return words.get(MULTICHANNEL_STEREO, WORDS[MULTICHANNEL_STEREO])
    if text == "Multi Ch In" or text.startswith("Multi Ch In "):
        word = words.get(MULTICHANNEL_INPUT, WORDS[MULTICHANNEL_INPUT])
        return word + text[len("Multi Ch In") :]
    if text.isupper():
        # Older receivers (AVR-X2000) and the MS tokens shout every name.
        if text in _CAPS_STEREO:
            return words.get(MULTICHANNEL_STEREO, WORDS[MULTICHANNEL_STEREO])
        if text == _CAPS_INPUT or text.startswith(_CAPS_INPUT + " "):
            word = words.get(MULTICHANNEL_INPUT, WORDS[MULTICHANNEL_INPUT])
            return word + _written(text[len(_CAPS_INPUT) :])
        if text.startswith(_CAPS_DOLBY_AUDIO):
            # MS reports the Dolby modes as "DOLBY AUDIO-DSUR", "DOLBY AUDIO-DD+DSUR".
            rest = text[len(_CAPS_DOLBY_AUDIO) :]
            upmixer = rest.rsplit("+", 1)[1] if "+" in rest.rstrip("+") else rest
            if upmixer in _CAPS_DOLBY:
                return _CAPS_DOLBY[upmixer]
        if all(word.isalpha() for word in text.split(" ")):
            return _written(text)
        # A sign or a digit ("M CH IN+DOLBY EX", "DTS:X", "7CH STEREO"):
        # an MS token rather than a name, left as the receiver writes it.
    return name


def readable_with(words: Mapping[str, str]) -> Callable[[str], str]:
    """readable() with the words of one language."""

    return lambda name: readable(name, words)


async def async_words(hass: HomeAssistant) -> dict[str, str]:
    """The translated words, in the language Home Assistant uses."""

    translations = await async_get_translations(
        hass, hass.config.language, "selector", [DOMAIN]
    )
    prefix = f"component.{DOMAIN}.selector.sound_mode_word.options."
    return {key: translations.get(prefix + key, word) for key, word in WORDS.items()}
