[Pushraker](../../README.md) › [Installation](../installation.md) › Qidi Q2

# Qidi Q2

This page explains how to install Pushraker on a Qidi Q2 and what works
on it.

Pushraker was tested on a Q2 that runs mainline Klipper (the standard
version of Klipper, not Qidi's own) with Happy Hare running the Qidi
Box. Happy Hare is Klipper software that runs multi-material units,
and the Qidi Box is Qidi's multi-spool unit. A Q2 on Qidi's own
firmware, where Qidi's software runs the Box, hasn't been tested.

## Install

There are two ways to install Pushraker on the printer. Both need SSH
access to the printer, which is a way to type commands on the printer
from your computer.

**With pip.** pip is the program that installs Python software. Run
these commands. `~/moonraker-env` is the folder of the Python environment
that Moonraker usually runs in:

```sh
~/moonraker-env/bin/pip install pushraker && \
~/moonraker-env/bin/python -m pushraker install
```

Then restart Moonraker and Klipper. If the answer is "No such file or
directory", Moonraker is installed somewhere else: use the way without pip.

**Without pip.** One command over SSH downloads Pushraker and sets it
up:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

To update or remove Pushraker, and for the installer's options, see
[Other Klipper printers](other-klipper.md#updating-and-removing).

To run Pushraker on another computer instead, with nothing installed on
the printer, see [standalone](../install-standalone.md).

Next, [set up Pushraker](../guide.md).

## What works

The print job, progress, pre-print calibrations, bed cooled, errors,
chamber temperature, drivers running hot, the model preview and the
time left all work. [Features by printer](../printers.md) has the full
list.

With the [Happy Hare plugin](../plugins.md#happy-hare), Pushraker also
reports the Qidi Box: its slots (which templates can show), its dryer,
filament changes during a print, and filament loaded and unloaded.

These aren't available on the Q2: error codes, manual calibrations and
power loss recovery.

## Good to know

- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- Camera pictures need a camera that is set up in Moonraker.
- **Turn on light for pictures** (experimental) turns on the light
  inside the printer while the camera takes a picture. It hasn't been
  tested on a Q2 yet. See
  [Turn on light for pictures](../guide.md#turn-on-light-for-pictures).
