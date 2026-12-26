[Pushraker](../README.md) › Compare printers

<a id="features-by-printer"></a>

# Compare printers

This page shows which of Pushraker's features work on which printer. Each
printer's name in the tables links to the printer's own page, which has
the installation steps and what to know about that printer.
[Notifications](notifications.md) describes each notification.

- [The same on every printer](#the-same-on-every-printer)
- [On the printer or standalone](#on-the-printer-or-standalone)
- [What differs by printer](#what-differs-by-printer)
  - [Where Pushraker runs](#where-pushraker-runs)
  - [Print job](#print-job)
  - [Filament](#filament)
  - [Faults and the printer](#faults-and-the-printer)
  - [Pictures and buttons](#pictures-and-buttons)
  - [Other features](#other-features)

## The same on every printer

These work on every printer, so they aren't in the tables:

- **Notifications:** Print started, paused, resumed, complete and
  cancelled, Progress, Status report, Bed cooled, Error and Maintenance
  due.
- **Model preview, time left and ETA.** Two kinds of prints have no model
  preview: a print from the SD card of a Marlin printer, and a print that a
  Bambu Lab H2D or P2S keeps in its
  [internal storage](printers/bambu-lab.md#other-bambu-lab-printers).
- **Your own notifications:** every text can be edited, and you can write
  [custom notifications](custom-notifications.md).
- **[Incoming webhooks](incoming.md#incoming-webhooks),** with which
  another program sends a notification through Pushraker.
- **Every [destination](destinations.md),** and up to four
  [custom buttons](buttons-links.md#custom-buttons).
- **[Mute this print](quiet.md#mute-this-print),
  [Do not disturb](quiet.md#do-not-disturb)** and
  [repeating a notification](notifications.md#repeat-until-dealt-with)
  until you deal with it.
- **[Maintenance reminders](printer-settings.md#maintenance-reminders).** On printers
  without Klipper, prints made while Pushraker isn't running aren't
  counted.
- **[Notification history](troubleshooting.md#notification-history)** and
  [backups](backup.md).
- **[Obico](plugins.md#obico)** (experimental), a program that looks for
  failing prints, for a printer that is set up on your own Obico server.

## On the printer or standalone

Pushraker can run on a Klipper printer itself, or standalone, which means
on another computer that watches your printers over your network.

| | On the printer | Standalone |
|---|---|---|
| Printers it works with | Klipper printers | All |
| Several printers in one install | ➖ | ✅ |
| Nothing to install on the printer | ➖ | ✅ |
| Works without another computer | ✅ | ➖ |
| Connection lost / restored | ➖ | ✅ |
| [Remote access with Tailscale](tailscale.md), set up in Pushraker | ➖ | ✅ |

## What differs by printer

✅ means that the feature works, and ➖ that it doesn't. 🔌 means that it
works with extra hardware or software, which the note names. A small number
refers to a note under the same table.

"Elegoo Centauri" is the Centauri Carbon, Centauri, Centauri Carbon 2 and
Centauri 2. "Flashforge" is the AD5X, Adventurer 5M and Creator 5 on the
Zmod or Kiln OS firmware. "Marlin" is every printer that runs Marlin and is
connected to OctoPrint.

### Where Pushraker runs

Every printer works standalone. Klipper printers can also have Pushraker
installed on the printer itself. The table under
[On the printer or standalone](#on-the-printer-or-standalone) compares the
two.

| | [Anycubic Kobra](printers/anycubic-kobra.md) | [Bambu Lab](printers/bambu-lab.md) | [Creality Hi](printers/creality-hi.md) | [Elegoo Centauri](printers/elegoo-centauri.md) | [Elegoo Neptune 4](printers/elegoo-neptune-4.md) | [Flashforge](printers/flashforge.md) | [FLSUN T1](printers/flsun-t1.md) | [Marlin](printers/marlin.md) | [Prusa](printers/prusa.md) | [Qidi Q2](printers/qidi-q2.md) | [Snapmaker U1](printers/snapmaker-u1.md) | [Other Klipper printers](printers/other-klipper.md) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| On the printer itself | ➖ | ➖ | ✅ | ➖ | ✅ | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ |
| Tested on a real printer | ➖ | ✅ ¹ | ✅ | ➖ | ✅ ² | ✅ ³ | ✅ | ➖ | ➖ | ✅ ⁴ | ✅ | varies |

¹ The A1 mini, P1S, H2D, X2D and P2S. The A2L, X1, X1 Carbon and X1E haven't been tested yet. The A1, P1P, H2D Pro, H2S and H2C use the same harness as a tested model.  
² The Neptune 4 Pro with OpenNept4une, a community firmware. The Plus and Max haven't been tested yet.  
³ The AD5X and Creator 5, on the Zmod or Kiln OS firmware.  
⁴ With mainline Klipper and Happy Hare. A Q2 on Qidi's own firmware hasn't been tested yet.

### Print job

| | [Anycubic Kobra](printers/anycubic-kobra.md) | [Bambu Lab](printers/bambu-lab.md) | [Creality Hi](printers/creality-hi.md) | [Elegoo Centauri](printers/elegoo-centauri.md) | [Elegoo Neptune 4](printers/elegoo-neptune-4.md) | [Flashforge](printers/flashforge.md) | [FLSUN T1](printers/flsun-t1.md) | [Marlin](printers/marlin.md) | [Prusa](printers/prusa.md) | [Qidi Q2](printers/qidi-q2.md) | [Snapmaker U1](printers/snapmaker-u1.md) | [Other Klipper printers](printers/other-klipper.md) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| First layer started, Layer complete | ✅ | ✅ | ✅ | ✅ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ ² | ➖ | ✅ ¹ | ✅ ¹ | ✅ ¹ |
| Upcoming pause, and when planned pauses come | ➖ | ✅ ³ | ✅ | ➖ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ ² | ✅ ⁴ | ✅ ¹ | ✅ ¹ | ✅ ¹ |
| Pre-print calibrations finished | ➖ | ➖ ⁵ | ✅ | ➖ | ✅ | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ |
| Manual calibrations | ➖ | ✅ ⁶ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ | ➖ |
| Notifications from G-code and macros | ➖ | ➖ | ✅ | ➖ | ✅ | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ |

¹ Needs layer information in the file. Turn it on in your slicer.  
² Not for a print from the printer's own SD card.  
³ Not for a print that an H2D or P2S keeps in its [internal storage](printers/bambu-lab.md#other-bambu-lab-printers).  
⁴ Only **Upcoming pause**, 5 minutes before the pause. Needs firmware 6.1.3 or newer.  
⁵ **Print started** lists the calibrations that the print begins with.  
⁶ Bed levelling, vibration compensation and motor noise, started from the printer's menu.

### Filament

AFC, Happy Hare and multiACE are programs that run multi-material units
(MMUs) on Klipper printers. The AMS is Bambu Lab's multi-spool unit, the
ACE is Anycubic's and the Canvas is Elegoo's.

| | [Anycubic Kobra](printers/anycubic-kobra.md) | [Bambu Lab](printers/bambu-lab.md) | [Creality Hi](printers/creality-hi.md) | [Elegoo Centauri](printers/elegoo-centauri.md) | [Elegoo Neptune 4](printers/elegoo-neptune-4.md) | [Flashforge](printers/flashforge.md) | [FLSUN T1](printers/flsun-t1.md) | [Marlin](printers/marlin.md) | [Prusa](printers/prusa.md) | [Qidi Q2](printers/qidi-q2.md) | [Snapmaker U1](printers/snapmaker-u1.md) | [Other Klipper printers](printers/other-klipper.md) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Not enough filament, Spool running low | ➖ | 🔌 ¹ | 🔌 ² | ➖ | 🔌 ² | 🔌 ² | 🔌 ² | ➖ | ➖ | 🔌 ² | 🔌 ³ | 🔌 ² |
| Filament loaded / unloaded | ➖ | ➖ | ➖ | ➖ | 🔌 ⁴ | 🔌 ⁵ | 🔌 ⁴ | ➖ | ➖ | 🔌 ⁶ | ✅ | 🔌 ⁴ |
| Filament change started / complete | ➖ | ➖ | ➖ | ➖ | 🔌 ⁶ | ➖ | 🔌 ⁶ | ➖ | ➖ | 🔌 ⁶ | ➖ | 🔌 ⁶ |
| Switched to backup spool | ➖ | 🔌 ⁷ | ➖ | ➖ | 🔌 ⁵ | 🔌 ⁵ | 🔌 ⁵ | ➖ | ➖ | ➖ | ✅ | 🔌 ⁵ |
| Spool in MMU ran out | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | 🔌 ⁸ | ➖ |
| AMS or ACE humidity high | 🔌 ⁹ | 🔌 ⁹ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ |
| Dryer | ➖ | 🔌 ¹⁰ | ➖ | ➖ | 🔌 ¹¹ | 🔌 ¹² | 🔌 ¹¹ | ➖ | ➖ | 🔌 ¹³ | ➖ | 🔌 ¹¹ |
| The multi-spool unit's slots in templates | 🔌 ¹⁴ | 🔌 ⁷ | ➖ | 🔌 ¹⁵ | 🔌 ⁴ | 🔌 ⁵ | 🔌 ⁴ | ➖ | ➖ | 🔌 ⁶ | 🔌 ¹⁶ | 🔌 ⁴ |

¹ Needs an AMS, and covers only Bambu Lab's own spools. **Not enough filament** also needs an AMS that reports accurate amounts. See [Bambu Lab AMS](notifications.md#bambu-lab-ams).  
² Needs [Spoolman](notifications.md#spoolman), a program that keeps track of filament spools. A printer with several toolheads, such as the Creator 5, also needs AFC or Happy Hare and its plugin.  
³ Needs [Spoolman](notifications.md#spoolman).  
⁴ Needs [AFC](plugins.md#afc) or [Happy Hare](plugins.md#happy-hare), and its plugin.  
⁵ Needs [AFC](plugins.md#afc) and its plugin.  
⁶ Needs [Happy Hare](plugins.md#happy-hare) and its plugin.  
⁷ Needs an AMS.  
⁸ Needs [multiACE](plugins.md#multiace) and its plugin.  
⁹ Needs a unit that measures humidity. The AMS Lite doesn't, and some ACE units don't.  
¹⁰ Only **Drying done**, for an AMS 2 Pro or AMS HT.  
¹¹ Needs a [Flashforge VDS](plugins.md#flashforge-vds) and its plugin, or Happy Hare as on the Qidi Q2.  
¹² Needs a [Flashforge VDS](plugins.md#flashforge-vds), a filament dryer, and its plugin.  
¹³ **Drying done** and **Dryer humidity high**, for a multi-material unit with a dryer that [Happy Hare](plugins.md#happy-hare) runs, with its plugin.  
¹⁴ Needs an ACE. The Kobra X's own filament changer is shown too.  
¹⁵ Needs a Canvas on a Centauri Carbon 2 or Centauri 2.  
¹⁶ Needs [multiACE](plugins.md#multiace) or [AFC](plugins.md#afc), and its plugin.

### Faults and the printer

| | [Anycubic Kobra](printers/anycubic-kobra.md) | [Bambu Lab](printers/bambu-lab.md) | [Creality Hi](printers/creality-hi.md) | [Elegoo Centauri](printers/elegoo-centauri.md) | [Elegoo Neptune 4](printers/elegoo-neptune-4.md) | [Flashforge](printers/flashforge.md) | [FLSUN T1](printers/flsun-t1.md) | [Marlin](printers/marlin.md) | [Prusa](printers/prusa.md) | [Qidi Q2](printers/qidi-q2.md) | [Snapmaker U1](printers/snapmaker-u1.md) | [Other Klipper printers](printers/other-klipper.md) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Warning | ➖ | ✅ | ➖ | ✅ | ➖ | ➖ | ➖ | ➖ | ✅ ¹ | ➖ | ✅ | ➖ |
| Error codes in plain words | ✅ ² | ✅ | ➖ | ✅ ³ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ | ➖ |
| Power loss recovery | ➖ | ➖ | ✅ ⁴ | ➖ | ➖ | ✅ ⁵ | ✅ | ➖ | ➖ ⁶ | ➖ | ✅ | ➖ |
| Chamber temperature | ➖ ⁷ | ➖ ⁷ | ➖ | ➖ ⁷ | 🔌 ⁸ | ✅ ⁹ | 🔌 ⁸ | ➖ | ➖ | ✅ | 🔌 ⁸ | 🔌 ⁸ |
| Driver running hot | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ ¹⁰ |
| Klipper shutdown, Printer on, Firmware restarted, Disk almost full | ➖ | ➖ | ✅ | ➖ | ✅ | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ |
| Software updates of the printer | ➖ | ➖ | ✅ ¹¹ | ➖ | ✅ ¹¹ | ✅ ¹¹ | ✅ ¹¹ | ➖ | ➖ | ✅ ¹¹ | ✅ ¹¹ | ✅ ¹¹ |

¹ The printer only says that it needs attention, not why.  
² Common codes only. For other codes, you get the printer's own words, which can be in Chinese.  
³ On the Centauri Carbon and Centauri, the reason why a print paused or failed.  
⁴ Experimental: not seen on a real power cut yet. It must be turned on on the printer's screen.  
⁵ On Zmod, only when Pushraker runs on the printer, not standalone.  
⁶ After a power cut, you get **Print paused**, **Warning** or **Error** instead.  
⁷ No notifications, but a [template](templates.md) can show the chamber temperature on the Kobra S1 Max, the Bambu Lab X1, H2, X2D and P2S, the Centauri Carbon and the Centauri Carbon 2.  
⁸ Needs a chamber heater.  
⁹ On the Creator 5.  
¹⁰ Needs stepper motor drivers that report their temperature (TMC2240 or TMC5160).  
¹¹ Needs an `[update_manager]` section in the printer's `moonraker.conf`.

### Pictures and buttons

The buttons are explained in
[Notification buttons/links](buttons-links.md).

| | [Anycubic Kobra](printers/anycubic-kobra.md) | [Bambu Lab](printers/bambu-lab.md) | [Creality Hi](printers/creality-hi.md) | [Elegoo Centauri](printers/elegoo-centauri.md) | [Elegoo Neptune 4](printers/elegoo-neptune-4.md) | [Flashforge](printers/flashforge.md) | [FLSUN T1](printers/flsun-t1.md) | [Marlin](printers/marlin.md) | [Prusa](printers/prusa.md) | [Qidi Q2](printers/qidi-q2.md) | [Snapmaker U1](printers/snapmaker-u1.md) | [Other Klipper printers](printers/other-klipper.md) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Camera picture | 🔌 ¹ | ✅ ² | ✅ | ✅ | ✅ ³ | ✅ ³ | ✅ ³ | ✅ ⁴ | ➖ | ✅ ³ | ✅ | ✅ ³ |
| Picture before the printer parks | ➖ | ✅ ⁵ | ✅ ⁶ | ➖ | ✅ ⁶ | ✅ ⁶ | ✅ ⁶ | ➖ | ➖ | ✅ ⁶ | ✅ ⁶ | ✅ ⁶ |
| Turn on light for pictures | ✅ ⁷ ⁸ | ✅ ⁷ | ✅ ⁷ | ✅ ⁷ ⁹ | ✅ ⁷ ¹⁰ | ✅ ⁷ | ✅ ⁷ | ➖ | ➖ | ✅ ⁷ | ✅ | ➖ |
| **Live Camera** button | ➖ ¹¹ | ✅ ² ¹² | ✅ | ✅ ¹² | ✅ ³ | ✅ ³ | ✅ ³ | ✅ ⁴ | ➖ ¹¹ | ✅ ³ | ✅ | ✅ ³ |
| **Web UI** button | ➖ | ✅ ¹³ | ✅ | ✅ ¹⁴ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **MFG error page** button | ✅ | ✅ | ✅ | ✅ | ➖ | ✅ ¹⁵ | ✅ | ➖ | ➖ | ✅ | ✅ | ➖ |
| **Spoolman** button | ➖ | ➖ | 🔌 ¹⁶ | ➖ | 🔌 ¹⁶ | 🔌 ¹⁶ | 🔌 ¹⁶ | ➖ | ➖ | 🔌 ¹⁶ | 🔌 ¹⁶ | 🔌 ¹⁶ |
| **MMU** button | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | 🔌 ¹⁷ | ➖ |

¹ On the Kobra 4 and Kobra X only, with the [FFmpeg plugin](plugins.md#ffmpeg).  
² The X1, H2, X2D and P2S need the [FFmpeg plugin](plugins.md#ffmpeg), and **LAN Mode Liveview** turned on on the printer.  
³ Needs a camera that is set up in Moonraker, or a camera server on the printer.  
⁴ The webcam that is set up in OctoPrint.  
⁵ Needs [one line in the slicer's end G-code](printers/bambu-lab.md#picture-before-the-park).  
⁶ Needs the [print-end macros](print-end-macros.md). They come with the U1's extended firmware and Bespok3d, and with the Zmod and Kiln OS plugins. On other printers, you add them with a button.  
⁷ Experimental: not tested on this kind of printer yet. See [Turn on light for pictures](printer-settings.md#turn-on-light-for-pictures).  
⁸ Not on the Kobra 3 V2 and Kobra 3 Max. Only of use on the Kobra 4 and Kobra X, whose camera Pushraker can read.  
⁹ Only if the printer reports a light.  
¹⁰ Needs OpenNept4une.  
¹¹ The button can open an address of your own.  
¹² The button opens Pushraker's [camera bridge](printers/bambu-lab.md#camera-bridge), a page that shows the camera live.  
¹³ The button is named **Handy app** and opens Bambu Lab's phone app.  
¹⁴ On the Centauri Carbon and Centauri.  
¹⁵ Not on the Adventurer 5M.  
¹⁶ Needs Spoolman, set up in the printer's Moonraker.  
¹⁷ Needs [multiACE](plugins.md#multiace) and its plugin.

### Other features

| | [Anycubic Kobra](printers/anycubic-kobra.md) | [Bambu Lab](printers/bambu-lab.md) | [Creality Hi](printers/creality-hi.md) | [Elegoo Centauri](printers/elegoo-centauri.md) | [Elegoo Neptune 4](printers/elegoo-neptune-4.md) | [Flashforge](printers/flashforge.md) | [FLSUN T1](printers/flsun-t1.md) | [Marlin](printers/marlin.md) | [Prusa](printers/prusa.md) | [Qidi Q2](printers/qidi-q2.md) | [Snapmaker U1](printers/snapmaker-u1.md) | [Other Klipper printers](printers/other-klipper.md) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ETA that learns from your prints | ➖ | ➖ | ✅ | ➖ | ✅ | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ |
| Print cost | ✅ ¹ ² | ✅ ¹ ³ | ✅ | ✅ ¹ ² ⁴ | ✅ | ✅ | ✅ | ✅ ¹ ⁵ | ➖ | ✅ | ✅ | ✅ |
| **Maintenance guide** button | ✅ | ✅ | ✅ | ➖ | ✅ | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ | ➖ |
| Mute error codes | ✅ | ✅ | ➖ | ✅ ⁴ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ | ➖ |
| Settings on the printer's touchscreen | ➖ | ➖ | 🔌 ⁶ | ➖ | 🔌 ⁶ | 🔌 ⁶ | 🔌 ⁶ | ➖ | ➖ | 🔌 ⁶ | 🔌 ⁶ | 🔌 ⁶ |

¹ Only for completed prints, by the weight that the slicer planned.  
² Needs a price under **Any other**, because the printer doesn't give Pushraker the file's material.  
³ Not for a print that an H2D or P2S keeps in its [internal storage](printers/bambu-lab.md#other-bambu-lab-printers).  
⁴ On the Centauri Carbon 2 and Centauri 2.  
⁵ Not for a print from the printer's own SD card.  
⁶ Needs [HelixScreen](plugins.md#helixscreen), a touchscreen app for Klipper printers, and its plugin.
