[Pushraker](../README.md) › Features by printer

# Features by printer

✅ yes (a number: see its note) · ➖ no

Each printer's page:
[Snapmaker U1](printers/snapmaker-u1.md) ·
[Creality Hi](printers/creality-hi.md) ·
[Qidi Q2](printers/qidi-q2.md) ·
[Flashforge AD5X, Adventurer 5M, Creator 5](printers/flashforge.md) (on Zmod or Kiln OS) ·
[FLSUN T1, T1 Pro](printers/flsun-t1.md) ·
[Elegoo Neptune 4](printers/elegoo-neptune-4.md) ·
[Bambu Lab A1, A1 mini](printers/bambu-lab.md) (preliminary) ·
[other Klipper printers](printers/other-klipper.md)

| | Snapmaker U1 | Creality Hi | Qidi Q2 | Flashforge (Zmod, Kiln OS) | FLSUN T1 | Elegoo Neptune 4 | Other Klipper | Bambu Lab A1/A1 mini |
|---|---|---|---|---|---|---|---|---|
| **Where Pushraker runs** | | | | | | | | |
| On the printer | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ |
| Standalone | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Print job** | | | | | | | | |
| Started, paused, resumed, complete, cancelled | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Progress, status report | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| First layer, layer complete, upcoming pause | ✅ | ✅ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ ¹ | ✅ |
| Pre-print calibrations finished | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ² |
| Bed cooled | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Manual calibrations | ✅ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ ²¹ |
| Incoming webhooks | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| From G-code and macros | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ³ |
| **Filament** | | | | | | | | |
| Not enough filament, spool running low (Spoolman) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ |
| Filament loaded / unloaded | ✅ | ➖ | ✅ ⁷ | ✅ ⁴ | ➖ | ✅ ⁸ | ✅ ⁸ | ➖ |
| Switched to backup spool | ✅ | ➖ | ➖ | ✅ ⁴ | ➖ | ✅ ⁴ | ✅ ⁴ | ✅ ⁵ |
| Spool in MMU ran out | ✅ ⁶ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ |
| MMU slots in templates | ✅ ⁶ | ➖ | ✅ ⁷ | ✅ ⁴ | ➖ | ✅ ⁸ | ✅ ⁸ | ✅ ⁵ |
| **Hardware** | | | | | | | | |
| Chamber temperature | ✅ ⁹ | ➖ | ✅ | ✅ ¹⁰ | ➖ | ✅ ⁹ | ✅ ⁹ | ➖ |
| Dryer | ➖ | ➖ | ✅ ⁷ | ✅ ¹¹ | ➖ | ✅ ¹² | ✅ ¹² | ➖ |
| Driver running hot | ✅ | ➖ | ✅ | ➖ | ✅ | ✅ ¹³ | ✅ ¹³ | ➖ |
| **Faults** | | | | | | | | |
| Error, Klipper shutdown | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Error codes and warnings | ✅ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ |
| Power loss recovery | ✅ | ➖ | ➖ | ✅ ¹⁴ | ✅ | ➖ | ➖ | ➖ ² |
| **Printer** | | | | | | | | |
| Printer on, Firmware restarted | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ² |
| Software updates | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ✅ ¹⁵ | ➖ |
| **Pictures and links** | | | | | | | | |
| Camera picture | ✅ | ✅ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ |
| Live Camera link | ✅ | ✅ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ¹⁶ | ✅ ²⁰ |
| Model preview | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Picture before the printer parks | ✅ | ➖ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁷ | ✅ ¹⁹ |
| Time left and ETA | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| On the printer's screen | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ✅ ¹⁸ | ➖ |

¹ With layer information from the slicer (`SET_PRINT_STATS_INFO`).  
² Not on Bambu Lab printers.  
³ A Bambu printer has no console Pushraker can read. Incoming webhooks work.  
⁴ With AFC.  
⁵ With an AMS.  
⁶ With multiACE.  
⁷ With Happy Hare.  
⁸ With AFC or Happy Hare.  
⁹ With a chamber heater.  
¹⁰ Creator 5.  
¹¹ With VDS.  
¹² With VDS or Happy Hare.  
¹³ TMC2240 and TMC5160 drivers.  
¹⁴ Zmod: with Pushraker on the printer.  
¹⁵ With `[update_manager]` in `moonraker.conf`.  
¹⁶ With a camera Moonraker lists, or a camera server on the printer.  
¹⁷ With the [print-end macros](guide.md#print-end-macros).  
¹⁸ With HelixScreen.  
¹⁹ With [a line in the slicer's end G-code](printers/bambu-lab.md#picture-before-the-park).  
²⁰ Standalone: Pushraker's own live view, or an address of your own.  
²¹ From the printer's menu (Settings › Calibration): bed levelling, vibration compensation, motor noise.

[Installation](installation.md)
