"""Tests for entity.py: entity ids stay English in every language."""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.denonavr_plus.const import DOMAIN

from .fakes import HOST

LANGUAGES = ["de", "en", "es", "fr", "it", "nl", "pl", "pt"]


async def _entity_ids(hass: HomeAssistant, language: str) -> dict[str, str]:
    """Set up the receiver in a language; unique id -> entity id."""
    hass.config.language = language
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    return {
        item.unique_id: item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }


# Recorded with the English setup of the AVC-X3700H recording.
ENGLISH_IDS = {
    "number_volume_main": "number.avc_x3700h_volume",
    "number_volume_zone2": "number.avc_x3700h_zone_2_volume",
    "sensor_sample_rate": "sensor.avc_x3700h_sample_rate",
    "switch_main_power": "switch.avc_x3700h_main_power",
    "number_treble": "number.avc_x3700h_audio_treble",
    "number_channel_trim_C": "number.avc_x3700h_speakers_center_trim",
    "number_channel_distance_FL": "number.avc_x3700h_speakers_front_l_distance",
    "select_eq_channel": "select.avc_x3700h_graphic_eq_channel",
    "button_eq_apply": "button.avc_x3700h_graphic_eq_apply",
    "media_player_main": "media_player.avc_x3700h",
    "media_player_zone2": "media_player.avc_x3700h_zone_2",
}


@pytest.mark.parametrize("language", LANGUAGES)
async def test_entity_ids_are_english_in_every_language(
    hass: HomeAssistant, receiver_network: Any, language: str
) -> None:
    ids = await _entity_ids(hass, language)
    by_key = {uid.split("_", 1)[1]: entity_id for uid, entity_id in ids.items()}
    for key, expected in ENGLISH_IDS.items():
        assert by_key.get(key) == expected, (language, key)
    # Nothing outside ASCII slugs, whatever the translation.
    assert all(entity_id.isascii() for entity_id in ids.values())


async def test_names_are_translated_but_ids_are_not(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    ids = await _entity_ids(hass, "de")
    volume = next(eid for uid, eid in ids.items() if uid.endswith("_number_volume_main"))
    trim = next(eid for uid, eid in ids.items() if uid.endswith("_number_channel_trim_C"))
    assert volume == "number.avc_x3700h_volume"
    assert trim == "number.avc_x3700h_speakers_center_trim"
    # Trims start hidden: show this one to see its name.
    er.async_get(hass).async_update_entity(trim, disabled_by=None)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    volume_state = hass.states.get(volume)
    trim_state = hass.states.get(trim)
    assert volume_state is not None and "Lautstärke" in volume_state.attributes["friendly_name"]
    assert trim_state is not None and trim_state.attributes["friendly_name"].endswith("Center Pegel")


async def test_a_recreated_id_follows_the_renamed_receiver(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """"Recreate entity ID" after renaming the receiver uses its new name.

    The id is left to Home Assistant's own rule (its entity id parts: room,
    device, entity), only the entity part is English. An id asked for whole
    would keep the model name forever.
    """
    from homeassistant.helpers import device_registry as dr

    hass.config.language = "de"
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    volume = next(
        item for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id.endswith("_number_volume_main")
    )
    assert volume.entity_id == "number.avc_x3700h_volume"
    devices = dr.async_get(hass)
    assert volume.device_id is not None
    devices.async_update_device(volume.device_id, name_by_user="Living Room AVR")
    item = registry.async_get(volume.entity_id)
    assert item is not None
    assert registry.async_regenerate_entity_id(item) == "number.living_room_avr_volume"


SNAPSHOT = Path(__file__).parent / "fixtures" / "entity_ids" / "AVC-X3700H.json"


async def test_entities_match_the_snapshot(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """Every entity of the recorded AVC-X3700H: id, start state, category.

    A change here changes users' installations. If it is intended, update the
    snapshot (UPDATE_ENTITY_SNAPSHOT=1 pytest tests/test_entity.py) and, for a
    released change of unique ids or entity ids, add a step in migrations.py.
    """
    await _entity_ids(hass, "en")
    registry = er.async_get(hass)
    current = {
        item.unique_id.split("_", 1)[1]: {
            "entity_id": item.entity_id,
            "enabled": item.disabled_by is None,
            "category": item.entity_category.value if item.entity_category else None,
        }
        for item in registry.entities.values()
        if item.platform == DOMAIN
    }
    if os.environ.get("UPDATE_ENTITY_SNAPSHOT"):
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(dict(sorted(current.items())), indent=2) + "\n")
    expected = json.loads(SNAPSHOT.read_text())
    added = sorted(set(current) - set(expected))
    removed = sorted(set(expected) - set(current))
    changed = sorted(k for k in set(current) & set(expected) if current[k] != expected[k])
    assert not (added or removed or changed), (
        f"added: {added}\nremoved: {removed}\n"
        f"changed: {[(k, expected[k], current[k]) for k in changed]}"
    )


def test_every_platform_declares_parallel_updates() -> None:
    from custom_components.denonavr_plus.const import PLATFORMS

    for platform in PLATFORMS:
        module = importlib.import_module(f"custom_components.denonavr_plus.{platform.value}")
        assert isinstance(getattr(module, "PARALLEL_UPDATES", None), int), platform


async def test_settings_read_over_http_stay_available_without_telnet(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Dynamic EQ was read over AppCommand0300.xml; Dynamic Compression was not."""
    from unittest.mock import AsyncMock, patch

    from homeassistant.const import STATE_UNAVAILABLE

    from custom_components.denonavr_plus.avr import appcommand
    from custom_components.denonavr_plus.avr.transport import GoformClient

    from .common import entity_id
    from .fakes import FakeTelnet

    audyssey = (
        '<rx><cmd><list><param name="dynamiceq">1</param></list></cmd>'
        + "<cmd/>" * (len(appcommand.SETUP_GETTERS) - 1)
        + "</rx>"
    )
    telnet = FakeTelnet.instances[-1]
    telnet.connected = False
    telnet.set_available(False)
    with (
        patch.object(GoformClient, "async_get_status", AsyncMock(return_value={"power": True})),
        patch.object(GoformClient, "async_post", AsyncMock(return_value=audyssey)),
    ):
        await loaded_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, loaded_entry, "switch_dynamic_eq")).state == "on"
    compression = entity_id(hass, loaded_entry, "select_dynamic_compression")
    assert hass.states.get(compression).state == STATE_UNAVAILABLE


class _SetOnce(dict):  # type: ignore[type-arg]
    """A device info that, like HA 2026.12's dataclass, takes no later field."""

    def __setitem__(self, key: str, value: Any) -> None:
        raise AssertionError(f"device info field set afterwards: {key}")


async def test_sub_devices_link_to_the_receiver_without_setting_a_field_later(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """HA 2026.12 warns when via_device_id is set by key after construction."""
    from unittest.mock import patch

    from homeassistant.helpers import device_registry as dr

    with patch("custom_components.denonavr_plus.entity.DeviceInfo", _SetOnce):
        entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST})
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    main = [device for device in devices if device.via_device_id is None]
    subs = [device for device in devices if device.via_device_id is not None]
    assert len(main) == 1
    assert subs
    assert {device.via_device_id for device in subs} == {main[0].id}
    assert any(device.name and device.name.endswith("Audio") for device in subs)
