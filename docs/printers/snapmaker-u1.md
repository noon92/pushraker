[Pushraker](../../README.md) › [Installation](../installation.md) › Snapmaker U1

# Snapmaker U1

## Install

**Extended firmware:** Pushraker is part of the
[Snapmaker U1 Extended Firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware).
Nothing to install.

- Open **Push Notifications** from the Links list in
  [Firmware Config ↗](https://snapmakeru1-extended-firmware.pages.dev/firmware_config),
  or `http://<printer>/notifications/`.
- It updates with the firmware.

**Stock firmware:** with [Bespok3d ↗](https://bespok3d.app/), which adds
plugins to a printer on stock firmware. Nothing is flashed.

1. Set up the Bespok3d app with your printer. Turn on **Advanced mode** on
   the printer's screen (Settings > Maintenance > Advanced Mode).
2. Install **Pushraker** from the app's store, with the printer idle.
3. Open **Notifications** from the printer's links in the app, or
   `http://<printer>/server/pushraker/page`.

- **Uninstalling** from the app keeps your settings.
- **After a firmware update:** press **Recover** in the app.
- **Without the store:** drop `pushraker-bespok3d-<version>.b3` from the
  [latest release ↗](https://github.com/noon92/pushraker/releases/latest)
  on the app window. It shows as "unknown publisher".

**On another computer:** [standalone](../install-standalone.md).

Next: [set up Pushraker](../guide.md).

## What works

Everything in [Features by printer](../printers.md), including what only
the U1 has:

- The touchscreen's error codes and warnings, with its own texts.
- Manual calibrations.
- Filament loaded and unloaded, per toolhead; switching to a backup spool.
- Power loss recovery.
- Drivers running hot.
- Chamber temperature, with a chamber heater.
- **Plugins:** multiACE.

## Good to know

- On the extended firmware the [print-end macros](../guide.md#print-end-macros)
  are built in.
- Standalone, error texts come from Pushraker's copy of the
  touchscreen's.
