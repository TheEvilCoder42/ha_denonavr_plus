# Denon AVR Plus – reference

Every option, entity, action and port, as it is today. To get started, read
the [user guide](USER_GUIDE.md) first; it explains the same things step by
step, with screenshots and recommendations. Back to the [README](../README.md).

**Contents**

- [Configuration](#configuration) and [options](#options)
- [Removal](#removal)
- [Network ports and protocols](#network-ports-and-protocols)
- [What you get](#what-you-get): every entity, which start
  [enabled or disabled](#enabled-and-disabled-entities), the
  [graphic equalizer card](#graphic-equalizer-card)
- [Actions](#actions), the [device triggers](#device-triggers-changes) for changes and the [device trigger](#device-trigger-turn-on-requested) for turning on
- [Blueprints and an example dashboard](#blueprints-and-an-example-dashboard)
- [With Music Assistant and the HEOS integration](#with-music-assistant-and-the-heos-integration)
- [Notes and limitations](#notes-and-limitations)

## Configuration

Step by step with screenshots: [user guide, section 2](USER_GUIDE.md#2-add-the-receiver).

Receivers on the network usually show up by themselves under Settings → Devices &
Services → Discovered.

Otherwise: Settings → Devices & Services → Add Integration → **Denon AVR Plus**,
then enter the receiver's **IP address**. Leave the field empty to choose from the
receivers Home Assistant has found on the network and that are not set up yet;
with only one, it is added directly. The name and all capabilities are read from
the device automatically; no other input is required.

When the receiver gets a new address from your router, Home Assistant notices it
(DHCP and SSDP) and the integration follows it by itself. To change the address by
hand, open the integration's menu (three dots) and choose **Reconfigure**. The new
address must belong to the same receiver.

### Options

Which settings are recommended, and why: [user guide, section 5](USER_GUIDE.md#5-tailor-it-in-the-options).

**Configure** on the integration entry opens a menu: volume, fade and turn off, zones, sources,
sound modes, playback, activities, connection, entities, and **Test the receiver** (see
[user guide, section 7](USER_GUIDE.md#7-test-a-receiver-model)). Apart from that test, nothing in it changes the receiver; it
changes what Home Assistant shows and does. The menu offers only what can be
done now: sources, sound modes (once the receiver has reported any),
playback and activities while the integration is set up (also from what the
last start learned, while the receiver does not answer), the receiver test
while the receiver is connected, entities while a group has entities to
show or hide. Each step saves when
it is submitted.

**Volume** (works even when the receiver is off):

- **Volume scale of the official integration**: off, the media player's 0 to
  100 % spans the receiver's whole range up to its maximum. On, 100 % is
  +20 dB and 0 % is −80 dB, as the official Denon AVR integration computes it,
  so `volume_set` levels in automations sound the same after moving over.
- Per zone, in dB as the receiver shows it (0 dB is the reference):
  - **Maximum volume**: Home Assistant never sets the zone louder, whether
    from the media player, the volume number or volume up. The receiver's own
    buttons and remote are not limited; for that, use its Volume Limit
    setting.
  - **Turn-on volume**: set when Home Assistant switches the zone on, once the
    zone reports that it is on.
  - **Remember the volume per input** (default off): when the zone, being
    on, switches to another input, the volume it last played that input at
    comes back 1.5 seconds later, within the zone's limit, unless something
    set the volume in between (a script, an activity): that volume stands and
    is remembered instead. An input chosen while the zone turns on keeps the
    turn-on volume; an announcement, Zone 2 following the main zone (SOURCE)
    and an activity with its own volume change nothing. A volume that holds
    only for a while (a duck, quiet mode's limit, an activity's highest
    volume while it runs) is not remembered. The
    volumes are kept with the entry and survive restarts.
  - **Largest jump up** in dB (empty: no limit): a `media_player.volume_set`
    that would raise the zone by more at once (the player's slider, an
    automation, a voice assistant, an AI agent, Music Assistant) rises there as a ramp of 5 dB a
    second instead, in the background; touching the volume meanwhile stops
    the ramp where it is. Down, volume up and down, the volume number, the
    turn-on volume and activities go at once.
  - **Volume step**: dB per volume up or down from Home Assistant (the
    buttons of the media player card, and Assist's *turn up the volume*
    without a number), 0.5 to 5 dB. Empty: the receiver's own step of 0.5 dB.
  - **Announcement volume** (main zone): the volume announcements play at.
    Empty: the volume as it is.
  - **Chime before announcements** (main zone, default off): HEOS plays a
    short chime first and the announcement once it has ended, as Music
    Assistant's pre-announce. The chime is the integration's own (two tones
    made for it), served by Home Assistant at `/denonavr_plus/chime.wav`;
    the receiver needs to reach Home Assistant's local URL (Settings →
    System → Network). **Own chime (URL)** plays a sound of your own instead;
    the announcement waits for at most 10 seconds of it, and for at most 5
    seconds for a chime that does not start (a URL the receiver cannot
    fetch).

**Zones and power**: which additional zones (zone 2, zone 3) get entities. Each such zone
is a device of its own (`AVR-X2600H Zone 2`) with its media player, volume,
source and activity sensors, a Why no sound? button, and the zone's sleep timer, front left and right level, quick
select, auto standby, HDMI audio (through or PCM) and zone 2's volume limit (Off, -20, -10 or 0 dB; it caps the zone's volume) where the receiver answers them, so you can put it in the room where it
plays. A zone that is
switched off loses its device and entities; switching it on again brings them
back. **Main zone off puts the receiver in standby**: turning the main zone off
from Home Assistant then puts the whole receiver in standby (`PWSTANDBY`), so
no other zone keeps playing; without it, only the main zone turns off.
**Turn the receiver on for a setting** (default off): a select, switch or
number of the main zone changed from Home Assistant while the receiver is in
standby turns the main zone on first and waits until it has started (a few
seconds); a value the receiver already has turns nothing on. Without it, the
setting reports that the receiver is in standby. Speaker sizes, distances,
crossovers, channel levels, the graphic EQ and the video setup go over the
setup interface and do not turn the receiver on.
**Choose the input in standby** (default off): an input chosen for the main
zone while it is off is sent without turning it on (`SICD` alone), as the
remote does; the receiver turns on with that input later. An AVR-X2700H
takes an input so; for other models it is not confirmed yet. Quick selects and HEOS favorites still turn the main zone on, since
they play. **Television** (optional): the TV on the main zone's HDMI output;
on TV Audio, *Why no sound?* then says when it plays through its own speakers,
and with an LG webOS TV its fix switches the TV's sound to the receiver (ARC,
`webostv.select_sound_output`). Other TVs do not report where their sound
goes. If TV Audio comes over an optical cable rather than HDMI ARC, leave the
fix to the TV's menu: it would choose ARC. **Input for the TV** (optional,
with a television chosen): when the TV turns on, the main zone turns on and
switches to this input; when the TV turns off while the main zone plays this
input, the main zone turns off. Other zones keep playing, unless *Main zone
off puts the receiver in standby* is on. Both go
through the main zone's own actions (turn-on volume, logbook with the TV as
the cause). Only a switch of the TV counts: a TV that appears as Home
Assistant starts, or comes back from unavailable, switches nothing, nor does
one during an announcement. For where HDMI-CEC does not do this, or is off. A
receiver with one zone shows only these switches, the television and its
input.

**Fade and turn off**, per zone (each empty field is no setting):

- **Fade out before off** in seconds: turning the zone off from Home
  Assistant (its player, an automation, voice, *All zones off*) first lowers
  it by 40 dB over that time, then switches it off; the action returns at
  once. Touching the volume, switching the zone on, choosing a source,
  playing something or switching the *Music* switch on during the fade keeps
  it on; turning it off again goes on from where the fade is. A duck during
  the fade is skipped. An announcement during the fade switches the zone off
  at once and plays; afterwards the zone is off again. Switching off at the
  receiver, by its remote, by the *Remote* entity or by the *Music* switch
  does not fade. A restart or reload of the integration during the fade stops
  it: the zone stays on at the volume the fade had reached.
- **Fade out before the sleep timer** in seconds (main zone and zone 2; zone 3
  has no sleep timer): the same, timed from the receiver's sleep timer so that
  it ends when the timer runs out (`SLP`, `Z2SLP`); the receiver then switches
  itself off. The end is counted from each report of the timer until the fade
  starts; whether a receiver reports the minutes left is not yet confirmed,
  and one that only repeats the time set fades later rather than earlier. A
  fade runs once per timer; turning the zone off during it still brings back
  the volume from before.
- While a fade or a wake-up's rise runs, *Volume per input* neither remembers
  the steps nor sets the input's own volume.
- After a fade the receiver would start at the faded volume next time. When
  the zone comes on again at exactly that volume, the volume from before the
  fade comes back a second later, within the zone's limit. A turn-on volume
  from the options, the receiver's own Power On Level or a hand on the knob
  wins; an announcement that switches the zone on for a moment leaves it for
  the next start. Kept with the entry, so it holds over a restart.
- **Off when the room is empty**: sensors that are on while someone is in
  the room (occupancy, motion, presence: binary sensors, helpers, switches),
  and **minutes the room is empty** (default 15). When all of them have been
  off that long while the zone is on, it turns off through its own action:
  with a fade if *Fade out before off* is set, otherwise at once. A sensor that is unavailable or unknown counts as someone
  there; a change of volume or input in between starts the wait over. The
  wait lives in memory: after a restart it starts over.

**Quiet mode**: a lower limit and clearer speech while someone sleeps or is
on the phone. **Zones** it holds for (without one there is no *Quiet mode*
switch); **on while any of these is on**: binary sensors, helpers, switches
or schedules (a child's room occupied, a call, a night helper); **limit while
on** in dB (default −30 dB); **speech clarity on while on** (receivers with
speech clarity). While it is on, Home Assistant sets no volume above the
limit in those zones (sliders, voice, automations, the volume number), and a
zone that is louder is brought down, also when the receiver's knob or remote
raises it. Settings kept in the receiver, such as its Power On Level, are
not limited. When it ends, the limit goes and speech clarity goes off again if
quiet mode switched it on; the volume stays where it is. The **Quiet mode**
switch on the receiver turns it on by hand (also by voice: give it an alias
such as *night mode*); its attributes `manual` and `held_by` say why it is on.
Turning it off while one of the entities is on is refused with their names.
Switched on by hand, it stays on over a restart.

**Sources** (needs the receiver connected, it reads its sources): per zone,
which sources the media player offers, then a name for each in Home
Assistant. Zone 2's list is chosen once after setup, without asking: the
inputs that carry HDMI as delivered (CBL/SAT, DVD, Blu-ray, Game, Media
Player, AUX1, AUX2, 8K) are left out when the receiver does not answer
`Z2HDA?` (Zone 2 HDMI audio), since smaller receivers play no HDMI input in
Zone 2; otherwise every input. A stored input the receiver no longer offers
stays stored for when it comes back. Two inputs the receiver itself names
alike do not block saving; a name given here must be unique. The names and hidden inputs set on the receiver are already taken
over; this narrows down and renames on top. Inputs the receiver lists without
a name (the network input, the tuner, and on receivers before 2016 each
network service) get a readable one: *Network*, *Tuner*, *Internet Radio*,
*Media Server*, *iPod/USB* instead of NET, TUNER, IRADIO, SERVER, USB/IPOD.
The names HDMI devices give themselves (the receiver's automatic renaming
over CEC, listed after the inputs) are not inputs and stay out of the list. Selecting all keeps sources the
receiver gains later. Renamed sources can still be selected by their receiver
name, so older automations keep working. **Quick selects and favorites in the
source menu** (on by default) adds the main zone's quick selects, the
favorite stations of receivers from 2012 to 2014 (*Favorite Station 1* to
*4*, as many as the receiver lists) and HEOS favorites after the inputs.

**Sound modes** (needs the receiver connected): which sound modes the main
zone's media player offers, and their names. The receiver only offers the
modes that fit the current signal. The current source and sound mode are
always shown, also when they are not selected. The sound mode selects keep
the receiver's full list. **Readable names** (default on) shorten the
receiver's names: the upmixer where a mode has one (`Dolby Audio - DD + DSur`
shows as Dolby Surround, `Multi In + Neural:X` as DTS Neural:X), the Dolby
format spelled out (`Dolby Audio - DD+` as Dolby Digital Plus), and Multi Ch
Stereo and Multi Ch In in the user's language. Names in capitals, as older
receivers such as the AVR-X2000 give them, are written as words when they
are words only (`PURE DIRECT` as Pure Direct, `DOLBY TRUEHD` as Dolby
TrueHD), abbreviations such as DTS kept; a name with a digit or a sign
(`DTS:X`, `7CH STEREO`, `M CH IN+DOLBY EX`) stays as it is. Other names stay
as the receiver gives them; two modes that would get the same short name keep
the receiver's names, and a name set here wins. The names are the same in the
media player and the sound mode select. Both still take the receiver's names
(in any case) to choose a mode; a name a list shows comes first. The select
offers the modes of the current group only (every mode, when the receiver
lists no groups); the media player takes every mode the receiver has listed
and its tokens.

**Sound by signal** (needs the receiver connected): a sound mode for each kind
of signal on the main zone: **Stereo** (two channels: PCM, analog, streaming),
**Multichannel** (more than two input channels; where the receiver says
nothing of them, Dolby or DTS without Atmos or DTS:X), **Dolby Atmos** and **DTS:X**; and inputs where nothing changes
(a turntable, say). When the kind changes, the main zone switches to that
kind's mode through its own action; while it stays the same nothing
happens, so a mode chosen by hand holds until the next change. No signal
(a pause, an input switch) ends no kind: the same kind after it is no
change. A kind left empty, the main
zone off, an announcement, the receiver test, the time before the start
has settled and the 30 seconds after an activity set its own sound mode
change nothing. The kind comes from the decoder the receiver
reports (`SYSDA`), the input channels where the setup interface reports
them, and otherwise the audio format (`SSINFAISFOR`, such as 3/2/.1), so
Dolby Digital 2.0 from a TV is stereo. When the receiver reports a new channel
layout (`OPINFINS`) without the format, the format is asked again. How
receivers name Atmos and DTS:X is not confirmed yet.

**Playback** (needs the receiver connected, it reads its inputs): a menu
with **Link a player to an input** and **How playback is shown**.

- **Link a player to an input**: pick an input, then the media player of the
  device on it, such as an Apple TV, a streamer or a Chromecast. The list
  offers every input but the tuner, whose information comes from the receiver
  itself; an input with a player shows it after the arrow. The network input
  takes **Music Assistant's** player (see below); it has no full volume
  switch. The receiver's own players are not offered, nor Music Assistant
  players made of them (its *Home Assistant MediaPlayers* provider): linked
  to the network input, play would go back and forth. With no player linked
  yet, the step suggests one: for an input renamed after its device (*Apple
  TV*) the one player whose name holds those words, for the network input
  the one Music Assistant player named after the receiver. It is only a
  suggestion; clear it to leave the input unlinked. On receivers that list their network services one by one
  (Favorites, Internet Radio, Server …) each of them counts as a network
  input. Every zone that plays the input then shows the player's title,
  artist, album, series, artwork, position and app, and its state (playing,
  paused, buffering, idle). Play, pause, stop, skip, seek, shuffle and repeat
  go to the player, as far as it has them; power, volume, mute and the input
  stay the receiver's. The zone's `linked_player` attribute names the player.
  On a network input the network player's own title and controls come back
  while the linked player is neither playing nor paused but the network
  player is. A player that is unavailable leaves the zone on, with the
  input's own information. A player with a media browser is a folder in the
  zone's browser; one that can search is searched too when Assist looks for
  media on the zone (see Voice below). Either way, playing an item switches
  the zone to the player's input first. Clearing the player unlinks the input. Submitting the
  player's step saves the link. Per input:
  - **Main zone switches to this input when the player starts** (default off):
    the main zone turns on if needed and switches to the input, through its
    own action, so the turn-on volume and the volume limit apply. Nothing
    happens while a zone already plays the input, when the player comes back
    after being unavailable, when it is already playing as Home Assistant
    starts, or while the main zone's player is unavailable. A start counts
    only once the player has kept playing for 3 seconds, so a chime, a
    doorbell or a short announcement on a speaker wired to the receiver does
    not switch it; buffering or a short drop in between does not start the
    wait over, a pause or a stop ends it. A second player
    that starts within 5 seconds of a switch is paused instead, so two players
    cannot take turns. The logbook shows the switch as caused by the player,
    and the event `denonavr_plus_input_followed` tells automations (data:
    `entity_id` of the main zone's player, `source`, `previous_source`, `None`
    when the zone was off, and `player`).

    While one input has this switched on, only what a zone plays keeps
    playing: when the main zone follows a player, and when it is switched by
    hand or by the remote to another input with a linked player, the linked
    players whose input no zone plays are paused (stopped, if they cannot
    pause). A player that Zone 2 plays keeps playing, also with Zone 2 hidden.
    Nothing is paused when the main zone switches to an input without a
    linked player (the TV, the tuner, the network for an announcement), when
    it only turns on, or when the receiver first reports after a start or
    reload. On a follow from standby the pause comes once the zone is on the
    new input, not with the old input it wakes up on.
  - **Switch the player on and off with the input** (default off): when a
    zone that is on switches to the input, or is switched on on it, the
    player is switched on if it is off; when every zone that played it is
    switched off, the player is switched off too. A zone moving to another
    input leaves it on. Nothing is switched for what already plays when the
    receiver first reports after a start or reload, nor during an
    announcement. Only for players that can be switched on or off (or are in
    standby).
  - **Turn off after this many minutes without playing** (empty: never, up
    to 240): when the player has stopped (paused, idle, off or standby; a
    TV that reports just *on* counts as in use) and a zone that is on still
    plays the input, that zone turns off after the minutes
    set, through its own action, so the logbook shows it. A player that plays
    again, or the zone switched off or to another input, ends the wait; it
    starts again once the player stops. A change of the zone's volume starts
    the wait over, as someone is there, and so does a new time set here. An unavailable player starts no wait,
    and during an announcement nothing starts or ends. The wait is kept in
    memory: after a restart of Home Assistant or a reload it starts over.
  - **Keep the player at full volume** (default off): the volume is set on the
    receiver, so while a zone that is on plays the input, the player is set to
    100 % and unmuted: when the zone switches to the input, when the option is
    switched on, and whenever the player's volume or mute changes. A player
    that refuses gets no second command until its volume changes again. Not
    for a device with its own speakers, such as a television: it would play
    at full volume there whenever the receiver plays its input.

  A linked player that is renamed stays linked under its new entity id. One
  that no longer exists (checked once Home Assistant has started) raises a
  repair, **Linked media player not found**, which unlinks it; to link
  another player instead, pick the input here again.
- **Pause the linked player when the zone is switched off** (default on):
  switching a zone off from Home Assistant (its player or an automation)
  pauses the linked player of the input it played, or stops it if it cannot
  pause, so it does not play on to a receiver that is off. Only a player that
  plays; not while another zone stays on with the same input. With **Main
  zone off puts the receiver in standby**, the players of every zone that was
  on are paused. Switching off at the receiver or by its remote pauses
  nothing. The turn-off does not wait for the player, and a player that
  refuses does not fail it. Switch the option off if you link a television
  and keep watching on its own speakers once the receiver is off.
- **Playing or idle by the input signal** (default off): a zone on an input
  without a linked player shows *Playing* while the input carries a signal and
  *Idle* without one, instead of *On*. The receiver reports the signal of the
  main zone's input (`SSINFAISFSV`, `NON` without one); another zone uses it
  while it plays the same input and otherwise stays *On*. Network sources and
  the tuner keep their own state, and a linked player decides by itself,
  since a paused streamer often keeps sending a signal. Experimental: not yet
  tried on a receiver, and whether every model reports when a signal stops is
  unknown. Note that an HDMI source in its menu often sends a signal too.

**Activities** (needs the receiver connected, it reads its inputs): an
activity sets a zone up in one go. **New activity** (directly when there is
none yet) or **Change or delete an activity**; first the name and zone (and
delete), then the input and what else that zone takes. Submitting the second
step saves the activity. Per activity:

Sound mode, HDMI output, audio delay and speech clarity are the main
zone's and are asked only for it; Zone 2 offers its own inputs.

- **Name**, **zone** and **input** (needed). The name is what the zone's
  *Activity* select, the `start_activity` action and voice commands use; case
  and spaces do not matter, and one name is used once.
- **Sound mode** (main zone): from the main zone's list as it shows, or typed.
- **Volume** in dB as the receiver shows it, kept below the zone's maximum
  volume. Empty: the turn-on volume or the volume as it was.
- **Highest volume while it runs** in dB (optional): while the activity runs,
  until its zone turns off, leaves its input or another activity starts,
  Home Assistant sets no volume above it and brings the zone down when the
  receiver's knob or remote raises it. An announcement in between ends
  nothing; a changed value holds at once; after a restart the limit holds
  again if the zone is still on the activity's input.
- **HDMI output** (main zone, receivers with the HDMI output select):
  Auto, Monitor 1 or Monitor 2.
- **Audio delay** in ms (main zone, receivers with the audio delay), in the
  receiver's range: for lip sync with this activity's picture. With Auto
  Lip Sync on, the receiver may correct it itself.
- **Speech clarity** (main zone): switch it on, off, or leave it.
- **Switch on the linked player**: the player linked to the input (Playback),
  such as a streaming box.
- **Also switch on**: one more media player, remote or switch, such as the
  TV when the input's linked player is the streaming box.

Starting an activity goes through the zone's media player: it switches the
zone on if needed (with the turn-on volume), selects the input (a renamed
input, a refused input behave as there), then sets the sound mode, the HDMI
output, the audio delay, the volume and speech clarity, in that order, and
switches on the linked player and the other device last, without waiting
for them. What is left empty stays as it is. A zone's first
activity adds its select, its last one removes it; changing activities
otherwise needs no restart.

**Entities** (works even when the receiver is off): a toggle per group of the
entities that start hidden, with how many it holds: Audio, Speakers, Video and
picture, Graphic EQ, Zones, Receiver, Diagnostics. A group shows only entities
the integration hid; one you enabled or disabled yourself stays as it is, and
speaker entities of channels the receiver does not have stay hidden. Removing
a group off hides again only what it showed. Shown entities appear
within half a minute, when Home Assistant reloads the integration.

**Connection** (works even when the receiver is off; a change restarts the
integration):

- **Check interval**: how often the receiver is checked over HTTP while telnet
  is connected, 30 to 600 seconds (default 60). Changes arrive over telnet at
  once anyway; while telnet is down the check runs every 10 seconds.
- **Now playing over HEOS** (default on): title, artist, cover and play/pause for
  network sources. Turn it off if another program needs the HEOS connection.
- **HTTP only** (default off): never opens the telnet connection, for a receiver
  whose one telnet session another program keeps. Discovery asks nothing over
  telnet either: the inputs come from `Deviceinfo.xml`, and model-dependent
  settings appear only if an earlier start or the capability check saw their
  answer. Power, volume, mute, source and the settings read over HTTP stay usable
  and follow changes on the receiver within 10 seconds (the check interval does
  not apply); everything else is unavailable. The signal information and the
  setup settings are not read again by themselves, and the receiver test and
  capability check need telnet.
- **Read setup settings every** … minutes (default 15): the graphic EQ, video
  setup and amp assign have no push. They are read when the connection comes up,
  after every change from Home Assistant, and at this interval to notice changes
  made on the receiver's menu; 0 reads them only then.

## Removal

1. Settings → Devices & Services → **Denon AVR Plus** → three dots on the receiver
   entry → **Delete**. This removes the device and all its entities. The settings
   stored on the receiver itself are not changed.
2. Remove it where you installed it: in the Marketplace (Settings →
   Marketplace → **Installed**) or, before Home Assistant 2026.11, in HACS.
   For a manual installation, delete
   `<config>/custom_components/denonavr_plus`.
3. Restart Home Assistant.

Automations, scripts and dashboards that use the removed entities are not deleted;
Home Assistant shows them as unavailable until you change or remove them.

## Network ports and protocols

The integration talks to the receiver only, on the local network, and Home
Assistant always opens the connection (client) towards the receiver (server).
To let the two communicate through a router or VLAN firewall, allow the Home
Assistant host to reach the receiver on these ports. Nothing needs to be
opened towards the internet.

One thing leaves the local network: cover art. HEOS names the picture of what
plays as an address on the music service's image server, and Home Assistant
fetches it from there to show it (its image proxy, as for every media
player). The receiver itself talks to the internet for streaming, HEOS and
firmware updates; that is the receiver's, not this integration's.

| Port | Protocol | Purpose                                                                                                                                                                               | Ordinality |
|------|----------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------|
| **23/tcp** | Telnet | Primary control channel and real‑time push: power, volume, mute, source, sound modes and all state updates                                                                            | **Required**, unless the HTTP only option is on |
| **8080/tcp** | HTTP (goform) | Discovery (`Deviceinfo.xml`), the reconciliation poll (`…StatusLite.xml`) and, while telnet is down, the commands (`formiPhoneAppDirect.xml`), the sound state, every zone's status and the settings that have an entity (`AppCommand.xml`, `AppCommand0300.xml`). Port 80 on receivers before 2016 | **Required** |
| **60006/tcp** | HTTP (UPnP/AIOS) | Device description read at setup and after a reconnect, for firmware version and serial number; the ACT service to choose a sound mode such as *Dolby Audio - DD + DSur* | Optional (degrades gracefully) |
| **1900/udp** | SSDP (multicast) | Automatic discovery of the receiver on the LAN                                                                                                                                        | Optional (auto‑discovery only) |
| **1256/tcp** | Length‑framed JSON | Not currently used (reserved for future use)                                                                                                                                          | Unused |
| **1255/tcp** | HEOS CLI | Now‑playing media, album art and transport (play/pause/next) for network sources                                                                                                      | Optional (degrades gracefully) |
| **10443/tcp** | HTTPS (setup config) | Graphic‑EQ per‑band values, the Video setup menu (HDMI setup/CEC, ARC, OSD, TV/4K format), Amp Assign, the DTS decoder version, and on newer receivers the settings per input and the speaker layout — settings with no telnet token, read/write (non‑disruptive; self‑signed cert) | Optional (graphic EQ + video + speaker setup) |
| **11080/tcp** | HTTP (setup config) | The same, on newer firmware that closes 10443; used only when 10443 does not accept a connection | Optional (as 10443) |

Notes:

- Plan for **one telnet (23) connection** per receiver. Reports differ by
  model and even for one model: on an AVC-X3700H the author of
  denon-connect ran two integrations side by side, while the author of
  Denon Advanced Audio reports collisions with a second telnet client on
  the same model (see below). An AVR-X1700H takes three sessions but sends
  every answer to every session, so each client also sees the others'
  answers. The probe script tests it on your receiver
  ([test](protocol/09-status-diagnostics-and-discovery.md#test-concurrent-telnet-sessions)).
  Connect one integration or program to it at a time. The Denon and
  Marantz AVR Remote app counts too while its tuner screen is open.
  A link that stays down for 5 minutes while the receiver answers over
  HTTP raises the repair *"… does not accept a control connection"*; one
  that goes down at least 5 times in 10 minutes raises *"Control
  connection to … keeps breaking"*. The author of Denon Advanced Audio
  reports collisions with a second telnet client on an AVR-X3700H, which
  that integration opens once per 30 s poll.
- The HEOS (1255) and setup‑config (10443) channels are only opened when the
  receiver advertises the matching capability; both are non‑disruptive.
- Protocol details per receiver generation, a model comparison and test
  procedures are in [docs/protocol](protocol/README.md).

## What you get

Settings are organized into **sub‑devices that mirror the receiver's own setup
menus**, so a large control set stays tidy instead of crowding one page. The main
receiver device keeps the day‑to‑day controls (player, power, source, sound mode,
quick select, input mode, front‑display dimmer); the **Audio**, **Video**,
**Picture**, **Speakers**, **Inputs** and **Graphic EQ** sub‑devices each carry
their own part of the setup (**Inputs** only on receivers with settings per
input). **Picture** holds the image‑quality tuning (a coherent group,
split off from Video like the Graphic EQ is split off from Audio); **Video** holds
the output/connectivity settings (video mode, HDMI setup, on‑screen display, TV/4K
signal format). The sub‑devices are in the receiver's room: one without a room
takes it, and when the receiver moves, those that were in its room move along. A
sub‑device you put in another room stays there, and the zone devices (Zone 2,
Zone 3) keep a room of their own. Where the receiver's setup interface names
a zone (its Zone Rename, such as *Kitchen*) and a Home Assistant area has that
name or alias, the zone's device goes into it while it has no room: the main
zone places the receiver. Case, spacing and umlauts aside: the receiver's
keyboard has none, so *Kueche* finds the area *Küche*. Once per zone; no area
is created, and the receiver's names never name a device. The names are read
at every start, so a name cleared on the receiver places nothing (confirmed
on an AVR-X2600H). The lists below are grouped by
entity type; each entity lands on the sub‑device its setting belongs to.
Select options follow what the receiver lists in its device description:
an AVR‑X2600H offers no Manual for MultEQ, Video Mode Bypass and the 8K
resolution appear only on receivers that list them (AVR‑X2600H, AVC‑X3700H,
AVC‑A10H), and Input Mode leaves eARC out where the receiver's list does
(AVC‑8500H, SR6011; some receivers without eARC still list it). ARC and
eARC are shown when the receiver reports them, but cannot be chosen: the
receiver switches to them by itself, and no command sets them. Number
ranges do too: levels in dB as the receiver publishes them, and Audio Delay,
Containment Amount and Dialog Control by the values it publishes. Bass and
Treble on a receiver that publishes no range (AVR‑X2000 and older) go from
−6 to +6 dB in whole dB, as the protocol documents give them. Effect
Level keeps 0–15, because receivers report 0 although their description
starts at 1. Auro-Matic Strength takes the range the receiver publishes
(0–15 on newer receivers such as the AVC‑A10H, 1–16 on the AVR‑X4300H), and
0–15 where none is published.

- **Media player** per zone (main + zone 2 where present): power, volume, mute,
  source selection, and (main zone) sound mode. On the main zone, network sources
  show **album art, track/artist/album and play/pause/next transport**, with
  position, repeat and shuffle (via HEOS). Receivers without HEOS (AVR-X2000
  and older) show title, artist, album, cover and the elapsed time from their
  on-screen list and take play, pause, stop and skip over telnet. The tuner shows its station,
  the preset's name or the frequency, and the recalled preset; on DAB the
  station with its programme type (as the artist) and ensemble (as the album),
  as far as the receiver reports them (`DA ?`; the scrolling DAB text and the
  slideshow stay on the receiver's screen). Skip steps through the presets. On any
  other input the player shows the input's name, with the sound mode and the
  signal (decoder and sample rate, such as `DOLBY TRUEHD · 48 kHz`) below it,
  and a source‑aware **input icon** (TV, disc, tuner, Bluetooth, USB, cast, …).
  The main zone's **quick selects** follow the inputs in the source menu, by
  their names, and on receivers from 2012 to 2014 their **favorite
  stations**; picking one recalls it.
  Play, pause and skip show only while a network source plays (on the tuner,
  skip only). Zone 2 on the main zone's source (or on a network source) shows
  what plays there and takes play, pause and skip too. An input with a
  **linked player** (options, Playback) shows that player's title, artwork,
  position and state, and takes its transport.
- **Zones as a group**: joining zone 2 to the main zone (Home Assistant's
  join, or the group dialog of the media player) sets it to the main zone's
  source, so it follows every change of input. Leaving the group keeps the
  current input without following. Only the main zone leads.
- **Media browser and `play_media`** on every zone: quick selects (zone 2
  its own, numbered), sources and tuner presets (by number, with the name
  where the receiver gives one, such as `01 MNM`; a preset holding a
  frequency without a name shows the frequency) to pick, each kind with its
  own icon. Named presets are found by their name too ("play MNM"). Folders without a
  picture show the integration's logo. On receivers with
  HEOS the main zone also plays any URL and Home Assistant's own media sources
  (text to speech, radio, …), shown on the first level (HEOS `play_stream`,
  not yet tried on a receiver); another zone hears them by joining the main
  zone. Receivers without HEOS take quick selects, sources and presets only.
  Each **linked player** with a browser of its own (an Apple TV, a Chromecast)
  gets a folder with that browser, named "Player (Input)" (only the player's
  name when both are the same), on each zone that offers the input; playing from it switches
  the zone to the player's input, then plays on the player. A zone in standby
  is turned on first, also when a source or a sound mode is picked.
- **Voice**: "play Kino on the living room receiver" works with Assist. The
  player searches its quick selects, inputs and HEOS favorites by name
  (`media_player.search_media`) and Assist plays the first match. Linked
  players that can search (Music Assistant can) are searched as well, so
  "play Queen on the living room receiver" finds Music Assistant's library
  and plays it on the network input. Order: names equal to the query, names
  starting with it, then what the linked players found, then names that
  contain it. A linked player that fails or takes more than 10 seconds is
  left out.
- **Artwork for inputs**: an input without cover art (TV, Blu-ray, game,
  tuner, …) gets its own picture, a colour and a pictogram per kind of input,
  which the media control card paints as its background.
- **Announcements** on receivers with HEOS (main zone): text to speech and
  other media played with `announce` (as voice assistants and `tts.speak`
  do) plays over HEOS at the announcement volume (the call's
  `extra: {volume: 0.5}`, or the option). Power, input, volume and mute are
  kept before and put back once it has played; the sound mode follows the
  input. Music that played over HEOS before does not resume: HEOS replaces it.
- **HEOS music** on receivers with HEOS (main zone): the browser's HEOS folder
  holds the receiver's music sources (HEOS favorites, local media servers and
  USB, TuneIn, playlists, history, signed-in services), in pages of 50.
  Albums and playlists play as a whole, now, next, at the end or replacing the
  queue (`enqueue` of `play_media`); tracks and stations play alone. As with
  the HEOS integration, `play_media` also takes a favorite or a quick select by
  name or number (`media_content_type: favorite`, `media_content_id: Bayern 3`). The HEOS
  favorites also follow the quick selects in the source menu. Favorites need
  the HEOS system signed in to a HEOS account, which the HEOS app normally has
  done; this integration asks for no account.
  The HEOS folder also holds the **queue**: an item plays from it, the media
  player's clear playlist empties it, and actions read and change it (see
  Actions). The player names the HEOS service it plays from (`app_name`, such
  as TuneIn) and the station of a radio (`media_channel`). A playback error
  HEOS reports shows as a repair until something plays again.
- **Sound mode** as two coupled selects: a genre group (Movie/Music/Game/Pure)
  and the modes within the active group (context aware, includes Auto). The
  group follows the receiver when it changes there, from the list of sound
  modes it sends with every change. A mode that combines a decoder with an
  upmixer (Dolby Audio - DD + DSur, say) has no command some receivers take,
  among them the AVR-X2600H: the integration picks it by its number in the
  receiver's list over HTTP, as Denon's app does, and where nothing comes
  back sends the nearest mode before it in the list and steps on, as the
  knob on the receiver does.
- **Selects**: Dynamic Compression, Dynamic Volume, Reference Level Offset,
  MultEQ, Restorer (Denon; on Marantz M-DAX takes its place), ECO, Front Display dimmer, Video Mode, Picture Mode, HDMI
  Monitor Out, HDMI Audio Out (Amp/TV), HDMI Resolution, Aspect Ratio, Input Mode
  (ARC/eARC/…), Quick Select, Subwoofer Mode (LFE / LFE+Main), Room Size, Volume
  Scale, Volume Limit (written with as many digits as the receiver reports;
  while it reports Off, three digits and, if the receiver keeps its value,
  two), Muting Level, Power On Level (the receiver's own: Last,
  Mute or Level, with the level in dB as a number beside it, up to the main
  zone's volume limit; where the
  receiver answers it, writing it not yet tried on a receiver), a per speaker
  group crossover frequency (Hz)
  plus a Crossover Speaker Selection (All / Individual) that gates them against a
  single All Crossover,
  a per speaker group size (Large/Small), the number of subwoofers (None/1/2,
  or None/1 on receivers that answer yes or no, such as the AVR‑X2000 and
  AVR‑X2600H), Front Speaker (A/B/A+B), Amp Assign
  (the amp‑assignment mode — options are read from the receiver per its amp type,
  e.g. 7.1ch + Front B / 9.1ch / Bi‑Amp / Zone2), the amp‑assign Floor Layout and
  Height Speakers (options read from the receiver), and LPF for LFE (80–250 Hz).
  On **Video**: HDMI Power‑Off Control,
  Pass‑Through Source, RC Select, On‑Screen Volume position, Now‑Playing display,
  4K Signal Format, TV Format (NTSC/PAL). On **Picture**: Noise Reduction. Each
  only when the receiver advertises it.
  A video or HDMI setup item the receiver grays out (ARC while HDMI Control is
  off, Pass‑Through Source while Pass Through is off) shows the value its menu
  shows and refuses a change with the reason; the attribute `settable` says
  whether it can be changed now and, for the HDMI setup, `own_setting` what
  the receiver itself has stored for it.
- **Newer receivers** (the Web Control generation, AVC‑X3800H/X3900H; from
  LaserGuruGuy's recordings of an AVC‑X3900H, not yet tried by this
  integration):
  - On **Inputs**, per input as the receiver names it: **4K/8K Signal Format**
    (Standard, Enhanced, 8K Enhanced, and Custom where the input allows it)
    and **HDCP** (Auto, 1.4, 2.3, Custom where allowed). An input the
    receiver grays out (TV Audio) is shown, not changed.
  - **Speaker layout** (on Speakers), the successor of Amp Assign, with the
    layouts this receiver allows. A new layout makes the receiver reset the
    choices of the speaker positions and front speaker A/B, so the select only
    prepares it (attribute `prepared`) and the button **Apply speaker layout**
    writes it. If the receiver reset anything, a repair says how many settings
    and puts them back: first the layout, then each position the user has not
    changed since, then front speaker A/B. It is refused when the speaker
    preset is another one now or the layout was changed again; the restore
    point is kept in the repair, also over a restart of Home Assistant. A
    layout the receiver does not show in time is an error, and the repair
    stays, as it may have taken it all the same. A second layout change while
    the repair is open keeps the state before the first one.
  - **Speaker connection** sensors per position (front, center, surround,
    surround back, front wide, heights, top surround): speakers and pre‑out,
    pre‑out only, or none. Diagnostic, start disabled.
  - **Subwoofer mode** (standard, directional) and **Subwoofer layout**
    (left/right, front/rear) sensors where the receiver reports them; the
    layout only in directional mode, unknown in standard mode.
- **Switches**: Main Power, Main Mute, Tone Control, Dynamic EQ, Loudness
  Management, Cinema EQ, Subwoofer, Speaker Virtualizer, Center Spread,
  DTS Neural:X, Low Frequency Containment (LFC), Graphic EQ, Auto Lip Sync,
  All Zone Stereo, and — on **Video** — HDMI Control (CEC), ARC/eARC, TV Audio
  Switching, HDMI Power Saving, Smart Menu, HDMI Pass‑Through, On‑Screen Info.
- **Volume** per zone in dB, settable (−80 dB up to the receiver's maximum or
  the zone's maximum from the options), next to the media player's 0–100 %.
- **Numbers**: Bass, Treble, Subwoofer Level, LFE, Dialog Control, Center Level,
  Audio Delay, Effect Level, Containment Amount, Sleep Timer, per channel
  volume trim and speaker distance for each configured speaker (the
  distance only on receivers that list their channels' levels; the AVR-X2000
  shows its distances in the setup report only). The distance is in the unit
  the receiver reports, metres or feet; while a Dirac Live filter is active
  the receiver reports delays instead, and the distances are unavailable.
  Subwoofer Level is unavailable while the Subwoofer Switch is off in
  Stereo or Direct: the receiver ignores a new level then.
  And — on
  **Picture** — Contrast, Brightness, Saturation, Enhancer.
- **Graphic EQ** (a sub‑device, when the receiver has one): the on/off, a
  speaker‑selection mode (L/R · Each · All), the channel being adjusted, and one
  slider per band (63 Hz … 16 kHz). Selecting a channel loads that channel's own
  curve; the sliders **stage** it and **Apply** writes the whole band block to
  the receiver at once. **Copy Curve** seeds the manual EQ from the reference
  curve, and **Default** resets the channel to flat. See the equalizer card
  recipe below.
- **Sensors** (diagnostic): sample rate, decoder, audio format, input signal,
  mode info and sound mode; and per zone the selected **source**, under the
  name Home Assistant shows.
- **Favorites** (a sensor, starts disabled): how many HEOS favorites and
  quick selects there are, with the attributes `heos_favorites` and
  `quick_selects` listing their names in the receiver's order, for
  dashboards and lists without the media browser (as Sonos's favorites
  sensor). HEOS favorites need the HEOS system signed in.
- **Connection** (a diagnostic sensor, starts disabled): the telnet response
  time in ms (unknown while telnet is down), with the attributes `telnet`
  (up or down), `drops_24h` (how often telnet dropped in the last day),
  `heos`, `web_interface`, `setup_port` and `generation`. The same, for every
  receiver, is in Home Assistant's system information (Settings → System →
  Repairs → ⋮ → System information), for a help request without a
  diagnostics file; neither holds an address, MAC or serial number.
- **Activity** per zone (a sensor, enabled): what the zone plays in one word,
  for automations outside the receiver (dim the light for a film, keep the
  heating up in the room in use): *off*, *announcement*, *music*, *radio*,
  *film*, *TV*, *game* or *on*. Told from the linked player's media type
  while it plays or pauses (a film, an episode, music), then from the input:
  the tuner and HEOS stations are radio, the network input and its services
  music, the game, TV and cable inputs game and TV, the disc players film.
  These are the receiver's input codes, so a renamed input keeps its meaning.
  Anything else is *on*.
- **Mute all zones** and **All zones off** on the receiver (buttons, with more
  than one zone): every zone that is on is muted, or turned off (the main zone
  last), each through its own media player, so limits, the logbook and
  *Main zone off = standby* apply. A zone that fails stops none of the
  others; the press then reports the error. For a goodnight by voice or a
  dashboard.
- **Why no sound?** per zone (a button): see the action below; the button
  fixes what it safely can and posts what it found as a notification.
- **Picture check** on the receiver (a button): see the action below; the
  button posts what it found as a notification.
- **Activity** per zone with activities (a select, enabled; see Options →
  Activities): choosing one starts it. It shows the activity last started
  on the zone, here, by the action or by voice, while the zone is on and on
  its input. Once the zone turns off or leaves the input, the activity has
  ended and the select shows nothing, also when the zone later comes back
  to that input; an announcement ends nothing. After a restart of Home
  Assistant the activity is still shown if the zone is still on its input.
- **Speech clarity** (a switch, enabled), where the receiver has a Dialogue
  Enhancer, Center Level Adjust or Dynamic Volume: on, it sets the Dialogue
  Enhancer to medium where the receiver has one, otherwise raises the center
  level by 3 dB (to +12 dB at most), and sets Dynamic Volume to medium where
  it was off. It remembers what it changed, also over a restart of Home
  Assistant, and off puts back only that. A setting you change by hand while
  it is on is put back to the value before it, too. If the receiver refuses
  a step (in standby, say), the switch stays on with what did change:
  switching it on again tries the rest, switching it off again puts back
  what is left. The Dialogue Enhancer
  (`PSDEH`) has not been tried on a receiver yet.
- **Signal sensors**, on receivers with the setup interface (not the AVR-X2000):
  input and output resolution, HDR, color space and color depth, and the
  input FRL rate on the Video device, the input signal's channels and the active
  speakers on the Audio device. Input resolution and HDR start enabled; they
  are read at setup, with each poll and a few seconds after an input, power or
  signal change. Resolution and HDR also follow the lines the receiver sends
  by itself over telnet (`SYSDVIN`, `SYSDVOUT`, `SSINFSIGHDR`; an AVR-X2600H
  every minute); a new resolution or HDR there reads the other fields again.
  Seen on an AVR-X2600H and an AVR-X2700H.
- **Binary sensors**: telnet connectivity, and on receivers with HEOS whether
  HEOS reports a **firmware update** (asked twice a day; HEOS gives no version,
  so the update is installed from the receiver's menu or the HEOS app). The
  firmware binary sensor starts disabled: the update entity below shows the
  same where Home Assistant lists updates.
- **Firmware** (an update entity, on receivers with HEOS): the same update
  under Settings → Updates. Its installed version is the receiver's firmware;
  its latest version is the installed one while there is no update and
  "Newer version" while there is one, because HEOS names none. It installs
  nothing. After an update the receiver restarts; when the integration
  connects again it reads the version anew, and the device page shows it.
- **Device page**: the firmware, with the DTS decoder's version where the
  setup interface or the receiver over telnet (`SSINFFRMDTS`, an AVR-X2600H
  sends it) reports it (for example `3.139.174 (DTS 4.30.10.15)`), as
  hardware the HEOS network module, and as model ID the interface level
  (`CommApiVers 0301`), which names the receiver's generation.
- **Recover audio** (a button, starts disabled): standby and back on with the
  input it had, for a receiver that has lost its sound.
- **Model-dependent controls**, created only when the receiver answers their
  query at setup (they have no name in its device description): Auto Standby,
  12 V Triggers 1 and 2, Speaker Preset, Bluetooth Transmitter, Dialogue
  Enhancer, Effect Speakers, IMAX (mode, audio settings, high- and low-pass
  filter, subwoofer and its output), Auro-Matic 3D (preset, strength) and
  Auro-3D mode, Dirac Live filter slot, Tactile Transducer (on/off, level,
  low-pass filter), and on Marantz M-DAX, DAC Filter and Illumination. Their
  command formats come from the denonavr library (M-DAX from Marantz's 2019
  command list) and most have not been tried on a receiver yet. The Dirac
  Live slots show the names of their filters once the receiver has sent
  them (it does by itself after an input, sound mode or signal change); an
  empty slot is left out. A speaker preset
  holds the whole speaker setup; when it changes, the integration reads the
  speaker sizes, distances, levels and crossovers again.
- **Quick select buttons**: one per quick select the receiver reports, named
  after it, that recalls it; for the main zone, and for Zone 2 where the
  receiver answers `Z2QUICK ?` (those start disabled with Zone 2's other
  settings). Easier on a dashboard, in Apple Home or by voice than the select,
  which shows nothing once a preset was changed.
- **Buttons**: save a quick select preset (one per preset the receiver reports),
  reset all channel levels, restart the network module. They start disabled.
- **Remote**: the on-screen menu keys (see Actions). It starts disabled: its
  on/off is the main zone's power, which the media player already has.
- **Network Music** per zone, a switch for Music Assistant and automations: on turns
  the zone on and to the network input; off turns the zone off only while it
  still plays the network, so it never ends a film. It is on while the zone
  plays the network. It starts disabled and is shown once a player is linked
  to the network input (Configure → Playback); one you disabled yourself stays
  disabled.
- **Music plays in**, on receivers with a network input and more than one
  shown zone: a select (the main zone, zone 2, zone 3 or all zones) and three
  entities that follow it, for Music Assistant's player controls. **Music**
  (a switch) turns the chosen zones on and to the network input, and off
  only those still playing it; **Music volume** (a number, 0–100 %) is the
  chosen zone's volume as its media player shows it, through that media
  player, so the zone's limit and the largest jump up hold; **Music muted**
  (a switch) mutes the chosen zones. With all zones the volume shows the
  main zone's, and a change moves every zone by as much. Changing the
  choice while music plays moves it: the zones newly chosen start it, the
  others stop it if they still play it. The receiver plays one network
  stream, so the zones share it. The choice is kept over a restart. They
  start disabled and are shown like the Network Music switches.
- **Tuner**: the preset (a select, 01–56 or A1–G8) and the FM frequency in
  MHz (a number, to tune directly). Where the receiver names its presets,
  each option carries the name after the number (`01 MNM`); the option then
  changes when another station is stored on the preset, so an automation
  that must keep working plays `tuner_preset/01` on the media player
  instead. While no zone plays the tuner both are
  unknown; choosing a preset or a frequency then turns the main zone on and
  switches it to the tuner first, as the receiver takes tuner commands only
  then. Both start disabled: the media player already shows the station,
  skips through the presets and has them in its browser. Recalling and tuning
  have not been tried on a receiver yet.

### Enabled and disabled entities

A receiver offers well over a hundred settings, so only what you change while
listening starts enabled:

- the media players, the sound mode selects, quick select and the main
  zone's quick select buttons
- tone (bass, treble, tone control), Dynamic EQ, Dynamic Volume, Dynamic
  Compression, MultEQ, Cinema EQ, center level and Dialog Control
- subwoofer on/off and level, All Zone Stereo, sleep timer, front display dimmer
- the volume of each zone in dB
- the decoder and connectivity sensors

Everything else starts disabled: speaker setup (channel levels, distances,
crossovers, sizes, amp assign), video and HDMI setup, picture adjustment, the graphic EQ, volume
limits and scale, the sound mode parameters, and the power and mute switches,
which repeat the media player. The sample rate, input signal, audio format and
mode info sensors also start disabled, because they change with every track and
fill the history, and so do the sound mode and source sensors, which repeat the
media player. Enable any of them on the device page under its entities, or
in the entity's settings. Home Assistant keeps your choice from then on. To
show a whole group at once, use Configure → **Entities** (see Options); the
Speakers group shows the channel levels of the speakers the receiver has.

Channel levels follow the speakers: when a speaker is removed on the
receiver, its level is disabled, even if you had enabled it; when one is set
up again, its level comes back if the integration had disabled it and you use
channel levels (one of a speaker that stayed is shown). A level you disabled
yourself stays disabled, and those of speakers that did not change are not
touched.

Speaker crossover frequencies are a discrete, non-uniform set, so they are
exposed as a select rather than a stepped number. The current crossover per group
is read over telnet; the selectable frequencies are the fixed Denon
crossover grid (a protocol constant, verified live), the same as every other
enum's values.

### Graphic equalizer card

The graphic EQ is exposed as plain entities (one number per band, plus the
speaker‑selection and channel selects), so any card can drive it. The
entities are disabled by default; enable them first. For a fader look, this
integration ships no card; a fader card such as **`wrodie/mixer-card`** (added
to HACS as a custom repository) takes the range from each band. Pointing a
fader's `value_entity_id` at its own band shows the value in dB rather than
percent. A fader can land between the receiver's 0.5 dB steps; the integration
rounds each edit to the nearest step. A minimal Lovelace example:

```yaml
type: vertical-stack
cards:
  - type: entities
    entities:
      - switch.avr_x3600h_graphic_eq_enabled
      - select.avr_x3600h_graphic_eq_speaker_selection
      - select.avr_x3600h_graphic_eq_channel
      - button.avr_x3600h_graphic_eq_apply
      - button.avr_x3600h_graphic_eq_copy_curve
      - button.avr_x3600h_graphic_eq_default
  - type: custom:custom-mixer-card
    showActiveButton: false
    faders:
      - entity_id: number.avr_x3600h_graphic_eq_63_hz
        value_entity_id: number.avr_x3600h_graphic_eq_63_hz
      - entity_id: number.avr_x3600h_graphic_eq_125_hz
        value_entity_id: number.avr_x3600h_graphic_eq_125_hz
      - entity_id: number.avr_x3600h_graphic_eq_250_hz
        value_entity_id: number.avr_x3600h_graphic_eq_250_hz
      - entity_id: number.avr_x3600h_graphic_eq_500_hz
        value_entity_id: number.avr_x3600h_graphic_eq_500_hz
      - entity_id: number.avr_x3600h_graphic_eq_1_khz
        value_entity_id: number.avr_x3600h_graphic_eq_1_khz
      - entity_id: number.avr_x3600h_graphic_eq_2_khz
        value_entity_id: number.avr_x3600h_graphic_eq_2_khz
      - entity_id: number.avr_x3600h_graphic_eq_4_khz
        value_entity_id: number.avr_x3600h_graphic_eq_4_khz
      - entity_id: number.avr_x3600h_graphic_eq_8_khz
        value_entity_id: number.avr_x3600h_graphic_eq_8_khz
      - entity_id: number.avr_x3600h_graphic_eq_16_khz
        value_entity_id: number.avr_x3600h_graphic_eq_16_khz
```

Pick a channel, adjust the nine faders, then press **Apply** to write that
channel's curve. Editing requires MultEQ **off** and the graphic EQ **enabled**
(both are entities above). The graphic EQ entities start disabled; enable them
on the **Graphic EQ** device first. Entity ids follow your device name — adjust
the prefix to match yours.

## Actions

### Send command (`denonavr_plus.send_command`)

Sends a telnet command to the receiver exactly as given, for settings that
have no entity. Target one media player of the receiver; any zone's player
reaches the same receiver.

| Field | Required | Description |
|---|---|---|
| `command` | yes | The command as in the protocol documents, for example `PSDYNEQ ON` or `MV?`. Printable ASCII, at most 134 characters. |

```yaml
action: denonavr_plus.send_command
target:
  entity_id: media_player.avr_x3600h
data:
  command: PSDYNEQ ON
```

Asked for a response (`response_variable` in a script), the action returns the
lines that start with the command's first two letters and arrive within two
seconds, for example `{"replies": ["MV50", "MVMAX 80"]}` for `MV?`. A change
pushed at the same moment, say from the remote, can be among them.

While telnet is down, a command goes over the web interface instead, as the
media players do; a query cannot, because its answer only comes back over
telnet, so the action reports an error. It also reports one when the receiver
cannot be reached. This replaces `denonavr.get_command` of the official
integration.

### HEOS queue (`denonavr_plus.get_queue`, `remove_from_queue`, `move_queue_item`)

As the HEOS integration's actions: `get_queue` returns the queue (queue id,
title, artist, album, image; the first 100), `remove_from_queue` removes items
by their `queue_ids`, `move_queue_item` moves them to `destination` (from 1).
They work on the main zone of a receiver with HEOS.

```yaml
action: denonavr_plus.get_queue
target:
  entity_id: media_player.avr_x2600h
response_variable: queue
```

### Why no sound? (`denonavr_plus.why_no_sound`)

Checks a zone for what may keep it silent and answers in plain words, in Home
Assistant's language. It uses what the integration already knows; only on a
network source of a zone that is on (not USB or iPod) it asks the receiver's
own network check (setup interface, waiting at most 3 seconds), and says when the receiver reaches no router, or its
router but not the internet (read as Denon Advanced Audio reads it on an
AVR-X3700H, not yet confirmed here). In this order: no telnet connection (then nothing
else can be told), the zone off, muted, a volume of −60 dB or below, Zone 2
following a main zone that is off, an input the zone refused before, HDMI
audio going to the TV (main zone), speakers B selected, the TV chosen in the
options playing through its own speakers on TV Audio (an LG webOS TV), the linked player not
playing, and no signal on the input (where the receiver reports one: the
main zone's input, not the network or the tuner; with the linked player
playing, it points to **Recover audio**), last the network check, and on
the network input Music Assistant set up without a player linked here (with
the entities for its player controls). When nothing applies it says so.

With `fix`, it switches the zone on (and waits a few seconds for the
receiver to start), unmutes, sends HDMI audio to the receiver and switches an
LG webOS TV's sound to ARC where that was the cause. Zone 2 following the main zone is checked on the main zone's
input. The volume, the speakers and the inputs
are only named: that is the listener's call.

| Field | Required | Description |
|---|---|---|
| `fix` | no | Put right what can safely be put right; false if left out. |

```yaml
action: denonavr_plus.why_no_sound
target:
  entity_id: media_player.avr_x2600h
data:
  fix: true
response_variable: result
```

The response lists the findings: `check` (a key such as `muted`), `message`
and `fixed`.

### Picture check (`denonavr_plus.picture_check`)

Checks whether the picture leaves the receiver as it arrives, and says in
plain words what makes it worse. It compares the main zone's video input and
output, as the video sensors show them (the setup interface, or the lines the
receiver sends over telnet): a lower resolution, HDR lost, Dolby Vision lost.
Where it can tell why, it says so: the receiver's HDMI output resolution set
below the input. Otherwise it names what to check: the 4K signal format
(*Enhanced*) on the receiver and the TV, the output resolution and the cable.
It draws no conclusion about the TV from the HDMI diagnosis the receiver sends
by itself (`SYHDMIDIAG…`): on an AVR-X2600H that gave a 4K HDR TV at most
1080p and no HDR. The diagnosis is in the diagnostics as `hdmi_sink`.
When the receiver reports nothing on its output (the TV off or not
connected), it says that instead of comparing. When the picture comes out as it
goes in, it says so; HDR10+ coming out as HDR10 counts as HDR. It needs the main
zone on and a receiver that reports its video: the button is there only where
the video sensors are. It changes nothing. A receiver has one video path, so any of its media players gives the
same answer.

```yaml
action: denonavr_plus.picture_check
target:
  entity_id: media_player.avr_x2600h
response_variable: result
```

The response lists the findings: `check` (a key such as `hdr_lost`) and
`message`.

### Start activity (`denonavr_plus.start_activity`)

Starts one of the zone's activities (Options → Activities), as the zone's
*Activity* select does. An activity of another zone is not found.

| Field | Required | Description |
|---|---|---|
| `activity` | yes | The activity's name; case and spaces do not matter. |

```yaml
action: denonavr_plus.start_activity
target:
  entity_id: media_player.avr_x2600h
data:
  activity: Film
```

### Voice: intents and LLM tools

Four intents for Assist and for LLM agents:

- **`DenonAvrStartActivity`** (slot `activity`, and optionally `name`,
  `area` or `floor` for the zone): starts the activity. Without a zone it
  takes the zone that has an activity of that name; where several have one,
  the zone in the voice satellite's area, otherwise it asks which. An
  unknown name is answered with the activities there are; a refused input
  is said, not logged as an error. The answers are in the language of the
  request.
- **`DenonAvrWhyNoSound`** (optional `fix`, and `name`, `area` or `floor`):
  says what the action *Why no sound?* finds. Without a zone it checks the
  main zone, or the zone in the satellite's area.
- **`DenonAvrSetSoundMode`** (slot `sound_mode`, and optionally `name`,
  `area` or `floor`): sets the main zone's sound mode by a name of its list
  (renamed and readable names, or the receiver's own), in any case. An
  unknown name is answered with the names the list has.
- **`DenonAvrWhatIsPlaying`** (optionally `name`, `area` or `floor`): says
  what the zone plays: its input, the title and artist where known, and for
  the main zone the sound mode, the audio format the receiver decodes and the
  video format at its input. Without a zone it takes the zones that are on,
  then the main zone or the one in the satellite's area. Parts the receiver
  has not reported are left out; an LLM agent also gets them one by one.

All four look only at this integration's media players exposed to the
assistant; naming Zone 2 for the sound mode means its receiver. An LLM agent with the Assist API gets them as tools while one of
those players is exposed. The default conversation agent needs sentences
for them, in `config/custom_sentences/<language>/`; the user guide has
examples. Speech clarity needs no intent of its own: once its switch is
exposed, Home Assistant's own *turn on* and *turn off* reach it. Those match
the entity's full name (*AVC-X3700H Speech clarity*) or an alias, so give it
the alias *Speech clarity*; the user guide has sentences such as *make the
voices clearer* for it.

### Volume ramp (`denonavr_plus.volume_ramp`)

Moves a zone's volume to a level over a number of seconds, one receiver step
(0.5 dB on most models) at a time, as for a wake-up or a fade-out. When the
time is too short for every step, it takes larger steps, at most four a
second. The action returns at once; the steps follow in the background. A
new ramp, any change of the volume (from Home Assistant, an announcement,
`restore` or the receiver itself) or the zone switched off, however it
happens, stops a running ramp; a duration of 0 sets the volume at once. The zone has to be on; otherwise the action reports that.
The level is on the same scale as `media_player.volume_set` and respects the
zone's maximum volume from the options.

| Field | Required | Description |
|---|---|---|
| `volume_level` | yes | The level to end at, 0 to 1. |
| `duration` | no | Seconds, 0 to 3600; 10 if left out. |

```yaml
action: denonavr_plus.volume_ramp
target:
  entity_id: media_player.avr_x2600h
data:
  volume_level: 0.45
  duration: 120
```

### Wake up (`denonavr_plus.wake_up`)

Switches a zone on quietly on a source and lets the volume rise over some
minutes, for waking up to the radio. The zone comes on (with its turn-on
volume, if set), goes to the start volume, switches to the source and rises
to the end in the background, as `volume_ramp` does: touching the volume
stops the rise where it is. The blueprint *wake up with the radio* runs it
on chosen days at a time.

| Field | Required | Description |
|---|---|---|
| `source` | no | A source, quick select or favorite as the zone's source list names it; empty: the source the zone plays. |
| `volume_level` | yes | The level to end at, 0 to 1, as for `media_player.volume_set`. |
| `duration` | no | Seconds the rise takes, 0 to 3600; 300 if left out. |
| `start_volume_level` | no | The level to start at, 0 to 1; 30 dB below the end if left out, never above it. |

```yaml
action: denonavr_plus.wake_up
target:
  entity_id: media_player.avr_x2600h
data:
  source: Internet Radio
  volume_level: 0.35
  duration: 600
```

### Duck and unduck (`denonavr_plus.duck`, `denonavr_plus.unduck`)

`duck` lowers a zone that is on by some dB, for the doorbell, a phone call
or an announcement on another speaker, without changing its input. `unduck`
brings it back to the volume before the duck, over a short ramp; with a
`duration` on `duck` that happens on its own. Ducking again while ducked
counts from the volume before the first duck and moves the end. If the volume
was set in between (the remote, a slider), `unduck` leaves it as set, and the
next `duck` counts from there. A zone that is off is left alone by both, and
switching a zone off forgets its duck. The duck lives in memory until Home
Assistant restarts; the zone's maximum volume applies.

| Action | Field | Required | Description |
|---|---|---|---|
| `duck` | `db` | no | dB to lower by, 1 to 60; 20 if left out. |
| `duck` | `duration` | no | Seconds until it comes back on its own, 1 to 3600; without it, until `unduck`. |
| `unduck` | `duration` | no | Seconds the way back takes, 0 to 60; 2 if left out. |

```yaml
# The doorbell rang: 25 dB lower for 30 seconds.
action: denonavr_plus.duck
target:
  entity_id: media_player.avr_x2600h
data:
  db: 25
  duration: 30
```

### Setup report (`denonavr_plus.setup_report`)

Returns the receiver's speaker and room setup as it reports it: speaker
sizes (for the surround back and the subwoofer their presence, such as
*NON* for none set up), and the crossovers, distances (not while a Dirac
Live filter is active) and levels of the speakers set up (the receiver also reports them for groups and channels
without a speaker), the levels as calibrated (the channel adjust only on
receivers that report no others), and
the Audyssey, tone and subwoofer settings (`report`), with a readable
Markdown text (`text`)
for a notification or a note. The diagnostics file carries the same report.
Call it with a response:

```yaml
action: denonavr_plus.setup_report
target:
  entity_id: media_player.avr_x2600h
response_variable: setup
```

The integration also keeps the last report. While Home Assistant watches
(telnet connected), changes are taken in quietly: they come from you, here or
at the receiver. What changed while it did not watch (Home Assistant off, the
receiver restarting after a firmware update or a reset) is compared once the
receiver has answered again, and a repair *The receiver's setup changed*
lists the differences (up to 20). Only values known before and after count,
and only the setup itself: speakers, crossovers, distances, levels, MultEQ,
the Dirac filter, the subwoofer mode, LPF for LFE and the room size. Tone,
Dynamic EQ and Dynamic Volume change with the input on some receivers and
are not compared. Ignore the repair to dismiss it; later changes raise it
again. The differences are listed in Home Assistant's language, speakers
under the receiver's own names (as their entities); the action's text is
English.

### Snapshot and restore (`denonavr_plus.snapshot`, `denonavr_plus.restore`)

`snapshot` keeps what a zone does now (power, input, volume, mute);
`restore` puts it back, sending only what differs. Announcements do this on
their own; the actions are for your own sequences, such as a doorbell that
switches the receiver to a camera input for a while. `restore` without a
snapshot reports that instead of doing nothing. The snapshot lives until
Home Assistant restarts.

```yaml
action: denonavr_plus.snapshot
target:
  entity_id: media_player.avr_x2600h
```

### Store tuner preset (`denonavr_plus.store_tuner_preset`)

Stores the station the tuner plays as one of the receiver's 56 presets. The
tuner must be the source of a zone that is on; otherwise the action reports
that instead of sending a command the receiver would ignore. On older
receivers the presets are named A1 to G8; preset 9 is B1 there.

| Field | Required | Description |
|---|---|---|
| `preset` | yes | 1 to 56. |

```yaml
action: denonavr_plus.store_tuner_preset
target:
  entity_id: media_player.avr_x2600h
data:
  preset: 5
```

### Remote (`remote.send_command`)

The receiver's remote entity drives its on-screen menu. Commands: `up`,
`down`, `left`, `right`, `enter`, `back`, `option`, `info`, `channel_level`
(the channel level menu), `setup_menu_on`, `setup_menu_off`. `num_repeats` and
`delay_secs` work as usual; turning the remote on or off switches the main zone.

```yaml
action: remote.send_command
target:
  entity_id: remote.avr_x3600h_remote
data:
  command: [setup_menu_on, down, enter]
```

## Device triggers: changes

The receiver device offers **Input changed**, **Sound mode changed**, **Audio
format changed** and **Video format changed**; each zone's device offers **Input
changed** for its zone. Each fires when the value changes. Not counted: what
the receiver has when the integration starts, the first 10 seconds after the
control connection comes back, an announcement (its switch to the network input
and back, and on the main zone the sound mode and format that come with it), and
the receiver test. Optionally a trigger waits for one value, ignoring case: an
input by its code or its name (`CD`, `Apple TV`; `TV` is TV Audio, not Apple
TV), a sound mode or format containing a text (*Audio format changed* to
`atmos`, *Video format changed* to `HDR`; HLG and Dolby Vision are named so).

| Trigger | The value | Example |
|---|---|---|
| Input changed | the input's code; `trigger.to_name` is its name | `MPLAY`, *Apple TV* |
| Sound mode changed | the sound mode as the receiver reports it | `DOLBY SURROUND` |
| Audio format changed | the decoder (`SYSDA`); none without a signal | `DOLBY ATMOS`, `PCM` |
| Video format changed | the input's resolution, with HDR (setup interface or telnet) | `3840x2160p 60Hz HDR10` |

`trigger.from` and `trigger.to` hold the value before and after. The same
changes go to the event bus as `denonavr_plus_changed` (data: `device_id`,
`zone`, `kind` (`input`, `sound_mode`, `audio_format`, `video_format`),
`from`, `to`, and `to_name` for an input).

```yaml
triggers:
  - trigger: device
    domain: denonavr_plus
    device_id: <the receiver's device>
    type: audio_format_changed
    to: atmos
actions:
  - action: light.turn_off
    target:
      area_id: living_room
```

## Device trigger: turn on requested

With network standby off, a receiver that is off does not answer on the network
and cannot be switched on from Home Assistant. For that case the receiver device
offers the trigger **Turn on requested while the receiver does not answer**.
Build an automation with it that switches the receiver on another way, for
example with an infrared blaster or through HDMI-CEC from the TV.

As long as such an automation exists, the receiver's media players stay usable
while it does not answer and show it as off; turning one on runs the automation.
Once the receiver answers again, turning on goes over the network as usual.

```yaml
triggers:
  - trigger: device
    domain: denonavr_plus
    device_id: <the receiver's device>
    type: turn_on
actions:
  - action: remote.send_command
    target:
      entity_id: remote.living_room_ir
    data:
      command: denon_power_on
```

After a restart of Home Assistant while the receiver does not answer, its media
players are set up from what the integration read the last time it reached the
receiver, so turning on works then too. The other entities stay unavailable until
the receiver answers; then the integration sets itself up in full by itself. A
receiver that has never been reached since it was added has to be on for setup.

When the receiver answers, a start after the first one builds the entities
from the last state the integration knew (inputs, speakers, channels, quick
selects, the setup menus, and their values) and does not wait for the
receiver: only its device description is read first, which takes well under
a second. That state is saved at each start and again 10 seconds after a
change while the receiver is connected, so a speaker or trim change made
before a restart is what the next start shows. The rest is asked in the
background, and the current values, including changes made on the receiver
while Home Assistant was off, follow within a few seconds; until then an
entity shows the value from before the restart. The first start after adding
the receiver, after a firmware update, or while the answers of its
model-dependent controls are not known yet (the receiver was in standby at
every start so far), asks everything first and takes a few seconds.

Whichever way it started, once the receiver has answered everything the
integration compares what it reports with what the entities were built from.
If the receiver reports other capabilities (a firmware update, another
speaker group, a new menu, quick selects that came after its first answers),
the integration sets itself up once more, at most once until Home Assistant
restarts. The diagnostics show how long each part took (`setup_timings_ms`;
`entry_setup` is the integration's whole setup, `platforms` the part creating
the entities; Home Assistant's own setup time also counts waiting for other
integrations starting at the same time) and how the start went (`start_path`): `fast` from the last start, `preloaded`
with part of it, `full` asking everything, `offline` while the receiver did
not answer.

A receiver that has run for a long time sometimes answers its device
description (`Deviceinfo.xml`) garbled or without its model, while telnet
keeps working. For a receiver known from an earlier start that is no
problem: the last good description stands in and everything is set up as
usual (logged at info level). Without one, the media players start from the
last discovery and the rest follows once the receiver answers properly. If it
keeps happening, unplug the receiver for a minute.

## Event: input followed

When the main zone follows a linked player (**Main zone switches to this
input when the player starts**, under Configure → Playback), Home Assistant
gets the event `denonavr_plus_input_followed`, with the player's context. The
logbook shows it as *switched to Apple TV because Apple TV started*.

| Field | Value |
|---|---|
| `entity_id` | The main zone's media player |
| `source` | The input it switched to, as the media player names it |
| `previous_source` | The input it played before; `None` when the zone was off |
| `player` | The linked player that started |

```yaml
triggers:
  - trigger: event
    event_type: denonavr_plus_input_followed
    event_data:
      player: media_player.apple_tv
actions:
  - action: light.turn_on
    target:
      entity_id: light.living_room
    data:
      brightness_pct: 20
```

## Blueprints and an example dashboard

How to build on them: [user guide, sections 4 and 6](USER_GUIDE.md#4-everyday-use).

Three automation blueprints, to import in Home Assistant (Settings → Automations
& scenes → Blueprints → Import, with the file's GitHub address):

- [TV on, receiver on](../blueprints/automation/denonavr_plus/tv_on.yaml): the
  TV turns on, the receiver's zone follows with the TV's input and, if set, a
  sound mode and a volume; the TV turns off, the zone turns off, but only
  while it still plays the TV's input.
- [Night mode](../blueprints/automation/denonavr_plus/night_mode.yaml): between
  two times the volume stays below a limit and, if set, Dynamic Volume
  switches to a night setting and speech clarity switches on, and back.
- [Wake up with the radio](../blueprints/automation/denonavr_plus/wake_up.yaml):
  on chosen days at a time, `wake_up` switches a zone on quietly on a source
  and lets it rise to a volume over some minutes.

[An example dashboard view](../examples/dashboard.yaml) shows what the standard
cards do with this integration: the media control card with the cover or the
input's artwork, tiles with source, sound mode and volume, the quick selects as
buttons, the tuner and zone 2. Paste it into a dashboard's raw configuration
editor and replace `avr_x2600h` with your receiver's entity ids.

## With Music Assistant and the HEOS integration

The receiver has one HEOS player. Three integrations can reach it; each has
its own job, so nothing is controlled twice:

| Job | Where |
|---|---|
| Power, input, volume, sound mode, zones, tuner, quick selects | this integration |
| Now playing, transport, URLs, text to speech and announcements on the receiver | this integration (over HEOS) |
| HEOS favorites, local servers, TuneIn, playlists in the browser | this integration (over HEOS) |
| Your music library, streaming services, queues, playing on many speakers | Music Assistant (its HEOS, AirPlay or DLNA provider) |
| Grouping the receiver with other HEOS speakers in the home | the HEOS integration of Home Assistant |

With **Music Assistant**, set it up in three places:

1. **In Music Assistant**, play to the receiver through a provider it offers:
   **HEOS** on receivers with HEOS, **AirPlay** on receivers without (such as
   the AVR-X2000), **DLNA** where neither works. HEOS lets Music Assistant
   start the receiver's network player itself, but the receiver's display
   then shows a plain URL stream; AirPlay sends title and cover to the
   display and adds about two seconds of delay. Whether a receiver without
   HEOS switches to the same network input for AirPlay that the Network
   Music switch selects is not yet tried. Under the player's settings,
   **Player controls**: power by the receiver's **Music** switch, volume by
   **Music volume** and mute by **Music muted**; the **Music plays in**
   select then decides the zone. With one zone only, take the zone's
   **Network Music** switch and its media player instead. Do not leave the
   volume to Music Assistant's own AirPlay or HEOS volume: the receiver
   applies it to the main zone even while the music plays in zone 2, so it
   would change the TV's volume. Music Assistant lists only entities it has
   imported: add them first in the settings of its **Home Assistant**
   provider (*Player power control entities*, *Player volume control
   entities*, *Player mute control entities*). However the receiver is
   reached, Music Assistant sees it as one player: AirPlay and HEOS know
   no zones, and the music plays in the zone that is on the network input.
   Music Assistant then switches the zone on and to the network input to
   play, and off when it stops, without ending a film on another input; its
   volume slider is the receiver's volume. It waits up to 15 seconds for the
   switch to report on, and the switch reports on once the zone is on and
   on the network input.
2. **In this integration**, Configure → Playback: link the **network input**
   to Music Assistant's media player of the receiver (from the Music
   Assistant integration), whichever provider it plays through. The receiver's player then shows what Music
   Assistant plays, its skip, shuffle and repeat go to Music Assistant's
   queue (HEOS's own would only restart the stream), and Music Assistant's
   library is a folder in the receiver's media browser and is searched by
   voice on the receiver. While Music
   Assistant plays or is paused, HEOS's own title and cover step aside on
   that input; while it is idle, a HEOS favorite or a phone's stream there
   keeps its own title and controls. Leave **full volume** out: it is not
   offered on the network input, as Music Assistant's volume may be the
   receiver's.
3. **Optional:** **Main zone switches to this input when the player starts**
   on the network input lets the receiver follow Music Assistant even
   without the power control. As soon as one input follows, every switch of
   the main zone from one linked input to another pauses the player left
   behind, such as the Apple TV when Music Assistant takes over.

Announcements (`tts.speak`, a doorbell) still play over HEOS on the receiver
and pause no linked player. Zone 2 plays the network by joining the main zone
(Home Assistant's join); whether zone 2 can play a stream of its own is not
yet tried on a receiver.

**Sendspin**, Music Assistant's own protocol for playing in sync across
rooms, is not built into Denon or Marantz receivers. Music Assistant can take
a receiver into a Sendspin group through its AirPlay bridge; that is Music
Assistant's matter and needs nothing here, but it is not yet tried with a
receiver. The link in step 2 then goes to the player Music Assistant shows
for the receiver.

The **HEOS integration** is only needed to group the receiver with other HEOS
speakers. It may run alongside: HEOS takes several connections. Its media
player then shows the same music a second time; hide one of them if that is
confusing. Without other HEOS speakers it can be removed.

## Notes and limitations

Symptoms and what to do about them: [user guide, troubleshooting](USER_GUIDE.md#11-troubleshooting).
Which receivers work, and what differs by generation and brand:
[Compatibility](COMPATIBILITY.md).

- Some settings only apply to certain signals, sound modes or other
  settings, and a receiver in standby takes none. Where that is known, the
  integration waits for the receiver to confirm the new value (up to 1.5 s,
  then it asks once more) and otherwise reports why it kept the old one:

  | Setting | Taken only |
  |---|---|
  | Any setting of the main zone's sound, picture or speakers (also the volume limit and scale, the speaker preset and the LFE low-pass) | with the main zone on (or with **Turn the receiver on for a setting** under Zones and power) |
  | Dynamic Compression, Loudness Management, LFE level | while a Dolby or DTS signal plays |
  | Dialog Control | while DTS:X plays |
  | Effect level | in a DSP sound mode |
  | Subwoofer off | in Direct, Pure Direct or Stereo |
  | Front speakers A/B | with the amp assignment set to Front B |
  | HDMI resolution | with video conversion on and the i/p scaler on HDMI |
  | Graphic EQ | with MultEQ off |
  | Bass, Treble | with Tone Control on and Dynamic EQ off |
  | Tone Control | with Dynamic EQ off |
  | Contrast, Brightness, Saturation, Enhancer, Noise Reduction | in the Custom picture mode |
  | Center Level, Subwoofer Level, Restorer/M-DAX, Audio Delay, MultEQ and the Audyssey settings, Graphic EQ, Dirac filter, DAC filter | while the receiver's Audio menu shows the item (receivers that report it, from the AVR‑X3600H on); a grayed or hidden item is refused before anything is sent |

  Over HTTP (telnet down) nothing comes back to confirm by; Video Mode, which
  needs an active video signal, is not confirmed either.
- Speaker distances and crossovers are supported over telnet (read/write). Other
  advanced one time setup settings that the receiver exposes only through its web
  UI's configuration API (the speaker layout before the Web Control
  generation, per input assignment, some zone defaults) are not implemented.
- Room correction calibration remains a job for the receiver's own setup tooling.
