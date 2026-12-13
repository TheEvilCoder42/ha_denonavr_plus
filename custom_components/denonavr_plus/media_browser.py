"""The media browser part of the zone media player: browse, search, play.

Quick selects, sources and tuner presets of the receiver, HEOS music and
Home Assistant's media, the linked player's own library, and the HEOS
queue. play_media plays what these offer, a URL or an announcement.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any
from homeassistant.components import media_source
from homeassistant.components.media_player import (
    DATA_COMPONENT as MEDIA_PLAYER_COMPONENT,
    DOMAIN as MEDIA_PLAYER,
    BrowseError,
    BrowseMedia,
    SearchMedia,
    SearchMediaQuery,
    MediaClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaType,
)
from homeassistant.components.media_player.browse_media import (
    async_process_play_media_url,
)
from homeassistant.const import (
    ATTR_SUPPORTED_FEATURES,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.translation import async_get_translations
from . import choices, heos_media, linked_players
from .avr.transport.heos import HeosClient, HeosCommandError, sendable_url
from .const import DOMAIN
from .entity import receiver_action
from .media_player_base import MediaPlayerBase
from .media_player_const import (
    ATTR_MEDIA_ANNOUNCE,
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_ENQUEUE,
    ATTR_MEDIA_EXTRA,
)

_LOGGER = logging.getLogger(__name__)

#: The integration's logo (brand/ in this folder, served by Home Assistant's
#: brands view) for folders without a picture of their own, as Home
#: Assistant's own HEOS and MusicCast folders show theirs.
LOGO = f"/api/brands/integration/{DOMAIN}/logo.png"

# Media ids of the browser's own items: a quick select preset or a source.
_QUICK_SELECT = "quick_select/"
_SOURCE = "source/"
_TUNER_PRESET = "tuner_preset/"
#: A linked player's media: "linked:<input code>|<the player's own id>".
#: Input codes may hold a slash (SAT/CBL), never a bar.
_LINKED = "linked:"
#: Seconds a linked player's search may take before it is left out.
LINKED_SEARCH_TIMEOUT = 10.0


class MediaBrowserMixin(MediaPlayerBase):
    """Browse, search and play media on the zone."""

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Quick selects, sources and, where URLs can play, Home Assistant's media."""

        if media_content_id and media_source.is_media_source_id(media_content_id):
            return await media_source.async_browse_media(
                self.hass,
                media_content_id,
                content_filter=lambda item: item.media_content_type.startswith("audio/"),
            )
        if media_content_id and str(media_content_id).startswith(_LINKED):
            return await self._async_browse_linked(str(media_content_id), media_content_type)
        names = await self._folder_names()
        if heos_media.is_heos_id(media_content_id) and self._zone.is_main:
            heos = self._device.heos
            if heos is None:
                raise BrowseError(
                    translation_domain=DOMAIN,
                    translation_key="heos_unavailable",
                    translation_placeholders={"model": self._model},
                )
            return await heos_media.async_browse(
                heos, str(media_content_id), "HEOS", names["more"], names["queue"]
            )
        if media_content_id == "quick_select":
            return self._folder("quick_select", names["quick_select"], self._quick_select_items())
        if media_content_id == "sources":
            return self._folder("sources", names["sources"], self._source_items())
        if media_content_id == "tuner_presets":
            return self._folder("tuner_presets", names["tuner_presets"], self._tuner_preset_items())
        children: list[BrowseMedia] = []
        if self._quick_select_numbers():
            children.append(self._folder("quick_select", names["quick_select"], None))
        children.append(self._folder("sources", names["sources"], None))
        if self._has_tuner_presets:
            children.append(self._folder("tuner_presets", names["tuner_presets"], None))
        if self._zone.is_main and self._device.heos is not None:
            children.append(self._folder(heos_media.ROOT, "HEOS", None))
        children.extend(self._linked_folders())
        if self._device.can_play_url and self._zone.is_main:
            try:
                media = await media_source.async_browse_media(
                    self.hass,
                    None,
                    content_filter=lambda item: item.media_content_type.startswith("audio/"),
                )
            except BrowseError:
                # No media folder: the receiver's own items still show.
                pass
            else:
                # Home Assistant's media sources (text to speech, radio, ...)
                # next to the receiver's own folders, not one level down.
                if (
                    isinstance(media, media_source.BrowseMediaSource)
                    and media.domain is None
                    and media.children
                ):
                    children.extend(media.children)
                else:
                    children.append(media)
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id="",
            media_content_type="",
            title=self._device.discovery.device.model_name or "Denon AVR",
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.DIRECTORY,
            thumbnail=LOGO,
        )

    def _browsable_links(self) -> dict[str, str]:
        """Input code -> linked player that has a media browser (each player once)."""

        found: dict[str, str] = {}
        for code, link in linked_players.links(self._entry_options).items():
            state = self.hass.states.get(link.entity_id)
            if state is None or link.entity_id in found.values():
                continue
            features = int(state.attributes.get(ATTR_SUPPORTED_FEATURES, 0))
            if features & MediaPlayerEntityFeature.BROWSE_MEDIA:
                found[code] = link.entity_id
        return found

    def _linked_folders(self) -> list[BrowseMedia]:
        """A folder per linked player with a media browser: "Player (Input)"."""

        folders = []
        for code, entity_id in self._browsable_links().items():
            state = self.hass.states.get(entity_id)
            player = str(state.name) if state is not None else entity_id
            source = choices.source_display(self._device.discovery, self._entry_options, code)
            if source not in (self.source_list or []):
                # An input this zone does not offer (Zone 2 and HDMI).
                continue
            # The input too, as playing from here switches to it.
            title = player if player.casefold() == source.casefold() else f"{player} ({source})"
            folders.append(self._folder(f"{_LINKED}{code}|", title, None))
        return folders

    def _linked_entity(self, code: str) -> MediaPlayerEntity:
        """The linked player of an input, as an entity to browse."""

        link = linked_players.links(self._entry_options).get(code)
        entity = (
            self.hass.data[MEDIA_PLAYER_COMPONENT].get_entity(link.entity_id)
            if link is not None
            else None
        )
        if entity is None:
            raise self._linked_gone(BrowseError, code)
        return entity

    def _linked_gone(self, kind: type[HomeAssistantError], code: str) -> HomeAssistantError:
        return kind(
            translation_domain=DOMAIN,
            translation_key="linked_player_gone",
            translation_placeholders={
                "input": choices.source_display(self._device.discovery, self._entry_options, code)
            },
        )

    async def _async_browse_linked(
        self, content_id: str, content_type: MediaType | str | None
    ) -> BrowseMedia:
        """A level of a linked player's own browser, with ids that lead back here."""

        code, _, inner = content_id[len(_LINKED):].partition("|")
        entity = self._linked_entity(code)
        if not entity.supported_features & MediaPlayerEntityFeature.BROWSE_MEDIA:
            raise self._linked_gone(BrowseError, code)
        try:
            item = await entity.async_browse_media(
                (content_type or None) if inner else None, inner or None
            )
        except BrowseError:
            raise
        except (HomeAssistantError, NotImplementedError) as err:
            # Shown as this player's error, not as a browser it lacks.
            raise BrowseError(str(err) or type(err).__name__) from err
        return self._wrap_linked(code, item)

    def _wrap_linked(self, code: str, item: BrowseMedia) -> BrowseMedia:
        return BrowseMedia(
            media_class=item.media_class,
            media_content_id=f"{_LINKED}{code}|{item.media_content_id}",
            media_content_type=item.media_content_type,
            title=item.title,
            can_play=item.can_play,
            can_expand=item.can_expand,
            children=(
                [self._wrap_linked(code, child) for child in item.children]
                if item.children is not None
                else None
            ),
            children_media_class=item.children_media_class,
            thumbnail=item.thumbnail,
            not_shown=item.not_shown,
        )

    async def _async_play_linked(
        self, media_type: MediaType | str, media_id: str, kwargs: dict[str, Any]
    ) -> None:
        """Play from a linked player's browser: this zone to its input, then the player."""

        code, _, inner = media_id[len(_LINKED):].partition("|")
        link = linked_players.links(self._entry_options).get(code)
        if link is None or self.hass.data[MEDIA_PLAYER_COMPONENT].get_entity(link.entity_id) is None:
            # Before switching: Home Assistant would only log a missing entity.
            raise self._linked_gone(ServiceValidationError, code)
        if not self._zone_state.power or self._source_code != linked_players.wire_code(
            self._device, code
        ):
            # As choosing the input: turns on, and a zone that refuses it says so.
            await self.async_select_source(
                choices.source_display(self._device.discovery, self._entry_options, code)
            )
        data: dict[str, Any] = {
            ATTR_MEDIA_CONTENT_TYPE: media_type,
            ATTR_MEDIA_CONTENT_ID: inner,
            "entity_id": link.entity_id,
        }
        for key in (ATTR_MEDIA_ENQUEUE, ATTR_MEDIA_EXTRA):
            if (value := kwargs.get(key)) is not None:
                data[key] = getattr(value, "value", value)
        await self.hass.services.async_call(
            MEDIA_PLAYER, "play_media", data, blocking=True, context=self._context
        )

    async def _folder_names(self) -> dict[str, str]:
        """The browser's folder names, in the user's language."""

        translations = await async_get_translations(
            self.hass, self.hass.config.language, "selector", [DOMAIN]
        )
        prefix = f"component.{DOMAIN}.selector.browse_folder.options."
        return {
            key: translations.get(prefix + key, fallback)
            for key, fallback in (
                ("quick_select", "Quick Select"),
                ("sources", "Sources"),
                ("tuner_presets", "Tuner presets"),
                ("more", "More"),
                ("queue", "Queue"),
            )
        }

    @staticmethod
    def _folder(content_id: str, title: str, children: list[BrowseMedia] | None) -> BrowseMedia:
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id=content_id,
            media_content_type="",
            title=title,
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.MUSIC if children is not None else None,
            thumbnail=LOGO,
        )

    def _quick_select_numbers(self) -> dict[int, str]:
        """This zone's quick selects: number -> name.

        The main zone's carry the names the receiver reports; another zone's
        (Z2QUICK) are numbered, as many as the main zone has, when the
        receiver answered their query.
        """

        names = self._device.discovery.quick_select_names
        if self._zone.is_main:
            return dict(names)
        spec = self._device.profile.control(f"{self._zone.id}_quick_select")
        if spec is None or not self._device.discovery.has_control(spec.scope, spec.feature, spec.id):
            return {}
        return {number: f"Quick Select {number}" for number in sorted(names)}

    def _quick_select_items(self) -> list[BrowseMedia]:
        return [
            BrowseMedia(
                media_class=MediaClass.PLAYLIST,
                media_content_id=f"{_QUICK_SELECT}{number}",
                media_content_type=MediaType.PLAYLIST,
                title=name,
                can_play=True,
                can_expand=False,
            )
            for number, name in sorted(self._quick_select_numbers().items())
        ]

    def _source_items(self) -> list[BrowseMedia]:
        discovery = self._device.discovery
        options = self._entry_options
        return [
            BrowseMedia(
                media_class=MediaClass.CHANNEL,
                media_content_id=f"{_SOURCE}{code}",
                media_content_type=MediaType.CHANNEL,
                title=choices.source_display(discovery, options, code),
                can_play=True,
                can_expand=False,
            )
            for code in choices.source_codes(discovery, options, self._zone.id)
        ]

    @property
    def _has_tuner_presets(self) -> bool:
        """A tuner among this zone's sources, and a known preset numbering."""

        discovery = self._device.discovery
        return bool(self._device.tuner_preset_codes) and any(
            self._device.is_tuner(code)
            for code in choices.source_codes(discovery, self._entry_options, self._zone.id)
        )

    def _tuner_preset_names(self) -> dict[str, str]:
        """The presets' names the receiver gave (OPTPN), by preset code."""

        names = self.coordinator.data.values.get("tuner_preset_names")
        if not isinstance(names, dict):
            return {}
        return {str(code): str(name) for code, name in names.items() if name}

    def _tuner_preset_item(self, code: str, title: str) -> BrowseMedia:
        return BrowseMedia(
            media_class=MediaClass.MUSIC,
            media_content_id=f"{_TUNER_PRESET}{code}",
            media_content_type=MediaType.CHANNEL,
            title=title,
            can_play=True,
            can_expand=False,
        )

    def _tuner_preset_items(self) -> list[BrowseMedia]:
        if not self._has_tuner_presets:
            return []
        names = self._tuner_preset_names()
        return [
            self._tuner_preset_item(code, f"{code} {names[code]}" if code in names else code)
            for code in self._device.tuner_preset_codes
        ]

    async def async_search_media(self, query: SearchMediaQuery) -> SearchMedia:
        """Find quick selects, inputs, HEOS favorites and linked players' media.

        Voice: "play Kino", or "play Queen" from Music Assistant's library
        when it is linked to the network input. Exact names first, then names
        that start with the query, then what the linked players found (in
        their own order), then names that contain the query. Assist plays the
        first; a linked player's item switches to its input.
        """

        wanted = query.search_query.casefold().strip()
        candidates = [*self._quick_select_items(), *self._source_items()]
        if self._has_tuner_presets:
            # Named presets by their name: "play MNM".
            candidates += [
                self._tuner_preset_item(code, name)
                for code, name in self._tuner_preset_names().items()
                if code in self._device.tuner_preset_codes
            ]
        heos = self._device.heos
        if self._zone.is_main and heos is not None:
            candidates += [
                BrowseMedia(
                    media_class=MediaClass.CHANNEL,
                    media_content_id=f"heos_favorite/{number}",
                    media_content_type=MediaType.CHANNEL,
                    title=name,
                    can_play=True,
                    can_expand=False,
                )
                for number, name in enumerate(heos.favorites, start=1)
            ]
        if query.media_filter_classes:
            candidates = [
                item for item in candidates if item.media_class in query.media_filter_classes
            ]

        def rank(item: BrowseMedia) -> int | None:
            title = item.title.casefold()
            if not wanted:
                return None
            if title == wanted:
                return 0
            if title.startswith(wanted):
                return 1
            return 2 if wanted in title else None

        ranked = [(rank(item), index, item) for index, item in enumerate(candidates)]
        found = sorted((r, i, item) for r, i, item in ranked if r is not None)
        own = [item for r, _, item in found if r < 2]
        partial = [item for r, _, item in found if r == 2]
        linked = await self._async_search_linked(query) if wanted else []
        return SearchMedia(result=[*own, *linked, *partial])

    async def _async_search_linked(self, query: SearchMediaQuery) -> list[BrowseMedia]:
        """What the linked players that can search find, with ids that lead back here.

        Only players on inputs this zone offers; a player that fails or takes
        too long is left out rather than failing the search.
        """

        targets: list[tuple[str, MediaPlayerEntity]] = []
        component = self.hass.data[MEDIA_PLAYER_COMPONENT]
        for code, link in linked_players.links(self._entry_options).items():
            source = choices.source_display(self._device.discovery, self._entry_options, code)
            if source not in (self.source_list or []) or any(
                entity.entity_id == link.entity_id for _, entity in targets
            ):
                continue
            entity = component.get_entity(link.entity_id)
            if entity is not None and entity.supported_features & MediaPlayerEntityFeature.SEARCH_MEDIA:
                targets.append((code, entity))

        async def search(entity: MediaPlayerEntity) -> SearchMedia | None:
            try:
                async with asyncio.timeout(LINKED_SEARCH_TIMEOUT):
                    result = await entity.async_search_media(query)
            except Exception as err:  # noqa: BLE001 -- another integration's player
                _LOGGER.debug("Search on %s failed: %s", entity.entity_id, err)
                return None
            return result if isinstance(result, SearchMedia) else None

        results = await asyncio.gather(*(search(entity) for _, entity in targets))
        return [
            self._wrap_linked(code, item)
            for (code, _), result in zip(targets, results, strict=True)
            if result is not None
            for item in result.result
        ]

    @receiver_action
    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """A quick select, a source, a linked player's media, or a URL (also TTS)."""

        if not kwargs.get(ATTR_MEDIA_ANNOUNCE):
            # Something to play during a fade before off: the zone stays on.
            self._stop_fading_off()
        if media_id.startswith(_LINKED):
            await self._async_play_linked(media_type, media_id, kwargs)
            return
        if (
            kwargs.get(ATTR_MEDIA_ANNOUNCE)
            and self._zone.is_main
            and self._device.can_play_url
            and not media_id.startswith((_QUICK_SELECT, _SOURCE, _TUNER_PRESET, *heos_media.PREFIXES))
        ):
            await self._async_announce(media_id, kwargs.get(ATTR_MEDIA_EXTRA) or {})
            return
        media_id = self._named_media(str(media_type), media_id)
        await self._ensure_on()
        if media_id.startswith(heos_media.PREFIXES):
            heos = self._device.heos if self._zone.is_main else None
            if heos is None:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="heos_unavailable",
                    translation_placeholders={"model": self._model},
                )
            await heos_media.async_play(heos, media_id, kwargs.get(ATTR_MEDIA_ENQUEUE))
            return
        if media_id.startswith(_QUICK_SELECT):
            number = media_id[len(_QUICK_SELECT):]
            if not number.isdigit() or int(number) not in self._quick_select_numbers():
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="unknown_quick_select",
                    translation_placeholders={"number": number, "model": self._model},
                )
            await self._device.async_select_quick_select(int(number), self._zone.id)
            return
        if media_id.startswith(_SOURCE):
            await self._device.async_select_source(self._zone.id, media_id[len(_SOURCE):])
            return
        if media_id.startswith(_TUNER_PRESET):
            code = media_id[len(_TUNER_PRESET):]
            if not self._has_tuner_presets or code not in self._device.tuner_preset_codes:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="unknown_tuner_preset",
                    translation_placeholders={
                        "preset": code,
                        "model": self._device.discovery.device.model_name or "receiver",
                    },
                )
            await self._device.async_tuner_preset(self._zone.id, code)
            return
        if not self._device.can_play_url:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="play_url_unsupported",
                translation_placeholders={"model": self._model},
            )
        if not self._zone.is_main:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="play_url_main_zone",
                translation_placeholders={"model": self._model},
            )
        if self._device.heos is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="heos_unavailable",
                translation_placeholders={"model": self._model},
            )
        if media_source.is_media_source_id(media_id):
            item = await media_source.async_resolve_media(self.hass, media_id, self.entity_id)
            media_id = item.url
        await self._async_play_url(media_id)

    async def _async_play_url(self, url: str) -> None:
        """Play a web address over HEOS; one with a control character is refused."""

        url = async_process_play_media_url(self.hass, url)
        if not sendable_url(url):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="play_url_invalid",
                translation_placeholders={"model": self._model},
            )
        await self._device.async_play_url(url)

    @receiver_action
    async def async_clear_playlist(self) -> None:
        """Empty the HEOS queue."""

        await self._heos_call(lambda heos: heos.async_clear_queue())

    async def async_get_queue(self) -> list[dict[str, Any]]:
        """The HEOS queue (denonavr_plus.get_queue)."""

        result: list[dict[str, Any]] = []

        async def read(heos: HeosClient) -> None:
            result.extend(await heos.async_get_queue())

        await self._heos_call(read)
        return result

    async def async_remove_from_queue(self, queue_ids: list[int]) -> None:
        await self._heos_call(lambda heos: heos.async_remove_from_queue(queue_ids))

    async def async_move_queue_item(self, queue_ids: list[int], destination: int) -> None:
        await self._heos_call(lambda heos: heos.async_move_queue_item(queue_ids, destination))

    async def _heos_call(self, call: Callable[[HeosClient], Awaitable[None]]) -> None:
        """A HEOS command of the main zone, with its failures as translated errors."""

        if not self._zone.is_main:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="heos_main_zone",
                translation_placeholders={"model": self._model},
            )
        heos = self._device.heos
        if heos is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="heos_unavailable",
                translation_placeholders={"model": self._model},
            )
        try:
            await call(heos)
        except (HeosCommandError, ConnectionError, TimeoutError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="heos_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    def _named_media(self, media_type: str, media_id: str) -> str:
        """A favorite or a quick select by name or number, as the HEOS integration takes them.

        `media_content_type: favorite` with `media_content_id: Bayern 3` (or
        `2`), and `quick_select` with `Kino` (or `1`), become the browser's ids.
        """

        if media_type == "favorite":
            heos = self._device.heos
            favorites = heos.favorites if heos is not None else []
            number = int(media_id) if media_id.isdigit() else (
                favorites.index(media_id) + 1 if media_id in favorites else None
            )
            if number is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="unknown_favorite",
                    translation_placeholders={"favorite": media_id},
                )
            return f"heos_favorite/{number}"
        if media_type == "queue" and media_id.isdigit():
            return f"heos_queue/{media_id}"
        if media_type == "quick_select" and not media_id.startswith(_QUICK_SELECT):
            names = {name: number for number, name in self._quick_select_numbers().items()}
            number = int(media_id) if media_id.isdigit() else names.get(media_id)
            return f"{_QUICK_SELECT}{number if number is not None else media_id}"
        return media_id
