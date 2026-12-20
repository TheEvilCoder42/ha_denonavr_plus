"""Tests for avr/discovery.py."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
)

from custom_components.denonavr_plus.avr.transport import GoformClient
from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION, DOMAIN

from .common import (
    X2000_PROBES,
    item_id,
    registry_entry,
    x2000_answering,
    x2000_entry,
)
from .fakes import FakeTelnet


async def test_features_an_older_receiver_does_not_name_appear_when_they_answer(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """An AVR-X2000 names few features in Deviceinfo but answers them over telnet.

    Its diagnostics (0.3.2) showed MultEQ, Dynamic EQ, Dynamic Volume and tone
    values from the receiver, yet no entity for any of them.
    """
    from homeassistant.const import CONF_PORT
    from homeassistant.helpers import entity_registry as er

    from .conftest import deviceinfo

    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", x2000_answering),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVR-X2000-Deviceinfo.xml")),
        ),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.11", CONF_PORT: 80},
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    discovery = entry.runtime_data.device.discovery
    # It drops queries sent while it still answers: its probe waits for each.
    assert X2000_PROBES[-1]["reply_wait"] > 0
    assert not discovery.supports("MultEq")
    assert {"multeq", "dynamic_eq", "dynamic_volume", "bass"} <= discovery.answered
    # A feature it neither names nor answers stays away.
    assert "cinema_eq" not in discovery.answered
    # Its picture levels use another scale: brightness 00-12, not 000-100.
    assert "brightness" in discovery.answered
    assert entry.runtime_data.device.state.values["brightness"] == 0
    # Auto lip sync comes in its HDMI setup list; SSHOSALS ? gets no answer.
    assert "auto_lip_sync" in discovery.answered
    # It plays from the network as SINET but lists only the network services.
    assert "NET" in {source.code for source in discovery.sources}
    unique_ids = {
        item.unique_id.split("_", 1)[1]
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }
    assert {"select_multeq", "switch_dynamic_eq", "select_dynamic_volume"} <= unique_ids
    assert "switch_cinema_eq" not in unique_ids
    # Zone 2 settings, on the zone 2 device; no auto standby, it did not answer.
    registry = er.async_get(hass)
    zone2 = {
        item.unique_id.split("_", 1)[1]: item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id.endswith(("zone2_sleep_timer", "zone2_channel_level_fl"))
    }
    assert set(zone2) == {"number_zone2_sleep_timer", "number_zone2_channel_level_fl"}
    media_player = registry.async_get(
        registry.async_get_entity_id("media_player", DOMAIN, f"{item_id(entry)}_media_player_zone2")
    )
    assert {item.device_id for item in zone2.values()} == {media_player.device_id}
    assert "select_zone2_auto_standby" not in unique_ids
    # As many zone 2 quick selects as the main zone has: four, not five.
    quick = registry.async_get_entity_id(
        "select", DOMAIN, f"{item_id(entry)}_select_zone2_quick_select"
    )
    assert quick is not None
    assert registry.async_get(quick).capabilities["options"] == [
        f"quick_select_{n}" for n in range(1, 5)
    ]
    # No SSLEV on this model: the channel levels come from CV?, the
    # configured ones enabled; no distances.
    trims = {key: key for key in unique_ids if key.startswith("number_channel_trim_")}
    assert {"number_channel_trim_FL", "number_channel_trim_SW", "number_channel_trim_SBL"} <= set(trims)
    assert not any(key.startswith("number_channel_distance_") for key in unique_ids)


@pytest.mark.assumed(
    "the formats of TR and SSTTR come from the denonavr library and are what its "
    "parser expects; STBY and BTTX are as an AVR-X2600H answered "
    "(tests/fixtures/capability_check)"
)
async def test_controls_without_a_feature_name_appear_when_they_answer(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", _probe_answering):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: "192.0.2.10"}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    device = entry.runtime_data.device
    assert device.discovery.answered == {
        "auto_standby",
        "trigger_1",
        "trigger_2",
        "bluetooth_transmitter",
        "tactile_transducer",
        "tactile_transducer_level",
        "tactile_transducer_lpf",
    }
    values = device.state.values
    assert values["auto_standby"] == "15M"
    assert values["trigger_1"] is True and values["trigger_2"] is False
    # BTTX SP (the output mode) and SSTTR END do not overwrite the switches.
    assert values["bluetooth_transmitter"] is False
    assert values["tactile_transducer"] is True
    assert values["tactile_transducer_level"] == 2.0  # 52: 50 is 0 dB
    assert values["tactile_transducer_lpf"] == "080"
    # They are asked again after every reconnect; the others are not.
    queries = device._resync_queries()
    assert "STBY?" in queries and "TR?" in queries
    assert "PSIMAX ?" not in queries
    for key in ("select_auto_standby", "switch_trigger_1", "number_tactile_transducer_level"):
        assert registry_entry(hass, entry, key)
    with pytest.raises(AssertionError):
        registry_entry(hass, entry, "select_imax")


async def test_the_setup_probe_ends_at_the_first_pause(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """A model without these controls stays silent; setup must not wait for them."""
    calls: list[tuple[list[str], Any]] = []

    async def probe(host: str, queries: list[str], on_line: Any, is_complete: Any, **kwargs: Any) -> None:
        calls.append((queries, is_complete))

    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", probe):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: "192.0.2.10"}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    queries, is_complete = next(call for call in calls if "STBY?" in call[0])
    # Nothing has answered, yet the probe may end as soon as the line is quiet.
    assert is_complete() is True


async def test_a_later_start_does_not_ask_again(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """The setup answers are kept: an AVR-X2000 takes 10-15 s to give them."""
    from homeassistant.const import CONF_PORT

    from .conftest import deviceinfo

    X2000_PROBES.clear()
    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", x2000_answering),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVR-X2000-Deviceinfo.xml")),
        ),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.11", CONF_PORT: 80},
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        asked = [probe for probe in X2000_PROBES if "PSMULTEQ: ?" in probe["queries"]]
        assert len(asked) == 1
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    asked = [probe for probe in X2000_PROBES if "PSMULTEQ: ?" in probe["queries"]]
    assert len(asked) == 1
    assert "multeq" in entry.runtime_data.device.discovery.answered


async def test_an_older_receiver_gets_its_own_picture_scale(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """AVR-X2000 protocol v03: contrast 44-56 (50 is 0), brightness 00-12."""
    from homeassistant.const import CONF_PORT
    from homeassistant.helpers import entity_registry as er

    from .conftest import deviceinfo

    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", x2000_answering),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVR-X2000-Deviceinfo.xml")),
        ),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.11", CONF_PORT: 80},
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        brightness = registry.async_get_entity_id(
            "number", DOMAIN, f"{item_id(entry)}_number_brightness"
        )
        assert brightness is not None
        registry.async_update_entity(brightness, disabled_by=None)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    state = hass.states.get(brightness)
    assert state is not None
    assert (state.attributes["min"], state.attributes["max"]) == (0, 12)
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    telnet.echo = True
    await hass.services.async_call(
        "number", "set_value", {"entity_id": brightness, "value": 7}, blocking=True
    )
    assert "PVBR 07" in telnet.sent


async def test_a_2014_receiver_on_port_80_keeps_the_newer_picture_scale(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """AVR-X2100W (CommApiVers 0300, port 80): the 2014 and 2015 documents give
    picture levels as 000-100 like the newer receivers, not the AVR-X2000 scale."""
    from homeassistant.const import CONF_PORT
    from homeassistant.helpers import entity_registry as er

    from .conftest import deviceinfo

    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", x2000_answering),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVR-X2100W-2-Deviceinfo.xml")),
        ),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.12", CONF_PORT: 80},
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        brightness = registry.async_get_entity_id(
            "number", DOMAIN, f"{item_id(entry)}_number_brightness"
        )
        assert brightness is not None
        registry.async_update_entity(brightness, disabled_by=None)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    state = hass.states.get(brightness)
    assert state is not None
    assert (state.attributes["min"], state.attributes["max"]) == (-50, 50)
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    telnet.echo = True
    await hass.services.async_call(
        "number", "set_value", {"entity_id": brightness, "value": 7}, blocking=True
    )
    assert "PVBR 057" in telnet.sent
    assert entry.runtime_data.device.profile.control("dialog_level").query == "PSDIL ?"


@pytest.mark.assumed(
    "description.xml on port 8080 for receivers of the AVR-X2000 generation comes "
    "from the denonavr library (const.DESCRIPTION_TYPES); the layout here is the "
    "UPnP standard, not a recording"
)
async def test_an_older_receiver_names_its_maker_and_serial(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    from custom_components.denonavr_plus.avr.transport import UpnpClient

    async def description(self: UpnpClient) -> str | None:
        return _X2000_DESCRIPTION if ":8080/description.xml" in self._url else None

    with patch.object(UpnpClient, "async_get_description", description):
        entry = await x2000_entry(hass)
    device = entry.runtime_data.device.discovery.device
    assert (device.manufacturer, device.serial_number) == ("Denon", "0000000000000")
    # Its model number is no network module version.
    assert device.network_module_version is None


async def test_the_deviceinfo_inputs_named_by_their_code_get_readable_names(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Without SSFUN the Deviceinfo list stands in; its NETWORK and TUNER read as words."""
    names = {s.code: s.name for s in loaded_entry.runtime_data.device.discovery.sources}
    assert names["NETWORK"] == "Network"
    assert names["TUNER"] == "Tuner"


