"""Tests for move.py: taking a receiver over from another Denon integration."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.media_player import MediaPlayerEntity
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler, ConfigFlow
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    MockPlatform,
    mock_config_flow,
    mock_integration,
    mock_platform,
)

from custom_components.denonavr_plus import move
from custom_components.denonavr_plus.const import DOMAIN
from custom_components.denonavr_plus.volume import OPT_OFFICIAL_SCALE

from .fakes import HOST

SERIAL = "0000000000001"


def _ours(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, er.RegistryEntry]:
    """This integration's entities by key (the unique id without the identifier)."""
    registry = er.async_get(hass)
    return {
        item.unique_id.split("_", 1)[1]: item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }


def _official(hass: HomeAssistant, **kwargs: Any) -> MockConfigEntry:
    """An entry of the official integration with its main zone media player."""
    old = MockConfigEntry(
        domain=move.OFFICIAL,
        unique_id=f"AVC-X3700H-{SERIAL}",
        data={CONF_HOST: HOST},
        title="Wohnzimmer",
        **kwargs,
    )
    old.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "media_player",
        move.OFFICIAL,
        f"{old.unique_id}-Main",
        config_entry=old,
        suggested_object_id="wohnzimmer",
    )
    return old


async def _move(hass: HomeAssistant, entry: MockConfigEntry, old: MockConfigEntry) -> move.Moved:
    moved = await move.async_move(hass, entry, old)
    await hass.async_block_till_done()
    return moved


async def test_an_official_entry_is_found_by_address_mac_or_serial(
    hass: HomeAssistant,
) -> None:
    by_address = MockConfigEntry(domain=move.OFFICIAL, data={CONF_HOST: HOST})
    by_serial = MockConfigEntry(
        domain=move.OFFICIAL, unique_id=f"AVR-X2600H-{SERIAL}", data={CONF_HOST: "192.0.2.99"}
    )
    by_mac = MockConfigEntry(
        domain=move.LASERGURUGUY, unique_id="aa:bb:cc:dd:ee:ff", data={CONF_HOST: "192.0.2.98"}
    )
    other = MockConfigEntry(domain=move.OFFICIAL, data={CONF_HOST: "192.0.2.97"})
    for item in (by_address, by_serial, by_mac, other):
        item.add_to_hass(hass)
    found = move.old_entries(hass, HOST, "AA:BB:CC:DD:EE:FF", SERIAL)
    assert {item.entry_id for item in found} == {
        by_address.entry_id,
        by_serial.entry_id,
        by_mac.entry_id,
    }
    assert move.old_entries(hass, None, None, None) == []


async def test_the_official_media_player_keeps_its_entity_id_name_and_area(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass)
    registry = er.async_get(hass)
    room = ar.async_get(hass).async_create("Wohnzimmer")
    registry.async_update_entity("media_player.wohnzimmer", name="Receiver", area_id=room.id)
    ours = _ours(hass, loaded_entry)["media_player_main"]

    moved = await _move(hass, loaded_entry, old)

    item = registry.async_get("media_player.wohnzimmer")
    assert item is not None
    assert (item.platform, item.config_entry_id, item.unique_id) == (
        DOMAIN,
        loaded_entry.entry_id,
        ours.unique_id,
    )
    assert (item.name, item.area_id) == ("Receiver", room.id)
    # The entity this integration had made for it is gone; the moved one runs.
    assert registry.async_get(ours.entity_id) is None
    assert hass.states.get("media_player.wohnzimmer") is not None
    # The old entry is off: the receiver takes one telnet session.
    assert old.disabled_by is ConfigEntryDisabler.USER
    # volume_set levels of automations sound as with the official integration.
    assert loaded_entry.options[OPT_OFFICIAL_SCALE] is True
    assert moved.official_scale is True
    assert [item["entity_id"] for item in moved.entities] == ["media_player.wohnzimmer"]
    assert await move.async_moved(hass, loaded_entry.entry_id) == [moved.as_dict()]


