[Pushraker](../README.md) › Guide

# Beginner's guide

Pushraker sends notifications about your 3D printer: when a print
starts, pauses or finishes, when something goes wrong, and more. This
guide explains how to set up Pushraker after
[installing](installation.md) it, and describes the main parts of its
settings page.

## In this guide

- **Start here:** [Setup](#setup) · [The settings page](#the-settings-page)
- **A printer's settings:** [Camera](#camera) ·
  [Time left and ETA](#time-left-and-eta) · [Muting](#muting) ·
  [Maintenance reminders](#maintenance-reminders) ·
  [Print cost](#print-cost) ·
  [Mainsail sidebar link](#mainsail-sidebar-link) ·
  [Print-end macros](#print-end-macros)
- **Standalone:** [Adding printers](#adding-printers) ·
  [Removing a printer](#removing-a-printer) ·
  [Address, port and password](#address-port-and-password)
- **Pushraker's settings:** [Do not disturb](#do-not-disturb) ·
  [Plugins](#plugins) ·
  [On the printer screen](#on-the-printer-screen-helixscreen) ·
  [Notification history](#notification-history) · [Backup](#backup) ·
  [Reset](#reset) · [Updates](#updates)
- **When something goes wrong:** [Troubleshooting](#troubleshooting) ·
  [Diagnostics](#diagnostics)
- [Other pages](#other-pages)

## Setup

Pushraker sends nothing until you have told it where notifications go
and turned notifications on.

1. Open Pushraker's settings page. Its address depends on how you
   installed Pushraker; the [installation](installation.md) page for
   your printer gives it.

   When Pushraker is installed on the printer, it may first ask which
   printer it is on, and show only the **Printer** tab. Check **Printer
   harness** (the part of Pushraker that knows your printer model) and
   **Name**, then press **Save & Apply**. Pushraker then offers the
   [print-end macros](#print-end-macros) and the plugins for the
   printer's hardware, and shows the rest of the menu.
2. Add a destination. A destination is a place notifications go: a push
   service on your phone, an email account or a webhook. Under
   **Destinations** in the menu, press **+ Add destination**, choose its
   **Type** and fill in its settings. [Destinations](destinations.md)
   explains each type. Press **Send Test** on the destination's tab to
   check that a notification arrives. The new destination starts with
   the notifications that are on by default.
3. On the printer's **General** tab, tick **Enable notifications**.
4. On the printer's **Stock notifications** tab, choose which
   notifications you want. In the **Send to** column, tick the
   destinations each notification goes to. When notifications are
   enabled and no notification goes to any destination, red text above
   **Save & Apply** says **No notifications chosen**; its **Choose**
   link opens this tab. Press **Edit** next to a
   notification to change its priority, its picture or its text.
   [Notifications](notifications.md) describes each notification.
5. Press **Save & Apply**. The changes take effect at once, even during
   a print.

To keep notifications quiet at night or on some days, add times on the
**Do not disturb** tab: [Do not disturb](#do-not-disturb).

## The settings page

The menu of the settings page has three parts.

- **Pushraker** holds the settings that apply to every printer:
  **General** (backup, notification history, Pushraker's own
  notifications, reset), **Plugins and harnesses**,
  [**Do not disturb**](#do-not-disturb), [**History**](#notification-history) and **About** (updates, logging
  and diagnostics). When Pushraker runs standalone, this part also has
  **Printers**, where you add printers, and
  [**Tailscale**](tailscale.md). When Pushraker is installed on the
  printer, a new install also has **Printer**, where you check which
  printer it is on.
- **Destinations** has one tab for each destination.
- **Printers** lists each printer, with the printer's own tabs:
  **General**, [**Buttons/links**](buttons-links.md), **Stock
  notifications** (the notifications that come with Pushraker) and
  **Custom notifications** (the ones you write). A custom notification
  can wait until something
  [has lasted for a while](templates.md#something-that-lasts-for-3-minutes),
  for example a pause of 10 minutes. To try out a notification before you
  rely on it, [set the conditions for its
  preview](templates.md#set-preview-conditions).

## Camera

Pushraker can attach a picture from the printer's camera to a
notification. **Default camera**, on the printer's **General** tab,
chooses the camera that notifications use unless a notification names
another one. Choose **None (no camera images)** to send no camera
pictures.

The list holds every camera Pushraker can take a picture from:

- the webcams set up in Moonraker (the program that lets other software
  talk to Klipper; Mainsail and Fluidd show the same webcams);
- the printer's own camera, on printers where Pushraker can read it
  directly: the Creality Hi, Bambu Lab printers, Elegoo Centauri
  printers, and the Anycubic Kobra 4 and Kobra X. Some of these printers
  need the [FFmpeg plugin](plugins.md#ffmpeg) for pictures;
  [the printer's own page](installation.md) says so;
- on a printer that runs Marlin, the webcams set up in OctoPrint (the
  program that Pushraker reaches the printer through);
- a camera server that Pushraker found running on the printer.

A webcam that only offers a web page, and no address for a single
picture, can't be used for notifications.

### Flip or rotate pictures

If a camera is mounted upside down or on its side, Fluidd, Mainsail and
OctoPrint can flip or rotate what it shows. Pushraker does the same with the
pictures in notifications, and in the notification editor. There is nothing
to set up.

**Flip or rotate pictures**, on the printer's **General** tab, is shown when
a camera of the printer is flipped or rotated in one of those programs.
Pushraker chooses **Yes** when the camera's pictures and its video come from
the same device. It chooses **No** when they come from different devices, or
when the picture's address already asks for a flipped or rotated picture,
because such a picture may already be the right way up. If a picture in a
notification is the wrong way up, choose the other one. The choice applies to
all of the printer's cameras that are flipped or rotated.

If Pushraker's own choice is **Yes** for one camera and **No** for another,
the list also has **Automatic**, which keeps it that way.

The printer's own camera, where Pushraker reads it directly (the Creality
Hi, for example), is never flipped or rotated.

If the program that changes pictures (Pillow) isn't installed, or the printer
is short of memory, Pushraker only adds a note to the picture that says which
way up it is. Most apps follow the note. An app that doesn't shows the
picture as the camera took it.

### Turn on light for pictures

A picture taken in the dark with the printer's light off is black. With
**Turn on light for pictures**, on the printer's **General** tab, set to
**Yes**, Pushraker turns the printer's light up to 100% while the printer's
camera takes a picture for a notification. Then the light goes back to how
it was: off, or at the brightness it had. If somebody changes the light in
the meantime, Pushraker leaves it as they set it.

For the picture of a completed print, the light goes on about half a minute
before the print ends. It goes back to how it was when the printer has
finished its own steps at the end of the print, such as parking and unloading.

The setting is shown only for a printer whose light Pushraker can control:

| Printer | The light |
|---|---|
| Snapmaker U1 | The light inside the printer |
| Creality Hi (experimental) | The printer's own light |
| Qidi Q2 (experimental) | The light inside the printer |
| Flashforge AD5X, Adventurer 5M, Creator 5 (experimental) | The printer's own light |
| FLSUN T1, T1 Pro (experimental) | The printer's own light |
| Elegoo Neptune 4 Pro, Plus, Max with OpenNept4une (experimental) | The light on the frame |
| Elegoo Centauri Carbon, Centauri, Centauri Carbon 2, Centauri 2 (experimental) | The printer's own light, if the printer reports one |
| Bambu Lab printers (experimental) | The printer's own light. The H2 series has two, and both are used |
| Anycubic Kobra 4, Kobra X, Kobra 3, but not the Kobra 3 V2 or Kobra 3 Max (experimental) | The light at the camera |
| Anycubic Kobra S1, S1 Max (experimental) | The light inside the printer |

Experimental means that Pushraker was given the way to control this light
from public descriptions of the printer, or from the printer's own
configuration, and that the setting hasn't been tested on a real printer of
that kind yet. If the light doesn't go on, or doesn't go back to how it was,
set the setting to **No**, and please
[tell us](adding-support.md).

Any other printer doesn't show the setting, even if it has a light. For each
printer, someone has to add which light to use and how to control it to
Pushraker's support for that printer: Pushraker doesn't guess from a light's
name.

On most of these printers, the light can only be turned on and off.

The light's power supply must be able to run the light at full brightness.
This matters for LED strips that you added yourself and that are powered by the printer's control board:
when a strip draws more than the board can supply, the print can fail.

If the printer refuses to change the light or doesn't answer, the picture is
sent without the light. After a printer didn't answer, Pushraker can take the
pictures of the next ten minutes without asking for the light again, so that
notifications don't arrive late.

On a printer whose light is controlled by Klipper (the Snapmaker U1, Qidi Q2,
Flashforge, FLSUN and Neptune 4 printers), the light can't change while the printer is
heating up, homing or running a macro. A notification sent at such a moment
has a picture without the light. This includes the picture of a cancelled
print, unless the light was already on.

With an MMU (such as AFC) on one of these printers, the light may not behave predictably during
filament swaps, due to Klipper's limitations.

## Time left and ETA

Notifications can show how much print time is left, and the time the
print is expected to finish (the ETA). There are several ways to
estimate the time left, and none is right for every print. **Print time
remaining estimation method**, on the printer's **General** tab, chooses
the method. The default depends on the printer.

| Method | How the time left is worked out | Notes |
|---|---|---|
| Blend | The slicer's estimate at first, then mixed more and more with the pace of the print so far | The most accurate on tested prints |
| Slicer | The slicer's estimate minus the time printed | Runs early by the length of the start routine (heating, homing, calibrations) |
| Slicer from first layer | The slicer's estimate minus the time printed since layer 1 | The start routine doesn't count |
| File | The time printed so far, divided by how far through the file the print is | Unreliable early in a print, good late |
| Filament | The pace so far, by filament used | |
| M73 | The time-left markers the slicer writes into the file (`M73` commands) | Written by PrusaSlicer, OrcaSlicer and slicers based on them. A file without markers uses Blend |
| Snapmaker (Snapmaker U1 only) | The time the touchscreen shows | Drifts on slow prints |

- The ETA is given in the time zone chosen under **Time zone** on the
  same tab.
- A [template](templates.md) can use any method, whichever is chosen:
  for example, `job.time.remaining.blend`.
- **Pushraker learns from your prints.** Before printing begins, the ETA
  allows for the time your printer takes to heat up, home and calibrate.
  Pushraker measures that time on each print. The ETA of the next print that
  starts alike (the same calibrations, and a bed that has about as far to
  heat) goes by your printer's own time. After two such prints, it goes by
  their average. From three on, it goes by the middle one of the last five,
  so that one odd print doesn't change it. There is nothing to set. A
  print that is paused or canceled before its first layer isn't counted,
  nor is one that waits for a warm chamber.
  Printers without Klipper (Bambu Lab, for example) aren't adjusted like
  this: the time left they report can include the preparation already.

### Planned pauses

A slicer can write a pause into the print job, for example to change the
filament or to insert magnets. **Print started** tells you about when the
first pause comes, for example "First planned pause: ~14:45", and **Print
resumed** tells you when the next one comes. The times need your time
zone, on the printer's **General** tab, as the ETA does.

A pause that you miss leaves the printer waiting. Pushraker can keep
reminding you: open **Print paused** on the printer's **Stock
notifications** tab and choose a time under **Repeat until dealt with**.
See [Repeat until dealt with](notifications.md#repeat-until-dealt-with).
A [Stop reminding](#stop-reminding) button can end the repeats.

## Muting

Pushraker can stay quiet about one print, or about one kind of fault,
without turning any notification off. It can also stop the repeats of one
notification.

### Mute this print

**Mute this print** stops the notifications about the print that is
running. Faults still arrive: errors, warnings, shutdowns, **Disk almost
full**, **Power loss recovery**, **Possible print failure**, a hot stepper driver, a chamber
or dryer heating fault, and a lost connection.
Pushraker's own notifications (its errors and updates) and notifications
from an [incoming webhook](incoming.md#incoming-webhooks) also still
arrive. The print's own end (Print complete or Print cancelled, and Bed
cooled) is the last thing that isn't sent. The next print is not muted.

There are two places to mute a print:

- On the printer's **General** tab, while the printer prints, a line
  under **Enable notifications** names the print. Press **Mute this
  print**. The same line then reads "This print is muted", and its
  button is **Unmute**.
- The notifications about a running print have a **Mute this print**
  button, the third one, unless you chose another button there. It opens
  a small Pushraker page, and nothing is muted yet: press **Mute this
  print** on the page to mute, and **Unmute** on the same page to undo
  it. You can also choose it for another of the three buttons, on the
  printer's [Buttons/links](buttons-links.md#choosing-the-buttons) tab
  or in the notification's editor. The link works only for the print the
  notification was about, and it works without logging in (standalone
  with a password).

A muted print stays muted when Pushraker or the printer restarts.
[Notification history](#notification-history) marks the first
notification of each kind that a muted print held back as **Muted**.

Another program, for example Home Assistant or a phone shortcut, can
mute and unmute the running print. On a printer, send `POST
http://<printer>:7125/server/pushraker/mute` with the JSON body
`{"mute": true}` (or `false`); `GET` on the same address answers whether
a print is running and whether it is muted. With standalone, send the
same request to
`http://<Pushraker's address>:<port>/p/<printer id>/server/pushraker/mute`
(it needs the login when a password is set). `<printer id>` is the part
after `/p/` in the address of that printer's settings page.

When a standalone Pushraker watches a Klipper printer, the other program
can also send the request to the printer's Moonraker, which passes it on to
Pushraker. To find the name to send it to, open
`http://<printer>:7125/server/extensions/list` and look for the one that
starts with `pushraker-`. Then send `POST
http://<printer>:7125/server/extensions/request` with the JSON body
`{"agent": "<the name>", "method": "post_mute", "arguments": {"mute": true}}`.

### Stop reminding

**Print paused**, **Error** and **Klipper shutdown** can be
[repeated until dealt with](notifications.md#repeat-until-dealt-with),
and **Maintenance due** can be
[repeated](notifications.md#maintenance-due) until the job is done. A
**Stop reminding** button on these notifications ends the repeats once
you know about it.

While **Print paused** is set to be repeated, its third button is **Stop
reminding** in place of **Mute this print**, unless you chose another
button there. An error keeps its **Error page** button, and
**Maintenance due** its list of jobs, so for these open the
notification's editor and choose **Stop reminding (when repeated)** for
one of the three buttons. The button is on a notification only while the
notification is set to be repeated. It opens a small Pushraker page. Press **Stop reminding** there, and **Remind me
again** on the same page to undo it.

- Only the repeats of that one pause, error or maintenance job stop. The
  next one is sent and repeated as before, and so is another error that
  comes during the same pause.
- The printer isn't touched: a paused print stays paused.
- The link works until the pause, error or job is dealt with.

As with **Mute this print**, opening the link changes nothing by itself,
and the page works without logging in.

### Mute error codes

Some printers give faults a code: the Snapmaker U1, Bambu Lab printers,
Anycubic Kobra printers, and Elegoo's Centauri Carbon 2 and Centauri 2.
On these printers the **General** tab has **Mute error codes**, under **Print time remaining estimation method**. Enter the
codes of the faults you don't want to hear about, separated by commas,
then press **Save & Apply**.

- A fault with a muted code sends no Error or Warning notification.
- A print that pauses, fails or is cancelled because of that fault is
  still reported, and the notification names the code.
- Write a code the way you see it. A Snapmaker U1 code looks like
  `0002-0532-0000-0002`. A Bambu Lab code can be written
  `HMS_0300_0100_0001_0007`, `0300-0100-0001-0007` or, for the short
  codes on the printer's screen, `0300_400C`. An Anycubic Kobra code
  has five digits, for example `11518`. A code of a Centauri Carbon 2 or
  Centauri 2 has three or four, for example `1243`. Something that isn't a
  code is refused when you save, and the page says which entry it was.
- To find a code, open the fault's notification in
  [Notification history](#notification-history): **Error code** shows
  the code, and **Copy** copies it.

## Maintenance reminders

A printer needs some jobs done now and then, such as greasing its rails. On a
printer's **General** tab, **Maintenance reminders** is your own list of these
jobs, each with how often it is due. When a job is due, Pushraker sends the
[Maintenance due](notifications.md#maintenance-due) notification, at least 10
minutes after a print has ended. It can be
[repeated](notifications.md#maintenance-due) every so many days until the job is
done: set **Repeat** under **Maintenance due**, on the printer's **Stock
notifications** tab.

To add a job, press **+ Add reminder** and fill in:

- **Job:** what has to be done. The drop-down has common jobs, such as
  "Grease the rails" and "Tighten the belts". For a job that isn't in it,
  choose **Other…**, the last line: the drop-down becomes a text box. The
  arrow at the end of the text box brings the list back.
- **Every:** how often, in hours of printing. The printer's or the part's
  manual usually says.
- **Since last done (optional):** the hours the printer has already printed
  since the job was last done, if you know them. Left empty, the job's count
  starts at 0.

Then press **Add** and **Save & Apply**. The list shows the job's count, for
example "120 of 300 hours". To correct a count later, press **Edit** and fill in
**Since last done**. If you leave it empty there, the count stays as it is.

When you have done a job, press **Done** beside it: its count starts over at
once, without Save & Apply. If you pressed the wrong one, press **Undo**. Undo
is shown for a week, and what was printed in the meantime stays on the count.

**How the hours are counted.** All print jobs count, cancelled ones too. The time
a print is paused doesn't. Counting starts when you add the first reminder. On
a Klipper printer, prints made while Pushraker wasn't running are added from the
printer's job history; clearing that history changes nothing. Bambu Lab,
Elegoo Centauri, Prusa and Marlin printers, and Anycubic Kobra printers in
LAN mode, don't give Pushraker their job history, so on these printers the
prints made while Pushraker isn't running aren't counted.

A [backup](#backup) holds the list and the counts. When you restore it on a new
installation of Pushraker, the counts go on from the ones in the backup. On
another model of printer, or on a printer of another name that already has
counts of its own, they start from 0. If the backup is from a printer of
another name or model, the restore says which it did.

## Print cost

Pushraker can work out what a print cost. The standard notifications don't
say it; add it to a text of your own. For example, open **Print complete**
in the notification editor and add this line to its contents:

```
Cost: {{ event.cost_text }}
```

The notification then says "Cost: 4.20 €". `event.cost_text` and the plain
number `event.cost` are for **Print complete** and **Print cancelled**. In
a custom notification and its condition, use `job.cost`, the cost of the
print so far, for example `job.cost > 10`. [All values](values.md) lists
the others.

The prices are on a printer's **General** tab, under **Print cost**: press
**Enter prices**, fill in what you need, then press **Save & Apply**.

The cost is that of the filament the print really used, so a cancelled
print costs only what was printed. With several filaments, each is counted
at its own price. The price of a filament is the first of these that is
known:

1. The price of its spool in Spoolman (a program that keeps track of
   filament spools), or of the spool's filament there. Pushraker has to
   know which spool is in use, as for
   [Spool running low](notifications.md#spoolman).
2. The price you enter under **Filament price per kg**. Write the material
   as your slicer does: a price for PLA isn't used for PLA-CF. **Any
   other** is the price of every material that isn't in the list. When you
   fill it in, the price in the file is never used.
3. The price in the printed file. OrcaSlicer, PrusaSlicer, Bambu Studio and
   Creality Print write the price per kilogram from their filament settings
   into every file. Many of the filament profiles that come with these
   slicers have a price already: check that it is what you pay. Cura
   writes the cost only when its start G-code has the line
   `; filament cost = {filament_cost}`. The price in PrusaSlicer's
   `.bgcode` files can't be read.

If the price of one of the filaments isn't known, the cost is empty, and a
text that uses it says "n/a" there.

Printers without Klipper, such as Bambu Lab printers, don't say how much
filament was used. There, the cost of a completed print is that of the
filament the slicer planned. While a print runs, and when it is cancelled,
the cost is empty.

**Currency** is written with the cost. Enter the currency that your prices
in Spoolman and in your slicer are in: Pushraker doesn't convert them. If
you leave it empty, the currency chosen in Spoolman is used.

To count electricity too, enter the printer's **Average power** in watts,
which a plug with a power meter shows, and the **Electricity price per
kWh**. Electricity is counted for the print time that **Print complete**
gives, without the time for heating up and for pauses.

### What the week's prints cost

A custom notification can say once a week what the printer's prints cost.
Press **Load example** on the **Custom notifications** tab and choose
**Every Sunday: what the week's prints cost**. It adds up every print that
ended in the last 7 days, canceled and failed ones too. The amount is only
right when the prices above are filled in accurately. Pushraker starts
counting when you save the notification, so the first week can be
incomplete. Prints whose cost isn't known are left out, and the
notification says how many there were.

## Mainsail sidebar link

Mainsail is one of the web interfaces for Klipper printers. Pushraker
can add a **Push notifications** link to Mainsail's sidebar, which opens
Pushraker's settings page. Set **Mainsail sidebar link**, on the
printer's **General** tab, to **Shown**.

- When Pushraker runs standalone, the link needs to know where Pushraker
  is. Set **Address** under **Pushraker › General** first.
- Fluidd, the other common web interface, has no custom sidebar links.

## Print-end macros

When a print finishes or is cancelled, most printers move the print head
away and park it. A camera mounted on the print head then no longer sees
the print, so the picture in the **Print complete** or **Print
cancelled** notification shows an empty corner of the printer.

Pushraker's print-end macros fix this. A macro is a named set of
commands in Klipper. With the macros, the printer tells Pushraker that
the print is ending, the nozzle lifts, and Pushraker takes the picture
before the print head parks.

The macros are optional. To add them, press **Add macros** on the
printer's **General** tab. A window says first what will change, and
names the printer's macros that are concerned. Adding the macros changes
these things on the printer:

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

Nothing is left for you to do, and your own macros are not edited.

On a printer that has no `PRINT_END` or `END_PRINT` macro, the slicer's
end G-code parks the print head itself, and Pushraker has no macro to run
before. The **General** tab says so. On such a printer, add
`_PUSHRAKER_PRINT_END` as the first line of the end G-code in your
slicer's printer settings.

### How Pushraker runs before your macros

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

The older names of the macros, `_PRINT_END_NTFY` and
`_CANCEL_PRINT_NTFY`, still work. If the **General** tab says that the
printer has older macros, press **Replace macros**: the window says what
changes.

**Remove macros**, on the same tab, empties `pushraker_wrap.conf`, so
that `PRINT_END` and `CANCEL_PRINT` are only your own macros again once
Klipper restarts. It replaces Pushraker's macros with ones that do
nothing, so your own macros that still call them keep working. The two
files and their lines in `printer.cfg` stay.
To remove the macros by hand, see [Removing a printer](#removing-a-printer).

If the printer already has an older or newer version of the macros, the
tab shows which version the printer has and offers **Replace macros**.

With **Keep macros up to date** on, Pushraker checks the macros each time
it starts and replaces an older version by itself. While the printer
prints, Pushraker waits and tries again an hour later. The new macros take
effect when Klipper restarts. Pushraker restarts Klipper itself only when
nothing is lost by it: no heater is on, no axis is homed, nothing is
running and no calibration is waiting to be saved. Otherwise the older
macros keep working until the next time Klipper restarts, for example
when you turn the printer on again. Macros that you edited are never
replaced.

If Klipper can't start with the new macros, Pushraker puts the older ones
back, restarts Klipper and sends a **Pushraker errors** notification.

The **Pushraker updates** notification says when macros were updated. If
you turn **Keep macros up to date** off, or edited the macros, it says
that newer ones are available, and so does the banner at the top of the
page.

When Pushraker comes as part of a printer's firmware, its macros are
built in. Bambu Lab, Elegoo Centauri, Prusa and Marlin printers, and Anycubic
Kobra printers in LAN mode, don't use macros.

## Standalone (off the printer)

Standalone means that Pushraker runs on another computer and watches
one printer or several over your network. Nothing is installed on the
printers. [Installing Pushraker standalone](install-standalone.md) has
the steps.

### Adding printers

Add printers under **Pushraker › Printers** (standalone only).
[Adding your printers](install-standalone.md#adding-your-printers) has
the steps. Each printer gets its own tabs in the menu, and all printers
share the destinations.

### Changing a printer's access code, key or password

A Bambu Lab printer, a Centauri Carbon 2 or a Centauri 2 has an access
code, a Prusa printer has a password, and OctoPrint has an API key. Some
Klipper printers have an API key or a password too. When it changes,
Pushraker can't connect to the printer any more. To connect again:

1. Open the printer's **General** tab in Pushraker (standalone only).
2. Type the new access code, key or password in its box. The box is
   empty even though one is saved, because Pushraker never shows it.
3. Press **Save & Apply**. The window says **Connected**, or why the
   printer refused what you typed. A refused one isn't saved.

The printer keeps all its settings.

<a id="removing-by-hand"></a>

### Removing a printer

When you remove a printer from Pushraker (standalone), Pushraker also
removes what it added to that printer. If the printer can't be reached
at that moment, those things stay on the printer.

You can also remove everything yourself. The files that Pushraker puts on
a printer say at their top how to remove them, and the same steps are
below. Do them while nothing is printing. Mainsail and Fluidd, the
printer's web pages, show the files in steps 1 to 4 of the first list.

**What Pushraker adds to a printer**, whether it runs on the printer or on
another computer:

1. If Pushraker runs on another computer, remove the printer there first.
   A Pushraker that is still connected can put its files back.
2. In your own macros and in your slicer's G-code, delete every line that
   starts with `_PUSHRAKER_`. Lines that you added with an older version
   of Pushraker are named `_PRINT_END_NTFY`, `_CANCEL_PRINT_NTFY` and
   `_NTFY_PAUSE_REASON`. Do this before the next steps: a macro that calls
   a command that no longer exists may stop there.
3. In `printer.cfg`, delete the line `[include pushraker.cf?]` (or
   `[include pushraker.cfg]`), the line `[include pushraker_wrap.con?]` (or
   `[include pushraker_wrap.conf]`), and the comments right above them.
4. Delete the files `pushraker.cfg` and `pushraker_wrap.conf`, and the
   copies of `printer.cfg` from before each change, whose names begin with
   `printer.cfg.pushraker-`. On some printers Klipper doesn't start when a
   file is missing that `printer.cfg` still includes, so do step 3 first.
5. Restart Klipper.
6. For the link in Mainsail's sidebar, open the file `.theme/navi.json` and
   delete the entry titled "Push notifications".
7. For the page on HelixScreen, delete the folder
   `helixscreen/plugins/pushraker` and restart HelixScreen.

**Pushraker itself**, when it is installed on the printer. The simplest way
is to run the command that installed it again, with `--uninstall --purge`
after it. With pip, run `python -m pushraker uninstall --purge` with
Moonraker's Python, then `pip uninstall pushraker`. To do it by hand:

1. In `moonraker.conf`, delete the section `[pushraker]`, up to the next
   line in square brackets.
2. Delete the file `pushraker.py` in the folder `components` of Moonraker,
   the program that Pushraker runs in.
3. Beside `moonraker.conf`, delete every file whose name begins with
   `pushraker` or ends in `.bak-pushraker`.
4. In the folder `printer_data`, delete every file and folder whose name
   begins with `pushraker`. Do the same in its folder `logs`.
5. Delete the folder `pushraker-install`. If you used pip, run
   `pip uninstall pushraker` instead, and delete the folder
   `pushraker.before` in the folder `site-packages`, if there is one.
6. If there is a file `pushraker-page.conf` in one of the folders of
   `/etc/nginx`, delete it and restart nginx, the printer's web server.
7. Restart Moonraker.

If Pushraker came with the printer's firmware or with a plugin for it
(Zmod, Kiln OS, Bespok3d), turn it off or uninstall it there first. Then
delete `pushraker.conf`, `pushraker.secrets` and the folder `pushraker`
as above.

### Address, port and password

These three settings are under **Pushraker › General** (standalone
only).

- **Address** is the address you open Pushraker with, without the port.
  Pushraker uses it for links that lead back to Pushraker, such as the
  Mainsail sidebar link. A name entered as the address can also be used to
  open Pushraker (see
  [Opening Pushraker by a name of your own](#opening-pushraker-by-a-name-of-your-own)).
- **Port** is the port of Pushraker's settings page, 4665 unless you
  change it. When Pushraker runs in Docker, the port is set by the
  `docker run` command instead
  (see [With Docker](install-standalone.md#with-docker)).
- **Password** protects Pushraker's settings page. No password is asked
  for until you tick **Use a password** and enter one. **Log out** signs
  out every browser. After 5 wrong passwords in a row from one network
  address, each further login from that address is held back a little
  longer (5 seconds at most), until the right password is entered. If you
  open Pushraker through a reverse proxy, set
  [`trusted_proxies`](install-standalone.md#settings-set-by-hand):
  otherwise everyone who comes through the proxy counts as one address.

## Do not disturb

Do not disturb makes Pushraker quieter: on a schedule, for example every
night, or whenever you turn it on, for example for a film. It is on the
**Do not disturb** tab under **Pushraker** in the settings page's menu,
and can apply to every notification, or only to some destinations or
printers.

Press **➕ Add new**. A **name** is optional. Under **Starts**, choose:

- **When I turn it on.** Do not disturb begins when you turn its switch
  on. It lasts for the number of hours that you set, or **Until I turn it
  off**. While it is on, the line under its name shows until when and how
  much time is left. When the time is over, the switch goes off, and
  everything you set stays for the next time.
- **On a schedule.** Do not disturb begins by itself on the days and at
  the time that you choose. Turning its switch off stops the schedule
  without deleting it.

**The switch works immediately**, without **Save & Apply**. Pushraker
remembers it, so you can close the page or restart Pushraker. Everything
else on the tab needs **Save & Apply**. If you use the switch while its
settings have unsaved changes, those are saved with it.

Press a name to open or close its settings. For a schedule:

- **The days of the week.** A blue day is chosen.
- **The time of day**, from one time to another, or **All day**. When
  the second time is earlier than the first, for example from 22:00 to
  07:00, the times run into the next day, and the days chosen are the
  days on which they start: with Friday chosen, Do not disturb lasts
  from Friday 22:00 to Saturday 07:00.

For both:

- **What it does:**
  - **Lower the priority by 1** sends each notification one priority
    lower, for example Default instead of High. With a larger number, up
    to 4, it is that many priorities lower. A notification's
    template can set its own priority; that priority is then the one
    lowered. A notification at the lowest priority stays there and is
    still sent. Each service has its own priorities, so one step is the
    next priority that arrives differently on that service. On Pushover,
    High and Max both become normal priority. On Telegram, a
    notification with a sound arrives without one. On Discord, a
    notification with a mention arrives without the mention, and one
    with a sound arrives silently. Email, webhooks, Signal
    and **Other** have no priority and aren't changed.
  - **Only faults and errors** sends only the notifications that report
    a problem: **Error**, **Warning**, **Klipper shutdown**, **Power
    loss recovery**, **Driver running hot**, **Disk almost full**,
    **Possible print failure**, **Chamber heating faults**,
    **Dryer faults**, connection lost and **Pushraker errors**. A custom
    notification or an incoming notification is sent only when its
    priority is Max.
  - **Send nothing** sends nothing at all. The other two boxes can be
    ticked together; this box replaces them.
- **What it applies to:**
  - Under **Destinations**, **All destinations** includes every
    destination, also one that you add later. Clear it to choose the
    destinations yourself.
  - Under **Printers**, **All printers** includes the notifications of
    every printer, and Pushraker's own: Pushraker errors, updates, new
    hardware and diagnostics. Clear it to choose the printers yourself;
    **Pushraker** in the list stands for Pushraker's own notifications.
    With a single printer, the list is one checkbox, **Pushraker's own
    notifications**.

Then press **Save & Apply**. Do not disturb applies to a notification when
both its destination and its printer are included. Red text under a name
says when it does nothing, for example because its only destination
was removed.

You can add up to 8, for example one that lowers the priority every night
and one that sends nothing for the next two hours. The ones that you turn
on yourself are listed first. The order changes nothing: where two
overlap, both apply; if both lower the priority, the larger number
counts.

- A notification that isn't sent because of Do not disturb is never
  sent later, with a few exceptions: one repeat of
  [Repeat until dealt with](notifications.md#repeat-until-dealt-with),
  **Maintenance due**, and notifications about updates, which are sent at
  the next check for updates. [Notification history](#notification-history)
  shows it with **Not sent: Do not disturb** beside the destination.
- A schedule's times are in the time zone of the printer that the notification is
  about, which is **Time zone** on the printer's **General** tab, and
  follow the clock when it changes for summer time.
- While Do not disturb is on, a crescent moon stands beside the name of
  each printer and each destination that it applies to in the settings
  page's menu. Hovering over the moon shows until when. Pressing the moon
  opens the **Do not disturb** tab.
- A destination's tab shows the schedules that apply to it, and what is on now, with a link to
  the **Do not disturb** tab.
- A [backup](#backup) that includes the destinations includes Do
  not disturb. Restoring the destinations replaces it, and **Reset** of
  the destinations removes it. One that you turn on yourself is off after
  a restore.
- **Send Test** is always sent. When Do not disturb applies at that
  moment, the test's window says so.
- When a notification's template chooses its destinations, Do not
  disturb still applies to each of them.

## Plugins

A plugin lets Pushraker work with extra hardware or software on a
printer: a multi-material unit (a unit that feeds several filaments to
a printer), a filament dryer, or a touchscreen app. A harness is the
part of Pushraker that knows one printer model; the harness for your
printer is installed with the printer.

[Plugins and harnesses](plugins.md) explains how to install, update and
remove plugins, and describes each one.

## On the printer screen (HelixScreen)

HelixScreen is a touchscreen app for Klipper printers. With Pushraker's
HelixScreen plugin, Pushraker's main settings can be changed on the
printer's touchscreen. See
[Plugins and harnesses › HelixScreen](plugins.md#helixscreen).

## Notification history

Pushraker keeps a record of the notifications it sent, so you can check
what was sent, what it looked like, and whether it arrived. The history
is kept on the printer (standalone: on the computer Pushraker runs on)
and is never sent anywhere.

### The History tab

**Pushraker › History** lists the notifications sent, newest first:
every printer's notifications, Pushraker's own (the system
notifications), and test notifications. Each entry names the printer it
belongs to. **Filter** narrows the list to **System notifications** or
to one printer.

- Click a notification to see it as each destination received it. **Sent
  to** lists, for each destination, whether the notification arrived,
  how many attempts it took, and when.
- A notification that came from G-code or from an incoming webhook says
  so at the top, and shows what Pushraker received.
  ([Incoming notifications](incoming.md) explains both.)
- ⚠️ on a notification means that at least one destination didn't
  receive it.
- **Muted** on a notification means that it wasn't sent because its
  print was muted, and **Code muted** that its error code is in
  [Mute error codes](#mute-error-codes).
- A fault's notification shows its **Error code**, with a **Copy**
  button.
- **Clear history** deletes notifications from the history. It asks
  whose to delete: all of them, the system notifications, or the
  printers you tick. The notifications are deleted at once, after a
  short countdown.
- **Refresh** loads the list again.

### How much is kept

**Pushraker › General › Notification history** sets how much history
Pushraker keeps.

- **Keep** sets how many notifications are kept for each printer, and
  how many megabytes they may take. Whichever limit is reached first
  applies, and the oldest notifications are deleted first. The space the
  history takes at the moment is shown beside the fields.
- Setting **Keep** to 0 turns the history off.
- When Pushraker is installed on a printer, it keeps 27 notifications
  and 5 MB unless you change that, and at most 500 notifications and
  200 MB. Standalone, it keeps 50 notifications and 5 MB for each
  printer unless you change that, with no upper limit.
- The new numbers are saved with **Save & Apply**. If a smaller number
  would delete notifications already kept, red text says how many.
- With the history off, Pushraker's log still records when each
  notification was sent and to which destination, but not what it said.

To keep no history for one printer, clear **Enable notification
history** on that printer's **General** tab. That printer's
notifications are deleted when you press **Save & Apply**, and no more
are kept. System notifications are kept whatever this setting says.

### When the disk is almost full

When little room is left on the disk Pushraker writes to (the printer's
own; standalone, the disk of the computer Pushraker runs on), Pushraker
stops writing what can wait. Notifications are still sent, with their
pictures. Red text above the **Save & Apply** button says how much room is
left, and the notification
[Disk almost full](notifications.md#disk-almost-full) tells you once.

Until there is room again:

- No notifications are added to the history, and Pushraker's log isn't
  written.
- Plugins, updates, Pushraker's macros and diagnostics files have to wait.
  Pressing their button says so.
- On a printer, Pushraker deletes files of its own to make room, and then
  the oldest notifications in its history. The newest five always stay.
  Your G-code files, timelapses and other files are never deleted.
- Settings can still be saved until the disk is completely full. Then
  Pushraker says that nothing was saved. What you typed stays on the page,
  so you can delete some files and press **Save & Apply** again.

## Backup

A backup is a file that holds Pushraker's settings, so you can restore
them later or move them to another install. To make one, press **Backup
▾** under **Pushraker › General**, then tick what the backup should
hold:

- **General:** the notification history size, debug logging, update
  checks, and the system notifications.
- **Address and port** and **Tailscale** (standalone only): where
  Pushraker is reached, the Tailscale site number, and the printers
  chosen for remote access.
- **Destinations:** every destination, without tokens and passwords.
- **Plugins and harnesses:** which are installed, their versions, and
  the printers each plugin was added to. A plugin that was uploaded as a
  file isn't in the backup; the backup window names it.
- For each printer: **General settings** (including the names of its
  incoming webhooks), **Buttons/links**, **Stock notifications**,
  **Custom notifications**, and where the printer is (its address and
  harness).

Then choose **Download**, **Send by push** or **Send by email**.

Three things are never in a backup: the notification history itself, the
macros on a printer, and the secrets of your destinations.

⚠️ A destination's tokens, passwords and webhook address are never
written to a backup. The addresses of your own buttons are included as
typed, with any password in them. A topic on the public ntfy.sh server
is written to it, and on that server the topic is all anyone needs to
read your notifications. Treat a backup that holds either with care.

If you leave **Destinations** out, the backup holds nothing about
destinations at all: not which destinations each notification goes to,
and not the topics or recipients.

### Restoring a backup

Press **Restore / Import…** under **Pushraker › General** and choose a
backup file. The restore window asks which printer each printer in the
backup should be restored onto. The restore happens at once, after a
short countdown. If the page has unsaved changes, save or discard them
first.

- **Tokens and passwords** stay as they are in this install.
- **Destinations** in the backup are matched to the destinations in this
  install by type and name. A backup from another install is therefore
  restored onto the right destinations: each notification goes where it
  went before, with its topics and recipients.
- **A destination with no match** is added, but isn't sent to until you
  enter its token or password.
- **A backup without destinations** leaves each notification going where
  it goes now.
- **A backup from another printer model** can be restored. The window
  shows a warning first.
- **Settings the backup doesn't mention:** a backup holds only what
  differs from Pushraker's defaults. A setting that was at its default when
  the backup was made goes back to its default. A setting that didn't exist
  in the version of Pushraker that made the backup stays as it is.
- **Don't restore** leaves a printer as it is.
- **Create new printer** (standalone only) adds the printer again at the
  address in the backup, then restores onto it. If a printer with the
  same name exists, the new printer gets a number after its name. For a
  Bambu Lab printer, the window asks for the printer's access code,
  which isn't in a backup.
- **Incoming webhooks** that don't exist in this install are created
  again with new addresses, because their keys aren't in a backup. Give
  the new addresses to the programs that use them.
- **Plugins and harnesses** are installed again at their newest
  versions. One that the backup holds at an earlier version
  ([Going back to an earlier version](plugins.md#going-back-to-an-earlier-version))
  is restored at that version. Third-party plugins are downloaded from
  their own addresses again, at your own risk as when you first added
  them. A plugin that was uploaded as a file has to be uploaded again.
  The HelixScreen plugin is installed in Pushraker again; add it to each
  printer's screen from the plugin's **Settings**.
- **Tailscale:** the site number and the chosen printers are restored.
  The window asks separately whether to **Advertise the routes**,
  because that changes what this computer advertises to your Tailscale
  network. Where Pushraker can't reach this computer's Tailscale (in
  Docker on a Mac, for example), the option is greyed out. See
  [Tailscale](tailscale.md).
- **Address and port** is ticked only when the address in the backup is
  this install's address.

Standalone, a backup can be restored before any printer is added. Press
**Restore…** under **Pushraker › General**. The same window opens, with
every printer set to **Create new printer**. Pushraker adds the printers
at their addresses and restores the rest, and a console window shows
each step.

**Restore / Import…** also opens a single
[notification file](notification-files.md).

## Reset

**Reset…**, under **Pushraker › General**, puts the parts you tick back
to the way they were when Pushraker was first installed. **Everything**
ticks every part. The reset happens at once, after a short countdown,
and can't be undone, so consider making a [backup](#backup) first.

The parts under **Pushraker**:

- **General:** the notification history size, debug logging, update
  checks and the system notifications. The no-warranty notice is
  shown again. Standalone, the address, port and password are reset too.
  The system notifications are turned back on, for every
  destination, with the topics and recipients of the first printer
  added.
- **Plugins and harnesses:** every plugin is uninstalled, and harnesses
  go back to the versions released with Pushraker.
- **Tailscale** (standalone only): the site number and the remote access
  addresses.
- **Notification history:** all of it, for every printer, with its
  pictures.
- **Log files:** Pushraker's log files are deleted.
- **Destinations:** every destination, with its tokens and passwords.

The parts under **Printers**:

- **Remove all printers** (standalone only) removes every printer from
  Pushraker, together with the macros Pushraker added to them.
- Each printer's **General** settings, **Buttons/links**, **Stock
  notifications**, **Custom notifications**, and the macros Pushraker
  added. Resetting a printer's General settings also removes its
  incoming webhooks and its remote access address. Each destination's
  topic or recipients for the printer are kept as long as the
  destinations are.
- With more than one printer, the parts are shown as a grid. Tick one
  cell, a whole row for one printer, or a whole column for every
  printer.

When the reset is done, **Reset complete** lists what was reset. Anything
that couldn't be reset is marked ⚠️; for example, a printer that isn't
connected keeps its macros. Standalone, if resetting **General** moves
Pushraker back to port 4665, red text in the window says so before you
confirm, and **Reset complete** gives the new address.

## Updates

**Pushraker › About › Updates** shows whether a newer version of
Pushraker is available.

- With **Check for updates automatically** ticked (it is ticked unless
  you clear it), Pushraker checks once a day. You can also press **Check
  for updates**. Pushraker doesn't check for its own updates where the
  printer's firmware or **Software Updates** updates it; the table in
  this section shows which those are.
- If you have a beta version, Pushraker also tells you about newer betas.
  If you have a finished version, it tells you only about finished ones.
  Versions 0.5.0b1 and 0.5.0b2 don't find newer betas. Update them by hand
  once: with pip, run the command that installed Pushraker again with
  `--upgrade --pre` after `pip install`; with the one-command installer, add
  `--version` and the number of the new version after the command. Then
  restart Pushraker.
- When a newer version is found, a banner appears at the top of the
  settings page and the
  [Pushraker updates](notifications.md#pushraker) notification is sent.
- Closing the banner skips that version. The banner returns for the next
  version, or when you press **Check for updates**.

How you update depends on how Pushraker was installed:

| Installed with | How to update |
|---|---|
| pip, or the one-command installer | Press **Update to** followed by the version number, under **Pushraker › About**. Updating isn't possible while the printer is printing. |
| Bespok3d | Update Pushraker in the Bespok3d app. |
| Docker | Run `docker rm -f pushraker`, then the two [install commands](install-standalone.md#with-docker), with the same options as the first time. The commands shown under **Pushraker › About** are the ones for Linux, without any options you added. |
| A plugin of Zmod, Kiln OS or the FLSUN T1 | Update Pushraker under **Software Updates** in Mainsail or Fluidd. |
| The Snapmaker U1's extended firmware | Pushraker is updated with the firmware. Pushraker doesn't check for updates. |

Updating restarts Pushraker. When Pushraker is installed on a printer,
the printer's web interface reconnects after about a minute. Your
settings are kept.

If the new version doesn't work after you press **Update**, Pushraker
goes back to the version you had and sends a **Pushraker errors**
notification that says why. On a printer, leave the printer switched on
for 3 minutes after an update: if it is switched off at the wall earlier,
Pushraker also goes back to the version you had. You can then update
again.

Plugins and harnesses are updated separately; see
[Updating plugins and harnesses](plugins.md#updating-plugins-and-harnesses).

## Troubleshooting

**No notifications arrive.** Press **Send Test** on the destination's
tab. If the test doesn't arrive either, look for lines that start with
`[pushraker]` in the file `printer_data/logs/moonraker.log`
(standalone: in `pushraker.log`, in Pushraker's data folder; with
Docker, run `docker logs pushraker`).

**You want to see what was sent.** Open
[**Pushraker › History**](#notification-history). The console in Fluidd
and Mainsail also shows each notification as it is sent, and each
failure with its reason. **Reports to Klipper console**, on the
printer's **General** tab, sets how much is written to the console.

**Notifications arrive without a picture.** The last line of the
notification says why. On a self-hosted ntfy server, attachments must be
turned on; see [ntfy server](destinations.md#ntfy-server).

**A self-hosted ntfy server sends no alert to an iPhone.** See step 7 of
[ntfy server](destinations.md#ntfy-server).

**No emails arrive.** Check the spam folder. The error `535` means a
wrong user name or password: Gmail needs an app password, and Brevo
needs an SMTP key. For the error `525` from Brevo, see
[Email](destinations.md#email).

**Telegram answers "press Start".** Open your bot in Telegram, send it
any message, and try again.

**Discord answers "the bot can't message you".** See
[Discord](destinations.md#discord).

**Slack doesn't alert your phone.** Slack only alerts you when a message
mentions you, unless you change the channel's notification settings. See
[Slack](destinations.md#slack).

**Pictures don't reach Slack or Home Assistant, but the text does.** The
Slack app needs the permission `files:write`, and Home Assistant needs the
token of an administrator. See [Slack](destinations.md#slack) and [Home
Assistant](destinations.md#home-assistant).

**A destination's tab says that the Apprise installed there has no such
service.** Apprise is the software Pushraker sends with, and the version on
some printers is an older one. See [Other (Apprise
address)](destinations.md#other-apprise-address).

**No layer notifications arrive.** Pushraker needs layer information
from the slicer. Turn on layer information in your slicer's settings.

**The page says "Pushraker paused itself"** (Pushraker installed on a
printer). Pushraker protects your printer from itself. If Moonraker
stops within 90 seconds of starting, 3 times in a row, Pushraker stops
loading, so that the printer starts as it would without Pushraker. A
power cut within those 90 seconds counts too. While Pushraker is paused,
no notifications are sent. To start it again, press **Turn Pushraker
back on** on Pushraker's page. Then please
[download diagnostics](#diagnostics) and
[report the problem](https://github.com/noon92/pushraker/issues).

For other questions, ask in the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord server. You need to
[join the server ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)
before the channel opens.

### Opening Pushraker by a name of your own

Pushraker opens by any IP address, by a name on your own network (such as
`printer.local` or `printer`), by a Tailscale name, and by any name over
`https://` in a browser from 2023 or later. A web page that says
**Unknown name** means that you opened Pushraker over `http://` by another
kind of name, for example `printer.example.com`, or over `https://` in an
older browser (an iPhone or iPad before iOS 16.4), which doesn't tell
Pushraker that it used `https://`. Pushraker stays closed under such a
name until you enter it, because a harmful website could otherwise use a
name of its own to reach Pushraker through your browser.

To use the name:

1. Open Pushraker by its IP address. The **Unknown name** page shows the
   address when Pushraker knows it.
2. On a printer, open the printer's **General** tab and enter the name
   under **Remote access IP or hostname**. The Web UI and Live Camera
   buttons of notifications then open this name too. With standalone,
   enter the name under **Pushraker › General › Address**.
3. Press **Save & Apply**.

On a printer, a name listed under `cors_domains` or `allowed_hosts` in
`moonraker.conf` works too. With standalone, more names can be listed in
[`allowed_hosts`](install-standalone.md#settings-set-by-hand).
Notifications, incoming webhooks, the **Mute this print** button and other
programs (Home Assistant, for example) work under every name. The
Shortcuts app on an iPhone or iPad counts as a browser: for anything but
an incoming webhook, use the IP address or a name that Pushraker knows.

## Diagnostics

A diagnostics file is one .zip file that holds what is needed to look
into a problem or to
[add support for a printer](adding-support.md). To make one, press
**Download diagnostics** under **Pushraker › About**.

The file holds the printer's logs from the last 3 days, its
configuration files, the last file printed, the printer's state,
Pushraker's settings and Pushraker's memory use.

The notification history and its photos are left out unless you tick
**Include notification history and images** first. They hold the most
that is personal, and they make the file much larger.

Pushraker first asks what to include:

- **All diagnostics** includes everything listed above.
- **Pushraker only** includes a summary of Pushraker's settings and
  Pushraker's own lines from the log (and the notification history, if
  you ticked it), and nothing else from the printer. Standalone, it includes Pushraker's own
  log and the list of what is installed, and nothing from any printer.
- Standalone with several printers, you can also choose one printer.

Gathering runs in the background, so you can close the page. Press
**Cancel**, next to the progress bar, to stop it.

- When the file is ready, the **Diagnostics ready** notification sends
  its link. (The notification is set under **Pushraker › General ›
  System notifications**.) **Pushraker › About** shows the same link.
- The file is kept for 24 hours and then deleted. Press **Delete** to
  delete it sooner. Making a new diagnostics file replaces the old one.
- Pushraker never sends the file anywhere by itself. The notification
  carries only the link to it.
- On a printer, the file is saved in Moonraker's logs folder.
  Standalone, it is saved in Pushraker's data folder.
- On a printer, diagnostics can't be made while the printer is printing
  or when the printer has less than 100 MB of free disk space, and
  gathering stops if a print starts. This keeps Pushraker from slowing
  the printer during a print.

### Sending the file to the Pushraker team

Next to the finished file, **Send to Pushraker team** uploads it to the
Pushraker project, so that you don't have to attach it to a public
GitHub issue. (The button is shown only where this Pushraker has
somewhere to send it.)

- Nothing is sent unless you press the button and then **Send**.
- Diagnostics and logs are anonymized, but may still contain
  identifying information. The file is stored privately, only the
  Pushraker project can read it, and it will never be made public.
- It is deleted 60 days after it was sent. A file that was only partly
  sent, and not sent again, is deleted after 12 hours.
- The upload shows its percent, and **Cancel** stops it. A send that
  was stopped, failed, or cut off by a restart goes on from where it was
  when you send again, and a file that was already sent is found, not
  sent twice.
- Every diagnostics file has an **identifier**: six letters and digits,
  in the file's name and inside the file. At **Upload complete** the
  box shows it. **Open a GitHub issue** opens the issue form with the
  identifier already in its **Diagnostics identifier** field, and with
  this install's details filled in (the version, the printers' models,
  where Pushraker runs, what is installed; no printer names or
  addresses). There you choose what it is
  (add support for a printer, bug report, feature request). That is how the file is matched to your issue. The Pushraker
  team doesn't reply by email.
- A file above 50 MB is sent in parts. One address can send only a few
  files a day.
- On a printer, the file can't be sent while the printer is printing; a
  print that starts during the upload stops it.

### What is removed

Before anything is written to the file, Pushraker removes passwords,
keys and tokens; IP, MAC and email addresses; phone and card numbers;
notification and server addresses; and Wi-Fi names, serial numbers and
user names.

⚠️ The file may still contain identifying information. Use caution when
sharing.

### Debug logging

**Debug logging**, under **Pushraker › About**, records everything the
printer reports, and Pushraker's memory use every 30 seconds. It is
meant for [adding support for your printer](adding-support.md) and for
looking into a problem.

- Debug logging turns on or off as soon as you tick or clear the box,
  without **Save & Apply**.
- **Maximum log size** sets how large the debug log may grow: 150 MB
  unless you change it, and never less than 10 MB. The free disk space
  is shown beside the field,
  and the log never takes more than half of the free space.
- With debug logging on, a diagnostics file made on a printer holds the
  whole debug log.
- Standalone, debug logging can be turned on before any printer is
  added, so that the first printer is recorded from the moment it is
  added.

Turn debug logging off when you are done.

## Other pages

| Page | What it covers |
|---|---|
| [Installation](installation.md) | Installing Pushraker on each printer, or [standalone](install-standalone.md) on another computer |
| [Notifications](notifications.md) | Every notification, and when it is sent |
| [Destinations](destinations.md) | Setting up Discord, email, Home Assistant, ntfy, Telegram, a webhook and the others |
| [Notification buttons/links](buttons-links.md) | The buttons shown on each notification |
| [Templates](templates.md) | Editing a notification's text, trying it out under conditions you set, and writing notifications of your own |
| [Pushraker's values](pushraker-values.md) | The information a template can show |
| [Incoming notifications](incoming.md) | Notifications sent by G-code, macros and other programs |
| [Features by printer](printers.md) | What works on which printer |
| [Compare destinations](compare-destinations.md) | What each notification service can do |
| [Configuration file](configuration-file.md) | The file Pushraker keeps its settings in |

<a id="self-hosting-a-push-server"></a>

## Sections on other pages

Earlier versions of Pushraker link to these sections here. Each one now
has a place on another page.

- <a id="choosing-a-service"></a>[Choosing a service](destinations.md#choosing-a-destination)
- <a id="ntfy-server"></a>[ntfy server](destinations.md#ntfy-server)
- <a id="gotify"></a>[Gotify](destinations.md#gotify)
- <a id="gotify-server"></a>[Gotify server](destinations.md#gotify-server)
- <a id="telegram"></a>[Telegram](destinations.md#telegram)
- <a id="discord"></a>[Discord](destinations.md#discord)
- <a id="email"></a>[Email](destinations.md#email)
- <a id="webhook"></a>[Webhook](destinations.md#webhook)
- <a id="status-card"></a>[Status card](destinations.md#status-card)
- <a id="security"></a>[Security](destinations.md#keeping-it-safe)
- <a id="templates"></a><a id="adding-data"></a>[Templates](templates.md)
- <a id="priority"></a><a id="topic"></a>[Priority and topic](templates.md#priority-topic-image)
- <a id="images"></a>[Images](templates.md#image)
- <a id="filters"></a><a id="formats"></a>[Filters](templates.md#filters)
- <a id="custom-notifications"></a>[Custom notifications](templates.md#custom-notifications)
- <a id="pushraker-values"></a><a id="names"></a>[Pushraker's values](pushraker-values.md)
- <a id="print-job-values"></a>[Print job values](pushraker-values.md#print-job-values)
- <a id="toolheads"></a>[Toolheads](pushraker-values.md#toolheads)
- <a id="event"></a><a id="eventtime"></a>[event](pushraker-values.md#event)
- <a id="machine"></a>[machine](pushraker-values.md#machine)
- <a id="incoming-external-notifications"></a>[Incoming notifications](incoming.md)
- <a id="from-g-code-and-macros"></a><a id="notifications-from-macros-and-g-code"></a>[From G-code and macros](incoming.md#from-g-code-and-macros)
- <a id="incoming-webhooks"></a>[Incoming webhooks](incoming.md#incoming-webhooks)
- <a id="what-it-provides"></a>[What Pushraker sends](notifications.md)
- <a id="why-a-print-paused"></a>[Why a print paused](notifications.md#why-a-print-paused)
- <a id="requirements"></a>[Requirements](installation.md#requirements)
- <a id="features-by-printer"></a>[Features by printer](printers.md)
- <a id="creality-hi"></a><a id="what-works-on-the-hi"></a>[Creality Hi](printers/creality-hi.md)
- <a id="configuration-file"></a>[Configuration file](configuration-file.md)
