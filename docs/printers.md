[pushraker](../README.md) › Features by printer

# Features by printer

✅ yes · ➖ with the hardware or add-on named · ❌ no

Each printer's page:
[Snapmaker U1](printers/snapmaker-u1.md) ·
[Creality Hi](printers/creality-hi.md) ·
[Qidi Q2](printers/qidi-q2.md) ·
[Flashforge AD5X, Creator 5](printers/flashforge.md) (on Zmod or Kiln OS) ·
[FLSUN T1](printers/flsun-t1.md) ·
[Bambu Lab A1, A1 mini](printers/bambu-lab.md) (preliminary) ·
[other Klipper printers](printers/other-klipper.md)

| | Snapmaker U1 | Creality Hi | Qidi Q2 | Flashforge | FLSUN T1 | Other Klipper | Bambu Lab A1 |
|---|---|---|---|---|---|---|---|
| **Where pushraker runs** | | | | | | | |
| On the printer | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Standalone | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Print job** | | | | | | | |
| Started, paused, resumed, complete, cancelled | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Progress, status report | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| First layer, layer complete, upcoming pause | ✅ | ✅ | ➖ ¹ | ➖ ¹ | ➖ ¹ | ➖ ¹ | ✅ |
| Pre-print calibrations finished | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ² | ❌ |
| Bed cooled | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ heated bed | ✅ |
| Manual calibrations | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Incoming (external) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ⁷ |
| **Filament** | | | | | | | |
| Not enough filament, spool running low | ➖ Spoolman | ➖ Spoolman | ➖ Spoolman | ➖ Spoolman | ➖ Spoolman | ➖ Spoolman | ❌ |
| Filament loaded / unloaded | ✅ | ❌ | ❌ | ➖ AFC | ❌ | ➖ AFC | ❌ |
| Switched to backup spool | ✅ | ❌ | ❌ | ➖ AFC | ❌ | ➖ AFC | ➖ AMS |
| Spool in MMU ran out | ➖ multiACE | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| MMU slots in templates | ➖ multiACE | ❌ | ➖ Happy Hare | ➖ AFC | ❌ | ➖ AFC, Happy Hare | ➖ AMS |
| **Hardware** | | | | | | | |
| Chamber temperature | ➖ chamber heater | ❌ | ✅ | ➖ Creator 5 | ❌ | ➖ chamber heater | ❌ |
| Dryer | ❌ | ❌ | ➖ Happy Hare | ➖ VDS | ❌ | ➖ VDS, Happy Hare | ❌ |
| Driver running hot | ✅ | ❌ | ✅ | ❌ | ✅ | ➖ TMC2240, TMC5160 | ❌ |
| **Faults** | | | | | | | |
| Error, Klipper shutdown | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Error codes and warnings | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Power loss recovery | ✅ | ❌ | ❌ | ✅ ³ | ✅ | ❌ | ❌ |
| **Printer** | | | | | | | |
| Printer on, Klipper restarted | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ➖ ⁸ |
| Software updates | ➖ ⁴ | ➖ ⁴ | ➖ ⁴ | ➖ ⁴ | ➖ ⁴ | ➖ ⁴ | ❌ |
| **Pictures and links** | | | | | | | |
| Camera picture | ✅ | ✅ | ➖ ⁵ | ➖ ⁵ | ➖ ⁵ | ➖ ⁵ | ✅ |
| Live Camera link | ✅ | ✅ | ➖ ⁵ | ➖ ⁵ | ➖ ⁵ | ➖ ⁵ | ❌ |
| Model preview | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Picture before the printer parks | ✅ | ❌ | ➖ ⁶ | ➖ ⁶ | ➖ ⁶ | ➖ ⁶ | ❌ |
| Time left and ETA | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| On the printer's screen | ➖ HelixScreen | ➖ HelixScreen | ➖ HelixScreen | ➖ HelixScreen | ➖ HelixScreen | ➖ HelixScreen | ❌ |

¹ With layer information from the slicer (`SET_PRINT_STATS_INFO`).
² With a bed mesh, Z tilt or quad gantry level.
³ On Zmod, only with pushraker on the printer.
⁴ With `[update_manager]` in `moonraker.conf`.
⁵ With a camera Moonraker lists, or a camera server on the printer.
⁶ With the [print-end macros](guide.md#print-end-macros).
⁷ Incoming webhooks only: a Bambu printer runs no G-code macros.
⁸ Untested on Bambu Lab printers.

## Standalone and on the printer

Everything works both ways, except:

- **Zmod power loss recovery:** only on the printer.
- **Snapmaker U1 error texts:** standalone uses pushraker's copy of the
  touchscreen's texts.
- **Creality Hi camera:** standalone takes it from the live view, and
  downloads a library for that (about 50 MB) with the first Hi.

[Installation](installation.md)
