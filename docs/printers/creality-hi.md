[Pushraker](../../README.md) › [Installation](../installation.md) › Creality Hi

# Creality Hi

This page explains what works on a Creality Hi, and how to get Pushraker
on it. Pushraker runs on the Hi's stock firmware, and was tested on a Hi.

## Install

<a id="what-it-changes"></a><a id="updating-and-removing"></a>

- **On the printer:** [the steps for this printer](../install-klipper.md#creality-hi): turn on root access, log in and run one
  command.
- **On another computer,** with nothing installed on the printer: see
  [Installing on another computer](../install-standalone.md).

Next, [get your first notification](../guide.md#setup).

[Updating](../install-klipper.md#updating), [removing](../install-klipper.md#removing)
and [what is changed on the printer](../install-klipper.md#what-is-changed-on-the-printer)
are on the installation page.

## What works

The print job, progress, layers, pre-print calibrations, bed cooled,
errors, camera pictures, the model preview and the time left all work.
[Compare printers](../printers.md) has the full list.

**Power loss recovery** is experimental on the Hi: it hasn't been seen on a
real power cut yet. It needs the Hi's own power loss recovery, which is
turned on or off on the printer's screen.

## What doesn't work

- **The CFS,** Creality's multi-spool unit. Pushraker doesn't read it, so
  its slots and its humidity aren't shown.
- Filament loaded and unloaded, error codes, manual calibrations, drivers
  running hot and chamber temperature.

## Good to know

- **Camera:** Pushraker uses the Hi's own camera unless you choose
  another, and notifications link to its live view.
- **Turn on light for pictures** (experimental) turns on the Hi's own
  light while the camera takes a picture. The light is weak and points
  away from the nozzle, so in a dark room the print still can't be seen
  well. See [Turn on light for pictures](../printer-settings.md#turn-on-light-for-pictures).
- **Restarting Klipper by hand:** use **Firmware restart**, not
  **Restart**, in Fluidd. After a plain Restart, the Hi can't find its
  front-to-back position, and the next print stops with "No trigger on
  y after full movement". A firmware restart, or turning the printer off
  and on, puts that right. Pushraker uses the firmware restart itself.
- **If the camera fails,** Pushraker sends the last picture the Hi took
  for its per-layer timelapse instead, and the notification says how
  old the picture is.
- **Standalone,** reading the Hi's camera needs an extra library of
  about 50 MB. Pushraker downloads it when you add your first Hi.
- **The Web UI button** on notifications opens Fluidd, at
  `http://<the Hi's IP address>:4408/`.
- **Layers** come from the Hi's own layer count.
- **The model preview and the time left** are read from the print's
  file. This works for files from Creality Print, OrcaSlicer and
  Snapmaker Orca.
