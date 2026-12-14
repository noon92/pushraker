[pushraker](../../README.md) › [Installation](../installation.md) › Flashforge AD5X, Creator 5

# Flashforge AD5X, Creator 5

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

Next: [set it up](../guide.md).

## What works

For the AD5X, the Creator 5 and the Adventurer 5M on
[Zmod ↗](https://github.com/ghzserg/zmod) or Kiln OS.

The print job, progress, pre-print calibrations, bed cooled, errors,
power loss recovery, model preview, time left:
[Features by printer](../printers.md).

- **Chamber temperature:** Creator 5.
- **Plugins:** AFC (filament loaded and unloaded, backup spool, slots in
  templates), VDS (dryer).
- Layers need layer information from the slicer.
- Camera pictures need a camera Moonraker lists.

Not on these: error codes, manual calibrations, drivers running hot.

## Good to know

- On Zmod, power loss recovery only works with pushraker on the printer,
  not standalone.
