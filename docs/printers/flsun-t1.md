[Pushraker](../../README.md) › [Installation](../installation.md) › FLSUN T1, T1 Pro

# FLSUN T1, T1 Pro

This page explains what works on an FLSUN T1 or T1 Pro, and how to get
Pushraker on it.

## Install

- **On the printer:** [the steps for this printer](../install-klipper.md#flsun-t1): as a plugin, with one command, or
  with pip.
- **On another computer,** with nothing installed on the printer: see
  [Installing on another computer](../install-standalone.md).

Next, [get your first notification](../guide.md#setup).

## What works

The print job, progress, pre-print calibrations, bed cooled, errors,
power loss recovery, drivers running hot, the model preview and the
time left all work. [Compare printers](../printers.md) has the full list.

If a multi-material unit is connected and AFC or Happy Hare (Klipper
programs that run such units) runs it, Pushraker also reports filament
loaded and unloaded, and templates can show the unit's slots. This needs
the [AFC plugin](../plugins.md#afc) or the
[Happy Hare plugin](../plugins.md#happy-hare).

## What doesn't work

Error codes and manual calibrations. Chamber temperature notifications need
a chamber heater, which the T1 doesn't have.

## Good to know

- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- Camera pictures need a camera that is set up in Moonraker.
- **Turn on light for pictures** (experimental) turns on the printer's
  own light while the camera takes a picture. It hasn't been tested on a
  T1 yet. See
  [Turn on light for pictures](../printer-settings.md#turn-on-light-for-pictures).
- If you used diehard-pushraker before: its add-ons are now part of
  Pushraker. Your settings carry over, because Pushraker uses the same
  files in the same places.
