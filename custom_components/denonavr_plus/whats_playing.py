"""What a zone plays, said in plain words (196): input, title, sound mode, formats.

For the intent DenonAvrWhatIsPlaying (intent.py), by voice or an LLM agent.
The sentence is built from the zone's media player (input, the title and
artist of HEOS or of the linked player, the sound mode as the list shows it)
and, for the main zone, the receiver's decoder and video input. Parts the
receiver has not reported are left out. The texts are in the language of the
request, from the exceptions section like the other intent answers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_OFF, STATE_STANDBY, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from .changes import video_format
from .media_player_const import (
    ATTR_INPUT_SOURCE,
    ATTR_MEDIA_ARTIST,
    ATTR_MEDIA_TITLE,
    ATTR_SOUND_MODE,
)

if TYPE_CHECKING:
    from .media_player import DenonAvrMediaPlayer


def _say(texts: dict[str, str], key: str, **placeholders: str) -> str:
    text = texts.get(key, key)
    try:
        return text.format(**placeholders)
    except (KeyError, IndexError, ValueError):
        return text


def describe(
    hass: HomeAssistant, player: DenonAvrMediaPlayer, texts: dict[str, str]
) -> tuple[str, dict[str, Any]]:
    """The sentence and its parts (for an LLM agent's own wording)."""

    state = hass.states.get(player.entity_id)
    zone = state.name if state is not None else player.entity_id
    if state is None or state.state in (STATE_OFF, STATE_STANDBY, STATE_UNAVAILABLE):
        return _say(texts, "intent_playing_off", zone=zone), {"zone": zone, "on": False}
    attributes = state.attributes
    parts: dict[str, Any] = {"zone": zone, "on": True}
    said: list[str] = []
    source = attributes.get(ATTR_INPUT_SOURCE)
    if source:
        parts["source"] = source
        said.append(_say(texts, "intent_playing_source", zone=zone, source=str(source)))
    title, artist = attributes.get(ATTR_MEDIA_TITLE), attributes.get(ATTR_MEDIA_ARTIST)
    # Without a track the player shows the input as title and the sound mode
    # as artist: said once, not twice.
    if title == source:
        title = None
    if artist == attributes.get(ATTR_SOUND_MODE):
        artist = None
    if title:
        parts["title"] = title
        if artist:
            parts["artist"] = artist
            said.append(_say(texts, "intent_playing_title_artist", title=str(title), artist=str(artist)))
        else:
            said.append(_say(texts, "intent_playing_title", title=str(title)))
    if player.zone_id == "main":
        mode = attributes.get(ATTR_SOUND_MODE)
        if mode:
            parts["sound_mode"] = mode
            said.append(_say(texts, "intent_playing_sound_mode", sound_mode=str(mode)))
        device_state = player.coordinator.data
        decoder = str(device_state.readonly.get("decoder") or "").strip()
        if decoder:
            parts["audio"] = decoder
            said.append(_say(texts, "intent_playing_audio", audio=decoder))
        video = video_format(device_state.signal) if device_state.signal else None
        if video:
            parts["video"] = video
            said.append(_say(texts, "intent_playing_video", video=video))
    if not said:
        said.append(_say(texts, "intent_playing_on", zone=zone))
    return " ".join(said), parts
