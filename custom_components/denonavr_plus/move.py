"""Moving a receiver over from other Denon integrations, and back.

From the official Denon AVR Network Receivers integration (`denonavr`) or
from Denon AVR (`denon_avr`, LaserGuruGuy), whose entry for the same
receiver is found by its address, MAC or serial number:

1. The old entry is disabled (the receiver takes one telnet session).
2. Each old entity with a counterpart here is handed over with
   `async_update_entity_platform`: it keeps its entity id, name, area and
   history, and is from then on this integration's entity. The counterpart
   that this integration had created is removed first.
   - `denon_avr` used the same unique ids, so the counterparts are found by
     them; `denonavr` has only media players (`<id>-Main`, `-Zone2`,
     `-Zone3`).
3. The receiver's device here takes the area and the name of the old device
   (the user's, or else the receiver's friendly name), unless it has its
   own: entities usually follow the area of their device, are found by it in
   voice commands, and the players show its name.
4. From `denonavr`, the volume scale option of the official integration is
   switched on, so `volume_set` levels sound the same, and a zone that was
   off there (its options `zone2`, `zone3`) is disabled here too.
5. What automations and scripts use that is not here any more is listed in
   a repair (move_check.py).

From the official Denon HEOS integration (`heos`, one entry for every HEOS
device in the home), the receiver's HEOS player: its unique id is the
receiver's HEOS player id, which the HEOS connection here learns after the
start. It is handed over to the main zone's media player when nothing else
took that over; when the official `denonavr` player did, the HEOS player is
disabled instead (an entity has one id), and the automations using its id
are listed with the id that replaces it. The `heos` entry is disabled only
when the receiver is its only device; otherwise it stays for the other HEOS
devices. HEOS takes several connections, so `heos` and this integration do
not disturb each other: this is tidying up, not a must.

Everything handed over is kept in .storage, so the move can be undone from
the options: this entry is disabled, the entities go back, the old entry is
enabled again.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.storage import Store

from . import markers
from .const import DOMAIN
from .helpers import UNDEFINED
from .move_check import Finding, Replacements, findings
from .volume import OPT_OFFICIAL_SCALE

if TYPE_CHECKING:
    from homeassistant.helpers.typing import UndefinedType

    from .coordinator import DenonAvrConfigEntry

_LOGGER = logging.getLogger(__name__)

OFFICIAL = "denonavr"
LASERGURUGUY = "denon_avr"
HEOS = "heos"
OLD_DOMAINS = (OFFICIAL, LASERGURUGUY)
#: How the old integrations are called (product names, the same in every language).
NAMES = {OFFICIAL: "Denon AVR Network Receivers", LASERGURUGUY: "Denon AVR", HEOS: "Denon HEOS"}
#: How long the pending HEOS part waits for the HEOS connection's player id.
HEOS_WAIT = 30.0

#: Entry option: the old entries to take over at the next setup (chosen when
#: the receiver was added; the old entries are disabled already).
OPT_MOVE_PENDING = markers.MOVE_PENDING
#: Entries whose pending move runs now (async_run_pending).
_RUNNING: set[str] = set()
ISSUE_AVAILABLE = "move_available"
ISSUE_HEOS = "move_heos_available"
ISSUE_CHECK = "move_check"

#: The official integration's zones and the keys of the media players here.
_OFFICIAL_ZONES = {"Main": "media_player_main", "Zone2": "media_player_zone2", "Zone3": "media_player_zone3"}
#: The official integration's options that switch a zone on (default off).
_OFFICIAL_ZONE_OPTIONS = {"zone2": "media_player_zone2", "zone3": "media_player_zone3"}
#: Keys of the entities that replace attributes and sound modes of `denonavr`.
_SOUND_MODE_SENSOR = "sensor_sound_mode"
_DYNAMIC_EQ_SWITCH = "switch_dynamic_eq"
_SOUND_MODE_GROUP = "select_sound_mode_group"
_STORE_VERSION = 1


def store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, _STORE_VERSION, f"{DOMAIN}.{entry_id}.move")


@dataclass
class Moved:
    """What a move handed over, enough to hand it back."""

    domain: str
    entry_id: str
    title: str
    entities: list[dict[str, Any]] = field(default_factory=list)
    official_scale: bool = False
    #: Zone devices disabled because the zone was off in `denonavr`.
    disabled_devices: list[str] = field(default_factory=list)
    #: Entities the move disabled (a HEOS player); enabled again on undo.
    disabled_entities: list[str] = field(default_factory=list)
    #: Entities not handed over, whose id the main zone's media player replaces.
    left_behind: list[str] = field(default_factory=list)
    #: The old entry was disabled by the move (`heos`: the receiver its only device).
    entry_disabled: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "entry_id": self.entry_id,
            "title": self.title,
            "entities": self.entities,
            "official_scale": self.official_scale,
            "disabled_devices": self.disabled_devices,
            "disabled_entities": self.disabled_entities,
            "left_behind": self.left_behind,
            "entry_disabled": self.entry_disabled,
        }

    @classmethod
    def from_dict(cls, record: dict[str, Any]) -> Moved:
        return cls(
            domain=record["domain"],
            entry_id=record["entry_id"],
            title=record["title"],
            entities=list(record["entities"]),
            official_scale=bool(record.get("official_scale")),
            disabled_devices=list(record.get("disabled_devices", [])),
            disabled_entities=list(record.get("disabled_entities", [])),
            left_behind=list(record.get("left_behind", [])),
            entry_disabled=bool(record.get("entry_disabled", True)),
        )


# Finding the old entries -----------------------------------------------------


def old_entries(
    hass: HomeAssistant, host: str | None, mac: str | None, serial: str | None
) -> list[ConfigEntry]:
    """The other integrations' entries for this receiver."""

    mac = format_mac(mac) if mac else None
    found = []
    for domain in OLD_DOMAINS:
        for entry in hass.config_entries.async_entries(domain):
            unique_id = (entry.unique_id or "").lower()
            if (
                (host and entry.data.get(CONF_HOST) == host)
                or (mac and unique_id == mac)
                or (serial and unique_id.endswith(f"-{serial.lower()}"))
            ):
                found.append(entry)
    return found


