# Upgrading

What you have to do when you update Denon AVR Plus. Versions that need
nothing from you are not listed. What changed in each version is in the
[release notes](../release-notes/).

## From 2.1.x to 2.2

- **Music Assistant with more than one zone** (optional): the receiver now
  has a **Music plays in** select with a **Music** switch, **Music volume**
  and **Music muted** that follow it. If Music Assistant's player controls
  use a zone's Network Music switch and media player, you can change them to
  these four ([guide, section 9](USER_GUIDE.md#9-with-music-assistant)); the
  old setup keeps working. They are shown once a player is linked to the
  network input.
- **Volume levels in automations**: the top of the main zone's volume
  scale now follows the receiver's Volume Limit setting, not the `MVMAX`
  it reports, which wanders while the limit is off. With the limit off the
  top is the receiver's full scale (+18 dB on most models), so a level such
  as `volume_set 0.5` can be louder than before on a receiver whose `MVMAX`
  was lower. Check automations that set a level, or set the receiver's
  Volume Limit; the official integration's scale (Volume options) is not
  affected. Zone 2 follows its own Volume Limit where the receiver has one.
- **One longer start**: the first start after the update asks the receiver
  every setup question once more (one new question: zone 2's volume limit).

## From 2.1.2 to 2.1.3

- **Tuner preset select** (disabled unless you enabled it): on receivers
  that name their presets (DAB receivers such as the Marantz Cinema 60) its
  options are now `01 MNM` instead of `01`. An automation that selects `01`
  there has to use the new option, or play `tuner_preset/01` on the media
  player, which does not change with the station stored on the preset.

## From 1.7.x to 1.8

- **Going back**: go back to 1.7, not to 1.6. The entry is migrated to
  version 1.5, which takes the integration's own markers out of the options
  (they have been in a store of their own since 1.7). 1.6 still loads such
  an entry, but without them it would set the channel level defaults and
  Zone 2's inputs once more.
- **Quick select buttons** of presets the receiver names "Quick Select 1"
  (its default) are named "Quick Select 1" instead of "Quick Select Quick
  Select 1", and "Save Quick Select 1". Their entity IDs stay; new
  installations get the shorter ones.

## From 1.6.x to 1.7

- **Debug logging per module**: the receiver client and the media player
  are split into several modules, each logging under its own name (for
  example `custom_components.denonavr_plus.avr.media` for now playing,
  `custom_components.denonavr_plus.avr.tuner` for the tuner,
  `custom_components.denonavr_plus.media_browser` for the media
  browser). A `logger:` entry for `custom_components.denonavr_plus.avr.device` or
  `custom_components.denonavr_plus.media_player` alone no longer shows
  those messages; log `custom_components.denonavr_plus` to see all.

## From 1.5.x to 1.6

- **Options as menus**: **Playback** and **Activities** open a short menu
  now, and each change is saved when you submit its last step; there is no
  *Save* step at the end any more. The options menu shows only what can be
  done at the moment (for example no *Sources* before the integration is
  set up, no receiver test while the receiver is not connected).
- **Zone 2 inputs**: the question *"Which inputs can Zone 2 play?"* is no
  longer a repair. If it was still open, Zone 2's list is set as the repair
  would have proposed (without the HDMI inputs when the receiver reports no
  HDMI for Zone 2); change it under **Configure → Sources**.
- **Help support your model**: after the receiver test of a model not known
  yet, the pointer to the prefilled GitHub issue is a notification instead
  of a repair.
- **Quick select buttons**: one button per quick select appears on the
  receiver's device (Zone 2's start disabled).
- **Distances** of a speaker removed on the receiver are now hidden like its
  channel level.

## From 1.4.x to 1.5

- **Grayed setup items**: an HDMI or video setup item the receiver grays out
  (ARC while HDMI Control is off, for example) is no longer *unavailable*: it
  shows its value, and a change is refused with the reason. Automations that
  waited for *unavailable* should check the attribute `settable` instead.
- **Newer receivers** (AVC‑X3800H/X3900H): a new **Inputs** device with the
  4K/8K format and HDCP per input, a **Speaker layout** select with its
  **Apply** button, and sensors for the speaker connections and the
  subwoofer mode and layout. They start disabled; turn them on with the
  Video and Speakers groups (Configure → Entities).
- The device page shows the DTS decoder's version next to the firmware and
  the network module as hardware.
- **New installations start with fewer entities shown**: the channel levels
  (with the rest of the speaker setup), the Remote (its on/off repeats the
  media player's power) and the Network Music switches (shown once a player
  is linked to the network input). Installations you have keep their
  entities as they are; to show them on a new one, use the Speakers and
  Receiver groups (Configure → Entities) or the device page.
- **Zone 2 inputs**: an input Zone 2 did not switch to leaves its list in the
  options only when the zone was on and the input did not come within ten
  seconds after all. Inputs taken out earlier stay out; put them back under
  Configure → Sources if Zone 2 can play them.

## From 1.3.x to 1.4

- **Speech clarity**: a new switch on receivers with a Dialogue Enhancer,
  Center Level Adjust or Dynamic Volume. It starts enabled and changes
  nothing until you switch it on; disable it on the device page if you do
  not want it.
- **Activities** are new in the options (**Configure → Activities**). A zone
  gets its *Activity* select only once it has an activity, so nothing
  changes until you add one.
- Voice: sentences for the built-in Assist agent are yours to add (user
  guide, section 10); an LLM agent finds the new tools by itself.

## From 1.2.x to 1.3

- **New entities per zone**: an *Activity* sensor (what the zone plays) and
  a *Why no sound?* button. Both start enabled; disable them on the device
  page if you do not want them.
- **Faster start**: from the second start on, the entities come from the
  last state the integration knew and the receiver is asked in the
  background. The first start after this update still asks everything once.
  If the receiver reports other capabilities than last time, the
  integration sets itself up once more by itself.
- Linked players have a new switch, **Switch the player on and off with the
  input**, off for existing links.

## From 1.2.x

- **Inputs the receiver does not name** read as words: *Network*, *Tuner*,
  and on receivers before 2016 *Internet Radio*, *Media Server*, *iPod/USB*
  and so on, where the source list said NET, NETWORK, TUNER, IRADIO,
  SERVER or USB/IPOD. Choosing a source by the old name still works; a
  condition or template that compares `source` with the old name needs the
  new one.
- **Channel trims follow the speakers**: a trim whose speaker was removed on
  the receiver since setup is now disabled (the AVR-X2000, for example, kept
  center and surround trims after they were set to None). Trims you enabled
  yourself for a speaker the receiver does not have are disabled once with
  this update; enable them again if you want them.

## From 1.1.x

- **Sound mode names in capitals** (AVR-X2000 and other receivers before
  2016) show as words when they are words only: *Pure Direct* where it said
  *PURE DIRECT*, *Multichannel stereo* where it said *MULTI CH STEREO*. Choosing by the
  receiver's name still works; a condition or template that compares
  `sound_mode` with the capitals needs the new name. **Readable names** off
  under Configure → Sound modes keeps the capitals.
- **New setups** start with the firmware binary sensor and the tuner preset
  and frequency disabled. An existing setup keeps its entities as they are.
- **Zone 2 and the network input**: on a receiver that lists the network
  input as *NETWORK*, Zone 2 used to take it out of its list after a refused
  switch. If it is missing there, put it back under Configure → Sources.

## From 1.0.x

Sound modes show readable names: the media player's `sound_mode` and
`sound_mode_list` and the sound mode select say *Dolby Surround* where they
said *Dolby Audio - DD + DSur*, *Multichannel stereo* (in your language)
where they said *Multi Ch Stereo*. Two modes that would get the same short
name keep the receiver's names. The sound mode select now also shows the
names set under Configure → Sound modes.

- Choosing a mode by the receiver's name still works, with
  `media_player.select_sound_mode` and with `select.select_option` on the
  sound mode select.
- A condition or template that compares `sound_mode` or the select's state
  with the receiver's name compares with the short name now.
- A scene that holds the sound mode select's state stored the receiver's
  name, which the select no longer lists: Home Assistant skips it when the
  scene runs. Save the scene again, or keep the sound mode in the media
  player's state.

To keep the receiver's names everywhere, switch **Readable names** off under
Configure → Sound modes.

## From 0.9.4

The tuner preset and frequency are now *unknown* instead of *unavailable*
while no zone plays the tuner; choosing a preset or a frequency switches the
main zone to the tuner. A condition or card that waited for them to be
`unavailable` checks for `unknown` now. If you imported the example
dashboard, take its tuner section again.

A setting the receiver keeps at its old value now reports an error with the
reason (for example Dynamic Compression without a Dolby or DTS signal, or any
setting while the receiver is in standby); before, the old value came back
silently. An automation or script stops at such an error. Where a setting is
meant to be tried whatever the signal, add `continue_on_error: true` to that
action.

If Zone 2's input list was never chosen in the options, it is chosen once
for you (since 1.6 without asking): every input, or every input but the HDMI
ones when the receiver reports no HDMI for Zone 2. Change it under
**Configure → Sources**.

## From 0.9.3

Marantz receivers from 2015 on: the select *Restorer* is no longer created.
These receivers list M-DAX under the name Restorer, and Marantz's command
list has no restorer command; M-DAX is the select *M-DAX*. The old select
shows as no longer provided: delete it under Settings → Entities, and point
automations that used it to the M-DAX select (options `off`, `low`,
`medium`, `high`).

## From 0.5.x

If you imported the blueprint "TV on, receiver on", import it again (same
address, overwrite): the new version leaves the receiver alone when the TV
drops off the network.

## From 0.3.1

Zone 2 and zone 3 are devices of their own, for example `AVR-X2600H Zone 2`.
Their entity ids stay the same. Give the zone device its room under Settings →
Devices. An automation with the device trigger "turned on while unreachable"
on the receiver now fires for the main zone only; for zone 2, pick the trigger
on the zone device.

## From 0.2.0

Selects with a fixed set of options (dimmer, Dynamic Volume, MultEQ, speaker
size, video setup and the like) now show their options in your language. Their
state is a key, the English name in lower case with `_` for spaces and signs:
`Medium Small` becomes `medium_small`, `-20 dB` becomes `minus_20_db`. If an
automation or script sets or compares such an option, use the key, for example
`option: dark` instead of `option: Dark`. Developer tools → States shows the
keys under `options`. Selects whose options come from the receiver (sound modes,
sources, quick select, crossover) are unchanged.

## From 0.1.0

The read-only volume sensor (`sensor.<receiver>_volume`) is replaced by a
settable volume per zone in dB (`number.<receiver>_volume`,
`number.<receiver>_zone_2_volume`). The old sensor is removed at the first
start. If an automation, script or dashboard used it, point it to the
number; the value is the same.

## Coming from another Denon integration

Denon AVR Plus (`denonavr_plus`) takes a receiver over from the official
Denon AVR Network Receivers integration (`denonavr`) and from Denon AVR
(`denon_avr`):

- **When you add the receiver** and it is already set up in one of them
  (found by its address, MAC or serial number), Denon AVR Plus asks whether
  to take it over.
- **Later**, while the other integration still runs the receiver, a repair
  offers the same.

Taking over does this:

1. The other entry is **disabled**, not removed: many receivers accept only
   one telnet session, so two integrations connected at the same time
   disturb each other.
2. Its entities **move to Denon AVR Plus** and keep their entity IDs, names,
   areas and history, so automations and dashboards keep working. From the
   official integration these are the media players of the zones; from
   Denon AVR, which used the same unique IDs, every entity that Denon AVR
   Plus still has. The rest stays with the disabled entry.
3. From the official integration, the option **"Volume scale of the
   official integration"** is switched on, so `volume_set` levels sound the
   same.
4. Automations and scripts that use something of the official integration
   that works differently here are **listed in a repair**, each place with
   what replaces it. Nothing in them is changed.

**Undo** it in the options of Denon AVR Plus ("Undo the move"): the
entities go back with their entity IDs, the other entry is enabled again,
and Denon AVR Plus is disabled. Enable or delete it afterwards.

What looks different afterwards:

- **Many entities start disabled.** Only the everyday controls are enabled
  (see [Enabled and disabled entities](REFERENCE.md#enabled-and-disabled-entities)). Speaker, video and
  picture setup, the graphic EQ, volume limits and the fast-changing signal
  sensors are there but off. An entity taken over keeps its state (an
  enabled one stays enabled).
- **Entity IDs of new entities are English** in every language, for example
  `number.avr_x3600h_speakers_center_trim` also on a German installation.
  Entities taken over keep the IDs they had.
- **Raw commands** go through `denonavr_plus.send_command` instead of
  `denonavr.get_command`. The field is `command` in both; the old action
  sent it over the web interface, the new one over telnet, so the command
  takes effect at once and, asked for a response, returns the receiver's
  replies.
