"""The Denon AVR Plus integration.

Sets up a single receiver from a config entry: it discovers the device over
HTTP, starts the telnet push transport, and forwards the platforms. The
coordinator (stored as the entry runtime data) owns the device connection.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType

from . import (
    activities,
    chime,
    choices,
    entity_groups,
    entity_plan,
    empty_room,
    idle_off,
    input_volume,
    layout_repair,
    markers,
    linked_players,
    ma_setup,
    move,
    quiet,
    setup_report,
    sound_rules,
    tv_follow,
    zone_rooms,
    zone_sources,
)
from .avr.profile import load_profile
from .const import (
    CHANNEL_DISTANCE_MARKER,
    CHANNEL_TRIM_MARKER,
    CONF_HOST,
    CONF_PORT,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import (
    DenonAvrConfigEntry,
    DenonAvrCoordinator,
    connection_options,
    snapshot_store,
)
from .receiver_test import command_results
from .receiver_test.capability_results import CapabilityResults, async_run_pending
from .entity import ZONE_DEVICES
from .migrations import async_migrate_entry as async_migrate_entry  # Home Assistant looks it up here
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

#: Seconds the reported speakers stay the same before the channels follow.
SPEAKERS_SETTLE = 3.0

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions, once, so they exist even before an entry loads."""

    async_setup_services(hass)
    # The chime before announcements, served for the receiver to fetch.
    await chime.async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> bool:
    """Set up Denon AVR from a config entry."""

    host = entry.data[CONF_HOST]
    # Warm the protocol profile cache off the event loop so constructing the
    # device (which reads the bundled profile) does no blocking I/O in the loop.
    await hass.async_add_executor_job(load_profile)
    coordinator = DenonAvrCoordinator(hass, entry, host)

    # async_setup starts the telnet transport; if anything after that fails we
    # must stop it, otherwise the reconnecting task would leak (unload is not
    # called for a failed setup and runtime_data is never assigned).
    started = time.monotonic()
    try:
        await coordinator.async_setup()
        first_refresh = time.monotonic()
        await coordinator.async_config_entry_first_refresh()
        _took(coordinator, "first_refresh", first_refresh)
    except ConnectionError as err:
        await coordinator.async_shutdown()
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_reach",
            translation_placeholders={"host": host, "error": str(err)},
        ) from err
    except Exception:
        await coordinator.async_shutdown()
        raise

    entry.runtime_data = coordinator
    coordinator.quiet = quiet.QuietMode(hass, entry)
    # Entries created before the port was stored learn it at their first setup,
    # so later setups never have to guess it again.
    port = coordinator.device.http_port
    if port is not None and entry.data.get(CONF_PORT) != port:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_PORT: port})
    # Register the main receiver device up front so the logical sub-devices
    # (Audio/Video/Speakers/…) can link to it by id via `via_device_id`; the old
    # `via_device` identifier tuple is deprecated (removed in HA 2027.8.0).
    _register_main_device(hass, entry, coordinator)
    # What the setup flow left for the first start, into the markers.
    coordinator.markers.async_take_pending(hass, entry)
    coordinator.shown_zones = _shown_zones(entry, coordinator)
    coordinator.activity_zones = activities.zones_with_activities(dict(entry.options))
    coordinator.quiet_switch = quiet.configured(dict(entry.options))
    _remove_hidden_zones(hass, entry, coordinator)
    if not coordinator.started_offline:
        # Before the entities: Zone 2's input list is what they show.
        zone_sources.async_preselect(hass, entry)
    platforms = time.monotonic()
    await hass.config_entries.async_forward_entry_setups(entry, _platforms(coordinator))
    # Next to Home Assistant's own setup time, which also counts the waits
    # for other integrations starting at the same time.
    _took(coordinator, "platforms", platforms)
    _took(coordinator, "entry_setup", started)
    # Entities the options leave out go, those of a capability not reported
    # at this start stay (entity_plan.py).
    entity_plan.async_remove_unplanned(hass, entry, coordinator)
    coordinator.platforms_ready.set()
    # Renamed and removed linked players, following one, keeping it at full volume.
    entry.async_on_unload(linked_players.LinkedPlayers(hass, entry).async_start())
    # Music Assistant loaded, but no player linked to the network input: a repair.
    entry.async_on_unload(ma_setup.async_start(hass, entry))
    # Zones that turn off after their linked player has been quiet a while.
    entry.async_on_unload(idle_off.IdleOff(hass, entry).async_start())
    # Zones that turn off when their room has been empty a while, where set.
    entry.async_on_unload(empty_room.EmptyRoom(hass, entry).async_start())
    # The main zone on and off with the TV, where an input is set for it.
    entry.async_on_unload(tv_follow.TvFollow(hass, entry).async_start())
    # Each input's volume comes back when a zone switches to it, where set.
    entry.async_on_unload(input_volume.InputVolume(hass, entry).async_start())
    # Quiet mode: a lower limit and clearer speech while chosen entities are on.
    entry.async_on_unload(coordinator.quiet.async_start())
    # The main zone's sound mode by the kind of signal, where chosen.
    entry.async_on_unload(sound_rules.SoundRules(hass, entry).async_start())
    # The setup report kept, and what changed while no one watched (114).
    entry.async_on_unload(setup_report.SetupWatch(hass, entry).async_start())
    # An activity's own highest volume, while it runs.
    entry.async_on_unload(activities.ActivityLimit(coordinator).async_start())
    _apply_channel_defaults(hass, entry, coordinator)
    entry.async_on_unload(_follow_speakers(hass, entry, coordinator))
    if not coordinator.started_offline:
        entity_groups.async_apply(
            hass, entry, coordinator.device.discovery.configured_channels
        )
    # Before the sub-devices follow: the receiver's room may come from its
    # own name for the main zone.
    zone_rooms.async_take_receiver_rooms(hass, entry, coordinator)
    _sub_devices_follow_room(hass, entry, coordinator)
    if not coordinator.started_offline:
        # Started from the stored data, the entry reloads once the receiver
        # answers; its generation is read then.
        coordinator.capabilities.async_update_issues(coordinator.device.discovery.device)
    if coordinator.markers.get(markers.MOVE_PENDING):
        # Taking another integration's entry over, chosen when the receiver
        # was added; the reload after it runs what else is pending. It starts
        # once this setup has finished, which the reload would otherwise cut.
        started = False

        @callback
        def _start_move() -> None:
            nonlocal started
            if entry.state is ConfigEntryState.LOADED and not started:
                started = True
                # Not at once: the setup that is ending would see the reload.
                hass.async_create_background_task(
                    move.async_run_pending(hass, entry), "denonavr_plus move", eager_start=False
                )

        entry.async_on_unload(entry.async_on_state_change(_start_move))
        entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
        return True
    move.async_update_issue(hass, entry)
    # Once the HEOS connection knows the receiver's player (a few seconds).
    hass.async_create_background_task(
        move.async_update_heos_issue(hass, entry), "denonavr_plus heos repair", eager_start=False
    )
    pending = coordinator.markers.get(markers.CHECK_PENDING) or coordinator.markers.get(
        markers.TEST_PENDING
    )
    if pending and not coordinator.started_offline:
        entry.async_create_background_task(
            hass, _async_run_pending(hass, entry), "denonavr_plus capability check"
        )
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
    return True