async def test_a_reconnect_reads_the_firmware_again(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A firmware update restarts the receiver; the link comes back with a new version."""
    from custom_components.denonavr_plus.avr.transport import UpnpClient

    telnet = FakeTelnet.instances[-1]
    device = loaded_entry.runtime_data.device
    description = (
        '<root xmlns="urn:schemas-upnp-org:device-1-0"><device>'
        "<firmware_version>9.999.1</firmware_version></device></root>"
    )
    with patch.object(UpnpClient, "async_get_description", AsyncMock(return_value=description)):
        telnet.set_available(False)
        telnet.set_available(True)
        await hass.async_block_till_done()
    assert device.discovery.device.firmware_version == "9.999.1"


async def test_a_marantz_gets_no_restorer_for_its_m_dax(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """SR6012: Deviceinfo names M-DAX Restorer; Marantz's 2019 document has no PSRSTR."""
    from homeassistant.const import CONF_PORT

    from .conftest import deviceinfo

    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", x2000_answering),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("SR6012-Deviceinfo-8080.xml")),
        ),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.13", CONF_PORT: 8080},
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    device = entry.runtime_data.device
    assert device.discovery.supports("Restorer")
    spec = device.profile.control("restorer")
    assert spec is not None
    assert not device.discovery.has_control(spec.scope, spec.feature, spec.id)


