"""Tests for setup_report.py: the setup as a report, and what changed unwatched."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.denonavr_plus import setup_report
from custom_components.denonavr_plus.const import DOMAIN

from .fakes import FakeTelnet

PLAYER = "media_player.avc_x3700h"


class _Later:
    def __init__(self) -> None:
        self.due: list[list[Any]] = []

    def call_later(self, _hass: HomeAssistant, _delay: float, action: Any) -> Any:
        entry = [action, True]
        self.due.append(entry)

        def cancel() -> None:
            entry[1] = False

        return cancel

    async def run(self, hass: HomeAssistant) -> None:
        for entry in [entry for entry in self.due if entry[1]]:
            entry[1] = False
            entry[0](None)
        await hass.async_block_till_done()


@pytest.fixture
def later(monkeypatch: pytest.MonkeyPatch) -> _Later:
    fake = _Later()
    monkeypatch.setattr(setup_report, "async_call_later", fake.call_later)
    return fake


async def _push(hass: HomeAssistant, *lines: str) -> None:
    FakeTelnet.instances[-1].push(*lines)
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()


def test_text_and_differences() -> None:
    before = {"settings": {"multeq": "AUDYSSEY", "bass": 0}, "distances": {"Center": 3.0}}
    after = {"settings": {"multeq": "OFF", "bass": 0, "treble": 1}, "distances": {"Center": 3.5}}
    assert setup_report.differences(before, after) == [
        ("distances", "Center", 3.0, 3.5),
        ("settings", "multeq", "AUDYSSEY", "OFF"),
    ]
    assert setup_report.differences({"settings": "broken"}, after) == []
    assert "**Settings**" in setup_report.text(after)
    assert "- multeq: OFF" in setup_report.text(after)
    assert setup_report.text({}) == "The receiver has not reported its setup yet."


async def test_the_action_returns_the_report(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    await _push(hass, "PSMULTEQ:AUDYSSEY", "PSBAS 50")
    result = await hass.services.async_call(
        DOMAIN, "setup_report", {"entity_id": PLAYER}, blocking=True, return_response=True
    )
    found = result[PLAYER]
    assert "multeq" in found["report"]["settings"]
    assert "**Settings**" in found["text"]


async def test_crossovers_only_of_speakers_set_up(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """AVR-X2600H diagnostics of 2026-12-05: a 5.1 setup, nine crossovers.

    Six were of groups without speakers; a change of all crossovers would
    have named them too.
    """
    await _push(
        hass,
        "SSSPCFRO SMA",
        "SSSPCCEN SMA",
        "SSSPCFRH NON",
        "SSCFRFRO 080",
        "SSCFRCEN 120",
        "SSCFRFRH 080",
        "SSCFRTPM 080",
    )
    found = setup_report.report(loaded_entry.runtime_data.device)["crossovers_hz"]
    assert found["FRO"] == 80 and found["CEN"] == 120
    assert "FRH" not in found
    # A group whose size is not reported keeps its crossover.
    assert found["TPM"] == 80


async def test_a_change_while_not_watched_is_named(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, later: _Later
) -> None:
    coordinator = loaded_entry.runtime_data
    await asyncio.wait_for(coordinator.start_settled.wait(), 10)
    await _push(hass, "PSMULTEQ:AUDYSSEY")
    await later.run(hass)  # the start's comparison: nothing kept before
    assert coordinator.markers.get(setup_report.MARKER)["settings"]["multeq"] is not None
    # Changed while watched: taken in quietly.
    await _push(hass, "PSMULTEQ:BYP.LR")
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, setup_report.issue_id(loaded_entry.entry_id)) is None
    kept = coordinator.markers.get(setup_report.MARKER)["settings"]["multeq"]
    # Telnet drops, the receiver restarts with Audyssey off, and comes back.
    telnet = FakeTelnet.instances[-1]
    telnet.connected = False
    telnet.set_available(False)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    telnet.connected = True
    telnet.set_available(True)
    await _push(hass, "PSMULTEQ:OFF")
    await later.run(hass)
    await hass.async_block_till_done()
    issue = issues.async_get_issue(DOMAIN, setup_report.issue_id(loaded_entry.entry_id))
    assert issue is not None
    assert kept == "BYP.LR"
    assert issue.translation_placeholders["changes"] == "- Settings, MultEQ: L/R Bypass → Off"


async def test_many_changes_are_cut_short(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    watch = setup_report.SetupWatch(hass, loaded_entry)
    await watch._async_raise([("settings", f"item{n}", 0, 1) for n in range(25)])
    issue = ir.async_get(hass).async_get_issue(DOMAIN, setup_report.issue_id(loaded_entry.entry_id))
    assert issue.translation_placeholders["changes"].endswith("- … (+5)")


def test_only_the_setup_itself_is_compared() -> None:
    """Tone and the like follow the input on some receivers: listed, not compared."""
    before = {"settings": {"multeq": "AUDYSSEY", "bass": 0, "dynamic_volume": "MED"}}
    after = {"settings": {"multeq": "AUDYSSEY", "bass": 3, "dynamic_volume": "OFF"}}
    assert setup_report.differences(before, after) == []
    assert "- bass: 3" in setup_report.text(after)


async def test_levels_are_the_calibrated_ones(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Audyssey's levels (SSLEV), not the channel adjust (CV)."""
    await _push(hass, "SSLEVFL 53", "CVFL 50")
    found = setup_report.report(loaded_entry.runtime_data.device)["levels_db"]
    assert list(found.values()) == [3.0]