async def _async_run_pending(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """What was chosen when the receiver was added: the check, then the command test."""

    # Not before the check after the start: a reload there would cut it off
    # and run it again from the beginning (the entry's tasks end with it).
    await entry.runtime_data.start_settled.wait()
    pending = entry.runtime_data.markers
    test = bool(pending.get(markers.TEST_PENDING))
    if pending.get(markers.CHECK_PENDING):
        # With the test after it, the pointer to GitHub comes once, after both.
        await async_run_pending(hass, entry, report=not test)
    if test and not pending.get(markers.CHECK_PENDING):
        await command_results.async_run_pending(hass, entry)


def _took(coordinator: DenonAvrCoordinator, name: str, started: float) -> None:
    """Note a setup phase in milliseconds for the diagnostics."""

    coordinator.device.setup_timings[name] = round((time.monotonic() - started) * 1000)


def _platforms(coordinator: DenonAvrCoordinator) -> list[Platform]:
    """All platforms, or only the media players when started without the receiver.

    The other entities need what only the receiver can tell; they keep their
    registry entries and come back with the reload once it answers.
    """

    return [Platform.MEDIA_PLAYER] if coordinator.started_offline else PLATFORMS


async def async_remove_entry(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """Remove the kept discovery, capability check and command test with the entry."""

    await snapshot_store(hass, entry.entry_id).async_remove()
    results = CapabilityResults(hass, entry.entry_id)
    await results.async_remove()
    results.async_delete_issues()
    await command_results.CommandTestResults(hass, entry.entry_id, results.lock).async_remove()
    await move.store(hass, entry.entry_id).async_remove()
    await markers.async_remove(hass, entry.entry_id)
    ma_setup.async_remove(hass, entry.entry_id)
    for issue in (move.ISSUE_AVAILABLE, move.ISSUE_HEOS, move.ISSUE_CHECK):
        ir.async_delete_issue(hass, DOMAIN, f"{issue}_{entry.entry_id}")
    ir.async_delete_issue(hass, DOMAIN, zone_sources.issue_id(entry.entry_id))
    ir.async_delete_issue(hass, DOMAIN, f"app_control_off_{entry.entry_id}")
    ir.async_delete_issue(hass, DOMAIN, linked_players.issue_id(entry.entry_id))
    ir.async_delete_issue(hass, DOMAIN, layout_repair.issue_id(entry.entry_id))
    ir.async_delete_issue(hass, DOMAIN, setup_report.issue_id(entry.entry_id))


def _shown_zones(entry: DenonAvrConfigEntry, coordinator: DenonAvrCoordinator) -> frozenset[str]:
    options = dict(entry.options)
    return frozenset(
        zone.id
        for zone in coordinator.device.discovery.zones
        if choices.zone_enabled(options, zone.id)
    )


def _remove_hidden_zones(
    hass: HomeAssistant, entry: DenonAvrConfigEntry, coordinator: DenonAvrCoordinator
) -> None:
    """Remove the devices of zones the options leave out, with what is on them.

    Their entities on the receiver's own device (its volume, its source)
    go with the plan (entity_plan.async_remove_unplanned).
    """

    hidden = {
        zone.id for zone in coordinator.device.discovery.zones
    } - coordinator.shown_zones
    if not hidden:
        return
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if any(
            domain == DOMAIN and value.endswith(tuple(f"_{zone}" for zone in hidden))
            for domain, value in device.identifiers
        ):
            devices.async_remove_device(device.id)


async def _async_entry_updated(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """Options changed: entity groups, and a reload for other zones or connection.

    The entities read the source, sound mode and volume options when they
    need them, so only a change of zones (entities created or removed) or of
    the connection (poll, HEOS, setup reads) needs a reload.
    """

    coordinator = entry.runtime_data
    if not coordinator.started_offline:
        entity_groups.async_apply(
            hass, entry, coordinator.device.discovery.configured_channels
        )
        _music_follows_link(hass, entry, coordinator)
    ma_setup.async_update_issue(hass, entry)
    if (
        _shown_zones(entry, coordinator) != coordinator.shown_zones
        or connection_options(entry) != coordinator.connection
        # An activity select comes or goes with a zone's first or last activity.
        or activities.zones_with_activities(dict(entry.options)) != coordinator.activity_zones
        # The Quiet mode switch comes or goes with quiet mode's first or last zone.
        or quiet.configured(dict(entry.options)) != coordinator.quiet_switch
    ):
        hass.config_entries.async_schedule_reload(entry.entry_id)
        return
    coordinator.async_update_listeners()


#: The receiver's entities for Music Assistant (music_zone.py), shown with a link.
_MUSIC_KEYS = ("_select_music_zone", "_number_music_volume")


@callback
def _music_follows_link(
    hass: HomeAssistant, entry: DenonAvrConfigEntry, coordinator: DenonAvrCoordinator
) -> None:
    """A player linked to the network input shows the Network music switches.

    They start hidden without one (linked_players.network_linked). Only those the
    integration hid come back; one the user switched off stays off.
    """

    if not linked_players.network_linked(coordinator):
        return
    registry = er.async_get(hass)
    for regentry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            regentry.unique_id.endswith(_MUSIC_KEYS)
            or (regentry.domain == "switch" and "_switch_music_" in regentry.unique_id)
        ) and regentry.disabled_by is er.RegistryEntryDisabler.INTEGRATION:
            registry.async_update_entity(regentry.entity_id, disabled_by=None)


def _register_main_device(
    hass: HomeAssistant,
    entry: DenonAvrConfigEntry,
    coordinator: DenonAvrCoordinator,
) -> None:
    """Create/refresh the main receiver device and record its registry id."""

    device = coordinator.device.discovery.device
    connections = set()
    if device.mac_address:
        connections.add((CONNECTION_NETWORK_MAC, device.mac_address))
    entry_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        connections=connections,
        identifiers={(DOMAIN, coordinator.device.identifier)},
        manufacturer=device.manufacturer or "Denon",
        model=device.model_name,
        model_id=device.interface_text,
        name=device.model_name or "Denon AVR",
        sw_version=device.firmware_text,
        # The HEOS network module, as the entities show it (hardware_type is
        # the protocol family, avr-x-2016, and stays in the diagnostics).
        hw_version=device.network_module_version,
        serial_number=device.serial_number,
        configuration_url=coordinator.device.setup_url,
    )
    coordinator.main_device_id = entry_device.id


def _sub_devices_follow_room(
    hass: HomeAssistant,
    entry: DenonAvrConfigEntry,
    coordinator: DenonAvrCoordinator,
) -> None:
    """Keep Audio, Video, Speakers and the other sub-devices in the receiver's room.

    A sub-device without a room, or in the room the receiver just left, moves
    with the receiver. One the user put in another room stays there.
    Otherwise their entities would be missing from the room's area. The zone
    devices are left alone: zone 2 plays in a room of its own.
    """

    registry = dr.async_get(hass)
    main_id = coordinator.main_device_id
    if main_id is None:
        return

    @callback
    def follow(previous_area: str | None) -> None:
        main = registry.async_get(main_id)
        if main is None:
            return
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                device.via_device_id == main_id
                and not _is_zone_device(device)
                and device.area_id in (None, previous_area)
                and device.area_id != main.area_id
            ):
                registry.async_update_device(device.id, area_id=main.area_id)

    @callback
    def main_updated(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        data = event.data
        if data["action"] != "update" or data["device_id"] != main_id:
            return
        if "area_id" in data["changes"]:
            follow(data["changes"]["area_id"])

    follow(None)
    entry.async_on_unload(hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, main_updated))


