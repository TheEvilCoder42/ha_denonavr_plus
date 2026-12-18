"""The receiver's speaker and room setup as a report, and what changed (104, 114).

`report()` collects what the receiver says about its setup: speaker sizes,
crossovers, distances and levels per channel, and the Audyssey, tone and
subwoofer settings. The action `denonavr_plus.setup_report` returns it with
a readable text; the diagnostics carry it too.

`SetupWatch` keeps the last report in the entry's store. While Home
Assistant watches (telnet connected), changes are taken in quietly: they
come from you, here or at the receiver. What changed while it did not watch
(Home Assistant off, the receiver restarting after a firmware update or a
reset) is compared once the receiver has answered again, and a repair lists
the differences. Only values known before and after are compared, and only
the setup itself: the speakers and COMPARED_SETTINGS. Tone, Dynamic EQ and
the like change with the input on some receivers, and Home Assistant itself
changes some at a start (quiet mode's speech clarity).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN
from .helpers import enum_options, group_name, option_key

if TYPE_CHECKING:
    from .avr.device import DenonAvrDevice
    from .coordinator import DenonAvrConfigEntry

_LOGGER = logging.getLogger(__name__)

#: The settings the report lists, where the receiver has them.
SETTINGS = (
    "multeq",
    "dynamic_eq",
    "dynamic_volume",
    "reference_level_offset",
    "dirac_filter",
    "graphic_eq",
    "tone_control",
    "bass",
    "treble",
    "subwoofer_level",
    "lfe",
    "lpf_for_lfe",
    "subwoofer_mode",
    "room_size",
)
#: The settings that belong to the setup, compared after a time not watched.
COMPARED_SETTINGS = ("multeq", "dirac_filter", "subwoofer_mode", "lpf_for_lfe", "room_size")
#: One difference: the part, the item, the value before and after.
type Change = tuple[str, str, Any, Any]
#: The parts of the report and their headings in the action's text.
PARTS = {
    "speaker_sizes": "Speakers",
    "crossovers_hz": "Crossovers (Hz)",
    "distances": "Distances",
    "levels_db": "Levels (dB)",
    "settings": "Settings",
}
MARKER = "setup_report"
#: The kept report's form. A report of another form (an earlier version read
#: something differently) is replaced quietly: comparing it would name
#: changes no one made.
VERSION = 2
#: Seconds after the receiver is back before comparing: it answers the resync.
SETTLE = 15.0
#: The most differences a repair lists.
MAX_LISTED = 20


def report(device: DenonAvrDevice) -> dict[str, dict[str, Any]]:
    """The setup as the receiver reports it now; parts it did not report are empty."""

    state = device.state
    names = {channel.code: channel.name for channel in device.discovery.channels}
    configured = device.discovery.configured_channels

    def set_up(values: dict[str, float]) -> dict[str, float]:
        """The channels of speakers set up: the receiver reports every channel it has.

        The AVR-X2000 names the surround distances SLA and SRA (speaker set A).
        """

        return {
            names.get(code, code): value
            for code, value in values.items()
            if not configured or code in configured or (code.endswith("A") and code[:-1] in configured)
        }

    # The calibrated levels (SSLEV); the channel adjust (CV) only where the
    # receiver reports no others.
    levels = state.channel_levels or state.channel_trims
    # A crossover of a group without speakers sets nothing: an AVR-X2600H
    # with 5.1 reports one for each of its nine groups.
    speakers = device.profile.speakers
    absent = set(speakers.get("absent_tokens") or [speakers.get("absent_token", "NON")])
    return {
        "speaker_sizes": dict(sorted(state.speaker_sizes.items())),
        "crossovers_hz": {
            group: value
            for group, value in sorted(state.crossovers.items())
            if state.speaker_sizes.get(group) not in absent
        },
        # While a Dirac Live filter is active the receiver reports delays.
        "distances": {} if state.distance_unit == "delay" else set_up(state.channel_distances),
        "levels_db": set_up(levels),
        "settings": {key: state.values[key] for key in SETTINGS if state.values.get(key) is not None},
    }


def text(found: dict[str, dict[str, Any]]) -> str:
    """The report as Markdown, a list per part."""

    lines: list[str] = []
    for part, heading in PARTS.items():
        values = found.get(part) or {}
        if not values:
            continue
        lines.append(f"**{heading}**")
        lines.extend(f"- {key}: {value}" for key, value in values.items())
        lines.append("")
    return "\n".join(lines).strip() or "The receiver has not reported its setup yet."


def differences(before: dict[str, Any], after: dict[str, Any]) -> list[Change]:
    """What changed, for values known in both."""

    found: list[Change] = []
    for part in PARTS:
        old, new = before.get(part) or {}, after.get(part) or {}
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        for key in old.keys() & new.keys():
            if part == "settings" and key not in COMPARED_SETTINGS:
                continue
            if old[key] != new[key]:
                found.append((part, key, old[key], new[key]))
    return sorted(found, key=lambda change: (list(PARTS).index(change[0]), change[1]))


async def async_describe(hass: HomeAssistant, device: DenonAvrDevice, changes: list[Change]) -> list[str]:
    """The changes as lines in Home Assistant's language.

    The headings, the settings and their values come from the translations;
    speakers keep the receiver's own names, as their entities do.
    """

    language = hass.config.language
    texts = await async_get_translations(hass, language, "entity", [DOMAIN])
    texts |= await async_get_translations(hass, language, "selector", [DOMAIN])
    base = f"component.{DOMAIN}"

    def text(key: str, fallback: str) -> str:
        return texts.get(f"{base}.{key}") or fallback

    def size(token: Any) -> str:
        return text(f"selector.setup_size.options.{str(token).lower()}", str(token))

    def setting(key: str, value: Any) -> str:
        spec = device.profile.control(key)
        if spec is not None and spec.values:
            option = enum_options(spec)[2].get(str(value))
            if option is not None:
                return text(f"entity.select.{key}.state.{option}", str(value))
        return text(f"entity.select.{key}.state.{option_key(str(value))}", str(value))

    groups = {
        **device.profile.speakers.get("groups", {}),
        **{
            group: spec.get("double", [])
            for group, spec in device.profile.speakers.get("count_groups", {}).items()
            if isinstance(spec, dict)
        },
    }

    def speaker_group(code: str) -> str:
        return group_name(device.discovery, list(groups.get(code) or [code])) or code

    lines: list[str] = []
    for part, key, old, new in changes:
        heading = text(f"selector.setup_part.options.{part}", PARTS[part])
        if part == "speaker_sizes":
            item, before, after = speaker_group(key), size(old), size(new)
        elif part == "crossovers_hz":
            item, before, after = speaker_group(key), f"{old} Hz", f"{new} Hz"
        elif part == "distances":
            unit = device.state.distance_unit
            item, before, after = key, f"{old:.2f} {unit}", f"{new:.2f} {unit}"
        elif part == "levels_db":
            item, before, after = key, f"{old:+.1f} dB", f"{new:+.1f} dB"
        else:
            item = text(f"entity.select.{key}.name", key)
            before, after = setting(key, old), setting(key, new)
        lines.append(f"{heading}, {item}: {before} → {after}")
    return lines


def issue_id(entry_id: str) -> str:
    return f"setup_changed_{entry_id}"


class SetupWatch:
    """Keeps the last report and names what changed while no one watched."""

    def __init__(self, hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._connected = False
        # A comparison is due (after a start or a reconnect), and its timer.
        self._compare_due = True
        self._settle: CALLBACK_TYPE | None = None

    @callback
    def async_start(self) -> Callable[[], None]:
        unsub = self._entry.runtime_data.async_add_listener(self._updated)

        def stop() -> None:
            unsub()
            self._cancel()

        return stop

    def _cancel(self) -> None:
        if self._settle is not None:
            self._settle()
            self._settle = None

    @callback
    def _updated(self) -> None:
        coordinator = self._entry.runtime_data
        connected = bool(coordinator.device.telnet_connected) and coordinator.start_settled.is_set()
        if connected and not self._connected:
            # Started, or back after a drop: compare once it has answered.
            self._cancel()
            self._settle = async_call_later(self._hass, SETTLE, self._settled)
        elif not connected and self._connected:
            self._cancel()
            self._compare_due = True
        self._connected = connected
        if connected and not self._compare_due and self._settle is None:
            # Watching: what changes now is taken in quietly.
            self._store(report(coordinator.device))

    @callback
    def _settled(self, _now: Any) -> None:
        self._settle = None
        coordinator = self._entry.runtime_data
        now = report(coordinator.device)
        before = coordinator.markers.get(MARKER)
        if self._compare_due and isinstance(before, dict) and before.get("version") == VERSION:
            changed = differences(before, now)
            if changed:
                self._entry.async_create_background_task(
                    self._hass, self._async_raise(changed), "denonavr_plus setup changed"
                )
        self._compare_due = False
        self._store(now)

    def _store(self, now: dict[str, dict[str, Any]]) -> None:
        if any(now.values()):
            self._entry.runtime_data.markers.set(MARKER, {**now, "version": VERSION})

    async def _async_raise(self, changed: list[Change]) -> None:
        coordinator = self._entry.runtime_data
        listed = await async_describe(self._hass, coordinator.device, changed[:MAX_LISTED])
        if len(changed) > MAX_LISTED:
            listed.append(f"… (+{len(changed) - MAX_LISTED})")
        _LOGGER.info("The receiver's setup changed while not watched: %s", "; ".join(listed))
        # A new issue: one ignored before would hide these changes.
        ir.async_delete_issue(self._hass, DOMAIN, issue_id(self._entry.entry_id))
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            issue_id(self._entry.entry_id),
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="setup_changed",
            translation_placeholders={
                "model": coordinator.device.discovery.device.model_name or "Denon AVR",
                "changes": "\n".join(f"- {line}" for line in listed),
            },
        )
