# Installing pushraker on the printer

pushraker runs inside the printer's own Moonraker. To run it on another
computer instead: [Installing standalone](install-standalone.md).

| Printer | How |
|---|---|
| Snapmaker U1, extended firmware | [Built in](install-snapmaker-u1.md#extended-firmware) |
| Snapmaker U1, stock firmware | [Bespok3d](install-snapmaker-u1.md#stock-firmware-bespok3d) |
| Creality Hi | [One command over SSH](install-creality-hi.md) |
| Other Klipper printers | [pip, or one command over SSH](install-other-printers.md) |

Then: [set it up](guide.md#setup).

## Requirements

The installers check these. The U1's extended firmware already has them.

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
