[Pushraker](../README.md) › Installation

# Installation

Pushraker can run in two places. Choose one:

- **[On a Klipper printer](install-klipper.md):** Pushraker is installed on
  the printer itself, so you need no other computer. This is only for
  printers that run Klipper, the open-source printer firmware.
- **[On another computer](install-standalone.md)** (standalone): Pushraker
  runs on a Raspberry Pi, a NAS, a Mac or a PC that is always on, and
  watches one printer or several over your network. Nothing is installed on
  the printers. This works with every printer.

[Compare printers](printers.md#on-the-printer-or-standalone) shows what
differs between the two.

## Your printer

| Printer | On the printer | On another computer |
|---|---|---|
| [Anycubic Kobra 3, S1, 4, X](printers/anycubic-kobra.md) (experimental) | ➖ | [Yes](install-standalone.md) |
| [Bambu Lab A1, A1 mini, A2L, H2, P1, P2S, X1, X2D](printers/bambu-lab.md) | ➖ | [Yes](install-standalone.md) |
| [Creality Hi](printers/creality-hi.md) | [One command](install-klipper.md#creality-hi) | [Yes](install-standalone.md) |
| [Elegoo Centauri Carbon, Centauri, Centauri Carbon 2, Centauri 2](printers/elegoo-centauri.md) (experimental) | ➖ | [Yes](install-standalone.md) |
| [Elegoo Neptune 4 Pro, Plus, Max](printers/elegoo-neptune-4.md) | [One command, or pip](install-klipper.md#elegoo-neptune-4) | [Yes](install-standalone.md) |
| [Flashforge AD5X, Adventurer 5M, Creator 5](printers/flashforge.md) (with the Zmod or Kiln OS firmware) | [A plugin of the firmware](install-klipper.md#flashforge) | [Yes](install-standalone.md) |
| [FLSUN T1, T1 Pro](printers/flsun-t1.md) | [A plugin, one command, or pip](install-klipper.md#flsun-t1) | [Yes](install-standalone.md) |
| [Printers that run Marlin](printers/marlin.md), through OctoPrint (experimental) | ➖ | [Yes](install-standalone.md) |
| [Prusa CORE One, MK4, MK4S, MK3.9, MK3.5, XL, MINI](printers/prusa.md) (experimental) | ➖ | [Yes](install-standalone.md) |
| [Qidi Q2](printers/qidi-q2.md) | [One command, or pip](install-klipper.md#qidi-q2) | [Yes](install-standalone.md) |
| [Snapmaker U1](printers/snapmaker-u1.md) | [Built into the extended firmware, or an app](install-klipper.md#snapmaker-u1) | [Yes](install-standalone.md) |
| [Other Klipper printers](printers/other-klipper.md), for example a Voron | [pip, or one command](install-klipper.md#other-klipper-printers) | [Yes](install-standalone.md) |

"One command" is a line that you copy and run on the printer. pip is the
program that installs Python software.

After installing, [get your first notification](guide.md#setup).

## Sections on other pages

- <a id="requirements"></a>[Requirements](install-klipper.md#requirements)
- <a id="where-things-live"></a>[Where things live](install-klipper.md#where-things-live)
