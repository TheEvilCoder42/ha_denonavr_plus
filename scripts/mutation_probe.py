"""Put fixed defects back, one at a time, and see whether a test notices.

WHY (from Roomba+). An independent review there built defects it had
already fixed back into a copy of the integration, and two survived the
whole suite. A suite that passes says the code agrees with the tests; this
says whether the tests would catch the mistakes this project has actually
made -- here the findings of the three reviews of 2.0 and 2.1.

HOW. The repository is copied to a temporary directory (never changed in
place). For each mutation one exact piece of source is replaced, the test
files closest to it run, and the mutation counts as KILLED when a test
fails. Run it before each minor version:

    python scripts/mutation_probe.py              every mutation
    python scripts/mutation_probe.py R2 F5        some of them
    PYTHON=/path/to/python python scripts/mutation_probe.py

Not part of CI or `check_all.sh`: it takes minutes, and a survivor is a
question for a person -- which test is missing -- not a red build. What
the tests do check is that every mutation still applies
(tests/test_mutation_probe.py): a refactor that removes a piece of source
has to bring its mutation along.

ADDING ONE. A fix from a review adds the defect it fixed: the smallest
piece of source that brings it back, and the test files that should
notice.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = Path("custom_components") / "denonavr_plus"


@dataclass(frozen=True)
class Mutation:
    key: str
    why: str
    module: str
    old: str
    new: str
    tests: tuple[str, ...]


MUTATIONS: tuple[Mutation, ...] = (
    # ── Third review (2.0.1) ──
    Mutation(
        "R1", "a setup report kept by an earlier version is compared (false repair on update)",
        "setup_report.py",
        'isinstance(before, dict) and before.get("version") == VERSION:',
        "isinstance(before, dict):",
        ("tests/test_setup_report.py",),
    ),
    Mutation(
        "R2", "'Unknown' (no signal on an AVR-X2600H) counts as stereo",
        "sound_rules.py",
        '"NONE", "UNKNOWN"})',
        '"NONE"})',
        ("tests/test_sound_rules.py",),
    ),
    Mutation(
        "R3", "an own chime URL appears in the diagnostics",
        "diagnostics.py",
        "TO_REDACT | {CONF_HOST, chime.OPT_CHIME_URL}",
        "TO_REDACT | {CONF_HOST}",
        ("tests/test_diagnostics.py",),
    ),
    Mutation(
        "R4", "an activity from standby leaves its zone off",
        "activities.py",
        "    if not coordinator.data.zone(activity.zone).power:",
        "    if False:",
        ("tests/test_activities.py",),
    ),
    Mutation(
        "R5", "quiet mode switches a speech clarity switch that is not set up",
        "quiet.py",
        "        if state is None or state.state == STATE_UNAVAILABLE:\n            return\n",
        "",
        ("tests/test_quiet.py",),
    ),
    Mutation(
        "R6", "nothing is remembered below quiet mode's or an activity's limit",
        "input_volume.py",
        "return limited and volume >= _volume.ceiling_raw(coordinator.device, zone_id, options)",
        "return limited",
        ("tests/test_input_volume.py",),
    ),
    Mutation(
        "R7", "an announcement's signal counts as a kind (sound by signal)",
        "sound_rules.py",
        "        if MAIN_ZONE in coordinator.announcing:\n            # The announcement's signal",
        "        if False:\n            # The announcement's signal",
        ("tests/test_sound_rules.py",),
    ),
    Mutation(
        "R8", "sound by signal offered on a receiver that never names its decoder",
        "options_flow.py",
        "                if self._reports_decoder():",
        "                if True:",
        ("tests/test_options_flow.py",),
    ),
    Mutation(
        "R9", "a chime that cannot play stops the announcement",
        "media_player.py",
        "except (HomeAssistantError, CommandNotSent) as err:\n                    _LOGGER.debug(\"The chime",
        "except KeyError as err:\n                    _LOGGER.debug(\"The chime",
        ("tests/test_chime.py",),
    ),
    Mutation(
        "R10", "the quiet step drops speech clarity it does not show",
        "options_flow.py",
        "user_input.get(quiet.OPT_QUIET_CLARITY, quiet.settings(dict(options)).clarity)",
        "user_input.get(quiet.OPT_QUIET_CLARITY, False)",
        ("tests/test_options_flow.py",),
    ),
    Mutation(
        "R11", "a bring-down that was not sent is not tried again (quiet mode)",
        "quiet.py",
        "            # Tried again with the next report.\n            self._brought_down.pop(zone_id, None)\n",
        "",
        ("tests/test_quiet.py",),
    ),
    Mutation(
        "R11b", "a bring-down that was not sent is not tried again (activity)",
        "activities.py",
        "            # Tried again with the next report.\n            self._brought_down.pop(zone_id, None)\n",
        "",
        ("tests/test_activities.py",),
    ),
    Mutation(
        "F11", "the chime's address is signed again (long URL)",
        "chime.py",
        "+ CHIME_PATH + CHIME_QUERY",
        "+ CHIME_PATH",
        ("tests/test_chime.py",),
    ),
    # ── Second review (2.0.0) ──
    Mutation(
        "S1", "an announcement ends an activity and its limit",
        "activities.py",
        "            if zone_id in coordinator.announcing or zone.power is None:",
        "            if zone.power is None:",
        ("tests/test_activities.py",),
    ),
    Mutation(
        "S2", "the chime counts the music before it as the chime",
        "chime.py",
        '            if was_playing:\n                await until(lambda now: now != "play")\n',
        "",
        ("tests/test_chime.py",),
    ),
    Mutation(
        "S3", "the setup report takes the channel adjust before the calibrated levels",
        "setup_report.py",
        "levels = state.channel_levels or state.channel_trims",
        "levels = state.channel_trims or state.channel_levels",
        ("tests/test_setup_report.py",),
    ),
    Mutation(
        "S4", "an ignored setup repair hides later changes",
        "setup_report.py",
        "        ir.async_delete_issue(self._hass, DOMAIN, issue_id(self._entry.entry_id))\n",
        "",
        ("tests/test_setup_report.py",),
    ),
    Mutation(
        "S5", "the activity select restores an activity whose zone left its input",
        "select.py",
        "if activity is not None and self._on_input(activity):",
        "if activity is not None:",
        ("tests/test_select.py",),
    ),
    Mutation(
        "S6", "tone and Dynamic Volume, which follow the input, count as setup changes",
        "setup_report.py",
        '            if part == "settings" and key not in COMPARED_SETTINGS:\n                continue\n',
        "",
        ("tests/test_setup_report.py",),
    ),
    Mutation(
        "S7", "one zone that fails stops the other zones (all zones off)",
        "all_zones.py",
        "            first = first or err",
        "            raise",
        ("tests/test_all_zones.py",),
    ),
    # ── First review (2.0.0) and the HA 2026.12 fix ──
    Mutation(
        "T1", "a TV turned on with the input chosen in standby leaves the main zone off",
        "tv_follow.py",
        "            if not coordinator.data.zone(MAIN_ZONE).power:",
        "            if False:",
        ("tests/test_tv_follow.py",),
    ),
    # ── From diagnostics (2.0.1) ──
    Mutation(
        "D1", "the AVR-X2000's distances with their unit are not read",
        "avr/parser.py",
        '        raw = raw.removesuffix("M")\n',
        "",
        ("tests/test_avr_parser.py",),
    ),
    Mutation(
        "D2", "the surround back shows the speaker count kept for it",
        "avr/parser.py",
        'state.speaker_sizes[group] = values.get("size", value)',
        "state.speaker_sizes[group] = value",
        ("tests/test_avr_parser.py",),
    ),
    Mutation(
        "D3", "the setup report lists channels without a speaker",
        "setup_report.py",
        "if not configured or code in configured or",
        "if True or code in configured or",
        ("tests/test_setup_report.py",),
    ),
    Mutation(
        "D4", "the picture check blames the TV from the receiver's HDMI diagnosis",
        "picture_check.py",
        '        found.append(Finding("hdr_lost", {"input": in_hdr}))',
        '        found.append(Finding("hdr_tv" if data.hdmi_sink.get("HDR") == "NO" else "hdr_lost", {"input": in_hdr}))',
        ("tests/test_picture_check.py",),
    ),
    Mutation(
        "D5", "every Dolby signal is multichannel, also Dolby Digital 2.0 from a TV",
        "sound_rules.py",
        'count = len(str(channels).split()) if channels else _format_channels(state.readonly.get("audio_format"))',
        "count = len(str(channels).split()) if channels else None",
        ("tests/test_sound_rules.py",),
    ),
    Mutation(
        "D6", "a new channel layout without SSINFAISFOR leaves the audio format as it was",
        "avr/refresh.py",
        "        self._refresh_on_new_line(line)\n",
        "",
        ("tests/test_avr_refresh.py",),
    ),
    Mutation(
        "D7", "the setup report lists crossovers of groups without speakers",
        "setup_report.py",
        "            if state.speaker_sizes.get(group) not in absent\n",
        "",
        ("tests/test_setup_report.py",),
    ),
    Mutation(
        "D8", "a combined sound mode is sent as its name, which an AVR-X2600H ignores",
        "avr/device.py",
        "        commandless = self._without_sound_mode_command(name)\n",
        "        commandless = False\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D9", "a combined sound mode is not picked by its number first",
        "avr/device.py",
        "        elif await self._set_sound_mode_by_act(name) or await self._pick_sound_mode(name):\n",
        "        elif False:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D11", "a mode picked over HTTP counts as chosen without asking the list",
        "avr/device.py",
        '        return self._state.values.get("sound_mode_display") == name\n',
        "        return True\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D12", "Dolby Digital counts as its own command, though MSDOLBY DIGITAL cycles inside the family",
        "avr/protocol_profile.json",
        '    "Multi Ch Stereo": "MCH STEREO"\n',
        '    "Multi Ch Stereo": "MCH STEREO",\n    "Dolby Audio - Dolby Digital": "DOLBY DIGITAL"\n',
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D13", "a mode of another group is picked without its group first",
        "avr/device.py",
        "        if self._telnet.connected and self._needs_its_group(name):\n",
        "        if False:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D14", "an NG answer to SetSoundModeList is waited out",
        "avr/device.py",
        "        if answer is None or appcommand.refused(answer):\n",
        "        if answer is None:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D15", "the pick takes the OPSML number, not the position in the receiver's list",
        "avr/device.py",
        "        number = names.index(name) + 1 if name in names else self._discovery.current_sound_mode_numbers.get(name)\n",
        "        number = self._discovery.current_sound_mode_numbers.get(name)\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D16", "the pick leaves out the app's GetSoundMode and SetSoundMode genre",
        "avr/device.py",
        "        if genre is not None:\n",
        "        if False:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D17", "the list read after a pick counts OPSMLALL lines and waits for quiet",
        "avr/device.py",
        "            lambda line: line.startswith(head),\n"
        "            lambda: self._telnet.async_send(query),\n"
        "            SOUND_MODE_REPLY,\n"
        "            last=lambda line: line.strip() == end,\n",
        "            lambda line: line.startswith(head.strip()),\n"
        "            lambda: self._telnet.async_send(query),\n"
        "            SOUND_MODE_REPLY,\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D18", "a query already waiting is queued again",
        "avr/transport/telnet.py",
        "            if command not in self._queries:\n                self._queries.append(command)\n",
        "            self._queries.append(command)\n",
        ("tests/test_avr_telnet.py",),
    ),
    Mutation(
        "D19", "an empty rx to GetSoundMode is asked again at every choice",
        "avr/device.py",
        "            self._sound_mode_appcommand = False\n",
        "",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D20", "ACT without a soundMode is asked again at every choice",
        "avr/device.py",
        "        if config is None:\n            self._sound_mode_act = False\n",
        "        if config is None:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D21", "ACT sends the first ID of the profile, not the one the receiver lists",
        "avr/device.py",
        "        value = (listed or values)[0]\n",
        "        value = values[0]\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D22", "a mode whose MS command is not answered is not stepped to",
        "avr/device.py",
        '        if replies or self._state.values.get("sound_mode_display") == name:\n',
        "        if True:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D23", "a SetAudioConfig without an answer is tried again at every choice",
        "avr/device.py",
        "        if status is None:\n",
        "        if False:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D24", "an empty rx is not asked again as Denon's AVR Remote writes it",
        "avr/device.py",
        "        if appcommand.unanswered(groups) and not await self._find_answered_sound_mode_request():\n",
        "        if appcommand.unanswered(groups):\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D25", "the way of writing that answered is not kept for the pick",
        "avr/device.py",
        "                self._sound_mode_variant = variant\n",
        "",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D26", "the pick waits for the whole answer of SetAudioConfig",
        "avr/device.py",
        "        await asyncio.wait({task}, timeout=SOUND_MODE_REPLY)\n",
        "        await task\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D27", "ACT goes out without the HEOS SDK's agent",
        "avr/transport/upnp.py",
        '            f"USER-AGENT: {SDK_AGENT}\\r\\n\\r\\n"\n',
        '            "\\r\\n"\n',
        ("tests/test_avr_upnp.py",),
    ),
    Mutation(
        "D28", "the whole configuration is not tried when the mode alone does not take",
        "avr/device.py",
        "        if config.document:\n",
        "        if False:\n",
        ("tests/test_avr_device.py",),
    ),
    # ── Protocol tables (2.0.8): commands, not reports ──
    Mutation(
        "D29", "a mode whose token the documents give only as a report is sent as its name",
        "avr/protocol_profile.json",
        '"commands": ["MOVIE",',
        '"commands": ["NEURAL:X", "DTS VIRTUAL:X", "MOVIE",',
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D30", "a mode before the current one is not reached backwards with MSLEFT",
        "avr/device.py",
        "        if current in modes and current != name:\n",
        "        if current in modes and modes.index(current) < target:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D31", "MSDOLBY DIGITAL is taken as the way in from inside the Dolby modes",
        "avr/device.py",
        "            if family and family[0] == mode and not current.startswith(prefix):\n",
        "            if family and family[0] == mode:\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D32", "the first way found is taken, not the one with the fewest changes of mode",
        "avr/device.py",
        "        return min(ways, key=lambda way: (len(way), way.count(SOUND_MODE_STEP_BACK))) if ways else None\n",
        "        return ways[0] if ways else None\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D33", "ARC and eARC, reported only, are sent as SDARC and SDEARC",
        "select.py",
        "        if value in self._spec.reported_only:\n",
        "        if False:\n",
        ("tests/test_select.py",),
    ),
    Mutation(
        "D34", "the main zone offers the Zone 2 auto standby times",
        "avr/protocol_profile.json",
        '"values": ["OFF", "15M", "30M", "60M"], "labels": ["Off", "15 min", "30 min", "60 min"]',
        '"values": ["OFF", "15M", "30M", "60M", "2H"], "labels": ["Off", "15 min", "30 min", "60 min", "2 h"]',
        ("tests/test_select.py",),
    ),
    Mutation(
        "D35", "the receivers of 2010 to 2012 get 1 s after PWON, not the 4 s of their documents",
        "avr/device.py",
        "            self._telnet.power_on_settle = generation.power_on_settle\n",
        "            pass\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D36", "the telnet client keeps 1 s after PWON whatever it is told",
        "avr/transport/telnet.py",
        "            gap = self.power_on_settle if command == _POWER_ON_COMMAND else COMMAND_SPACING\n",
        "            gap = POWER_ON_SETTLE if command == _POWER_ON_COMMAND else COMMAND_SPACING\n",
        ("tests/test_avr_telnet.py",),
    ),
    Mutation(
        "D37", "the favorite stations of an AVR-X4000 are not in the source menu",
        "media_player.py",
        "        extra = [*self._quick_select_sources(), *self._favorite_station_sources(), *self._favorite_sources()]\n",
        "        extra = [*self._quick_select_sources(), *self._favorite_sources()]\n",
        ("tests/test_media_player.py",),
    ),
    Mutation(
        "D38", "DTS Neural:X has no ACT ID and goes the app's slower way (AVR-X2600H)",
        "avr/protocol_profile.json",
        '    "DTS Neural:X": ["NEURAL_X", "DTS_NEURAL_X"],\n',
        "",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D39", "the mode list is read twice more after ACT already showed the mode (AVR-X2600H)",
        "avr/device.py",
        "            # per switch (diagnostics of 2026-12-06).\n            return\n",
        "            # per switch (diagnostics of 2026-12-06).\n            pass\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D40", "every mode change reads the whole speaker setup again (AVR-X2600H)",
        "avr/protocol_profile.json",
        '        "queries": ["CV?"],\n        "on": ["MS", "SI"],',
        '        "queries": ["CV?", "SSLEV ?", "SSSPC ?", "SSCFR ?", "SSSDE ?"],\n        "on": ["MS", "SI"],',
        ("tests/test_avr_refresh.py",),
    ),
    Mutation(
        "D41", "the receiver test writes the containment amount with LFC off (AVR-X4000)",
        "avr/command_test.py",
        '    "containment_amount": (("low_frequency_containment", True),),\n',
        "",
        ("tests/test_avr_command_test.py",),
    ),
    Mutation(
        "D42", "a jump up beyond the largest jump goes at once",
        "media_player_fade.py",
        "or target - current <= limit:",
        "or target - current <= limit or True:",
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        "D43", "switching on during a fade before off still switches off",
        "media_player.py",
        "        # Switched on during a fade before off: it stays on.\n        self._stop_fading_off()\n",
        "",
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        "D44", "an unavailable room sensor counts as an empty room",
        "empty_room.py",
        "if state is None or state.state != STATE_OFF:",
        'if state is None or state.state == "on":',
        ("tests/test_empty_room.py",),
    ),
    Mutation(
        "D45", "a wake-up with an unknown source switches the zone on first",
        "media_player_fade.py",
        "            self._source_target(source)\n",
        "            pass\n",
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D46', "a fade cancelled by a second off clears the second one's state",
        'media_player_fade.py',
        '            if self._fade_task is me:\n                self._end_fade()\n',
        '            self._end_fade()\n',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D47', 'a fade that follows another starts its memory at the lower volume',
        'media_player_fade.py',
        '            self._fade(start if before is None else before, start, target, seconds, then),',
        '            self._fade(start, start, target, seconds, then),',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D48', 'a duck during the fade before off keeps the zone on',
        'media_player_fade.py',
        '        if self._fading_off:\n            return\n        await super().async_duck(db, duration)',
        '        await super().async_duck(db, duration)',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D49', 'an announcement during the fade before off keeps the zone on afterwards',
        'media_player.py',
        '            await self._async_off_now()\n',
        '            pass\n',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D50', 'the volume before the fade comes back during an announcement',
        'media_player_fade.py',
        '        if not isinstance(faded, dict) or self.coordinator.announcing:',
        '        if not isinstance(faded, dict):',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D51', 'a source chosen during the fade before off lets it go off',
        'media_player.py',
        '        code, quick, station, favorite = self._source_target(source)\n        # A source chosen during a fade before off: the zone stays on.\n        self._stop_fading_off()',
        '        code, quick, station, favorite = self._source_target(source)',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D52', 'the Music switch during the fade before off lets it go off',
        'music_zone.py',
        '        stop()\n',
        '        pass\n',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D53', 'the per-input volume remembers the steps of a fade',
        'input_volume.py',
        '        if zone_id in coordinator.ducked or zone_id in coordinator.moving:',
        '        if zone_id in coordinator.ducked:',
        ("tests/test_media_player_fade.py", "tests/test_input_volume.py"),
    ),
    Mutation(
        'D54', "a wake-up's source gets its own remembered volume over the rise",
        'media_player_fade.py',
        '        coordinator.volume_held[self._zone.id] = time.monotonic() + duration + WAKE_HOLD_EXTRA\n',
        '',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D55', 'each sleep report during the fade starts it again, lower',
        'media_player_fade.py',
        '        if minutes == self._sleep_minutes or self._fade_task is not None or self._sleep_faded:',
        '        if minutes == self._sleep_minutes:',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D56', 'off during a sleep fade forgets the volume to bring back',
        'media_player.py',
        '            self._remember_fade(before, volume)\n        await self._async_switch_off(whole)',
        '            pass\n        await self._async_switch_off(whole)',
        ("tests/test_media_player_fade.py",),
    ),
    Mutation(
        'D57', 'zone 3 offers a sleep fade it has no timer for',
        'options_flow.py',
        '            if zone in SLEEP_TIMER_ZONES:',
        '            if True:',
        ("tests/test_options_flow.py",),
    ),
    Mutation(
        "D58", "an equalizer edit from a card is staged off the receiver's 0.5 dB grid",
        "avr/graphic_eq.py",
        "        self._pending[tag] = min(high, max(low, round(db / step) * step))\n",
        "        self._pending[tag] = db\n",
        ("tests/test_avr_graphic_eq.py",),
    ),
    Mutation(
        "D59", "a receiver without its model is set up as Denon AVR instead of from the last discovery",
        "coordinator.py",
        "                # as \"Denon AVR\", as the config flow named it.\n                raise ConnectionError(\"the receiver did not name its model yet\")\n",
        "                # as \"Denon AVR\", as the config flow named it.\n                pass\n",
        ("tests/test_coordinator.py",),
    ),
    Mutation(
        "D60", "the full setup follows before the receiver names its model again",
        "coordinator.py",
        "                # Still without the model it named before (see async_setup).\n                raise ConnectionError(\"the receiver did not name its model yet\")\n",
        "                # Still without the model it named before (see async_setup).\n                pass\n",
        ("tests/test_coordinator.py",),
    ),
    Mutation(
        "D61", "a garbled Deviceinfo document ends the setup with an error",
        "avr/transport/goform.py",
        "        except UnicodeDecodeError as err:\n",
        "        except ZeroDivisionError as err:\n",
        ("tests/test_avr_goform.py",),
    ),
    Mutation(
        "D62", "a receiver switched off starts from the kept description as if it answered",
        "avr/discovery.py",
        "            if kept is None or not self._goform.last_garbled:\n",
        "            if kept is None:\n",
        ("tests/test_coordinator.py",),
    ),
    Mutation(
        "D63", "a known receiver without its model is not set up from its kept description",
        "avr/discovery.py",
        "        kept = _kept_device_info(snapshot)\n        if kept is None:\n            return text\n",
        "        kept = None\n        if kept is None:\n            return text\n",
        ("tests/test_coordinator.py",),
    ),
    Mutation(
        "D64", "the last good description is not kept with the snapshot",
        "avr/discovery.py",
        "            \"device_info_xml\": self._device_info_xml,\n",
        "            \"device_info_xml\": None,\n",
        ("tests/test_coordinator.py",),
    ),
    Mutation(
        "D65", "the names HDMI devices give themselves are taken as inputs (\"END\")",
        "avr/parser.py",
        "        if skip and remainder.startswith(skip):\n",
        "        if False:\n",
        ("tests/test_avr_parser.py",),
    ),
    Mutation(
        "D66", "a snapshot keeps the HDMI device names as inputs",
        "avr/parser.py",
        "        if not source.code.startswith(_AUTO_RENAME)\n",
        "        if True\n",
        ("tests/test_avr_parser.py",),
    ),
    Mutation(
        "D67", "DA ? is not asked on DAB",
        "avr/media.py",
        "            if dab and self._state.values.get(\"tuner_band\") == dab.get(\"band\"):\n",
        "            if False:\n",
        ("tests/test_avr_media.py",),
    ),
    Mutation(
        "D68", "the DAB station does not title the tuner",
        "media_player.py",
        "        if station := self._dab_value(\"dab_station\"):\n            return station\n",
        "",
        ("tests/test_media_player.py",),
    ),
    Mutation(
        "D69", "the DAB details stay after the tuner leaves DAB",
        "media_player.py",
        "        if values.get(\"tuner_band\") != \"DAB\" or not values.get(key):\n",
        "        if not values.get(key):\n",
        ("tests/test_media_player.py",),
    ),
    Mutation(
        "D70", "a preset holding a frequency is shown as six digits",
        "avr/parser.py",
        "            return frequency_label(int(words[0])) if int(words[0]) else None\n",
        "            return words[0]\n",
        ("tests/test_avr_parser.py",),
    ),
    Mutation(
        "D71", "the preset names are asked every round",
        "avr/media.py",
        "            or tuner_plays in self._tuner_names_asked\n",
        "            or False\n",
        ("tests/test_avr_media.py",),
    ),
    Mutation(
        "D72", "a stored preset keeps its old name",
        "avr/tuner.py",
        "        self._tuner_names_asked = set()\n",
        "",
        ("tests/test_avr_media.py",),
    ),
    Mutation(
        "D73", "the browser shows the presets by number only",
        "media_browser.py",
        "            self._tuner_preset_item(code, f\"{code} {names[code]}\" if code in names else code)\n",
        "            self._tuner_preset_item(code, code)\n",
        ("tests/test_media_browser.py",),
    ),
    Mutation(
        "D74", "a receiver without a tuner is asked for preset names",
        "avr/media.py",
        "            or not any(source.code in tuners for source in self._discovery.sources)\n",
        "            or False\n",
        ("tests/test_avr_media.py",),
    ),
    Mutation(
        "D75", "a module reads a media player name HA 2027.1 deprecates (warning, report to the author)",
        "all_zones.py",
        "from .media_player_const import ATTR_MEDIA_VOLUME_MUTED, SERVICE_VOLUME_MUTE\n",
        "from homeassistant.components.media_player import ATTR_MEDIA_VOLUME_MUTED, SERVICE_VOLUME_MUTE\n",
        ("tests/test_media_player_const.py",),
    ),
    Mutation(
        "D76", "the setup value the receiver has is written again (HTTP 500)",
        "avr/setup_page.py",
        "        if not control.get(\"dynamic\") and self.value(control_id) == wire:\n",
        "        if False:\n",
        ("tests/test_avr_setup_page.py",),
    ),
    Mutation(
        "D77", "a setup value taken despite an error answer is reported as refused",
        "avr/setup_page.py",
        "            if control.get(\"dynamic\") or self.value(control_id) != wire:\n",
        "            if True:\n",
        ("tests/test_avr_setup_page.py",),
    ),
    Mutation(
        "D78", "the input setting the receiver has is written again",
        "avr/setup_page.py",
        "        if item[\"value\"] == wire:\n",
        "        if False:\n",
        ("tests/test_avr_setup_page.py",),
    ),
    Mutation(
        "D79", "an input setting taken despite an error answer is reported as refused",
        "avr/setup_page.py",
        "            if self._item_value(collection_id, slot) != wire:\n                raise SetupWriteError(collection_id)\n",
        "            raise SetupWriteError(collection_id)\n",
        ("tests/test_avr_setup_page.py",),
    ),
    Mutation(
        "D80", "the tuner preset select shows numbers only where the receiver names its presets",
        "select.py",
        "        return f\"{code} {name}\" if name else code\n",
        "        return code\n",
        ("tests/test_select.py",),
    ),
    Mutation(
        "D81", "a named tuner preset option is sent with its name",
        "select.py",
        "option.split(\" \", 1)[0])\n",
        "option)\n",
        ("tests/test_select.py",),
    ),
    Mutation(
        "D82", "the receiver loses the room of the old device in a move",
        "move.py",
        "            _carry_device(hass, item.device_id, main.device_id)\n",
        "            pass\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D83", "a move replaces the room the receiver has here",
        "move.py",
        "    if ours.area_id is None and old.area_id:\n",
        "    if old.area_id:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D84", "a zone off in the official integration is on after the move",
        "move.py",
        "    zones_off = _zones_off_there(hass, old, ours) if old.domain == OFFICIAL else []\n",
        "    zones_off = []\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D85", "a zone with an entity there is disabled for a missing option",
        "move.py",
        "        on = bool(old.options[option]) if option in old.options else option.capitalize() in theirs\n",
        "        on = bool(old.options.get(option))\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D86", "undoing the move leaves the zone disabled by the move",
        "move.py",
        "            devices.async_update_device(device_id, disabled_by=None)\n",
        "            pass\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D87", "the receiver's player in Denon HEOS is not offered at setup",
        "config_flow.py",
        "        if player is not None and player.disabled_by is None:\n            self._heos = heos\n",
        "",
        ("tests/test_config_flow.py",),
    ),
    Mutation(
        "D88", "the Denon HEOS entry is disabled at setup like the receiver's own integration",
        "config_flow.py",
        "        if self._heos is not None:\n            self._move.append(self._heos.entry_id)\n",
        "        if self._heos is not None:\n            self._move.append(self._heos.entry_id)\n            await move.async_disable(self.hass, self._heos)\n",
        ("tests/test_config_flow.py",),
    ),
    Mutation(
        "D89", "next to the official player the HEOS player takes the main zone",
        "move.py",
        "    if moved.entry_disabled and main is not None and not taken:\n",
        "    if moved.entry_disabled and main is not None:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D90", "Denon HEOS is disabled although it has other HEOS devices",
        "move.py",
        "    if heos_only_this_receiver(hass, heos, found):\n",
        "    if True:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D91", "the pending HEOS part runs before the receiver's own integration",
        "move.py",
        "key=lambda item: item.domain == HEOS)",
        "key=lambda item: item.domain != HEOS)",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D92", "undoing the move leaves the HEOS player disabled",
        "move.py",
        "                registry.async_update_entity(entity_id, disabled_by=None)\n",
        "                pass\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D93", "automations using a HEOS player left behind are not listed",
        "move_check.py",
        "                found += _renamed_in_text(owner, node, replace, grouped=grouped)\n",
        "",
        ("tests/test_move_check.py", "tests/test_move.py",),
    ),
    Mutation(
        "D94", "heos queue actions are listed without their replacement",
        "move_check.py",
        "        return [Finding(owner, action, _HEOS_ACTIONS.get(action, NONE))]\n",
        "        return [Finding(owner, action, NONE)]\n",
        ("tests/test_move_check.py", "tests/test_move.py",),
    ),
    Mutation(
        "D95", "the HEOS player next to this integration is not offered as a repair",
        "__init__.py",
        "    hass.async_create_background_task(\n        move.async_update_heos_issue(hass, entry), \"denonavr_plus heos repair\", eager_start=False\n    )\n",
        "",
        ("tests/test_init.py",),
    ),
    Mutation(
        "D96", "a setup taking only the HEOS player skips the control connection check",
        "config_flow.py",
        "        if not (self._old and self._move) and not self._without_telnet",
        "        if not self._move and not self._without_telnet",
        ("tests/test_config_flow.py",),
    ),
    Mutation(
        "D97", "heos actions of other HEOS speakers are listed after a HEOS move (review 2.1.4)",
        "move_check.py",
        "        if not any(target in mine for target in _targets(node)):\n            return []\n",
        "",
        ("tests/test_move_check.py", "tests/test_move.py",),
    ),
    Mutation(
        "D98", "a loaded HEOS player is handed over while Denon HEOS stays on (review 2.1.4)",
        "move.py",
        "    if moved.entry_disabled and main is not None and not taken:\n",
        "    if main is not None and not taken:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D99", "a HEOS player the user disabled takes the main zone (review 2.1.4)",
        "move.py",
        "    if found is None or player is None or player.disabled_by is not None:\n",
        "    if found is None or player is None:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D100", "the HEOS move drops the findings of the official move (review 2.1.4)",
        "move.py",
        "    found = findings(_configurations(hass), _replacements(hass, entry, moves))\n",
        "    found = findings(_configurations(hass), _replacements(hass, entry, moves[-1:]))\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D101", "a HEOS player in another speaker's group gets a replacement it cannot take (review 2.1.4)",
        "move_check.py",
        "        Finding(owner, found, NONE if grouped else replace.renamed[found])\n",
        "        Finding(owner, found, replace.renamed[found])\n",
        ("tests/test_move_check.py", "tests/test_move.py",),
    ),
    Mutation(
        "D102", "the HEOS repair comes back after the HEOS move (review 2.1.4)",
        "move.py",
        "        or moved\n",
        "",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D103", "the official move after the HEOS one removes the HEOS player (review 2.1.4)",
        "move.py",
        "        if counterpart.entity_id in from_heos:\n",
        "        if False:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D104", "the HEOS move loses the name given in the HEOS app (review 2.1.4)",
        "move.py",
        "        _carry_device(hass, found.id, main.device_id)\n",
        "        pass\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D105", "the HEOS repair is offered while the official integration still runs (review 2.1.4)",
        "move.py",
        "        or running_old_entries(hass, entry)\n",
        "",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D106", "the HEOS part waits with HEOS off here (review 2.1.4)",
        "move.py",
        "        if coordinator is None or not coordinator.device.heos_enabled:\n",
        "        if coordinator is None:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D107", "the HEOS repair is marked as fixed with nothing taken over (review 2.1.4)",
        "repairs.py",
        "            if await move.async_move_heos(self.hass, entry, old) is None:\n                return self.async_abort(reason=\"heos_player_not_found\")\n",
        "            await move.async_move_heos(self.hass, entry, old)\n",
        ("tests/test_repairs.py",),
    ),
    Mutation(
        "D108", "two HEOS devices of the receiver's name: one is offered (review 2.1.4)",
        "move.py",
        "    return named[0] if len(named) == 1 else None\n",
        "    return named[0] if named else None\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D109", "the HEOS player id is not waited for (review 2.1.4)",
        "move.py",
        "        await asyncio.sleep(0.5)\n",
        "        return pid\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D110", "the room and name come from any old device, zones get none (review of #9)",
        "move.py",
        "        if main is not None and counterpart.unique_id == main.unique_id:\n",
        "        if main is not None:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D111", "a zone player loses the room of the old device (review of #9)",
        "move.py",
        "                devices.async_update_device(zone.id, area_id=old_device.area_id)\n",
        "                pass\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D112", "a zone in a room of its own is moved to the old device's room (review of #9)",
        "move.py",
        "            if old_device is not None and old_device.area_id and zone.area_id is None:\n",
        "            if old_device is not None and old_device.area_id:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D113", "a name given to the receiver here is replaced (review of #9)",
        "move.py",
        "    if ours.name_by_user is None and shown and shown != ours.name:\n",
        "    if shown and shown != ours.name:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D114", "a zone the user had off is switched on by undo (review of #9)",
        "move.py",
        "        if device is None or device.disabled_by is not None:\n",
        "        if device is None:\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D115", "a leftover entity beats an explicit zone option (review of #9)",
        "move.py",
        "        on = bool(old.options[option]) if option in old.options else option.capitalize() in theirs\n",
        "        on = bool(old.options.get(option)) or option.capitalize() in theirs\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D116", "zones are disabled on moves from Denon AVR (LaserGuruGuy) too (review of #9)",
        "move.py",
        "    zones_off = _zones_off_there(hass, old, ours) if old.domain == OFFICIAL else []\n",
        "    zones_off = _zones_off_there(hass, old, ours)\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D117", "a second run forgets the zones the first disabled (review of #9)",
        "move.py",
        "        return Moved.from_dict(earlier[0])\n",
        "        return Moved(old.domain, old.entry_id, old.title, list(earlier[0][\"entities\"]))\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D118", "the receiver's own name of the old device is not carried (issue #13)",
        "move.py",
        "    shown = old.name_by_user or old.name\n",
        "    shown = old.name_by_user\n",
        ("tests/test_move.py",),
    ),
    Mutation(
        "D119", "Bluetooth left out of the inputs SSFUN lists (issue #13)",
        "avr/discovery.py",
        "        self._add_network_source()\n        self._add_bluetooth_source()\n",
        "        self._add_network_source()\n",
        ("tests/test_avr_discovery.py",),
    ),
    Mutation(
        "D120", "a start from an older snapshot still without Bluetooth (issue #13)",
        "avr/discovery.py",
        "        self.preload_discovery(snapshot)\n        # A snapshot from before the Bluetooth input was added to the list.\n        self._add_bluetooth_source()\n",
        "        self.preload_discovery(snapshot)\n",
        ("tests/test_avr_discovery.py",),
    ),
    Mutation(
        "D121", "the diagnostics logs name the receiver and its owner (issue #13)",
        "diagnostics.py",
        '        "communication_log": _anonymised(device.communication_log, discovery.device),\n',
        '        "communication_log": device.communication_log,\n',
        ("tests/test_diagnostics.py",),
    ),
    Mutation(
        "D122", "the query NSFRN ? taken for the receiver's name",
        "avr/capability_check.py",
        '        - {"", "?"},\n',
        '        - {""},\n',
        ("tests/test_diagnostics.py", "tests/test_avr_capability_check.py"),
    ),
    Mutation(
        "D123", "the reference level offset tried with Dynamic EQ off (AVR-X3400H)",
        "avr/command_test.py",
        '    "reference_level_offset": (("dynamic_eq", True),),\n',
        "",
        ("tests/test_avr_command_test.py",),
    ),
    Mutation(
        "D124", "Auro-Matic strength ignores the range the receiver publishes (issue #16)",
        "avr/protocol_profile.json",
        '"kind": "integer", "range_from": "AuroMatic3DStrength", "query": "PSAUROST ?"',
        '"kind": "integer", "query": "PSAUROST ?"',
        ("tests/test_number.py", "tests/test_avr_parser.py"),
    ),
    Mutation(
        "D125", "Auro-Matic strength 1-16 without a published range (issue #16)",
        "avr/protocol_profile.json",
        '"width": 2, "min": 0, "max": 15, "step": 1, "doc": "Auro-Matic 3D strength',
        '"width": 2, "min": 1, "max": 16, "step": 1, "doc": "Auro-Matic 3D strength',
        ("tests/test_number.py",),
    ),
    Mutation(
        "D126", "the distance unit (SSSDESTP) ignored (Marantz AV 20, AVR-X3400H)",
        "avr/parser.py",
        "            state.distance_unit = unit\n",
        "",
        ("tests/test_avr_parser.py", "tests/test_number.py", "tests/test_setup_report.py"),
    ),
    Mutation(
        "D127", "distances shown while a Dirac filter makes them delays",
        "number.py",
        '        return super().available and self.coordinator.data.distance_unit != "delay"\n',
        "        return super().available\n",
        ("tests/test_number.py",),
    ),
    Mutation(
        "D128", "a distance written while a Dirac filter is active",
        "avr/device.py",
        '        if self.state.distance_unit == "delay":\n            return\n',
        "",
        ("tests/test_number.py",),
    ),
    Mutation(
        "D129", "Dirac delays in the setup report as distances",
        "setup_report.py",
        '        "distances": {} if state.distance_unit == "delay" else set_up(state.channel_distances),\n',
        '        "distances": set_up(state.channel_distances),\n',
        ("tests/test_setup_report.py",),
    ),
    Mutation(
        "D130", "the Dirac slots without the names of their filters",
        "avr/parser.py",
        '        if line.startswith("OPDLSSL"):\n            return _set_dirac_slot(line[7:], state)\n',
        "",
        ("tests/test_select.py",),
    ),
    Mutation(
        "D131", "a volume limit the receiver ignored in three digits not tried in two",
        "avr/device.py",
        "            if command_test.same(self._state.values.get(spec.id), value):\n                return\n",
        "            return\n",
        ("tests/test_avr_device.py",),
    ),
    Mutation(
        "D132", "a receiver that leaves out a getter loses the sound mode and tone over HTTP",
        "avr/http_fallback.py",
        "            if appcommand.answered_short(answer, appcommand.STATUS_COUNT):\n",
        "            if False:\n",
        ("tests/test_avr_http_fallback.py",),
    ),
    Mutation(
        "D133", "a page that answered short is sent the full request again at every read",
        "avr/http_fallback.py",
        "        self._http_short_pages.add(path)\n",
        "",
        ("tests/test_avr_http_fallback.py",),
    ),
    Mutation(
        "D10", "the communication log holds only five minutes of tests",
        "avr/transport/telnet.py",
        "LOG_LINES = 1500",
        "LOG_LINES = 300",
        ("tests/test_avr_telnet.py",),
    ),
    # ── Privacy (AGENTS.md rule 6) ──
    Mutation(
        "P1", "a repair id shared by every receiver",
        "setup_report.py",
        'return f"setup_changed_{entry_id}"',
        'return "setup_changed"',
        ("tests/test_setup_report.py",),
    ),
)


def applies(mutation: Mutation, root: Path = ROOT) -> int:
    """How often the mutation's piece of source occurs: it must be once."""
    return (root / PACKAGE / mutation.module).read_text(encoding="utf-8").count(mutation.old)


