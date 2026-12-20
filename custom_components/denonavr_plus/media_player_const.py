"""Media player attribute and action names, as plain strings.

Home Assistant 2027.1 deprecates the ATTR_*/SERVICE_* constants of
homeassistant.components.media_player in favour of enums
(MediaPlayerEntityStateAttribute, MediaPlayerServiceArgument, MediaPlayerService),
and logs a warning asking users to report it whenever a custom integration
reads one; the enums do not exist before 2026.12. The values are part of
the state and action API and stay the same, so they are spelled out here.
Rule: no module imports a deprecated name from homeassistant.components.media_player
(tests/test_media_player_const.py checks every module).
"""

from __future__ import annotations

from typing import Final

ATTR_APP_ID: Final = "app_id"
ATTR_APP_NAME: Final = "app_name"
ATTR_INPUT_SOURCE: Final = "source"
ATTR_MEDIA_ALBUM_ARTIST: Final = "media_album_artist"
ATTR_MEDIA_ALBUM_NAME: Final = "media_album_name"
ATTR_MEDIA_ANNOUNCE: Final = "announce"
ATTR_MEDIA_ARTIST: Final = "media_artist"
ATTR_MEDIA_CHANNEL: Final = "media_channel"
ATTR_MEDIA_CONTENT_ID: Final = "media_content_id"
ATTR_MEDIA_CONTENT_TYPE: Final = "media_content_type"
ATTR_MEDIA_DURATION: Final = "media_duration"
ATTR_MEDIA_ENQUEUE: Final = "enqueue"
ATTR_MEDIA_EPISODE: Final = "media_episode"
ATTR_MEDIA_EXTRA: Final = "extra"
ATTR_MEDIA_PLAYLIST: Final = "media_playlist"
ATTR_MEDIA_POSITION: Final = "media_position"
ATTR_MEDIA_POSITION_UPDATED_AT: Final = "media_position_updated_at"
ATTR_MEDIA_REPEAT: Final = "repeat"
ATTR_MEDIA_SEASON: Final = "media_season"
ATTR_MEDIA_SEEK_POSITION: Final = "seek_position"
ATTR_MEDIA_SERIES_TITLE: Final = "media_series_title"
ATTR_MEDIA_SHUFFLE: Final = "shuffle"
ATTR_MEDIA_TITLE: Final = "media_title"
ATTR_MEDIA_TRACK: Final = "media_track"
ATTR_MEDIA_VOLUME_LEVEL: Final = "volume_level"
ATTR_MEDIA_VOLUME_MUTED: Final = "is_volume_muted"
ATTR_SOUND_MODE: Final = "sound_mode"
SERVICE_SELECT_SOUND_MODE: Final = "select_sound_mode"
SERVICE_SELECT_SOURCE: Final = "select_source"
SERVICE_VOLUME_MUTE: Final = "volume_mute"
SERVICE_VOLUME_SET: Final = "volume_set"
