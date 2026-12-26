[Pushraker](../../README.md) › [Installation](../installation.md) › Qidi Q2

# Qidi Q2

This page explains what works on a Qidi Q2, and how to get Pushraker on it.

Pushraker was tested on a Q2 that runs mainline Klipper (the standard
version of Klipper, not Qidi's own) with Happy Hare running the Qidi
Box. Happy Hare is Klipper software that runs multi-material units,
and the Qidi Box is Qidi's multi-spool unit. A Q2 on Qidi's own
firmware, where Qidi's software runs the Box, hasn't been tested.

## Install

- **On the printer:** [the steps for this printer](../install-klipper.md#qidi-q2): one command, or pip.
- **On another computer,** with nothing installed on the printer: see
  [Installing on another computer](../install-standalone.md).

Next, [get your first notification](../guide.md#setup).

## What works

The print job, progress, pre-print calibrations, bed cooled, errors,
chamber temperature, drivers running hot, the model preview and the
time left all work. [Compare printers](../printers.md) has the full list.

With the [Happy Hare plugin](../plugins.md#happy-hare), Pushraker also
reports the Qidi Box: its slots (which templates can show), its dryer,
filament changes during a print, and filament loaded and unloaded.

## What doesn't work

Error codes, manual calibrations and power loss recovery.

## Good to know

- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- Camera pictures need a camera that is set up in Moonraker.
- **Turn on light for pictures** (experimental) turns on the light
  inside the printer while the camera takes a picture. It hasn't been
  tested on a Q2 yet. See
  [Turn on light for pictures](../printer-settings.md#turn-on-light-for-pictures).