async def test_new_changes_come_back_after_an_ignored_repair(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    watch = setup_report.SetupWatch(hass, loaded_entry)
    issue_id = setup_report.issue_id(loaded_entry.entry_id)
    await watch._async_raise([("settings", "multeq", "AUDYSSEY", "OFF")])
    ir.async_ignore_issue(hass, DOMAIN, issue_id, True)
    await watch._async_raise([("distances", "Center", 3.0, 3.5)])
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None and issue.dismissed_version is None
    assert "Center" in issue.translation_placeholders["changes"]


async def test_only_speakers_set_up_are_listed(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """A 5.1 setup: the receiver also reports the channels it has no speaker for."""
    device = loaded_entry.runtime_data.device
    device.discovery.configured_channels = {"FL", "FR", "C", "SL", "SR", "SW"}
    await _push(hass, "SSLEVFL 53", "SSLEVSBL 50", "SSLEVFHL 50", "SSSDEFL 0408", "SSSDESBL 0300", "SSSDESLA 0312M")
    found = setup_report.report(device)
    assert len(found["levels_db"]) == 1
    assert len(found["distances"]) == 2


async def test_distances_keep_their_unit_and_dirac_delays_are_left_out(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    device = loaded_entry.runtime_data.device
    await _push(hass, "SSSDEC 0360", "SSSDESTP 01F")
    assert await setup_report.async_describe(hass, device, [("distances", "Center", 3.6, 3.2)]) == [
        "Distances, Center: 3.60 ft → 3.20 ft"
    ]
    # With a Dirac Live filter the receiver reports delays, no distances.
    await _push(hass, "SSSDEC 0121", "SSSDESTP 01S")
    assert setup_report.report(device)["distances"] == {}


async def test_the_changes_are_named_in_home_assistants_language(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    hass.config.language = "de"
    lines = await setup_report.async_describe(
        hass,
        loaded_entry.runtime_data.device,
        [
            ("speaker_sizes", "CEN", "SMA", "NON"),
            ("crossovers_hz", "FRO", 80, 90),
            ("distances", "Center", 3.21, 3.5),
            ("levels_db", "Center", -2.0, 0.5),
            ("settings", "multeq", "AUDYSSEY", "OFF"),
            ("settings", "lpf_for_lfe", "120", "250"),
        ],
    )
    assert lines == [
        "Lautsprecher, Center: Klein → Keine",
        "Übergangsfrequenzen, Front: 80 Hz → 90 Hz",
        "Abstände, Center: 3.21 m → 3.50 m",
        "Pegel, Center: -2.0 dB → +0.5 dB",
        "Einstellungen, MultEQ: Referenz → Aus",
        "Einstellungen, LPF für LFE: 120 Hz → 250 Hz",
    ]


async def test_a_report_kept_by_an_earlier_version_is_replaced_quietly(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, later: _Later
) -> None:
    """2.0.0 kept the surround back's count (2SP); its presence (NON) is no change."""
    coordinator = loaded_entry.runtime_data
    await asyncio.wait_for(coordinator.start_settled.wait(), 10)
    coordinator.markers.set(setup_report.MARKER, {"speaker_sizes": {"SBK": "2SP"}, "settings": {}})
    await _push(hass, "SSSPCSBK NON", "SSSPCSBK 2SP")
    await later.run(hass)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, setup_report.issue_id(loaded_entry.entry_id)) is None
    kept = coordinator.markers.get(setup_report.MARKER)
    assert kept["version"] == setup_report.VERSION
    assert kept["speaker_sizes"]["SBK"] == "NON"


def test_each_receiver_keeps_its_own_repair() -> None:
    """With two receivers, one's comparison may not clear or replace the other's notice."""
    assert setup_report.issue_id("entry_a") != setup_report.issue_id("entry_b")
    assert "entry_a" in setup_report.issue_id("entry_a")