async def test_a_receiver_without_deviceinfo_is_set_up_from_its_main_zone(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """AVR-1912 (2011): main zone document recorded by the denonavr library."""
    from homeassistant.const import CONF_PORT

    from custom_components.denonavr_plus.avr.transport import UpnpClient

    from .conftest import deviceinfo

    description = (
        '<root xmlns="urn:schemas-upnp-org:device-1-0"><device>'
        "<manufacturer>Denon</manufacturer><modelName>*AVR-1912</modelName>"
        "<serialNumber>SN0000000000</serialNumber></device></root>"
    )
    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", _legacy_answering),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVR-1912-Deviceinfo.xml")),
        ),
        patch.object(
            GoformClient,
            "async_get_main_zone",
            AsyncMock(return_value=deviceinfo("AVR-1912-formMainZone_MainZoneXml.xml")),
        ),
        patch.object(UpnpClient, "async_get_description", AsyncMock(return_value=description)),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.12", CONF_PORT: 80},
            unique_id="SN0000000000",
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    device = entry.runtime_data.device
    discovery = device.discovery
    assert discovery.device.model_name == "AVR-1912"
    assert discovery.device.serial_number == "SN0000000000"
    # Zone 2 answered, zone 3 did not.
    assert [zone.id for zone in discovery.zones] == ["main", "zone2"]
    assert LEGACY_PROBES[0]["queries"] == ["Z2?", "Z3?"]
    # Inputs from the main zone document, with the user's names.
    names = {source.code: source.name for source in discovery.sources}
    assert names["DVD"] == "Chrome"
    # The 2011 encodings: restorer MODE1-3, Dynamic Volume NGT/EVE/DAY.
    assert {"restorer", "dynamic_volume", "dynamic_eq"} <= discovery.answered
    assert device.state.values["restorer"] == "MODE2"
    assert device.state.values["dynamic_volume"] == "EVE"
    assert "MULTI CH STEREO" in device.fallback_sound_modes
    telnet = FakeTelnet.instances[-1]
    telnet.sent.clear()
    await device.async_set_control("restorer", "MODE1")
    assert "PSRSTR MODE1" in telnet.sent


