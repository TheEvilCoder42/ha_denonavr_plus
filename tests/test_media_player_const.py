"""Tests for media_player_const.py."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import homeassistant.components.media_player as media_player
import pytest

from custom_components.denonavr_plus import media_player_const

#: The names Home Assistant deprecates in 2027.1 (core d9b8cf9, removed in
#: 2028.2.0). Reading one from homeassistant.components.media_player logs a
#: warning that asks users to report it to the author.
DEPRECATED = frozenset(
    {
        *(
            f"ATTR_{name}"
            for name in (
                "APP_ID APP_NAME ENTITY_PICTURE ENTITY_PICTURE_LOCAL GROUP_MEMBERS "
                "INPUT_SOURCE INPUT_SOURCE_LIST MEDIA MEDIA_ALBUM_ARTIST "
                "MEDIA_ALBUM_NAME MEDIA_ANNOUNCE MEDIA_ARTIST MEDIA_CHANNEL "
                "MEDIA_CONTENT_ID MEDIA_CONTENT_TYPE MEDIA_DURATION MEDIA_ENQUEUE "
                "MEDIA_EPISODE MEDIA_EXTRA MEDIA_FILTER_CLASSES MEDIA_PLAYLIST "
                "MEDIA_POSITION MEDIA_POSITION_UPDATED_AT MEDIA_REPEAT "
                "MEDIA_SEARCH_QUERY MEDIA_SEASON MEDIA_SEEK_POSITION "
                "MEDIA_SERIES_TITLE MEDIA_SHUFFLE MEDIA_TITLE MEDIA_TRACK "
                "MEDIA_VOLUME_LEVEL MEDIA_VOLUME_MUTED SOUND_MODE SOUND_MODE_LIST"
            ).split()
        ),
        *(
            f"SERVICE_{name}"
            for name in (
                "BROWSE_MEDIA CLEAR_PLAYLIST JOIN MEDIA_NEXT_TRACK MEDIA_PAUSE "
                "MEDIA_PLAY MEDIA_PLAY_PAUSE MEDIA_PREVIOUS_TRACK MEDIA_SEEK "
                "MEDIA_STOP PLAY_MEDIA REPEAT_SET SEARCH_MEDIA SELECT_SOUND_MODE "
                "SELECT_SOURCE SHUFFLE_SET TOGGLE TURN_OFF TURN_ON UNJOIN "
                "VOLUME_DOWN VOLUME_MUTE VOLUME_SET VOLUME_UP"
            ).split()
        ),
    }
)


def test_no_module_imports_a_deprecated_media_player_name() -> None:
    package = Path(media_player_const.__file__).parent
    found = [
        f"{path.name}:{node.lineno} {alias.name}"
        for path in package.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("homeassistant.components.media_player")
        for alias in node.names
        if alias.name in DEPRECATED
    ]
    assert not found


def _home_assistants(name: str) -> Any:
    """The value under a name, read without the deprecation warning."""

    names = vars(media_player)
    if name in names:
        return names[name]
    # From 2027.1 on: a DeprecatedConstantEnum holding the new enum member.
    return names[f"_DEPRECATED_{name}"].enum


@pytest.mark.parametrize(
    "name", [name for name in vars(media_player_const) if name.isupper()]
)
def test_the_names_have_home_assistants_values(name: str) -> None:
    assert name in DEPRECATED
    assert getattr(media_player_const, name) == _home_assistants(name)
