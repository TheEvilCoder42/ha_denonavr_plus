# Command reference

The full token list, with what this integration implements, is the
[control protocol reference](../../custom_components/denonavr_plus/doc/DENON_CONTROL_PROTOCOL.md).
This page adds what that list does not show: which protocol document
describes what, and where the documents disagree.

## Protocol documents compared

| Document | Year | Models | Interfaces |
|---|---|---|---|
| Control protocol v7.4.0 | 2011 | AVR-2112CI, AVR-1912 | RS-232C, Ethernet |
| Control protocol v8.6.0 | 2012 | AVR-1713, AVR-1613 | Ethernet |
| Control protocol v04 | 2012–2013 | AVR-2113CI, AVR-1913 | Ethernet, RS-232C (2113CI) |
| Control protocol v03 (rev 10.1.0) | 2013 | **AVR-X2000**, AVR-E400 | Ethernet, RS-232C (X2000 North America) |
| Control protocol V06 | 2014 | AVR-S700W, S900W, X1100W, X2100W, X3100W, X4100W, X5200W, X7200W | Ethernet, RS-232C (read through a text extract; see note) |
| Control protocol v02 | 2015 | AVR-X1200W, X2200W, X3200W, X4200W | Ethernet, RS-232C |
| Community guide (marantz-denon-mqtt) | current | Marantz Cinema 70s | Ethernet |