def test_inputs_stored_by_their_code_get_readable_names() -> None:
    """A snapshot from 1.2.x holds TUNER, IRADIO and the stand-in NET as NETWORK."""
    from custom_components.denonavr_plus.avr import DenonAvrDevice
    from custom_components.denonavr_plus.avr.models import DeviceInfo

    snapshot = {
        "device": {"model_name": "AVR-X2000"},
        "configured_channels": ["FL", "FR"],
        "sources": [
            {"code": "TUNER", "name": "TUNER"},
            {"code": "IRADIO", "name": "IRADIO"},
            {"code": "NET", "name": "NETWORK"},
            {"code": "MPLAY", "name": "MEDIA PLAYER"},
        ],
    }
    for start in ("preload", "restore"):
        device = DenonAvrDevice(AsyncMock(), "192.0.2.10")
        device.discovery.device = DeviceInfo(model_name="AVR-X2000")
        if start == "preload":
            assert device.preload_discovery(snapshot)
        else:
            device.restore_discovery(snapshot)
        names = [source.name for source in device.discovery.sources]
        assert names == ["Tuner", "Internet Radio", "Network", "MEDIA PLAYER"], start


@pytest.mark.parametrize("preloaded", [True, False])
async def test_a_receiver_with_cv_levels_only_is_ready_without_the_timeout(
    preloaded: bool,
) -> None:
    """An AVR-X2000 answers CV but not SSLEV; it waited 8 s on every start."""
    from custom_components.denonavr_plus.avr import DenonAvrDevice

    device = DenonAvrDevice(AsyncMock(), "192.0.2.10")
    device.state.system_power = False
    device.state.channel_trims = {"FL": 1.0, "FR": 0.0}
    device.discovery.speaker_config = {"FRO": {"LAR"}}
    device.discovery.configured_channels = {"FL", "FR"}
    started = asyncio.get_running_loop().time()
    await device.async_await_ready(timeout=5.0, preloaded=preloaded)
    assert asyncio.get_running_loop().time() - started < 1.0