def running_old_entries(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> list[ConfigEntry]:
    """Old entries for this entry's receiver that are not disabled."""

    device = entry.runtime_data.device.discovery.device
    return [
        old
        for old in old_entries(
            hass, entry.data.get(CONF_HOST), device.mac_address, device.serial_number
        )
        if old.disabled_by is None
    ]


async def async_disable(hass: HomeAssistant, old: ConfigEntry) -> None:
    """Disable an old entry (it unloads): the receiver has one telnet session."""

    if old.disabled_by is None:
        await hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)


# Handing over ----------------------------------------------------------------


def pairs(
    hass: HomeAssistant, entry: DenonAvrConfigEntry, old: ConfigEntry
) -> list[tuple[er.RegistryEntry, er.RegistryEntry]]:
    """(old entity, its counterpart here) for each old entity that has one."""

    registry = er.async_get(hass)
    ours = {
        (item.domain, _key(item.unique_id)): item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    found = []
    for item in er.async_entries_for_config_entry(registry, old.entry_id):
        if old.domain == LASERGURUGUY:
            key = _key(item.unique_id)
        else:
            zone = item.unique_id.rsplit("-", 1)[-1]
            key = _OFFICIAL_ZONES.get(zone, "") if item.domain == "media_player" else ""
        counterpart = ours.get((item.domain, key))
        if counterpart is not None:
            found.append((item, counterpart))
    return found


def _changed(now: str, new: str) -> str | UndefinedType:
    """The new unique id, or UNDEFINED when it stays the same.

    Home Assistant checks a new unique id against the entity's current
    platform, where an unchanged one is found as in use by the entity itself.
    """

    return UNDEFINED if new == now else new


def _key(unique_id: str) -> str:
    """The entity's key: the unique id without the receiver's identifier."""

    return unique_id.split("_", 1)[1] if "_" in unique_id else unique_id


async def async_move(
    hass: HomeAssistant, entry: DenonAvrConfigEntry, old: ConfigEntry, *, reload: bool = True
) -> Moved:
    """Hand the old entry's entities over to this entry; reload it afterwards.

    The handed-over entities load with the reload (`reload=False`: the
    caller reloads).
    """

    await async_disable(hass, old)
    registry = er.async_get(hass)
    moved = Moved(old.domain, old.entry_id, old.title)
    ours = {_key(item.unique_id): item for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    main = ours.get(_OFFICIAL_ZONES["Main"])
    devices = dr.async_get(hass)
    # Before the entities leave the old entry: they tell its zones.
    zones_off = _zones_off_there(hass, old, ours) if old.domain == OFFICIAL else []
    kept = await store(hass, entry.entry_id).async_load() or {}
    from_heos = _heos_handed(kept)
    for item, counterpart in pairs(hass, entry, old):
        if counterpart.entity_id in from_heos:
            # The HEOS player has the main zone already (moved before):
            # it keeps it, and this one's id is replaced by it.
            moved.left_behind.append(item.entity_id)
            continue
        if main is not None and counterpart.unique_id == main.unique_id:
            # The receiver's device: from the old device of the main zone's player.
            _carry_device(hass, item.device_id, main.device_id)
        elif item.area_id is None and (zone := devices.async_get(counterpart.device_id or "")):
            # Both old integrations put every zone's player on one device;
            # here a zone has its own. A player without a room of its own
            # showed in the old device's room: its zone's device takes that
            # room, unless it has one (Home Assistant lets a player without
            # a name of its own have no room of its own).
            old_device = devices.async_get(item.device_id or "")
            if old_device is not None and old_device.area_id and zone.area_id is None:
                devices.async_update_device(zone.id, area_id=old_device.area_id)
        moved.entities.append(
            {
                "entity_id": item.entity_id,
                "platform": item.platform,
                "unique_id": item.unique_id,
                "device_id": item.device_id,
                "our_unique_id": counterpart.unique_id,
            }
        )
        registry.async_remove(counterpart.entity_id)
        registry.async_update_entity_platform(
            item.entity_id,
            DOMAIN,
            new_config_entry_id=entry.entry_id,
            new_unique_id=_changed(item.unique_id, counterpart.unique_id),
            new_device_id=None,
        )
    earlier = [item for item in kept.get("moves", []) if item["entry_id"] == old.entry_id]
    if not moved.entities and not moved.left_behind and earlier and earlier[0].get("entities"):
        # Taken over already (a second run for the same entry): the record
        # of the first is what moving back needs.
        _LOGGER.debug("Entities of %s were taken over already", old.title)
        _done_pending(entry, old.entry_id)
        return Moved.from_dict(earlier[0])
    for device_id in zones_off:
        devices.async_update_device(device_id, disabled_by=dr.DeviceEntryDisabler.USER)
    moved.disabled_devices = zones_off
    _done_pending(entry, old.entry_id)
    if old.domain == OFFICIAL and not entry.options.get(OPT_OFFICIAL_SCALE):
        markers.update_options(hass, entry, changes={OPT_OFFICIAL_SCALE: True})
        moved.official_scale = True
    await _async_keep(hass, entry, moved, kept)
    _LOGGER.info(
        "Took over %s entities from %s (%s)", len(moved.entities), old.title, old.domain
    )
    if old.domain == OFFICIAL or moved.left_behind:
        await async_check_all(hass, entry)
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_AVAILABLE}_{entry.entry_id}")
    if reload:
        hass.config_entries.async_schedule_reload(entry.entry_id)
    return moved


def _done_pending(entry: DenonAvrConfigEntry, old_entry_id: str) -> None:
    if (coordinator := getattr(entry, "runtime_data", None)) is None:
        return
    pending = [item for item in coordinator.markers.get(OPT_MOVE_PENDING, []) if item != old_entry_id]
    if pending:
        coordinator.markers.set(OPT_MOVE_PENDING, pending)
    else:
        coordinator.markers.remove(OPT_MOVE_PENDING)


async def _async_keep(
    hass: HomeAssistant, entry: DenonAvrConfigEntry, moved: Moved, kept: dict[str, Any]
) -> None:
    moves = [item for item in kept.get("moves", []) if item["entry_id"] != moved.entry_id]
    await store(hass, entry.entry_id).async_save({"moves": [*moves, moved.as_dict()]})


# The HEOS player -------------------------------------------------------------


def heos_entry(hass: HomeAssistant) -> ConfigEntry | None:
    """The official HEOS integration's entry (one for all HEOS devices), if on."""

    return next(
        (item for item in hass.config_entries.async_entries(HEOS) if item.disabled_by is None),
        None,
    )


def heos_device(
    hass: HomeAssistant, heos: ConfigEntry, serial: str | None, name: str | None, pid: int | None = None
) -> dr.DeviceEntry | None:
    """The receiver's device in `heos`: by its player id, else serial number or name.

    The player id is certain; serial number (some models) and name are what
    the setup knows before the HEOS connection runs, good for an offer only.
    """

    devices = dr.async_get(hass)
    found = dr.async_entries_for_config_entry(devices, heos.entry_id)
    if pid is not None:
        return next((device for device in found if (HEOS, str(pid)) in device.identifiers), None)
    for device in found:
        if serial and (device.serial_number or "").casefold() == serial.casefold():
            return device
    named = [
        device
        for device in found
        if name
        and name.casefold() in {(device.name or "").casefold(), (device.name_by_user or "").casefold()}
    ]
    return named[0] if len(named) == 1 else None


def heos_player(hass: HomeAssistant, device: dr.DeviceEntry) -> er.RegistryEntry | None:
    """The `heos` media player on the receiver's device."""

    return next(
        (
            item
            for item in er.async_entries_for_device(er.async_get(hass), device.id, include_disabled_entities=True)
            if item.domain == "media_player" and item.platform == HEOS
        ),
        None,
    )


def heos_only_this_receiver(hass: HomeAssistant, heos: ConfigEntry, device: dr.DeviceEntry) -> bool:
    """The receiver is the only device of the `heos` entry: the entry can go."""

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), heos.entry_id)
    return all(item.id == device.id for item in devices)


