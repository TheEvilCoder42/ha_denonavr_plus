"""Switch platform for the Denon AVR Plus integration.

One switch is created per on/off feature control the receiver advertises (for
example Tone Control, Dynamic EQ, Loudness Management, Cinema EQ).

Each zone also gets a Music switch for Music Assistant and automations: on
switches the zone on and to the network input, off switches the zone off only
while it still plays the network, so it never ends a film.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from . import choices, clarity, linked_players, music_zone, quiet
from .avr.models import ZoneDescriptor
from .avr.profile import ControlSpec
from .const import DOMAIN
from .coordinator import DenonAvrConfigEntry, DenonAvrCoordinator
from .entity import DenonAvrEntity, add_planned, receiver_action, zone_device
from .setting_entity import ProfileControlEntity, SetupPageEntity


# Some switches write the setup interface, which takes one write at a time.
PARALLEL_UPDATES = 1

def planned(coordinator: DenonAvrCoordinator, options: dict[str, Any]) -> list[SwitchEntity]:
    """Create a switch for each supported on/off feature control.

    The plan of this platform (entity_plan.py): what is set up, and what a
    start compares once the receiver has answered everything. Builds the
    entities without side effects.
    """

    discovery = coordinator.device.discovery
    entities: list[SwitchEntity] = [
        DenonAvrSwitch(coordinator, spec)
        for spec in coordinator.device.profile.controls.values()
        if spec.kind == "onoff"
        and discovery.has_control(spec.scope, spec.feature, spec.id)
    ]
    # On/off video setup menu items (HDMI Control/CEC, ARC, TV audio switching,
    # power saving, smart menu, pass-through, OSD info), read/written over the
    # /ajax config API, on the Video sub-device. Only advertised items appear.
    video = coordinator.device.video_config
    if video.supported:
        entities.extend(
            DenonAvrSetupPageSwitch(coordinator, control)
            for control in video.controls()
            if control.get("kind") == "switch" and video.present(control["id"])
        )
    if coordinator.device.network_source is not None:
        entities.extend(
            DenonAvrMusicSwitch(coordinator, zone)
            for zone in discovery.zones
            if choices.zone_enabled(options, zone.id)
        )
    if music_zone.offered(coordinator, options):
        entities.append(DenonAvrMusicZonesSwitch(coordinator))
        entities.append(DenonAvrMusicMuteSwitch(coordinator))
    if clarity.controls(coordinator.device):
        entities.append(DenonAvrSpeechClaritySwitch(coordinator))
    if quiet.configured(options):
        entities.append(DenonAvrQuietSwitch(coordinator))
    return entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DenonAvrConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the planned entities."""

    coordinator = entry.runtime_data
    async_add_entities(add_planned(coordinator, Platform.SWITCH, planned(coordinator, dict(entry.options))))

class _Before(ExtraStoredData):
    """The values speech clarity changed, kept over a restart."""

    def __init__(self, before: dict[str, Any] | None) -> None:
        self.before = before

    def as_dict(self) -> dict[str, Any]:
        return {"before": self.before}


class DenonAvrSpeechClaritySwitch(DenonAvrEntity, RestoreEntity, SwitchEntity):
    """Speech clarity (clarity.py): on raises speech, off puts back what it changed."""

    def __init__(self, coordinator: DenonAvrCoordinator) -> None:
        super().__init__(coordinator, "switch_speech_clarity")
        self._attr_translation_key = "speech_clarity"
        self._before: dict[str, Any] | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (stored := await self.async_get_last_extra_data()) is not None:
            before = stored.as_dict().get("before")
            self._before = before if isinstance(before, dict) else None

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        return _Before(self._before)

    @property
    def is_on(self) -> bool:
        return self._before is not None

    @receiver_action
    async def async_turn_on(self, **kwargs: Any) -> None:
        # Again while on tries what a refusal left out; what it changed
        # first keeps its value to put back.
        if self._before is None:
            self._before = {}
        try:
            await clarity.async_turn_on(self._device, self._before)
        finally:
            # On even after a refusal: off puts back what did change.
            self.async_write_ha_state()

    @receiver_action
    async def async_turn_off(self, **kwargs: Any) -> None:
        before = dict(self._before or {})
        try:
            await clarity.async_turn_off(self._device, before)
        finally:
            # Off once everything is back; what was refused stays to put back.
            self._before = before or None
            self.async_write_ha_state()


class DenonAvrQuietSwitch(DenonAvrEntity, RestoreEntity, SwitchEntity):
    """Quiet mode (quiet.py): on by hand, or while a chosen entity is on.

    Its state is whether quiet mode holds; the attributes say whether it was
    switched on by hand and which entities hold it. Off by hand while an
    entity still holds it is refused with their names. Works in Home
    Assistant alone, so it stays available without the receiver.
    """

    def __init__(self, coordinator: DenonAvrCoordinator) -> None:
        super().__init__(coordinator, "switch_quiet_mode")
        self._attr_translation_key = "quiet_mode"

    @property
    def _quiet(self) -> quiet.QuietMode:
        mode = self.coordinator.quiet
        assert mode is not None  # set before the platforms
        return mode

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.attributes.get("manual"):
            self._quiet.set_manual(True)

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self._quiet.active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"manual": self._quiet.manual, "held_by": list(self._quiet.reasons)}

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._quiet.set_manual(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._quiet.set_manual(False)
        self.async_write_ha_state()
        if self._quiet.active:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="quiet_mode_held",
                translation_placeholders={
                    "entities": ", ".join(
                        state.name if (state := self.hass.states.get(entity)) else entity
                        for entity in self._quiet.reasons
                    )
                },
            )