@pytest.mark.assumed(
    "that SIBT selects the Bluetooth input comes from the protocol tables and the "
    "denonavr library; selecting Bluetooth on an AVR-X2600H or X3400H settles it"
)
def test_bluetooth_is_offered_where_the_source_lists_leave_it_out() -> None:
    """Deviceinfo lists Bluetooth; SSFUN and SSSOD do not name BT (issue #13).

    As recorded on the AVR-X2600H, X2700H and X3600H (tests/fixtures).
    """
    from custom_components.denonavr_plus.avr import DenonAvrDevice
    from custom_components.denonavr_plus.avr.models import SourceDescriptor

    device = DenonAvrDevice(AsyncMock(), "192.0.2.10")
    # Without Bluetooth in the Deviceinfo list, nothing is added.
    device.discovery.sources = [SourceDescriptor(code="CD", name="CD")]
    device._add_bluetooth_source()
    assert [source.code for source in device.discovery.sources] == ["CD"]

    device._fallback_sources = [
        SourceDescriptor(code="CD", name="CD"),
        SourceDescriptor(code="Bluetooth", name="Bluetooth"),
    ]
    device._add_bluetooth_source()
    device._add_bluetooth_source()
    assert [(source.code, source.name) for source in device.discovery.sources] == [
        ("CD", "CD"),
        ("BT", "Bluetooth"),
    ]

    # Without a list from the receiver the Deviceinfo list stands in whole.
    device.discovery.sources = []
    device._add_bluetooth_source()
    assert device.discovery.sources == []