async def _async_heos_pid(hass: HomeAssistant, entry_id: str, wait: float) -> int | None:
    """The receiver's HEOS player id, waiting a while for the HEOS connection.

    Read anew each time: a reload meanwhile makes a new device.
    """

    loop = asyncio.get_running_loop()
    end = loop.time() + wait
    while True:
        entry = hass.config_entries.async_get_entry(entry_id)
        coordinator = getattr(entry, "runtime_data", None)
        if coordinator is None or not coordinator.device.heos_enabled:
            return None
        pid: int | None = coordinator.device.heos_player_id
        if pid is not None or loop.time() >= end:
            return pid
        await asyncio.sleep(0.5)


def _heos_handed(kept: dict[str, Any]) -> set[str]:
    """The entities a HEOS move handed over to this integration."""

    return {
        item["entity_id"]
        for record in kept.get("moves", [])
        if record["domain"] == HEOS
        for item in record.get("entities", [])
    }


async def async_move_heos(
    hass: HomeAssistant, entry: DenonAvrConfigEntry, heos: ConfigEntry, *, reload: bool = True
) -> Moved | None:
    """Take the receiver's HEOS player over; None when there is nothing to take.

    A loaded entity cannot change its integration, and `heos` makes a new
    player for every HEOS device it finds whose entity is not in the
    registry. So the player is handed over to the main zone's media player
    only when the receiver is the `heos` entry's only device: the entry is
    disabled first, which unloads it. With other HEOS devices `heos` stays
    on and the player is disabled; so it is too when the official
    `denonavr` media player has the main zone already. The automations
    using a player left behind are listed with the id that replaces it.
    """

    registry = er.async_get(hass)
    kept = await store(hass, entry.entry_id).async_load() or {}
    if any(item["entry_id"] == heos.entry_id for item in kept.get("moves", [])):
        _done_pending(entry, heos.entry_id)
        return None
    if not entry.runtime_data.device.heos_enabled:
        # HEOS is off here: nothing to take its place.
        _done_pending(entry, heos.entry_id)
        return None
    pid = await _async_heos_pid(hass, entry.entry_id, HEOS_WAIT)
    _done_pending(entry, heos.entry_id)
    if pid is None:
        # Not up in time: the repair offers it once the player id is known.
        _LOGGER.info("The HEOS player of %s is not known yet; a repair offers the move", entry.title)
        return None
    found = heos_device(hass, heos, None, None, pid)
    player = heos_player(hass, found) if found is not None else None
    if found is None or player is None or player.disabled_by is not None:
        _LOGGER.info("No HEOS player of %s on in %s", entry.title, heos.title)
        return None
    ours = {_key(item.unique_id): item for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    main = ours.get(_OFFICIAL_ZONES["Main"])
    moved = Moved(HEOS, heos.entry_id, found.name_by_user or found.name or heos.title, entry_disabled=False)
    if main is not None:
        _carry_device(hass, found.id, main.device_id)
    taken = main is not None and main.entity_id in {
        item["entity_id"] for record in kept.get("moves", []) for item in record.get("entities", [])
    }
    if heos_only_this_receiver(hass, heos, found):
        await async_disable(hass, heos)
        moved.entry_disabled = True
    if moved.entry_disabled and main is not None and not taken:
        moved.entities.append(
            {
                "entity_id": player.entity_id,
                "platform": player.platform,
                "unique_id": player.unique_id,
                "device_id": player.device_id,
                "our_unique_id": main.unique_id,
            }
        )
        registry.async_remove(main.entity_id)
        registry.async_update_entity_platform(
            player.entity_id,
            DOMAIN,
            new_config_entry_id=entry.entry_id,
            new_unique_id=main.unique_id,
            new_device_id=None,
        )
    else:
        moved.left_behind.append(player.entity_id)
        if not moved.entry_disabled:
            # `heos` reloads by itself to drop it (its other speakers blink).
            registry.async_update_entity(player.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
            moved.disabled_entities.append(player.entity_id)
    await _async_keep(hass, entry, moved, kept)
    _LOGGER.info("Took the HEOS player %s of %s over", player.entity_id, entry.title)
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_HEOS}_{entry.entry_id}")
    await async_check_all(hass, entry)
    if reload:
        hass.config_entries.async_schedule_reload(entry.entry_id)
    return moved


def _carry_device(hass: HomeAssistant, old_device_id: str | None, our_device_id: str | None) -> None:
    """The old device's area and name, for the receiver's device here.

    Only where this one has none of its own. The name is the one the old
    device showed: the user's, or else its own. `denonavr` names the device
    after the receiver's friendly name (set in the HEOS app), this
    integration after the model; the players show the device's name.
    Kept when the move is undone: nothing the user saw disappears.
    """

    devices = dr.async_get(hass)
    old = devices.async_get(old_device_id or "")
    ours = devices.async_get(our_device_id or "")
    if old is None or ours is None:
        return
    changes: dict[str, Any] = {}
    if ours.area_id is None and old.area_id:
        changes["area_id"] = old.area_id
    shown = old.name_by_user or old.name
    if ours.name_by_user is None and shown and shown != ours.name:
        changes["name_by_user"] = shown
    if changes:
        devices.async_update_device(ours.id, **changes)


def _zones_off_there(
    hass: HomeAssistant, old: ConfigEntry, ours: dict[str, er.RegistryEntry]
) -> list[str]:
    """The zone devices here of zones `denonavr` had off, not disabled already.

    A zone is off there when its option is off; without the option
    (entries from before the options were made), when it has no entity
    there. `denonavr` removes the entities of zones that are off when it
    unloads, so for a loaded entry the option decides.
    """

    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    theirs = {item.unique_id.rsplit("-", 1)[-1] for item in er.async_entries_for_config_entry(registry, old.entry_id)}
    found = []
    for option, key in _OFFICIAL_ZONE_OPTIONS.items():
        zone = ours.get(key)
        on = bool(old.options[option]) if option in old.options else option.capitalize() in theirs
        if on or zone is None or zone.device_id is None:
            continue
        device = devices.async_get(zone.device_id)
        if device is None or device.disabled_by is not None:
            continue
        found.append(device.id)
    return found


async def async_run_pending(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """The move chosen when the receiver was added (the entities exist now).

    Not a task of the entry: the reload at the end would cancel it.
    """

    if entry.entry_id in _RUNNING:
        # One at a time: a reload while it runs starts the setup again, which
        # would start it a second time.
        return
    _RUNNING.add(entry.entry_id)
    try:
        pending = list(entry.runtime_data.markers.get(OPT_MOVE_PENDING, []))
        olds = [hass.config_entries.async_get_entry(entry_id) for entry_id in pending]
        # The receiver's own integrations first: whether the HEOS player is
        # handed over or disabled depends on them.
        for old in sorted((item for item in olds if item is not None), key=lambda item: item.domain == HEOS):
            if old.domain == HEOS:
                await async_move_heos(hass, entry, old, reload=False)
            else:
                await async_move(hass, entry, old, reload=False)
        # The entry's markers as they are now: a reload meanwhile made new ones.
        if entry.state is ConfigEntryState.LOADED:
            entry.runtime_data.markers.remove(OPT_MOVE_PENDING)
    except Exception:  # a background task must not raise
        _LOGGER.exception("Taking %s over failed", entry.title)
    finally:
        _RUNNING.discard(entry.entry_id)
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_moved(hass: HomeAssistant, entry_id: str) -> list[dict[str, Any]]:
    """The moves that can be undone."""

    kept = await store(hass, entry_id).async_load() or {}
    return list(kept.get("moves", []))


async def async_move_back(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """Undo every move: this entry off, the entities back, the old entries on."""

    moves = await async_moved(hass, entry.entry_id)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    # Zones it disabled, enabled before the entry goes off: they then follow
    # the entry when it is enabled again.
    for device_id in (device_id for move in moves for device_id in move.get("disabled_devices", [])):
        if devices.async_get(device_id) is not None:
            devices.async_update_device(device_id, disabled_by=None)
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    for move in moves:
        old = hass.config_entries.async_get_entry(move["entry_id"])
        if old is None:
            continue
        for item in move["entities"]:
            current = registry.async_get(item["entity_id"])
            if current is None or current.platform != DOMAIN:
                continue
            device_id = item["device_id"] if devices.async_get(item["device_id"] or "") else None
            registry.async_update_entity_platform(
                item["entity_id"],
                item["platform"],
                new_config_entry_id=old.entry_id,
                new_unique_id=_changed(current.unique_id, item["unique_id"]),
                new_device_id=device_id,
            )
        for entity_id in move.get("disabled_entities", []):
            current = registry.async_get(entity_id)
            if current is not None and current.disabled_by is er.RegistryEntryDisabler.USER:
                registry.async_update_entity(entity_id, disabled_by=None)
        if move.get("entry_disabled", True):
            await hass.config_entries.async_set_disabled_by(old.entry_id, None)
    if any(move.get("official_scale") for move in moves):
        markers.update_options(hass, entry, remove=(OPT_OFFICIAL_SCALE,))
    await store(hass, entry.entry_id).async_remove()
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_CHECK}_{entry.entry_id}")


# Offering it, and what to check afterwards ---------------------------------------


def async_update_issue(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """Offer the move while another integration runs this receiver too."""

    issue_id = f"{ISSUE_AVAILABLE}_{entry.entry_id}"
    running = running_old_entries(hass, entry)
    if not running:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_AVAILABLE,
        translation_placeholders={
            "title": running[0].title,
            "integration": NAMES[running[0].domain],
        },
        data={"entry_id": entry.entry_id, "old_entry_id": running[0].entry_id},
    )


#: How long the check for the HEOS repair waits for the HEOS player id.
HEOS_ISSUE_WAIT = 60.0


async def async_update_heos_issue(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
    """Offer the HEOS part while the receiver's own player in `heos` is on.

    Found by the player id only, once the HEOS connection knows it. Not a
    conflict (HEOS takes several connections): the receiver shows twice.
    Not offered once a HEOS move was done (its player may be enabled again
    on purpose), nor while the receiver's own integration still runs (that
    move comes first, it decides what becomes of the HEOS player).
    """

    issue_id = f"{ISSUE_HEOS}_{entry.entry_id}"
    heos = heos_entry(hass)
    pid = await _async_heos_pid(hass, entry.entry_id, HEOS_ISSUE_WAIT) if heos is not None else None
    found = heos_device(hass, heos, None, None, pid) if heos is not None and pid is not None else None
    player = heos_player(hass, found) if found is not None else None
    kept = await store(hass, entry.entry_id).async_load() or {}
    moved = any(record["domain"] == HEOS for record in kept.get("moves", []))
    if (
        heos is None
        or player is None
        or player.disabled_by is not None
        or moved
        or entry.state is not ConfigEntryState.LOADED
        or running_old_entries(hass, entry)
    ):
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_HEOS,
        translation_placeholders={"title": entry.title, "integration": NAMES[HEOS]},
        data={"entry_id": entry.entry_id, "old_entry_id": heos.entry_id},
    )


async def async_check_all(hass: HomeAssistant, entry: DenonAvrConfigEntry) -> list[Finding]:
    """List what automations and scripts use that is not here; a repair if any.

    Over every move kept: the move from `denonavr` and the HEOS one each
    leave something behind, and one repair lists both.
    """

    kept = await store(hass, entry.entry_id).async_load() or {}
    moves = [Moved.from_dict(record) for record in kept.get("moves", [])]
    found = findings(_configurations(hass), _replacements(hass, entry, moves))
    issue_id = f"{ISSUE_CHECK}_{entry.entry_id}"
    if not found:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return found
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_CHECK,
        translation_placeholders={
            "title": ", ".join(dict.fromkeys(item.title for item in moves)),
            "findings": "\n".join(f"- {finding.line()}" for finding in found),
        },
        data={"entry_id": entry.entry_id},
    )
    return found


def _configurations(hass: HomeAssistant) -> list[tuple[str, Any]]:
    """The automations and scripts as Home Assistant loaded them."""

    configs: list[tuple[str, Any]] = []
    for domain in ("automation", "script"):
        component = hass.data.get(domain)
        for entity in getattr(component, "entities", ()):
            config = getattr(entity, "raw_config", None)
            if config is not None:
                configs.append((entity.entity_id, config))
    return configs


def _replacements(hass: HomeAssistant, entry: DenonAvrConfigEntry, moves: list[Moved]) -> Replacements:
    registry = er.async_get(hass)
    ours = {
        _key(item.unique_id): item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    main = entry.runtime_data.device.discovery
    main_id = ours.get(_OFFICIAL_ZONES["Main"])
    return Replacements(
        moved=frozenset(item["entity_id"] for moved in moves for item in moved.entities),
        renamed={entity_id: main_id for moved in moves for entity_id in moved.left_behind if main_id},
        sound_mode_sensor=ours.get(_SOUND_MODE_SENSOR),
        dynamic_eq_switch=ours.get(_DYNAMIC_EQ_SWITCH),
        sound_mode_group_select=ours.get(_SOUND_MODE_GROUP),
        sound_modes=frozenset(main.all_sound_modes),
    )
