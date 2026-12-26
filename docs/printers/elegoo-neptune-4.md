[Pushraker](../../README.md) › [Installation](../installation.md) › Elegoo Neptune 4

# Elegoo Neptune 4 Pro, Plus, Max

This page explains how to install Pushraker on an Elegoo Neptune 4 Pro,
Plus or Max and what works on it. Pushraker works with Elegoo's own
firmware and with
[OpenNept4une ↗](https://github.com/OpenNeptune3D/OpenNept4une), a
community firmware for the Neptune 4 series.

Pushraker was tested on a Neptune 4 Pro running OpenNept4une. Support
for the Plus and the Max is experimental: it hasn't been tested on
those models yet.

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
up. Log in as the user `mks`:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

To update or remove Pushraker, and for the installer's options, see
[Other Klipper printers](other-klipper.md#updating-and-removing).

To run Pushraker on another computer instead, with nothing installed on
the printer, see [standalone](../install-standalone.md).

Next, [set up Pushraker](../guide.md).

## What works

The print job, progress, pre-print calibrations, bed cooled, drivers
running hot, filament runout, the model preview and the time left all
work. [Features by printer](../printers.md) has the full list.

These aren't available on the Neptune 4: error codes, manual
calibrations and power loss recovery.

## Good to know

- Pushraker tells the model (Pro, Plus or Max) from the size of the
  bed.
- Where the outer part of the bed has a heater of its own (Klipper
  calls it `heater_bed_outer`), Pushraker treats it as part of the bed,
  not as a chamber heater, and sends no chamber notifications for it.
- The **Web UI** button on notifications opens Fluidd, at
  `http://<the printer's IP address>/`.
- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- Camera pictures need a camera to be plugged in. OpenNept4une lists a
  camera even when none is connected.
- **Turn on light for pictures** (experimental) turns on the light on
  the frame while the camera takes a picture. It hasn't been tested on a
  Neptune 4 yet. See
  [Turn on light for pictures](../guide.md#turn-on-light-for-pictures).
  It needs OpenNept4une: Elegoo's own firmware doesn't give Pushraker
  control of the light, so the setting isn't shown.
