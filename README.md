# Denon AVR Plus

[![Marketplace](https://img.shields.io/badge/Marketplace%20%2F%20HACS-Default-blue.svg)](https://github.com/hacs/default)
[![Version](https://img.shields.io/badge/Version-2.2.0b1-brightgreen.svg)](https://github.com/johnnyh1975/ha_denonavr_plus/releases)
[![HA Version](https://img.shields.io/badge/HA-2026.8%2B-blue.svg)](https://www.home-assistant.io/)
[![Quality Scale](https://img.shields.io/badge/Quality%20Scale-Platinum-blueviolet.svg)](https://www.home-assistant.io/docs/quality_scale/)
[![Local Push](https://img.shields.io/badge/IoT%20Class-Local%20Push-green.svg)](https://www.home-assistant.io/blog/2016/02/12/classifying-the-internet-of-things/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Hassfest](https://github.com/johnnyh1975/ha_denonavr_plus/actions/workflows/hassfest.yml/badge.svg)](https://github.com/johnnyh1975/ha_denonavr_plus/actions/workflows/hassfest.yml)
[![HACS Validation](https://github.com/johnnyh1975/ha_denonavr_plus/actions/workflows/hacs.yml/badge.svg)](https://github.com/johnnyh1975/ha_denonavr_plus/actions/workflows/hacs.yml)
[![Typing](https://github.com/johnnyh1975/ha_denonavr_plus/actions/workflows/typing.yml/badge.svg)](https://github.com/johnnyh1975/ha_denonavr_plus/actions/workflows/typing.yml)
[![Downloads](https://img.shields.io/github/downloads/johnnyh1975/ha_denonavr_plus/total?label=downloads)](https://github.com/johnnyh1975/ha_denonavr_plus/releases)

**Your Denon or Marantz receiver in Home Assistant, completely: the receiver
and its HEOS in one integration.** Zones as their own devices, sources and
sound modes the way the receiver offers them, Audyssey, speaker setup, video
and graphic EQ, now playing over HEOS and from the devices on its inputs, and
live updates over the local network.

[![Open your Home Assistant instance and show Denon AVR Plus in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=johnnyh1975&repository=ha_denonavr_plus&category=integration)

![A dashboard with the receiver, its quick selects and zone 2](https://raw.githubusercontent.com/johnnyh1975/ha_denonavr_plus/main/docs/images/guide/dashboard.png)

**Already using the official Denon AVR Network Receivers or Denon HEOS
integration?** Denon AVR Plus takes the receiver over with its entity IDs,
rooms and history, replaces its player in HEOS (HEOS stays on for your
other speakers), lists what your automations need to change, and gives
everything back with one click: [move over](docs/USER_GUIDE.md#8-move-over-from-another-denon-integration).

**[Install](#installation)** · **[User guide](docs/USER_GUIDE.md)** ·
**[Reference](docs/REFERENCE.md)** · **[Switching from the official integration](docs/MIGRATING.md)** ·
**[Compared with the official integrations](#compared-with-the-official-integrations)**

## Why Denon AVR Plus

- **Everything the receiver can do, nothing it cannot.** Model, zones,
  inputs, speakers, sound modes and the settings a model has are read from
  the receiver; a setting appears only when the receiver has it.
- **Tidy by default.** What you change while listening starts enabled; setup
  settings wait on sub-devices (Audio, Video, Picture, Speakers, Graphic EQ),
  ready to switch on per group.
- **One player for the receiver and what plays on it.** Link the Apple TV,
  streamer or Chromecast on an input: the receiver's media player shows its
  title, cover and position, its buttons control it, and its library is in
  the receiver's media browser. If you like, the receiver switches to the
  input when the device starts playing and keeps the device at full volume.
  Music Assistant fits the same way: linked to the network input, its queue
  and library come with it.
- **One choice for what you do.** Activities such as *Film* or *Music* set a
  zone's input, sound mode, volume, HDMI output, audio delay and speech
  clarity at once and switch on the devices that belong to them, from a
  select, an action or by voice.
- **Voices you can follow.** A *Speech clarity* switch raises dialogue
  (Dialogue Enhancer, or the center level, and Dynamic Volume) and puts back
  exactly what it changed.
- **It tells you why it is silent.** A *Why no sound?* button per zone
  names the cause in plain words (zone off, muted, HDMI audio to the TV, no
  signal, no internet on a streaming source) and fixes what it can; a
  *Picture check* does the same when 4K or HDR does not reach the TV.
- **Ask it.** Assist and AI conversation agents can start an activity, set
  the sound mode and say why a zone is silent.
- **Instant and robust.** Changes arrive the moment they happen. When the
  control connection drops, power, volume, mute and source keep working.
- **Safe to try.** It takes a receiver over from the official Denon AVR
  integration with its entity IDs and history, replaces its player in the
  HEOS integration, and hands both back with one click.
- **Your language, stable entity IDs.** Eight languages; entity IDs stay
  English, so examples and automations work everywhere.

<p>
<img src="https://raw.githubusercontent.com/johnnyh1975/ha_denonavr_plus/main/docs/images/guide/why-no-sound.png" alt="Why no sound? names the cause" width="49%">
<img src="https://raw.githubusercontent.com/johnnyh1975/ha_denonavr_plus/main/docs/images/guide/zone-in-its-room.png" alt="Zone 2 in the room its name on the receiver gives" width="49%">
</p>

## Compared with the official integrations

Home Assistant ships two integrations for these receivers: **Denon AVR
Network Receivers** (`denonavr`) for the receiver, and **Denon HEOS**
(`heos`) for what it plays over HEOS. Denon AVR Plus does both for the
receiver. Both official ones can stay installed. The receiver takes one
control connection, so only one of `denonavr` and Denon AVR Plus should
control it at a time; HEOS takes several connections. As of November 2026 (Home Assistant
core, `denonavr` library 1.3.3):

| | Official `denonavr` | Denon AVR Plus |
|---|---|---|
| **Installation** | Built in | Marketplace default catalog (HACS before 2026.11) |
| **Maintained by** | Home Assistant core maintainers, in every release | One maintainer, community project |
| **Receivers** | Denon and Marantz network receivers, including models before 2016 | HEOS generation (2016 and later); older models with fewer settings |
| **Connection** | HTTP poll every 10 s; telnet push optional (on for new setups) | Telnet push always; HTTP for discovery, a check and as fallback |
| **When telnet drops** | Falls back to the HTTP poll | Media players, sound mode, tone and Audyssey stay usable over HTTP; a repair explains what is wrong |
| **Entities** | One media player per zone | Media players plus selects, switches, numbers, sensors (an activity per zone: film, TV, music, radio, game), buttons and a remote, on sub-devices; a speech clarity switch |
| **Zones** | Zone 2 and 3 as media players of the receiver | Each zone its own device, for its own room; zone 2 can join the main zone |
| **Sources** | As the receiver names them; option to show deleted ones | As the receiver names and hides them; per zone choice and renaming; quick selects and HEOS favorites in the list |
| **Sound modes** | One list, matched by the library; unknown modes as `sound_mode_raw` | Genre group and the modes the current signal allows, from the receiver; choice and renaming |
| **Volume** | 1 % per dB from −80 dB, at most +18 dB | 0–100 % over the receiver's range (or the official scale), plus a dB number; maximum, turn-on, step and announcement volume per zone; big jumps up as a ramp; fade out before off and before the sleep timer; off when the room is empty |
| **Audyssey and audio** | Dynamic EQ as attribute and action | MultEQ, Dynamic EQ, Dynamic Volume, reference level, LFC, tone, dialogue and more as entities |
| **Speakers** | — | Levels, distances, crossovers, sizes, subwoofers, amp assign |
| **Video and HDMI** | — | Video mode, HDMI output and audio, HDMI setup (CEC, ARC), picture adjustment, signal sensors |
| **Graphic EQ** | — | Per channel and band, staged and applied at once |
| **Now playing** | Title, artist and cover of network sources | Over HEOS: cover, position, repeat, shuffle, queue, favorites and HEOS music in the media browser; text to speech and announcements |
| **Devices on the inputs** | — | A linked media player per input (an Apple TV, a streamer): its title, cover and buttons on the receiver's player; switch to its input when it starts, switch it on and off with the input, keep it at full volume, pause it when the zone is switched off; voice search finds its media (Music Assistant's library) |
| **Tuner** | — | Preset select and FM frequency |
| **Activities** | — | Per zone, set in the options: input, sound mode, volume, HDMI output, audio delay, speech clarity and devices to switch on, started from a select, an action or by voice |
| **Voice and AI agents** | Home Assistant's media player intents | Those, plus intents to start an activity, set the sound mode, ask why there is no sound and what is playing, offered to AI agents as tools; example sentences in English and German |
| **Actions** | Raw HTTP command, Dynamic EQ, Audyssey refresh | Raw command, start activity, why no sound, volume ramp, wake up, duck, snapshot and restore, tuner preset, HEOS queue; remote with the menu keys; device trigger; three blueprints |
| **Setup** | Discovery or address | Discovery or address; follows a new address by itself; reconfigure |
| **Help when something is off** | Log messages, diagnostics | A *Why no sound?* button per zone that names the cause and fixes power, mute and HDMI audio, a *Picture check* that says why 4K or HDR does not reach the TV; repairs, diagnostics without addresses, a receiver test that puts every setting back, the reason when the receiver keeps a setting, firmware updates under Settings → Updates |
| **Languages** | Home Assistant's translations | Eight languages, English entity IDs |

Not every function is equally proven: some commands come from the `denonavr`
library's documentation and are not yet tried on a receiver; the
[reference](docs/REFERENCE.md) says which.

### And the HEOS integration

**Denon HEOS** (`heos`) is one hub for every HEOS device in the home: a
media player each for the receiver, Denon Home speakers and other HEOS
players, signed in to a HEOS account. Denon AVR Plus has HEOS built in for
the receiver itself:

| | Official `heos` | Denon AVR Plus |
|---|---|---|
| **Covers** | Every HEOS device in the home | The receiver (and its zones) |
| **Now playing** | Title, artist, album, cover, position | The same, on the zone's own media player, next to its input, volume and sound mode |
| **Repeat, shuffle, queue** | Yes | Yes, on the main zone's player |
| **HEOS favorites and playlists** | In the source list and media browser; signs in to a HEOS account itself | Of the account the receiver is signed in to (in the HEOS app), in the main zone's source list and media browser |
| **Groups** | Groups of HEOS devices | Zone 2 joining the main zone; groups with other HEOS speakers stay with `heos` |
| **Text to speech, announcements** | Play a URL | Announcements that turn the zone on, set the volume and put the input back |

Keep `heos` for HEOS speakers and groups across them; Denon AVR Plus does
not replace it there. For the receiver, its media player in `heos` and the
one here show the same; one is enough.

**Which one fits?** The official integration, if a media player per zone is
all you need, if you prefer what comes built in, or for a receiver from
before 2016. Denon AVR Plus, if you want the receiver's settings, zones in
their own rooms, or HEOS playback in the same place. Switching is reversible:
[move over](docs/USER_GUIDE.md#8-move-over-from-another-denon-integration)
and back without losing entity IDs or history.

## Supported receivers

Denon and Marantz AV receivers from 2010 on. The integration reads each
receiver's generation, brand and functions from the receiver itself, so it
needs no list of models.

| Generation | Examples | Works |
|---|---|---|
| 2016 on, with HEOS | Denon AVR-X…00H, AVR-S…H, AVC; Marantz SR…12 and newer, NR…08 and newer, AV, Cinema | Everything; tested on AVC-X4700H, AVR-X3600H, AVR-X3400H, AVR-X2600H and AVR-X2700H |
| 2014–2016, without HEOS | Denon AVR-X…100W to X…300W, AVR-S…W; Marantz SR…09 to SR…11, NR…05 to NR1607 | Everything except HEOS and the setup web interface |
| 2013 | Denon AVR-X…000, AVR-E…00; Marantz SR…08, NR…04 | As 2014–2016; tested on AVR-X2000 and AVR-X4000 |
| 2010–2012 | Denon AVR-1912, AVR-3311CI; Marantz SR6006, SR7005 … | As 2013, read like the official integration does; not tested on a receiver yet |

Details, what differs per generation and Marantz's differences:
[Compatibility](docs/COMPATIBILITY.md). Testing a receiver is optional;
to confirm an untested model, [test it](CONTRIBUTING.md#test-the-receiver)
and share the result.

## Installation

[![Open your Home Assistant instance and show Denon AVR Plus in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=johnnyh1975&repository=ha_denonavr_plus&category=integration)

**Home Assistant 2026.11 and newer** (the Marketplace replaced HACS):

1. As an administrator, open Settings → **Marketplace**, search for
   **Denon AVR Plus** and choose **Install**. If Home Assistant asks for a
   restart, restart it from the repair under Settings → System → Repairs.
2. Add the receiver: it usually shows up under Settings → Devices & services
   → **Discovered**.

If the search does not find it, open Settings → **Marketplace** → **Add from
link** and enter `johnnyh1975/ha_denonavr_plus` (the dialog may ask for a
GitHub connection).

**Home Assistant 2026.8 to 2026.10:** in [HACS](https://hacs.xyz/), search
for **Denon AVR Plus**, install it and restart. An existing HACS
installation moves to the Marketplace by itself when you update to 2026.11.

Without either, copy `custom_components/denonavr_plus` into your
configuration's `custom_components` folder and restart.

Needs Home Assistant 2026.8 or newer, network standby on the receiver and,
across VLANs, ports 23 and 8080 open
([checklist](docs/USER_GUIDE.md#1-before-you-start)).

## Get started

1. **[Add the receiver](docs/USER_GUIDE.md#2-add-the-receiver)**: nothing to
   type but its address, if it was not discovered.
2. **[Find your way around](docs/USER_GUIDE.md#3-find-your-way-around)**: the
   receiver, its zones and sub-devices.
3. **[Tailor it](docs/USER_GUIDE.md#5-tailor-it-in-the-options)**: volume
   limits, sources and sound modes, the settings you want to see.
4. **[Link the devices on its inputs](docs/USER_GUIDE.md#playback)**: an
   Apple TV or a streamer, so one card shows and controls what you hear.
5. **[Automate it](docs/USER_GUIDE.md#6-automations-that-work-well)**: the
   blueprints for "TV on, receiver on" and a night mode.

## Documentation

| Document | Read it when |
|---|---|
| **[User guide](docs/USER_GUIDE.md)** | You set up and use the receiver: step by step, with screenshots and recommended settings. Start here. |
| [Compatibility](docs/COMPATIBILITY.md) | You want to know whether your receiver works and what differs by generation. |
| [Reference](docs/REFERENCE.md) | You look up an entity, option, action, port or limitation. |
| [Upgrading](docs/UPGRADING.md) | You update, or move over from another Denon integration. |
| [Contributing](CONTRIBUTING.md) | You test a receiver model, report a problem or change code. |
| [Release notes](release-notes/) | You want to know what changed in a version. |
| [Protocol](docs/protocol/README.md) | You want to know how the receivers talk, per generation. |

## More integrations

By the same maintainer, also in the Marketplace:

- **[Roomba+](https://github.com/johnnyh1975/ha_roomba_plus)**: iRobot Roomba and Braava with a live map, rooms and mission history.
- **[Storage Manager](https://github.com/johnnyh1975/ha_storage-manager)**: shows what fills Home Assistant's disk and frees space, with a preview before anything is deleted.
- **[Sophos Firewall](https://github.com/johnnyh1975/ha_sophos_fw)**: a Sophos firewall's interfaces, rules, VPN and services, locally.
- **[profi-air](https://github.com/johnnyh1975/ha_profiair)**: the profi-air ventilation units of Fränkische Rohrwerke, locally.

## Origin

Denon AVR Plus is based on **[Denon AVR](https://github.com/LaserGuruGuy/denon_avr)
by [LaserGuruGuy](https://github.com/LaserGuruGuy)** (MIT licence), version 1.1.2.
The full commit history of that project is preserved in this repository. Its
copyright notice is kept in [LICENSE](LICENSE). This project is not affiliated
with or endorsed by LaserGuruGuy; please report problems with Denon AVR Plus
here, not upstream.

## Credits

With thanks to **Denon** for publicly documenting the AV Receiver control
protocol, which made this independent implementation possible. Denon's
official documentation is available at <https://manuals.denon.com/>.

For the official, first‑party Home Assistant integration for these receivers,
see **Denon AVR Network Receivers**:
<https://www.home-assistant.io/integrations/denonavr/>.

## Trademarks and acknowledgements

This is an independent, unofficial project. It is **not affiliated with, endorsed
by, sponsored by, or supported by** any of the companies below. All product and
company names, logos, and brands are the property of their respective owners and
are used here for identification purposes only (nominative use); their use does
not imply any affiliation or endorsement.

- **Denon**, **Marantz**, and **HEOS** are trademarks of D&M Holdings Inc. —
  <https://www.denon.com>
- **Audyssey**, **Audyssey MultEQ**, **MultEQ XT32**, **Dynamic EQ**,
  **Dynamic Volume**, and **LFC (Low Frequency Containment)** are trademarks of
  Audyssey Laboratories, Inc. — <https://audyssey.com>
- **Dolby**, **Dolby Audio**, **Dolby Surround**, and **Dolby Atmos** are
  trademarks of Dolby Laboratories, Inc. — <https://www.dolby.com>
- **DTS**, **DTS Neural:X**, and **DTS Virtual:X** are trademarks of DTS, Inc.,
  a Xperi company — <https://dts.com>
- **HDMI**, the HDMI logo, and **High‑Definition Multimedia Interface** are
  trademarks of HDMI Licensing Administrator, Inc. — <https://www.hdmi.org>
- **Home Assistant** and the Home Assistant logo are trademarks of the Open Home
  Foundation — <https://www.openhomefoundation.org>
- **HACS** (Home Assistant Community Store) — <https://hacs.xyz>

Any other product or company names mentioned are the trademarks of their
respective owners.
