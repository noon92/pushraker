[Pushraker](../README.md) › Installation

# Installation

Pushraker can be installed in two ways. On a printer that runs Klipper,
it can be installed on the printer itself. It can also run standalone:
on another computer that watches your printers over the network, with
nothing installed on the printers. Standalone is the only way for Bambu
Lab printers, Elegoo's Centauri printers, Anycubic's Kobra printers,
Prusa's printers and printers that run Marlin.

Each printer has its own page with the steps:

| Printer | How Pushraker is installed |
|---|---|
| [Snapmaker U1](printers/snapmaker-u1.md) | Built into the extended firmware, or added with Bespok3d on the stock firmware |
| [Creality Hi](printers/creality-hi.md) | One command over SSH |
| [Qidi Q2](printers/qidi-q2.md) | With pip, or one command over SSH |
| [Flashforge AD5X, Adventurer 5M, Creator 5](printers/flashforge.md) | As a plugin of the Zmod or Kiln OS firmware, with pip (Zmod only), or one command over SSH |
| [FLSUN T1, T1 Pro](printers/flsun-t1.md) | As a plugin, with pip, or one command over SSH |
| [Elegoo Neptune 4 Pro, Plus, Max](printers/elegoo-neptune-4.md) | With pip, or one command over SSH |
| [Bambu Lab A1, A1 mini, P1, X1, H2, X2D, P2S](printers/bambu-lab.md) | Standalone only |
| [Elegoo Centauri Carbon, Centauri, Centauri Carbon 2, Centauri 2](printers/elegoo-centauri.md) (experimental) | Standalone only |
| [Anycubic Kobra 3, S1, 4, X](printers/anycubic-kobra.md) (experimental) | Standalone only |
| [Prusa CORE One, MK4, MK3.9, MK3.5, XL, MINI](printers/prusa.md) (experimental) | Standalone only |
| [Printers that run Marlin](printers/marlin.md) (experimental) | Standalone only, through OctoPrint |
| [Other Klipper printers](printers/other-klipper.md) | With pip, or one command over SSH |
| [Standalone](install-standalone.md) | On another computer, for any of the printers above, with Docker or pip |

SSH is a way to type commands on the printer from your computer. pip is
the program that installs Python software.

After installing, [set up Pushraker](guide.md).

## Requirements

To install Pushraker on a printer, the printer needs:

- **Moonraker** (the program that lets other software talk to Klipper)
  from November 2021 or newer.
- **Python** 3.7 or newer (3.9 or newer to install with pip), with the
  Python packages apprise 1.2 or newer, Jinja2 3.0 or newer, and
  requests.
- **Pillow** 8.2 or newer, a Python package for pictures. Pushraker uses
  it to draw the spool pictures and to prepare model previews.

## Where things live

When Pushraker is installed on a printer, it keeps its files in the
printer's `printer_data` folder:

- `printer_data/config/pushraker.conf` holds your settings. See
  [Configuration file](configuration-file.md) for its format.
- `printer_data/pushraker.secrets` holds tokens and passwords. A
  plugin's own token is in
  `printer_data/pushraker/extensions/_plugins.secrets`.
- `printer_data/pushraker/extensions/` holds the printer's harness and
  your plugins.
- `printer_data/pushraker/history/` holds the
  [notification history](guide.md#notification-history).