def _is_zone_device(device: dr.DeviceEntry) -> bool:
    """Whether a sub-device is the device of zone 2 or zone 3."""

    return any(
        domain == DOMAIN and value.endswith(tuple(f"_{zone}" for zone in ZONE_DEVICES))
        for domain, value in device.identifiers
    )


def _follow_speakers(
    hass: HomeAssistant, entry: DenonAvrConfigEntry, coordinator: DenonAvrCoordinator
) -> CALLBACK_TYPE:
    """Apply the channel defaults again when the receiver reports other speakers.

    The speakers are asked again on a sound mode or input change, and the first
    start may have come from the stored data. An answer comes line by line, so
    the defaults follow only once the speakers stayed the same for
    SPEAKERS_SETTLE seconds, not on half an answer.
    """

    seen = set(coordinator.device.discovery.configured_channels)
    pending: CALLBACK_TYPE | None = None

    @callback
    def settled(_now: Any) -> None:
        nonlocal pending
        pending = None
        _apply_channel_defaults(hass, entry, coordinator)

    @callback
    def updated() -> None:
        nonlocal seen, pending
        configured = coordinator.device.discovery.configured_channels
        if configured == seen:
            return
        seen = set(configured)
        if pending is not None:
            pending()
        pending = async_call_later(hass, SPEAKERS_SETTLE, settled)

    remove = coordinator.async_add_listener(updated)

    @callback
    def stop() -> None:
        remove()
        if pending is not None:
            pending()

    return stop


