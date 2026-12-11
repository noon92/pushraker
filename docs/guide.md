# Push Notifications

Print, progress and error notifications with camera snapshots, sent to your
phone through [ntfy](https://ntfy.sh) (the public `ntfy.sh` server or your own),
[Gotify](https://gotify.net) (text only), [Pushover](https://pushover.net), [Telegram](https://telegram.org),
[Discord](https://discord.com), and/or by email (Gmail, Brevo or any SMTP
server), and/or to a webhook for home automation.

![Notifications settings](screenshots/notifications.png)<br>
<sub>Settings page</sub>

**Contents:** [What it provides](#what-it-provides) ·
[Choosing a service](#choosing-a-service) ([Gotify](#gotify),
[Telegram](#telegram), [Webhook](#webhook), [Discord](#discord),
[Email](#email)) · [Templates](#templates) ·
[Custom notifications](#custom-notifications) · [Backup](#backup) ·
[Requirements](#requirements) · [Setup](#setup) ·
[On the printer screen](#on-the-printer-screen-helixscreen) ·
[Features by printer](#features-by-printer) · [Creality Hi](#creality-hi) ·
[Incoming (external) notifications](#incoming-external-notifications) ·
[Self-hosting a push server](#self-hosting-a-push-server)
([ntfy](#ntfy-server), [Gotify](#gotify-server)) · [Security](#security) ·
[Configuration file](#configuration-file) · [Troubleshooting](#troubleshooting)

## What It Provides

| Notification | Image | Notes |
|---|---|---|
| ▶️ Print started | Model preview | The slicer thumbnail, and the slicer's estimated print time and ETA. On the Snapmaker U1 and the Creality Hi the ETA allows for the printer's preparation before it prints (5 and 8 minutes; a rough figure that changes with the calibrations chosen) and is shown as approximate: "ETA ~18:20". With Moonraker's job queue in use: "Print 1/N remaining in queue", counting this one, and their total time. When the file has pauses in it (Orca's *add pause* and *change filament*, or a `PAUSE`, `M601`, `M226`, `M0`, `M1` or `M600` typed in): "⏸️ Print job contains 3 pauses (layers 12, 40 and 55)." With pre-print calibrations chosen when the print job started (Snapmaker U1: bed levelling, extrusion flow calibration): "📐 Pre-print calibrations selected: ..." |
| 📐 Pre-print calibrations finished | Model preview | When the chosen pre-print calibrations are done, before the park, heat-up and priming line (Snapmaker U1). On other printers with a bed mesh, Z tilt or quad gantry level: when the first layer starts, listing what ran and how long, e.g. "Bed mesh (3 min 20 s) done." (what a start macro will run isn't known in advance, so *Print started* doesn't list them); none ran, none sent |
| ⏸️ Print paused / ▶️ Print resumed | Camera | Resumed includes time left and ETA. A pause the file itself asks for comes as "👋 … paused by the print job" instead, with its number, layer and any message the slicer put with it ("Pause 2 of 3 at layer 40, as planned in the print job. \"Insert magnet now\"") — the file wants something from you, like a normal pause doesn't, so its template sets the highest priority (`event.planned`; see [Priority](#priority)). Told apart by where in the file the print job stopped |
| 🔜 Upcoming pause | Camera | Before each pause the file asks for, 1 to 10 layers ahead (default 3): "Upcoming pause 2 of 3 at layer 40, in 3 layers." (the "2 of 3" only when the file has more than one). Once per pause; a pause sooner than that after the start is announced at layer 1. Needs the pause's layer in the file (layer markers, as Orca and Creality Print write them) and the printer's current layer |
| 🎬 First layer started | Camera | Off by default. When the first layer begins, after the start routine (homing, bed mesh, flow calibration can take a while): time to watch it go down. With time left and ETA |
| 🔍 1st / 2nd / 3rd layer complete | Camera | Choose after which layer (default: 2nd). With time left and ETA. When printing by object (Orca's *print sequence: by object*), once per object, counted from the object's own first layer, or once per print job |
| ⏳ Progress | Camera | Off by default. At 25, 50 and/or 75 % (checkboxes under the row), the same percentage as Fluidd and the Snapmaker app, with time left and ETA |
| ⏱️ Status report | Camera | Off by default. Every N minutes of print time (5 to 720, default 30; a pause stops the clock), the first one an interval after the start: progress, layer ("42% complete, layer 120 of 285."), time left and ETA, with the picture |
| ✅ Print complete | Camera | Includes print time, and the prints still in the job queue with their total time. When printing by object: once per object as each one finishes and the next begins ("📦 object complete", with which object, e.g. "Object 2 of 3: Assembly", and time left; the last object's is the Print complete notification itself; `event.object` in the template), or once per print job |
| 🚫 Print cancelled | Camera | |
| 🛏️ Bed cooled | Render | After a print ends (complete, cancelled or failed), once the bed is below the set temperature (default 40 °C): the print can come off. Not when the bed was already below it, when a new print starts first, or when it stays hot for 3 hours. The bed is looked at every 15 seconds |
| 📐 Manual calibrations | Camera | Calibrations started from the touchscreen (bed levelling, XYZ offset, flow, input shaper): "📐 … Bed levelling complete" when one finishes (or hands over to the next queued one), "📐 … failed" when the printer drops into its abnormal state instead, and "👋 … user intervention needed" when one reaches a step that waits for you (brush the nozzle of Toolhead N; the screen waiting for a tap: nothing running in Klipper for more than 15 s). Not for the bed mesh inside a print job's start routine |
| 📣 Incoming (external) notifications | Camera | Sent by G-code and macros (`RESPOND PREFIX=notify MSG="<title> \|\| <message> \|\| <priority>"`), or by another program through its incoming webhook (see [Incoming (external) notifications](#incoming-external-notifications)) |
| 🧵 Filament loaded / unloaded | Spool | Off by default. When filament is loaded into a toolhead's extruder, or unloaded from it. With [AFC](https://github.com/AFCProject/AFC-Klipper-Add-On): when AFC loads a lane into the toolhead or unloads it, named as AFC names it with its tool ("lane2 (T1)"), with the lane's material and weight, or the spool's name and amount from Spoolman. Filament only going into or out of the feeder doesn't count. If nothing is known about what was loaded (e.g. its tag wasn't read), it says "unknown spool loaded". With the toolhead and the filament, drawn as a spool in its colour (a multi-colour filament as wedges, one per colour); with Spoolman, the spool's name and how much is left. Loaded and unloaded can be ticked separately. Not during a print job: runouts and refills have their own notifications |
| 🌡️ Waiting for chamber temperature | Camera | When a print job, before its first layer, has been waiting for a target chamber temperature for 30 s (a wait that ends sooner, e.g. the printer asking for 45 °C in keep-warm mode and giving up at once, sends nothing): from any chamber heater (DragonBreath, Panda Breath, any `heater_generic`, set by `M141`/`M191`) or Snapmaker's own chamber wait (`WAIT_CHAMBER_TEMP`, which only waits with Snapmaker's purifier connected). Nothing is sent when there is no target, e.g. bed-only heating with no purifier: nothing waits then |
| 🌡️ Reached chamber temperature | Camera | When the chamber reaches the target, or is within 5 °C of it when the first layer starts (`M191` releases a few degrees short) |
| ⚠️ Chamber faults | Camera | **Timed out**: the first layer started (or Snapmaker's wait gave up) with the chamber more than 5 °C below target; the print job carries on below target. **Not heating**: no rise of 1 °C in 10 minutes while waiting. **DragonBreath**: a heater fault (with DragonBreath's own fault text) at any time, printing or not; the heater not responding during a print job, or outside one while it was heating. Each says what happens next (printer still waiting, print job continuing, or not printing). A heater that stops heating altogether eventually trips Klipper's heater check: that's the 🛑 Klipper shutdown notification |
| 💨 Drying done | None | Off by default, and only on a printer with a filament dryer that reports to Klipper: the Flashforge VDS through [ff-vds](https://github.com/DIEHARDave/ff-vds). When a chamber's timed dry ends by itself (its minutes ran out), with the chamber's temperature and humidity. A dry stopped early (the VDS screen, `VDS_STOP`) or paused isn't sent |
| ⚠️ Dryer faults | None | Off by default; dryer only. Each new fault of a chamber (humidity sensor, thermistor, over temperature, fan) with the dryer's own code: "Chamber A: over temperature (E004)." Again only after it cleared and came back. A fault already there when pushraker or Klipper starts isn't sent |
| 🔌 Dryer not responding | None | Off by default; dryer only. No answer from the dryer for 30 s (disconnected, a communication fault, its bootloader), and when it answers again |
| 💧 Dryer humidity high | None | Off by default; dryer only. A chamber's humidity at or over the set limit (10 to 90 %, default 40) while it isn't drying: storage getting damp. Once each time it rises to the limit, again only after it fell 5 points below |
| ⚠️ Error | Camera | Faults that pause or stop a print, e.g. filament runout or a dirty bed |
| ⚠️ Warning | Camera | Faults that don't stop a print, e.g. a toolhead contact warning |
| 🛑 Klipper shutdown | Camera | Heater, thermistor and MCU faults, emergency stop |
| 🔌 Power loss recovery | Camera | Sent after boot when an interrupted print can be resumed, with a photo of the part (the camera gets up to 45 seconds to start). On Zmod, Kiln OS and the FLSUN T1 it also gives the height, the print time (T1) and how to resume there |
| 🌡️ Driver running hot | Camera | When an X or Y stepper driver (on a delta, an A, B or C tower's) reaches the set temperature (default 105 °C; TMC2240 and TMC5160 drivers report their own temperature; the TMC2240 warns itself at 120 °C). At any time, printing or not (a calibration or a macro heats them too). Once, then again after the drivers cool 10 °C below the limit, after a pause, or in the next print job, so a driver hovering at the limit doesn't send one after another. Shows both drivers' temperatures |
| 🟢 Printer on | None | When Klipper is ready after the printer was switched on: "The printer booted 1 min 15 s ago." Once per boot, within 10 minutes of it; a Moonraker restart or an update later on sends nothing |
| 🔄 Klipper restarted | None | Off by default. When Klipper is ready again after a restart (`RESTART`, `FIRMWARE_RESTART`, a config save) |
| ▶️ Resumed after power loss | Camera | Sent instead of *Print started* when a recovered print continues (uses the *Resumed* settings), with time left and ETA |
| 🧵 Not enough filament | Spools | Spoolman: when a toolhead the print uses has less filament than the rest of the print needs (red), or only just enough, within 20 g or 5% (orange: "may be insufficient"). Checked at print start, as one notification for all toolheads at risk, and again during the print when a toolhead gets worse. If refill is on, says which spools the printer can refill from, in the order it would use them (exact colour match first, in toolhead order; with "ignore colour", then the nearest colour; each one refilling the next as it runs out), shown as a chain of arrows in the picture, how much each has, and which same-material toolheads the printer will *not* refill from and why (no filament info set, another nozzle, a different vendor or sub-type, or the colour with exact match required), whether it's an exact match or only a compatible spool, and whether together they're enough, or that no refill spool was found. With multiACE, the slots its Quad Replenish would reload the toolhead from (same material and colour, in the order it tries them) are in the chain too, before the other toolheads unless `quad_first` is off; their amounts are not known. A loaded spool that Spoolman shows at 0 g or less is reported once, at print start, as "amount of filament left is unknown" (it isn't used for any other check); turn that warning off in the Spoolman section of the form if you don't track spool weights. Nothing is sent when all spools are fine |
| 🧵 Spool running low | Spool | Spoolman: when a spool is down to a set % of a full spool (default 10%) or a set weight (default 50 g), whichever comes first. Sent once per spool, until it is refilled or replaced, and again at the start of every print job that uses a low spool. Spools that run low at the same time (e.g. at print job start) come in one notification. With refill on, it shows the spool the printer would refill from (or that there is none) |
| 🔄 Switched to backup spool | Spools | When the printer refills a filament from another toolhead mid-print (its own refill, with or without Spoolman). The runout that caused it isn't reported as an error when this row is on: the printer refills by itself within seconds. With Spoolman: the spools' names and remaining weights. With [multiACE](https://github.com/multiace/multiace): also when its Quad Replenish reloads a toolhead from another slot of the ACE ("From ACE 1 slot 4 (Generic PLA) on Toolhead 4. To ACE 1 slot 2 (Generic PLA)."), with the slots it would use next; the runout is held for up to 3 minutes while the ACE loads. With AFC: when a backup lane takes over from a lane that ran out (infinite spool: the lane's *runout lane*), "From lane1 (T0) (PLA). To lane2 (T1) (PLA)." |
| ⬆️ Software updates | None | Off by default. Moonraker's update manager is checked at the set times (default 09:00 every day, in the page's time zone; several times like `09:00, 21:00`, and every day, weekdays or weekends). Lists each entry with an update, `klipper: v0.13.0-120 → v0.13.0-131 (+11 commits)`, and those Moonraker would refuse to update and why (`has local changes`, `not a valid install`). Each update on GitHub links what it changes, as Mainsail does: the commits between the two versions, or a web client's new release. On Discord, Telegram and Gotify the link is on the line's `(+11 commits)` (or its version, with no commit count); in email it's with the links at the end. By default only when something new turns up since the last notification; or at every check that finds updates. Entries can be left out (e.g. `system`). Not while printing: the check waits until the print job is over. Needs `[update_manager]` in moonraker.conf. The webhook only gets it when push or email is on for it. **Check now** under the row looks at once and sends what it finds, even when nothing changed since the last notification (with the saved settings; not while printing; `POST /server/pushraker/updates_check`) |
| 🧵 Spool in MMU ran out | Spools | multiACE: the slot feeding a toolhead has run out of filament at the ACE while the toolhead prints what is left in the filament path — the pause (or Quad Replenish's reload) comes some minutes later. Once per slot, with the slots Quad Replenish would use next, or that the print job will pause when the toolhead runs out. Slots are named as multiACE names them, "ACE 1 slot 2", with the slot's brand and material |

Not every printer can send every row: those that need the Snapmaker U1's
firmware (manual calibrations, filament loaded/unloaded, warnings, power
loss, backup spools, ACE slots) are left off the page on other printers
(a printer with AFC has filament loaded/unloaded and backup spools), and
the chamber, driver and *Bed cooled* rows only show when the printer
has a chamber heater, X/Y (or delta A/B/C) drivers that report their
temperature (TMC2240, TMC5160) or a heated bed. A row left off can still be turned on in
`pushraker.conf`. See [Features by printer](#features-by-printer).

Each notification can be sent by push, by email, or both, with its own
priority (push) and image setting. For example: progress by push only, and
errors by push and email. By default, faults and power loss are also emailed.

- **Time left and ETA**: by the method chosen on the page (default
  *Blend*; on the U1, Snapmaker's own): see
  [Time left and ETA](#time-left-and-eta). This also holds after a
  power-loss recovery, which keeps the print time and progress of the
  interrupted print. The printer's clock often runs on UTC, so ETAs use the **Time zone**
  setting: **Browser** (the time zone of the browser the page was last saved
  from) or one you pick.
- **Error codes** (Snapmaker U1): Error, warning and shutdown notifications include the
  Snapmaker error code in the same format the printer uses
  (`level-module-index-code`, e.g. `0002-0532-0000-0001: detected dirty bed`)
  with the same title and advice the printer's screen shows for that code
  (e.g. `Possible Spaghetti Defect Detected`). Some kinds of fault get an
  emoji before the code: 🌡️ temperature, 💾 storage space, ☁️ cloud, 📐
  calibration, 🍝 spaghetti, 🧵 spool and filament, 🔧 toolhead. Also an
  **Error Index** link to the
  [U1 error code reference](https://wiki.snapmaker.com/en/snapmaker_u1/troubleshooting/u1_error_codes).

  <img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="screenshots/ntfy-error-foreign-object.png" /><br>
  <sub>Error notification</sub>
- **Named pictures**: every picture is sent as a file named with the time,
  printer, notification and print job, e.g.
  `2026-10-22_17-05-03_U1-martha_50pct_Benchy.jpg`, so saved or exported
  images keep their context. Letters, digits, `.`, `_` and `-` only.
- **Snapshots before parking**: For *Print complete* and *Cancelled*, the
  nozzle lifts straight up 15 mm off the part and the snapshot is taken then,
  while the
  printer's own end/cancel moves carry on, so the image shows the part and the
  nozzle doesn't stop over it and ooze onto it. There is no lift if Z is
  not homed, and the lift is reduced near the top of the build volume so the
  stock end/cancel moves stay in range. This needs the print hooks: built
  into the U1 firmware; elsewhere call `_PRINT_END_NTFY` and
  `_CANCEL_PRINT_NTFY` at the start of your end and cancel macros (the
  README). Without them, *Print complete* and *Cancelled* are still sent,
  with the picture taken as the print ends. For *Paused*, the snapshot is taken
  3 seconds after the pause starts, once the nozzle has moved off the part.
- **Images never block a notification**: Images are uploaded as files, so your
  phone doesn't need to reach the printer. If the camera gives no picture,
  the notification still goes out, with the model render when there is a
  print job, and its text ends with "Error sending camera image:
  <reason>". A printer camera picture more
  than a minute old says so at the end of the text ("Camera image from
  74 s ago."; minutes from 2 minutes on).
- **Spoolman**: The Spoolman notifications appear when the
  [Spoolman integration](https://snapmakeru1-extended-firmware.pages.dev/spoolman) (U1) or Moonraker's `[spoolman]` is enabled. They use each toolhead's
  assigned spool and the slicer's per-filament weights, mapped to toolheads
  the way the print was started (including touchscreen remapping). With
  refill on, backup spools count as "any compatible spool" (same material)
  or "same exact spool" (same vendor, material, type and colour), like the
  printer's own setting. Spools are checked once a minute while printing.
  What a toolhead still needs is measured, not guessed: the slicer's
  weight for its filament minus what Spoolman says its spools (including
  a refill spool it moved to) used since the print job started. This
  needs Spoolman to be tracking usage (SpoolLink does); if nothing was
  used 5% into the print job, the checks during the print job are skipped
  and only the check at the start runs. After a power-loss recovery, what
  was used before the power loss isn't known, so only the running-low
  alert is sent.
  Toolheads are numbered 1-4, as on the printer. The pictures show each
  spool in its Spoolman colour, filled to how much is left (in 10% steps of
  a full spool), in red (not enough), orange (may be insufficient or
  running low) or green (enough).

  <img width="340" alt="A spool whose amount Spoolman does not know, reported at print start, in the ntfy app" src="screenshots/ntfy-filament-amount-unknown.png" /><br>
  <sub>Filament amount unknown notification</sub>
- **Long messages**: Pushover allows 1024 characters per message, ntfy
  about 4 KB, and Telegram and Discord about 4000 characters. A not-enough-filament notification that doesn't fit is split
  into several (e.g. "(1/2)", "(2/2)"), never in the middle of a toolhead,
  each with the pictures of its own toolheads. Only if one toolhead's text
  doesn't fit on its own are the file name and spool names shortened with
  "…". Email has no limit.
- **File names** are shown without the `.gcode` extension.
- **Retries**: When the service answers with an error, or can't be reached,
  the notification is retried after 6, 10 and 30 seconds (4 attempts), then
  given up. Push and email are sent and retried separately. If the printer
  has no network at all (e.g. Wi-Fi not connected
  yet after a power loss), each attempt first waits up to 10 minutes for it;
  that wait doesn't count as an attempt. Each attempt waits up to 60 seconds
  for the server's answer before it counts as failed, so a slow image upload
  isn't sent twice. The
  last attempt is sent without the image, in case the image is what the
  server rejects. Notifications are sent one at a time per service, so while
  one is retrying the next ones wait and arrive in order.
- **Links**: ntfy notifications get up to three buttons: **Web UI** and
  **Live Camera** (with a printer URL set) and, for faults, **Error Index**.
  Pushover allows one link: **Web UI** when a printer URL is set, otherwise
  **Error Index** on fault notifications. Emails, Telegram and Discord have
  the same links as ntfy, in the text.

## Destinations

Where notifications go. Add as many as you like under **Destinations**, in
any mix: push services, email accounts and webhooks (two Discord channels,
ntfy and email, ...). Each has its own tab: **Type**, **Name**, **Send to
this destination**, and that service's settings.

- A green dot next to a destination: set up and on.
- On **Stock notifications**, **Push** sends a notification to every push
  destination that's on, **Email** to every email destination. Webhooks
  get every notification.
- **Send Test** on a destination's tab tests that one. The **Send Test** at
  the bottom tests every destination that's on.
- **Remove** waits for **Save & Apply**: the destination is struck out, with
  **Undo**.
- Standalone, the destinations are shared by every printer.

## Choosing a Service

| | Setup | Privacy |
|---|---|---|
| **ntfy.sh** (public server) | None: pick a topic and subscribe to it in the [ntfy app](https://docs.ntfy.sh/subscribe/phone/) | **Public**: anyone who knows or guesses the topic can read the notifications, including images and file names |
| **ntfy** (your own server) | [Self-host ntfy](https://docs.ntfy.sh/install/) | Private, with access control |
| **Gotify** | [Self-host Gotify](https://gotify.net/docs/install), create an application in its web UI for the app token. Text only (see [Gotify](#gotify)) | Private, on your own server |
| **Pushover** | Pushover account and app (30-day free trial, then a one-time purchase per platform), plus an application token | Private to your account |
| **Telegram** | A bot of your own, made in Telegram in a minute (see [Telegram](#telegram)) | Private chat with your bot, or a group you choose |
| **Discord (direct message)** | A bot of your own in the Discord Developer Portal, added to a server you are in (see [Discord](#discord)) | Direct messages to you |
| **Discord (server channel)** | A webhook for a channel on a server you manage (see [Discord](#discord)) | Everyone who can see the channel |

To use the public server, choose **ntfy** and click **Use public server** next
to the Server URL. The settings page asks you to confirm the privacy warning and
keeps showing it under the server field. The public server is fine for
testing; for everyday use, setting up your own ntfy server is a good idea. On
the public server, use a long, unguessable topic: the **Random** button
creates one, and topics shorter than 16 characters are rejected.

<img width="340" alt="Print complete in the ntfy app, with the snapshot taken before the printer parks" src="screenshots/ntfy-complete.png" /><br>
<sub>Print complete notification</sub>

On Gotify, **Min** to **Max** are Gotify's priorities 0, 3, 5, 8 and 10 (low,
moderate, normal, high, emergency); how the Gotify app treats each is set in
the app.

On Pushover, **High** and **Max** both use Pushover's high priority. Pushover's
emergency priority, which repeats until acknowledged, is not used.

Telegram and Discord have no priorities: **Min** and **Low** notifications
arrive without a sound, the others normally.

### Gotify

Enter the server URL (e.g. `https://gotify.example.com`, or with a path if it
sits behind a reverse proxy under one) and an app token: in the Gotify web UI,
**Apps > Create Application**. Notifications are Markdown, with the Web UI and
Live Camera links in the text when a Printer URL is set.

Gotify messages can't carry attachments, so Gotify gets **no pictures**,
whatever image the notification is set to; email and the webhook still get them.

### Telegram

1. In Telegram, open [@BotFather](https://t.me/BotFather) and send `/newbot`.
   Choose a display name and a username ending in `bot` (e.g.
   `martha_u1_bot`).
2. BotFather replies with a **token** (`123456789:ABC...`). Paste it into
   **Bot token**.
3. Open your new bot (BotFather links to it) and press **Start**.
4. Leave **Chat ID** empty and click **Send Test** or **Save & Apply**: the
   chat is found from your Start message. Telegram keeps it for 24 hours; if
   it's older, send the bot any message and try again.

For a group instead (e.g. to share notifications), add the bot to the group,
send a message in the group, then save with **Chat ID** empty. A chat ID can
also be entered by hand: a number, `-100...` for a group or channel, or
`@channelname` for a public channel the bot posts in.

The image comes with the text under it. Messages longer than Telegram's
1024-character caption limit arrive as the image followed by the text.

### Webhook

A webhook is a destination of its own, for Home Assistant, Node-RED, n8n
or your own scripts: add a destination of type **Webhook** and paste the
URL. It gets every notification,
whatever the Push and Email columns say (the receiver picks by `event`),
each as an HTTP POST with a JSON body:

```json
{
  "version": "1.0",
  "title": "✅ U1 complete",
  "message": "Benchy\nPrint time: 1h 12m",
  "type": "success",
  "event": "complete",
  "printer": "U1",
  "web_ui": "http://u1/",
  "live_camera": "http://u1/webcam/webrtc",
  "attachments": [{"filename": "snapshot.jpg", "mimetype": "image/jpeg", "base64": "..."}]
}
```

`type` is `info`, `success`, `warning` or `failure`; `event` is the
notification (`started`, `first_layer`, `progress_25`, `paused`, `complete`,
`error`, `filament_low`, ...; `test` for Send Test). The links appear when a
printer URL is set, and `error_index` on faults. The URL's own query
parameters and a `user:password@` login are kept. Priority isn't sent.

### Discord

Discord has two options. Discord's bots can only message people they share a
server with, so both need a server: any server works, including an empty
one you create just for this (**+** in the server list, **Create My Own**).

**Direct message** (notifications come to you privately, from your own bot):

1. Open the [Discord Developer Portal](https://discord.com/developers/applications)
   and click **New Application**. Name it (e.g. `U1-martha`) and create it.
2. Go to **Bot** and click **Reset Token**, then **Copy**. Paste it into
   **Bot token**. The token is shown only once; if you lose it, reset it
   again.
3. Click **Save & Apply**. If the bot isn't in a server yet, the error
   message includes a link: open it, pick your server, and click
   **Authorize**. Then save again.
4. **Send to (user ID)** can stay empty: messages go to the account that made
   the bot. To send to someone else, enter their user ID (with **Developer
   Mode** on under **Settings > Advanced**, right-click them and choose
   **Copy User ID**). They must share a server with the bot.

If the test says the bot can't message you, check that the server you added
the bot to allows direct messages from its members (the server's name >
**Privacy Settings** > **Direct Messages**).

**Server channel** (notifications are posted in a channel):

1. In Discord, open the channel's **Edit Channel** (the gear icon) >
   **Integrations** > **Webhooks** > **New Webhook**.
2. Optionally rename it (notifications show the printer name either way),
   then click **Copy Webhook URL** and paste it into **Webhook URL**.
3. Optionally, a **Mention** for high and max priority notifications, so
   they notify you even if the channel is muted: your user ID, `role:` and a
   role ID, `everyone` or `here`.

Each Discord notification is one message with a coloured bar (green when
complete, orange for pauses, cancellations and spool warnings, red for
faults and not enough filament, grey otherwise) and the image.

### Status card

Discord messages and emails also get the printer's state under the text:

- **Status**, **Extruder** and **Bed** temperatures (with the target while
  heating). With several toolheads, the one in use, named: **Toolhead 2**.
- During a print: **Progress**, **Print time**, **ETA** and **Layer**.
- After a print: **Total time**.
- The **File**.

On Discord the ETA shows in each reader's own time zone; in email, in the
printer's.

When the card is on, the text leaves out what the card shows (the file
name, the ETA). Other services get the full text.

It's on for every notification. Turn it off for one under **Status card**
in its editor, or from its template: `{% set card = false %}`. In a
template, `event.card` is yes in the text sent with the card:
`{% if not event.card %}, ETA {{ job.time.eta }}{% endif %}`.

### Email

Email is sent through an SMTP server, so it works with any email provider.

<img width="520" alt="Not enough filament, by email, with the spools the printer would refill from" src="screenshots/email-not-enough-filament.png" /><br>
<sub>Not enough filament notification, by email</sub>

The form has presets:

| Provider | Server | Username | Password | From |
|---|---|---|---|---|
| **Gmail** | `smtp.gmail.com:587`, STARTTLS | Your Gmail address | An [app password](https://myaccount.google.com/apppasswords) (needs 2-Step Verification), not your Google password | Your Gmail address |
| **Brevo** | `smtp-relay.brevo.com:587`, STARTTLS | Your SMTP login (`…@smtp-brevo.com`) | An SMTP key, under [SMTP & API](https://app.brevo.com/settings/keys/smtp) | A sender verified in Brevo |
| **Other** | Your provider's SMTP server; usually port 587 with STARTTLS or 465 with SSL/TLS | | | |

On **Brevo**, also check **Security > Authorised IPs**
(https://app.brevo.com/security/authorised_ips): if IP blocking is on, Brevo
rejects the printer with `525 Unauthorized IP address`. Allow your
network's public IP, or turn the blocking off (most home connections get a
new public IP from time to time, which would block email again).

Emails can go to up to 5 addresses. Each email is a card with a coloured bar for the kind of notification (green when complete, orange for pauses, cancellations and spool warnings, red for faults), the image inside it, and the links as buttons. Mail apps that don't show HTML get a plain-text version.

Emails about one print are one conversation in your email app: they share
the subject (printer and file name, e.g. `U1: Benchy`) and the notification
itself is the heading of the email. Bed cooled joins it too, however long
after the print it comes. Faults join the print's conversation
while it prints and up to 2 minutes after it ends, and a power loss joins
the print it interrupted; other emails (e.g. an idle warning) have the
notification as their subject.

## Time left and ETA

Notifications say how long the print has left and when it should finish
("~41m left, ETA 21:52"; the ETA needs the time zone the page saves, and
reads "+1d 02:15" past midnight). How "time left" is worked out is a
setting on the page, **Print time remaining estimation method**; the
printer picks the default (marked on the page) and may add a method of its
own. The ⓘ next to each method explains it; in short:

| Method | How | Notes |
|---|---|---|
| Blend | the slicer's estimate until 30 % of the file, then a weighted mix of slicer, filament and pace, leaning on the pace as the print goes on (KlipperScreen's "auto") | the most accurate on tested prints; the default on printers without a method of their own |
| Slicer | the slicer's estimated print time minus the time printed | early by the length of the start routine, which the slicer doesn't know about |
| Slicer from first layer | the same, counted from when layer 1 began | the start routine (heating, bed scan, calibrations) doesn't count against the estimate |
| File | time printed ÷ file progress − time printed (Fluidd's and Mainsail's "file") | the pace so far; wild early, good late |
| Filament | the same by filament used ÷ the file's filament total | |
| M73 | the slicer's own `M73 R` time-left markers in the file, at the current position | PrusaSlicer, OrcaSlicer and their forks write them; a file without them uses Blend |
| Snapmaker (U1 only, its default) | the slicer's estimate × the share of the file still to print | what the touchscreen shows; drifts on prints that run slower than sliced |

On nine prints replayed from a U1's logs, Blend was within ±7 minutes
from the halfway point on, the Snapmaker method within ±40, File within
±98 (and ±344 at 10 %).

Every method is available to templates whatever the setting:
`job.time.remaining.blend`, `job.time.remaining.snapmaker`, …, and
`job.time.remaining.default` (the one selected; `job.time.remaining`
alone is the same). `job.time.eta` follows the selected method.

## Templates

Every value a template can use, with examples: [values](values.md);
which printers have which: [values by printer](values-by-printer.md).

Each notification's title and contents are [Jinja](https://jinja.palletsprojects.com/en/stable/templates/)
templates, the same language as Klipper macros. Each row's **Edit**
button opens the editor: **Title**, **Contents**, **Image** and a
**Preview** with the printer's live values (a sample print job when none
is running, and a sample of what the notification is about). A red `*`
on **Edit** marks a notification that differs from its default; **Reset**
puts it back. Only what you change is stored: everything else follows the
defaults, including new defaults in later versions.

<img width="760" alt="The editor for Print started" src="screenshots/editor-print-started.png" /><br>
<sub>Notification template editor</sub>

The **Values** tree inserts a value at the cursor (in the title or the
contents, whichever you used last), with a format where there's a choice.
The **Jinja** buttons insert `if`, `elif`, `else`, `for each` and
`{# comment #}`; inside an `if`'s condition, **Compare** inserts `==`,
`and`, `"text"` and so on. Inside a `for` loop, the tree starts with the
loop item's values.

```jinja
{{ job.file }}
{# Only when the slicer said how long #}
{% if job.time.estimated %}
Estimated {{ job.time.estimated|duration("H:MM") }}, ETA {{ job.time.eta }}
{% endif %}
Bed {{ printer.heater_bed.temperature|round|int }}°C, cavity {{ printer["temperature_sensor cavity"].temperature|round(1) }}°C
{% for f in job.filaments %}
{{ f.extruder|toolhead }}: {{ f.material }} {{ f.name }}, {{ f.grams|round|int }} g
{% endfor %}
```

- `{{ … }}` prints a value, `{% … %}` is logic, `{# … #}` a comment.
- The title can span lines (an `if` around it); it's sent as one line.
- A line holding only tags and comments leaves nothing behind (no empty
  line); blank lines you type stay.
- A value that isn't available reads `n/a` and counts as false:
  `{% if job.plate %}` skips it, `|default("none")` replaces it.
- A template with a mistake can't be saved (the editor says where). One
  that fails when sent (a value of the wrong kind, say) sends the default instead, with "⚠️ Template error (sent the default): line …" under it.
- Templates run sandboxed, with a time and size limit: they read values,
  they can't change anything.
- Templates never delay a notification: everything is read in one query
  (5 seconds at most). Long texts are cut to the service's limit
  (Pushover: 1024 characters).

### Names

| Name | What |
|---|---|
| `printer.*` | Klipper's objects, exactly as in macros: `printer.heater_bed.temperature`, `printer["temperature_sensor cavity"].temperature`, `printer.extruder1.target` ([status reference](https://www.klipper3d.org/Status_Reference.html)). Any object works, in the tree or not |
| `job.*` | the print job ([Print job values](#print-job-values)), while one runs or is paused and for 5 minutes after it ends |
| `extruders.*` | every toolhead ([Toolheads](#toolheads)) |
| `event.*` | what this notification is about ([event](#event)) |
| `machine.*` | the printer ([machine](#machine)) |
| `mmu.*` | each MMU and its slots ([MMU](#mmu)) |
| `pushraker.*` | pushraker's settings, and what each notification sent ([pushraker values](#pushraker-values)) |

Numbers start at 1: `job.filament1` is the slicer's first filament,
`job.queue.job1` the next print job in the queue.

### Priority

The priority in the notification's editor (under Image) is the default.
A template can set its own, for that
one notification, with `set` (`min`, `low`, `default`, `high`, `max`), in
the title or the contents, outside any `for` loop:

```jinja
{% if event.planned %}
{% set priority = "max" %}
{% endif %}
```

Print paused's default template does exactly that for pauses written into
the print job's file. `{% set timezone = "Europe/Warsaw" %}` gives that
notification's ETAs in another time zone.

<img width="340" alt="A pause written into the print job, sent at the highest priority, in the ntfy app" src="screenshots/ntfy-paused-by-print-job.png" /><br>
<sub>Paused by the print job notification</sub>

### Topic

ntfy and Telegram only, with push notifications on. **Topic** under the
image sends one notification somewhere else than the default: on ntfy,
another topic on the same server; on Telegram, a topic of the chat, by its
ID, in groups with topics turned on (forum-style groups). Empty: the
default. A template can set it too, like the priority:
`{% set topic = "u1-errors" %}`. Email and the webhook aren't affected. In
`pushraker.conf`: `<notification>_topic`.

### Filters

Jinja's own (`round`, `int`, `default`, `join`, `length`, `upper`,
`replace`, `first`, `sum`, …: [list](https://jinja.palletsprojects.com/en/stable/templates/#list-of-builtin-filters)),
and:

| Filter | Example |
|---|---|
| `duration(pattern)` | a time: `D` days, `H` hours, `M` minutes, any case, doubled = two digits; the largest carries the total; other text prints as typed, text in double quotes never counts as a field. 3 days 4 hours 5 minutes: `"M"` → `4565`, `"H:MM"` → `76:05`, `"D H:MM"` → `3 4:05`. Without a pattern: `76h 05m`. Seconds are dropped |
| `clock(pattern)` | the ETA, in your time zone: `"HH:MM"` → `09:05`, `"H:MM"` → `9:05`, with `+1d ` when it's tomorrow |
| `toolhead(pattern)` | a toolhead name, or a list, by number from 1: `"Toolhead #"` (the default) → `Toolhead 2`, `"T#"` → `T2`. Without the filter: Klipper's name (`extruder1`) |
| `pct(decimals)` | a 0–1 value (fan speed, heater power) as a percentage: `0.42` → `42%` |
| `plural(one, many)` | `job.pauses.count\|plural("a pause", "pauses")` → `a pause`, `3 pauses` |
| `ordinal` | `2` → `2nd` |
| `lines` | a list, one item per line |

A list prints comma-separated (`extruders.names` → `extruder, extruder1`);
`|map("round", 1)|list` rounds each item.

### Images

<img width="760" alt="The editor for Spool in MMU ran out, with Graphic chosen as its image" src="screenshots/editor-spool-in-ace-slot-ran-out.png" /><br>
<sub>Template editor, with the spool picture as the image</sub>

Under **Image**, by thumbnail: **None**, **Render** (the slicer's
picture of the model; print job notifications only), **Camera** (a
snapshot; pick the camera, or the printer's, set as **Default camera** on the
page), **Graphic** (the spool picture, for filament notifications), with
**Show filament remaining** for the amounts on it. Colours follow the
running-low threshold (orange at or under it, green above).

A template can change the image for one notification, like the priority:
`{% set image = "render" %}` (`none`, `render`, `camera`, `graphic`;
`graphic` only where the notification draws a spool picture). With no
camera picked, **Camera** uses the **Default camera** set on the page.

**Status card**, under **Priority**: the printer's state under the text on
Discord and in email (see [Status card](#status-card)). Greyed out when
neither Discord nor email is on.

### CodeMirror

**Install CodeMirror** above the contents box swaps it for a code editor
with line numbers, colours and autocomplete (≈330 KB, MIT). It's
downloaded from this pushraker version's release on GitHub, checked
against its checksum, updated with pushraker, and removable from
**Manage CodeMirror**. Templates work the same without it.

### Toolheads

`extruders.*` is every toolhead, used by the print job or not, in
toolhead order, as lists: `extruders.names`, `.count`, Klipper's
`.temperatures` `.targets` `.powers` `.nozzle_diameters`, and the
filament loaded: `.filaments` (names) `.materials` `.vendors` `.colors`
`.grams_left` `.grams_full` `.percent_left` `.slots`. A toolhead with
nothing loaded is left out of the filament lists.

One toolhead: Klipper's fields are under `printer`
(`printer.extruder1.temperature`) and also under `extruders`
(`extruders.extruder1.temperature`); what pushraker adds is under
`extruders`:

| Name | Value |
|---|---|
| `extruders.extruder1.filament.name` `.material` `.vendor` `.color` | the filament loaded in that toolhead |
| `extruders.extruder1.filament.grams_left` | filament left on its spool (Spoolman) |
| `extruders.extruder1.filament.grams_full` | the spool's full weight: `1000` for a 1 kg spool, `2000` for 2 kg (Spoolman) |
| `extruders.extruder1.filament.percent_left` | 0 to 100: what's left of the spool; none when its full weight isn't known |
| `extruders.extruder1.slot` | multiACE: the slot feeding it ("ACE 1 slot 3") |

`extruders.current` is the toolhead in use, with all the same values:
when the printer is on extruder1, `extruders.current.filament.material`
is `extruders.extruder1.filament.material`. `{{ extruders.current }}`
prints its Klipper name; `|toolhead` makes it "Toolhead 2". In a custom
notification's When:

```jinja
extruders.current.filament.percent_left < 10
```

On the Snapmaker U1 the printer knows the loaded filament from its RFID
tag or the screen. `{% for e in extruders %}` goes through the toolheads
(`e.name`, `e.temperature`, `e.filament.name`, `e.slot`, …).

### Print job values

Generated by pushraker, not Klipper values.

| Name | Value |
|---|---|
| `job.file` | the file name, without folder and extension |
| `job.progress` | progress through the file, 0–100 |
| `job.layer` `job.layers` | current layer, total layers |
| `job.plate` | the plate type it was sliced for (Bambu Studio, OrcaSlicer and its forks) |
| `job.time.remaining` | time left, by the selected method ([Time left and ETA](#time-left-and-eta)) |
| `job.time.remaining.blend` … | time left by one method; `.default` for the selected one |
| `job.time.elapsed` | print time so far (stops while paused) |
| `job.time.estimated` | the slicer's estimate for the whole print job |
| `job.time.eta` | when it should finish |
| `job.time.started` | when it was sent to print (Moonraker's job history); the date too when that was another day |
| `job.time.sliced` | when the file was sliced, from its header: PrusaSlicer's (UTC) in your time zone, Orca's as the slicer wrote it; none for Cura |
| `job.filaments` | the filaments the job uses, in slicer order: a list to loop over, or `.names` `.materials` `.colors` `.grams` `.count` `.total_grams` |
| `job.filament1.name` `.material` `.color` `.vendor` `.grams` | one filament by its number in the slicer |
| `job.filament1.extruder` | the toolhead it prints with (`extruder2`; `\|toolhead` → `Toolhead 3`) |
| `job.filament1.slot` | multiACE: the slot feeding it |
| `job.filament1.nozzle_temperature` `.nozzle_diameter` `.bed_temperature` | its slicer settings |
| `job.extruders.names` `.count` | the toolheads the job uses |
| `job.pauses` | pauses written into the file (M600, PAUSE, M601…): `.count`, `.layers`, and a list to loop over (each: `layer`, `message`, `kind`); `job.pause1.layer` … one by number |
| `job.preprint` | pre-print calibrations chosen (Snapmaker U1); on other printers, once the first layer starts, the ones that ran with how long ("Bed mesh (3 min 20 s)") |
| `job.state` | Klipper's: `standby`, `printing`, `paused`, `complete`, `cancelled`, `error` |
| `job.pause.planned` | while paused: the pause was written into the file (M600, PAUSE, M601…); then also `.number`, `.layer`, `.kind`, `.message` |
| `job.objects` | exclude-object objects: `.count`, `.names`, `.current`, `.by_object` |
| `job.queue.remaining` | print jobs waiting in Moonraker's job queue after this one |
| `job.queue.list` | their names |
| `job.queue.time` `.eta` `.grams` `.meters` `.materials` | all of them: slicer time, when the last should finish, filament, each material once |
| `job.queue.next.name` `.time` `.eta` `.grams` `.meters` `.materials` | the next one |
| `job.queue.job1.name` … | one by position (same fields as `next`) |

Per-filament values come from the slicer's settings at the end of the
G-code file (OrcaSlicer, Snapmaker Orca, Bambu Studio, PrusaSlicer): what
the file was sliced with, not necessarily what the printer does (in a
multi-material print one filament's bed temperature wins). A file
without them reads `n/a`.

### event

What the notification is about; the **⚡ This notification** branch of
the tree lists what each one has. For example:

| Notification | event |
|---|---|
| Error, Warning, Klipper shutdown | `event.kind`, `event.file`, `event.fault.code` `.title` `.details` `.message` `.text` |
| Print cancelled | `event.kind`, `event.file`, `event.fault` (when a fault caused it) |
| Layer complete, Progress | `event.layer`, `event.progress` |
| Upcoming pause | `event.layer` (now), `event.layers_left`, `event.layers_before` (the setting), `event.pause.number` `.layer` |
| Print complete | `event.object.name` `.number` `.count`: an object finished (printing by object); none for the print job |
| Print paused | `event.planned` (a pause written into the file), `event.pause.number` `.layer` `.kind` `.message`; any other pause: `event.reason` (why, empty when unknown), `event.reason_source` (`macro`, `happy_hare`, `afc`, `runout_sensor` or `console`), `event.reason_detail` (the sensor's name) — see [Why a print paused](#why-a-print-paused) |
| Incoming (external) notifications | `event.title` `event.message` `event.priority` `event.source` (`gcode`, or the incoming webhook's name) `event.webhook` |
| Manual calibrations | `event.calibration.name` `.result` `.next` |
| Driver running hot | `event.limit`, `event.drivers` (each: `name`, `temperature`, `hot`) |
| Printer on | `event.uptime` (how long ago the printer booted, e.g. `1 min 15 s`) |
| Power loss recovery | `event.file`; on Zmod, Kiln OS and the FLSUN T1 also `event.z` (mm, `12.40`), `event.duration` (T1 only), `event.resume` (how to resume) |
| Bed cooled | `event.kind` (how the print ended: `complete`, `cancelled`, `error`), `event.file`, `event.limit` (the set temperature), `event.temperature`, `event.cooled_in` (how long it took) |
| Chamber | `event.chamber.temperature` `.target`; faults: `.kind` `.stalled_minutes` `.waiting` |
| Dryer (all four) | `event.dryer` (e.g. `VDS`), `event.chamber` (`A`, `B`), `event.temperature`, `event.humidity`, `event.minutes` (left); faults: `event.fault`, `event.fault_code`; not responding: `event.kind` (`lost`, `back`), `event.seconds`, `event.error`; humidity: `event.limit` |
| Filament loaded / unloaded | `event.loaded`, `event.extruder`, `event.filament.name` `.grams_left` `.grams_full` `.spool_id`; AFC: `event.lane.label` `.name` |
| Not enough filament, Spool running low | `event.count`, `event.issues` (each: `extruder`, `name`, `grams_left`, `grams_needed`, `status`, `refill`, `backups`, `together`, `blockers`, …) |
| Switched to backup spool | `event.ace`, `event.afc`, `event.from` / `event.to` (`label`, `extruder`, `name`, `spool_id`, `grams_left`; AFC: `lane`) |
| Spool in MMU ran out | `event.extruder`, `event.slot.label` `.name`, `event.next`, `event.quad_replenish.on` `.where` |
| Software updates | `event.count`, `event.updates` (each: `name`, `text`, `version`, `remote`, `kind`, and `url` when GitHub has what it changes), `event.problems` (the same, and `why`) |

### pushraker values

Each notification by its name (the editor's Name: `pushraker.complete`,
`pushraker.bed_cooled`; a custom one's own, `pushraker.benchy_detected`):

| Name | Value |
|---|---|
| `.enabled` | push or email ticked |
| `.push` `.email` | ticked (whether push or email is on for the printer: `pushraker.push.enabled`, `pushraker.email.enabled`) |
| `.priority` `.image` `.camera` | as set |
| `.fired` | sent since pushraker started (yes / no); `.fired.time` when it last was (`.hour`, `.date`… as in `event.time`), `.fired.ago` seconds since |
| `.count` `.job_count` | times sent since pushraker started, and in this print job |
| `.failed` | the last one didn't get through (yes / no); `.failed.count` how many didn't |
| `.when` `.when.state` | custom: the condition, and whether it was true when last evaluated |
| `.evaluate` | custom: `poll`, `layer`, `tool`… |

And pushraker's own: `pushraker.enabled` (the main switch),
`pushraker.version`, `pushraker.started` (`.ago`),
`pushraker.push.enabled` `.service` `.server` `.topic`,
`pushraker.email.enabled` `.to`, `pushraker.last` (the last notification
sent, with `.fired`, `.failed`… as above), `pushraker.failed` (the last
one sent didn't get through; `.count`: all that didn't).

⚠️ What was sent is forgotten when Moonraker restarts. A custom
notification can't take a name pushraker uses (`complete`, `push`…).

Print complete ends with this, when Bed cooled will be sent:

```jinja
{% if (pushraker.push.enabled and pushraker.bed_cooled.push) or (pushraker.email.enabled and pushraker.bed_cooled.email) %}

Notification will be sent via {% if pushraker.push.enabled and pushraker.bed_cooled.push and pushraker.email.enabled and pushraker.bed_cooled.email %}push & email{% elif pushraker.push.enabled and pushraker.bed_cooled.push %}push{% else %}email{% endif %} when bed has cooled
{% endif %}
```

### machine

`machine.name` (the page's printer name), `.model`, `.hostname`, `.ip`,
`.pushraker_version`, `.moonraker_version`, `.klipper_version`,
`.links.web_ui` `.camera` `.errors`.

### MMU

Each MMU (multi-material unit) the printer has, with its plugin
installed: multiACE (`ace`), AFC (`afc`), Happy Hare (`happy_hare`, the
Qidi Box among others).

- `mmu.<type>.<id>`: one MMU, by its own identifier: `mmu.happy_hare.unit0`,
  `mmu.afc.Turtle_1`, `mmu.ace['1']` (ACE 1).
- `mmu.list`: all of them, to loop over; `mmu.count`.
- Each: `.name`, `.model`, `.slot_count`, `.active_slot`, `.slots`.
- Each slot: `.number` (from 1; AFC: the lane's name), `.label`
  (`QIDI-0 slot 2`), `.status` (`loaded`, `ready`, `empty`, `unknown`),
  `.material`, `.color`, `.vendor`, `.name`, `.spool_id`, `.grams_left`,
  `.active`.

`event.mmu`: the MMU a notification is about (a spool ran out, a backup
took over, filament loaded on AFC), with `.slot` the slot it's about.

```jinja
{% for s in mmu.happy_hare.unit0.slots %}
{{ s.label }}: {{ s.material or "empty" }}
{% endfor %}
```

### event.time

When the notification was set off (not when its template happens to be
read), in its time zone (the page's, or one the template sets).
`{{ event.time }}` is the clock time (`23:05`); its parts: `.hour`,
`.minute`, `.date` (`2026-11-11`), `.day`, `.month`, `.month_name`,
`.year`, `.weekday` (`Wednesday`), `.weekday_number` (1 Monday to 7
Sunday), `.timezone`, `.timestamp` (Unix seconds). Every notification has
it, custom ones' When too.

```jinja
{% if event.time.hour < 7 %}
{% set priority = "low" %}
{% endif %}
```

## Custom notifications

Notifications of your own, under **Custom** at the end of the table. **➕
Add custom notification** opens the editor with three more fields:

- **Name**: letters, digits and `_`, starting with a letter, after a fixed
  `pushraker.`. It's the notification's name in the table, and G-code sends
  it as `pushraker.<name>`. Renaming a saved one warns first: G-code and
  macros that use the old name stop working, and pushraker can't change
  them.
- **When**: a condition, as in an `if` (without `{% if %}`). **State**
  under it shows what it is now, True or False, with the printer's values
  (and the sample print job when none is running). Next to When, choose
  when it's evaluated:
  - **every 5 seconds**: sent when it turns true; a condition that is
    already true when pushraker starts isn't. Empty: never true; sent only
    from G-code.
  - **at an event**: sent each time it's true at that event. Empty: every
    time.

    | Evaluate | When | `event.*` |
    |---|---|---|
    | on each layer change | while printing, from layer 1 | `layer`, `previous_layer` |
    | on each tool change | while printing, from layer 1 (not the U1's toolhead calibrations before it) | `toolhead`, `previous_toolhead` (Klipper's names: `extruder1`; `\|toolhead` for "Toolhead 2") |
    | on each object change | printing by object: as each object starts | `object`, `previous_object` (each: `name`, `number`, `count`) |
    | when an object is excluded | from the screen, Mainsail, Fluidd or G-code, also while paused | `object` |
    | on each 1% of progress | while printing | `progress` (0 to 100) |
    | on each console message | each line Klipper writes to the console | `message` |

    `event.trigger` is the event (`layer`, `tool`...). Every 5 seconds
    misses things that come and go between two looks; an event doesn't:
    `job.layer % 5 == 0` at each layer change is every 5th layer.
- **Send**: each time it turns true (at most 1/min; at an event: each time,
  at most 1/10 s), once per print job, once per print job (resets after a
  pause), or at most every # minutes.

```jinja
printer.heater_bed.temperature < 40 and not printer.heater_bed.target
job.progress >= 90 and job.filaments.count > 1
printer["temperature_sensor cavity"].temperature > 55
```

At an event:

```jinja
job.layer % 5 == 0
extruders.current.filament.material == "TPU"
event.object.number == event.object.count
"Probe" in event.message
```

From G-code or a macro, whatever its condition, as `pushraker.<name>` (in
any case; a plain name does nothing, so a word can't set one off by
chance):

```
RESPOND PREFIX=notify_custom MSG=pushraker.bed_cool
```

Jinja after the name is added at the end of the notification. It can do
anything a template can: values, `{% if %}`, `{% set priority = 'high' %}`
(what it sets wins over the template's), `\n` for a line break. Inside
`MSG="…"` use single quotes for strings, and in a macro wrap it in
`{% raw %}…{% endraw %}`:

```
RESPOND PREFIX=notify_custom MSG="pushraker.bed_cool Layer {{ job.layer }}{% set priority = 'high' %}"
```

On the public ntfy.sh server, G-code can't set the topic.

Its title, contents and image work like any other notification's, with
`event.name` (its name), `event.trigger` (`condition`, `gcode`, `webhook`,
or the event it was evaluated at) and the event's values. In
`pushraker.conf` each is a section of its own:

```ini
[pushraker custom bed_cool]
notification: on, default, no_email
evaluate: poll
when: printer.heater_bed.temperature < 40
title: 🔔 {{ machine.name }} {{ event.name }}
contents: Bed {{ printer.heater_bed.temperature|round|int }}°C
image: camera
camera:
card: true
repeat: change
```

`evaluate`: `poll` (every 5 seconds), `layer`, `tool`, `object`,
`excluded`, `progress` or `console`. `repeat`: `change`, `job`,
`job_pause`, or a number of minutes.

## Why a print paused

A pause that isn't written into the print job's file says why, when
something tells: "Why: Filament ran out (filament_sensor)." The first of
these that answers:

1. **A macro said so**, just before it paused (within a minute): the
   message of `_NTFY_PAUSE_REASON MSG="Lane 2 ran out"` (in
   `pushraker.cfg`), or of the line it writes,
   `RESPOND PREFIX=notify_pause MSG="Lane 2 ran out"`. Used for that one
   pause.
2. **Happy Hare**: its reason for the pause, as it gives it.
3. **AFC**: its error message, when AFC is in an error state.
4. **A runout sensor** (`filament_switch_sensor`,
   `filament_motion_sensor`) that ran out in the 30 seconds before and is
   still empty: "Filament ran out", with the sensor's name. An empty
   sensor alone doesn't count: on a printer with an MMU, sensors are
   empty in normal use. Its picture is the empty spool of the toolhead
   in use, instead of the camera (unless the row's picture is None, or
   its template sets one).
5. **A Klipper error** (`!! …` in the console) in the 10 seconds before.

Nothing else (a pause from the web page or the printer's screen, most
macros): just "paused", as before. In a template: `event.reason`,
`event.reason_source`, `event.reason_detail`.

## Incoming (external) notifications

Notifications sent from outside pushraker: by G-code and macros, or by
another program through its incoming webhook. They go out through the
**Incoming (external) notifications** row: its push and email checkboxes, its
priority, its title and contents templates. In a template, `event.source`
says who sent it: `gcode`, or the incoming webhook's name; `event.webhook`
is yes for an incoming webhook.

### From G-code and macros

Any Klipper macro or G-code line (a farm loop, an ejection macro, the
slicer's start or end G-code) can send a notification with Klipper's
`RESPOND` command and the prefix `notify`:

```
RESPOND PREFIX=notify MSG="Print ejection complete || Ejected {printer.print_stats.filename}"
RESPOND PREFIX=notify MSG="Print ejection failed || Plate still occupied, queue paused || max"
```

- Fields are separated by ` || ` (space, two pipes, space): the title (before
  the first separator), the message, and optionally a priority (`min`, `low`,
  `default`, `high` or `max`) as the last field. Without one, the row's
  **Default** priority is used. The image is the one set in the row's
  editor; the row's title and contents templates wrap what the macro sends
  (`event.title`, `event.message`).
- `\n` in the message is a line break (in the title, a space).
- Keep file names in the message, not the title. Don't use `;` anywhere:
  Klipper ends the line there.
- In macros, Klipper's own Jinja works (`{printer.print_stats.filename}`);
  in the slicer's custom G-code, its placeholders (`{input_filename_base}`).
- pushraker's values (`job`, `extruders`, …) work too: write the Jinja
  inside `{% raw %}…{% endraw %}` so Klipper passes it on, and pushraker
  renders it:
  `RESPOND PREFIX=notify MSG="{% raw %}Ejected {{ job.file }} || ETA of the next: {{ job.queue.next.eta }}{% endraw %}"`.
  `{% if %}` works, and so does `{% set %}`, as in a template: `priority`
  (it picks that priority's row), `image`, `topic`, `timezone`. On the
  public ntfy.sh server a G-code message can't set its topic: anyone can
  read any topic there, and a G-code file from someone else could send your
  printer's details to theirs.
  From the console, without a macro, no `{% raw %}` is needed:
  `RESPOND PREFIX=notify MSG="Bed {{ printer.heater_bed.temperature|round|int }}°C || {% if job.layer > 10 %}{% set priority = 'high' %}{% endif %}Line one\nLine two"`.
  Inside `MSG="…"`, write strings in single quotes: Klipper drops double
  quotes. `#` ends the line for Klipper, so no `{# comments #}`.
- On a printer without push notifications, or with them off, the line is only
  console output: nothing fails.
- **Allow from G-code and macros**, on the **General** tab, turns this off
  (on by default). Then only incoming webhooks can send external notifications,
  and `notify_custom` lines are ignored too.

### Incoming webhooks

Each program that may send notifications gets a secret URL of its own: on
the **General** tab, under **Incoming (external) notifications**, type a name (e.g. `Obico`) and press
**Add incoming webhook**. Give the program its URL (**Copy**). The ✕ deletes
it: that program can't send any more, and a new one gets a new URL. It
can't be renamed.

The program sends a POST with JSON to its URL:

```
curl -X POST "http://<printer>/server/pushraker/hook?key=<key>" \
  -H "Content-Type: application/json" \
  -d '{"title": "Possible spaghetti", "message": "Box Riser, layer 352", "priority": "high"}'
```

- `title`: required. `message`: optional.
- `priority`: `min`, `low`, `default`, `high` or `max`. Without one, the
  row's **Default** priority.
- `image`: `camera`, `none`, or a picture of its own as base64 (JPEG or
  PNG, up to 10 MB; a `data:image/...;base64,` address works too).
  Without one, the row's image.
- To send one of your custom notifications instead:
  `{"notification": "bed_cool", "values": {"where": "Box Riser"}}`. Its
  template sees each value as `event.<name>` (`event.where`),
  `event.trigger` as `webhook` and `event.source` as the webhook's name.
  A name that doesn't exist sends the external notification instead,
  titled with that name.
- The answer says whether it was queued: `{"queued": true, "notification":
  "macro_high"}`, or `"queued": false` with why (that row is off).
- The URL is the only lock: anyone who has it can send notifications, so
  keep it private. It needs no Moonraker login, so a program outside your
  network can use it if it can reach the printer. The URLs are kept in
  `pushraker.secrets`, never in `pushraker.conf` or a backup.

Unlike G-code, it works while Klipper is shut down or restarting, and
doesn't wait behind a long heat-up or macro.

Home Assistant, in `configuration.yaml`:

```yaml
rest_command:
  printer_notify:
    url: "http://<printer>/server/pushraker/hook?key=<key>"
    method: POST
    content_type: application/json
    payload: '{"title": "{{ title }}", "message": "{{ message }}", "priority": "{{ priority | default(''default'') }}"}'
```

## Backup

**Pushraker › Backup & Reset**. **Backup ▾** puts saved settings in a
file: choose the printers (when there's more than one) and what goes in:

- **General settings**: name, camera, time zone and the rest.
- **Stock notifications**: which are on, where they go, priority,
  templates and their settings.
- **Custom notifications**.
- **Destinations**: all of them.

Then **Download**, **Send by push** (ntfy, Telegram or Discord; Pushover
and Gotify can't send files) or **Send by email**. Save & Apply first to
include changes on the page.

Never in a backup: tokens, passwords and webhook URLs. Restoring on
another pushraker, or after a reset, needs them entered again.
A topic on the public ntfy.sh server is in it: anyone with the file can
read that topic.

**Restore / Import…** opens a backup (any version) and lists the printers
in it. Choose which printer here each one goes onto, or Don't restore. A
backup from another model gets a warning: some settings won't work
there. Restore works after a 5-second countdown and happens at once (no
Save & Apply). Tokens, passwords and webhook URLs stay as they are; a
restored destination with none here is switched off until you enter them.

## Reset

**Reset…** puts the chosen parts of the chosen printers (general
settings, stock notifications, custom notifications), and/or every
destination with its tokens and passwords, back to how pushraker came.
It works after a 5-second countdown and happens at once.

**One notification** can go in a file of its own: **Export ▴** in its
editor (Download, Send by push, Send by email; what's in the editor, with
a warning when that includes unsaved changes; never addresses, tokens,
server settings or its topic), and **Restore / Import…** under Pushraker › Backup & Reset,
which takes a notification file as well as a backup. Importing says
what the file is and what doesn't fit this printer (older or newer
pushraker, another printer model, a notification this printer can't send,
values it doesn't have or this version doesn't know, settings this
version doesn't use). A stock notification replaces that one; a custom
one replaces the one with its name (both after a 5-second countdown), or
is added. Like Restore, it lands on the page: Save & Apply saves it. The
format, with examples: [notification files](notification-files.md),
which also has [a prompt to paste into an AI assistant](notification-files.md#writing-one-with-an-ai-assistant)
so it writes one for you.

**Restore / Import…** with a backup file loads it onto the page (with a
notification file, it imports that one notification, as above). ⚠️ All
settings are replaced by the backup's (excluding tokens, passwords and the webhook URL,
which stay as they are; a saved token isn't kept for a backup whose ntfy or
Gotify server is on another host). Cameras this printer
doesn't have (the default, or a notification's) are replaced by the ones
set here. A backup from another printer model (backups record the model
they were made on; one without counts as a Snapmaker U1's) also keeps this
printer's **Printer URL**, or fills in this printer's own web page when it
has none. The dialog says where the backup is from and which of its
notifications this printer can't send. Nothing is saved until you click
Save & Apply.


## Diagnostics

**Pushraker › About › Download diagnostics** puts everything a developer
needs to fix a problem, or to add support for a printer, in one .zip:
every log (older rotated ones too), the configuration files, the last
file printed, Klipper's and Moonraker's state (every object's values,
versions, print history, system info) and pushraker's settings.

Removed: passwords, tokens, keys, IP and MAC addresses, Wi-Fi names. It
may still contain identifying information: check it before you send it. pushraker never sends it anywhere; it's
only downloaded (Share… appears where the device can share files).
## Requirements

- For images on a **self-hosted ntfy** server, attachments must be enabled
  (`base-url` and `attachment-cache-dir` in the server's `server.yml`, see
  [ntfy server](#ntfy-server)). Otherwise notifications arrive without
  images.
- For camera images, a camera from **Default camera**: Moonraker's
  webcams that give a picture (on the U1 firmware the internal camera is
  `case` with the default **paxx12** service, see
  [Camera Support](https://snapmakeru1-extended-firmware.pages.dev/camera_support)),
  the printer's own (the Creality Hi's *Printer camera*, chosen by
  default), or a camera server found on the printer (ports 8080/8081,
  nginx `/webcam/`). A webcam that only shows a web page (Fluidd's
  "iframe"), or whose snapshot address gave no picture when Klipper
  started, isn't offered unless it is already chosen.
- For *Layer complete*, the slicer must emit `SET_PRINT_STATS_INFO`
  layer information (the Snapmaker U1 Orca profile includes it), or the
  printer's firmware must count layers itself (Creality's does: see
  [Creality Hi](#creality-hi)).
- For print-by-object (*Layer complete* and *Print complete* for each
  object), the slicer's **Exclude objects** (label objects) setting must
  be on, so the G-code marks each object (Snapmaker Orca has it on by
  default). The print sequence is read from the file's config block.

## Setup

Push notifications are [pushraker](https://github.com/noon92/pushraker), a
Moonraker component, tested on the Snapmaker U1 and the Creality Hi. The
Snapmaker U1 Extended Firmware includes it (each firmware release brings
the pushraker release it was built with); on the Creality Hi, install it
with one command over SSH ([Creality Hi](#creality-hi)). Other printers
are untested (see the [README](../README.md#supported-printers)). Nothing
is sent until you set it up:

1. Open the settings page: on the U1 firmware, **Push Notifications** from
   the Links list at the top of
   [Firmware Config](https://snapmakeru1-extended-firmware.pages.dev/firmware_config) (`http://<printer>/notifications/`);
   on the Creality Hi, `http://<printer>:7125/server/pushraker/page`.
   (Elsewhere: `/server/pushraker/page` on Moonraker's port, or your own
   nginx alias; see [Installing on the printer](install-on-printer.md#other-printers-pip).)
   The page has tabs for **General**, **Destinations**, **Stock
   notifications**, **Custom notifications** and **Plugins**.
   On **General**, check **Enable notifications**. Under **Destinations**,
   click **Add destination** and choose its **Type**
   ([Destinations](#destinations)):
   - **ntfy**: enter your **Server URL** (e.g. `http://192.168.1.10:8080`), or
     click **Use public server** for ntfy.sh. Keep the default **Topic** (`printer`),
     or enter or generate another, and
     subscribe to it in the ntfy app. On your own server, choose
     **Authentication**: none, an access token (`tk_...`), or username &
     password.
   - **Gotify**: enter the **Server URL** and an **App token** (see
     [Gotify](#gotify)).
   - **Pushover**: enter your **User key** and the **Application API token**,
     and optionally a device name.
   - **Telegram**: see [Telegram](#telegram).
   - **Discord**: see [Discord](#discord).
2. For email, add a destination of type **Email**, choose the **Email
   provider**, and enter the username, password, From and To (see
   [Email](#email)).
3. Optionally set a **Printer URL** for the links (**General**). On first setup it is the
   printer's web page: its own for printers pushraker knows, otherwise the
   address you opened the page with (from Moonraker's port: a web page
   found on the printer instead). Clear it for no
   links, or pick another from **Fill in**: this page's address, or the IP
   address of each of the printer's network interfaces (e.g. `wlan0`, `eth0`,
   or a VPN's, such as `tailscale0`). Printers pushraker knows (the Snapmaker
   U1, the Creality Hi) have their web page built in: it is the field's
   placeholder, the first **Fill in** choice (e.g. **Fluidd**:
   `192.168.0.220:4408` on the Hi), and filled in on first setup and after
   restoring another model's backup. On other printers (untested), when the
   page is opened from Moonraker's own port, **Fill in** offers the web
   pages it found on the printer instead, e.g. **Fluidd (port 4408)**: the
   **Web UI** button should open the web UI, not Moonraker. The buttons work wherever your phone can
   reach that address: a LAN address only on the same network, a VPN address
   wherever the phone is on the VPN. Telegram does not make links from an
   address without a dot (such as `http://u1`); the page warns about it.
4. On **Stock notifications**, choose which notifications you want (**Push**
   and/or **Email**), with priority and image.
5. Click **Send Test** to check the connection. It sends a test to each
   destination that's on, at **Max** priority. On failure, the log shows the service's response
   (e.g. `forbidden, error=40301` for an ntfy token without write access to
   the topic, or `535` for a wrong email password).
6. Click **Save & Apply**. Settings take effect at once, during a print
   job too: nothing restarts.

### Mainsail sidebar link

With Mainsail, pushraker can add **Push notifications** to Mainsail's
sidebar (a bell, near the bottom). Off by default: set **Mainsail sidebar
link** (on the **General** tab) to **Shown**. It opens this settings page in a new
tab: `/server/pushraker/page` on the address Mainsail was opened with, so
it works whatever the printer's address or port.

- It is an entry in `config/.theme/navi.json` (Mainsail's custom links),
  added at once when the setting is Shown (`mainsail_link: shown` in
  pushraker.conf), and again at each Klipper start. Other entries in that
  file are kept.
- **Hidden** (the default) takes it out again at once.
- `.theme` may be a theme's own git checkout: `navi.json` is then left out
  of that theme's git status (`.git/info/exclude`). A theme that ships its
  own `navi.json` is left alone, without the link.
- Uninstalling pushraker takes the link out.
- **Standalone:** the link opens this printer's page on the computer
  pushraker runs on, `http://<pushraker address>:<port>/p/<printer>/`. The
  **pushraker address** is on the Pushraker tab: the address you open
  pushraker with, without the port (by default, the one your browser
  used). A theme's own git checkout isn't checked
  standalone.
- Fluidd has no custom sidebar links, so there is nothing to add there.

To stop all notifications, uncheck **Enable notifications**. On the U1
firmware, pushraker updates with the firmware; elsewhere, run the install
command again (install.py), or `pip install -U pushraker`.

### Printer URL

The address the **Web UI** and **Live Camera** buttons open. **Fill in**
offers the printer's web page and each of its network addresses.
- **At home only:** the printer's LAN address (e.g. `192.168.1.50`).
- **Away from home too:** an address your phone can reach from anywhere,
  such as the printer's [Tailscale](https://tailscale.com/) address or
  MagicDNS name (`tailscale0` in **Fill in**, if the printer runs
  Tailscale), or your own reverse proxy.
- **Off the printer (standalone):** **Fill in** offers the printer's
  addresses, not those of the machine pushraker runs on.
- Empty: no buttons.

## Plugins

- **Harnesses** are for printers (Snapmaker U1, Creality Hi); **plugins**
  are for extra hardware ([AFC](https://github.com/ArmoredTurtle/AFC-Klipper-Add-On);
  power loss recovery on Zmod, Kiln OS and the FLSUN T1).
- Neither is part of pushraker's download: pushraker downloads only what
  your printers need, checked against checksums in its release.
- A harness comes with the printer that needs it, and goes when the last
  printer using it is removed.
- The **Plugins** tab lists the plugins (standalone: under **Pushraker**,
  since they're shared by all printers). Changes take effect when Klipper
  next restarts.
- **Third-party plugins:** add one by its GitHub repository's address.
  Only add plugins you trust. It's then listed, marked *Third party*,
  with **Remove**.

**Without internet on the printer:** install them ahead of time:

```
python -m pushraker extensions install snapmaker_u1
python -m pushraker extensions list
```

## Standalone (off the printer)

pushraker can run on another machine (an always-on computer, a
Raspberry Pi, Docker) and watch one printer or several through their
Moonraker. Nothing needs installing on the printer, so no SSH access.
Installing it: [Installing standalone](install-standalone.md). Then open
`http://<that machine>:4665/`: the **Pushraker** tab.

**Adding printers**
- **Scan** lists the printers on your network under **Found printers…**;
  pick one. Or choose **Manually enter IP address** and type it (add
  `:port` if its Moonraker isn't on a usual port).
- **Name:** how pushraker identifies the printer, in its notifications and
  on these pages.
- **Authentication:** only if the printer asks for it: an API key, or a
  user name and password.
- **Add printer** checks the printer answers, then lists it as *Added when
  you save*. Add as many as you like.
- **Save & Apply** asks, for each new printer, whether to add its
  [macros](#print-end-macros), then adds them all in one window and
  reports how each went. **Discard changes** drops everything not saved.
- A printer with no harness for its model still works as a plain Klipper
  printer.
- Each printer gets its own tabs (settings, notifications) in the list on
  the left. **Destinations** are every printer's: their own accordion,
  under **Pushraker**.

**pushraker port** (4665) and **pushraker password** (off) are on the same
tab. In Docker, the port is set by `docker run`: the first number of
`-p 4665:4665`. The password protects every page except incoming webhooks,
which have their own keys.

### Print-end macros

Some printers need a few added Klipper macros for pushraker to take a
picture of completed or canceled prints (with the print head out of the
way). Adding them changes two things on the printer:
- a file, `pushraker.cfg`, in its config folder;
- one line, `[include pushraker.cfg]`, in `printer.cfg`.

Nothing else is changed, and nothing at all without you pressing **Add
macros**. Klipper uses them after its next restart. Your PRINT_END and
CANCEL_PRINT macros also need to call `_PRINT_END_NTFY` and
`_CANCEL_PRINT_NTFY` (the file says how); pushraker doesn't edit your
macros. **Remove macros** on the printer's General tab takes both out
again.

**Off the printer, some things work differently:**
- **Creality Hi camera:** taken from its live view (WebRTC). The library
  for it (about 50 MB) is downloaded the first time a Hi is added; the
  camera works once it's there.
- **Snapmaker U1 power loss:** the interrupted file comes from the
  printer's record when it's in the config folder, else from Moonraker's
  job history.
- **Snapmaker U1 fault texts:** pushraker's own copy of the touchscreen's
  texts (on the printer, the touchscreen's file itself).
- **Only on the printer:** Zmod's recovery record.

## On the printer screen (HelixScreen)

On a printer with [HelixScreen](https://github.com/prestonbrown/helixscreen),
pushraker's settings can be on the touchscreen too: a **Notifications**
page and a home tile. A tap on a row opens its choices; a pick is saved at
once.

- **Notifications**: every notification this printer can send, in the
  settings page's groups: push off, or on with a priority, and email on
  or off when there's an email destination.
- **General**: notifications on or off, each destination on or off, and
  **Send a test notification**.

Destinations, messages and custom notifications are set up on the web
settings page.

**Adding it:** the printer's **General** tab shows **Printer screen** when
the printer has HelixScreen: **Add to HelixScreen** puts pushraker's plugin
in HelixScreen's plugins folder. Then turn it on in HelixScreen:
**Settings › Plugins › pushraker**, and add the tile from the home
screen's edit mode if you want it. **Remove from HelixScreen** takes it out
again. It works with pushraker on the printer and standalone. Needs
HelixScreen 1.1.0 or newer. The screen plugin was first written by
[DIEHARDave](https://projects.die-hard.net).

## Features by printer

What each printer profile gives. ✅ yes, ➖ partly or when the printer
has it (see the notes), ❌ no. The Snapmaker U1 and Creality Hi columns
are tested. **"Other (untested)"** is what the code's generic profile, for
a Klipper printer with no profile of its own, is written to do; it hasn't
been tested on any printer.

**Notifications**

| Notification | Snapmaker U1 | Creality Hi | Other (untested) |
|---|---|---|---|
| Print started | ✅ with the calibrations chosen | ✅ | ✅ |
| Pre-print calibrations complete | ✅ | ✅ bed mesh | ➖ ¹ |
| Paused / Resumed | ✅ | ✅ | ✅ |
| First layer started, Layer complete, Upcoming pause | ✅ | ✅ | ➖ ² |
| Progress, Status report | ✅ | ✅ | ✅ |
| Print complete, Print cancelled | ✅ | ✅ from the job event | ✅ |
| Bed cooled | ✅ | ✅ | ➖ heated bed |
| Incoming (external) notifications | ✅ | ✅ | ✅ |
| Manual calibrations (touchscreen) | ✅ | ❌ | ❌ |
| Filament loaded / unloaded | ✅ | ❌ | ➖ ⁹ |
| Not enough filament, Spool running low | ➖ Spoolman | ➖ Spoolman | ➖ Spoolman |
| Switched to backup spool | ✅ | ❌ | ➖ ⁹ |
| Spool in MMU ran out | ✅ | ❌ | ❌ |
| Chamber: waiting, reached, faults | ✅ | ❌ no chamber | ➖ ³ |
| Error | ✅ coded faults | ✅ | ✅ |
| Warning (coded, print continues) | ✅ | ❌ | ❌ |
| Klipper shutdown | ✅ | ✅ | ✅ |
| Power loss recovery | ✅ | ❌ | ➖ ⁸ |
| Driver running hot | ✅ | ❌ no reporting drivers | ➖ ⁴ |
| Printer on, Klipper restarted | ✅ | ✅ | ✅ |
| Software updates | ➖ ¹⁰ | ➖ ¹⁰ | ➖ ¹⁰ |

**Everything else**

| Feature | Snapmaker U1 | Creality Hi | Other (untested) |
|---|---|---|---|
| Camera picture | ✅ Moonraker webcam | ✅ the camera's live stream | ➖ ⁵ |
| Live Camera link | ✅ | ✅ the Hi's live page (:8000) | ➖ ⁵ |
| Render (the file's picture) | ✅ | ✅ from the file | ✅ |
| Time left and ETA | ✅ Snapmaker method by default | ✅ | ✅ |
| Layers in the text and templates | ✅ | ✅ Creality's count | ➖ ² |
| Print-end and cancel snapshots (print hooks) | ✅ | ❌ ⁶ | ➖ ⁶ |
| Excluded and per-object notifications | ✅ | ✅ | ✅ |
| Toolheads, filament and spools in templates | ✅ | ➖ Klipper's values only | ➖ Klipper's values only |
| Printer URL default and Fill in | ✅ `http://<host>/` | ✅ Fluidd `http://<host>:4408/` | ➖ ⁷ |
| Settings page | `http://<printer>/notifications/` | `http://<printer>:7125/server/pushraker/page` | `/server/pushraker/page` on Moonraker's port, or an nginx alias |
| Install | built into the Extended Firmware | SSH one-liner (`install.py`) | SSH one-liner or pip (both untested there) |

¹ Bed mesh, Z tilt and quad gantry level, from stock Klipper's messages, when the printer has them; reported at the first layer with how long each took.
² When the file sets them with `SET_PRINT_STATS_INFO` (the slicer's start and layer-change G-code), or the printer's Klipper counts layers itself.
³ A chamber heater (`heater_generic`, set by `M141`/`M191`) or a DragonBreath.
⁴ TMC2240 or TMC5160 drivers on X/Y, or on a delta's A/B/C towers (they report their temperature).
⁵ A Moonraker webcam whose snapshot gives a picture, or a camera server found on the printer (ports 8080/8081, nginx `/webcam/`). WebRTC-only cameras need a printer profile.
⁶ *Print complete* and *Print cancelled* are sent from the print's end either way; the snapshot before the printer parks needs `_PRINT_END_NTFY` / `_CANCEL_PRINT_NTFY` called from your macros (`install.py --klipper` adds the macro file).
⁷ Fill in offers the web pages found on the printer (never Moonraker's port).
⁸ Zmod (Flashforge AD5X, Adventurer 5M, Creator 5: its `klipper_data.json`, resume with `ZRESTORE`), Kiln OS (the `ad5x_resume` object, resume with `RESUME_INTERRUPTED CONFIRM=1`) and the FLSUN T1 (`was_interrupted` in `save_variables`, resume on its screen). Sent at the first Klippy ready within 10 minutes of boot.
⁹ With [AFC](https://github.com/AFCProject/AFC-Klipper-Add-On) (its `AFC` object and lanes): AFC's loads and unloads outside a print job and its backup lanes taking over.
¹⁰ When Moonraker has `[update_manager]`; without it the row is left off the page.

## Creality Hi

pushraker runs on the Creality Hi's stock firmware: no custom firmware, and
nothing of Creality's is upgraded or replaced.

### Install

Turn on root access in the printer's settings, log in over SSH as
`root`, and run:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install.py').read())"
```

It checks that the printer isn't printing, installs pushraker, restarts
Moonraker (Fluidd reconnects after a few seconds), and prints the
settings page's address: **`http://<printer>:7125/server/pushraker/page`**.
Then set it up as in [Setup](#setup), from step 1.

What it changes:

- `/usr/share/moonraker/components/pushraker.py`: one small file that loads
  pushraker.
- `/usr/share/moonraker/moonraker.conf`: a `[pushraker]` section (the
  original is kept as `moonraker.conf.bak-pushraker`).
- `/mnt/UDISK/pushraker-install/`: pushraker itself.
- Your settings: `/mnt/UDISK/printer_data/config/pushraker.conf` (and the
  tokens and passwords in `/mnt/UDISK/printer_data/pushraker.secrets`).

Klipper's configuration and Creality's macros are not touched.

**After a firmware update**, run the same command again: the update
removes the first two, and your settings stay.

**To update pushraker**, run the same command again.

**To remove it**, add `--uninstall` after the command (your settings stay;
`--purge` removes them too):

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install.py').read())" --uninstall
```

### What works on the Hi

- Every notification service. With an ntfy access token, pushraker sends
  the token itself (the Apprise version the Hi ships can't).
- **Render** and **time left** for files from Creality Print, OrcaSlicer
  and Snapmaker Orca: pushraker reads the picture and the slicer's estimate
  from the file itself (on any Moonraker that doesn't know these slicers).
- **Layers** (*First layer started*, *Layer complete*, `job.layer`): from
  Creality's own layer count.
- **Pre-print calibrations**: the bed mesh Creality's start routine runs
  (on prints started from Fluidd or Mainsail, every time) is reported at
  the first layer with how long it took (*Pre-print calibrations
  complete*).
- **Printer URL**: Fluidd's address, `http://<the Hi's IP>:4408/`, filled
  in on first setup and the first **Fill in** choice. The Hi's port 80 is
  Creality's own service, not a web page.
- **Camera**: **Printer camera**, the Hi's own, selected by default (choose
  *None* for no pictures: it stays). The
  picture comes from the Hi's own camera, through the firmware's own ffmpeg. With a Printer URL set,
  notifications get a **Live Camera** link to the Hi's own live view
  (port 8000), which plays in any browser.
- **The picture** is the camera's current frame, read from the Hi's own
  live stream (the one its live view plays); nothing is written. Only if
  that fails does pushraker fall back to Creality's capture, which during
  a print with timelapse on adds a frame to the timelapse file and removes
  it again: if it coincides with Creality's own per-layer frame, it leaves
  it, so the timelapse video may very rarely contain one extra frame
  (1/15 s). If the capture fails too while printing with timelapse on, or
  just after a print, the Hi's last per-layer picture is sent, and when
  that is more than a minute old the text ends with e.g. "Camera image
  from 74 s ago: Creality takes one per layer." Otherwise there is no
  picture, and the text says why.
- Notifications for hardware the Hi doesn't have (a chamber heater, driver
  temperatures) are left off the page.
- Print hooks (the print-end snapshot lift) are not installed on the Hi;
  *Print complete* and *Print cancelled* are sent all the same.
- **Bed cooled** also comes after pushraker was updated while the bed was
  still hot: the watch resumes when Moonraker restarts (a print that ended
  less than 3 hours ago).

## Self-hosting a push server

A server of your own keeps notifications (camera pictures and file names
included) private. It runs anywhere Docker runs: a home server, a NAS, a
Raspberry Pi. The printer only needs to reach it, and your phone needs to
reach it from wherever you want notifications: on your home network, over
[Tailscale](https://snapmakeru1-extended-firmware.pages.dev/vpn), or from the internet behind HTTPS.

### ntfy server

1. **Create a folder** for it (e.g. `ntfy/`) with this `docker-compose.yml`:

   ```yaml
   services:
     ntfy:
       image: binwiederhier/ntfy
       container_name: ntfy
       command: serve
       environment:
         - TZ=Etc/UTC
       volumes:
         - ./cache:/var/cache/ntfy
         - ./etc:/etc/ntfy
       ports:
         - 8080:80
       restart: unless-stopped
   ```

2. **Configure it** in `etc/server.yml`:

   ```yaml
   base-url: "http://192.168.1.10:8080"   # address of your ntfy server
   cache-file: "/var/cache/ntfy/cache.db"
   auth-file: "/var/cache/ntfy/user.db"
   auth-default-access: "deny-all"        # nobody reads or writes without a login
   attachment-cache-dir: "/var/cache/ntfy/attachments"
   # upstream-base-url: "https://ntfy.sh" # needed for the iPhone app (step 7)
   ```

   `base-url` and `attachment-cache-dir` are both needed for the pictures:
   without them ntfy rejects attachments and notifications arrive without
   images. Behind a reverse proxy, set `base-url` to the public HTTPS address
   and add `behind-proxy: true`.

3. **Start it**: `docker compose up -d`.

4. **Create a user and a token for the printer**:

   ```
   docker exec -it ntfy ntfy user add --role=admin you
   docker exec -it ntfy ntfy token add you
   ```

   The second command prints a token (`tk_...`). An admin can read and write
   every topic. For a printer account that can only post to its topic, use
   `ntfy user add printer`, `ntfy access printer u1 write-only` and
   `ntfy token add printer` instead (each after `docker exec -it ntfy`).

5. **On the settings page**: a destination of type **ntfy**, Server URL
   `http://192.168.1.10:8080`, Topic `u1`, Authentication **Access token**,
   and paste the token. **Send Test**.

6. **On your phone**: install the ntfy app, add your server (Settings >
   Manage users, with your login), and subscribe to the topic. On Android, turn
   on *instant delivery* for the subscription so notifications don't wait for
   the phone's background sync.

7. **iPhone: relay through ntfy.sh, or notifications won't alert.** iOS
   doesn't let the ntfy app stay connected to your server in the background,
   and only ntfy.sh can wake it (through Apple's push service). Without this,
   notifications show up when you open the app, but never alert. Your
   `etc/server.yml` for an iPhone:

   ```yaml
   base-url: "http://192.168.1.10:8080"   # address of your ntfy server
   cache-file: "/var/cache/ntfy/cache.db"
   auth-file: "/var/cache/ntfy/user.db"
   auth-default-access: "deny-all"
   attachment-cache-dir: "/var/cache/ntfy/attachments"
   upstream-base-url: "https://ntfy.sh"
   ```

   `base-url` must be exactly the server address you added in the iPhone
   app: ntfy.sh matches the two by it. Then restart the server (`docker
   compose restart`, or `docker restart <container>` if you started it with
   `docker run`). Your server then sends ntfy.sh
   only the message ID and a hash of the topic, never the message itself;
   ntfy.sh wakes the app, and the app fetches the notification from your
   server. Android doesn't need this. See ntfy's
   [iOS instant notifications](https://docs.ntfy.sh/config/#ios-instant-notifications).

**Reaching it from outside your home**: either over [Tailscale](https://snapmakeru1-extended-firmware.pages.dev/vpn) (use
the server's Tailscale address on the settings page and in the app), or behind a
reverse proxy with HTTPS (Caddy, nginx, Cloudflare Tunnel). Behind Cloudflare,
keep its *Browser Integrity Check* in mind: it blocks requests from clients it
doesn't recognise as browsers (error 1010), which can catch scripts and
`curl` tests; the printer's own sends are not affected.

### Gotify server

```yaml
services:
  gotify:
    image: gotify/server
    container_name: gotify
    environment:
      - GOTIFY_DEFAULTUSER_PASS=change-me
    volumes:
      - ./data:/app/data
    ports:
      - 8081:80
    restart: unless-stopped
```

Start it with `docker compose up -d`, sign in to `http://<server>:8081` as
`admin` with that password (and change it), then **Apps > Create
Application** and copy the app token. On the settings page: a destination
of type **Gotify**, the Server URL and the token. Install the Gotify app on Android
and log in to the same server; Gotify has no official iPhone app. Gotify
notifications are text only (see [Gotify](#gotify)).

## Security

- On `ntfy.sh`, notifications are public to anyone with the topic name (see
  above).
- On your own ntfy server, give the printer a dedicated user with
  **write-only** access to its topic, e.g.
  `ntfy access u1-printer u1-printer write-only`.
- For email, use an app password or SMTP key, which you can revoke on its
  own, rather than your account password.
- Telegram and Discord bot tokens and the Discord webhook URL let anyone
  who has them send messages as the bot. If one leaks, reset it (BotFather
  `/revoke`, Developer Portal **Reset Token**, or delete the webhook).
- Tokens, passwords and the webhook address are kept in
  `printer_data/pushraker.secrets` (`/home/lava/…` on the U1,
  `/mnt/UDISK/…` on the Creality Hi; mode 0600, readable by
  Moonraker only), never in `pushraker.conf`, a backup or an exported
  notification, and the settings page never
  receives them back (only whether one is saved). Moonraker does not serve
  files outside its config folder. The page talks to Moonraker, so
  Moonraker's own authorization applies: anyone who can reach Fluidd can
  change where notifications go. If your network isn't trusted, turn on
  Moonraker's authorization (on the U1 firmware: **Web Authentication**
  under **Settings > Remote Access**); the page then asks for an API key.
- A saved token or password is only reused for the service and server it
  was entered for: switching the push service, the ntfy server, or the
  email server, port, security or username asks for it again, so a secret
  is never sent to another host.

## Configuration File

Settings are stored in `printer_data/config/pushraker.conf` (visible in
Fluidd's and Mainsail's config editor; the component re-reads it when it
changes, so it can be edited by hand too). Tokens and passwords are in
`printer_data/pushraker.secrets` (mode 0600, outside the config folder, so
Moonraker never serves it; see Security).

```ini
[pushraker]
enabled: true
printer_url: http://100.64.0.10
camera: case                 # a camera name from the page; none: no camera; empty: the printer's own, if it has one
name: U1
layers_complete: 2
driver_temp: 105             # °C, X or Y stepper driver
bed_cool_temp: 40            # °C, the bed after a print (Bed cooled)
dryer_humidity: 40           # %, a dryer chamber that isn't drying (Dryer humidity high)
upcoming_pause_layers: 3     # layers before each pause in the file (Upcoming pause)
update_times: 09:00          # Software updates: when to check (HH:MM, comma-separated)
update_days: daily           # daily, weekdays, weekends, or days: mon, wed, fri
update_notify: changes       # changes: only when something new turns up; always
update_ignore:               # update manager entries left out, e.g. system, mainsail
# When printing by object: each | once
first_layer_objects: each
complete_objects: each
email_enabled: true
email_host: smtp.gmail.com
email_port: 587
email_security: starttls
email_username: you@gmail.com
email_from: you@gmail.com
email_to: you@gmail.com
webhook_enabled: false
progress_marks: 25,50,75     # the Progress row's percentages
time_left:                   # time-left method; empty for the printer's default
console: all                 # Klipper console lines about sends: all | failures | none
mainsail_link: hidden        # "Push notifications" in Mainsail's sidebar: shown | hidden
# <notification>: on|off (push), <priority>, email|no_email
started: on, default, no_email
paused: on, default, no_email
error: on, max, email
...
# Templates and images, where they differ from the defaults (\n for a line break):
# <notification>_title, _contents, _image (none|render|camera|graphic),
# _camera (a camera name from the page), _remaining (true|false),
# _card (true|false: the status card on Discord and email)
started_contents: {{ job.file }}\nToolheads: {{ job.extruders.names|toolhead }}
paused_image: none
error_card: false
complete_camera: case
...

# Each destination: its type, name, on or off, and its service's settings
# (its token or password is in pushraker.secrets, as <id>.secret,
# <id>.email_password or <id>.webhook_url)
[pushraker destination push]
type: ntfy                   # ntfy, gotify, pushover, telegram, discord, discord_dm, email, webhook
name: ntfy
enabled: true
server: https://ntfy.example.com
topic: u1-printer
auth: token

[pushraker destination d2]
type: email
name: Email
enabled: true
email_host: smtp.gmail.com
email_port: 587
email_security: starttls
email_username: me@gmail.com
email_from: me@gmail.com
email_to: me@gmail.com
```

Settings from before destinations (one push service, email and webhook in
`[pushraker]`) become destinations the first time they're read.

The component builds one [Apprise](https://github.com/caronc/apprise)
URL per enabled notification and destination from this (Discord uses
pushraker's own `discordwh://` and `discorddm://` senders, and ntfy with an
access token uses its own `pntfy://` where the installed Apprise can't
send the token). Where the pieces are: on the U1 firmware, `[pushraker]` in
`extended/moonraker/05_pushraker.cfg` (a link to the firmware's copy) and
the fixed macro file `extended/klipper/05_pushraker.cfg`; elsewhere,
`[pushraker]` in `moonraker.conf` and the macros in
`printer_data/config/pushraker.cfg`, included from `printer.cfg`
(`python -m pushraker install`; install.py only with `--klipper`). The
macros are the `_PRINT_END_NTFY` and `_CANCEL_PRINT_NTFY` [print hooks](https://snapmakeru1-extended-firmware.pages.dev/klipper_hooks),
which the component tells what to do (`SET_GCODE_VARIABLE` on
`_NTFY_HOOKS`) whenever the settings change, so no setting ever needs a
Klipper or Moonraker restart.

For other services
(Slack, Matrix, etc.), add your own Moonraker
[`[notifier]`](https://moonraker.readthedocs.io/en/latest/configuration/#notifier)
section (on the U1 firmware, in a separate file in `extended/moonraker/`, see
[Klipper and Moonraker Custom Includes](https://snapmakeru1-extended-firmware.pages.dev/klipper_includes)).

## Troubleshooting

- **Console**: Fluidd and Mainsail's console shows each notification as
  it's sent, e.g. `Sent notification "✅ U1 complete" to ntfy, email, with
  picture`, and each failed attempt with a few words on why, e.g. `!! Failed
  to send notification "✅ U1 complete" to email (timed out), attempt 2/4,
  will retry in 10 seconds`. **Reports to Klipper console** on the page (`console`
  in pushraker.conf) keeps these lines down: `all` (the default), only the
  failures (`failures`, the lines starting `!!`), or `none`.
- **Nothing arrives**: use **Send Test** first. Then check Moonraker's log
  (`printer_data/logs/moonraker.log`) for lines starting with
  `[pushraker]`.
  Each notification is logged per service, e.g. `error (email): sent`, or as
  `attempt N failed` for each retry and `send failed after 4 attempts` (with
  the service's error just before each). A notification that was
  deliberately skipped is logged as `not sent, ...` with the reason, e.g. an
  error already reported by the pause it caused.
- **Self-hosted ntfy, iPhone: notifications are in the app but don't
  alert**: the server needs `upstream-base-url: "https://ntfy.sh"` (see
  [ntfy server](#ntfy-server), step 7).
- **No emails**: check the spam folder, and use **Send Test**: `535` means
  the username or password was rejected (Gmail needs an app password, Brevo
  an SMTP key). On Brevo, `525 Unauthorized IP address` means Brevo's IP
  blocking is on: allow your IP, or turn the blocking off, under
  **Security > Authorised IPs**.
- **Telegram: "Open your bot in Telegram and press Start"**: the bot has no
  message from you in the last 24 hours. Send it any message and try again.
- **Discord: "the bot can't message you"**: the bot isn't in a server you
  are in, or that server doesn't allow DMs from its members (see
  [Discord](#discord)).
- **Notifications arrive without images**: read the last line of the text
  ("Error sending camera image: …" says why the camera gave none); check the
  camera service, and on a self-hosted ntfy server that attachments are
  enabled.
- **No layer-complete notification**: the G-code file has no
  `SET_PRINT_STATS_INFO` lines; enable layer information in the slicer
  (not needed on Creality's firmware, which counts layers itself).
