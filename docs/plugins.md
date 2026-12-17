[Pushraker](../README.md) › [Guide](guide.md) › Plugins

# Plugins

Plugins add support for hardware (MMUs, dryers) or software
(HelixScreen). Install them under **Pushraker › Plugins**.

- **Detected** under a plugin's button: Pushraker sees its hardware.
- **Not detected:** it doesn't. You can install it anyway.
- Nothing is installed unless you choose it.
- ⚙️ beside an installed plugin: the printers it's used on (standalone).
  It glows after an install. All the printers it fits, unless you untick
  some. HelixScreen: ticked adds it to that printer's screen.
- A printer with hardware a plugin is for, without the plugin: a banner
  at the top of the settings page says so, with a link to Plugins.

[multiACE](#multiace) · [AFC](#afc) · [Happy Hare](#happy-hare) · [BMCU-Klipper](#bmcu-klipper) ·
[Flashforge VDS](#flashforge-vds) · [HelixScreen](#helixscreen) ·
[Third-party plugins](#third-party-plugins)

## multiACE

Anycubic ACE units on the Snapmaker U1's extended firmware
([multiACE ↗](https://github.com/decay71/multiACE)). Each ACE's slots
appear in notifications and templates (`mmu.ace.*`), and a slot running
out says which one.

## AFC

Box Turtle and other units run by
[Automated Filament Control (AFC Klipper Add-on) ↗](https://github.com/AFCProject/AFC-Klipper-Add-On). Lanes
loaded and unloaded, and a backup lane taking over, in notifications.
Lanes are named as in your AFC config (`mmu.afc.*`).

## Happy Hare

MMUs run by [Happy Hare ↗](https://github.com/moggieuk/Happy-Hare):
the Qidi Box, ERCF, Tradrack and others. Their slots (`mmu.happy_hare.*`),
the dryer in units that have one (drying done, humidity high), filament
changes during a print (**Filament change started / complete**), and
loads and unloads outside one (**Filament loaded / unloaded**).

## BMCU-Klipper

BMCUs run from Klipper by
[BMCU-Klipper ↗](https://github.com/jarczakpawel/BMCU-Klipper). A BMCU on
a Bambu Lab printer runs as an AMS: no plugin.
Each BMCU's channels in notifications' texts (`mmu.bmcu.*`): material,
colour, the tool each stands for (T4 and up on a Snapmaker U1), and
whether it's loaded or empty. Basic support: no BMCU notifications of
its own yet.

## Flashforge VDS

The Flashforge VDS filament dryer through
[ff-vds ↗](https://github.com/DIEHARDave/ff-vds): drying done, faults,
not responding, humidity high. Both chambers, A and B.

## HelixScreen

Pushraker's settings on the printer's touchscreen, with
[HelixScreen ↗](https://github.com/prestonbrown/helixscreen) 1.1.0 or
newer: which notifications are on, their priority, each destination on
or off, and a test.

1. Install the plugin.
2. Tick the printer in the plugin's ⚙️ (standalone), or in the printer's
   settings, **General › Add to HelixScreen**.
3. On the printer: **Settings › Plugins › Pushraker**.

First written by [DIEHARDave ↗](https://projects.die-hard.net).

## Third-party plugins

Paste a plugin's GitHub address under **Third-party plugins** and click
**Add**, or click **Upload .zip** and choose the plugin's file. Harnesses
are added the same way. Connectors are only Pushraker's own.

⚠️ A plugin runs inside Pushraker and can read everything Pushraker can,
including your destinations' passwords and tokens. Only add plugins you
trust.

Writing one: [Writing a plugin](writing-plugins.md).
