[Pushraker](../README.md) › Installation

# Installation

| Where | How |
|---|---|
| [Snapmaker U1](printers/snapmaker-u1.md) | Built into the extended firmware, or Bespok3d on stock firmware |
| [Creality Hi](printers/creality-hi.md) | One command over SSH |
| [Qidi Q2](printers/qidi-q2.md) | pip, or one command over SSH |
| [Flashforge AD5X, Adventurer 5M, Creator 5](printers/flashforge.md) | pip, or one command over SSH |
| [FLSUN T1, T1 Pro](printers/flsun-t1.md) | pip, or one command over SSH |
| [Elegoo Neptune 4 Pro, Plus, Max](printers/elegoo-neptune-4.md) | pip, or one command over SSH |
| [Bambu Lab A1, A1 mini](printers/bambu-lab.md) | Standalone only (preliminary) |
| [Other Klipper printers](printers/other-klipper.md) | pip, or one command over SSH |
| [Standalone](install-standalone.md) | On another computer, for any of them: Docker or pip |

Next: [set up Pushraker](guide.md).

## Requirements

For installing on a printer:

- **Moonraker** from November 2021 or newer.
- **Python** 3.7 or newer (3.9 for pip), with apprise 1.2+, Jinja2 3.0+
  and requests.
- **Pillow** 8.2+ for spool pictures and model previews.

## Where things live

- `printer_data/config/pushraker.conf`: your settings
  ([format](configuration-file.md)).
- `printer_data/pushraker.secrets`: tokens and passwords.
- `printer_data/pushraker/extensions/`: the printer's harness and your
  plugins.
- `printer_data/pushraker/history/`: [notification history](guide.md#notification-history).
