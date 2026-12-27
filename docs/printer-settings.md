[Pushraker](../README.md) › [Guide](guide.md) › A printer's settings

# A printer's settings

Every printer in Pushraker has a **General** tab, under the printer's name
in the menu. This page explains the settings on it that need more than the
**?** beside them.

- [Camera](#camera): which camera notifications use
  - [A picture is upside down or on its side](#flip-or-rotate-pictures)
  - [Turn on the light for pictures](#turn-on-light-for-pictures)
- [Time left and ETA](#time-left-and-eta): how Pushraker estimates when a
  print is done
  - [Planned pauses](#planned-pauses)
- [Maintenance reminders](#maintenance-reminders), such as greasing the
  rails
  - [When the reminder comes, and repeating it](#when-the-reminder-comes-and-repeating-it)
- [Print cost](#print-cost)
  - [What the week's prints cost](#what-the-weeks-prints-cost)
- [Mainsail sidebar link](#mainsail-sidebar-link)

Also on this tab:
[IP address and access code](manage-printers.md#new-address) (standalone
only), [Print-end macros](print-end-macros.md),
[Mute error codes](quiet.md#mute-error-codes),
[Incoming webhooks](incoming.md#incoming-webhooks) and
[Remote access IP or hostname](tailscale.md).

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

<a id="flip-or-rotate-pictures"></a>

### A picture is upside down or on its side

If a picture in a notification is the wrong way up, open the printer's
**General** tab and choose the other setting under **Flip or rotate
pictures**, **Yes** or **No**.

If that setting isn't shown, flip or rotate the camera in Fluidd, Mainsail
or OctoPrint first. Pushraker then does the same with the pictures in
notifications and in the notification editor. The setting is shown only
when a camera is flipped or rotated in one of those programs, and it
applies to all such cameras of the printer.

How Pushraker chooses by itself:

- **Yes** when the camera's pictures and its video come from the same
  device.
- **No** when they come from different devices, or when the picture's
  address already asks for a flipped or rotated picture. Such a picture may
  already be the right way up.
- If that gives **Yes** for one camera and **No** for another, the list
  also has **Automatic**, which keeps it that way.

The printer's own camera, where Pushraker reads it directly (on the
Creality Hi, for example), is never flipped or rotated.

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

**To keep the light off at certain times,** for example at night, use
[Dark mode](quiet.md#set-it-up) in Do not disturb.

**If the light doesn't go on,** or doesn't go back to how it was, set the
setting to **No**, and please [tell us](adding-support.md).

The setting is shown only for a printer whose light Pushraker can control:

| Printer | The light |
|---|---|
| Anycubic Kobra 4, Kobra X, Kobra 3, but not the Kobra 3 V2 or Kobra 3 Max (experimental) | The light at the camera |
| Anycubic Kobra S1, S1 Max (experimental) | The light inside the printer |
| Bambu Lab printers (experimental) | The printer's own light. The H2 series has two, and both are used |
| Creality Hi (experimental) | The printer's own light |
| Elegoo Centauri Carbon, Centauri, Centauri Carbon 2, Centauri 2 (experimental) | The printer's own light, if the printer reports one |
| Elegoo Neptune 4 Pro, Plus, Max with OpenNept4une (experimental) | The light on the frame |
| Flashforge AD5X, Adventurer 5M, Creator 5 (experimental) | The printer's own light |
| FLSUN T1, T1 Pro (experimental) | The printer's own light |
| Qidi Q2 (experimental) | The light inside the printer |
| Snapmaker U1 | The light inside the printer |

Experimental means that the setting hasn't been tested on a real printer of
that kind yet. Pushraker was given the way to control this light from public
descriptions of the printer, or from the printer's own configuration. Any
other printer doesn't show the setting, even if it has a light. On most of
these printers, the light can only be turned on and off.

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
the method. The default is what the printer's own screen shows, where
Pushraker can work that out, and Blend elsewhere. Where enough prints of a
printer model were measured, a line under the methods says which was the
most accurate.

| Method | How the time left is worked out | Notes |
|---|---|---|
| Blend | The slicer's estimate at first, then mixed more and more with the pace of the print so far | |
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
A [Stop reminding](quiet.md#stop-reminding) button can end the repeats.

## Maintenance reminders

A printer needs some jobs done now and then, such as greasing its rails. On a
printer's **General** tab, **Maintenance reminders** is your own list of these
jobs, each with how often it is due. When a job is due, Pushraker sends the
[Maintenance due](notifications.md#maintenance-due) notification.
[It can be repeated](#when-the-reminder-comes-and-repeating-it) until the job is
done.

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

A [backup](backup.md#backup) holds the list and the counts. When you restore it on a new
installation of Pushraker, the counts go on from the ones in the backup. On
another model of printer, or on a printer of another name that already has
counts of its own, they start from 0. If the backup is from a printer of
another name or model, the restore says which it did.

### When the reminder comes, and repeating it

The notification comes between prints, at least 10 minutes
after a print has completed, failed or been cancelled. If the next print starts
within those 10 minutes, the notification waits until the printer has been
without a print for 10 minutes. If the printer has had no print for that long
when a job becomes due, it is sent at once. Each job is told once: the next time
is after you press **Done** beside it and its hours have been printed again. A
destination whose [Do not disturb](quiet.md#do-not-disturb) holds the
notification back gets it once that time is over. The other destinations get it
only once.

On the printer's **Stock notifications** tab, **Repeat** under
**Maintenance due** sends it again while a job is still due. Choose how often,
from every day to every 30 days, and then either **until done** or how many
times. It is **never** unless you change it.

- The repeats of a job end when you press **Done** beside it, delete it, or
  give it more hours, so that it is no longer due.
- A [**Stop reminding**](quiet.md#stop-reminding) button on the notification
  ends the repeats without starting the count over, until the job is done and
  due again.
- A repeat is sent at the time of day of the first notification. If a print is
  running then, or ended less than 10 minutes ago, the repeat waits in the same
  way as the first notification.
- If Pushraker or the printer is off on the day of a repeat, one repeat is sent
  when both are on again. The ones that were missed aren't sent later.
- A repeat waits while Do not disturb holds it back from every destination. It
  is then sent once.
- Several jobs that are due are repeated in one notification. Each job has its
  own count of repeats.
- In a template, `event.repeat.number` says which repeat it is,
  `event.repeat.waiting` how long ago the first notification was sent, and
  `event.repeat.last` whether it is the last one. For several jobs, these are
  the values of the job that has been told the most times and the longest. In a
  notification that tells of any job for the first time, `event.repeat` is
  empty. Each job in `event.tasks` has its own `repeats` and `waiting`. For
  example:

  ```jinja
  {% if event.repeat %}Due for {{ event.repeat.waiting|duration("D") }} days{% endif %}
  ```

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
notification says how many there were. If Pushraker isn't running on
Sunday at 9:00, for example because the printer it runs on is switched off,
the notification is sent when Pushraker starts again.

## Mainsail sidebar link

Mainsail is one of the web interfaces for Klipper printers. Pushraker
can add a **Push notifications** link to Mainsail's sidebar, which opens
Pushraker's settings page. Set **Mainsail sidebar link**, on the
printer's **General** tab, to **Shown**.

- When Pushraker runs standalone, the link needs to know where Pushraker
  is. Set **Address** under **Pushraker › General** first.
- Fluidd, the other common web interface, has no custom sidebar links.
