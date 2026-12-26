[Pushraker](../../README.md) › [Installation](../installation.md) › Other Klipper printers

# Other Klipper printers

Pushraker works on any printer that runs Klipper (the open-source
printer firmware) together with Moonraker (the program that lets other
software, such as Mainsail and Fluidd, talk to Klipper): for example a
Voron, or a printer on which you installed Klipper yourself. This page
explains what works on such a printer, and how to get Pushraker on it.

## Install

- **On the printer:** [the steps for this printer](../install-klipper.md#other-klipper-printers): with pip, or with one
  command.
- **On another computer,** with nothing installed on the printer: see
  [Installing on another computer](../install-standalone.md).

Next, [get your first notification](../guide.md#setup).

## What works

On any Klipper printer, Pushraker sends notifications about the print
job (started, paused, complete and so on), progress and errors, with
the model preview and the time left. These depend on what your printer has:

- **Camera pictures** need a camera that is set up in Moonraker, or a camera
  server on the printer.
- **Layer notifications** need layer information in the file. Turn on layer
  information in your slicer.
- **Chamber temperature** needs a chamber heater.
- **Driver running hot** needs stepper motor drivers that report their
  temperature (TMC2240 or TMC5160).
- **Filament loaded and unloaded, and a multi-material unit's slots,** need
  AFC or Happy Hare (programs that run such units) and the
  [plugin](../plugins.md#the-plugins) for it.
- **Not enough filament** needs [Spoolman](../notifications.md#spoolman), a
  program that keeps track of filament spools.

[Compare printers](../printers.md) has the full list, in the last column of
each table.

## What doesn't work

Error codes, manual calibrations, power loss recovery and **Turn on light
for pictures**. For these, Pushraker has to know the printer's model. You
can help to add yours: see
[Adding support for your printer](../adding-support.md).

## Good to know

<a id="pictures-before-the-printer-parks"></a>

**Pictures before the printer parks.** To get the **Print complete** and
**Print cancelled** pictures before the print head parks, add the
[print-end macros](../print-end-macros.md). Pushraker then makes
your own `PRINT_END` (or `END_PRINT`) and `CANCEL_PRINT` macros start
with them, without editing those macros. A printer whose slicer parks
the print head in its end G-code, with no such macro, needs
`_PUSHRAKER_PRINT_END` as the first line of that end G-code.

## Sections on other pages

- <a id="what-install-does"></a>[What is changed on the printer](../install-klipper.md#what-is-changed-on-the-printer)
- <a id="updating-and-removing"></a>[Updating](../install-klipper.md#updating) and [removing](../install-klipper.md#removing)
- <a id="the-settings-page-at-your-web-interfaces-address"></a>[The settings page at your web interface's address](../install-klipper.md#the-settings-page-at-your-web-interfaces-address)
- <a id="a-printer-without-internet-access"></a>[A printer without internet access](../install-klipper.md#a-printer-without-internet-access)
