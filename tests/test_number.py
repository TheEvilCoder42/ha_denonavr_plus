"""Tests for number.py."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.denonavr_plus import volume
from custom_components.denonavr_plus.avr.profile import load_profile

from .common import async_enable, entity_id, power_on_entry, registry_entry
from .fakes import FakeTelnet


async def test_distances_and_eq_bands_start_disabled(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    for key in ("number_bass", "number_sleep_timer"):
        assert registry_entry(hass, loaded_entry, key).disabled_by is None, key
    for key in (
        # Trims start hidden like the rest of the speaker setup.
        "number_channel_trim_C",
        "number_channel_distance_C",
        "number_eq_Eq1kHz",
        "number_lfe",
        "number_audio_delay",
    ):
        assert registry_entry(hass, loaded_entry, key).disabled_by is not None, key


@pytest.mark.assumed(
    "that SSSDESTP 01F means feet in hundredths, as metres in 01M: an AVR-X3400H "
    "in the USA answered 01F; setting a distance on it in feet would settle it"
)
async def test_distances_in_the_receivers_unit(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Feet where the receiver reports feet; none while a Dirac filter is active."""
    await async_enable(hass, loaded_entry, "number_channel_distance_C")
    number = entity_id(hass, loaded_entry, "number_channel_distance_C")
    telnet = FakeTelnet.instances[-1]
    telnet.push("SSSDEC 0360", "SSSDESTP 01F")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    state = hass.states.get(number)
    assert state is not None and state.attributes["unit_of_measurement"] == "ft"
    assert float(state.state) == 3.6
    assert state.attributes["max"] == 60
    telnet.sent.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": 3.2}, blocking=True
    )
    assert telnet.sent == ["SSSDEC 0320"]

    # A Dirac Live filter: the values are delays (a Marantz AV 20).
    telnet.push("SSSDEC 0121", "SSSDESTP 01S")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert hass.states.get(number).state == "unavailable"
    telnet.sent.clear()
    await loaded_entry.runtime_data.device.async_set_channel_distance("C", 3.0)
    assert telnet.sent == []