class DenonAvrMusicSwitch(DenonAvrEntity, SwitchEntity):
    """Music from the network on a zone (package 20).

    On: the zone on and on the network input. Off: the zone off, but only
    while it plays the network; on another input (someone watches TV) it is
    left alone. Meant as the power control of a Music Assistant player.
    """

    def __init__(self, coordinator: DenonAvrCoordinator, zone: ZoneDescriptor) -> None:
        super().__init__(coordinator, f"switch_music_{zone.id}", sub_device=zone_device(zone))
        self._zone = zone
        self._attr_translation_key = "music"
        # Shown with a player linked to the network input (Music Assistant);
        # linking one later shows it then (_music_follows_link in __init__).
        self._attr_entity_registry_enabled_default = linked_players.network_linked(coordinator)

    @property
    def is_on(self) -> bool:
        return self.coordinator.device.plays_network(self._zone.id)

    @receiver_action
    async def async_turn_on(self, **kwargs: Any) -> None:
        await music_zone.async_zone_music_on(self.coordinator, self._zone.id, self._entry_options)

    @receiver_action
    async def async_turn_off(self, **kwargs: Any) -> None:
        await music_zone.async_zone_music_off(self.coordinator, self._zone.id)


class DenonAvrMusicZonesSwitch(DenonAvrEntity, SwitchEntity):
    """Music from the network in the zones *Music plays in* chooses (music_zone.py).

    The receiver's power control for Music Assistant: on puts the chosen
    zones on the network input, off switches off those still playing it.
    """

    def __init__(self, coordinator: DenonAvrCoordinator) -> None:
        super().__init__(coordinator, "switch_music_zones")
        self._attr_translation_key = "music_zones"
        self._attr_entity_registry_enabled_default = linked_players.network_linked(coordinator)

    @property
    def is_on(self) -> bool:
        return music_zone.is_on(self.coordinator, self._entry_options)

    @receiver_action
    async def async_turn_on(self, **kwargs: Any) -> None:
        await music_zone.async_turn_on(self.coordinator, self._entry_options)

    @receiver_action
    async def async_turn_off(self, **kwargs: Any) -> None:
        await music_zone.async_turn_off(self.coordinator, self._entry_options)


class DenonAvrMusicMuteSwitch(DenonAvrEntity, SwitchEntity):
    """Mutes the zones *Music plays in* chooses: Music Assistant's mute control."""

    def __init__(self, coordinator: DenonAvrCoordinator) -> None:
        super().__init__(coordinator, "switch_music_muted")
        self._attr_translation_key = "music_muted"
        self._attr_entity_registry_enabled_default = linked_players.network_linked(coordinator)

    @property
    def is_on(self) -> bool:
        return music_zone.muted(self.coordinator, self._entry_options)

    @receiver_action
    async def async_turn_on(self, **kwargs: Any) -> None:
        await music_zone.async_mute(self.coordinator, self._entry_options, True)

    @receiver_action
    async def async_turn_off(self, **kwargs: Any) -> None:
        await music_zone.async_mute(self.coordinator, self._entry_options, False)


class DenonAvrSwitch(ProfileControlEntity, SwitchEntity):
    """A switch backed by a profile on/off control."""

    def __init__(self, coordinator: DenonAvrCoordinator, spec: ControlSpec) -> None:
        super().__init__(coordinator, spec, "switch")

    @property
    def is_on(self) -> bool:
        # Treat a not-yet-reported value as off so every toggle renders as a
        # single slider for a consistent look. A switch left at "unknown"
        # otherwise shows as a split on/off pair, which looks inconsistent next
        # to the others. Disconnection is handled by the entity's availability,
        # not here, so this only affects a control the receiver has not (yet)
        # reported a value for (e.g. auto lip sync with no active video source).
        return bool(self.coordinator.data.values.get(self._spec.id))

    @receiver_action
    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_write(True)

    @receiver_action
    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_write(False)


class DenonAvrSetupPageSwitch(SetupPageEntity, SwitchEntity):
    """An on/off item of the Video setup page (avr/setup_page.py).

    Its state comes from the receiver via the config API (device.video_config);
    availability, attributes and the refusal of a grayed item come from
    SetupPageEntity.
    """

    def __init__(self, coordinator: DenonAvrCoordinator, control: dict[str, Any]) -> None:
        super().__init__(coordinator, f"switch_{control['id']}", control["id"])
        self._on = control["on"]
        self._off = control["off"]

    @property
    def is_on(self) -> bool:
        return bool(self._page.value(self._id) == self._on)

    @receiver_action
    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_write(self._on)

    @receiver_action
    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_write(self._off)
