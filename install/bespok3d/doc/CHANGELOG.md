# Changelog

## 0.5.0b1

The beta of 0.5.0.

⚠️ **Breaking:** multiACE and AFC support are now plugins, and plugins are
never downloaded without asking. After upgrading, their notifications stop
until you install the plugin: the printer's page shows "🧩 multiACE found:
add its plugin" (or AFC), and **Plugins** installs it.

Pushraker 0.5.0 runs on the printer or standalone (another computer,
several printers), always through Moonraker's API. Also: Software updates
notifications, the macros' own version (older or newer on a printer is
said, never replaced unasked), Happy Hare and dryer plugins, HelixScreen,
diagnostics on the About tab.

The print-end macros (version 2) report through a console line,
`pushraker_hook complete`, which every Pushraker on the printer reads. A
Pushraker 0.4 installed on a printer doesn't read it: update it before
replacing its macros with these.

## 0.4.4.1

Pushraker 0.4.4.1: the settings page in tabs, with guides for setting it up; incoming webhooks for
other programs; a status card on Discord and email; why a print paused; Printer on and Klipper
restarted notifications.

## 0.4.3

Pushraker 0.4.3: Filament loaded / unloaded is sent only for a load into the extruder and an
unload, not for filament going into or out of the feeder. Spool running low is sent at the start
of every print job that uses a low spool.

## 0.4.2

First Bespok3d package, with Pushraker 0.4.2. The print-end and cancel pictures are taken before
the printer parks, through a small Klipper extra that runs Pushraker's macros at the start of
`PRINT_END` and `CANCEL_PRINT`. Tested on a Snapmaker U1 on its stock firmware.