@pytest.mark.assumed(
    "that a receiver drops PSSWL nn while PSSWR is OFF is TheEvilCoder42's "
    "measurement on an AVR-X1700H; a command test of PSSWL with the subwoofer "
    "output off on one of ours would settle it"
)
async def test_the_subwoofer_level_is_greyed_out_with_the_subwoofer_off(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    number = entity_id(hass, loaded_entry, "number_subwoofer_level")
    telnet = FakeTelnet.instances[-1]
    # PSSWR is set in Direct and Stereo only: a stale OFF elsewhere closes nothing.
    telnet.push("PSSWL 50", "PSSWR OFF", "MSDOLBY AUDIO-DSUR")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert float(hass.states.get(number).state) == 0.0

    telnet.push("MSSTEREO")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert hass.states.get(number).state == "unavailable"

    telnet.push("PSSWR ON")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert float(hass.states.get(number).state) == 0.0


async def test_setting_a_level_sends_its_command(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    spec = load_profile().control("bass")
    assert spec is not None
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    telnet.echo = True
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": entity_id(hass, loaded_entry, "number_bass"), "value": 2},
        blocking=True,
    )
    assert any(line.startswith(spec.prefix) for line in telnet.sent), telnet.sent


async def test_the_volume_number_shows_and_sets_db(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    import asyncio

    from custom_components.denonavr_plus import volume

    number = entity_id(hass, loaded_entry, "number_volume_main")
    FakeTelnet.instances[-1].push("MV425")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    state = hass.states.get(number)
    assert state is not None and float(state.state) == -37.5

    # The range follows the zone's limit, and a value above it is not sent.
    hass.config_entries.async_update_entry(
        loaded_entry, options={"main": {volume.OPT_MAX_VOLUME: -20.0}}
    )
    await hass.async_block_till_done()
    state = hass.states.get(number)
    assert state is not None and state.attributes["max"] == -20.0
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": -20.0}, blocking=True
    )
    assert telnet.sent == ["MV60"]


async def test_times_are_durations(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    for key in ("number_sleep_timer", "number_audio_delay"):
        entry = registry_entry(hass, loaded_entry, key)
        assert entry.original_device_class == "duration", key


@pytest.mark.assumed(
    "TFAN followed by six digits tunes directly per the X-series documents; "
    "not yet tried on a receiver"
)
async def test_the_tuner_frequency_reads_and_tunes(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    await async_enable(hass, loaded_entry, "number_tuner_frequency")
    import asyncio

    from homeassistant.const import STATE_UNKNOWN

    number = entity_id(hass, loaded_entry, "number_tuner_frequency")
    telnet = FakeTelnet.instances[-1]
    telnet.push("PWON", "ZMON", "SITUNER", "TFAN009290")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    state = hass.states.get(number)
    assert state is not None and float(state.state) == 92.9
    assert state.attributes["unit_of_measurement"] == "MHz"
    telnet.sent.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": 104.4}, blocking=True
    )
    assert telnet.sent == ["TFAN010440"]

    # AM is no MHz value, and off the tuner the frequency is unknown.
    telnet.push("TFAN105000")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert hass.states.get(number).state == STATE_UNKNOWN
    telnet.push("TFAN009290", "SICD")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert hass.states.get(number).state == STATE_UNKNOWN
    # Tuning from another input switches the main zone to the tuner first.
    telnet.sent.clear()

    async def tune() -> None:
        await hass.services.async_call(
            "number", "set_value", {"entity_id": number, "value": 99.0}, blocking=True
        )

    task = asyncio.ensure_future(tune())
    await asyncio.sleep(0.05)
    telnet.push("SITUNER")
    await task
    assert telnet.sent == ["SITUNER", "TFAN009900"]


async def test_an_integer_takes_the_range_the_receiver_publishes(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Audio Delay: AudioDelay/Adjust from 2016, AudioDelay itself on older ones."""
    from custom_components.denonavr_plus.number import resolve_bounds

    device = loaded_entry.runtime_data.device
    spec = device.profile.control("audio_delay")
    assert spec is not None
    meta = device.discovery.numeric_meta
    meta.pop("AudioDelay/Adjust", None)
    meta["AudioDelay"] = {"min": 0.0, "max": 200.0, "step": 1.0}
    assert resolve_bounds(device, spec) == (0.0, 200.0, 1.0)
    meta["AudioDelay/Adjust"] = {"min": 0.0, "max": 300.0, "step": 1.0}
    assert resolve_bounds(device, spec) == (0.0, 300.0, 1.0)
    del meta["AudioDelay/Adjust"], meta["AudioDelay"]
    assert resolve_bounds(device, spec) == (0, 500, 1)


@pytest.mark.assumed(
    "a Marantz AV 20 took PSAUROST 10 and 11 and shows 0-15 in its menu; that 0 "
    "goes as PSAUROST 00, and the range of receivers publishing 1-16, are not tried"
)
async def test_auro_matic_strength_takes_the_range_the_receiver_publishes(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A Marantz AV 20 goes from 0 to 15 (issue #16); 1-16 refused 0, offered 16.

    The AVC-A10H publishes 0-15, the AVR-X4300H 1-16.
    """
    from custom_components.denonavr_plus.number import resolve_bounds

    device = loaded_entry.runtime_data.device
    spec = device.profile.control("auro_matic_strength")
    assert spec is not None
    meta = device.discovery.numeric_meta
    meta["AuroMatic3DStrength"] = {"min": 1.0, "max": 16.0, "step": 1.0}
    assert resolve_bounds(device, spec) == (1.0, 16.0, 1.0)
    del meta["AuroMatic3DStrength"]
    assert resolve_bounds(device, spec) == (0, 15, 1)
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await device.async_set_control("auro_matic_strength", 0)
    assert telnet.sent == ["PSAUROST 00"]


@pytest.mark.assumed(
    "-6 to +6 dB comes from the protocol documents (2011-2015); an AVR-X2000 "
    "confirmed only that it ignores half steps. Setting -6 and +6 on it would settle it"
)
async def test_bass_without_a_published_range_goes_from_minus_6_to_6_db(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """An AVR-X2000 publishes no range; its protocol document gives -6 to +6 (44 to 56)."""
    from custom_components.denonavr_plus.number import resolve_bounds

    device = loaded_entry.runtime_data.device
    device.discovery.numeric_meta.pop("Bass", None)
    for control in ("bass", "treble"):
        spec = device.profile.control(control)
        assert spec is not None
        assert resolve_bounds(device, spec) == (-6, 6, 1)


@pytest.mark.assumed(
    "an AVR-X2700H answered SSVCTZMAPON 36 (-44 dB on the master-volume scale); "
    "writing a level is not yet tried on a receiver"
)
async def test_the_power_on_level_in_db(hass: HomeAssistant, receiver_network: Any) -> None:
    entry = await power_on_entry(hass, "36")
    number = entity_id(hass, entry, "number_power_on_volume")
    assert float(hass.states.get(number).state) == -44.0
    telnet = FakeTelnet.instances[-1]
    telnet.push("ZMON", "SSVCTZMAPON LAS")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    # Last volume: no level.
    assert hass.states.get(number).state == "unknown"
    telnet.sent.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": -30.5}, blocking=True
    )
    assert telnet.sent == ["SSVCTZMAPON 495"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_power_on_level_keeps_the_main_zone_limit(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    entry = await power_on_entry(hass, "36")
    hass.config_entries.async_update_entry(
        entry, options={"main": {volume.OPT_MAX_VOLUME: -20.0}}
    )
    await hass.async_block_till_done()
    number = entity_id(hass, entry, "number_power_on_volume")
    assert hass.states.get(number).attributes["max"] == -20.0
    # Above the limit Home Assistant refuses the value, as with the volume itself.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": number, "value": -10.0}, blocking=True
        )
    await hass.config_entries.async_unload(entry.entry_id)


async def test_quiet_modes_limit_leaves_the_power_on_level_alone(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """The Power On Level stays in the receiver; a limit for a while does not apply."""
    entry = await power_on_entry(hass, "36")
    device = entry.runtime_data.device
    volume.set_temporary_ceiling(device, "main", device.volume_reference - 30)
    number = entity_id(hass, entry, "number_power_on_volume")
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": -20.0}, blocking=True
    )
    assert telnet.sent == ["SSVCTZMAPON 60"]
    volume.set_temporary_ceiling(device, "main", None)
    await hass.config_entries.async_unload(entry.entry_id)
