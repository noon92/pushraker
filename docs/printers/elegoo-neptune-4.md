[Pushraker](../../README.md) › [Installation](../installation.md) › Elegoo Neptune 4

# Elegoo Neptune 4 Pro, Plus, Max

This page explains what works on an Elegoo Neptune 4 Pro, Plus or Max, and
how to get Pushraker on it. Pushraker works with Elegoo's own firmware and
with [OpenNept4une ↗](https://github.com/OpenNeptune3D/OpenNept4une), a
community firmware for the Neptune 4 series.

Pushraker was tested on a Neptune 4 Pro running OpenNept4une. Support
for the Plus and the Max is experimental: it hasn't been tested on
those models yet.

## Install

- **On the printer:** [the steps for this printer](../install-klipper.md#elegoo-neptune-4): log in as `mks`, then use one
  command or pip.
- **On another computer,** with nothing installed on the printer: see
  [Installing on another computer](../install-standalone.md).

Next, [get your first notification](../guide.md#setup).

## What works

The print job, progress, pre-print calibrations, bed cooled, a pause
because the filament ran out, the model preview and the time left all
work. [Compare printers](../printers.md) has the full list.

## What doesn't work

Error codes, manual calibrations, power loss recovery and drivers running
hot. The Neptune 4's stepper motor drivers don't report their temperature.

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
  Neptune 4 yet. It needs OpenNept4une: Elegoo's own firmware doesn't give
  Pushraker control of the light, so the setting isn't shown. See
  [Turn on light for pictures](../printer-settings.md#turn-on-light-for-pictures).
