# Switching from the official integration

This page is for you if your receiver runs in Home Assistant's own
**Denon AVR Network Receivers** integration (`denonavr`), maybe together with
**Denon HEOS** (`heos`), and you wonder what changes when you switch. The
switch is a move: your entity IDs, rooms and history come along, and one
click takes everything back.

The step-by-step part with every detail is in the
[user guide, section 8](USER_GUIDE.md#8-move-over-from-another-denon-integration).

## What you get

What people usually do with `denonavr.get_command`, a second integration or
a universal media player, and what takes its place here:

| You want to | With the official integrations | With Denon AVR Plus |
|---|---|---|
| Play music in zone 2 from Music Assistant | Zones in `denonavr`, playback in `heos`, which plays where the zone is on the network input; a script or universal media player in between | Each zone is a device with its own power, volume and input, and a **Network Music** switch that turns the zone on and selects the network input. For Music Assistant the receiver has a **Music plays in** select (main zone, zone 2 or all) with a **Music** switch, **Music volume** and **Music muted** that follow it ([guide, section 9](USER_GUIDE.md#9-with-music-assistant)) |
| See what plays next to input and sound mode | Two media players (`denonavr` and `heos`), or a universal media player | One media player per zone with now playing, cover, position, repeat, shuffle and the HEOS queue |
| Set the subwoofer or a channel level | `get_command` with `PSSWL` or `CV…` | Numbers *Subwoofer Level* (and 2–4) and one level per configured speaker |
| Switch the speaker preset | `get_command` with `SPPR` | Select *Speaker Preset* (on receivers that report it) |
| Switch the HDMI monitor output | `get_command` with `VSMONI` | Select *HDMI Video Output* |
| Audyssey by time or source | `denonavr.set_dynamic_eq`, the rest by `get_command` | Switch *Dynamic EQ*, selects *MultEQ*, *Dynamic Volume*, *Reference Level Offset*, and more |
| Bass, treble, dialog, LFE, audio delay | `get_command` | Numbers with the receiver's own ranges |
| Read the mute state reliably | The media player's attribute | Updated the moment the receiver reports it, also from the remote |
| Quick select 1–4 | `get_command` with `MSQUICK` | A button per quick select, named as on the receiver |
| Sound mode by the incoming signal | An automation on `sound_mode_raw` | **Configure → Sound by signal**, or the *Sound Mode* sensor in an automation |

Setup settings (audio, video, speakers, graphic EQ) sit on sub-devices and
start disabled: enable the ones you want on the device page. Only what your
receiver has shows up. The full list is in the [reference](REFERENCE.md).

## What stays the same

- **Entity IDs** of the media players, with their names, rooms and history.
  Automations, scripts and dashboards that use them keep working.
- **Rooms and names:** the receiver's device takes the room and the name of
  the old device, the one you gave it or else the receiver's own name from
  the HEOS app; a zone's device takes the room too, unless it has a room of
  its own.
- **Zones** you had off in the official integration stay off.
- **Volume levels:** `volume_set` keeps the official integration's scale,
  so 0.4 sounds as loud as before.

## What changes

After the move, a repair lists every place in your automations and scripts
that works differently, with what replaces it. The usual ones:

| Before | After |
|---|---|
| `denonavr.get_command` | An entity from the table above; for the rest `denonavr_plus.send_command` |
| `denonavr.set_dynamic_eq` | `switch.turn_on` / `switch.turn_off` on *Dynamic EQ* |
| `denonavr.update_audyssey` | Nothing: the values update themselves |
| Attribute `sound_mode_raw` | The *Sound Mode* sensor |
| Attribute `dynamic_eq` | The *Dynamic EQ* switch |
| Sound modes `MOVIE`, `MUSIC`, `GAME` | The *Sound Mode Group* select; the media player lists the receiver's own modes |

The network input is called *Network* here, *HEOS Music* in the official
integration. An automation that selects or compares it by name needs the
new name; the repair does not list that.

`denonavr_plus.send_command` takes the telnet command itself, not a URL:
where you had `/goform/formiPhoneAppDirect.xml?PSSWL 50`, write `PSSWL 50`.
Asked for a response in a script, it returns the receiver's answer
([reference](REFERENCE.md#send-command-denonavr_plussend_command)).

## The HEOS integration

**Denon HEOS** is one entry for every HEOS device in the home, with a player
for the receiver among them. When you add the receiver, Denon AVR Plus
offers to take that player over too:

- **The receiver is the only device in Denon HEOS:** Denon HEOS is disabled
  and the receiver's player moves here with its entity ID, room and history,
  unless the official integration's media player takes the main zone (then
  its ID stays and the HEOS one is replaced).
- **Denon HEOS has other devices** (Denon Home speakers and the like): it
  stays on for them, and only the receiver's player is disabled. Its ID is
  replaced by the main zone's player, and the repair lists where you use it.
- Groups with other HEOS speakers stay with Denon HEOS. To keep grouping the
  receiver there, enable its HEOS player again; both may run side by side.

[What each one covers](../README.md#and-the-heos-integration) ·
[details in the user guide](USER_GUIDE.md#from-denon-heos)

## Switch

1. Install Denon AVR Plus: Settings → **Marketplace**, search for
   **Denon AVR Plus**, **Install**, restart if asked.
2. Add the receiver (it usually shows up under Settings → Devices &
   services → **Discovered**). It finds the official integration's entry
   and asks; with Denon HEOS as well, it names both. Choose **Take over**
   (or **Take over both**).
3. The official entry is disabled, not deleted, and the entities move.
   Look at the repair that lists what to change in your automations.

Not sure yet? **Set up separately** first: a repair offers the move later.
The two should not run side by side for long, as the receiver takes one
control connection.

## Going back

**Configure → Undo the move**: the entities return to the official
integration with their entity IDs, its entry is enabled again, and
Denon AVR Plus is disabled.

## Questions

Ask in the [discussions](https://github.com/johnnyh1975/ha_denonavr_plus/discussions)
or open an [issue](https://github.com/johnnyh1975/ha_denonavr_plus/issues).
A receiver model that is not on the tested list? The
[receiver test](../CONTRIBUTING.md#test-the-receiver) shows in a few minutes
what works, and puts every setting back.
