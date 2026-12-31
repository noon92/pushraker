[Pushraker](../README.md) › [Guide](guide.md) › Notifications

# Notifications: what is sent and when

This page describes every notification Pushraker can send, when each
one is sent, and what it contains.

- **During a print**
  - [Print job](#print-job): [started](#print-started), [paused](#print-paused) and [why](#why-a-print-paused), [upcoming pause](#upcoming-pause), [layer](#layer-complete), [progress](#progress), [complete](#print-complete), [bed cooled](#bed-cooled)
  - [Filament](#filament): [not enough](#not-enough-filament), [running low](#spool-running-low), [filament changes](#filament-change-started--complete), [Spoolman](#spoolman), [Bambu Lab AMS](#bambu-lab-ams)
  - [Chamber](#chamber)
- **When something is wrong**
  - [Faults](#faults): [error codes](#error-codes), [power loss](#power-loss-recovery), [hot driver](#driver-running-hot), [disk almost full](#disk-almost-full), [connection lost](#connection-lost--restored)
- **The printer and Pushraker**
  - [Printer](#printer): [maintenance due](#maintenance-due), [software updates](#software-updates)
  - [Dryer](#dryer)
  - [Pushraker](#pushraker): [its errors](#pushraker-errors), [its updates](#pushraker-updates)
  - [Created by plugins](#created-by-plugins)
- **How they are sent**
  - [In every notification](#in-every-notification)
  - [Repeat until dealt with](#repeat-until-dealt-with)
  - [While Pushraker was away](#while-pushraker-was-away)
  - [Sending and retries](#sending-and-retries), when one arrived late or not at all
- **Change them**
  - [Edit a notification](templates.md): its text, picture and priority, and its [buttons](buttons-links.md)
  - [Write your own](custom-notifications.md), sent when a condition is true
  - [Send one from a macro, a script or another program](incoming.md)

The notifications that come with Pushraker are called stock notifications.
They are listed on each printer's **Stock notifications** tab, where you
choose which [destinations](destinations.md#which-notifications-go-where) each
one goes to.

- The tab only lists the notifications that the printer can send.
  [Compare printers](printers.md) shows which those are.
- In the tables on this page, "(off)" after a name means that the
  notification isn't sent to your phone or by email until you turn it on.
  The others are sent as soon as notifications are enabled and a
  destination is set up.
- By email, only what still matters hours later is sent by default: the
  faults, **Power loss recovery**, **Print complete**, **Not enough
  filament**, **Spool running low**, **Maintenance due**, **Obico isn't
  watching this print**, and high humidity in an AMS, an ACE or a dryer.
- A webhook and an MQTT broker get every notification by default, also
  those marked "(off)": the program that receives them decides what to do
  with each.

## Print job

These notifications follow a print job from start to finish. The
Picture column shows the picture each one carries unless you choose
another: the camera's picture, or the model preview (the picture of the
model that the slicer saves in the file).

| Notification | When it is sent | Picture |
|---|---|---|
| ▶️ Print started | When a print job starts | Model preview |
| 📐 Pre-print calibrations finished | When the calibrations before a print are done | Model preview |
| ⏸️ Print paused | Whenever the print pauses | Camera |
| 🔜 Upcoming pause | A few layers before a pause that is written into the file (on a Prusa printer, 5 minutes before) | Camera |
| ▶️ Print resumed (off) | When the print continues after a pause | Camera |
| 🎬 First layer started (off) | When the first layer begins | Camera |
| 🔍 Layer complete | When the 1st, 2nd or 3rd layer is complete | Camera |
| ⏳ Progress (off) | At up to three percentages you choose (25, 50 and 75 unless you change them), for prints over 30 minutes | Camera |
| ⏱️ Status report (off) | Every so many minutes of print time; you choose between 5 and 720 | Camera |
| ✅ Print complete | When the print job finishes | Camera |
| 🚫 Print cancelled | When somebody or a macro cancels the print job. A print job that ends because of an error is an **Error**, also on printers that then run their CANCEL_PRINT macro | Camera |
| 🛏️ Bed cooled (off) | When the bed is cool enough to take the print off | Model preview |
| 📐 Manual calibrations | When a calibration started from the printer's touchscreen finishes, fails or needs you | Camera |

### Print started

- The notification shows the slicer's estimate of the print time, and
  the ETA (the time the print is expected to finish). On the Snapmaker
  U1 and the Creality Hi, the ETA allows for the time the printer takes
  to prepare, and is marked as approximate, for example "ETA ~18:20".
  After the first print, Pushraker knows how long your own printer takes. See
  [Time left and ETA](printer-settings.md#time-left-and-eta).
- If more prints are waiting in Moonraker's job queue, the notification
  says how many remain and how long they take together.
- If pauses are written into the file, the notification lists them, for
  example "⏸️ Print job contains 3 pauses (layers 12, 40 and 55)." The line under it says about
  when the first one comes. See
  [When a planned pause comes](#when-a-planned-pause-comes).
- If the printer calibrates itself before the print, such as measuring the
  bed, the notification lists the calibrations that are certain to run, for
  example "📐 Pre-print calibrations selected: Z tilt, Bed mesh."
  - On the Snapmaker U1, these are the calibrations chosen for the print.
  - On printers that run Klipper, Pushraker reads them from the start of the
    G-code file and from the printer's own start macro (the commands the
    printer runs before each print). A calibration that the printer only
    decides on while it prepares isn't listed: a Creality K1, for example,
    measures the bed only when it finds that the last measurement is off.
  - On the Creality Hi, a print sent from Creality Print lists the bed mesh
    when Print Calibration was on.
  - On Bambu Lab printers, these are the calibrations the printer announces a
    few seconds after the print starts. If the notification is sent before
    that, it lists only the bed levelling, when the print was started with it
    on. Bed levelling and flow calibration set to Auto aren't listed.

### Pre-print calibrations finished

Many printers run calibrations before a print, such as bed levelling.

- On the Snapmaker U1, this notification is sent when the calibrations
  chosen for the print are done, before the printer heats up.
- On other printers, it is sent when the first layer starts, and lists
  the calibrations that ran and how long each took, for example "Bed
  mesh (3 min 20 s) done." The time is left out when the printer doesn't
  say when a calibration began. If no calibration ran, nothing is sent.

### Print paused

- A pause that is written into the file is a pause you planned, such as
  a filament change added in the slicer. The notification then reads
  "👋 paused by the print job" and is sent at the highest priority,
  because the printer is waiting for you. It gives the pause's number,
  its layer and the slicer's message. Pushraker recognises the pauses
  that OrcaSlicer's *Add pause* and *Change filament* write, the
  commands `PAUSE`, `M600`, `M601`, `M226`, `M0`, `M1` and `M25`, and
  Bambu Lab's `M400 U1`.
- For any other pause, the notification says why the print paused when
  Pushraker can find out. See
  [Why a print paused](#why-a-print-paused).
- The picture is taken 3 seconds after the pause begins, when the nozzle
  has moved off the print.

- The notification can be sent again until somebody resumes or cancels
  the print. See [Repeat until dealt with](#repeat-until-dealt-with).

### When a planned pause comes

**Print started** gives the time of the first pause that is written into
the file, for example "First planned pause: ~14:45". **Print resumed**
gives the time of the next one, after a planned pause or any other, for
example "Next planned pause: ~16:30". A time on a later day has the
number of days in front, for example "~+1d 02:45".

- The time is an estimate. Pushraker reads it from the time marks that
  the slicer writes into the file (`M73`, or Cura's `;TIME_ELAPSED`). In
  a file without them, Pushraker uses the pause's place in the file and
  the slicer's estimate for the whole print, which is less exact.
- **Print started** allows for the printer's preparation in the same way
  as the ETA. After that, Pushraker compares how long the print has taken
  with the slicer's estimate, and corrects the time of the next pause.
- The line is left out when there is no pause ahead, when the file has no
  estimate, and when no time zone is set.
- In a template, the values are `job.pauses.next.eta`, `.left`, `.number`,
  `.layer`, `.message` and `.kind`. Each pause has them too, for example
  `job.pause2.eta`.

### Upcoming pause

- This notification warns you before a planned pause, so that you can be
  at the printer when it pauses. You choose how many layers ahead it is
  sent, from 1 to 10; it is 3 unless you change it. It is sent once for
  each pause.
- Pushraker needs layer numbers in the file to count ahead. OrcaSlicer
  and Creality Print write them.
- A Prusa printer doesn't tell other programs its layers, but it says how
  long it is until the next pause or filament change in the file. On these
  printers the notification is sent 5 minutes before each one.

### Layer complete

- You choose which layer the notification is sent after: the 1st, 2nd or
  3rd. It is the 2nd unless you change it. A picture of an early layer
  shows whether the print is sticking to the bed.
- Pushraker needs layer information from the slicer (the
  `SET_PRINT_STATS_INFO` command in the file), or a printer that counts
  layers itself.
- When the printer prints one object after another instead of all
  objects together, you choose whether the notification is sent for
  each object or once for the print job.

### Progress

- You choose up to three percentages, and a notification is sent when the
  print reaches each of them.
- **Prints over 30 minutes**: Progress is sent only for prints that take
  longer than the number of minutes you set. The default is 30. With 0,
  Progress is sent for every print.
- Pushraker compares the number of minutes with the print time that the
  slicer wrote in the file. If the file has none, Pushraker uses its own
  estimate. A print that runs longer than estimated also gets Progress
  once it has printed for longer than that number of minutes. When the
  length of a print can't be estimated, Progress is sent.

### Status report

The status report gives the progress, the layer, the time left and the
ETA. The interval counts print time, so the clock stops during a pause.

### Print complete

- The notification gives the print time and the filament used, and says
  what is left in the job queue.
- **Filament used** is in grams. A print with several filaments also gets
  a line for each filament. Filaments of half a gram or less are left
  out.
- On a Klipper printer, the amount is what the printer really used:
  Pushraker takes the length that Klipper counted, and the weight of the
  filament from the file. Where the printer doesn't count it, as on a
  Bambu Lab printer, the amount is what the slicer planned.
- **Print cancelled** gives the filament used only where the real amount
  is known. When Pushraker can't tell which filament was used for which
  part, it gives only the total, or nothing.
- A file without filament weights gets no such line. The slicer needs the
  filament's density to write them.
- You can add what the print cost to the text: see
  [Print cost](printer-settings.md#print-cost).
- When the printer prints one object after another, Pushraker can also
  send "📦 object complete" as each object finishes. You choose between
  that and one notification for the print job. This needs the slicer's
  **Exclude objects** setting to be on, because that setting labels the
  objects in the file.
- With the [print-end macros](print-end-macros.md), the picture is
  taken before the print head parks: the nozzle lifts 15 mm so that the
  camera sees the print. The same applies to **Print cancelled**.

### Bed cooled

The notification is sent when the bed cools to the temperature you set,
which is 40 °C unless you change it. It isn't sent if the bed was
already cooler when the print ended, if a new print starts first, or if
the bed hasn't cooled after 3 hours.

### Manual calibrations

On the Snapmaker U1, calibrations started from the touchscreen (bed
levelling, XYZ offset, flow and input shaper) send a notification when
they are "complete" or "failed". A calibration that waits for you to do
something, such as brushing the nozzle or tapping the screen, sends
"👋 user intervention needed". Bambu Lab printers send this
notification for calibrations started from the printer's menu.

### Why a print paused

When a print pauses and the pause isn't written into the file,
Pushraker looks for the reason and adds it to the **Print paused**
notification, for example "Why: Filament ran out (filament_sensor)." It
uses the first of these sources that has a reason:

1. A macro that gave a reason just before it paused, with the command
   `_PUSHRAKER_PAUSE_REASON MSG="Lane 2 ran out"`. You can add this
   command to your own macros. It needs version 3 or newer of
   Pushraker's [macros](print-end-macros.md). Its older name,
   `_NTFY_PAUSE_REASON`, still works.
2. Happy Hare, the software that runs many multi-material units, when
   it paused the print.
3. AFC, another program that runs multi-filament units, when it reported
   an error.
4. A filament runout sensor that reported no filament in the 30 seconds
   before the pause. The notification's picture then shows the empty
   spool.
5. An error from Klipper in the 10 seconds before the pause.

With the [Obico plugin](plugins.md#obico), Pushraker also asks Obico
whether it paused the print because of a possible print failure. If it
did, that is the reason.

If none of them has a reason, the notification says only that the print
paused. In a template, the reason is available as `event.reason`,
`event.reason_source` and `event.reason_detail`.

## Filament

These notifications are about the filament in the printer. Several of
them need extra hardware or software; the table says which.

| Notification | When it is sent | Picture |
|---|---|---|
| 🧵 Filament loaded / unloaded (off) | When filament is loaded into or unloaded from a toolhead, outside a print job | Spool |
| 🔀 Filament change started / complete (off) | With Happy Hare: when the multi-material unit starts and finishes changing filament during a print | None |
| 🧵 Not enough filament | With Spoolman, or a Bambu Lab AMS that measures accurately: when a spool holds less than the print needs | Spools |
| 🧵 Spool running low | With Spoolman or a Bambu Lab AMS: when a spool is down to a percentage or weight you set | Spool |
| 🔄 Switched to backup spool | When the printer continues from another spool during a print | Spools |
| 🧵 Spool in MMU ran out | With multiACE: when the slot feeding a toolhead runs out | Spools |
| 💧 AMS humidity high, or ACE humidity high | With a Bambu Lab AMS or an Anycubic ACE that measures humidity: when it reaches the limit you set | None |

The spool pictures are drawn by Pushraker: each spool in the filament's
colour, filled to show how much is left, and marked in red, orange or
green.

<img width="340" alt="A spool whose amount Spoolman does not know, reported at print start, in the ntfy app" src="screenshots/ntfy-filament-amount-unknown.png" /><br>
<sub>A spool whose remaining amount isn't known</sub>

### Filament loaded / unloaded

- The notification names the toolhead and the filament, with a picture
  of the spool in the filament's colour. With Spoolman, it also gives
  the spool's name and how much filament is left.
- **Loaded** and **Unloaded** can be turned on separately.
- Only filament reaching or leaving the toolhead counts. Feeding
  filament into or out of a feeder doesn't send the notification.
- When nothing is known about the filament, the notification says
  "unknown spool loaded".
- With AFC, the notification names the lane as AFC names it, for example
  "lane2 (T1)".
- With Happy Hare, it names the gate (Happy Hare's word for a slot), for
  example "QIDI-0 gate 3", and the gate's spool.

### Filament change started / complete

A filament change is when a multi-material unit (MMU) swaps the
filament in a toolhead during a print. A multi-colour print can have
hundreds of filament changes, which is why this notification is off
until you turn it on.

- "Started" says which tool and slot the printer changes from and to,
  for example "T3 → T2". "Complete" names the new slot and says how long
  the change took.
- When the slicer wrote the number of changes into the file, the
  notification counts them, for example "Change 3 of 8".
- A filament change that ends with the MMU pausing the print sends no
  "complete" notification. **Print paused** says why instead.
- In a template, `event.kind` is `started` or `complete`.

### Not enough filament

**What it needs:** [Spoolman](#spoolman), a program that keeps track of your
spools, or on a Bambu Lab printer an [AMS](#bambu-lab-ams) that measures
accurately.

- The notification is red when a spool doesn't hold enough filament for
  the print, and orange when it holds only just enough (within 20 g or
  5%).
- Pushraker checks when the print starts, and again during the print if
  a toolhead's shortfall grows.
- On a printer that refills from another spool automatically, the
  notification lists the spools the printer would continue from, in
  order, says whether they are enough together, and names the spools the
  printer won't use and why.
- A loaded spool that Spoolman shows at 0 g is reported once, as "amount
  of filament left is unknown". If you don't record spool weights in
  Spoolman, turn this warning off with the checkbox under the **Stock
  notifications** table.

**When it isn't sent.** Pushraker never estimates how much the print needs
from a spool, because a false warning is worse than none. If it can't know,
nothing is sent.

With Spoolman, that is so in these cases. **Spool running low** is still sent
in all of them, because it needs only the spool's own weight.

- The file gives only a total weight, and the print changes filament
  or uses several tools. Files from Bambu Studio give only a total.
- The print uses several filaments, and the printer has one toolhead
  and no AFC or Happy Hare plugin.
- With AFC or Happy Hare, a spool was assigned to its lane or gate only
  after the print started, or Spoolman could not be reached when the
  print started.
- The print was recovered from a power loss.

On a Bambu Lab printer, it is so in these cases:

- The AMS says that its amounts are only a rough estimate. Bambu Studio
  follows the same rule before it warns.
- The print's file isn't on the printer's SD card. It says how much of each
  filament the print needs.
- Pushraker wasn't connected when the print started, which is when the
  printer says which slot each filament comes from.
- **AMS auto refill** is on, and the amount in one of the slots with the same
  filament in the same colour isn't known. With auto refill, the printer
  continues from those slots, and the notification is sent only when all of
  them together don't hold enough.

### Spool running low

- The notification is sent when a spool is down to 10% of a full spool
  or to 50 g, whichever comes first. You can change both limits.
- It is sent once for each spool, and again at the start of every print
  job that uses that spool.

### Switched to backup spool

- Some printers continue a print from another spool of the same
  filament when one runs out. This notification says that it happened.
- On the Snapmaker U1, **Print paused** says at once that the filament
  ran out and that the printer is refilling from the backup spool. The
  runout is sent as an error only when the printer reports that it
  couldn't refill, or when nothing has happened after two and a half
  minutes (three minutes when an Anycubic ACE feeds the toolhead).
- With multiACE, the notification is also sent when multiACE's Quad
  Replenish feature reloads from another slot.
- With AFC, it is sent when a backup lane takes over.

### Spool in MMU ran out

With multiACE, this notification is sent when the slot feeding a
toolhead is empty. The toolhead keeps printing with the filament still
in the tube. The notification says which slot takes over, or that the
print job will pause.

### Spoolman

[Spoolman ↗](https://github.com/Donkie/Spoolman) is a program that
keeps track of your filament spools and how much is left on each.
**Not enough filament** and **Spool running low** need it, except on Bambu
Lab printers, where they use [what the AMS reports](#bambu-lab-ams).

- Spoolman must be connected to the printer: through the
  [Snapmaker U1 extended firmware's Spoolman integration ↗](https://snapmakeru1-extended-firmware.pages.dev/spoolman),
  or through a `[spoolman]` section in Moonraker's configuration.
- Pushraker compares the weight the slicer says the print needs from a
  spool, minus what has been used so far, with what Spoolman says is
  left on that spool. Spoolman must therefore be recording filament
  use.

Pushraker must also know which spool the print uses. How it knows
depends on the printer:

| Printer | Which spools are checked |
|---|---|
| Snapmaker U1 | The spool assigned to each toolhead that the print uses. |
| One toolhead, no multi-material unit | The spool chosen as the active spool in Moonraker (in Mainsail or Fluidd, the spool you select for the printer). When you choose another spool during a print, that spool is checked from then on. |
| AFC or Happy Hare, with the matching [plugin](plugins.md) | The spool assigned to each lane or gate that the print uses. The notification names the lane or gate. |
| Several toolheads, without AFC or Happy Hare | Not available. Moonraker has only one active spool, so nothing says which spool is on which toolhead. The two notifications are not shown on the printer's page. |
| Bambu Lab | Spoolman isn't used. See [Bambu Lab AMS](#bambu-lab-ams). |

### AMS humidity high

This notification says when the air in a Bambu Lab AMS is damp, for
example "AMS 1 humidity 45 %", so that you can replace the desiccant (the
bags that keep the air dry) or dry it.
On an Anycubic Kobra printer, this notification is named **ACE humidity
high**, after the ACE, Anycubic's multi-spool unit. It works the same way
for an ACE that reports its humidity.

- The limit is 40 % unless you change it.
- An older AMS, or one with older firmware, gives a letter from A (dry)
  to E (damp) in place of a percentage. The notification is then sent at
  level C, from which Bambu Lab's wiki calls an AMS
  [relatively humid ↗](https://wiki.bambulab.com/en/ams/manual/humidity-detection-function).
- It is sent once, when the humidity has been at the limit for a minute.
  It is sent again only after the humidity fell 5 points below the limit,
  or stayed at level A or B for an hour.
- Nothing is sent while the AMS is drying filament, or for an AMS that
  was already over the limit when Pushraker started.
- The AMS Lite doesn't measure humidity. The notification isn't listed
  for a printer that has only an AMS Lite.

### Bambu Lab AMS

The AMS is Bambu Lab's multi-spool unit. It estimates how much filament
is left on Bambu Lab's own spools, which it recognizes by the RFID tag
(a small radio tag) in the spool. On a Bambu Lab printer with an AMS,
**Not enough filament** and **Spool running low** use these amounts, and
Spoolman isn't needed.

- The two notifications cover only Bambu Lab's own spools in the AMS. For
  a spool without the tag, and for the spool on the printer's own holder,
  the amount isn't known, and nothing is sent.
- **Update remaining capacity** must be on. The setting is in the AMS
  settings of Bambu Studio and of Bambu Handy, Bambu Lab's phone app. With
  it off, the AMS doesn't measure, and nothing is sent.
- **Spool running low** is sent for the spools that the print uses. The
  amount is the AMS's estimate and can be some way off.
- **Not enough filament** is sent only when the AMS reports that its amounts
  are accurate. See [when it isn't sent](#not-enough-filament).

## Printer

These notifications are about the printer itself, not a print job. None
carries a picture. **Printer on**, **Firmware restarted** and
**Maintenance due** are sent unless you turn them off.

| Notification | When it is sent |
|---|---|
| 🟢 Printer on | When the printer is ready after being switched on |
| 🔄 Firmware restarted | When the printer's firmware (Klipper) is ready again after a restart. A restart of Moonraker alone doesn't send it |
| 🔧 Maintenance due | When a job in your list of maintenance reminders is due |
| ⬆️ Software updates (off) | When Moonraker's update manager has updates for the printer's software |

### Maintenance due

This notification is sent when a job in the printer's list of
[maintenance reminders](printer-settings.md#maintenance-reminders) is due, with its
count, for example "Grease the rails: 304 of 300 hours". It comes between
prints, at least 10 minutes after a print has ended. Each job is told once,
unless you set **Repeat** under the notification, and nothing is sent while
the list is empty.
[Maintenance reminders](printer-settings.md#maintenance-reminders) explains the list, the
repeats and when they end.

The notification has two buttons of its own:

- **Maintenance guide** opens the printer maker's own web page about
  maintenance, such as greasing and tightening belts. It takes the place of
  **Live Camera**, on printers whose maker has such a page: the Anycubic Kobra
  3, S1, 4 and X, Bambu Lab printers, the Creality Hi, the Elegoo Neptune 4
  Pro, Plus and Max, the Flashforge AD5X, Adventurer 5M and Creator 5, the
  FLSUN T1 and T1 Pro, the Qidi Q2 and the Snapmaker U1. If you have chosen
  another second button, yours stays.
- **Maintenance**, the third button, opens the list on the printer's page,
  where **Done** is. Opening the link changes nothing by itself. In Docker or
  on another computer, the button needs the
  [Pushraker address](tailscale.md#address-port-and-password).

### Software updates

Moonraker's update manager is the part of Moonraker that updates the
printer's software (Klipper, Mainsail and others). This notification
tells you when it has updates.

- Pushraker asks the update manager at the times you set under the
  notification: at 09:00 every day unless you change it. It never asks
  during a print.
- The notification lists each update, with a link to what changed.
- Under **Notify**, choose whether the notification is sent only when
  something new turns up, or at every check.
- **Leave out** skips the entries you name, for example `system`.
- **Check now** checks at once and sends what it finds.
- The printer's `moonraker.conf` must have an `[update_manager]`
  section.

## Dryer

These notifications are for a filament dryer that reports to Klipper:
the Flashforge VDS (through
[ff-vds ↗](https://github.com/DIEHARDave/ff-vds)), or a dryer built
into a multi-material unit run by Happy Hare. Both need their
[plugin](plugins.md).

**Drying done** is also for Bambu Lab's AMS 2 Pro and AMS HT, which dry
the filament inside them. They need no plugin. The notification names the
AMS: "AMS 2 done drying". The other three aren't listed for them:
[AMS humidity high](#ams-humidity-high) covers the humidity, and
**Error** and **Warning** the faults.

| Notification | When it is sent |
|---|---|
| 💨 Drying done | When a timed drying cycle ends by itself. A cycle that is stopped early sends nothing |
| ⚠️ Dryer faults | For each new fault, with the dryer's fault code |
| 🔌 Dryer not responding | When the dryer hasn't answered for 30 seconds, and again when it answers |
| 💧 Dryer humidity high | When the humidity reaches the limit you set (40% unless you change it) while the dryer isn't drying |

## Chamber

These notifications are for printers with a heated chamber, where a
print waits until the chamber reaches a target temperature. They work
with any chamber heater that Klipper controls (a `heater_generic`, set
by the commands `M141` or `M191`), with a DragonBreath chamber heater,
and with the Snapmaker U1's own chamber wait.

| Notification | When it is sent | Picture |
|---|---|---|
| 🌡️ Waiting for chamber temperature | When a print job has waited 30 seconds for the chamber to heat | Camera |
| 🌡️ Reached chamber temperature | When the chamber reaches the target, or is within 5 °C of it when the first layer starts | Camera |
| ⚠️ Chamber heating faults | When heating the chamber goes wrong (see below) | Camera |

**Chamber heating faults** covers these problems:

- **Timed out:** the first layer started with the chamber more than
  5 °C below the target.
- **Turned off:** the chamber's heating was turned off while the print
  was waiting for it.
- **Not heating:** the chamber's temperature didn't rise by 1 °C in 10
  minutes.
- **DragonBreath faults:** the DragonBreath reported a heater fault, at
  any time, or stopped responding.

Each notification says what the printer does next: it is still waiting,
it is continuing, or it isn't printing.

## Faults

These notifications tell you that something went wrong. All but
**Connection lost / restored** are sent at the highest priority unless
you change it.

| Notification | When it is sent | Picture |
|---|---|---|
| ⚠️ Error | For a fault that pauses or stops a print, with the printer's own words, and for a print job that was lost because Klipper or the printer restarted | Camera |
| ⚠️ Warning | For a fault that doesn't stop the print | Camera |
| 🛑 Klipper shutdown | When Klipper shuts down: heater, temperature sensor and controller board faults, and the emergency stop | Camera |
| 🔌 Power loss recovery | After the printer starts, when a print that was interrupted by a power loss can be resumed | Camera |
| 🌡️ Driver running hot | When a stepper motor driver reaches the temperature limit (105 °C unless you change it) | Camera |
| 💾 Disk almost full | When little room is left on the printer's disk; standalone, also when little is left on the disk of the computer Pushraker runs on | None |
| 🔗 Connection lost / restored | Standalone only: when Pushraker hasn't been able to reach the printer for the time you set (10 minutes unless you change it), and when the printer answers again after that | None |

<img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="screenshots/ntfy-error-foreign-object.png" /><br>
<sub>An error notification in the ntfy app</sub>

### Error codes

The Snapmaker U1 shows a code, a title and advice for each fault on its
touchscreen. The notification carries the same code and text, for
example `0002-0532-0000-0001: Possible Foreign Object Detected on Print
Bed`. An **Error page** button opens Snapmaker's list of
[U1 error codes ↗](https://wiki.snapmaker.com/en/snapmaker_u1/troubleshooting/u1_error_codes).
Bambu Lab printers, Anycubic Kobra printers, and Elegoo's Centauri Carbon 2
and Centauri 2 also send fault codes of their own.

A fault you don't want to hear about can be muted by its code: enter the
code under **Mute error codes** on the printer's **General** tab. A
muted code sends no Error or Warning notification. A print that pauses
or is cancelled because of the fault is still reported, with the code.
See [Mute error codes](quiet.md#mute-error-codes).

### Power loss recovery

- The notification carries a picture of the print as the camera sees it
  after the printer starts.
- It also gives the height the print reached, how long it had printed, and
  how to resume. On the Snapmaker U1, the height and the time are known only
  to Pushraker standalone, which goes on running when the printer has no
  power. Otherwise they are left out.
- When a recovered print continues, Pushraker sends "▶️ Resumed after
  power loss" instead of **Print started**. It is sent where **Print
  resumed** is.

### A print job that is lost

- When Klipper stops or is restarted during a print job, the job can't go
  on, and **Error** says so. This is also sent when somebody presses
  RESTART or FIRMWARE_RESTART during a print job.
- After a power cut, **Error** is sent once the printer is on again. A
  printer that can resume the print job sends **Power loss recovery**
  instead. **Error** is sent if that notification is off.
- When Klipper shuts down during a print job, **Klipper shutdown** names
  the job, and neither **Print paused** nor **Error** is sent for it. With
  **Klipper shutdown** off, **Error** is sent instead.
- Nothing is sent about a finished print job when the printer restarts
  later.

### Driver running hot

Stepper motor drivers are the chips that power the printer's motors.
Some of them, the TMC2240 and the TMC5160, report their temperature.

- Pushraker watches the X and Y drivers, or the A, B and C drivers of a
  delta printer.
- The notification can be sent at any time, whether or not the printer
  is printing. It is sent again only after the drivers have cooled by
  10 °C, after a pause, or in the next print job.

### Disk almost full

A printer stores its G-code files, timelapse videos and log files on its
own disk or memory card. When that is full, files can't be uploaded and
the printer's programs can't save anything.

- The notification says how much room is left and, as far as that is
  known, what takes the most: timelapses, G-code files and logs.
- The line under its name sets the limit for the printer's disk: **Under
  ... free**. Enter a number for MB (`800`) or a percentage of the disk
  (`5%`). It starts at 2 % of the disk, for example 140 MB on a
  printer with a 7 GB disk. On a large disk it starts at 500 MB, and on a
  disk smaller than 2.5 GB at 50 MB (or a quarter of the disk, if that is
  less). It can be raised for an earlier warning, but not lowered.
- It is sent once. When there has been room again and the disk fills up
  anew, it is sent again.
- Standalone, Pushraker asks each Klipper printer how much room it has
  left. Other printers don't say. The disk of the computer Pushraker runs
  on is watched too, whatever the printer.

What Pushraker itself does when its disk is almost full is in the guide:
[When the disk is almost full](troubleshooting.md#disk-almost-full).

### Connection lost / restored

- "Lost" is sent one priority step above the priority you set for the
  notification, and "restored" is sent at the priority you set. The
  notification's template does this with the line
  `{% set priority = event.lost_priority %}`.
- In a template, `event.kind` is `lost` or `restored`.
- "Lost" is sent at most once an hour, unless you set another time
  under **At most one every** in the notification's editor. If Pushraker
  still can't reach the printer when that time is over, "lost" is sent
  then. "Restored" is sent only after a "lost" that was sent.

## Pushraker

These notifications are about Pushraker itself. The first four are
system notifications: they are set once for every printer, under
**Pushraker › General › System notifications**. **Incoming (external)
notifications** is set for each printer, on its **Stock notifications**
tab.

| Notification | When it is sent | Picture |
|---|---|---|
| ⚠️ Pushraker errors | When Pushraker itself has a problem (see below) | None |
| ⬆️ Pushraker updates | When a newer version of Pushraker, or an update to a plugin or harness, is available | None |
| 🧩 New supported hardware detected | When a printer has hardware that one of Pushraker's plugins supports, and that plugin isn't added to the printer | None |
| 📦 Diagnostics ready | When a [diagnostics file](troubleshooting.md#diagnostics) is ready, with its link | None |
| 📣 Incoming (external) notifications | When G-code, a macro or another program sends a notification through Pushraker | Camera |

### Pushraker errors

This notification tells you when Pushraker can't do its job: a
destination that fails, a wrong password or token, a template that
can't be shown, a harness or plugin that can't be downloaded, or any
other error Pushraker writes to its log.

- Standalone, it is also sent after more than 3 wrong passwords for
  Pushraker's settings page within 3 minutes. That warning is sent at
  most 3 times an hour and says how many wrong passwords there were in
  the past hour.
- It is also sent when an update of Pushraker didn't work and the version
  before was put back. It says whether that was a security update, and
  why the update didn't work.
- The notification's text can't be edited: **Edit** shows it without
  letting you change it. You can change its priority and destinations,
  and you can turn it off.
- An error about a destination isn't sent through the destination that
  failed.
- The same error is sent at most once an hour, with the number of times
  it happened since the last notification. At most 5 different errors are
  sent in an hour. The others are only in Pushraker's log. Standalone, an error is sent
  once, not once for each printer.

### Pushraker updates

- Pushraker checks for a newer version when it starts and once a day
  after that, while **Check for updates automatically** is ticked under
  **Pushraker › About**.
- The notification has default priority. For a security update it has
  high priority.
- The notification says how to update your install. See
  [Updates](updates.md#updates).
- Where Pushraker is part of the printer's firmware (the Snapmaker U1's
  extended firmware), this notification isn't sent, because Pushraker is
  updated with the firmware.

### New supported hardware detected

- When several pieces of hardware are found at the same time, they are
  reported in one notification.
- The notification's text can't be edited. You can change its priority,
  its destinations and **At most one every**, and you can turn it off.
- It isn't sent while you are adding a printer, because adding a printer
  already asks about its plugins.
  The exception is a Bambu Lab printer of a model that Pushraker has
  no harness for, with a camera that only sends RTSP: adding the printer
  couldn't ask about the FFmpeg plugin, so the notification is sent the
  first time the printer connects.
- Hardware that disappears and comes back is reported again. The
  exception is hardware whose plugin you removed from that printer, or
  declined when asked.
- When a Pushraker update brings a new plugin, the notification reports
  hardware the printer already had.

### Incoming (external) notifications

See [Incoming notifications](incoming.md).

## Created by plugins

Some [plugins](plugins.md) have notifications of their own. They are on
the **Custom notifications** tab, under **Created by plugins**, while the
plugin is installed and turned on.

| Notification | When it is sent | Picture |
|---|---|---|
| 🕵️ Possible print failure | [Obico](plugins.md#obico): when Obico's AI sees what looks like a failing print | Obico's picture, or the camera |
| 🕵️ Obico isn't watching this print | [Obico](plugins.md#obico): once for a print that Obico doesn't watch, or stops watching | None |

**Possible print failure** counts as a fault: it is sent with high priority
unless you change it, also for a print that you muted, and also when **Do
not disturb** lets only faults and errors through.

## In every notification

- **Time left and ETA** are worked out by the method you choose. See
  [Time left and ETA](printer-settings.md#time-left-and-eta).
- **File names** are shown without the `.gcode` ending.
- **Pictures are sent as files** with the notification, named with the
  time, the printer, the notification and the print job. Your phone
  therefore doesn't need to reach the printer to show a picture.
- **When a picture can't be taken,** the notification is still sent, and
  its last line says why there is no picture.
- **Buttons:** notifications carry **Web UI** and **Live Camera**
  buttons. The notifications about a running print also carry a
  [**Mute this print**](quiet.md#mute-this-print) button, which stops the
  notifications about that print except faults, and fault notifications an
  **Error page** button. You choose the buttons on each printer's
  [Buttons/links](buttons-links.md) tab.
- **Long messages:** a notification about spools or filament that is too
  long for the destination is split into several messages. A toolhead's
  lines are never split across two messages. Any other text that is too
  long for a push service is cut, and ends with "…".
- **A picture that a service refuses** never holds the text up. Slack,
  Matrix, Signal and Home Assistant then get the text at once, and
  **History** shows no picture for that destination.

## Repeat until dealt with

**Print paused**, **Error** and **Klipper shutdown** are about a printer
that waits for somebody. In the editor of each of them, **Repeat until
dealt with** sends the notification again every 5, 10, 15 or 30 minutes or
every hour. It is off unless you turn it on.

- Each repeat has a new picture and says how long the printer has waited,
  for example "⏳ Paused for 25m."
- The repeats of **Print paused**, and of an **Error** that paused the
  print, end when the print resumes, ends or is cancelled. An **Error**
  that ended the print is repeated until the printer no longer shows it,
  for example because the next print starts. **Klipper shutdown** is
  repeated until Klipper runs again.
- An error that neither paused nor ended a print is repeated only if the
  printer says when the error is over. Bambu Lab printers and MMUs
  (multi-material units) with their plugin installed do.
- After 12 repeats Pushraker stops, and the last one says that it is the
  last.
- A repeat that no destination would get, because of
  [Do not disturb](quiet.md#do-not-disturb) or **Mute this print**,
  isn't one of the 12. The next repeat is sent when a destination can get
  it, and says how long the printer has waited by then. The last of the
  12 repeats waits until no destination's Do not disturb holds it back.
- A pause and the error behind it are repeated as one.
- A [**Stop reminding**](quiet.md#stop-reminding) button on the
  notification ends its repeats from your phone.
- If **At most one every** is a longer time, the repeats keep to that
  time. A repeat never keeps a new pause or error from being sent.
- If Pushraker restarts while the printer waits, the repeats go on with
  the time and the count they had. Repeats that were missed aren't sent
  later.
- A template can use `event.repeat.number`, `event.repeat.waiting` and
  `event.repeat.last`. If it does, the line about the time isn't added.

## While Pushraker was away

Pushraker can miss what a printer does: while Pushraker restarts (for
an update, or when the printer's own software restarts), and, when
Pushraker runs on another computer, while that computer can't reach the
printer.

- When Pushraker is back, it compares the printer with what Pushraker
  last sent about the print. A print that started, paused, resumed,
  failed, was cancelled or completed in that time gets its notification
  then. For a print that started or ended a minute or more before, the
  notification says how long ago.
- **Klipper shutdown** is sent in the same way when the printer's
  firmware (Klipper) shut down in that time.
- The layers and progress marks that a print passed in that time are
  not sent.
- **Connection restored** is sent when the printer answers again, also
  when Pushraker restarted after it sent "lost".
- The interval of the **Status report** goes on over a restart of
  Pushraker. A report that was due in that time is sent when Pushraker is
  back.
- A custom notification that is sent once per print job isn't sent again
  in the same print. For one that is sent at most once in a number of
  minutes, the minutes go on. One that was sent isn't sent again only
  because Pushraker is still reading the print job's file.
- "Lost" is still sent at most once an hour.
- Nothing is sent about a print that Pushraker never followed. An
  example is a printer that is added to Pushraker in the middle of a
  print, or with a failed print from the day before.
- If Pushraker was stopped while a notification was being sent, the
  notification is sent again when Pushraker is back. It can then arrive
  twice.

## Sending and retries

This section explains how Pushraker delivers a notification. It is
meant for looking into a notification that arrived late or not at all.

- **Each destination is handled separately.** A destination that fails
  or is slow never delays another. Within one destination, notifications
  are sent in the order they happened, except that faults are sent ahead
  of everything else.
- **Attempts.** Pushraker tries five times: at once, then 6, 16, 30 and
  60 seconds after the first attempt. The fifth attempt is sent without
  the picture, in case the picture is what the server refuses.
- **Later attempts.** A notification that still isn't delivered is tried
  once a minute until 10 minutes after it happened, unless it is a status
  notification (see below). After the fifth attempt, **Pushraker
  errors** says through the other destinations that the notification
  hasn't arrived yet and until when Pushraker is still trying. It reports
  the failure when Pushraker gives up.
- **A notification that a service refuses** (the server answers with a
  4xx error to the text alone, for example because a Telegram topic was
  deleted) isn't retried, so that the destination's later notifications
  don't wait behind it. The same applies to a webhook. Email is tried
  again after an answer that begins with 4, because a mail server means
  "later" by it; an answer that begins with 5 means "never", and isn't
  retried. When the server refuses a notification with its picture, the
  text is sent again at once without the picture.
- **Several recipients.** When some recipients of an email or a Signal
  message have a notification and others don't, only the others are tried
  again, and later notifications don't wait for them. If a recipient never
  gets the notification, for example because the mail server doesn't know
  the address, **History** says who and why, and **Pushraker errors** says
  that the notification didn't reach everyone.
- **A server that takes a notification but never answers** may have
  delivered it already. Pushraker sends it three times at most, so that you
  don't get many copies.
- **A server that says when to try again** (the answers 429, 408, 425
  and those that begin with 5, with a `Retry-After` header) is given that
  long before the next attempt, but no longer than Pushraker keeps trying.
- **A wrong password or token** (the server answers 401 or 403, an
  email login is refused, Pushover answers 400, or a Discord webhook was
  deleted), or a mail server's certificate that isn't trusted, isn't retried, because trying again can't
  succeed. Pushraker reports it at once with **Pushraker errors**.
- **No internet.** When a service on the internet can't be reached,
  Pushraker checks whether there is an internet connection at all, by
  opening a connection to 1.1.1.1, 8.8.8.8 or 9.9.9.9 without sending
  anything. If there is none, Pushraker waits until the internet is back,
  at most until 10 minutes after the notification happened, and then
  repeats the same attempt; the wait doesn't use up an attempt. A
  self-hosted server on your own network is never held back by a missing
  internet connection.
- **Notifications that are too late to matter.** Status notifications,
  such as **Progress** and **Layer complete**, are dropped if they are
  still unsent 5 minutes after they happened. Faults and **Print
  complete** are never dropped for that reason.
- **A destination that can't be reached, or won't take them, for a long time.** Each
  notification is tried as described above, so the later ones wait for
  the earlier ones. A notification whose turn comes more than 11 minutes
  after it happened is tried once. So that your phone isn't flooded when
  the destination is back, only the newest notifications are kept: 10 for
  each destination, from all printers together. Of each printer at least 3
  are kept, so with many printers it can be more than 10, up to 45. A
  printer's newest notification is always kept. Faults and errors are
  kept too, unless more than 45 notifications wait. Status notifications
  and **Pushraker errors** are the first to go. Once no notification
  waits for the destination any more and it can be reached,
  **Pushraker errors** says how many were dropped, at most every 10
  minutes, and **Pushraker › History** shows which. For a destination that works,
  where many notifications can wait their turn for a moment, the limit is
  50 for each printer. While 5 or more notifications wait for a destination
  that couldn't be reached, a new one is sent to that destination without
  its picture. The same happens while 20 or more wait for a destination
  that works.
- **A destination that is changed while a notification waits.** When
  you correct a destination's address and press **Save & Apply**, a
  notification that is still being tried goes to the new address at its
  next attempt. A notification that waits for a destination that was
  removed or disabled isn't tried again.
- **Do not disturb.** A destination can have times at which
  notifications are sent to it at a lower priority, only when they
  report a fault or an error, or not at all:
  [Do not disturb](quiet.md#do-not-disturb). A notification
  that isn't sent for that reason is never sent later, and
  **Pushraker › History** says so beside the destination. There are three
  exceptions: [Repeat until dealt with](#repeat-until-dealt-with) sends
  one repeat once that time is over,
  [Maintenance due](#maintenance-due) is sent then, and
  **Software updates** and **Pushraker updates** are sent at the next
  check for updates.
- **Giving up.** When the last attempt has failed, the console shows the
  reason and **Pushraker errors** reports it.
- **A repeat that is out of date** isn't sent: one whose pause or error
  was dealt with before it could be delivered, or that the next repeat
  has overtaken.