def _apply_channel_defaults(
    hass: HomeAssistant,
    entry: DenonAvrConfigEntry,
    coordinator: DenonAvrCoordinator,
) -> None:
    """Keep the per channel entities in step with the speakers the receiver has.

    Home Assistant keeps entity registry entries across a remove/re-add (keyed by
    unique id), so `entity_registry_enabled_default` cannot retroactively disable
    already registered channels. The first time the speakers are known, the
    channels of speakers the receiver has not set up are disabled. Later, when
    the receiver reports other speakers (one set up or removed on the
    receiver), only the channels whose speaker changed follow: a removed one is
    disabled, one set up again is enabled if this integration disabled it. The
    speakers last applied are stored in the options; channels whose speaker
    did not change are never touched, so the user's own choices stick.
    """

    configured = coordinator.device.discovery.configured_channels
    if not configured:
        # Speaker configuration unknown; do not disable anything (safe fallback).
        return
    applied = coordinator.markers.get(markers.CHANNELS_APPLIED)
    if applied is not None and set(applied) == configured:
        return

    registry = er.async_get(hass)
    # The channels last applied; none the first time (migrations.py stores
    # them for entries from before they were kept).
    previous = set(applied) if applied is not None else None
    # Channel entities an entity group switched stay with the group.
    grouped = set(coordinator.markers.get(markers.GROUP_ENABLED, []))
    for marker in (CHANNEL_TRIM_MARKER, CHANNEL_DISTANCE_MARKER):
        channels = [
            (regentry, regentry.unique_id.split(marker)[-1])
            for regentry in er.async_entries_for_config_entry(registry, entry.entry_id)
            if marker in regentry.unique_id
        ]
        # They start hidden; one of a speaker set up again comes back only
        # when its kind is in use (one of a speaker the receiver kept is shown).
        in_use = any(
            regentry.disabled_by is None
            for regentry, code in channels
            if code in configured and (previous is None or code in previous)
        )
        for regentry, code in channels:
            removed = code not in configured and (previous is None or code in previous)
            added = (
                previous is not None and code in configured and code not in previous and in_use
            )
            if removed and regentry.disabled_by is None:
                registry.async_update_entity(
                    regentry.entity_id,
                    disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                )
            elif (
                added
                and regentry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
                and regentry.unique_id not in grouped
            ):
                registry.async_update_entity(regentry.entity_id, disabled_by=None)

    coordinator.markers.set(markers.CHANNELS_INITIALIZED, True)
    coordinator.markers.set(markers.CHANNELS_APPLIED, sorted(configured))


async def async_unload_entry(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> bool:
    """Unload a config entry and stop the telnet transport."""

    unloaded = await hass.config_entries.async_unload_platforms(
        entry, _platforms(entry.runtime_data)
    )
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded
