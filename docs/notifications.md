[Pushraker](../README.md) › [Guide](guide.md) › Notifications

# Notifications

Every notification Pushraker can send. Each has its own
[destinations](destinations.md#which-notifications-go-where), priority,
picture and [templates](templates.md).

- A printer only lists what it can send:
  [features by printer](printers.md).
- **Off** in the tables: off until you turn it on.
- Faults, power loss and *Not enough filament* are also emailed by default.

**On this page:** [Print job](#print-job) · [Filament](#filament) ·
[Printer](#printer) · [Dryer](#dryer) · [Chamber](#chamber) ·
[Faults](#faults) · [Pushraker](#pushraker) ·
[In every notification](#in-every-notification) ·
[Sending and retries](#sending-and-retries)

## Print job

| Notification | Sent | Picture |
|---|---|---|
| ▶️ Print started | When a print job starts | Model preview |
| 📐 Pre-print calibrations finished | When the calibrations before a print are done | Model preview |
| ⏸️ Print paused | On any pause | Camera |
| 🔜 Upcoming pause | A few layers before a pause written into the file | Camera |
| ▶️ Print resumed (off) | After a pause | Camera |
| 🎬 First layer started (off) | When the first layer begins | Camera |
| 🔍 Layer complete (off) | After the 1st, 2nd or 3rd layer | Camera |
| ⏳ Progress (off) | At up to three percentages you choose (25, 50 and 75 by default) | Camera |
| ⏱️ Status report (off) | Every 5 to 720 minutes of print time | Camera |
| ✅ Print complete | When the print job ends | Camera |
| 🚫 Print cancelled | When it's cancelled | Camera |
| 🛏️ Bed cooled | When the bed is cool enough to take the print off | Model preview |
| 📐 Manual calibrations | Calibrations started from the touchscreen | Camera |

**Print started**
- The slicer's print time and ETA. On the Snapmaker U1 and Creality Hi the
  ETA allows for the printer's preparation, and reads "ETA ~18:20".
- With Moonraker's job queue: "Print 1/3 remaining in queue" and their
  total time.
- Pauses written into the file: "⏸️ Print job contains 3 pauses (layers
  12, 40 and 55)."
- Snapmaker U1: the pre-print calibrations chosen.

**Pre-print calibrations finished**
- Snapmaker U1: when the chosen calibrations are done, before heat-up.
- Other printers: at the first layer, listing what ran and how long ("Bed
  mesh (3 min 20 s) done."). Nothing ran, nothing sent.

**Print paused**
- A pause written into the file (Orca's *add pause* or *change filament*,
  `PAUSE`, `M600`, `M601`, `M226`, `M0`, `M1`, `M25`, Bambu Lab's `M400 U1`) comes as "👋 paused by the
  print job", at the highest priority, with its number, layer and the
  slicer's message.
- Any other pause says why when something tells: see
  [Why a print paused](#why-a-print-paused).
- The picture is taken 3 seconds into the pause, with the nozzle off the
  part.

**Upcoming pause**
- 1 to 10 layers ahead (default 3). Once per pause.
- Needs layer numbers in the file (Orca and Creality Print write them).

**Layer complete**
- Choose the layer (default: 2nd).
- Needs layer information from the slicer (`SET_PRINT_STATS_INFO`), or a
  printer that counts layers itself.
- Printing by object: once per object, or once per print job.

**Status report**
- Progress, layer, time left and ETA. A pause stops the clock.

**Print complete**
- Print time, and what's left in the job queue.
- Printing by object: also "📦 object complete" as each object finishes
  (or once per print job). Needs the slicer's **Exclude objects** setting.
- With the [print-end macros](guide.md#print-end-macros), the picture is
  taken before the printer parks: the nozzle lifts 15 mm, so the part
  shows. *Print cancelled* too.

**Bed cooled**
- Default 40 °C. Not sent when the bed was already cooler, when a new
  print starts first, or after 3 hours.

**Manual calibrations** (Snapmaker U1)
- Bed levelling, XYZ offset, flow, input shaper: "complete", "failed", or
  "👋 user intervention needed" when one waits for you (brush the nozzle,
  tap the screen).


### Why a print paused

A pause that isn't in the file says why, from the first of these that
answers: "Why: Filament ran out (filament_sensor)."

1. A macro, just before it paused: `_NTFY_PAUSE_REASON MSG="Lane 2 ran out"`.
2. Happy Hare's reason.
3. AFC's error message.
4. A runout sensor that ran out in the 30 seconds before. The picture is
   then the empty spool.
5. A Klipper error in the 10 seconds before.

Otherwise just "paused". In a template: `event.reason`,
`event.reason_source`, `event.reason_detail`.

## Filament

| Notification | Sent | Picture |
|---|---|---|
| 🧵 Filament loaded / unloaded (off) | When a toolhead's extruder is loaded or unloaded, outside a print job | Spool |
| 🔀 Filament change started / complete (off) | Happy Hare: when the MMU starts and finishes changing filament during a print | None |
| 🧵 Not enough filament | Spoolman: a toolhead has less than the print needs | Spools |
| 🧵 Spool running low | Spoolman: a spool is down to a set % or weight | Spool |
| 🔄 Switched to backup spool | When the printer refills from another spool mid-print | Spools |
| 🧵 Spool in MMU ran out | When the slot feeding a toolhead runs out | Spools |

<img width="340" alt="A spool whose amount Spoolman does not know, reported at print start, in the ntfy app" src="screenshots/ntfy-filament-amount-unknown.png" /><br>
<sub>Filament amount unknown</sub>

**Filament loaded / unloaded**
- The toolhead and the filament, drawn as a spool in its colour. With
  Spoolman: the spool's name and what's left.
- Loaded and unloaded tick separately.
- Feeding into or out of the feeder doesn't count.
- Nothing known about the filament: "unknown spool loaded".
- AFC: the lane, named as AFC names it ("lane2 (T1)").
- Happy Hare: the slot ("QIDI-0 slot 3") and its spool.

**Filament change started / complete**
- Started: from which tool and slot to which ("T3 → T2"). Complete: the
  new slot and how long it took.
- "Change 3 of 8" when the slicer says how many the file has.
- One that ends in an MMU pause sends no "complete": *Print paused* says
  why.
- In a template, `event.kind` is `started` or `complete`.

**Not enough filament**
- Red: not enough. Orange: only just (within 20 g or 5%).
- Checked at print start, and again when a toolhead gets worse.
- With refill on: which spools the printer would refill from, in order,
  whether they're enough together, and which it won't use and why.
- A loaded spool at 0 g in Spoolman is reported once as "amount of
  filament left is unknown". Turn that off if you don't track weights.

**Spool running low**
- Default 10% or 50 g, whichever comes first.
- Once per spool, and again at the start of every print job that uses it.

**Switched to backup spool**
- The runout that caused it isn't sent as an error.
- multiACE: also when Quad Replenish reloads from another slot.
- AFC: when a backup lane takes over.

**Spool in MMU ran out** (multiACE)
- The slot is empty; the toolhead prints what's left in the tube. Says
  which slot takes over, or that the print job will pause.

**Spoolman**
- These need Spoolman: the
  [U1's Spoolman integration ↗](https://snapmakeru1-extended-firmware.pages.dev/spoolman)
  or Moonraker's `[spoolman]`.
- Each toolhead's need is the slicer's weight minus what Spoolman says was
  used. Spoolman must be tracking usage.
- After a power-loss recovery, only *Spool running low* is sent.
- Pictures: each spool in its colour, filled to what's left, in red,
  orange or green.

## Printer

| Notification | Sent |
|---|---|
| 🟢 Printer on (off) | When the printer is ready after being switched on |
| 🔄 Firmware restarted (off) | When the printer's firmware (Klipper) is ready again after a restart. Not when only Moonraker restarts |
| ⬆️ Software updates (off) | When Moonraker's update manager has updates |

**Software updates**
- Checked at the times you set (default 09:00 every day). Never while
  printing.
- Lists each update, with a link to what changed.
- Sent when something new turns up, or at every check.
- **Leave out** skips entries (e.g. `system`). **Check now** checks at once.
- Needs `[update_manager]` in `moonraker.conf`.

## Dryer

For a filament dryer that reports to Klipper: the Flashforge VDS (through
[ff-vds ↗](https://github.com/DIEHARDave/ff-vds)) or Happy Hare's. All off
by default.

| Notification | Sent |
|---|---|
| 💨 Drying done | When a timed dry ends by itself |
| ⚠️ Dryer faults | Each new fault, with the dryer's code |
| 🔌 Dryer not responding | No answer for 30 s, and when it's back |
| 💧 Dryer humidity high | Humidity at the limit (default 40%) while not drying |

## Chamber

For any chamber heater (`heater_generic`, set by `M141`/`M191`), a
DragonBreath, or Snapmaker's own chamber wait.

| Notification | Sent | Picture |
|---|---|---|
| 🌡️ Waiting for chamber temperature | A print job has waited 30 s for the chamber | Camera |
| 🌡️ Reached chamber temperature | At the target, or within 5 °C at the first layer | Camera |
| ⚠️ Chamber heating faults | See below | Camera |

**Chamber heating faults**
- **Timed out:** the first layer started more than 5 °C below target.
- **Not heating:** no rise of 1 °C in 10 minutes.
- **DragonBreath:** a heater fault, at any time; or not responding.
- Each says what happens next: still waiting, continuing, or not printing.

## Faults

| Notification | Sent | Picture |
|---|---|---|
| ⚠️ Error | Faults that pause or stop a print | Camera |
| ⚠️ Warning | Faults that don't stop it | Camera |
| 🛑 Klipper shutdown | Heater, thermistor and MCU faults, emergency stop | Camera |
| 🔌 Power loss recovery | After boot, when an interrupted print can resume | Camera |
| 🌡️ Driver running hot | A stepper driver reaches the limit (default 105 °C) | Camera |
| 🔗 Connection lost / restored (off) | Standalone: the printer unreachable for the set time (default 10 minutes), and answering again after that | None |

<img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="screenshots/ntfy-error-foreign-object.png" /><br>
<sub>Error notification</sub>

**Error codes** (Snapmaker U1)
- The printer's code, title and advice, as on its screen
  (`0002-0532-0000-0001: detected dirty bed`).
- An **Error page** button to the
  [U1 error codes ↗](https://wiki.snapmaker.com/en/snapmaker_u1/troubleshooting/u1_error_codes).

**Power loss recovery**
- With a photo of the part.
- Zmod, Kiln OS, FLSUN T1: also the height and how to resume.
- A recovered print sends "▶️ Resumed after power loss" instead of *Print
  started*.

**Driver running hot**
- X and Y drivers, or a delta's A, B and C. TMC2240 and TMC5160 report
  their temperature.
- At any time, printing or not. Sent again only after the drivers cool
  10 °C, after a pause, or in the next print job.

**Connection lost / restored**
- Lost goes out one priority step above the one you set (high by
  default), restored at it. Its template does that:
  `{% set priority = event.lost_priority %}`.
- In a template, `event.kind` is `lost` or `restored`.
- Lost goes out at most once an hour (its "at most one every" setting, if
  set). Restored is sent only after a Lost that went out.

## Pushraker

Pushraker errors, Pushraker updates and New supported hardware detected
are set in **Pushraker › General**,
once for every printer. Incoming (external) notifications is in each
printer's Stock notifications.

| Notification | Sent | Picture |
|---|---|---|
| ⚠️ Pushraker errors | Pushraker's own errors: a destination that fails, a wrong password or token, more than 3 wrong passwords for Pushraker's web UI within 3 minutes (standalone; at most 3 times an hour, with how many in the past hour), a template that won't render, a harness or plugin that can't be downloaded, and any other error it logs | None |
| ⬆️ Pushraker updates | A new Pushraker is out (checked once a day) | None |
| 🧩 New supported hardware detected | A printer already added shows hardware a plugin supports, and that plugin isn't on for it (found together: one notification) | None |
| 📣 Incoming (external) notifications | From G-code, macros or another program | Camera |

**Pushraker errors**
- Its text can't be edited: **Edit** shows it read-only. Priority and
  destinations can be changed, and it can be turned off.
- Not sent through the destination that failed.
- The same error at most once an hour, with how many times it happened
  since. Standalone: once for all printers.

**Pushraker updates**
- Checked when Pushraker starts and once a day after, while **Check for
  updates automatically** is on (Pushraker › About, on by default).
- Default priority; high for a security update.
- Says how to update this install. Bespok3d: update in Bespok3d.
- Not where the firmware brings Pushraker.

**New supported hardware detected**
- Its text can't be edited. Priority, destinations and "at most one
  every" can be changed, and it can be turned off.
- Not while a printer is being added: adding it asks about its plugins.
- Hardware that goes and comes back is reported again, except for a
  plugin removed from that printer on purpose (or not added when
  asked).
- A Pushraker update that adds a plugin reports hardware the printer
  already had.

**Incoming (external) notifications**: see [Incoming](incoming.md).

## In every notification

- **Time left and ETA:** by the method you choose:
  [Time left and ETA](guide.md#time-left-and-eta).
- **File names** have no `.gcode`.
- **Pictures are sent as files**, named with the time, printer,
  notification and print job. Your phone doesn't need to reach the
  printer.
- **No picture?** The notification still goes out, and its last line says
  why.
- **Buttons:** **Web UI** and **Live Camera**, and **Error page** on
  faults. Set them on [Buttons/links](buttons-links.md).
- **Retries:** five attempts, the last a minute after the first:
  [Sending and retries](#sending-and-retries).
- **Long messages** are split to fit the destination, never mid-toolhead.

## Sending and retries

How a notification goes out, for anyone looking into a delivery problem.

- **Each destination on its own:** a failing one never holds up another.
  Within one destination, notifications go out in the order they
  happened; faults go ahead of everything else.
- **Attempts:** five, after 0, 6, 16, 30 and 60 seconds. The last one goes
  without the picture, in case the picture is what the server rejects.
- **Wrong password or token** (401, 403, email login rejected): one
  attempt, no retry. It goes to **Pushraker errors** at once.
- **No internet:** when a service on the internet can't be reached,
  Pushraker checks whether there's internet at all (a connection to
  1.1.1.1, 8.8.8.8 or 9.9.9.9, nothing sent). If there isn't, it waits up
  to 10 minutes and tries the same attempt again; the wait isn't
  counted. A self-hosted server on your own network is never held up for
  the internet.
- **Too late to matter:** status notifications (Progress, Layer complete
  and the like) still unsent 5 minutes after they happened are dropped.
  Faults and Print complete never are.
- **Given up:** after the last attempt; the console says why, and
  **Pushraker errors** reports it.