async def test_denon_avr_entities_are_matched_by_their_unique_ids(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Denon AVR Plus kept the unique ids of LaserGuruGuy's integration."""
    registry = er.async_get(hass)
    ours = _ours(hass, loaded_entry)
    old = MockConfigEntry(domain=move.LASERGURUGUY, data={CONF_HOST: HOST}, title="Denon")
    old.add_to_hass(hass)
    switch = ours["switch_dynamic_eq"]
    registry.async_get_or_create(
        "switch",
        move.LASERGURUGUY,
        switch.unique_id,
        config_entry=old,
        suggested_object_id="denon_dynamic_eq",
    )
    # An entity this integration no longer has stays with the old entry.
    gone = registry.async_get_or_create(
        "sensor",
        move.LASERGURUGUY,
        f"{switch.unique_id.split('_', 1)[0]}_sensor_volume_db",
        config_entry=old,
    )

    moved = await _move(hass, loaded_entry, old)

    assert [item["entity_id"] for item in moved.entities] == ["switch.denon_dynamic_eq"]
    taken = registry.async_get("switch.denon_dynamic_eq")
    assert taken is not None and taken.platform == DOMAIN
    left = registry.async_get(gone.entity_id)
    assert left is not None and left.config_entry_id == old.entry_id
    # Not from the official integration: the volume scale stays as it was,
    # and zones stay on (it has no zone options).
    assert OPT_OFFICIAL_SCALE not in loaded_entry.options
    assert moved.disabled_devices == []
    assert _device_of(hass, loaded_entry, "media_player_zone2").disabled_by is None


async def test_the_move_is_undone(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass)
    await _move(hass, loaded_entry, old)
    # The official integration is not installed here: enabling its entry only
    # fails to set it up.
    await move.async_move_back(hass, loaded_entry)
    await hass.async_block_till_done()

    item = er.async_get(hass).async_get("media_player.wohnzimmer")
    assert item is not None
    assert (item.platform, item.config_entry_id, item.unique_id) == (
        move.OFFICIAL,
        old.entry_id,
        f"{old.unique_id}-Main",
    )
    assert old.disabled_by is None
    assert loaded_entry.disabled_by is ConfigEntryDisabler.USER
    assert OPT_OFFICIAL_SCALE not in loaded_entry.options
    assert await move.async_moved(hass, loaded_entry.entry_id) == []


async def test_an_entity_changed_since_is_left_where_it_is(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Removed, or given to another integration since: nothing to hand back."""
    old = _official(hass)
    await _move(hass, loaded_entry, old)
    er.async_get(hass).async_remove("media_player.wohnzimmer")
    gone = MockConfigEntry(domain=move.OFFICIAL)
    with patch.object(
        move,
        "async_moved",
        AsyncMock(return_value=[{"entry_id": gone.entry_id, "entities": [], "title": "x"}]),
    ):
        await move.async_move_back(hass, loaded_entry)
        await hass.async_block_till_done()
    assert er.async_get(hass).async_get("media_player.wohnzimmer") is None


async def test_automations_using_the_official_integration_are_listed(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "1",
                    "alias": "Raw command",
                    "triggers": [{"trigger": "event", "event_type": "x"}],
                    "actions": [
                        {
                            "action": "denonavr.get_command",
                            "target": {"entity_id": "media_player.wohnzimmer"},
                            "data": {"command": "/goform/formiPhoneAppDirect.xml?MVUP"},
                        }
                    ],
                }
            ]
        },
    )
    await _move(hass, loaded_entry, old)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"move_check_{loaded_entry.entry_id}")
    assert issue is not None
    assert issue.translation_placeholders == {
        "title": "Wohnzimmer",
        "findings": "- automation.raw_command: denonavr.get_command → denonavr_plus.send_command",
    }


async def test_nothing_to_check_leaves_no_repair(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await _move(hass, loaded_entry, _official(hass))
    issue_id = f"move_check_{loaded_entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_another_integration_running_the_receiver_is_a_repair(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    issue_id = f"move_available_{loaded_entry.entry_id}"
    old = _official(hass)
    move.async_update_issue(hass, loaded_entry)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders == {
        "title": "Wohnzimmer",
        "integration": "Denon AVR Network Receivers",
    }
    assert issue.data == {"entry_id": loaded_entry.entry_id, "old_entry_id": old.entry_id}
    # Disabled, it no longer disturbs: the repair goes.
    await move.async_disable(hass, old)
    move.async_update_issue(hass, loaded_entry)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_a_reload_during_the_pending_move_keeps_the_undo_record(
    hass: HomeAssistant, receiver_network: Any, hass_storage: dict[str, Any]
) -> None:
    """A reload while the move chosen at setup runs (review 1.7, F1).

    Before, the setup after the reload started a second move, which found
    nothing left to take over and saved an empty record over the real one:
    moving back then returned nothing.
    """
    import asyncio

    from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION

    old = MockConfigEntry(domain="denonavr", unique_id="AVC-X3700H-1", data={CONF_HOST: HOST}, title="Wohnzimmer")
    old.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "media_player", "denonavr", "AVC-X3700H-1-Main", config_entry=old, suggested_object_id="wohnzimmer"
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: HOST},
        minor_version=CONFIG_MINOR_VERSION,
        options={"move_pending": [old.entry_id]},
    )
    entry.add_to_hass(hass)
    original = move.async_disable
    gate = asyncio.Event()
    calls = 0

    async def slow_disable(hass_: HomeAssistant, old_: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            await gate.wait()
        await original(hass_, old_)

    with patch.object(move, "async_disable", slow_disable):
        await hass.config_entries.async_setup(entry.entry_id)
        await asyncio.sleep(0.15)
        await hass.async_block_till_done()
        assert calls == 1
        await hass.config_entries.async_reload(entry.entry_id)
        await asyncio.sleep(0.15)
        await hass.async_block_till_done()
        gate.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    record = hass_storage[f"{DOMAIN}.{entry.entry_id}.move"]["data"]["moves"]
    assert [len(item["entities"]) for item in record] == [1]
    await hass.config_entries.async_unload(entry.entry_id)


def _official_device(hass: HomeAssistant, old: MockConfigEntry, **changes: Any) -> str:
    """The official integration's device, with the main zone's player on it."""
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=old.entry_id, identifiers={(move.OFFICIAL, str(old.unique_id))}
    )
    devices.async_update_device(device.id, **changes)
    er.async_get(hass).async_update_entity("media_player.wohnzimmer", device_id=device.id)
    return device.id


def _device_of(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> dr.DeviceEntry:
    device = dr.async_get(hass).async_get(str(_ours(hass, entry)[key].device_id))
    assert device is not None
    return device


async def test_the_receiver_takes_the_room_and_name_of_the_old_device(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The entity follows its device's area: the area set on the old device."""
    old = _official(hass, options={"zone2": True})
    room = ar.async_get(hass).async_create("Wohnzimmer")
    _official_device(hass, old, area_id=room.id, name_by_user="Receiver Wohnzimmer")
    zone2 = _device_of(hass, loaded_entry, "media_player_zone2")

    await _move(hass, loaded_entry, old)

    main = _device_of(hass, loaded_entry, "media_player_main")
    assert (main.area_id, main.name_by_user) == (room.id, "Receiver Wohnzimmer")
    item = er.async_get(hass).async_get("media_player.wohnzimmer")
    assert item is not None and item.device_id == main.id
    # Zone 2 is in another room as a rule: not given the main zone's.
    assert dr.async_get(hass).async_get(zone2.id).area_id is None  # type: ignore[union-attr]


async def test_the_receiver_takes_the_name_the_old_device_showed(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """`denonavr` names its device after the receiver's friendly name (issue #13).

    The user had not renamed it, yet the player showed that name; here the
    device is named after the model.
    """
    old = _official(hass, options={"zone2": True})
    _official_device(hass, old, name="Living Room Receiver")

    await _move(hass, loaded_entry, old)

    main = _device_of(hass, loaded_entry, "media_player_main")
    assert main.name_by_user == "Living Room Receiver"


async def test_a_name_like_ours_is_not_given_as_the_users(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass, options={"zone2": True})
    main = _device_of(hass, loaded_entry, "media_player_main")
    _official_device(hass, old, name=main.name)

    await _move(hass, loaded_entry, old)

    assert _device_of(hass, loaded_entry, "media_player_main").name_by_user is None


async def test_a_room_of_its_own_is_kept(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass, options={"zone2": True})
    rooms = ar.async_get(hass)
    old_room, own_room = rooms.async_create("Wohnzimmer"), rooms.async_create("Kino")
    _official_device(hass, old, area_id=old_room.id)
    main = _device_of(hass, loaded_entry, "media_player_main")
    dr.async_get(hass).async_update_device(main.id, area_id=own_room.id)

    await _move(hass, loaded_entry, old)

    assert _device_of(hass, loaded_entry, "media_player_main").area_id == own_room.id


async def test_a_zone_off_in_the_official_integration_is_off_here_until_undone(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass, options={"zone2": False})
    zone2 = _device_of(hass, loaded_entry, "media_player_zone2")

    moved = await _move(hass, loaded_entry, old)

    devices = dr.async_get(hass)
    assert devices.async_get(zone2.id).disabled_by is dr.DeviceEntryDisabler.USER  # type: ignore[union-attr]
    assert moved.disabled_devices == [zone2.id]

    await move.async_move_back(hass, loaded_entry)
    await hass.async_block_till_done()
    # Off with the entry, no longer by the move: on again with the entry.
    assert devices.async_get(zone2.id).disabled_by is dr.DeviceEntryDisabler.CONFIG_ENTRY  # type: ignore[union-attr]


async def test_a_zone_on_there_stays_on(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    old = _official(hass, options={"zone2": True})
    zone2 = _device_of(hass, loaded_entry, "media_player_zone2")

    moved = await _move(hass, loaded_entry, old)

    assert dr.async_get(hass).async_get(zone2.id).disabled_by is None  # type: ignore[union-attr]
    assert moved.disabled_devices == []


async def test_a_zone_with_an_entity_there_stays_on_without_its_option(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Entries from before the zone options have entities but no options."""
    old = _official(hass)
    er.async_get(hass).async_get_or_create(
        "media_player", move.OFFICIAL, f"{old.unique_id}-Zone2", config_entry=old
    )
    zone2 = _device_of(hass, loaded_entry, "media_player_zone2")

    moved = await _move(hass, loaded_entry, old)

    assert dr.async_get(hass).async_get(zone2.id).disabled_by is None  # type: ignore[union-attr]
    assert moved.disabled_devices == []


# The receiver's player in the official HEOS integration ----------------------
#
# A stand-in for Home Assistant's `heos`, loaded as an integration: one entry
# for every HEOS device, a media player per player with unique id = player id
# on a device ("heos", player id). Loaded entities cannot change their
# integration, and `heos` makes a player for every HEOS device at each start;
# the tests run against both.

PID = 1234567
KITCHEN = 7654321
_PID = "custom_components.denonavr_plus.avr.device.DenonAvrDevice.heos_player_id"


class _HeosFlow(ConfigFlow, domain=move.HEOS):
    """The stand-in `heos` needs a flow handler to set up an entry."""

    VERSION = 1


@pytest.fixture(autouse=True)
def _heos_flow() -> Iterator[None]:
    with mock_config_flow(move.HEOS, _HeosFlow):
        yield


class _HeosPlayer(MediaPlayerEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, pid: int, name: str) -> None:
        self._attr_unique_id = str(pid)
        self._attr_device_info = DeviceInfo(
            identifiers={(move.HEOS, str(pid))}, name=name, serial_number=SERIAL if pid == PID else None
        )


def _mock_heos(hass: HomeAssistant, players: dict[int, str]) -> None:
    async def setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        await hass.config_entries.async_forward_entry_setups(entry, ["media_player"])
        return True

    async def unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        return await hass.config_entries.async_unload_platforms(entry, ["media_player"])

    async def setup_players(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
        add([_HeosPlayer(pid, name) for pid, name in players.items()])

    mock_integration(
        hass, MockModule(move.HEOS, async_setup_entry=setup_entry, async_unload_entry=unload_entry)
    )
    mock_platform(hass, f"{move.HEOS}.media_player", MockPlatform(async_setup_entry=setup_players))
    mock_platform(hass, f"{move.HEOS}.config_flow")


async def _heos(hass: HomeAssistant, *, other_speaker: bool = True, area_id: str | None = None) -> MockConfigEntry:
    """The HEOS entry running, with the receiver's player (and the kitchen speaker)."""
    players = {PID: "Wohnzimmer"} | ({KITCHEN: "Küche"} if other_speaker else {})
    _mock_heos(hass, players)
    heos = MockConfigEntry(domain=move.HEOS, unique_id=move.HEOS, data={CONF_HOST: HOST}, title="HEOS System")
    heos.add_to_hass(hass)
    # Its entity id as the tests name it (next to the official one's).
    er.async_get(hass).async_get_or_create(
        "media_player", move.HEOS, str(PID), config_entry=heos, suggested_object_id="wohnzimmer_heos"
    )
    assert await hass.config_entries.async_setup(heos.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("media_player.wohnzimmer_heos") is not None
    if area_id is not None:
        device = move.heos_device(hass, heos, None, None, PID)
        assert device is not None
        dr.async_get(hass).async_update_device(device.id, area_id=area_id)
    return heos


def _with_pid(pid: int | None = PID) -> Any:
    return patch(_PID, new=property(lambda self: pid))


async def _move_heos(
    hass: HomeAssistant, entry: MockConfigEntry, heos: MockConfigEntry, pid: int | None = PID
) -> move.Moved | None:
    with _with_pid(pid), patch.object(move, "HEOS_WAIT", 0):
        moved = await move.async_move_heos(hass, entry, heos)
    await hass.async_block_till_done()
    return moved


async def _restart_heos(hass: HomeAssistant, heos: MockConfigEntry) -> None:
    """`heos` starts again: it adds a player for every HEOS device it knows."""
    if heos.disabled_by is None:
        await hass.config_entries.async_reload(heos.entry_id)
        await hass.async_block_till_done()


def _heos_players(hass: HomeAssistant, heos: MockConfigEntry) -> list[er.RegistryEntry]:
    return [
        item
        for item in er.async_get(hass).entities.values()
        if item.platform == move.HEOS and item.unique_id == str(PID)
    ]


async def test_the_receiver_heos_only_device_moves_to_the_main_zone(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The receiver alone in HEOS: entry off, its player takes the main zone with id, room, name."""
    room = ar.async_get(hass).async_create("Wohnzimmer")
    heos = await _heos(hass, other_speaker=False, area_id=room.id)
    ours = _ours(hass, loaded_entry)["media_player_main"]

    moved = await _move_heos(hass, loaded_entry, heos)

    registry = er.async_get(hass)
    item = registry.async_get("media_player.wohnzimmer_heos")
    assert item is not None
    assert (item.platform, item.unique_id, item.disabled_by) == (DOMAIN, ours.unique_id, None)
    assert registry.async_get(ours.entity_id) is None
    main = _device_of(hass, loaded_entry, "media_player_main")
    assert (main.area_id, main.name_by_user) == (room.id, "Wohnzimmer")
    assert heos.disabled_by is ConfigEntryDisabler.USER
    assert moved is not None and moved.entry_disabled is True
    # Off, `heos` makes no second player.
    await _restart_heos(hass, heos)
    assert _heos_players(hass, heos) == []

    await move.async_move_back(hass, loaded_entry)
    await hass.async_block_till_done()
    item = registry.async_get("media_player.wohnzimmer_heos")
    assert item is not None and (item.platform, item.unique_id) == (move.HEOS, str(PID))
    assert heos.disabled_by is None
    assert [player.entity_id for player in _heos_players(hass, heos)] == ["media_player.wohnzimmer_heos"]


async def test_with_other_heos_speakers_the_player_goes_off_and_heos_stays(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A loaded player cannot change its integration: disabled, its uses listed."""
    heos = await _heos(hass)
    ours = _ours(hass, loaded_entry)["media_player_main"]
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "1",
                    "alias": "Kitchen",
                    "triggers": [{"trigger": "event", "event_type": "x"}],
                    "actions": [
                        {"action": "heos.get_queue", "target": {"entity_id": "media_player.kueche"}},
                        {"action": "media_player.media_pause", "target": {"entity_id": "media_player.wohnzimmer_heos"}},
                    ],
                }
            ]
        },
    )

    moved = await _move_heos(hass, loaded_entry, heos)

    registry = er.async_get(hass)
    player = registry.async_get("media_player.wohnzimmer_heos")
    assert player is not None and player.platform == move.HEOS
    assert player.disabled_by is er.RegistryEntryDisabler.USER
    # This integration's own player is untouched.
    assert registry.async_get(ours.entity_id) is not None
    assert heos.disabled_by is None
    assert moved is not None
    assert (moved.disabled_entities, moved.left_behind) == (["media_player.wohnzimmer_heos"], ["media_player.wohnzimmer_heos"])
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"move_check_{loaded_entry.entry_id}")
    assert issue is not None and issue.translation_placeholders is not None
    # The kitchen speaker's queue is not the receiver's.
    assert issue.translation_placeholders["findings"].splitlines() == [
        f"- automation.kitchen: media_player.wohnzimmer_heos → {ours.entity_id}",
    ]
    # Disabled, `heos` makes no second player when it starts again.
    await _restart_heos(hass, heos)
    assert [item.entity_id for item in _heos_players(hass, heos)] == ["media_player.wohnzimmer_heos"]

    await move.async_move_back(hass, loaded_entry)
    await hass.async_block_till_done()
    assert registry.async_get("media_player.wohnzimmer_heos").disabled_by is None  # type: ignore[union-attr]


async def test_next_to_the_official_player_the_heos_player_is_left_behind(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Both, receiver alone in HEOS: the official player keeps the main zone."""
    official = _official(hass, options={"zone2": True})
    heos = await _heos(hass, other_speaker=False)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "1",
                    "alias": "Queue",
                    "triggers": [{"trigger": "state", "entity_id": "media_player.wohnzimmer_heos", "to": "playing"}],
                    "conditions": [{"condition": "template", "value_template": "{{ state_attr('media_player.wohnzimmer', 'sound_mode_raw') }}"}],
                    "actions": [
                        {"action": "heos.get_queue", "target": {"entity_id": "media_player.wohnzimmer_heos"}},
                        {"action": "media_player.join", "target": {"entity_id": "media_player.kueche"}, "data": {"group_members": ["media_player.wohnzimmer_heos"]}},
                    ],
                }
            ]
        },
    )
    await _move(hass, loaded_entry, official)

    moved = await _move_heos(hass, loaded_entry, heos)

    registry = er.async_get(hass)
    player = registry.async_get("media_player.wohnzimmer_heos")
    assert player is not None and player.platform == move.HEOS
    assert heos.disabled_by is ConfigEntryDisabler.USER
    assert moved is not None and moved.left_behind == ["media_player.wohnzimmer_heos"]
    assert moved.disabled_entities == []
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"move_check_{loaded_entry.entry_id}")
    assert issue is not None and issue.translation_placeholders is not None
    # One repair for both moves: the official one's finding stays.
    assert issue.translation_placeholders["title"] == "Wohnzimmer"
    assert issue.translation_placeholders["findings"].splitlines() == [
        "- automation.queue: media_player.wohnzimmer_heos → media_player.wohnzimmer",
        "- automation.queue: media_player.wohnzimmer.attributes.sound_mode_raw → sensor.avc_x3700h_sound_mode",
        "- automation.queue: heos.get_queue → denonavr_plus.get_queue",
        "- automation.queue: media_player.wohnzimmer_heos → –",
    ]


async def test_a_heos_player_the_user_disabled_is_left_alone(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    heos = await _heos(hass, other_speaker=False)
    registry = er.async_get(hass)
    registry.async_update_entity("media_player.wohnzimmer_heos", disabled_by=er.RegistryEntryDisabler.USER)
    ours = _ours(hass, loaded_entry)["media_player_main"]

    assert await _move_heos(hass, loaded_entry, heos) is None

    assert registry.async_get(ours.entity_id) is not None
    assert heos.disabled_by is None


async def test_without_the_heos_player_id_nothing_moves(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """No HEOS connection (or none yet): nothing changes; the repair offers it later."""
    heos = await _heos(hass, other_speaker=False)
    loaded_entry.runtime_data.markers.set(move.OPT_MOVE_PENDING, [heos.entry_id])

    assert await _move_heos(hass, loaded_entry, heos, pid=None) is None

    item = er.async_get(hass).async_get("media_player.wohnzimmer_heos")
    assert item is not None and item.platform == move.HEOS and item.disabled_by is None
    assert heos.disabled_by is None
    assert await move.async_moved(hass, loaded_entry.entry_id) == []
    assert not loaded_entry.runtime_data.markers.get(move.OPT_MOVE_PENDING)


async def test_the_heos_player_id_is_waited_for(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """The HEOS connection learns it a moment after the start."""
    heos = await _heos(hass)
    answers = iter([None, None, PID])
    with (
        patch(_PID, new=property(lambda self: next(answers, PID))),
        patch.object(move, "HEOS_WAIT", 5),
        patch.object(move.asyncio, "sleep", AsyncMock()),
    ):
        moved = await move.async_move_heos(hass, loaded_entry, heos)
    assert moved is not None


async def test_with_heos_off_here_the_heos_part_is_left_out(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    heos = await _heos(hass)
    with patch.object(type(loaded_entry.runtime_data.device), "heos_enabled", new=property(lambda self: False)):
        assert await _move_heos(hass, loaded_entry, heos) is None
    assert er.async_get(hass).async_get("media_player.wohnzimmer_heos").disabled_by is None  # type: ignore[union-attr]


async def test_the_heos_player_is_taken_over_once(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    heos = await _heos(hass)
    first = await _move_heos(hass, loaded_entry, heos)
    assert first is not None
    assert await _move_heos(hass, loaded_entry, heos) is None
    assert await move.async_moved(hass, loaded_entry.entry_id) == [first.as_dict()]


async def test_the_receiver_in_heos_is_found_by_player_id_serial_or_one_name(
    hass: HomeAssistant,
) -> None:
    heos = await _heos(hass)
    assert move.heos_entry(hass) is heos
    by_pid = move.heos_device(hass, heos, None, None, PID)
    assert by_pid is not None and by_pid.name == "Wohnzimmer"
    # The player id decides once known; no guessing by name then.
    assert move.heos_device(hass, heos, SERIAL, "Wohnzimmer", 1) is None
    assert move.heos_device(hass, heos, None, "wohnzimmer") == by_pid
    assert move.heos_device(hass, heos, "other", "Bad") is None
    # Two devices of that name: none.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=heos.entry_id, identifiers={(move.HEOS, "1")}, name="Wohnzimmer"
    )
    assert move.heos_device(hass, heos, None, "Wohnzimmer") is None
    await hass.config_entries.async_set_disabled_by(heos.entry_id, ConfigEntryDisabler.USER)
    assert move.heos_entry(hass) is None


@pytest.mark.assumed(
    "that the receiver's serial number in its UPnP description is the HEOS player's serial "
    "in the HEOS integration; settled by a receiver whose HEOS player reports a serial"
)
async def test_the_receiver_in_heos_is_found_by_its_serial(hass: HomeAssistant) -> None:
    heos = await _heos(hass)
    by_pid = move.heos_device(hass, heos, None, None, PID)
    assert move.heos_device(hass, heos, SERIAL.upper(), None) == by_pid


async def test_the_pending_heos_part_runs_after_the_receivers_own_integration(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Chosen at setup with both: the official player keeps the main zone."""
    official = _official(hass, options={"zone2": True})
    heos = await _heos(hass, other_speaker=False)
    loaded_entry.runtime_data.markers.set(move.OPT_MOVE_PENDING, [heos.entry_id, official.entry_id])

    with _with_pid(), patch.object(move, "HEOS_WAIT", 0):
        await move.async_run_pending(hass, loaded_entry)
        await hass.async_block_till_done()

    registry = er.async_get(hass)
    assert registry.async_get("media_player.wohnzimmer").platform == DOMAIN  # type: ignore[union-attr]
    assert registry.async_get("media_player.wohnzimmer_heos").platform == move.HEOS  # type: ignore[union-attr]


async def test_the_official_move_after_the_heos_one_keeps_the_heos_player(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """HEOS moved first (both repairs open): the official player is left behind, not the HEOS one."""
    heos = await _heos(hass, other_speaker=False)
    await _move_heos(hass, loaded_entry, heos)
    official = _official(hass, options={"zone2": True})

    moved = await _move(hass, loaded_entry, official)

    registry = er.async_get(hass)
    item = registry.async_get("media_player.wohnzimmer_heos")
    assert item is not None and item.platform == DOMAIN
    assert moved.left_behind == ["media_player.wohnzimmer"]


async def _heos_issue(hass: HomeAssistant, entry: MockConfigEntry, pid: int | None = PID) -> ir.IssueEntry | None:
    with _with_pid(pid), patch.object(move, "HEOS_ISSUE_WAIT", 0):
        await move.async_update_heos_issue(hass, entry)
    return ir.async_get(hass).async_get_issue(DOMAIN, f"move_heos_available_{entry.entry_id}")


async def test_the_heos_player_on_next_to_this_integration_is_a_repair(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Not a conflict: the receiver shows twice. Gone once moved, and not back."""
    heos = await _heos(hass)
    issue = await _heos_issue(hass, loaded_entry)
    assert issue is not None
    assert issue.data == {"entry_id": loaded_entry.entry_id, "old_entry_id": heos.entry_id}
    assert issue.translation_placeholders == {"title": loaded_entry.title, "integration": "Denon HEOS"}
    # Only by the player id.
    assert await _heos_issue(hass, loaded_entry, pid=None) is None

    await _move_heos(hass, loaded_entry, heos)
    # The user enables it again, to group it: no repair any more.
    er.async_get(hass).async_update_entity("media_player.wohnzimmer_heos", disabled_by=None)
    assert await _heos_issue(hass, loaded_entry) is None


async def test_no_heos_repair_while_the_receivers_own_integration_runs(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """That move comes first: it decides what becomes of the HEOS player."""
    _official(hass)
    await _heos(hass)
    assert await _heos_issue(hass, loaded_entry) is None


async def test_with_heos_off_here_the_player_id_is_not_waited_for(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """HEOS off in the options: no player id will come; the repair check does not wait a minute."""
    sleep = AsyncMock()
    with (
        patch.object(type(loaded_entry.runtime_data.device), "heos_enabled", new=property(lambda self: False)),
        patch.object(move.asyncio, "sleep", sleep),
    ):
        assert await move._async_heos_pid(hass, loaded_entry.entry_id, 60) is None
    sleep.assert_not_awaited()
async def test_a_zone_player_keeps_the_room_of_the_old_device(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The official zones share one device; here Zone 2 has its own: its player keeps the room."""
    old = _official(hass, options={"zone2": True})
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "media_player", move.OFFICIAL, f"{old.unique_id}-Zone2", config_entry=old, suggested_object_id="wohnzimmer_zone_2"
    )
    room = ar.async_get(hass).async_create("Wohnzimmer")
    device_id = _official_device(hass, old, area_id=room.id, name_by_user="Receiver")
    registry.async_update_entity("media_player.wohnzimmer_zone_2", device_id=device_id)

    await _move(hass, loaded_entry, old)

    zone = registry.async_get("media_player.wohnzimmer_zone_2")
    assert zone is not None and zone.platform == DOMAIN
    # Its zone's device takes the room it showed in, not the receiver's name.
    device = _device_of(hass, loaded_entry, "media_player_zone2")
    assert (device.area_id, device.name_by_user) == (room.id, None)
    assert _device_of(hass, loaded_entry, "media_player_main").name_by_user == "Receiver"


async def test_a_zone_in_a_room_of_its_own_keeps_it(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass, options={"zone2": True})
    registry = er.async_get(hass)
    registry.async_get_or_create("media_player", move.OFFICIAL, f"{old.unique_id}-Zone2", config_entry=old)
    rooms = ar.async_get(hass)
    living, kitchen = rooms.async_create("Wohnzimmer"), rooms.async_create("Küche")
    device_id = _official_device(hass, old, area_id=living.id)
    for item in er.async_entries_for_config_entry(registry, old.entry_id):
        registry.async_update_entity(item.entity_id, device_id=device_id)
    zone2 = _device_of(hass, loaded_entry, "media_player_zone2")
    dr.async_get(hass).async_update_device(zone2.id, area_id=kitchen.id)

    await _move(hass, loaded_entry, old)

    assert _device_of(hass, loaded_entry, "media_player_zone2").area_id == kitchen.id


async def test_a_name_given_here_is_kept(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    old = _official(hass, options={"zone2": True})
    _official_device(hass, old, name_by_user="Alt")
    main = _device_of(hass, loaded_entry, "media_player_main")
    dr.async_get(hass).async_update_device(main.id, name_by_user="Kino")

    await _move(hass, loaded_entry, old)

    assert _device_of(hass, loaded_entry, "media_player_main").name_by_user == "Kino"


async def test_a_zone_off_here_already_stays_off_after_undo(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Not the move's doing: not recorded, so undo does not switch it on."""
    old = _official(hass, options={"zone2": False})
    zone2 = _device_of(hass, loaded_entry, "media_player_zone2")
    devices = dr.async_get(hass)
    devices.async_update_device(zone2.id, disabled_by=dr.DeviceEntryDisabler.USER)

    moved = await _move(hass, loaded_entry, old)
    assert moved.disabled_devices == []

    await move.async_move_back(hass, loaded_entry)
    await hass.async_block_till_done()
    assert devices.async_get(zone2.id).disabled_by is dr.DeviceEntryDisabler.USER  # type: ignore[union-attr]


async def test_an_explicit_zone_option_wins_over_a_leftover_entity(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """An entry not loaded at the move keeps the entities of zones it had off."""
    old = _official(hass, options={"zone2": False})
    er.async_get(hass).async_get_or_create(
        "media_player", move.OFFICIAL, f"{old.unique_id}-Zone2", config_entry=old
    )
    zone2 = _device_of(hass, loaded_entry, "media_player_zone2")

    moved = await _move(hass, loaded_entry, old)

    assert moved.disabled_devices == [zone2.id]


async def test_a_second_run_returns_the_first_record_with_its_zones(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    old = _official(hass, options={"zone2": False})
    first = await _move(hass, loaded_entry, old)
    assert first.disabled_devices

    again = await _move(hass, loaded_entry, old)

    assert again.as_dict() == first.as_dict()
