# Denon AVR Plus – user guide

This guide walks through Denon AVR Plus the way you use it: getting the
receiver in, finding your way around, daily use, tailoring it, automations,
testing a model, moving over from another Denon integration, voice assistants
and Apple Home, and what to do
when something does not work. Each section starts with what you get from it
and ends with the recommended setting.

The [reference](REFERENCE.md) lists every entity, option and action; this
guide links to it where details matter. The [README](../README.md) compares
Denon AVR Plus with the official integration.

> The screenshots come from Home Assistant 2026.10 talking to a simulated
> AVC-X3700H ([tools/simulate_receiver.py](../tools/simulate_receiver.py)),
> which answers with what real receivers sent. Names, numbers and the
> settings a model offers differ on your receiver.

**I want to …**

| … | Where |
|---|---|
| switch the receiver on, change input, volume or sound mode | the receiver's media player ([section 4](#4-everyday-use)) |
| start *Film* or *Music* with one choice | **Configure → Activities**, then the zone's *Activity* select ([Activities](#activities)) |
| see what the Apple TV or Music Assistant plays on the receiver's card | **Configure → Playback → Link a player to an input** ([Playback](#playback)) |
| make the voices clearer | the *Speech clarity* switch on the receiver's device, or by voice ([section 10](#10-voice-assistants-and-apple-home)) |
| hide inputs nobody uses, or rename them | **Configure → Sources** ([Sources and sound modes](#sources-and-sound-modes)) |
| limit the volume, set the turn-on volume, or have each input keep its own volume | **Configure → Volume** ([Volume](#volume)) |
| show the speaker, video or EQ settings | **Configure → Entities** ([Entities](#entities)) |
| recall a quick select from a dashboard or Apple Home | the *Quick Select* buttons on the receiver's device |
| turn the receiver on and off with the TV | **Configure → Zones and power → Input for the TV** ([Zones and power](#zones-and-power)) |
| turn a zone off when the Apple TV has stopped for a while | **Configure → Playback**, the input's *Turn off after this many minutes without playing* ([Playback](#playback)) |
| turn the receiver down for the doorbell or a call, and back after | the actions *Duck* and *Unduck* ([Reference](REFERENCE.md#duck-and-unduck-denonavr_plusduck-denonavr_plusunduck)) |
| stop an automation or an AI agent from turning it up all at once | **Configure → Volume**, *Largest jump up* ([Volume](#volume)) |
| fade out instead of a hard off, also before the sleep timer | **Configure → Fade and turn off** ([Fade and turn off](#fade-and-turn-off)) |
| turn a zone off when nobody is in the room | **Configure → Fade and turn off**, *Off when the room is empty* ([Fade and turn off](#fade-and-turn-off)) |
| wake up to the radio, getting louder slowly | the blueprint *wake up with the radio*, or the action *Wake up* ([Reference](REFERENCE.md#wake-up-denonavr_pluswake_up)) |
| ask what the receiver plays | Assist: *what is playing on the receiver* ([section 10](#10-voice-assistants-and-apple-home)) |
| keep it quiet while the children sleep or someone is on the phone | **Configure → Quiet mode**, and the *Quiet mode* switch ([Quiet mode](#quiet-mode)) |
| switch to Dolby Surround for Atmos and to Stereo for music by itself | **Configure → Sound by signal** ([Reference](REFERENCE.md#options)) |
| mute or turn off every zone at once | the *Mute all zones* and *All zones off* buttons on the receiver |
| see the speaker and Audyssey setup at a glance, or know when a firmware update reset it | the action *Setup report*, and the repair it raises ([Reference](REFERENCE.md#setup-report-denonavr_plussetup_report)) |
| find out why a zone is silent | the *Why no sound?* button, or ask Assist ([section 11](#11-troubleshooting)) |
| find out why 4K or HDR does not reach the TV | the *Picture check* button on the receiver ([section 11](#11-troubleshooting)) |
| move over from the official integration | [section 8](#8-move-over-from-another-denon-integration) |
| check that my model works | **Configure → Test the receiver** ([section 7](#7-test-a-receiver-model)) |

**Contents**

1. [Before you start](#1-before-you-start)
2. [Add the receiver](#2-add-the-receiver)
3. [Find your way around](#3-find-your-way-around)
4. [Everyday use](#4-everyday-use)
5. [Tailor it in the options](#5-tailor-it-in-the-options)
6. [Automations that work well](#6-automations-that-work-well)
7. [Test a receiver model](#7-test-a-receiver-model)
8. [Move over from another Denon integration](#8-move-over-from-another-denon-integration)
9. [With Music Assistant](#9-with-music-assistant)
10. [Voice assistants and Apple Home](#10-voice-assistants-and-apple-home)
11. [Troubleshooting](#11-troubleshooting)
12. [Questions](#12-questions)

---

## 1. Before you start

Four things decide whether the receiver runs smoothly. Check them once, on
the receiver and on your network:

| Check | Why | Where |
|---|---|---|
| **Network standby on** | Only then does a receiver in standby answer on the network, so Home Assistant can turn it on. | Receiver menu: Setup → Network → **Network Control** (older models: **IP Control**), set to *Always On*. |
| **A fixed address** | Home Assistant follows a new address by itself, but a fixed one avoids gaps. | Your router: a DHCP reservation for the receiver. |
| **One integration at a time** | Many receivers accept only one control connection (telnet). Two integrations on the same receiver disturb each other. | Coming from another Denon integration? Let Denon AVR Plus [take it over](#8-move-over-from-another-denon-integration). |
| **Ports 23 and 8080 open** | Telnet (23) carries control and live updates, HTTP (8080, or 80 before 2016) discovery. | Only if Home Assistant and the receiver are in different VLANs: allow these from Home Assistant to the receiver. The optional ports are in the [reference](REFERENCE.md#network-ports-and-protocols). |

Then install Denon AVR Plus from the Marketplace (HACS before Home Assistant
2026.11) and restart Home Assistant (see
[Installation](../README.md#installation)).

## 2. Add the receiver

Receivers on your network usually show up under **Settings → Devices &
services → Discovered**; select **Add** there. Otherwise add it by hand:

1. **Settings → Devices & services → Add integration**, search for
   **Denon AVR Plus**.

   ![Searching for Denon AVR Plus](images/guide/setup-1-search.png)

2. Enter the receiver's **IP address** and select **Submit**. Leave the
   field empty to pick from the receivers Home Assistant has found. Nothing
   else is asked: model, zones, inputs, sound modes and functions are read
   from the receiver.

   ![The IP address](images/guide/setup-2-address.png)

   If the receiver answers on the network but not on its control
   connection (telnet, port 23), setup says so and names the usual causes:
   another integration or program holding the receiver's one control
   connection, the AVR Remote app with its tuner screen open, a firewall
   rule. Remove the cause and select **Check again**, or **Continue without
   it for now**: the integration then works over the web interface and
   connects by itself once the port is free. A receiver that does not answer
   at all is often in standby with Network Standby off.

3. **Only for a device that is not a described AV receiver** (a system such
   as a network CD receiver, or a generation not seen yet), you are asked
   whether to test it after setup. Leave the toggle on: the test only reads
   at first and puts back everything it changes (see
   [Test a receiver model](#7-test-a-receiver-model)). Every Denon or
   Marantz AV receiver from 2010 on skips this step
   ([Compatibility](COMPATIBILITY.md)).

4. Put the devices in their rooms. The receiver comes with **sub-devices**
   for its setup menus (Audio, Video, Picture, Speakers, Graphic EQ) and one
   per additional zone.

   ![Assigning rooms](images/guide/setup-4-done.png)

> **Recommended:** give the **receiver** its room and **Zone 2** the room it
> plays in. Leave the sub-devices empty: they follow the receiver's room,
> also when you move it later. If you renamed the zones in the receiver's
> setup (Zone Rename) to the names of your rooms, the receiver and Zone 2
> go into those rooms by themselves, once.

![Zone 2 in the room its name on the receiver gives](images/guide/zone-in-its-room.png)

If the receiver is already set up in the official Denon integration or in
Denon AVR, you are asked first whether to take it over: see
[section 8](#8-move-over-from-another-denon-integration).

## 3. Find your way around

The integration entry lists the receiver and its sub-devices. The gear
(**Configure**) opens the options, the menu (⋮) has **Reconfigure** (a new
address) and **Download diagnostics**.

![The integration entry](images/guide/integration-entry.png)

The **receiver device** holds what you use while listening: the media
player, volume in dB, source and sound mode, quick selects, the Network
Music switch, dimmer, sleep timer and the tuner. The settings of the receiver's
setup menus sit on the sub-devices, the way the receiver groups them.

![The receiver's device page](images/guide/device-page.png)

A receiver has well over a hundred settings, so **only the everyday ones
start enabled**. Speaker setup, video and HDMI setup, picture adjustment,
the graphic EQ, volume limits and the fast-changing signal sensors are
there but hidden. Show a single one from its device page (*+N disabled
entities*), or a whole group at once from the options (see
[Entities](#entities)). The full list is under
[Enabled and disabled entities](REFERENCE.md#enabled-and-disabled-entities).

![The video signal sensors on the Video sub-device](images/guide/video-sensors.png)

Two things work differently from what you might expect:

- **Entity IDs are English** in every language, for example
  `switch.avc_x3700h_audio_dynamic_eq`, so examples and shared automations
  fit every installation. Which parts make up an ID is Home Assistant's own
  setting: by default it puts the room's name in front when the receiver is
  in a room, and *Recreate entity ID* uses the receiver's current name.
- **Some settings depend on the signal.** The receiver ignores, for example,
  Dynamic Compression without a Dolby or DTS signal and the video settings
  without a picture. A change that does not stick is usually that, not an
  error.

## 4. Everyday use

The media player is the receiver's remote in Home Assistant: power, volume,
mute, source and sound mode. On network sources it shows title, artist and
cover and takes play, pause and skip; on other inputs it shows the input with
its own artwork, the sound mode and the signal (for example
`PCM · 44.1 kHz`). On an input with a [linked player](#playback), such as an
Apple TV, it shows what that device plays and its buttons control it.

![The media player](images/guide/more-info-player.png)

For a dashboard, start from the
[example view](../examples/dashboard.yaml): paste it into a dashboard's raw
configuration editor and replace `avr_x2600h` with your receiver's entity
IDs. It uses Home Assistant's own cards only.

![The example dashboard](images/guide/dashboard.png)

What makes it work well, and what to keep when you build your own:

- **The media control card on top** shows what plays, with the input's
  artwork when there is no cover.
- **One tile with the player's features** (volume slider, source, sound
  mode) replaces a row of separate controls.
- **Quick selects as buttons.** A quick select sets input, sound mode and
  volume in one go, as stored on the receiver. Name them on the receiver
  (TV, Music, Radio, Game) and they get these names here; four short names
  fit as buttons.
- **The volume in dB** next to the player's percent: it is the number the
  receiver's display shows.
- **Play and pause on the tile** work for network sources and for every
  input with a linked player.
- **The tuner only while it plays.** Its preset and frequency are unknown
  otherwise; the example hides the section then. Choosing a preset switches
  the receiver to the tuner.
- **Zone 2 in its own section**, with the room it plays in.

Voice works too: "play TV on the living room receiver" finds quick
selects, inputs and HEOS favorites by name, and with Music Assistant
linked (section 9) "play Queen on the living room receiver" finds its
library.

## 5. Tailor it in the options

**Configure** on the integration entry opens the options. Apart from **Test
the receiver**, nothing here changes the receiver itself; it changes what
Home Assistant shows and does.

![The options menu](images/guide/options-menu.png)

### Volume

Per zone, in dB as the receiver shows it.

![Volume options](images/guide/options-volume.png)

> **Recommended:**
> - Set a **maximum volume** for every zone. Home Assistant never goes above
>   it, whether from a slider, a voice command or an automation with a
>   mistake. The receiver's own buttons and remote are not limited; for
>   them, use the receiver's Volume Limit.
> - Set a **turn-on volume** for zones that are switched on by automations,
>   so the receiver does not start at last night's party level. It applies
>   when Home Assistant switches a zone on; for the remote and the receiver's
>   own button too, set the receiver's **Power On Level** (a select on the
>   receiver's device, where it offers one).
> - Switch on **Remember the volume per input** if your sources differ a lot
>   in loudness: the turntable gets its own volume back after the TV, the TV
>   its own after the console.
> - Leave **Volume scale of the official integration** off, unless you
>   moved over from the official integration (the move switches it on).
> - Set a **largest jump up** (10 dB is a good start) if automations, voice
>   assistants or an AI agent set the volume: a slip from 30 % to 90 % then
>   rises over a few seconds, and you can stop it by touching the volume.

![The receiver's Power On Level, as a select and a level in dB](images/guide/power-on-level.png)

### Zones and power

Which additional zones get a device with its entities, whether turning
the main zone off puts the whole receiver in standby, and whether a setting
changed while the receiver is in standby turns it on first (the receiver
takes no setting in standby; without this, the setting says so), and whether
choosing an input for the main zone in standby leaves it in standby, as the
remote does (an AVR-X2700H takes the input so), and which TV is on the
main zone's HDMI output: on TV Audio, *Why no sound?* then notices a TV
playing through its own speakers and, for an LG webOS TV, sends its sound to
the receiver. With the TV chosen, **Input for the TV** makes the main zone
follow it: on and to that input when the TV turns on, off when the TV turns
off while the main zone still plays that input (music on another input keeps
playing). Switch off
a zone you do not use: its device and entities go away, and come back when
you switch it on again.

![Zones and power](images/guide/options-zones.png)

### Fade and turn off

Per zone, all off until you set them:

- **Fade out before off**: turning the zone off from Home Assistant lowers
  it first over the seconds you set (8 is gentle). Touch the volume, choose a
  source or start music during the fade and it stays on. The receiver's own
  remote and the *Music* switch turn off at once.
- **Fade out before the sleep timer** (main zone and zone 2): the same before
  the receiver's own sleep timer runs out; the receiver then switches itself
  off.
- **Off when the room is empty**: choose the occupancy or motion sensors of
  the room and the minutes. When none of them has seen anyone for that long,
  the zone turns off, with a fade if you set *Fade out before off*. A sensor that is offline counts as
  someone there, so the music never stops just because a sensor dropped out.

After a fade the next start brings back the volume from before, unless a
turn-on volume is set.

![Fade and turn off: a fade before off and before the sleep timer, and off when the room is empty](images/guide/options-turn-off.png)

### Quiet mode

Choose the zones, the entities that switch it on (a child's room occupied,
someone on the phone, a night helper) and the limit. While any of them is on,
those zones stay at or below the limit, even when someone turns the knob on
the receiver, and speech clarity comes on if you chose it. The **Quiet mode**
switch on the receiver turns it on by hand, also by voice with an alias such
as *night mode*.

![Quiet mode](images/guide/options-quiet.png)

### Sources and sound modes

Per zone, which inputs the media player offers and how they are called;
which sound modes the main zone offers. Names and hidden inputs set on the
receiver are taken over already. Sound modes show short names (Dolby
Surround instead of the receiver's Dolby Audio - DD + DSur); switch
**Readable names** off to see the receiver's names.

> **Recommended:** hide the inputs nobody uses. Rename on the **receiver**
> when you want the same names on its display; rename here when only Home
> Assistant should show them. Automations keep working with the receiver's
> names either way. Upper or lower case does not matter, and an input can also
> be chosen by its code (`AUX2`). A name that matches nothing gets an error
> that lists the choices.
>
> **Zone 2:** smaller receivers play no HDMI input in Zone 2 (an
> AVR-X2600H stays silent), only analog inputs, the tuner and network
> sources. After setup Zone 2's list leaves the HDMI inputs out when the
> receiver reports no HDMI for Zone 2; change it here if your Zone 2 plays
> them.
> When Zone 2 does not switch to an input, Home Assistant says so and hides
> it from Zone 2's list. If Zone 2 was on and the input does not come within
> ten seconds after all, it leaves the Zone 2 list here for good, where you
> can put it back. Which
> inputs are HDMI depends on how they are assigned on the receiver.

### Playback

Link the device on an input to its media player in Home Assistant, such as
an Apple TV on the Media Player input: **Link a player to an input**, pick
the input, then the player; submitting saves it. **How playback is shown**
has the two options below. While the input plays, the receiver's media
player shows what the Apple TV plays, with artwork and position, and its
play, pause and skip buttons control the Apple TV. Power, volume and the
input stay with the receiver, so one card does both. The receiver's media
browser has a folder for the Apple TV too: starting an app or a show there
switches the receiver to its input.

![The receiver's media player on the Apple TV's input: the Apple TV's title, cover and position](images/guide/more-info-linked.png)

![The Playback menu: link a player to an input, or how playback is shown](images/guide/options-playback.png)

![The linked player of an input, with its switches](images/guide/options-linked-player.png)

Per input, the **main zone can switch to the input when the player
starts** (it turns on if needed, and linked players that no zone plays
then pause; switching by remote to another linked input does the same),
**switch the player on and off with the input** (on when a zone switches to
the input, off when every zone that played it is off), **keep the player
at full volume**, since you set the volume on the receiver, and **turn off
after this many minutes without playing** (the zone turns off once the player
has been paused, idle or off that long; turning the volume starts the wait
over). The main zone follows the player only once it has played for 3
seconds, so a chime or a short announcement does not switch the receiver. An input you
renamed after its device gets that device's player suggested; the network
input gets Music Assistant's player of the receiver. **Pause the linked player when the zone is switched off**
(on by default) keeps a player from playing on to a receiver you switched
off in Home Assistant. **Playing or idle by the input signal** shows *Playing* or
*Idle* instead of *On* on inputs without a linked player; it is
experimental.

> **Recommended:**
> - Link every input with a device that Home Assistant knows: an Apple TV,
>   a Chromecast, a streamer. One media player card then shows and controls
>   what you hear.
> - Switch on **main zone switches to this input** for devices you start
>   from their own remote or app, such as an Apple TV. Leave it off for a device that plays
>   in the background, or the receiver switches when you did not want it.
> - Switch on **switch the player on and off with the input** for a
>   streamer or an Apple TV that should wake with the receiver.
> - Switch on **full volume** for players with their own volume (AirPlay,
>   Chromecast), so a lowered player does not make the receiver sound quiet.
>   Not for a television or another device with its own speakers.
> - Leave **pause the linked player when the zone is switched off** on,
>   unless you link a television and keep watching on its own speakers once
>   the receiver is off.

### Activities

An activity is one choice for what you do in a room, such as *Film* or
*Music*: it switches the zone on and sets its input, and if you like the
sound mode, the volume, the HDMI output, the audio delay, speech clarity,
the linked player and one more device such as the TV. Choose **New
activity** or **Change or delete an activity**: first the name and zone,
then the input and what else that zone takes (the sound mode, HDMI output,
audio delay and speech clarity are the main zone's). Submitting saves the
activity. Each zone with activities gets an
**Activity** select on its device; choosing *Film* there does it all, and it
shows *Film* while the zone stays on that input. The action **Start
activity** and voice commands (section 10) do the same.

![The second step of an activity: the input and what else the main zone takes](images/guide/options-activity.png)

> **Recommended:**
> - One activity per thing you really do, named as you would say it:
>   *Film*, *Music*, *Radio*, *Games*.
> - Set a volume only where it should always be the same; otherwise leave it
>   empty and the turn-on volume applies.
> - Switch on **Switch on the linked player** for the streaming box, and
>   choose the TV under **Also switch on**, so *Film* wakes both.
> - Set an **audio delay** only if the picture of this activity runs behind
>   the sound and Auto Lip Sync does not catch it.
> - **Speech clarity** on for activities where dialogue matters, such as a
>   *Late film*; the switch of the same name puts back what it changed.

### Entities

A toggle per group of the entities that start hidden, with how many each
holds. Shown entities appear within half a minute. An entity you enabled or
disabled yourself stays as it is.

![Entity groups](images/guide/options-entities.png)

> **Recommended:** show **Audio** if you adjust Audyssey, tone or surround
> parameters from Home Assistant, **Speakers** only while you set up the
> speakers. Keep **Diagnostics** off unless you look into a problem: its
> sensors change with every track and fill the history.

### Connection

How often the receiver is checked over HTTP, whether now playing comes over
HEOS, and how often the setup settings (graphic EQ, video setup) are read.
The defaults suit almost every installation; turn HEOS off only if another
program needs that connection. **HTTP only** is for a receiver whose one
telnet connection another program keeps: the integration then never opens it,
and only power, volume, mute, source and the settings the receiver gives over
HTTP stay usable, following changes within 10 seconds
([reference](REFERENCE.md#options)).

## 6. Automations that work well

Three blueprints cover the most common ones; import them under
**Settings → Automations & scenes → Blueprints → Import** with the file's
GitHub address:

- [TV on, receiver on](../blueprints/automation/denonavr_plus/tv_on.yaml):
  when the TV turns on, the receiver's zone follows with the TV's input and,
  if you like, a sound mode and a volume. When the TV turns off, the zone
  turns off, but only if it still plays the TV.
- [Night mode](../blueprints/automation/denonavr_plus/night_mode.yaml):
  between two times the volume stays below a limit, and Dynamic Volume can
  switch to a night setting and speech clarity on, and back.
- [Wake up with the radio](../blueprints/automation/denonavr_plus/wake_up.yaml):
  on the days you choose, at a time, a zone comes on quietly with internet
  radio, a favorite or the tuner and gets louder over some minutes. Touch
  the volume and it stays where it is.

  ![The blueprint wake up with the radio](images/guide/wake-up-blueprint.png)

Good practice for your own:

- **No waiting for the receiver to wake up** before choosing the input:
  selecting a source or a sound mode on a zone in standby turns it on
  first (unless **Choose the input in standby** is on).
- **Use quick selects for scenes** (`select.select_option` on the quick
  select): one command, and the receiver applies input, sound mode and
  volume as you stored them.
- **Set exact levels with the dB number** (`number.set_value` on
  `number.<receiver>_volume`) rather than the player's percent.
- **For a doorbell or an announcement** on a receiver with HEOS, play it as
  an announcement (`announce`, as `tts.speak` and voice assistants do):
  power, input, volume and mute come back by themselves afterwards. For your
  own sequences, `denonavr_plus.snapshot` and `denonavr_plus.restore` do the
  same.
- **Raw commands** (`denonavr_plus.send_command`) only for what has no
  entity; they are not checked against what the receiver can do.
- **Let the receiver follow your Apple TV** with **Main zone switches to
  this input when the player starts** (Configure → Playback) instead of an
  automation. To react to such a switch, trigger on the event
  `denonavr_plus_input_followed` (see the
  [reference](REFERENCE.md#event-input-followed)).
- **React to what plays** with the device triggers **Input changed**,
  **Sound mode changed**, **Audio format changed** and **Video format
  changed** (for example: Dolby Atmos starts, so dim the lights). Each can
  wait for one input by its code or name, or a format containing a text such
  as `atmos` or `HDR` (see
  [Device triggers](REFERENCE.md#device-triggers-changes)).
- **Receiver without network standby?** Build an automation on the device
  trigger **Turn on requested while the receiver does not answer** that
  switches it on by infrared or HDMI-CEC (see
  [Device trigger](REFERENCE.md#device-trigger-turn-on-requested)).

## 7. Test a receiver model

The receiver test finds out what your model does with this integration:
which settings it reports and which commands it confirms. It is optional:
run it to confirm a model that is not tested yet, after a firmware update,
or when a setting does not behave as expected. It starts from **Configure →
Test the receiver**, or, for a device that is not a described AV receiver,
from the repair *"<model>: receiver type not described yet"*.

![The start page](images/guide/test-1-start.png)

It has three steps and takes about six minutes:

1. **Read capabilities** only reads.
2. **Test quietly** changes tone, picture, timers and the display for a
   moment and puts each back. The page names the part of the receiver it is
   working on.

   ![Testing quietly](images/guide/test-3-quiet.png)

3. **Test what you hear and see** (mute, speakers, HDMI output, tuner,
   Zone 2, the setup menu on the TV) is asked first. Stay in front of the
   TV for it, or skip it.

   ![The question before the audible part](images/guide/test-4-ask.png)

A main zone that is off is turned on for the test and off again afterwards.
Closing the window stops the test and puts everything back. If the receiver
stops answering, the test writes nothing more, waits for it and puts back
what is still changed.

![The result](images/guide/test-5-done.png)

Reading the result:

- **Commands confirmed**: the receiver took the setting and reported it back.
- **Precondition missing**: the setting needs something the test does not
  change on its own, for example MultEQ off for the graphic EQ, or Zone 2
  on.
- **No effect**: the receiver ignored it. Usually the current signal or
  sound mode: a run with a film playing (Dolby or DTS sound and a picture
  through the receiver) tests more.
- If the title says **Check the receiver** instead of *Everything put back*,
  it lists the settings to set back by hand.

> **Recommended:** attach the diagnostics file to the receiver report the
> result links to (in GitHub Discussions, with model, firmware and version
> filled in where GitHub takes them over). Read it before you send it; addresses, MAC and serial
> number are replaced. That is how a model becomes *checked*.

## 8. Move over from another Denon integration

Coming from the official integration and wondering what you gain and what
changes? [Switching from the official integration](MIGRATING.md) answers
that in one page; this section has the details.

A receiver set up in the official **Denon AVR Network Receivers**
integration or in **Denon AVR** (LaserGuruGuy) is offered for the move when
you add it, found by its address, MAC or serial number; a player of the
receiver in **Denon HEOS** as well ([below](#from-denon-heos)):

![Taking over](images/guide/move-1-offer.png)

**Take over** does this:

- The other entry is **disabled**, not deleted, so both no longer disturb
  each other on the one control connection.
- Its entities **move here and keep their entity IDs**, names, rooms and
  history: dashboards, automations and the history graphs go on as before.
  From the official integration these are the zones' media players; from
  Denon AVR every entity Denon AVR Plus still has.
- The receiver's device here takes the **room and the name** of the old
  device, the name you gave it or else the receiver's own name from the
  HEOS app, unless it has a room or a name already (it may have taken a
  room from its own name); the entities follow its room as before, and the
  players show its name. The old
  integrations keep every zone's player on that one device; here a zone has
  a device of its own, which takes the old device's room unless it has one.
- From the official integration, the volume scale of the official
  integration is switched on, so `volume_set` levels sound the same, and a
  zone you had left off there (its options *Zone 2*, *Zone 3*) is disabled
  here as well. Enable it on its device page when you want it; **Configure
  → Zones** still lists it, as the receiver has it.

Chose *Set up separately*, or added Denon AVR Plus earlier? While the other
integration still runs the receiver, a repair offers the move.

### From Denon HEOS

**Denon HEOS** (`heos`) is one entry for every HEOS device in the home, with
a media player for the receiver among them. Denon AVR Plus shows what plays
over HEOS on the receiver's own media player, so that player is offered for
the move too, together with the official integration above or on its own.
What happens depends on what else is in Denon HEOS, because the player of a
running integration cannot change hands:

- **The receiver is Denon HEOS's only device:** Denon HEOS is disabled, and
  its player **moves here** with its entity ID, room, name and history and
  becomes the main zone's player. With the official integration as well,
  that one's media player keeps the main zone (it also carries zones,
  inputs and sound modes) and the HEOS player stays behind.
- **Denon HEOS has other devices too:** it **stays on** for them, and only
  the receiver's HEOS player is **disabled**. Denon HEOS then reloads by
  itself, and its other speakers drop out for a moment.

Wherever the HEOS player stays behind, a repair lists the automations and
scripts that use its ID, with the ID of the main zone's player that
replaces it, and HEOS actions on it (the queue actions with their
counterparts here). Groups with other HEOS speakers stay with Denon HEOS:
to keep grouping the receiver there, enable its HEOS player again; both may
run side by side, and the move is not offered again.

The HEOS part runs once the receiver's HEOS connection knows its player, a
few seconds after setup. Added Denon AVR Plus earlier, or HEOS was not up
in time? While the receiver's HEOS player is on, a repair offers the move;
ignore it to keep both. With the official integration still running the
receiver, that move is offered first.

To go back, **Configure → Undo the move**: the entities return to the old
integrations with their entity IDs, a disabled HEOS player and the entries
the move disabled are enabled again, and Denon AVR Plus is disabled.

![Undo the move](images/guide/move-5-undo.png)

## 9. With Music Assistant

Music Assistant plays your library and streaming services on the receiver
through HEOS (receivers with HEOS), AirPlay (receivers without, such as the
AVR-X2000) or DLNA; Denon AVR Plus does the rest (power, input, volume, sound
mode, zones). Which of them to choose, and what Sendspin means here, is in
the [reference](REFERENCE.md#with-music-assistant-and-the-heos-integration).
Three settings make them one:

![The receiver's media player on the network input, showing what Music Assistant plays](images/guide/more-info-music-assistant.png)


1. **Music Assistant, Player controls** of the receiver's player: power by
   the receiver's **Music** switch, volume by **Music volume** and mute by
   **Music muted**. Music Assistant offers only entities it has imported:
   first add them under *Player power control entities*, *Player volume
   control entities* and *Player mute control entities*, in the settings of
   Music Assistant's **Home Assistant** provider. Music Assistant then
   turns the zone on and to the network input to play, and off when the
   music stops, but never ends a film that runs on another input. Which
   zone plays is the receiver's **Music plays in** select: the main zone,
   zone 2 or all zones. Music in zone 2 leaves a film in the main zone
   alone, and the volume follows the choice, so Music Assistant never
   turns the TV up. A receiver with one zone only has no select: take the
   main zone's **Network Music** switch and its media player.
2. **Configure → Playback** here: link the **network input** to Music
   Assistant's player of the receiver. The receiver's card then shows what
   Music Assistant plays, skip and shuffle work on its queue, its library is
   in the receiver's media browser, and a voice search on the receiver finds
   it. Switching the zone off in Home Assistant pauses Music Assistant (the
   option **Pause the linked player when the zone is switched off**, on by
   default).
3. If you like, **Main zone switches to this input when the player starts**
   on the network input: the receiver then follows Music Assistant even
   without the power control. As soon as one input follows, switching from
   one linked input to another pauses the player left behind, such as an
   Apple TV when Music Assistant takes over.

> **Recommended:** all three. While Music Assistant is set up and the
> network input has no linked player, a repair says so and names the
> entities for step 1. Where one Music Assistant player is named after the
> receiver, the repair offers it: submit, and step 2 is done. There is no full volume switch on the network
> input: Music Assistant's volume is the receiver's.

## 10. Voice assistants and Apple Home

Each zone is a media player of the device class *receiver*. Assistants and
Apple Home show it as a receiver: on and off, volume and mute, and the inputs
of its source list. What they understand depends on the names you give.

| Assistant | What works | Names |
|---|---|---|
| **Assist** (Home Assistant) | On, off, volume, mute, pause and resume by the built-in sentences | Give the zone an alias you say easily ("Wohnzimmer Receiver"). For an input, expose a script that calls *Select media player source* and say the script's name. |
| **Google Assistant** | On, off, volume, input by name ("set the input on … to Apple TV") | Any input name; keep them short and distinct. |
| **Alexa** | On, off, volume, input | Alexa knows only a fixed set of input names, such as HDMI 1 to HDMI 10, TV, CD, Phono, Tuner, Game, Blu-ray, DVD, Media Player, Satellite and AUX 1 to AUX 7. Give inputs such names under **Sources** if Alexa should switch them. |
| **Apple Home** (HomeKit Bridge) | On, off and the input in the Home app and by Siri; volume through the Remote in Control Center | Add each zone in **accessory mode**, one HomeKit Bridge entry per media player; in a shared bridge it shows as a plain switch. |

**Louder and quieter by voice.** *Turn up the volume* without a number moves
the zone one volume step, like the button on the media player card. That is
the receiver's own 0.5 dB unless you set **Volume step** under **Configure →
Volume**; 2 dB is easy to hear. A number (*set the volume to 30 percent*)
sets the volume directly and does not use the step.

**Activities, sound modes, speech clarity, *Why no sound?* and *what is
playing* by voice.** An LLM agent (with the Assist API) can start an
activity, set the sound mode, say why a zone is silent and what it plays
(input, title, sound mode, audio and video format) as soon as the zone is
exposed. The built-in
Assist agent needs sentences for that: put a file such as this one in
`config/custom_sentences/en/denonavr_plus.yaml` and restart Home Assistant.
*Start the film activity*, *start the music activity in the living room*,
*set the sound mode to stereo*, *make the voices clearer*, *why is there no sound*, *fix
the sound in the kitchen* and *what is playing on the receiver* then work; a name the zone does not have is said
back with the ones it has. Keep the word *activity* (*Aktivität*) and *sound
mode* (*Klangmodus*) in these sentences: a sentence of your own wins over
Home Assistant's, and *start {activity}* alone would also catch *start a
timer* or *start the vacuum*. For the two speech clarity sentences, expose the
**Speech clarity** switch and give it the alias *speech clarity* (in German
*Sprachverständlichkeit*) on its settings page.

![Assist answers what the receiver plays](images/guide/assist-what-is-playing.png)

```yaml
language: "en"
intents:
  DenonAvrStartActivity:
    data:
      - sentences:
          - "start [the] {activity} activity [(in|on) [the] {area}]"
  DenonAvrWhyNoSound:
    data:
      - sentences:
          - "why (is there no sound|can't I hear anything) [(in|on) [the] {area}]"
      - sentences:
          - "fix the sound [(in|on) [the] {area}]"
        slots:
          fix: true
  DenonAvrSetSoundMode:
    data:
      - sentences:
          - "(set|switch) [the] sound mode to {sound_mode} [(in|on) [the] {area}]"
  DenonAvrWhatIsPlaying:
    data:
      - sentences:
          - "what is playing on the receiver"
          - "what is the receiver playing [(in|on) [the] {area}]"
  HassTurnOn:
    data:
      - sentences:
          - "make [the] (voices|dialogue) clearer"
        slots:
          name: "speech clarity"
  HassTurnOff:
    data:
      - sentences:
          - "(voices|dialogue) back to normal"
        slots:
          name: "speech clarity"
lists:
  activity:
    wildcard: true
  sound_mode:
    wildcard: true
```

In German, `config/custom_sentences/de/denonavr_plus.yaml`:

```yaml
language: "de"
intents:
  DenonAvrStartActivity:
    data:
      - sentences:
          - "starte die Aktivität {activity} [(im|in der|auf dem) {area}]"
  DenonAvrWhyNoSound:
    data:
      - sentences:
          - "warum (ist kein Ton|höre ich nichts) [(im|in der) {area}]"
      - sentences:
          - "repariere den Ton [(im|in der) {area}]"
        slots:
          fix: true
  DenonAvrSetSoundMode:
    data:
      - sentences:
          - "(stelle|schalte) [den] Klangmodus auf {sound_mode} [(im|in der) {area}]"
  DenonAvrWhatIsPlaying:
    data:
      - sentences:
          - "was (läuft|spielt) [gerade] (auf dem|der) Receiver [(im|in der) {area}]"
  HassTurnOn:
    data:
      - sentences:
          - "mach die (Stimmen|Dialoge) deutlicher"
        slots:
          name: "Sprachverständlichkeit"
  HassTurnOff:
    data:
      - sentences:
          - "(Stimmen|Dialoge) wieder normal"
        slots:
          name: "Sprachverständlichkeit"
lists:
  activity:
    wildcard: true
  sound_mode:
    wildcard: true
```

Without an area, the zone that has the activity is meant; if several have
it, the one in the voice satellite's area. With the alias, *turn on speech
clarity* works for the switch too.

> **Recommended:** hide the inputs nobody uses and rename the rest to what you
> say out loud (**Configure → Sources**); every assistant reads the same list.
> Expose the main zone and the zones you really speak to, not all of them.
> Settings such as Dynamic EQ are switches and selects of their own; expose
> only the few you change by voice.

## 11. Troubleshooting

For a silent zone, start with its **Why no sound?** button: it names the
cause in a notification and fixes what it can (power, mute, HDMI audio, and
an LG webOS TV's sound to ARC).

![Why no sound? names the cause](images/guide/why-no-sound.png)

| What you see | Likely cause | What to do |
|---|---|---|
| The receiver cannot be added (*cannot connect*) | It is off without network standby, or port 8080 is blocked. | Turn it on, check [network standby](#1-before-you-start), allow port 8080 from Home Assistant. |
| Repair *"… does not accept a control connection"*; only power, volume, mute, source and (from 2013) the sound mode, tone and Audyssey settings work, with a delay | Another integration or program holds the one telnet connection (the Denon or Marantz AVR Remote app too, while its tuner screen is open), or port 23 is blocked. | Disable the other integration (or [move over](#8-move-over-from-another-denon-integration)), close the app's tuner screen; allow port 23. |
| Repair *"Control connection to … keeps breaking"*; changes made on the receiver or in other apps show up late | The telnet connection went down at least five times in 10 minutes. Another integration or add-on connects to port 23 from time to time and takes the one telnet connection over (the official Denon AVR integration with telnet on, an add-on that reads the receiver's settings, the AVR Remote app's tuner screen), or the network connection to the receiver is unstable. The diagnostics list when it went down (`telnet_link_drops`). | Use one integration for the receiver's telnet connection, or switch the other one's telnet use off; close the app's tuner screen; use a cable or better Wi-Fi. The repair clears itself after 10 minutes without a drop. |
| Repair *"… reports control by apps switched off"* | The receiver answers `NSARA OFF`: control by the remote app is off on the receiver. Not yet seen on a receiver. | If settings from Home Assistant have no effect, switch control by apps on again in the receiver's setup menu; a report with the diagnostics helps. |
| The receiver cannot be turned on from Home Assistant | Network standby is off, so in standby it is not on the network. | Turn network standby on, or use the device trigger with infrared or HDMI-CEC. |
| Everything is unavailable for a moment, then back | The receiver stopped answering; Denon AVR Plus opens a new connection after 10 seconds. | Nothing; if it happens often, check the network to the receiver. |
| A setting jumps back right after you change it, or an error says the receiver kept it | The receiver takes it only for some signals, sound modes or settings, and none in standby; the error names the condition. | Meet the condition and try again (for example Dynamic Compression with Dolby sound); the [reference](REFERENCE.md#notes-and-limitations) lists them. |
| A sound mode you expect is missing | The receiver offers only the modes that fit the current signal. | Play the signal it is for; the list follows. |
| An entity you need is not there | It starts hidden. | Device page → *+N disabled entities*, or **Configure → Entities**. |
| The receiver's player does not show what the linked Apple TV plays | The zone plays another input, the Apple TV is idle or unavailable, or it reports no title. | Check the zone's input and the `linked_player` attribute of its media player; the Apple TV's own media player must show the title. |
| The receiver switches inputs by itself | **Main zone switches to this input when the player starts** is on for a device that plays in the background. | Switch it off for that input under **Configure → Playback**. |
| Repair *"Music Assistant is not linked to …"* or *"Link Music Assistant to …"* | Music Assistant is set up, but the network input has no linked player. | Submit the repair where it found the player, or link it under **Configure → Playback**; the repair names the entities for Music Assistant's player controls ([section 9](#9-with-music-assistant)). |
| Repair *"Linked media player not found"* | The linked player was removed or its integration is gone. | Fix it to unlink, or pick another player under **Configure → Playback**. |
| New texts are missing or show raw keys after an update | The app keeps the old texts. | Reload the browser page or restart the companion app. |
| No 4K, HDR or Dolby Vision on the TV | The receiver's HDMI output resolution, the 4K signal format on the receiver or the TV, the TV's HDMI input, or the cable. | Press **Picture check** on the receiver: it compares what arrives with what leaves and names the cause where it can. |
| No sound | Many causes: the zone off or muted, HDMI audio to the TV, speakers B, the TV on its own speakers, no signal from the device, no network on a streaming source. | Press the zone's **Why no sound?** button: it names the cause and fixes power, mute, HDMI audio and (LG webOS) the TV's sound output. |

Still stuck? Open an issue on GitHub with your model, its firmware version
and the diagnostics file (**⋮ → Download diagnostics** on the integration
entry). Download it right after the problem shows: it holds the last 1500
lines sent to and received from the receiver, about a quarter hour.

## 12. Questions

**Can I use the Denon app, the official integration or another program at
the same time?** The app yes, the others not reliably: many receivers take
only one control connection (telnet, port 23), and where a second one
connects, two programs still disturb each other. Denon AVR Plus holds it; another
integration holding it shows up as a repair. The app's tuner screen holds it
too while it is open. See [Move over](#8-move-over-from-another-denon-integration).

**How does Music Assistant fit in?** Music Assistant plays to the receiver
over HEOS, AirPlay or DLNA; Denon AVR Plus controls the receiver. Link the
network input to Music Assistant's player of the receiver and the receiver's
card shows and controls what Music Assistant plays. [Section 9](#9-with-music-assistant)
says how.

**Music from Music Assistant sounds flat or pumps.** Music Assistant can
even out the loudness of tracks (volume normalization in its player
settings), and the receiver's Dynamic Volume does the same again. Use one of
the two: switch Dynamic Volume off while the network input plays (some
receivers keep it per input), or normalization off in Music Assistant.

**Why can Zone 2 not play my Blu-ray player?** Smaller receivers play no HDMI
input in Zone 2. After setup Zone 2's list leaves the HDMI inputs out when
the receiver reports no HDMI for Zone 2, and drops an input Zone 2 refuses.
Change the list under **Configure → Sources**.

**Why do announcements not work on my receiver?** Announcements play over
HEOS. Receivers without HEOS (the AVR-X2000 and older) have no way to play a
stream from Home Assistant.

**What is the Activity sensor for?** It says in one word what a zone plays
(film, TV, music, radio, game), for automations: dim the light when a film
starts, not when music plays. Link your players: their media type is the most
reliable source.

**Why did the integration set itself up again after a start?** From the
second start on it starts from what it learned last time and asks the
receiver in the background. When the receiver reports something new (a
firmware update, a speaker set up), it sets itself up once more. The
diagnostics show how the start went (`start_path`) and how long it took.

