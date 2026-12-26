[Pushraker](../../README.md) › [Installation](../installation.md) › Flashforge AD5X, Adventurer 5M, Creator 5

# Flashforge AD5X, Adventurer 5M, Creator 5

This page explains what works on a Flashforge AD5X, Adventurer 5M or
Creator 5, and how to get Pushraker on it. Pushraker needs Klipper with
Moonraker, which these printers get from
[Zmod ↗](https://github.com/ghzserg/zmod) or Kiln OS, two alternative
firmwares for Flashforge printers. Zmod runs on all three models; Kiln
OS runs on the AD5X.

## Install

<a id="zmod-ad5x-adventurer-5m-creator-5"></a><a id="kiln-os-ad5x"></a><a id="other-ways"></a>

- **On the printer:** [the steps for this printer](../install-klipper.md#flashforge): as a plugin of Zmod or Kiln OS.
- **On another computer,** with nothing installed on the printer: see
  [Installing on another computer](../install-standalone.md).

Next, [get your first notification](../guide.md#setup).

## What works

The print job, progress, pre-print calibrations, bed cooled, errors, power
loss recovery, the model preview and the time left all work on all three
models. [Compare printers](../printers.md) has the full list.

- **Chamber temperature** notifications work on the Creator 5.
- With the [AFC plugin](../plugins.md#afc), Pushraker reports filament
  loaded and unloaded and the switch to a backup spool, and templates
  can show the unit's slots. AFC is Klipper software that runs
  multi-filament units.
- With the [Flashforge VDS plugin](../plugins.md#flashforge-vds),
  Pushraker reports on the VDS, Flashforge's filament dryer.

## What doesn't work

Error codes, manual calibrations and drivers running hot.

## Good to know

- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- Camera pictures need a camera that is set up in Moonraker.
- **Turn on light for pictures** (experimental) turns on the printer's
  own light while the camera takes a picture. It hasn't been tested on a
  Flashforge printer yet. See
  [Turn on light for pictures](../printer-settings.md#turn-on-light-for-pictures).
- On Zmod, the picture in the **Print cancelled** notification is taken
  before the printer parks only with Zmod 1.7.8 or newer. With an older
  Zmod, the picture is taken when Pushraker sees that the print was
  cancelled.
- On Zmod, power loss recovery only works when Pushraker is installed
  on the printer, not when it runs standalone.
- If you used diehard-pushraker before: its add-ons are now part of
  Pushraker. Your settings carry over, because Pushraker uses the same
  files in the same places.