async def test_a_receiver_listing_its_inputs_gets_bluetooth_too(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """The recorded AVC-X3700H Deviceinfo lists Bluetooth; SSFUN names DVD and CD."""
    from .fakes import HOST

    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", x2000_answering):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: HOST}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    codes = [source.code for source in entry.runtime_data.device.discovery.sources]
    assert {"DVD", "CD", "BT"} <= set(codes)
    assert "Bluetooth" not in codes


def test_a_start_from_an_older_snapshot_offers_bluetooth() -> None:
    from custom_components.denonavr_plus.avr import DenonAvrDevice
    from custom_components.denonavr_plus.avr.discovery import LAYOUT_VERSION
    from custom_components.denonavr_plus.avr.models import DeviceInfo, KnownAnswers, SourceDescriptor

    device = DenonAvrDevice(AsyncMock(), "192.0.2.10")
    device.discovery.device = DeviceInfo(model_name="AVR-X3400H")
    device._fallback_sources = [SourceDescriptor(code="Bluetooth", name="Bluetooth")]
    queries = frozenset(spec.query for spec in device._answer_gated_controls() if spec.query)
    snapshot = {
        "layout_version": LAYOUT_VERSION,
        "device": {"model_name": "AVR-X3400H"},
        "sources": [{"code": "CD", "name": "CD"}],
        "configured_channels": ["FL", "FR"],
    }

    assert device._restore_layout(snapshot, [KnownAnswers("AVR-X3400H", None, queries, frozenset())])
    assert [source.code for source in device.discovery.sources] == ["CD", "BT"]


def test_the_layout_comes_from_the_snapshot_only_when_it_fits() -> None:
    from custom_components.denonavr_plus.avr import DenonAvrDevice
    from custom_components.denonavr_plus.avr.discovery import LAYOUT_VERSION
    from custom_components.denonavr_plus.avr.models import DeviceInfo, KnownAnswers

    device = DenonAvrDevice(AsyncMock(), "192.0.2.10")
    device.discovery.device = DeviceInfo(model_name="AVR-X2000")
    queries = frozenset(spec.query for spec in device._answer_gated_controls() if spec.query)
    known = KnownAnswers("AVR-X2000", None, queries, frozenset())
    snapshot = {
        "layout_version": LAYOUT_VERSION,
        "device": {"model_name": "AVR-X2000"},
        "sources": [{"code": "CD", "name": "CD"}],
        "configured_channels": ["FL", "FR"],
        "speaker_config": {"FRO": ["LAR"], "SWF": ["NO"]},
        "channel_trims": {"FL": 1.0, "FR": 0.0},
        "speaker_sizes": {"FRO": "LAR", "SWF": "NO"},
        "quick_select_names": {"1": "Quick Select 1"},
        "answered": ["tone_control"],
        "signal_supported": False,
    }
    # Another model, or the answers not known: nothing is taken.
    assert not device._restore_layout({**snapshot, "device": {"model_name": "AVR-X2600H"}}, [known])
    held = {"slot": {"name": "TV", "value": "1", "display": 3, "options": ["0", "1"]}}
    taken = {"avail": {}, "fields": {}, "collections": {"input_hdcp": held}}
    assert not device._restore_layout({**snapshot, "video_config": taken}, [])
    assert device.discovery.sources == []
    # What a declined snapshot held is not kept, the collections included.
    assert device._video_config.collection("input_hdcp") == {}

    assert device._restore_layout(snapshot, [known])
    assert sorted(device.state.channel_trims) == ["FL", "FR"]
    assert device.state.speaker_sizes["SWF"] == "NO"
    assert device.discovery.answered == {"tone_control"}
    assert device.signal_supported is False
    assert device.discovery.configured_channels == {"FL", "FR"}


async def test_the_dts_decoder_version_comes_from_the_information_page(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """General > Information of the setup interface (recorded AVC-X3900H)."""
    from .setup_api import FakeSetupApi, recorded

    device = loaded_entry.runtime_data.device
    api = FakeSetupApi(recorded("AVC-X3900H"))
    with patch.object(device._webconfig, "async_get", api.async_get):
        await device._read_dts_version()
    assert device.discovery.device.dts_version == "4.30.10.15"
    # No page, or no XML: nothing changes.
    for answer in (None, "<not xml", "<Information/>"):
        with patch.object(device._webconfig, "async_get", AsyncMock(return_value=answer)):
            await device._read_dts_version()
        assert device.discovery.device.dts_version == "4.30.10.15"


def test_a_start_from_the_snapshot_uses_the_receivers_encodings() -> None:
    """Offline, an AVR-X2000 still gets the variants of its generation (port 80, 0220)."""
    from custom_components.denonavr_plus.avr import DenonAvrDevice

    snapshot = {"device": {"model_name": "AVR-X2000", "comm_api_version": 220, "brand_code": 0}}
    device = DenonAvrDevice(AsyncMock(), "192.0.2.10", http_port=80)
    device.restore_discovery(snapshot)
    assert device.profile.variants == ("older", "2013")
    # The picture levels in two digits, as the receiver encodes them.
    brightness = device.profile.control("brightness")
    assert brightness is not None and brightness.width == 2


ANSWERS = {
    "STBY?": ["STBY15M"],
    "TR?": ["TR1 ON", "TR2 OFF"],
    "BTTX ?": ["BTTX OFF", "BTTX SP"],
    "SSTTR ?": ["SSTTR ON", "SSTTRLEV 52", "SSTTRLPF 080", "SSTTR END"],
}


async def _probe_answering(
    host: str, queries: list[str], on_line: Any, is_complete: Any, **kwargs: Any
) -> None:
    for query in queries:
        for line in ANSWERS.get(query, []):
            on_line(line)


_X2000_DESCRIPTION = """<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<manufacturer>Denon</manufacturer><modelName>*AVR-X2000</modelName>
<modelNumber>X2000</modelNumber><serialNumber>0000000000000</serialNumber>
</device></root>"""


#: A 2011 receiver without Deviceinfo.xml, as its document (AVR-1912/2112CI,
#: v7.4.0) gives the answers; it has no zone 3.
LEGACY_ANSWERS = {
    "Z2?": ["Z2ON", "Z2SOURCE", "Z250"],
    "PW?": ["PWON"],
    "PSRSTR ?": ["PSRSTR MODE2"],
    "PSDYNVOL ?": ["PSDYNVOL EVE"],
    "PSDYNEQ ?": ["PSDYNEQ ON"],
}


LEGACY_PROBES: list[dict[str, Any]] = []


async def _legacy_answering(
    host: str, queries: list[str], on_line: Any, is_complete: Any, **kwargs: Any
) -> None:
    LEGACY_PROBES.append({**kwargs, "queries": queries})
    for query in queries:
        for line in LEGACY_ANSWERS.get(query, []):
            on_line(line)


def test_the_names_given_to_the_zones() -> None:
    """/ajax/globals/get_config?type=6, as Denon Advanced Audio reads it on an
    AVR-X3700H. An AVR-X2600H (3.139.175) gave its zone names so, read by this
    parser: main "Wohnen", zone2 "Kueche" (diagnostics, 1.8.0b1)."""
    from custom_components.denonavr_plus.avr.discovery import parse_zone_names
    from custom_components.denonavr_plus.avr.profile import load_profile

    zones = load_profile().grammar["zone_names"]["zones"]
    text = (
        "<ZoneName><MainZone>  Living   Room </MainZone><Zone2>Kitchen</Zone2>"
        "<Zone3>ZONE3</Zone3><Other>Garden</Other></ZoneName>"
    )
    assert parse_zone_names(text, zones) == {"main": "Living Room", "zone2": "Kitchen"}
    # The receiver's own names are no names given.
    assert parse_zone_names("<x><MainZone>Main Zone</MainZone><Zone2>Zone 2</Zone2></x>", zones) == {}
    assert parse_zone_names("<x><MainZone>", zones) == {}
    assert parse_zone_names(None, zones) == {}


def _http_only_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.10"},
        options={"http_only": True},
        minor_version=CONFIG_MINOR_VERSION,
    )
    entry.add_to_hass(hass)
    return entry


async def test_http_only_asks_nothing_over_telnet(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """No introspection, no answer probe, no persistent session: port 23 stays closed."""
    probe = AsyncMock()
    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", probe):
        entry = _http_only_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    probe.assert_not_awaited()
    assert not FakeTelnet.instances[-1].connected
    device = entry.runtime_data.device
    # The sources come from Deviceinfo, the model-dependent controls from nowhere.
    assert device.discovery.sources
    assert device.discovery.answered == set()


async def test_http_only_keeps_what_the_receiver_answered_before(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """Turned on after a start with telnet: the controls it answered then stay."""
    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", _probe_answering):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: "192.0.2.10"}, minor_version=CONFIG_MINOR_VERSION
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    answered = set(entry.runtime_data.device.discovery.answered)
    assert answered
    probe = AsyncMock()
    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", probe):
        hass.config_entries.async_update_entry(entry, options={"http_only": True})
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    probe.assert_not_awaited()
    assert entry.runtime_data.device.discovery.answered == answered
    assert registry_entry(hass, entry, "select_auto_standby")


async def test_http_only_does_not_wait_for_a_resync(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """The ready wait is for telnet's first answers, which never come."""
    from .fakes import _ORIGINAL_AWAIT_READY

    entry = _http_only_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device
    await asyncio.wait_for(_ORIGINAL_AWAIT_READY(device), timeout=1)


async def test_http_only_does_not_ask_an_older_receiver_for_its_zones(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    """Without Deviceinfo the zones come from Z2? and Z3? over telnet: HTTP only skips it."""
    from homeassistant.const import CONF_PORT

    from .conftest import deviceinfo

    probe = AsyncMock()
    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", probe),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVR-1912-Deviceinfo.xml")),
        ),
        patch.object(
            GoformClient,
            "async_get_main_zone",
            AsyncMock(return_value=deviceinfo("AVR-1912-formMainZone_MainZoneXml.xml")),
        ),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_HOST: "192.0.2.12", CONF_PORT: 80},
            options={"http_only": True},
            minor_version=CONFIG_MINOR_VERSION,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    probe.assert_not_awaited()
    assert [zone.id for zone in entry.runtime_data.device.discovery.zones] == ["main"]
