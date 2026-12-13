"""The main zone's sound mode by the signal that comes in (100).

Configure → Sound by signal names a sound mode for each kind of signal:
stereo, multichannel, Dolby Atmos and DTS:X. When the signal on the main
zone changes to another kind, the receiver switches to that kind's sound
mode, through the main zone's own action. Nothing happens while the kind
stays the same, so a sound mode chosen by hand holds until the next change;
a kind without a mode set, an input left out, an announcement, the time
before the start has settled and the first seconds after an activity set its
own sound mode change nothing.

The kind comes from the decoder the receiver reports (SYSDA), the input
channels where the setup interface reports them, and otherwise the audio
format (SSINFAISFOR, such as 3/2/.1): Atmos and DTS:X by name, else more than
two input channels is multichannel; without either, a Dolby or DTS decoder
is, the rest stereo. Dolby Digital 2.0 from a TV is stereo. No signal (PCM ZERO, Unknown, nothing) is no kind and ends
none: the same kind after a gap is no change.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .activities import zone_entity_id
from .linked_players import wire_code
from .media_player_const import ATTR_SOUND_MODE, SERVICE_SELECT_SOUND_MODE

if TYPE_CHECKING:
    from .avr.models import AvrState
    from .coordinator import DenonAvrConfigEntry

_LOGGER = logging.getLogger(__name__)

STEREO = "stereo"
MULTICHANNEL = "multichannel"
ATMOS = "atmos"
DTS_X = "dts_x"
#: The kinds, in the order the options show them.
KINDS = (STEREO, MULTICHANNEL, ATMOS, DTS_X)
#: Options: the sound mode per kind (KIND_KEY + kind) and the inputs left out.
KIND_KEY = "sound_for_"
OPT_SOUND_RULES_SKIP = "sound_rules_skip"

#: How a receiver says there is no signal. An AVR-X2600H reports "Unknown"
#: with no sample rate and no format (recorded in its diagnostics).
_NO_SIGNAL = frozenset({"", "PCM ZERO", "U", "---", "NONE", "UNKNOWN"})
MAIN_ZONE = "main"
#: The audio format: front / surround / .LFE channels (an AVR-X2600H: 3/2/.1).
_FORMAT = re.compile(r"(\d+)/(\d+)")


def option_key(kind: str) -> str:
    return f"{KIND_KEY}{kind}"


def rules(options: dict[str, Any]) -> dict[str, str]:
    """The sound mode chosen for each kind that has one."""

    found: dict[str, str] = {}
    for kind in KINDS:
        value = options.get(option_key(kind))
        if isinstance(value, str) and value:
            found[kind] = value
    return found


def _format_channels(value: Any) -> int | None:
    """The front and surround channels of an audio format such as 3/2/.1."""

    match = _FORMAT.match(str(value or "").strip())
    return int(match.group(1)) + int(match.group(2)) if match else None


def kind_of(state: AvrState) -> str | None:
    """The kind of the signal on the main zone, or None without a signal."""

    decoder = " ".join(str(state.readonly.get("decoder") or "").split()).upper()
    if decoder in _NO_SIGNAL:
        return None
    if "ATMOS" in decoder:
        return ATMOS
    if "DTS:X" in decoder or "DTS X" in decoder or "DTSX" in decoder:
        return DTS_X
    channels = (state.signal or {}).get("audio_input_channels")
    count = len(str(channels).split()) if channels else _format_channels(state.readonly.get("audio_format"))
    if count is not None:
        return MULTICHANNEL if count > 2 else STEREO
    if "DOLBY" in decoder or "DTS" in decoder or "AURO" in decoder:
        return MULTICHANNEL
    return STEREO


class SoundRules:
    """Switches the main zone's sound mode when the kind of signal changes."""

    def __init__(self, hass: HomeAssistant, entry: DenonAvrConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._last: str | None = None

    @callback
    def async_start(self) -> Callable[[], None]:
        """Start watching; what plays at the start is no change."""

        self._last = kind_of(self._entry.runtime_data.device.state)
        return self._entry.runtime_data.async_add_listener(self._updated)

    @callback
    def _updated(self) -> None:
        coordinator = self._entry.runtime_data
        if MAIN_ZONE in coordinator.announcing:
            # The announcement's signal is no kind the film comes back from.
            return
        device = coordinator.device
        kind = kind_of(device.state)
        if kind is None:
            # A gap (pause, input switch, turning on) ends no kind: a mode
            # chosen by hand holds through it.
            return
        last, self._last = self._last, kind
        if kind == last:
            return
        options = dict(self._entry.options)
        mode = rules(options).get(kind)
        zone = coordinator.data.zone(MAIN_ZONE)
        skipped = {wire_code(device, str(code)) for code in options.get(OPT_SOUND_RULES_SKIP) or []}
        if (
            mode is None
            or not zone.power
            # An activity just set its own sound mode (activities.py).
            or coordinator.sound_mode_held.get(MAIN_ZONE, 0.0) > time.monotonic()
            or device.zone_source(MAIN_ZONE) in skipped
            or not coordinator.start_settled.is_set()
            # The receiver test switches sound modes itself.
            or coordinator.capabilities.lock.locked()
        ):
            return
        target = zone_entity_id(self._hass, coordinator, "media_player", f"media_player_{MAIN_ZONE}")
        if target is None:
            return
        _LOGGER.info("The signal is %s now; sound mode %s", kind, mode)
        self._entry.async_create_background_task(
            self._hass, self._async_select(target, mode), f"denonavr_plus sound rule {kind}"
        )

    async def _async_select(self, entity_id: str, mode: str) -> None:
        try:
            await self._hass.services.async_call(
                MEDIA_PLAYER,
                SERVICE_SELECT_SOUND_MODE,
                {ATTR_ENTITY_ID: entity_id, ATTR_SOUND_MODE: mode},
                blocking=True,
                context=Context(),
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Could not set the sound mode %s for the signal: %s", mode, err)
