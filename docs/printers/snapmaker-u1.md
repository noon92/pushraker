[Pushraker](../../README.md) › [Installation](../installation.md) › Snapmaker U1

# Snapmaker U1

This page explains how to get Pushraker on a Snapmaker U1 and what
works on it. How you get it depends on the firmware your U1 runs.

## Install

### On the extended firmware

The
[Snapmaker U1 Extended Firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware)
is a community firmware that adds features to Snapmaker's own.
Pushraker is part of it, so there is nothing to install.

- To open Pushraker's settings page, choose **Push Notifications** in
  the Links list of the firmware's
  [Firmware Config ↗](https://snapmakeru1-extended-firmware.pages.dev/firmware_config)
  page, or go to `http://<printer>/notifications/`.
- Pushraker is updated together with the firmware.

### On the stock firmware

On Snapmaker's own firmware, Pushraker is installed with
[Bespok3d ↗](https://bespok3d.app/), an app that adds plugins to a
printer on stock firmware. The firmware itself isn't replaced.

1. Set up the Bespok3d app with your printer. This needs **Advanced
   Mode** to be on, on the printer's screen: **Settings > Maintenance >
   Advanced Mode**.
2. With the printer idle, install **Pushraker** from the app's store.
3. To open Pushraker's settings page, choose **Notifications** among
   the printer's links in the app, or go to
   `http://<printer>/server/pushraker/page`.

- Uninstalling Pushraker from the app keeps your settings.
- After a firmware update, press **Recover** in the app.
- To install without the store, download the file
  `pushraker-bespok3d-<version>.b3` from the
  [latest release ↗](https://github.com/noon92/pushraker/releases/latest)
  and drop it on the app's window. The app shows its publisher as
  "unknown publisher".

### On another computer

To run Pushraker on another computer, with nothing installed on the
printer, see [standalone](../install-standalone.md).

Next, [set up Pushraker](../guide.md).

## What works

Every feature listed in [Features by printer](../printers.md) works on
the U1. Some work on no other printer, or on few:

- Error codes and warnings, with the same text the touchscreen shows.
- Manual calibrations started from the touchscreen.
- Filament loaded and unloaded, for each toolhead, and the switch to a
  backup spool.
- Power loss recovery.
- Drivers running hot.
- Chamber temperature, on a U1 with a chamber heater.
- Anycubic ACE multi-spool units, with multiACE and the
  [multiACE plugin](../plugins.md#multiace).

## Good to know

- On the extended firmware, the
  [print-end macros](../guide.md#print-end-macros) are part of the
  firmware. There is nothing to add.
- Standalone, the error texts come from Pushraker's own copy of the
  touchscreen's texts.
