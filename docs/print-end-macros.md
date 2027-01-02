[Pushraker](../README.md) › [Guide](guide.md) › Print-end macros

# Print-end macros

When a print finishes or is cancelled, most printers move the print head
away and park it. A camera mounted on the print head then no longer sees
the print, so the picture in the **Print complete** or **Print
cancelled** notification shows an empty corner of the printer.

Pushraker's print-end macros fix this. A macro is a named set of
commands in Klipper. With the macros, the printer tells Pushraker that
the print is ending, the nozzle lifts, and Pushraker takes the picture
before the print head parks.

The macros are optional, and only for printers that run Klipper. Printers
without Klipper (Bambu Lab, Elegoo Centauri, Prusa and Marlin printers, and
Anycubic Kobra printers in LAN mode) don't use macros. On a Bambu Lab
printer, one line in the slicer does the same: see
[Picture before the park](printers/bambu-lab.md#picture-before-the-park).
When Pushraker comes as part of a printer's firmware, its macros are built
in.

- [Add the macros](#add-the-macros)
  - [A printer without a PRINT_END macro](#a-printer-without-a-print_end-macro)
- [Keep them up to date](#keep-them-up-to-date)
- [Remove the macros](#remove-the-macros)
- [How Pushraker runs before your macros](#how-pushraker-runs-before-your-macros),
  and what changes in Mainsail's and Fluidd's macro lists

## Add the macros

Press **Add macros** on the printer's **General** tab. A window says first
what will change, and names the printer's macros that are concerned. Nothing
is left for you to do, and your own macros are not edited.

Adding the macros changes these things on the printer:

- It adds a file named `pushraker.cfg` to the printer's configuration
  folder. The file holds Pushraker's macros and is the same on every
  printer.
- It adds a file named `pushraker_wrap.conf` to the same folder. The
  file is written for your printer: it makes the printer's own
  `PRINT_END` (or `END_PRINT`) and `CANCEL_PRINT` macros start with
  Pushraker's step. [How this works](#how-pushraker-runs-before-your-macros)
  explains it.
- It adds two lines to `printer.cfg`: `[include pushraker.cf?]`, and
  `[include pushraker_wrap.con?]` as the last line. The lines are
  written this way so that Klipper still starts if a file is ever
  missing.
- Before it changes `printer.cfg`, it copies the file. The copy is in the
  same folder, and its name ends in `.pushraker-` and the date and time.
  Pushraker keeps the three newest copies.

If the printer's disk is almost full, Pushraker changes nothing and says
so. Delete old print files, timelapses or logs, then try again.

Klipper then restarts so that the macros take effect, unless the printer
is busy or a calibration is waiting to be saved. In that case the macros
take effect the next time Klipper restarts.

### A printer without a PRINT_END macro

On a printer that has no `PRINT_END` or `END_PRINT` macro, the slicer's
end G-code parks the print head itself, and Pushraker has no macro to run
before. The **General** tab says so. On such a printer, add
`_PUSHRAKER_PRINT_END` as the first line of the end G-code in your
slicer's printer settings.

## Keep them up to date

If the printer already has an older or newer version of the macros, the
tab shows which version the printer has and offers **Replace macros**.

With **Keep macros up to date** on, Pushraker checks the macros each time
it starts and replaces an older version by itself. While the printer
prints, Pushraker waits and tries again an hour later. The new macros take
effect when Klipper restarts. Pushraker restarts Klipper itself only when
nothing is lost by it: no heater is on, nothing is running, nothing was
printed since Klipper started, no calibration is waiting to be saved and
the bed isn't being leveled by hand. Otherwise the older
macros keep working until the next time Klipper restarts, for example
when you turn the printer on again. Macros that you edited are never
replaced.

If Klipper can't start with the new macros, Pushraker puts the older ones
back, restarts Klipper and sends a **Pushraker errors** notification.

The **Pushraker updates** notification says when macros were updated. If
you turn **Keep macros up to date** off, or edited the macros, it says
that newer ones are available, and so does the banner at the top of the
page.

Version 8 of the macros dropped the older names `_PRINT_END_NTFY`,
`_CANCEL_PRINT_NTFY` and `_NTFY_PAUSE_REASON`. If you added one of them to
your own macros or to your slicer's G-code, use `_PUSHRAKER_PRINT_END`,
`_PUSHRAKER_CANCEL_PRINT` or `_PUSHRAKER_PAUSE_REASON` instead. A line with
an older name does nothing anymore: Klipper shows "Unknown command" and
carries on.

Pushraker 0.5 beta 4 and older don't know version 8 of the macros. If more
than one Pushraker is connected to a printer, update all of them. If you
went back to an older Pushraker, press **Replace macros** there.

If the **General** tab says that the printer has older macros, press
**Replace macros**: the window says what changes.

## Remove the macros

**Remove macros**, on the same tab, empties `pushraker_wrap.conf`, so
that `PRINT_END` and `CANCEL_PRINT` are only your own macros again once
Klipper restarts. It replaces Pushraker's macros with ones that do
nothing, so your own macros that still call them keep working. The two
files and their lines in `printer.cfg` stay.

To delete the files and lines too, see
[Remove what Pushraker added to a printer, by hand](manage-printers.md#removing-by-hand).

## How Pushraker runs before your macros

Klipper lets one macro take over a command from another and still run
the original: this is Klipper's `rename_existing` setting, which many
printers already use for `CANCEL_PRINT`. The file `pushraker_wrap.conf`
uses it. For each of `PRINT_END`, `END_PRINT` and `CANCEL_PRINT` that
your printer has a macro for, the file has a short section. The section
takes over the command, runs Pushraker's step (the nozzle lifts and
Pushraker is told that the print is ending), and then runs your macro
with exactly what the command was called with. Your macro, its
variables and everything that it turns off work as before.

- Pushraker chooses the sections by the configuration that Klipper
  runs. Each time Klipper starts, Pushraker checks whether your macros
  are still the same ones, and writes the file again when they are not.
  This check is part of **Keep macros up to date**.
- A macro that already calls `_PUSHRAKER_PRINT_END` or
  `_PUSHRAKER_CANCEL_PRINT` itself gets no section. If you added these
  lines by hand with an earlier version of Pushraker, they keep working
  and you can leave them in. Each print is reported once.
- Mainsail's macro list leaves out every macro that takes over a command,
  and with it the macro of the same name. `PRINT_END` and `END_PRINT` are
  therefore no longer in that list. To run one, type its name in the
  console.
- Fluidd's macro list shows each section as a second entry, such as
  `print_end`. Running it is the same as running your macro. You can hide
  it in Fluidd's macro settings.
- If you delete or rename one of your macros that has a section, Klipper
  refuses to start and says "Existing command 'PRINT_END' not found in
  gcode_macro rename". Pushraker sees this, takes the section out,
  restarts Klipper and sends a **Pushraker errors** notification. If
  Pushraker isn't running at that moment, delete the line
  `[include pushraker_wrap.con?]` from `printer.cfg` and restart Klipper.