No document for the AVR-X2600H is in the sources. Denon published
spreadsheets for later years (2017: AVR-X6400H to S730H; 2018: AVC-X6500H
to S640H, including the AVR-X2500H; 2020: "FY21" for that year's models),
but their links on denon.com no longer resolve from here; see
[References](references.md#manufacturer-control-protocols). Until one of
them is added, the closest official reference is the 2015 X-W document, and
the integration's own findings on the AVR-X3600H (2019, same platform
generation) fill the rest. Every X2600H-specific statement is therefore
**To test** unless a page says otherwise.

The 2014 V06 document was read through an automated text extract of its PDF,
not page by page; its statements below are good enough to date a change, and
should be checked against the PDF before code depends on them.

## Command families

| Prefix | Area | AVR-X2000 doc | 2015 doc | Page |
|---|---|---|---|---|
| `PW`, `ZM` | System and main-zone power | yes | yes | [Zones](04-zones-and-multiroom.md) |
| `MV`, `MU` | Master volume, mute | yes | yes | below |
| `CV` | Channel levels | 11 channel tokens | 31 channel tokens | [Audio](06-audio-audyssey-speakers.md) |
| `SI`, `SV`, `SD`, `DC` | Source, video source, input mode, digital mode | yes | yes | [Video](07-video-hdmi.md) |
| `MS` | Sound mode, Quick Select | yes | yes | [Audio](06-audio-audyssey-speakers.md#sound-modes) |
| `PS` | Surround, Audyssey, tone, audio parameters | yes | more | [Audio](06-audio-audyssey-speakers.md) |
| `VS`, `PV` | Video output, picture | yes | yes | [Video](07-video-hdmi.md) |
| `Z2`, `Z3` | Zones | Z2 | Z2, Z3 | [Zones](04-zones-and-multiroom.md) |
| `TF`, `TP`, `TM` | Tuner | yes | yes | [Media](08-network-media-and-services.md#tuner) |
| `NS` | Network audio transport, on-screen text, presets | yes | yes | [Media](08-network-media-and-services.md) |
| `MN` | Menu keys, All Zone Stereo | yes | yes | [Zones](04-zones-and-multiroom.md#all-zone-stereo) |
| `SY`, `UG` | Panel and remote lock, upgrade ID | yes | yes | below |
| `SLP`, `STBY`, `ECO`, `DIM`, `TR` | Sleep, auto standby, ECO, dimmer, triggers | `SLP` only | all | below |
| `RC` | Send an IR remote code | yes | not listed | below |
| `SS…`, `OP…`, `SY…` (newer) | Setup and status families | no | no | [Status](09-status-diagnostics-and-discovery.md) |

The `SS…` and `OP…` families (speaker setup, source rename, sound mode lists,
input signal info) are in no published document. This integration and the
community found them on current receivers; the AVR-X2000 is not expected
to have them (To test).

## Differences between protocol versions

These are the places where a reader written for one generation misreads
the other.

| Topic | Older documents | Newer documents | Impact here |
|---|---|---|---|
| Master volume minimum | 2011: `MV99` = minimum, `MV00` = −80 dB, `MV995` = −80.5 dB | 2012 onward (also 2014, 2015): `MV00` = minimum, `MV005` = −79.5 dB | `99` and `995` are read as the minimum on every receiver (the scale ends at 98 from 2012 on); AVR-X2000 To test at volume minimum |
| Volume minimum, wording | The 2012 and 2013 documents state "99" in their notes and "00" in their tables | 2014 and 2015: "00" throughout | Follow the tables and the 2015 document |
| `CV?` reply | Up to 2013: every channel of the layout, unused ones as `50` | 2014 onward: configured speakers only, then `CVEND` | Do not rely on `CVEND` for the AVR-X2000 |
| Picture adjust (`PVCN`, `PVST`, `PVHUE`) | AVR-X2000 (2013): two digits, 44–56, `50` = 0 | 2014 onward: three digits, `000`–`100`, `050` = 0; `PVHUE` listed but unavailable on every model | The integration writes two digits for receivers before 2014 (`CommApiVers` below 0250, or none) and three from 2014 on; To test on the AVR-X2000 |
| Picture `PVBR` | 00–12 | `000`–`100`, `050` = 0 | as above |
| Dynamic Volume | 2011: `NGT`, `EVE`, `DAY` | 2012 onward: `OFF`, `LIT`, `MED`, `HEV` | Profile: the 2011 set for receivers without `Deviceinfo.xml` (variant `2011`), the newer set otherwise |
| Audio Restorer | 2011–2013 (2112CI, 1713, 2113CI): `MODE1`–`MODE3`, `OFF` | AVR-X2000 and 2015: `LOW`, `MED`, `HI`, `OFF` (2015 maps LOW = MODE3, MED = MODE2, HI = MODE1) | Profile: `MODE1`–`MODE3` before 2014 outside the AVR-X and AVR-E series (variant `before_x`), `HI`, `MED`, `LOW` otherwise; the AVR-X2000 answers `PSRSTR LOW`. The AVR-1713 and AVR-3313 list MODE1 as High and MODE3 as Low in `Deviceinfo.xml` |
| Tuner preset numbers | 2011 and AVR-X2000 v03: `A1`–`G8` | 2113CI v04 (May 2013, "corrected"), 2014 and 2015: `01`–`56` | `A1`–`G8` before 2014 (`CommApiVers` below 0250, or none), `01`–`56` from 2014 on; AVR-X2000 To test |
| All Zone Stereo state | AVR-X2000: set with `MNZST ON/OFF`, state only from the `MSALL ZONE STEREO` event | 2014 onward: `MNZST?` query (2014 reply column inconsistent) | The integration queries `MNZST?` as the 2014 and 2020 documents write it; AVR-X2000 To test |
| Sound modes | Pro Logic II/IIx/IIz, Neo:6 combinations, no `MSAUTO` command | Atmos, DTS:X, Neural:X, Dolby Surround, `MSAUTO`; PL II and Neo:6 gone | Mode list is read from the receiver (`OPSML`), which the AVR-X2000 probably lacks (To test) |
| Front speaker A/B | AVR-X2000 command table: `PSFRONT SPA+B`; its event table: `PSFRONT A+B` | 2015: `A+B` | Profile uses `A+B` |
| Quick Select slots | `MSQUICK1`–`5` documented for all | same | The AVR-X2000 description lists four (`Quick Select1`–`4`); To test |
| Zone 2 tone, HPF, channel mode | not documented | 2014 and 2015: the larger models only (2014: X7200W to X3100W) | X2600H To test |
| Auto standby, ECO, dimmer, triggers | not documented | 2014 and 2015: all models (triggers on the larger ones) | AVR-X2000: expect absent |
| Subwoofer level `PSSWL`, dialog level `PSDIL`, `SIBT`, `PSGEQ`, `PSLFC`, `PSCNTAMT` | not documented | from 2014 (`PSLFC`, `PSCNTAMT` larger models only) | AVR-X2000: expect absent |
| Auro-3D strength `PSAUROST` | — | 2015: 1–16 | The `denonavr` library sends and tests 0–15; To test on an Auro model |

Most of the AVR-X2000's differences are therefore the 2013/2014 boundary,
not the 2016 HEOS boundary: the AVR-X2100W (2014) already uses the newer
encodings.

## Undocumented tokens on current receivers

Found by this integration and by community projects; no Denon document
describes them. All are To test on the AVR-X2600H and not expected on the
AVR-X2000.

| Query | Reply | Seen by |
|---|---|---|
| `NSFRN ?` | Friendly name, e.g. `NSFRN Denon AVC-X4700H` | denon_avr_parameter (AVC-X4700H) |
| `SYSMI ?` | Active sound mode as display text | marantz-denon-mqtt, denon_avr_parameter |
| `SYSDA ?` | Incoming audio format as text (`PCM`, `FLAC`, …) | same |
| `SYSDVIN ?`, `SYSDVOUT ?` | Video input and output resolution, as the setup interface names it (`1080p:50Hz` on an AVR-X2600H, `4K60` on an AVR-X2700H, `---` without a signal); also sent by the receiver itself, with `SSINFSIGHDR I…`/`O…` for HDR ([video](07-video-hdmi.md#signal-status)) | denon_avr_parameter; seen on the AVR-X2600H and the AVR-X2700H |
| `SSINFAISFOR ?` | Input channel layout as `front/surround/.LFE`, e.g. `2/0/.0` | denon_avr_parameter |
| `SSOUTFAISFOR ?` | Answers with the `CV…` lines of the active output channels, ending in `CVEND` | denon_avr_parameter |
| `SSINFAISFSV ?` | Sampling frequency (`441` = 44.1 kHz) according to one marantz-denon-mqtt document, "speaker setup flag" according to another | marantz-denon-mqtt (contradictory) |
| `SSSMG ?` | Sound mode group `MOV`, `MUS`, `GAM`, `PUR` | marantz-denon-mqtt; this integration |
| `OPSML ?`, `OPSMLALL ?` | Available sound modes per group, ending in `OPSMLALL END` | this integration; marantz-denon-mqtt |
| `PSAUROMODE ?` | Auro-3D mode | denon_avr_parameter, `denonavr` |
| `SSINFAISSIG ?` | Input signal type as a raw code | this integration |
| `SSQSNZMA ?` | Quick Select names of the main zone, one per line (`SSQSNZMAQS<n> <name>`), ending in `SSQSNZMA END` | this integration |
| `SSHOSALS ?` | Auto lip sync, `ON`/`OFF`; silent unless a video source is active | this integration (candidate) |
| `SSQS1 ?`, `SSQS2 ?`, `SSQS3 ?`, `SSQS4 ?` | Quick Select as a block on newer receivers (AVC-X3900H): `SSQS<n>QSN <name>`, one line per stored item (`SRC`, `VOL`, `SDM` …), `SSQS<n> END`; no answer to `SSQSNZMA ?` there | LaserGuruGuy/denon_avr (recorded AVC-X3900H) |
| `OPALS ?` | Auto lip sync on newer receivers (AVC-X3900H, AVR-X1700H): `OPALSSET ON`/`OFF` (the setting, also written), `OPALSDSP`, `OPALSVAL`; also pushed with an input change; no `SSALS` there | LaserGuruGuy/denon_avr (recorded AVC-X3900H); TheEvilCoder42/denonavr (written on an AVR-X1700H) |
| `SSHOS ?` | HDMI setup as stored, one line per item, ending in `SSHOS END`: `SSHOSCON` (HDMI Control), `SSHOSCONARC`, `SSHOSTAS`, `SSHOSCONPOF`, `SSHOSCONPSV`, `SSHOSCONSTS`, `SSHOSRSS`, `SSHOSPAS`, `SSHOSSMN`; also while the menu shows an item grayed with the value HDMI Control imposes; pushed on a change | LaserGuruGuy/denon_avr (AVR-X3600H, AVC-X3900H) |
| `SSAUDSTS ?` | One digit per Audio menu item (CenterLevelAdjust, SubwooferLevelAdjust, BassSync, SurroundParameter, Restorer, AudioDelay, Volume, BilingualMode, Audyssey, GraphicEQ, DiracLive, DACFilter): `0` hidden, `1` grayed, `2` settable; pushed when it changes, for example with the sound mode | LaserGuruGuy/denon_avr (AVR-X3600H, AVC-X3900H) |
| `SSSPCSWM`, `SSSPCSWL` (in `SSSPC ?`) | Subwoofer mode `STD`/`DRC` (standard, directional) and layout `2LR`/`2FR` (left/right, front/rear) | LaserGuruGuy/denon_avr (recorded AVC-X3900H) |
| `SSLFL ?` | Low-pass filter for LFE, three-digit Hz: `080`, `090`, `100`, `110`, `120`, `150`, `180`, `200`, `250` | this integration; read and written on the AVR-X3600H |
| `SSSWM ?` | Subwoofer mode `LFE` or `L+M` (LFE + Main) | this integration; read and written on the AVR-X3600H |
| `SSVCTZMA ?` | Main zone volume settings, one line each: `SSVCTZMADIS` scale `REL`/`ABS`, `SSVCTZMALIM` limit `OFF`/`060`/`070`/`080` (the AVR-X2700H, the AVC-X3900H and the AVR-X1700H answer and take two digits, `60`), `SSVCTZMAMLV` muting level `MUT`/`040`, `SSVCTZMAPON` power-on volume (`LAS` for the last one, or a volume such as `36`). `MVMAX` follows the limit (`MVMAX 60` with the limit at `60`, AVR-X2700H); with the limit off it wanders (AVR-X2600H `98` and `695`, AVR-X4000 `77`), so the volume scale takes the limit, not `MVMAX`. `MV--` is the minimum (ol-iver/denonavr#429) | this integration; read and written on the AVR-X3600H and the AVR-X2700H |
| `SSVCTZ2S ?` | Zone 2 volume settings, one line each, also in standby: `SSVCTZ2SLEV` (`VAR`), `SSVCTZ2SLIM` limit `OFF`/`060`/`070`/`080`, written in three digits only (`70` is ignored) and pushed without a `Z2` prefix, `SSVCTZ2SMLV` muting level (`MUT`), `SSVCTZ2SPON` power-on volume (`LAS`). `SSVCTZ2 ?` gets no answer | TheEvilCoder42 (AVR-X1700H, D400-9173-9071-9031) |

The integration reads `SYSDVIN`/`SYSDVOUT` and `SSINFSIGHDR` for its video
sensors, `SSINFAISFOR` for the audio format.

Denon's own app sends further tokens that no document here lists, among
them `NSARA ?` and `NSHEA ?` (whether control by the remote app or the
HEOS app is switched off) and `MVLONGUP`, `MVLONGDOWN`, `MVLONGEND`
(volume held, sent by the app for a connected amplifier); the full list is on the
[manufacturer apps](12-manufacturer-apps.md#telnet-commands-in-the-apps)
page. All are To test.

## Sound mode tokens: set form and reported form

The token a receiver reports is not always the token it accepts. Denon's
and Marantz's documents from 2013 to 2022 give a short, fixed list of
commands: `MSMOVIE`, `MSMUSIC`, `MSGAME`, `MSDIRECT`, `MSPURE DIRECT`,
`MSSTEREO`, `MSAUTO`, `MSSTANDARD`, `MSDOLBY DIGITAL`, `MSDTS SURROUND`,
`MSMCH STEREO`, the DSP modes (`MSWIDE SCREEN`, `MSSUPER STADIUM`,
`MSROCK ARENA`, `MSJAZZ CLUB`, `MSCLASSIC CONCERT`, `MSMONO MOVIE`,
`MSMATRIX`, `MSVIDEO GAME`, `MSVIRTUAL`), `MSAURO3D`, `MSAURO2DSURR`, and
`MSLEFT`/`MSRIGHT` for the previous and next mode ("same as left/right
turn operation of front knob", 2017 and 2020). Every decoder form and
combination (`MSDOLBY AUDIO-DD+DSUR`, `MSNEURAL:X`, `MSDTS:X`, `MSMULTI CH
IN` …) is in the column of what the receiver reports only. The profile
keeps this list (`sound_mode_commands`).

Community tests on a Marantz Cinema 70s found two of the reported forms
taken as commands, which no document gives:

| Mode | Works as a set command | Reported as | Did not work |
|---|---|---|---|
| Multi Ch Stereo | `MSMCH STEREO` | `MSMCH STEREO` | `MSMULTI CH STEREO` |
| Dolby Surround | depends on source and group | `MSDOLBY AUDIO-DSUR` | `MSDOLBY SURROUND` from the tested state |
| DTS Neural:X | `MSNEURAL:X` | `MSNEURAL:X` | — |
| DTS Virtual:X | `MSVIRTUAL:X` | `MSVIRTUAL:X` | — |

On an AVR-X2600H (firmware 3.139.175, Dolby Digital 5.1 from the TV):

| Mode | Works as a set command | Reported as | Did not work |
|---|---|---|---|
| Dolby Audio - Dolby Digital | `MSDOLBY DIGITAL` from Multi Ch Stereo | `MSDOLBY AUDIO-DD` | `MSDOLBY DIGITAL` with DD + DSur chosen went on to DD + Neural:X, like a button that cycles |
| Dolby Audio - DD + DSur | `MSRIGHT` from Dolby Audio - DD | `MSDOLBY AUDIO-DD+DSUR` | `MSDOLBY AUDIO-DD+DSUR`, `MSDOLBY D+DS` |
| Dolby Audio - Dolby Surround (2.0 signal) | — | — | `MSDOLBY AUDIO-DSUR` |

Denon's documents from 2015 to 2022 (AVR-X2800H and later included) list the
reported forms (`MSDOLBY AUDIO-DD+DSUR` and the like) only as what the
receiver reports, not as commands; the AVR-X2600H does not take them. `MSLEFT` and `MSRIGHT` step through the list as the knob does.

Denon's app picks a mode by its number in the current group's list over
HTTP: `SetSoundModeList` with `listno` on `/goform/AppCommand0300.xml`
(recorded by the denonavr library, `doc/XML_data_dump.txt`); the number is
the one `OPSML` gives (`030Dolby Audio - DD + DSur` is 3). An AVR-X2600H
(firmware 3.139.175) answers these requests with an empty `<rx></rx>` when
they are written compactly; written as Denon's AVR Remote app writes them
(below) it answers them and takes the pick, in the app's order: the groups
(`GetSoundMode`), the group (`SetSoundMode`, about 0.9 s), its list
(`GetSoundModeList`, about 0.7 s) and the number (`SetSoundModeList`).

Denon's HEOS app sets the mode through the UPnP service ACT on port 60006
instead: `SetAudioConfig` with `<AudioConfig><soundMode>ID</soundMode></AudioConfig>`
as its argument, where the ID is one of the HEOS SDK (`DOLBY_AUDIO_DD_DSUR`
and the like); `GetAudioConfig` gives the current one and the receiver's
own list (`availableSoundModes`). **App**. An AVR-X2600H (firmware
3.139.175) answers `GetAudioConfig` with its mode and list (with a Dolby 2.0
signal: `STEREO`, `DOLBY_AUDIO_DD`, `DOLBY_AUDIO_SURROUND`, `NEURAL_X`,
`VIRTUAL_X`, `MULTI_CH_STEREO`, `MONO_MOVIE`, `VIRTUAL`, `ROCK_ARENA`,
`JAZZ_CLUB`, `MATRIX`, `VIDEO_GAME`, `DIRECT`, `PURE_DIRECT`). It takes
`SetAudioConfig` in the SDK's form with `DOLBY_AUDIO_DD`,
`DOLBY_AUDIO_SURROUND` and `NEURAL_X`, answers within 100 ms, switches about
1 s later (as long as `MSMCH STEREO` takes over telnet) and reports the new
mode with an MS line (`MSDOLBY AUDIO-DD`, `MSDOLBY AUDIO-DSUR`,
`MSNEURAL:X`). The `display` of `GetAudioConfig` stays on the mode before. For *DTS Neural:X* and
*DTS Virtual:X* the SDK has two IDs each (`NEURAL_X` and `DTS_NEURAL_X`,
`VIRTUAL_X` and `DTS_VIRTUAL_X`); the AVR-X2600H lists `NEURAL_X` and
`VIRTUAL_X`, and the integration sends the one the receiver lists.
The HEOS SDK (libupnp 1.6.25) writes the request without an XML declaration,
with CRLF after each element, and only the header fields `HOST`,
`CONTENT-LENGTH`, `CONTENT-TYPE`, `SOAPACTION` and its own `USER-AGENT`;
the integration sends it the same way, over a socket of its own. The open
source hellOS app instead sends the receiver's whole configuration back
with only `soundMode` changed (for the original Denon HEOS AVR). The
integration tries the SDK's form, then that one, keeps the one that works,
and does not wait for the answer: the receiver's list shows whether it
switched.

Denon's AVR Remote app does set modes on the same AVR-X2600H, so the
receiver answers that app's `AppCommand0300.xml` requests. The app writes
them with a line break after the header and each element on a line of its
own, indented by one space per level, through the CyberLink HTTP library,
to the port in `DMH:X_WebAPIPort` of the UPnP description. Which of these
the AVR-X2600H needs is the layout: it answers that alone, on port 8080 and
without the agent. After an empty answer the integration asks `GetSoundMode`
again in the app's layout, then also with the library's agent, then on that
port, keeps the first that answers and names it in the diagnostics.

For a mode the receiver lists whose token is not one of the documented
commands, the integration therefore tries in turn: ACT with the ID from its
profile (`sound_mode_act_values`, the one the receiver lists), Denon's
app's order over `AppCommand0300.xml`, and the steps described below. A
way that answers nothing (no `soundMode`, no answer to `SetAudioConfig`, an
empty `<rx>`) is not tried again until the next start. It never sends such
a mode as its name: the AVR-X2600H with a Dolby 2.0 signal answered neither
`MSNEURAL:X` nor `MSDTS VIRTUAL:X` for the *DTS Neural:X* and *DTS
Virtual:X* it listed. A documented command the receiver does not answer
(a mode not offered for the signal) is stepped to as well. After ACT and
after a pick it asks `OPSML ?` to see whether the mode is chosen (the flag
digit after the number). The diagnostics keep the requests and the
receiver's answers.

Denon's app itself (3.13.4) sends no telnet command for sound modes: it
sets the group with `SetSoundMode` (`genre` 1 Movie, 2 Music, 3 Game, 4
Pure), reads that group's list with `GetSoundModeList` and picks with
`SetSoundModeList`; it reads only `OK` or `NG` back
(`claude/apk-analysis.md` of the project, section 13).

This integration therefore takes the selectable list from the receiver,
keeps a few overrides in its profile (`sound_mode_wire_overrides`), and
picks a mode without a documented command by its number; where the list
does not show it chosen, it steps there. Each step is one change of mode,
about 1.1 s on an AVR-X2600H, so it takes the way with the fewest: steps
from the current mode, `MSRIGHT` forward or `MSLEFT` back, or a mode with a
command of its own and steps from there. `MSDOLBY DIGITAL` is the way into
the Dolby modes (`sound_mode_family_commands`): from outside them it went to
the first one on the AVR-X2600H, from inside to the next, so it is used
only from outside. Of two ways equally short it takes the one with fewer
`MSLEFT`, the step not yet tried on a receiver. A mode that only another
group lists is reached as the app reaches it: the group first (`MSMOVIE`
and the like), then its list, then the number. An `NG` answer goes to the
steps at once.

## Quick Select and Smart Select

Denon models recall presets with `MSQUICK<n>`, Marantz models with
`MSSMART<n>`. Marantz's 2019 document (SR6014, SR5014, NR1710, NR1510,
NR1200) gives `MSSMART1`–`5`, `MSSMART<n> MEMORY` to store, `MSSMART0` to
cancel, `MSSMART ?` to ask, and the same with `Z2SMART` for Zone 2 and
`Z3SMART` for Zone 3. Denon's and Marantz's apps use one HTTP command for
both (`SetQuickSelect`) on receivers whose `Deviceinfo.xml` offers it,
from level 0250 on; to receivers without it (up to 2013, Marantz NR1604
and SR5008 included) they send `MSQUICK<n>`, `Z2QUICK<n>` and `Z3QUICK<n>`
over `formiPhoneAppDirect.xml`, for either brand, and they store presets
over HTTP only (**App**). Recorded Marantz units from level 0300 on (SR6011,
SR6012, NR1609, AV7703) name the presets Smart Select in `Deviceinfo.xml`.
This integration sends and reads `MSSMART`/`Z2SMART` on Marantz receivers
(`BrandCode` 1) from level 0300 on and `MSQUICK`/`Z2QUICK` on all others. `MSSMART` without a number is a
separate surround mode on some Marantz models. Never send a slot number beyond what the receiver
advertises: on the Cinema 70s, `MSSMART5` on a four-slot unit left the
receiver unstable until it was power-cycled (marantz-denon-mqtt test log).
The AVR-X2000 description lists four Quick Selects while its document
documents five; use four.

## Value encodings

| Encoding | Example | Used by |
|---|---|---|
| Half step: two digits whole, three digits with a trailing 5 | `55` = 55.0, `555` = 55.5 | `MV`, `CV`, `PSBAS`, `PSTRE`, `PSSWL`; zone 2 and 3 volume (`Z2`, `Z3`) take whole dB only: an AVR-X1700H ignores `Z2395` (TheEvilCoder42/denonavr) |
| Volume to dB | dB = value − 80 | `MV`, `Z2`, `Z3` |
| Level to dB | dB = value − 50 | `CV`, `PSBAS`, `PSTRE`, `PSSWL`, `PSDIL` |
| Centered, fixed width | `050` = 0 | `PVCN`, `PVBR`, `PVST` (2015 onward) |
| Direct number | `PSDEL 100` = 100 ms, `SLP030` = 30 min | delays, timers |
| Enumerations | `ON`, `OFF`, `LOW`, … | most switches and selects |

One community note to read with care: the marantz-denon-mqtt guide
describes `PSSWL 475` as "500 = 0 dB, 0.1 dB per unit". The half-step rule
explains the same observation: `475` is 47.5, which is −2.5 dB from the
`50` reference, and steps are 0.5 dB, not 0.1 dB. The `denonavr` library's
level table says the same (`385` = −11.5 dB, `505` = +0.5 dB).

## Small commands worth knowing

| Command | Purpose | Status |
|---|---|---|
| `SYREMOTE LOCK ON/OFF`, `SYPANEL LOCK ON/OFF`, `SYPANEL+V LOCK ON` | Lock remote or front panel | Documented (both documents) |
| `UGIDN` | Show and return the 12-digit upgrade ID | Documented |
| `RCKSK…`, `RCSHP…` | Send an IR code through the control port | Documented in the AVR-X2000 document; needs the IR code list; To test |
| `CVZRL` | Reset all channel levels | Documented (2015) |
| `MNMEN ON/OFF`, `MNCUP` … `MNRTN`, `MNOPT`, `MNINF`, `MNCHL` | Setup menu, cursor keys, channel level menu | Documented (both); sent by the `remote` entity; To test |
