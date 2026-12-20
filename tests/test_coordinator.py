"""Tests for coordinator.py: the diagnosis of a lost link and a start without the receiver."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.denonavr_plus.avr import DenonAvrDevice
from custom_components.denonavr_plus.avr.transport import GoformClient
from custom_components.denonavr_plus.coordinator import SNAPSHOT_SAVE_DELAY, StartPath
from custom_components.denonavr_plus.const import (
    CONFIG_MINOR_VERSION,
    DOMAIN,
    HTTP_FALLBACK_INTERVAL,
    RECONCILE_INTERVAL,
)

from .common import entity_id
from .fakes import RECORDING, FakeHeos, FakeTelnet, deviceinfo

HTTP_OK: dict[str, Any] = {"power": True, "volume_db": -40.0}


def _issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"telnet_unavailable_{entry.entry_id}")


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: int) -> None:
    """Let time pass minute by minute so every reconciliation poll runs."""
    for _ in range(minutes):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


def _drop_link() -> FakeTelnet:
    telnet = FakeTelnet.instances[-1]
    telnet.connected = False
    telnet.set_available(False)
    return telnet


async def test_telnet_down_while_http_answers_raises_a_repair(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=HTTP_OK)):
        telnet = _drop_link()
        await _pass(hass, freezer, 4)
        assert _issue(hass, loaded_entry) is None

        await _pass(hass, freezer, 2)
        issue = _issue(hass, loaded_entry)
        assert issue is not None
        assert issue.translation_key == "telnet_unavailable"
        assert issue.translation_placeholders == {"model": "AVC-X3700H"}
        assert issue.severity is ir.IssueSeverity.WARNING
        assert "telnet" in caplog.text.lower()

        telnet.connected = True
        telnet.set_available(True)
        # Pushed updates are debounced on the event loop clock; with the clock
        # frozen, fire the timer instead of sleeping.
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert _issue(hass, loaded_entry) is None


def _unstable_issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"telnet_unstable_{entry.entry_id}")


async def _break_link(hass: HomeAssistant, freezer: FrozenDateTimeFactory, times: int) -> None:
    """Let the link drop and come back, a minute apart: another program taking it over."""
    telnet = FakeTelnet.instances[-1]
    for _ in range(times):
        telnet.set_available(False)
        telnet.set_available(True)
        await _pass(hass, freezer, 1)


async def test_a_link_that_keeps_breaking_raises_a_repair(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Each drop is short, below the outage grace; together they are a fault."""
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=HTTP_OK)):
        await _break_link(hass, freezer, 4)
        assert _unstable_issue(hass, loaded_entry) is None

        await _break_link(hass, freezer, 1)
        issue = _unstable_issue(hass, loaded_entry)
        assert issue is not None
        assert issue.translation_key == "telnet_unstable"
        assert issue.translation_placeholders == {"model": "AVC-X3700H", "minutes": "10"}
        assert issue.severity is ir.IssueSeverity.WARNING
        # The outage repair is for a link that stays down; this one came back.
        assert _issue(hass, loaded_entry) is None
        assert "went down 5 times" in caplog.text

        # Gone once a whole window passes without a drop.
        await _pass(hass, freezer, 9)
        assert _unstable_issue(hass, loaded_entry) is not None
        await _pass(hass, freezer, 2)
    assert _unstable_issue(hass, loaded_entry) is None


async def test_drops_without_http_are_no_unstable_link(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A receiver that answers nothing at all goes to standby; that is no fault."""
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=None)):
        await _break_link(hass, freezer, 6)
    assert _unstable_issue(hass, loaded_entry) is None


async def test_unload_removes_the_unstable_link_repair(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=HTTP_OK)):
        await _break_link(hass, freezer, 5)
    assert _unstable_issue(hass, loaded_entry) is not None
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert _unstable_issue(hass, loaded_entry) is None


async def test_unloading_does_not_count_as_a_drop_or_raise_the_repair_again(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Stopping reports the link down; that is no drop, and nothing runs after the unload."""
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=HTTP_OK)):
        await _break_link(hass, freezer, 4)
        device = loaded_entry.runtime_data.device
        assert await hass.config_entries.async_unload(loaded_entry.entry_id)
        await hass.async_block_till_done()
        await _pass(hass, freezer, 1)
    assert len(device.link_drops) == 4
    assert _unstable_issue(hass, loaded_entry) is None