def _copy(dest: Path) -> Path:
    def _skip(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in {".git", "__pycache__", ".pytest_cache", ".mypy_cache",
                                          ".ruff_cache", "htmlcov", "node_modules"}}
    target = dest / "repo"
    shutil.copytree(ROOT, target, ignore=_skip)
    return target


def run(selected: list[str], python: str) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="denonavr_plus_mutation_") as tmp:
        repo = _copy(Path(tmp))
        for mutation in MUTATIONS:
            if selected and mutation.key not in selected:
                continue
            path = repo / PACKAGE / mutation.module
            source = path.read_text(encoding="utf-8")
            count = source.count(mutation.old)
            if count != 1:
                results.append({"key": mutation.key, "status": f"does not apply ({count}x)"})
                print(f"{mutation.key}  DOES NOT APPLY ({count}x)  {mutation.why}", flush=True)
                continue
            path.write_text(source.replace(mutation.old, mutation.new), encoding="utf-8")
            started = time.time()
            try:
                done = subprocess.run(
                    [python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                     "--no-header", *mutation.tests],
                    cwd=repo, capture_output=True, text=True, timeout=900,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                )
            finally:
                path.write_text(source, encoding="utf-8")
            killed = done.returncode != 0
            first = next((line for line in done.stdout.splitlines() if line.startswith("FAILED")), "")
            results.append({"key": mutation.key, "status": "killed" if killed else "SURVIVED",
                            "first_failure": first, "seconds": round(time.time() - started, 1)})
            print(f"{mutation.key}  {'killed  ' if killed else 'SURVIVED'}  {mutation.why}"
                  + (f"\n      {first}" if first else ""), flush=True)
    return results


def main(argv: list[str]) -> int:
    python = os.environ.get("PYTHON", sys.executable)
    results = run([a for a in argv if not a.startswith("-")], python)
    bad = [r for r in results if r["status"] != "killed"]
    print(f"\n{len(results) - len(bad)} of {len(results)} killed.")
    if bad:
        print("A survivor means no test notices that defect: add the test that would.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
