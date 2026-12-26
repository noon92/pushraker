[Pushraker](../README.md) › Features by printer

# Features by printer

This page shows which of Pushraker's features work on which printer.
The rows of the table are notifications and other features;
[Notifications](notifications.md) describes each notification. The
columns are the printers Pushraker has a harness for (a harness is the
part of Pushraker that knows one printer model), and "Other Klipper"
for every other printer that runs Klipper and Moonraker. The Marlin
column covers every printer that runs Marlin, and the Prusa column every
Prusa model that Pushraker has a harness for; support for these printers is
experimental.

In the table, ✅ means the feature works on that printer, and ➖ means it
doesn't. A small number after ✅ or ➖ refers to a note under the table,
which gives a condition or an explanation. The Bambu Lab column covers
every Bambu Lab model that Pushraker has a harness for;
[Other Bambu Lab printers](printers/bambu-lab.md#other-bambu-lab-printers)
says what differs by model.

Each printer also has a page of its own, with how to install Pushraker
and what to know about that printer:
[Snapmaker U1](printers/snapmaker-u1.md),
[Creality Hi](printers/creality-hi.md),
[Qidi Q2](printers/qidi-q2.md),
[Flashforge AD5X, Adventurer 5M and Creator 5](printers/flashforge.md)
(on the Zmod or Kiln OS firmware),
[FLSUN T1 and T1 Pro](printers/flsun-t1.md),
[Elegoo Neptune 4](printers/elegoo-neptune-4.md),
[Elegoo Centauri](printers/elegoo-centauri.md) (experimental),
[Anycubic Kobra](printers/anycubic-kobra.md) (experimental; not in the
table yet), [Bambu Lab printers](printers/bambu-lab.md),
[Prusa](printers/prusa.md) (experimental),
[printers that run Marlin](printers/marlin.md) (experimental) and
[other Klipper printers](printers/other-klipper.md).

| | Snapmaker U1 | Creality Hi | Qidi Q2 | Flashforge (Zmod, Kiln OS) | FLSUN T1 | Elegoo Neptune 4 | Other Klipper | Bambu Lab | Elegoo Centauri | Marlin | Prusa |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Where Pushraker runs** | | | | | | | | | | | |
| On the printer | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ | ➖ | ➖ | ➖ |
| Standalone | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Print job** | | | | | | | | | | | |
| Started, paused, resumed, complete, cancelled | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Progress, status report | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| First layer, layer complete, upcoming pause | ✅ | ✅ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ | ✅ ²⁷ | ✅ ³¹ | ➖ ⁴⁰ |
| Pre-print calibrations finished | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ² | ➖ | ➖ | ➖ |
| Bed cooled | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Manual calibrations | ✅ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ ²¹ | ➖ | ➖ | ➖ |
| Incoming webhooks | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| From G-code and macros | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ³ | ➖ | ➖ | ➖ |
| **Filament** | | | | | | | | | | | |
| Not enough filament, spool running low | ✅ ²⁵ | ✅ ²⁴ | ✅ ²⁴ | ✅ ²⁴ | ✅ ²⁴ | ✅ ²⁴ | ✅ ²⁴ | ✅ ²⁶ | ➖ | ➖ | ➖ |
| Filament loaded / unloaded | ✅ | ➖ | ✅ ⁷ | ✅ ⁴ | ➖ | ✅ ⁸ | ✅ ⁸ | ➖ | ➖ | ➖ | ➖ |
| Switched to backup spool | ✅ | ➖ | ➖ | ✅ ⁴ | ➖ | ✅ ⁴ | ✅ ⁴ | ✅ ⁵ | ➖ | ➖ | ➖ |
| Spool in MMU ran out | ✅ ⁶ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ |
| MMU slots in templates | ✅ ⁶ | ➖ | ✅ ⁷ | ✅ ⁴ | ➖ | ✅ ⁸ | ✅ ⁸ | ✅ ⁵ | ✅ ²⁸ | ➖ | ➖ |
| AMS humidity high | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ ³⁵ | ➖ | ➖ | ➖ |
| **Hardware** | | | | | | | | | | | |
| Chamber temperature | ✅ ⁹ | ➖ | ✅ | ✅ ¹⁰ | ➖ | ✅ ⁹ | ✅ ⁹ | ➖ ²² | ➖ ²⁹ | ➖ | ➖ |
| Dryer | ➖ | ➖ | ✅ ⁷ | ✅ ¹¹ | ➖ | ✅ ¹² | ✅ ¹² | ✅ ³⁸ | ➖ | ➖ | ➖ |
| Driver running hot | ✅ | ➖ | ✅ | ➖ | ✅ | ✅ ¹³ | ✅ ¹³ | ➖ | ➖ | ➖ | ➖ |
| **Faults** | | | | | | | | | | | |
| Error, Klipper shutdown | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ ³² | ✅ ³² | ✅ ³² | ✅ ³² ⁴¹ |
| Disk almost full ³⁹ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ | ➖ | ➖ | ➖ |
| Error codes and warnings | ✅ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ | ✅ ³⁰ | ➖ | ➖ ⁴¹ |
| Power loss recovery | ✅ | ✅ ⁴⁴ | ➖ | ✅ ¹⁴ | ✅ | ➖ | ➖ | ➖ ² | ➖ | ➖ | ➖ ⁴² |
| Connection lost / restored | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ | ✅ ³³ |
| **Printer** | | | | | | | | | | | |
| Printer on, Firmware restarted | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ² | ➖ | ➖ | ➖ |
| Maintenance due | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Software updates | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ➖ | ➖ | ➖ | ➖ |
| **Pictures and links** | | | | | | | | | | | |
| Camera picture | ✅ | ✅ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ²³ | ✅ | ✅ ³¹ | ➖ ⁴³ |
| Live Camera link | ✅ | ✅ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ²⁰ ²³ | ✅ ²⁰ | ✅ ³¹ | ➖ ⁴³ |
| Model preview | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ ³¹ | ✅ |
| Turn on light for pictures | ✅ | ✅ ³⁶ | ✅ ³⁶ | ✅ ³⁶ | ✅ ³⁶ | ✅ ³⁶ ³⁷ | ➖ | ✅ ³⁶ | ✅ ³⁴ ³⁶ | ➖ | ➖ |
| Picture before the printer parks | ✅ | ➖ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁹ | ➖ | ➖ | ➖ |
| Time left and ETA | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| On the printer's screen | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ➖ | ➖ | ➖ | ➖ |

¹ Needs layer information in the file, which the slicer writes as `SET_PRINT_STATS_INFO` commands.  
² Not available on Bambu Lab printers.  
³ A Bambu Lab printer has no console that Pushraker can read. Incoming webhooks work.  
⁴ Needs AFC (software that runs multi-filament units) and its [plugin](plugins.md#afc).  
⁵ Needs an AMS, Bambu Lab's multi-spool unit.  
⁶ Needs multiACE (software that connects Anycubic ACE units to the Snapmaker U1) and its [plugin](plugins.md#multiace).  
⁷ Needs Happy Hare (software that runs multi-material units) and its [plugin](plugins.md#happy-hare).  
⁸ Needs AFC or Happy Hare, and the matching plugin.  
⁹ Needs a chamber heater.  
¹⁰ On the Creator 5 only.  
¹¹ Needs a Flashforge VDS filament dryer and its [plugin](plugins.md#flashforge-vds).  
¹² Needs a Flashforge VDS, or a dryer run by Happy Hare, and the matching plugin.  
¹³ Needs TMC2240 or TMC5160 stepper drivers, which report their temperature.  
¹⁴ On the Zmod firmware, only when Pushraker is installed on the printer, not standalone.  
¹⁵ Needs an `[update_manager]` section in the printer's `moonraker.conf`.  
¹⁶ Needs a camera set up in Moonraker, or a camera server on the printer.  
¹⁷ Needs the [print-end macros](guide.md#print-end-macros).  
¹⁸ Needs HelixScreen, a touchscreen app for Klipper printers, and its [plugin](plugins.md#helixscreen).  
¹⁹ Needs [one line in the slicer's end G-code](printers/bambu-lab.md#picture-before-the-park).  
²⁰ Standalone, the button opens Pushraker's own [camera bridge](printers/bambu-lab.md#camera-bridge), or an address of your own.  
²¹ For calibrations started from the printer's menu (Settings › Calibration): bed levelling, vibration compensation and motor noise.  
²² No chamber notifications are sent. On the X1, H2, X2D and P2S, a template can show the chamber temperature.  
²³ The X1, H2, X2D and P2S need the [FFmpeg plugin](plugins.md#ffmpeg) and the printer's **LAN Mode Liveview** setting turned on.  
²⁴ Needs [Spoolman](notifications.md#spoolman), a program that keeps track of filament spools, and a `[spoolman]` section in Moonraker's configuration. On a printer with one toolhead, the spool checked is Moonraker's active spool. With AFC or Happy Hare and the matching plugin, each lane's or gate's spool is checked. Not available on a printer with several toolheads and neither of the two: nothing says which spool is on which toolhead. See [Spoolman](notifications.md#spoolman) for when **Not enough filament** can't be sent.  
²⁵ Needs [Spoolman](notifications.md#spoolman).  
²⁶ Needs an AMS, and covers only Bambu Lab's own spools in it. **Not enough filament** also needs an AMS that reports accurate amounts. See [Bambu Lab AMS](notifications.md#bambu-lab-ams).  
²⁷ No **Upcoming pause**: the printer doesn't give out the print's file while it prints.  
²⁸ Needs a Canvas on a Centauri Carbon 2 or Centauri 2.  
²⁹ No chamber notifications are sent. On the Centauri Carbon and Centauri Carbon 2, a template can show the chamber temperature.  
³⁰ The codes of Elegoo's wiki on the Centauri Carbon 2 and Centauri 2; on the Centauri Carbon, the reason a print paused or failed.  
³¹ Not for a print from the printer's own SD card. See [Marlin printers](printers/marlin.md#what-works).  
³² Only **Error**, for the printer's own errors. **Klipper shutdown** is for Klipper printers.  
³³ Standalone only.  
³⁴ Only if the printer reports a light.  
³⁵ Needs an AMS that measures humidity, which the AMS Lite doesn't. Anycubic Kobra printers have the same notification, named **ACE humidity high**, for an ACE that reports its humidity.  
³⁶ Experimental: it hasn't been tested on this kind of printer yet. See [Turn on light for pictures](guide.md#turn-on-light-for-pictures).  
³⁷ Needs OpenNept4une, a community firmware for the Neptune 4 printers.  
³⁸ Only **Drying done**, for an AMS 2 Pro or AMS HT.  
³⁹ Of the printer's own disk. Standalone, the notification also tells you when the disk of the computer Pushraker runs on is almost full, with any printer.  
⁴⁰ **Upcoming pause** works, by time: 5 minutes before a pause or filament change, if the printer's firmware is 6.1.3 or newer. The printer doesn't tell other programs its layers.  
⁴¹ A Prusa printer only says that it needs attention, not why. Pushraker sends that as a **Warning**. **Error** is sent when the printer reports an error, or when a print is over and how it ended isn't known.  
⁴² Told by **Print paused**, **Warning** or **Error** instead. See [Prusa printers](printers/prusa.md#what-works).  
⁴³ The printer has no camera that Pushraker can read. The **Live Camera** button can open an address of your own.  
⁴⁴ Experimental: not seen on a real power cut yet. It needs the Hi's own power loss recovery, which is turned on or off on its screen.

To install Pushraker, see [Installation](installation.md).
