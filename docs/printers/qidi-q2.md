[Pushraker](../../README.md) › [Installation](../installation.md) › Qidi Q2

# Qidi Q2

## Install

**With pip**, into the Python Moonraker runs with:

```sh
pip install pushraker
python -m pushraker install
```

Then restart Moonraker and Klipper.

**Without pip**, one command over SSH:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

**On another computer:** [standalone](../install-standalone.md).

Updating, removing and the options:
[Other Klipper printers](other-klipper.md).

Next: [set up Pushraker](../guide.md).

## What works

The print job, progress, pre-print calibrations, bed cooled, errors,
chamber temperature, drivers running hot, model preview, time left:
[Features by printer](../printers.md).

- **Plugins:** Happy Hare (the Box's slots in templates, its dryer,
  filament changes, loads and unloads).

Not on the Q2: error codes, manual calibrations, power loss recovery.

## Good to know

- Tested on a Q2 running mainline Klipper with Happy Hare driving the
  Qidi Box. A stock Q2 (Qidi's own Box handling) is untested.
- Layers need layer information from the slicer.
- Camera pictures need a camera Moonraker lists.
