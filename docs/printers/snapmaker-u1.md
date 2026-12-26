[Pushraker](../../README.md) › [Installation](../installation.md) › Snapmaker U1

# Snapmaker U1

This page explains what works on a Snapmaker U1, and how to get Pushraker
on it.

## Install

<a id="on-the-extended-firmware"></a><a id="on-the-stock-firmware"></a><a id="on-another-computer"></a>

- **On the extended firmware,** a community firmware, there is nothing to
  install: Pushraker is part of it. See
  [how to open Pushraker](../install-klipper.md#snapmaker-u1).
- **On Snapmaker's own firmware:** install Pushraker with
  [an app, Bespok3d](../install-klipper.md#snapmaker-u1).
- **On another computer,** with nothing installed on the printer: see
  [Installing on another computer](../install-standalone.md).

Next, [get your first notification](../guide.md#setup).

## What works

Nearly everything in [Compare printers](../printers.md) works on the U1. These
work on no other printer, or on few:

- Error codes and warnings, with the same text the touchscreen shows.
- Manual calibrations started from the touchscreen.
- Filament loaded and unloaded, for each toolhead, and the switch to a
  backup spool.
- Power loss recovery.
- Drivers running hot.
- Chamber temperature, on a U1 with a chamber heater.
- Anycubic ACE multi-spool units, with multiACE (a program that connects
  them to the U1) and the [multiACE plugin](../plugins.md#multiace).

## What doesn't work

Notifications about a filament dryer, about humidity in a multi-spool
unit, and **Filament change started / complete**.

## Good to know

- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- On the extended firmware, the [print-end macros](../print-end-macros.md) are part of
  the firmware. There is nothing to add.
- Standalone, the error texts come from Pushraker's own copy of the
  touchscreen's texts.