async def test_stopping_the_device_schedules_no_update(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The link going down on a stop asks for no update: none would run after the cleanup."""
    device = loaded_entry.runtime_data.device
    await device.async_stop()
    assert device._update_handle is None


async def test_receiver_fully_unreachable_only_warns(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Off without network standby is a normal state, so no repair, one warning."""
    _drop_link()
    await _pass(hass, freezer, 12)
    assert _issue(hass, loaded_entry) is None
    warnings = [r for r in caplog.records if r.levelname == "WARNING" and "AVC-X3700H" in r.message]
    assert len(warnings) == 1


async def test_unload_removes_the_repair(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=HTTP_OK)):
        _drop_link()
        await _pass(hass, freezer, 6)
    assert _issue(hass, loaded_entry) is not None
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, loaded_entry) is None


async def test_poll_runs_more_often_while_telnet_is_down(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    coordinator = loaded_entry.runtime_data
    assert coordinator.update_interval == RECONCILE_INTERVAL
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=HTTP_OK)):
        telnet = _drop_link()
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        # The media players now depend on the HTTP poll alone.
        assert coordinator.update_interval == HTTP_FALLBACK_INTERVAL

        telnet.connected = True
        telnet.set_available(True)
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert coordinator.update_interval == RECONCILE_INTERVAL


async def _settle(hass: HomeAssistant) -> None:
    # Device updates are debounced by 0.1 s before they reach the coordinator.
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()


class _HeldResync:
    """The resync ends when the test says so (async_await_resync waits for it)."""

    def __init__(self) -> None:
        self.done = asyncio.Event()
        done = self.done

        async def wait(device: DenonAvrDevice, timeout: float = 60.0) -> None:
            await done.wait()

        self.wait = wait


async def _after_start(hass: HomeAssistant) -> None:
    """Let the start finish: the resync is through, the snapshot saved and compared."""
    for _ in range(3):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
        await asyncio.sleep(0)
        await hass.async_block_till_done()


