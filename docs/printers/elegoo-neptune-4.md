[Pushraker](../../README.md) › [Installation](../installation.md) › Elegoo Neptune 4

# Elegoo Neptune 4 Pro, Plus, Max

With Elegoo's own image or [OpenNept4une ↗](https://github.com/OpenNeptune3D/OpenNept4une).
Tested on a Neptune 4 Pro running OpenNept4une; the Plus and Max are
experimental.

## Install

**With pip**, into the Python Moonraker runs with:

```sh
pip install pushraker
python -m pushraker install
```

Then restart Moonraker and Klipper.

**Without pip**, one command over SSH (user `mks`):

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

**On another computer:** [standalone](../install-standalone.md).

Updating, removing and the options:
[Other Klipper printers](other-klipper.md).

Next: [set up Pushraker](../guide.md).

## What works

The print job, progress, pre-print calibrations, bed cooled, drivers
running hot, filament runout, model preview, time left:
[Features by printer](../printers.md).

Not on the Neptune 4: error codes, manual calibrations, power loss
recovery.

## Good to know

- **The model** (Pro, Plus or Max) is read from the bed size.
- **The bed's outer zone** (`heater_bed_outer`) is shown as one, with no
  chamber notifications for it.
- **Web UI button:** opens Fluidd, `http://<the printer's IP>/`.
- Layers need layer information from the slicer.
- Camera pictures need a camera plugged in: OpenNept4une lists one even
  when none is there.
