[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Share a notification

# Share a notification, or have an AI write one

A notification can be saved as a file, with its settings and its text. You can
give the file to somebody else or keep it as a copy. An AI assistant can also
write such a file for you, from a plain request.

- [Share a notification](#exporting-and-importing)
  - [Save it as a file](#exporting-and-importing), and [open one](#open-a-notification-file)
  - [What is in the file](#what-a-file-holds), and what never is
- [Have an AI assistant write one](#writing-one-with-an-ai-assistant)
- **For AI assistants, and for writing a file by hand**
  - [The format](#the-format): [a stock notification's settings](#a-stock-notifications-settings), [a custom notification's](#a-custom-notifications-settings), [templates](#templates)
  - [Examples](#examples)
  - [Rules for AI assistants](#rules-for-ai-assistants)

<a id="exporting-and-importing"></a>

## Share a notification

1. On the printer's **Stock notifications** or **Custom notifications** tab,
   press **Edit** beside the notification. The editor opens.
2. Press **Export**. The file is downloaded.
3. Send the file to the other person, who [opens it](#open-a-notification-file)
   in Pushraker.

The file never has your tokens, passwords or addresses in it:
[What is in the file](#what-a-file-holds).

### Open a notification file

1. Press **Restore / Import…** under **Pushraker › General**, or **Import…** on
   the printer's **Custom notifications** tab, and choose the file. Unsaved
   changes on the page stay as they are.
2. Read what the import window says. It checks the file in the same way as
   saving a notification does, and says what in it doesn't fit your printer.
3. Press **Import**, look at the notification, tick where it goes in the **Send
   to** column, then press **Save & Apply**. Nothing is saved until you do, and
   **Discard changes** undoes the import.

- A file with one of Pushraker's stock notifications **replaces** that
  notification's settings. A file with a custom notification replaces
  the custom notification of the same name, or adds a new one if there
  is none.
- Before anything is replaced, the import window asks, and its
  **Import** button can only be pressed after a short countdown.

<a id="what-a-file-holds"></a>

### What is in the file

A file holds one notification's own settings: whether it is sent, its
priority, its title and contents (as [templates](templates.md)), its
image and camera, and the settings shown under the notification on the
**Stock notifications** tab.

- Export writes every setting into the file, including those that are
  at their defaults. A file's settings therefore mean the same in a later
  version of Pushraker whose defaults have changed.
- A title or contents that you never edited follow Pushraker. When a later
  version words them differently, importing the file gives you the new
  wording. A title or contents that you edited stay as you wrote them.
- In a file written by hand, any setting you leave out takes the default
  of the version that imports it.

**Never in a file:** tokens, passwords, addresses, server settings, and
the notification's own topic (an ntfy topic or a Telegram topic, which
is private to you). When you import a file, the notification keeps the
topic it already has in your install, if it has one. A topic in a file
is ignored, and the import window lists it under "Not used".

A template can also choose where its notification goes and whether it is
sent, with the lines `{% set topic = ... %}`, `{% set destinations = ... %}`,
`{% set skip = ... %}` and `{% set send = ... %}`. A file could use these
lines to send your notifications to its author. **Export** leaves the `topic`
and `destinations` lines out of the file, and says so. When you import a file,
Pushraker removes these lines from the title and contents, and the import
window lists them under "Left out". You can type the lines back into the
notification after importing it.

A custom button is in the file by its name only, without its address.
When you import the file, the button of the same name on your printer is
used. If your printer has no custom button of that name, the import
window says so and that button is the default.

<a id="writing-one-with-an-ai-assistant"></a>

## Have an AI assistant write one

<p align="center">
<img width="420" alt="An AI assistant writing a notification file from the prompt below" src="screenshots/ai-notification-file.png" /><br>
<em>An AI assistant writing a notification file</em>
</p>

An AI assistant can write a notification file for you. Paste the
prompt below into any AI assistant, exactly as it is. The assistant
reads Pushraker's documentation, then asks you what the notification
should do:

```text
Pushraker sends 3D printer notifications from Klipper and Moonraker. Help me create one importable notification JSON file.

First read these, and use only the keys and values listed there. Never invent names.
https://raw.githubusercontent.com/noon92/pushraker/main/docs/notification-files.md
https://raw.githubusercontent.com/noon92/pushraker/main/docs/values.md
https://raw.githubusercontent.com/noon92/pushraker/main/docs/values-by-printer.md

Before writing it, ask me anything I haven't said: printer model (to use only values it has); push, email or both; priority; image (render, camera, graphic or none); title and wording; when it fires; how often (once per print or every time), unless it can only be true once, like one layer number; whether to show time left. Then confirm your understanding in one sentence.

Give the result as a downloadable .json file if you can make files, otherwise as exactly one JSON code block. Omit "from" and any topic. Then explain in two lines how to import it (Restore / Import... on the settings page) and what each condition does.
```

Import the file the assistant gives you with **Restore / Import…**,
and read the notices the import window shows before you save.

## The format

A notification file is one JSON object (JSON is a common text format for
data). This example is a file for the
stock notification Print complete, with a title of its own:

```json
{
  "pushraker_notification": 1,
  "from": {"pushraker": "0.4.0", "printer": "Creality Hi"},
  "kind": "stock",
  "id": "complete",
  "notification": {"enabled": true, "priority": "default", "email": false,
                   "title": "✅ {{ machine.name }}: {{ job.file }} done"}
}
```

| Key | Required | Value |
|---|---|---|
| `pushraker_notification` | yes | `1` |
| `from` | no | `{"pushraker": <version>, "printer": <model>}`: written by Export; used only for the notices. Leave it out when writing a file by hand |
| `own` | no | stock, written by Export: which of `title` and `contents` its owner edited, for example `["title"]`. Leave it out when writing a file by hand |
| `kind` | yes | `"stock"` (one of Pushraker's notifications) or `"custom"` |
| `id` | stock | which one (table below) |
| `name` | custom | its name: up to 32 letters, digits and `_`, starting with a letter. G-code sends it as `pushraker.<name>` |
| `notification` | yes | its settings (below). Anything left out takes the default. Keys Pushraker doesn't know are ignored, and the Import dialog names them |

### A stock notification's settings

| Key | Value | Default |
|---|---|---|
| `enabled` | `true` / `false`: sent by push | per notification |
| `email` | `true` / `false`: sent by email | per notification |
| `priority` | `min`, `low`, `default`, `high`, `max` | per notification |
| `title` | Jinja template, one line, up to 1000 characters | the stock title |
| `contents` | Jinja template, up to 5000 characters | the stock contents |
| `image` | `none`, `render` (the print's picture), `camera`; spool notifications also `graphic` | per notification |
| `camera` | a camera name on the printer; `""`: the default camera. One the printer doesn't have is ignored | `""` |
| `remaining` | `true` / `false`: the spool picture shows what's left (with `graphic`) | `true` |
| `card` | `true` / `false`: the status card on Discord and in email | `true` |
| `limit` | at most one every N minutes: `0` (no limit), `1`, `2`, `3`, `5`, `10`, `20`, `30`, `60` | `0` |
| `remind` | `paused`, `error` and `shutdown` only: repeated every N minutes until dealt with: `0` (not repeated), `5`, `10`, `15`, `30`, `60` | `0` |
| `buttons` | what each of the three buttons opens, separated by commas: `ui`, `camera`, `error`, `spoolman`, `mmu`, `mute`, `stop`, `none`, or `custom:` and the name of a custom button. Empty: the button from the Buttons/links tab. For example, `",,mmu"` changes only the third | `",,"` |
| `conditions` | what is set in the editor's [Set preview conditions](templates.md#set-preview-conditions): each value's name and what it is set to, for example `{"job.filaments[].material": "ASA"}`. Used only by the preview and **Test**, never when the notification is sent. `{}`: nothing | `{}` |
| *the row's own settings* | see below | |

| `id` | Notification | Its own settings |
|---|---|---|
| `started` | Print started | |
| `preprint_done` | Pre-print calibrations finished | |
| `paused` | Print paused | |
| `upcoming_pause` | Upcoming pause | `upcoming_pause_layers`: 1 to 10 |
| `resumed` | Print resumed | |
| `layer_started` | First layer started | |
| `first_layer` | Layer complete | `layers_complete`: 1, 2 or 3; `first_layer_objects`: `each` (per object when printing by object) or `once` |
| `progress` | Progress | `progress_marks`: which of its three marks are on, `"25,50,75"` or a part of it; `progress_values`: the three marks' percentages, `"25,50,75"` unless changed, each 1 to 99; `progress_over`: only for prints longer than this many minutes, 0 to 9999, 30 unless changed, 0 for every print |
| `status_report` | Status report | `report_interval`: 5 to 720 minutes of print time |
| `complete` | Print complete | `complete_objects`: `each` or `once` |
| `cancelled` | Print cancelled | |
| `bed_cooled` | Bed cooled | `bed_cool_temp`: 20 to 100 °C |
| `macro` | Incoming (external) notifications | |
| `calibration` | Manual calibrations | |
| `filament_change` | Filament loaded / unloaded | `filament_change_events`: `"loaded,unloaded"`, `"loaded"` or `"unloaded"` |
| `mmu_change` | Filament change started / complete | |
| `filament_short` | Not enough filament | `filament_unknown`: `true` / `false` (warn about spools at 0 g) |
| `filament_low` | Spool running low | `filament_low_percent`: 0 to 90; `filament_low_grams`: 0 to 5000 |
| `spool_switch` | Switched to backup spool | |
| `slot_empty` | Spool in MMU ran out | |
| `mmu_humid` | MMU humidity high (named AMS humidity high or ACE humidity high on the page) | `mmu_humidity`: 10 to 90 % |
| `chamber_waiting` | Waiting for chamber temperature | |
| `chamber_reached` | Reached chamber temperature | |
| `chamber_fault` | Chamber heating faults | |
| `dryer_done` | Drying done | |
| `dryer_fault` | Dryer faults | |
| `dryer_lost` | Dryer not responding | |
| `dryer_humid` | Dryer humidity high | `dryer_humidity`: 10 to 90 % |
| `error` | Error | |
| `warning` | Warning | |
| `shutdown` | Klipper shutdown | |
| `power_loss` | Power loss recovery | |
| `driver_hot` | Driver running hot | `driver_temp`: 40 to 150 °C |
| `disk_full` | Disk almost full | `disk_limit`: how much must be free: `"800"` (MB, 50 or more) or `"5%"` (of the disk), or `""` (automatic) |
| `print_failure` | Possible print failure (with the Obico plugin) | |
| `obico_unwatched` | Obico isn't watching this print (with the Obico plugin) | |
| `printer_on` | Printer on | |
| `klipper_restart` | Firmware restarted | |
| `reconnected` | Connection lost / restored | `reconnect_minutes`: 1 to 1440 |
| `pushraker_error` | Pushraker errors (its text can't be changed) | |
| `pushraker_update` | Pushraker updates | |
| `maintenance` | Maintenance due | `maintenance_repeat_days`: repeated every so many days, 1 to 365, or `0` (never); `maintenance_repeat_times`: so many times, 1 to 100, or `0` (until done) |
| `pushraker_hardware` | New supported hardware detected (its text can't be changed) | |
| `pushraker_diagnostics` | Diagnostics ready (its text can't be changed) | |
| `updates` | Software updates | `update_times`: `"09:00"` or times like `"09:00, 21:00"`; `update_days`: `daily`, `weekdays`, `weekends` or days like `"mon, thu"`; `update_notify`: `changes` or `always`; `update_ignore`: update manager entries left out, like `"system, mainsail"` |

Which of these a printer can send: [Compare printers](printers.md).

### A custom notification's settings

| Key | Value | Default |
|---|---|---|
| `enabled`, `email`, `priority` | as above | `true`, `false`, `default` |
| `evaluate` | when the condition is checked: `poll` (every 5 seconds), `layer` (each layer change), `tool` (each tool change), `object` (each object, printing by object), `excluded` (an object excluded), `progress` (each 1 %), `console` (each console line) | `poll` |
| `when` | the condition: a Jinja expression, as in `{% if … %}` without the tags, up to 1000 characters. `poll`: sent when it **turns** true. An event: sent each time it's true. With `poll`, a condition can end with how long it has to stay true: `… for 3 minutes`. Empty: only from G-code (`poll`), or every time (an event) | `""` |
| `title`, `contents` | Jinja templates | `🔔 {{ machine.name }} {{ event.name }}`, `""` |
| `image` | `none`, `render`, `camera` | `camera` |
| `camera` | as above | `""` |
| `card`, `limit`, `buttons` | as above | `true`, `0`, `",,"` |
| `conditions` | as above | `{}` |
| `repeat` | `change` (each time; at most once a minute, at an event once in 10 s), `job` (once per print job), `job_pause` (once per print job, again after a pause), `minutes` | `change` |
| `repeat_minutes` | 1 to 1440, with `minutes` | `10` |

What each event adds to `event.*`: `layer` → `event.layer`,
`event.previous_layer`; `tool` → `event.toolhead`,
`event.previous_toolhead`; `object` → `event.object`,
`event.previous_object` (each with `name`, `number`, `count`);
`excluded` → `event.object`; `progress` → `event.progress` (0 to 100);
`console` → `event.message`. Every custom notification has `event.name`
and `event.trigger`.

### Templates

`title`, `contents` and `when` are written in Jinja, the template
language of Klipper macros. [Templates](templates.md) explains it; this
is a summary.

- Values are grouped under these names: `printer.*` (Klipper's own
  values, such as `printer.heater_bed.temperature` or
  `printer["temperature_sensor cavity"].temperature`), `job.*` (the
  print job), `extruders.*` (the toolheads), `event.*` (what this
  notification is about), `machine.*` (the printer) and `pushraker.*`
  (Pushraker's settings). [Values](values.md) lists every value.
- A value that doesn't exist reads `n/a`, and counts as false in
  `{% if %}`.
- Pushraker adds filters of its own: `|duration` (shows `1h 12m`),
  `|clock` (shows `09:05`), `|toolhead` (shows `Toolhead 2`) and `|pct`.
- A template can set the image, the priority or a button for one
  notification: `{% set image = "render" %}`,
  `{% set priority = "high" %}`, `{% set button3 = "mmu" %}`.

## Examples

Each of these files can be imported as it is.

**1. A stock notification with new wording.** Print complete, with the
time the print took and the filament it used, at high priority, and
sent by email too:

```json
{"pushraker_notification": 1, "kind": "stock", "id": "complete",
 "notification": {
   "enabled": true, "email": true, "priority": "high",
   "title": "✅ {{ machine.name }}: {{ job.file }} done",
   "contents": "In {{ job.time.elapsed|duration }}, {{ job.filaments.total_grams|round|int }} g.",
   "image": "camera"}}
```

**2. Progress at 50% only,** at low priority:

```json
{"pushraker_notification": 1, "kind": "stock", "id": "progress",
 "notification": {"enabled": true, "priority": "low",
                  "progress_marks": "50"}}
```

**3. A condition checked every 5 seconds.** This custom notification is
sent when the bed has cooled below 40 °C with its heater off, once per
print job:

```json
{"pushraker_notification": 1, "kind": "custom", "name": "bed_cool",
 "notification": {
   "evaluate": "poll",
   "when": "printer.heater_bed.temperature < 40 and not printer.heater_bed.target",
   "title": "🛏️ {{ machine.name }}: bed at {{ printer.heater_bed.temperature|round|int }} °C",
   "repeat": "job"}}
```

**4. A condition that lasts.** This one is sent when a print has been
paused for 10 minutes. After `for` stands a number, then `seconds`,
`minutes` or `hours`:

```json
{"pushraker_notification": 1, "kind": "custom", "name": "paused_10_minutes",
 "notification": {
   "evaluate": "poll",
   "when": "job.state == \"paused\" for 10 minutes",
   "title": "⏸️ {{ machine.name }}: paused for 10 minutes",
   "contents": "{{ job.file }}, layer {{ job.layer }} of {{ job.layers }}",
   "priority": "high"}}
```

**5. Every 5th layer,** with a picture from the camera:

```json
{"pushraker_notification": 1, "kind": "custom", "name": "every_5th_layer",
 "notification": {
   "evaluate": "layer",
   "when": "job.layer % 5 == 0",
   "title": "🔍 {{ machine.name }}: layer {{ job.layer }} of {{ job.layers }}",
   "contents": "{{ job.progress|round|int }} %, {{ job.time.remaining|duration }} left",
   "image": "camera", "priority": "low"}}
```

**6. A tool change** to a toolhead loaded with TPU:

```json
{"pushraker_notification": 1, "kind": "custom", "name": "tpu_now",
 "notification": {
   "evaluate": "tool",
   "when": "extruders.current.filament.material == \"TPU\"",
   "title": "🔧 {{ machine.name }}: now on {{ event.toolhead|toolhead }} (TPU)"}}
```

**7. A console message.** This one is sent when a console message
contains "Probe", at most once every 30 minutes:

```json
{"pushraker_notification": 1, "kind": "custom", "name": "probe_warning",
 "notification": {
   "evaluate": "console",
   "when": "\"Probe\" in event.message",
   "title": "⚠️ {{ machine.name }}: {{ event.message }}",
   "priority": "high", "repeat": "minutes", "repeat_minutes": 30}}
```

**8. Several conditions, once per print.** This one is sent on
Wednesdays, at layer 35, if the print uses PLA, with the model preview
instead of a camera picture. `weekday_number` runs from 1 (Monday) to
7, in the time zone set on the printer's **General** tab.
`job.filaments.materials` lists the materials the print uses, read from
the file, on any printer. `"repeat": "job"` sends the notification once
per print job.

```json
{"pushraker_notification": 1, "kind": "custom", "name": "wednesday_layer_35",
 "notification": {
   "evaluate": "layer",
   "when": "event.time.weekday_number == 3 and event.layer == 35 and \"PLA\" in job.filaments.materials",
   "title": "🧵 {{ machine.name }}: layer 35 of {{ job.file }}",
   "contents": "{{ job.time.remaining|duration }} left",
   "image": "render", "repeat": "job"}}
```

## Rules for AI assistants

These rules are for the AI assistant that writes the file:

- Write exactly one JSON object in the format above. `pushraker_notification`
  is `1`. Leave out `from`.
- Use only the `id`s, keys and values listed here, and only values listed
  in [Values for templates](values.md) or Klipper's own `printer.<object>.<field>`.
  Don't invent values: ask, or use what the printer surely has.
- Leave out what should stay the default. Never add addresses, tokens,
  topics or server settings.
- `when` is an expression without `{% %}`; strings in it use double
  quotes escaped for JSON (`\"TPU\"`). Titles are one line.
- For something that has to stay true for a while, end the condition with
  `for <number> seconds`, `minutes` or `hours` (1 second to 24 hours):
  `printer.heater_bed.temperature > 60 for 3 minutes`. The number is
  written out, not a value. This is Pushraker's own, not Jinja's; it
  works only in `when`, and only with `"evaluate": "poll"`. It belongs to
  the one comparison before it. With `and` or `or`, always use brackets:
  `(a and b) for 3 minutes` (both, for that long) or
  `a and (b for 3 minutes)`. Without brackets the file is refused. Don't
  build a timer of your own with `event.time`.
- Prefer an event (`layer`, `tool`, `progress`…) over `poll` when the
  request is about something that happens at a moment.
- The person imports it with **Restore / Import…** and checks the notices the
  dialog shows (e.g. "Uses values this printer doesn't have").