async def test_a_silent_receiver_starts_from_the_last_discovery(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Off without network standby at a restart: the media players still come up."""
    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    assert [zone["id"] for zone in hass_storage[key]["data"]["zones"]] == ["main", "zone2"]
    # Saved after the Deviceinfo sources were filled in (no telnet introspection here).
    assert hass_storage[key]["data"]["sources"]
    main = entity_id(hass, loaded_entry, "media_player_main")
    zone2 = entity_id(hass, loaded_entry, "media_player_zone2")
    dynamic_eq = entity_id(hass, loaded_entry, "switch_dynamic_eq")
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)

    with (
        patch.object(GoformClient, "async_get_device_info", AsyncMock(return_value=None)),
        patch.object(FakeTelnet, "async_start", AsyncMock()),
    ):
        assert await hass.config_entries.async_setup(loaded_entry.entry_id)
        await hass.async_block_till_done()
    assert loaded_entry.state is ConfigEntryState.LOADED
    assert loaded_entry.runtime_data.started_offline
    # The media players are there (unavailable without a turn-on automation),
    # the settings wait for the receiver.
    for player in (main, zone2):
        state = hass.states.get(player)
        assert state is not None and state.state == STATE_UNAVAILABLE
    eq_state = hass.states.get(dynamic_eq)
    assert eq_state is not None and eq_state.attributes.get("restored") is True

    # The receiver answers: the entry is set up in full.
    telnet = FakeTelnet.instances[-1]
    telnet.connected = True
    telnet.set_available(True)
    await _settle(hass)
    await hass.async_block_till_done()
    assert loaded_entry.state is ConfigEntryState.LOADED
    assert not loaded_entry.runtime_data.started_offline
    eq_state = hass.states.get(dynamic_eq)
    assert eq_state is not None and eq_state.state != STATE_UNAVAILABLE
    assert "restored" not in eq_state.attributes


async def test_without_a_kept_discovery_setup_waits(
    hass: HomeAssistant, receiver_network: Any
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "192.0.2.10"})
    entry.add_to_hass(hass)
    with patch.object(GoformClient, "async_get_device_info", AsyncMock(return_value=None)):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_removing_the_entry_removes_the_kept_discovery(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    assert key in hass_storage
    assert await hass.config_entries.async_remove(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


async def _entry(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.10"},
        options=options,
        minor_version=CONFIG_MINOR_VERSION,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_heos_can_be_left_off(hass: HomeAssistant, receiver_network: Any) -> None:
    start = AsyncMock()
    with patch.object(FakeHeos, "async_start", start):
        await _entry(hass, heos=False)
    start.assert_not_awaited()


async def test_setup_settings_are_read_on_connect_and_every_so_often(
    hass: HomeAssistant, receiver_network: Any, freezer: FrozenDateTimeFactory
) -> None:
    refresh = AsyncMock()
    with patch.object(DenonAvrDevice, "async_refresh_setup", refresh):
        await _entry(hass, setup_refresh=5)
        await hass.async_block_till_done()
        # Once when telnet came up.
        assert refresh.await_count == 1
        # Not with every poll (one a minute) ...
        await _pass(hass, freezer, 4)
        assert refresh.await_count == 1
        # ... but after five minutes.
        await _pass(hass, freezer, 2)
        assert refresh.await_count == 2


async def test_setup_settings_only_on_connect(
    hass: HomeAssistant, receiver_network: Any, freezer: FrozenDateTimeFactory
) -> None:
    refresh = AsyncMock()
    with patch.object(DenonAvrDevice, "async_refresh_setup", refresh):
        await _entry(hass, setup_refresh=0)
        await hass.async_block_till_done()
        await _pass(hass, freezer, 30)
    assert refresh.await_count == 1


async def test_a_failing_setup_read_on_connect_is_only_logged(
    hass: HomeAssistant, receiver_network: Any, caplog: pytest.LogCaptureFixture
) -> None:
    refresh = AsyncMock(side_effect=ValueError("bad XML"))
    with patch.object(DenonAvrDevice, "async_refresh_setup", refresh):
        entry = await _entry(hass)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert refresh.await_count == 1


async def _start_offline(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    with (
        patch.object(GoformClient, "async_get_device_info", AsyncMock(return_value=None)),
        patch.object(FakeTelnet, "async_start", AsyncMock()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.started_offline


async def test_telnet_alone_does_not_reload_in_a_loop(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A receiver still booting: telnet answers, its device description does not."""
    await _start_offline(hass, loaded_entry)
    coordinator = loaded_entry.runtime_data
    with (
        patch.object(GoformClient, "async_get_device_info", AsyncMock(return_value=None)),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        telnet = FakeTelnet.instances[-1]
        telnet.connected = True
        telnet.set_available(True)
        await _settle(hass)
        # Pushes keep arriving; none of them starts another attempt yet.
        for _ in range(5):
            telnet.push("PWON")
            await _settle(hass)
        reload.assert_not_called()
        assert loaded_entry.runtime_data is coordinator
    # The next attempt waits a minute; then the description answers and
    # the full setup follows.
    assert coordinator._identify_after is not None
    assert coordinator._identify_after > dt_util.utcnow() + timedelta(seconds=50)
    coordinator._identify_after = dt_util.utcnow() - timedelta(seconds=1)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        telnet.push("PWON")
        await _settle(hass)
    reload.assert_called_once_with(loaded_entry.entry_id)


@pytest.mark.parametrize("answer", ["without_model", "garbled"])
async def test_a_known_receiver_answering_badly_sets_up_in_full(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any], answer: str
) -> None:
    """An AVR-X2000 answered Deviceinfo.xml without its model, then garbled.

    Known from the last start, that is no problem: its last good document
    stands in and every entity comes up as before.
    """
    import re

    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    assert "<ModelName>" in hass_storage[key]["data"]["device_info_xml"]
    entities = {
        entry.entity_id
        for entry in er.async_entries_for_config_entry(er.async_get(hass), loaded_entry.entry_id)
    }
    nameless = re.sub(r"<ModelName>[^<]*</ModelName>", "", deviceinfo(RECORDING))

    async def garbled(client: GoformClient) -> None:
        client.last_garbled = True

    reply: Any = AsyncMock(return_value=nameless) if answer == "without_model" else garbled
    with patch.object(GoformClient, "async_get_device_info", reply):
        assert await hass.config_entries.async_reload(loaded_entry.entry_id)
        await hass.async_block_till_done()
    assert loaded_entry.state is ConfigEntryState.LOADED
    assert not loaded_entry.runtime_data.started_offline
    assert loaded_entry.runtime_data.device.discovery.device.model_name == "AVC-X3700H"
    assert {
        entry.entity_id
        for entry in er.async_entries_for_config_entry(er.async_get(hass), loaded_entry.entry_id)
    } == entities


async def test_a_receiver_switched_off_does_not_use_the_kept_description(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Nothing answered at all: the media players wait, as before."""
    await _start_offline(hass, loaded_entry)


async def test_a_receiver_without_its_model_starts_from_the_last_discovery(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Without a kept description (a snapshot of an older version) and no model.

    No setup retried for good with every entity gone: the media players come up
    from the last discovery, named as before, and the full setup follows once
    the receiver names its model again.
    """
    import re

    full = deviceinfo(RECORDING)
    nameless = re.sub(r"<ModelName>[^<]*</ModelName>", "<ModelName></ModelName>", full)
    assert nameless != full
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    del hass_storage[f"{DOMAIN}.{loaded_entry.entry_id}.discovery"]["data"]["device_info_xml"]
    without_model = AsyncMock(return_value=nameless)
    with patch.object(GoformClient, "async_get_device_info", without_model):
        assert await hass.config_entries.async_setup(loaded_entry.entry_id)
        await hass.async_block_till_done()
        assert loaded_entry.state is ConfigEntryState.LOADED
        coordinator = loaded_entry.runtime_data
        assert coordinator.started_offline
        player = er.async_get(hass).async_get(entity_id(hass, loaded_entry, "media_player_main"))
        assert player is not None and player.device_id is not None
        device = dr.async_get(hass).async_get(player.device_id)
        assert device is not None and device.name == "AVC-X3700H"
        # Telnet answers, the description still without the model: no reload yet.
        with patch.object(hass.config_entries, "async_schedule_reload") as reload:
            telnet = FakeTelnet.instances[-1]
            telnet.connected = True
            telnet.set_available(True)
            await _settle(hass)
        reload.assert_not_called()
    # It names its model again: the full setup follows.
    coordinator._identify_after = dt_util.utcnow() - timedelta(seconds=1)
    with (
        patch.object(GoformClient, "async_get_device_info", AsyncMock(return_value=full)),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        telnet.push("PWON")
        await _settle(hass)
    reload.assert_called_once_with(loaded_entry.entry_id)


async def test_a_control_answered_once_stays(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """One late reply at a start must not drop a model-dependent control."""
    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    hass_storage[key]["data"]["answered"] = ["auto_standby"]
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert "auto_standby" in loaded_entry.runtime_data.device.discovery.answered
    assert hass_storage[key]["data"]["answered"] == ["auto_standby"]


async def test_the_capability_check_stands_in_for_the_setup_probe(
    hass: HomeAssistant, receiver_network: Any, hass_storage: dict[str, Any]
) -> None:
    """It asked every query one at a time; a start need not ask again."""
    import json
    from pathlib import Path

    from homeassistant.const import CONF_PORT

    from custom_components.denonavr_plus.const import CONFIG_MINOR_VERSION

    from .conftest import deviceinfo

    recording = json.loads(
        (Path(__file__).parent / "fixtures" / "capability_check" / "AVR-X2000.json").read_text()
    )
    # Queries added after the recording: asked by a newer check, unanswered here.
    from custom_components.denonavr_plus.avr.capability_check import QUERIES

    for command, group in QUERIES:
        recording["queries"].setdefault(
            command, {"group": group, "result": "no reply", "lines": []}
        )
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.11", CONF_PORT: 80},
        minor_version=CONFIG_MINOR_VERSION,
    )
    hass_storage[f"{DOMAIN}.{entry.entry_id}.capabilities"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}.capabilities",
        "data": recording,
    }
    probes: list[list[str]] = []

    async def probe(host: str, queries: list[str], *args: Any, **kwargs: Any) -> None:
        probes.append(queries)

    with (
        patch("custom_components.denonavr_plus.avr.discovery.async_probe", probe),
        patch.object(
            GoformClient,
            "async_get_device_info",
            AsyncMock(return_value=deviceinfo("AVR-X2000-Deviceinfo.xml")),
        ),
    ):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert not any("PSMULTEQ: ?" in queries for queries in probes)
    answered = entry.runtime_data.device.discovery.answered
    assert {"multeq", "dynamic_eq", "dynamic_volume", "cinema_eq"} <= answered
    assert "auto_standby" not in answered  # STBY? got no reply


async def test_a_heos_playback_error_is_a_repair_until_something_plays(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    heos = FakeHeos.instances[-1]
    issue_id = f"heos_playback_error_{loaded_entry.entry_id}"
    registry = ir.async_get(hass)
    state: dict[str, Any] = {"state": "stop", "error": "Could not download"}
    heos.on_update(state)
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    issue = registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders["error"] == "Could not download"
    heos.on_update({"state": "play", "error": None})
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert registry.async_get_issue(DOMAIN, issue_id) is None


async def test_unloading_clears_the_playback_error_repair(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A playback error belongs to the session: a reload must not leave it standing."""
    heos = FakeHeos.instances[-1]
    issue_id = f"heos_playback_error_{loaded_entry.entry_id}"
    registry = ir.async_get(hass)
    heos.on_update({"state": "stop", "error": "Could not download"})
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert registry.async_get_issue(DOMAIN, issue_id) is not None
    await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get_issue(DOMAIN, issue_id) is None


async def test_control_by_apps_switched_off_is_a_repair(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    issue_id = f"app_control_off_{loaded_entry.entry_id}"
    telnet = FakeTelnet.instances[-1]
    assert "NSARA ?" in telnet.sent and "NSHEA ?" in telnet.sent
    telnet.push("NSARA OFF")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    telnet.push("NSARA ON")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    # Gone with the session too: the next start asks again.
    telnet.push("NSARA OFF")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_a_later_start_takes_the_speakers_from_the_last_one(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """The setup waits for the first answer only; the resync saves the snapshot again."""
    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    telnet = FakeTelnet.instances[-1]
    telnet.push("SSSPCFRO SMA", "SSSPCCEN LAR", "SSSPCSWF 1SP", "SSSPC END")
    telnet.push("SSQSNZMAQS1 TV", "SSQSNZMA END")
    await _settle(hass)
    configured = sorted(loaded_entry.runtime_data.device.discovery.configured_channels)
    assert configured
    # Saved as the last start would have.
    hass_storage[key]["data"] = loaded_entry.runtime_data.device.discovery_snapshot()

    with patch("custom_components.denonavr_plus.avr.discovery.RESYNC_QUIET", 0.3):
        assert await hass.config_entries.async_reload(loaded_entry.entry_id)
        device = loaded_entry.runtime_data.device
        assert sorted(device.discovery.configured_channels) == configured
        assert device.discovery.quick_select_names == {1: "TV"}
        assert "ready_preloaded" in device.setup_timings
        # The resync renames quick select 1 before the snapshot is saved again.
        FakeTelnet.instances[-1].push("SSQSNZMAQS1 Movie", "SSQSNZMA END")
        await asyncio.sleep(0.5)
        await hass.async_block_till_done()
    assert hass_storage[key]["data"]["quick_select_names"] == {"1": "Movie"}
    assert hass_storage[key]["data"]["configured_channels"] == configured


async def test_the_device_card_shows_a_new_firmware(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """After a firmware update the card shows the new version, not the one from the start."""
    coordinator = loaded_entry.runtime_data
    assert coordinator.main_device_id is not None
    coordinator.device.discovery.device.firmware_version = "9.999.1"
    FakeTelnet.instances[-1].push("MV40")  # any update of the receiver
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    device = dr.async_get(hass).async_get(coordinator.main_device_id)
    assert device is not None and device.sw_version == "9.999.1"


async def test_a_change_while_running_is_kept_for_the_next_start(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    """Not only what the last start read: the state before the restart."""
    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    await _after_start(hass)
    FakeTelnet.instances[-1].push("SSQSNZMAQS1 Movie", "SSQSNZMA END")
    await _settle(hass)
    # Not at once: a speaker change or a resync may still be under way.
    assert hass_storage[key]["data"]["quick_select_names"] != {"1": "Movie"}

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=SNAPSHOT_SAVE_DELAY + 1))
    await hass.async_block_till_done()
    assert hass_storage[key]["data"]["quick_select_names"] == {"1": "Movie"}


async def test_a_change_not_yet_saved_is_saved_when_the_entry_unloads(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    FakeTelnet.instances[-1].push("SSQSNZMAQS1 Movie", "SSQSNZMA END")
    await _settle(hass)

    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    assert hass_storage[key]["data"]["quick_select_names"] == {"1": "Movie"}


def test_the_last_start_counts_only_for_the_same_model() -> None:
    from custom_components.denonavr_plus.avr.models import DeviceInfo

    device = DenonAvrDevice(AsyncMock(), "192.0.2.10")
    device.discovery.device = DeviceInfo(model_name="AVR-X2600H")
    snapshot = {
        "device": {"model_name": "AVR-X2000"},
        "configured_channels": ["FL"],
        # A field from another version is left out, not an error.
        "sources": [{"code": "CD", "name": "CD", "from_a_later_version": 1}],
        "quick_select_names": {"1": "TV"},
    }
    assert not device.preload_discovery(snapshot)
    assert not device.preload_discovery(None)
    assert not device.preload_discovery({"device": {"model_name": "AVR-X2600H"}})
    snapshot["device"] = {"model_name": "AVR-X2600H"}
    assert device.preload_discovery(snapshot)
    assert device.discovery.configured_channels == {"FL"}
    assert [source.code for source in device.discovery.sources] == ["CD"]


def test_what_this_start_already_learned_is_kept() -> None:
    from custom_components.denonavr_plus.avr.models import DeviceInfo

    device = DenonAvrDevice(AsyncMock(), "192.0.2.10")
    device.discovery.device = DeviceInfo(model_name="AVR-X2600H")
    device.discovery.configured_channels = {"FL", "FR"}
    device.discovery.quick_select_names = {1: "Movie night"}
    snapshot = {
        "device": {"model_name": "AVR-X2600H"},
        "configured_channels": ["FL", "FR", "C", "SW"],
        "quick_select_names": {"1": "TV"},
    }
    assert device.preload_discovery(snapshot)
    assert device.discovery.configured_channels == {"FL", "FR"}
    assert device.discovery.quick_select_names == {1: "Movie night"}


async def _restart_from_the_snapshot(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    hass_storage: dict[str, Any],
    layout: bool = True,
    **stored: Any,
) -> list[str]:
    """Save the discovery as a full start would, then start again; return the probes."""
    from custom_components.denonavr_plus.avr.models import KnownAnswers

    device = entry.runtime_data.device
    telnet = FakeTelnet.instances[-1]
    telnet.push("SSSPCFRO SMA", "SSSPCCEN LAR", "SSSPCSWF YES", "SSSPC END")
    telnet.push("SSQSNZMAQS1 TV", "SSQSNZMA END")
    await _settle(hass)
    # The answers of the answer-gated controls, as a start with the receiver on keeps them.
    queries = frozenset(spec.query for spec in device._answer_gated_controls() if spec.query)
    info = device.discovery.device
    device.known_answers = KnownAnswers(info.model_name, info.firmware_version, queries, frozenset())
    snapshot = device.discovery_snapshot()
    if not layout:
        del snapshot["layout_version"]
    snapshot.update(stored)
    # Written after the unload, which saves what changed while running.
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass_storage[f"{DOMAIN}.{entry.entry_id}.discovery"]["data"] = snapshot
    probes: list[str] = []

    async def probe(host: str, queries: list[str], *args: Any, **kwargs: Any) -> None:
        probes.extend(queries)

    with patch("custom_components.denonavr_plus.avr.discovery.async_probe", probe):
        assert await hass.config_entries.async_setup(entry.entry_id)
    return probes


async def test_a_start_from_the_snapshot_asks_and_waits_for_nothing(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Everything the entities are built from came with the last start."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    before = {item.unique_id for item in er.async_entries_for_config_entry(registry, loaded_entry.entry_id)}
    with patch("custom_components.denonavr_plus.avr.discovery.RESYNC_QUIET", 0.1):
        probes = await _restart_from_the_snapshot(hass, loaded_entry, hass_storage)
        device = loaded_entry.runtime_data.device
        assert device.fast_start
        assert probes == []
        assert "introspection" not in device.setup_timings
        assert device.discovery.quick_select_names == {1: "TV"}
        assert device.state.speaker_sizes["SWF"] == "YES"
        after = {item.unique_id for item in er.async_entries_for_config_entry(registry, loaded_entry.entry_id)}
        # The speaker and quick select entities exist from the start now.
        assert before < after
        with patch.object(hass.config_entries, "async_schedule_reload") as reload:
            await asyncio.sleep(1.5)
            await hass.async_block_till_done()
        reload.assert_not_called()


async def test_other_capabilities_after_a_start_from_the_snapshot_set_up_again_once(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """A firmware update brought a quick select; the entities are built again, once."""
    from custom_components.denonavr_plus import coordinator as coordinator_module

    coordinator_module._REBUILT_AFTER_FAST_START.discard(loaded_entry.entry_id)
    with (
        patch("custom_components.denonavr_plus.avr.discovery.RESYNC_QUIET", 0.3),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        await _restart_from_the_snapshot(hass, loaded_entry, hass_storage)
        assert loaded_entry.runtime_data.device.fast_start
        FakeTelnet.instances[-1].push("SSQSNZMAQS2 Radio", "SSQSNZMA END")
        await asyncio.sleep(1.5)
        await hass.async_block_till_done()
        reload.assert_called_once_with(loaded_entry.entry_id)
        key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
        assert hass_storage[key]["data"]["quick_select_names"] == {"1": "TV", "2": "Radio"}

        # The same change again in this run does not set up again.
        await _restart_from_the_snapshot(hass, loaded_entry, hass_storage)
        FakeTelnet.instances[-1].push("SSQSNZMAQS3 Game", "SSQSNZMA END")
        await asyncio.sleep(1.5)
        await hass.async_block_till_done()
        reload.assert_called_once()
    coordinator_module._REBUILT_AFTER_FAST_START.discard(loaded_entry.entry_id)


async def test_a_preloaded_start_is_set_up_again_when_the_receiver_reports_more(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Started from a snapshot of another layout: checked once the resync is through.

    Before, only a fast start compared; after a preloaded one the new quick
    select had no entity until the next restart.
    """
    from custom_components.denonavr_plus import coordinator as coordinator_module

    coordinator_module._REBUILT_AFTER_FAST_START.discard(loaded_entry.entry_id)
    resync = _HeldResync()
    with (
        patch.object(DenonAvrDevice, "async_await_resync", resync.wait),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        await _restart_from_the_snapshot(hass, loaded_entry, hass_storage, layout=False)
        assert loaded_entry.runtime_data.start_path is StartPath.PRELOADED
        FakeTelnet.instances[-1].push("SSQSNZMAQS2 Radio", "SSQSNZMA END")
        await _settle(hass)
        resync.done.set()
        await _settle(hass)
        reload.assert_called_once_with(loaded_entry.entry_id)
    coordinator_module._REBUILT_AFTER_FAST_START.discard(loaded_entry.entry_id)


async def test_a_first_start_is_set_up_again_when_the_resync_brings_more(
    hass: HomeAssistant, receiver_network: Any, hass_storage: dict[str, Any]
) -> None:
    """Quick selects that come after the first answers get their entity at once.

    Before, the entities were built at the first answers and nothing looked
    again; the snapshot saved then lacked them too.
    """
    from custom_components.denonavr_plus import coordinator as coordinator_module

    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "192.0.2.10"}, minor_version=CONFIG_MINOR_VERSION)
    entry.add_to_hass(hass)
    coordinator_module._REBUILT_AFTER_FAST_START.discard(entry.entry_id)
    resync = _HeldResync()
    with (
        patch.object(DenonAvrDevice, "async_await_resync", resync.wait),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert entry.runtime_data.start_path is StartPath.FULL
        FakeTelnet.instances[-1].push("SSQSNZMAQS1 TV", "SSQSNZMA END")
        await _settle(hass)
        resync.done.set()
        await _settle(hass)
        reload.assert_called_once_with(entry.entry_id)
        key = f"{DOMAIN}.{entry.entry_id}.discovery"
        assert hass_storage[key]["data"]["quick_select_names"] == {"1": "TV"}
    coordinator_module._REBUILT_AFTER_FAST_START.discard(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_subwoofer_answered_another_way_sets_the_select_up_again(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Same unique id, other options: YES/NO before the restart, a count now (review 1.7, F3)."""
    from custom_components.denonavr_plus import coordinator as coordinator_module

    coordinator_module._REBUILT_AFTER_FAST_START.discard(loaded_entry.entry_id)
    resync = _HeldResync()
    with (
        patch.object(DenonAvrDevice, "async_await_resync", resync.wait),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        await _restart_from_the_snapshot(hass, loaded_entry, hass_storage)
        assert loaded_entry.runtime_data.start_path is StartPath.FAST
        FakeTelnet.instances[-1].push("SSSPCSWF 2SP", "SSSPC END")
        await _settle(hass)
        resync.done.set()
        await _settle(hass)
        reload.assert_called_once_with(loaded_entry.entry_id)
    coordinator_module._REBUILT_AFTER_FAST_START.discard(loaded_entry.entry_id)


async def test_a_snapshot_without_the_layout_starts_as_before(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """A snapshot from 1.2.x: the setup asks and waits once, then saves the layout."""
    key = f"{DOMAIN}.{loaded_entry.entry_id}.discovery"
    with patch("custom_components.denonavr_plus.avr.discovery.RESYNC_QUIET", 0.1):
        probes = await _restart_from_the_snapshot(hass, loaded_entry, hass_storage, layout=False)
        assert probes
        assert not loaded_entry.runtime_data.device.fast_start
        await asyncio.sleep(0.6)
        await hass.async_block_till_done()
    from custom_components.denonavr_plus.avr.discovery import LAYOUT_VERSION

    assert hass_storage[key]["data"]["layout_version"] == LAYOUT_VERSION



async def test_a_start_from_the_snapshot_keeps_the_signal_sensors_and_the_setup_port(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """The setup interface is read in the background: what it brought last time counts now."""

    async def slow(self: Any) -> None:
        await asyncio.sleep(30)

    with (
        patch.object(DenonAvrDevice, "_async_discover_setup_interface", slow),
        patch.object(hass.config_entries, "async_schedule_reload"),
    ):
        await _restart_from_the_snapshot(
            hass, loaded_entry, hass_storage, signal_supported=True, setup_port=11080
        )
        device = loaded_entry.runtime_data.device
        assert device.fast_start
        assert device.signal_supported
        assert device.setup_url.endswith(":11080/")
        sensor = hass.states.get(entity_id(hass, loaded_entry, "sensor_video_input_resolution"))
        assert sensor is not None and sensor.state != STATE_UNAVAILABLE
        assert await hass.config_entries.async_unload(loaded_entry.entry_id)


async def test_a_control_answered_at_an_earlier_start_sets_up_nothing_again(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """One late reply once kept a control; the snapshot holds more than the known answers."""
    from custom_components.denonavr_plus import coordinator as coordinator_module

    coordinator_module._REBUILT_AFTER_FAST_START.discard(loaded_entry.entry_id)
    answered = sorted(loaded_entry.runtime_data.device.discovery.answered | {"headphone_eq"})
    with (
        patch("custom_components.denonavr_plus.avr.discovery.RESYNC_QUIET", 0.1),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        await _restart_from_the_snapshot(hass, loaded_entry, hass_storage, answered=answered)
        assert "headphone_eq" in loaded_entry.runtime_data.device.discovery.answered
        await asyncio.sleep(1.2)
        await hass.async_block_till_done()
    reload.assert_not_called()


async def test_the_device_card_shows_the_dts_decoder_and_the_network_module(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    coordinator = loaded_entry.runtime_data
    info = coordinator.device.discovery.device
    info.firmware_version = "3.139.174"
    info.dts_version, info.network_module_version = "4.30.10.15", "Aios 6.5V"
    FakeTelnet.instances[-1].push("MV41")
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()
    device = dr.async_get(hass).async_get(coordinator.main_device_id)
    assert device is not None
    assert device.sw_version == "3.139.174 (DTS 4.30.10.15)"
    assert device.hw_version == "Aios 6.5V"


async def test_a_pushed_change_does_not_put_off_the_poll(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Every push restarted the poll timer; a chatty receiver was never polled."""
    from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

    main = next(
        state.entity_id
        for state in hass.states.async_all("number")
        if state.entity_id.endswith("_volume") and "zone_2" not in state.entity_id
    )
    with patch.object(DataUpdateCoordinator, "_schedule_refresh") as reschedule:
        FakeTelnet.instances[-1].push("MV41")
        await asyncio.sleep(0.15)
        await hass.async_block_till_done()
    assert hass.states.get(main).state == "-39.0"
    reschedule.assert_not_called()


async def test_http_only_raises_no_telnet_repair_and_polls_every_10_s(
    hass: HomeAssistant, receiver_network: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Telnet is never opened on purpose: no repair, and the HTTP poll stands in for good."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.10"},
        options={"http_only": True},
        minor_version=CONFIG_MINOR_VERSION,
    )
    entry.add_to_hass(hass)
    with patch.object(GoformClient, "async_get_status", AsyncMock(return_value=HTTP_OK)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await _pass(hass, freezer, 10)
    assert _issue(hass, entry) is None
    assert entry.runtime_data.update_interval == HTTP_FALLBACK_INTERVAL
    assert entry.runtime_data.device.http_reachable
