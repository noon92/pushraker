[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › [Templates](templates.md) › [Template values](values.md) › Pushraker's values

# Pushraker's values

A [template](templates.md) is Jinja: everything Jinja does works
(`if`, `for`, filters, maths), and so does everything Klipper reports
(`printer.*`). This page is what Pushraker adds on top.

Every single value, with examples: [full list](values.md). Which printers
have which: [by printer](values-by-printer.md).

**On this page:** [Print job](#print-job-values) · [Toolheads](#toolheads) ·
[event](#event) · [event.time](#eventtime) · [MMU](#mmu) ·
[Pushraker](#pushraker-values) · [machine](#machine)

Numbers start at 1: `job.filament1` is the slicer's first filament.

## Print job values

`job.*`: while a print job runs or is paused, and for 5 minutes after.

Durations (`job.time.*`, `event.down`, `event.left`…) are seconds
underneath: they read as "42m" and can be added or compared. Older
values in minutes (`event.down_minutes`, `event.ended_minutes`, a
dryer's `event.minutes`, `event.chamber.stalled_minutes`) still work in
templates written with them, but aren't offered any more.

| Name | Value |
|---|---|
| `job.file` | File name, no folder or extension |
| `job.progress` | 0–100 |
| `job.layer` `job.layers` | Current layer, total layers |
| `job.state` | `standby`, `printing`, `paused`, `complete`, `cancelled`, `error`: always there, so `complete` until the next print or a restart |
| `job.plate` | Plate type it was sliced for |
| `job.time.remaining` | Time left, by the [selected method](guide.md#time-left-and-eta) |
| `job.time.remaining.blend` … | Time left by one method |
| `job.time.elapsed` | Print time so far |
| `job.time.estimated` | The slicer's estimate |
| `job.time.eta` | When it should finish |
| `job.time.prep` | Before printing begins: the printer's preparation still to come (an estimate, added to the ETA) |
| `job.time.prep_took` `.prep_usual` | How long the printer's preparation took for this print, up to its first layer; how long it usually takes for a print like this one |
| `job.time.first_layer` | Print started: time to the first layer, only when all of the preparation can be estimated |
| `job.time.started` `.sliced` | When it was started; when it was sliced |
| `job.filaments` | The job's filaments: a list, or `.names` `.materials` `.colors` `.grams` `.count` `.total_grams` |
| `job.filament1.name` `.material` `.color` `.vendor` `.grams` | One filament, by its slicer number |
| `job.filament1.extruder` | Its toolhead (`\|toolhead` → `Toolhead 3`) |
| `job.filament1.nozzle_temperature` `.nozzle_diameter` `.bed_temperature` | As sliced |
| `job.extruders.names` `.count` | Toolheads the job uses |
| `job.pauses` | Pauses in the file: `.count`, `.layers`, or a list (`eta`, `left`, `number`, `layer`, `message`, `kind`) |
| `job.pauses.next` | The next one: `.eta`, `.left`, `.number`, `.layer`, `.message`, `.kind`. One pause: `job.pause2.eta` |
| `job.pause.planned` | While paused: the pause was in the file |
| `job.preprint` | Pre-print calibrations |
| `job.objects` | `.count`, `.names`, `.current`, `.by_object` |
| `job.queue.remaining` `.list` | Jobs waiting in Moonraker's queue |
| `job.queue.time` `.eta` `.grams` `.meters` `.materials` | All of them together |
| `job.queue.next.name` … | The next one; `job.queue.job1` … by position |

Per-filament values come from the slicer's settings in the file
(OrcaSlicer, Snapmaker Orca, Bambu Studio, PrusaSlicer).

## Toolheads

`extruders.*`: every toolhead, in order.

- As lists: `extruders.names`, `.count`, `.temperatures`, `.targets`,
  `.filaments`, `.materials`, `.colors`, `.grams_left`, `.percent_left`.
- One: `extruders.extruder1.temperature`,
  `extruders.extruder1.filament.name` (`.material` `.vendor` `.color`
  `.grams_left` `.grams_full` `.percent_left`).
- The one in use: `extruders.current`, with the same values.
- A loop: `{% for e in extruders %}` (`e.name`, `e.temperature`,
  `e.filament.name`).

```jinja
extruders.current.filament.percent_left < 10
```

## event

What this notification is about. **⚡ This notification** in the editor
lists what each one has.

| Notification | event |
|---|---|
| Error, Warning, Klipper shutdown | `.kind`, `.file`, `.fault.code` `.title` `.details` `.message` |
| Print cancelled | `.kind`, `.file`, `.fault`, `.filaments`, `.filament_grams`, `.cost` and the values beside it (as Print complete) |
| Layer complete, Progress | `.layer`, `.progress` |
| Upcoming pause | `.layer`, `.layers_left`, `.pause.number` `.layer` |
| Print complete | `.filaments` (each: `name`, `label`, `grams`, `cost`), `.filament_grams` (all together, whole grams), `.cost` (a number), `.cost_text` (with the currency), `.cost_filament`, `.cost_electricity`, `.cost_currency` ([Print cost](guide.md#print-cost)); one object: `.object.name` `.number` `.count` |
| Print paused | `.planned`, `.pause.number` `.layer` `.kind` `.message`, `.reason`, `.reason_source`, `.reason_detail` |
| Incoming (external) | `.title`, `.message`, `.priority`, `.source`, `.webhook` |
| Manual calibrations | `.calibration.name` `.result` `.next` |
| Driver running hot | `.limit`, `.drivers` (each: `name`, `temperature`, `hot`) |
| Disk almost full | `.free`, `.free_mb`, `.total`, `.computer`, `.history_off`, `.fills` (each: `name`, `size`) |
| Printer on | `.uptime` |
| Power loss recovery | `.file`; some printers: `.z`, `.duration`, `.resume` |
| Bed cooled | `.kind`, `.file`, `.limit`, `.temperature`, `.cooled_in` |
| Chamber | `.chamber.temperature` `.target`; faults: `.kind` `.stalled` |
| AMS humidity high, or ACE humidity high | `.unit`, `.humidity` (%), `.level` (without a percentage), `.limit` |
| Dryer | `.dryer`, `.chamber`, `.temperature`, `.humidity`, `.left`, `.fault`, `.fault_code` |
| Filament loaded / unloaded | `.loaded`, `.extruder`, `.filament.name` `.grams_left` |
| Not enough filament, Spool running low | `.count`, `.issues` (each: `extruder`, `name`, `grams_left`, `grams_needed`, `status`, …) |
| Switched to backup spool | `.from`, `.to` (`label`, `extruder`, `name`, `grams_left`) |
| Spool in MMU ran out | `.extruder`, `.slot.label` `.name`, `.next` |
| Maintenance due | `.count`, `.tasks` (each: `name`, `printed`, `every`, `repeats`, `waiting`) |
| Software updates | `.count`, `.updates` (each: `name`, `text`, `version`, `remote`, `url`) |

- `event.repeat`: in a notification sent again by
  [Repeat until dealt with](notifications.md#repeat-until-dealt-with):
  `.number`, `.waiting` (how long), `.last` (yes in the last one). Also in a
  repeated [Maintenance due](notifications.md#maintenance-due), where
  `.waiting` is the time since the first notification.
- `event.mmu`: the MMU it's about, with `.slot`.
- `event.card`: yes in the text sent with a
  [status card](destinations.md#status-card).

## event.time

When the notification was set off. `{{ event.time }}` is the clock time
(`23:05`). Parts: `.hour`, `.minute`, `.date`, `.day`, `.month`,
`.month_name`, `.year`, `.weekday`, `.weekday_number`, `.timezone`,
`.timestamp`.

```jinja
{% if event.time.hour < 7 %}
{% set priority = "low" %}
{% endif %}
```

## MMU

`mmu.*`: each MMU (multi-material unit) with its plugin installed:
multiACE (`ace`), AFC (`afc`), Happy Hare (`happy_hare`) and BMCU-Klipper
(`bmcu`). Three need no plugin: a Bambu Lab printer's AMS is `ams`
(`mmu.ams['0']`), an Anycubic Kobra's ACE is `ace`, and the Canvas,
Elegoo's four-spool unit, is `canvas`. The spool
on the printer's own holder isn't an MMU: `printer.external_spool`
(`.status`, `.material`, `.color`, `.brand`, `.grams`, `.active`), with or
without an AMS.

- One, by its own identifier: `mmu.happy_hare.unit0`, `mmu.afc.Turtle_1`,
  `mmu.ace['1']`.
- All: `mmu.list`, `mmu.count`.
- Each: `.name`, `.model`, `.slot_count`, `.active_slot`, `.slots`,
  `.slot_word` (what that system calls a slot: `channel` for a BMCU,
  `lane` for AFC, `gate` for Happy Hare, `slot` for the AMS and the ACE).
  Bambu's AMS also: `.auto_refill` (the printer's AMS auto refill
  setting).
- Each slot: `.number` (counting from 1), `.label` (in the system's own
  word and numbering: "bmcu0 channel 2", "Turtle_1 lane 1", "QIDI-0 gate
  0" as Happy Hare counts gates from 0), `.status` (`loaded`, `ready`, `empty`,
  `unknown`), `.material`, `.color`, `.vendor`, `.name`, `.spool_id`,
  `.grams_left`, `.active`. On Bambu printers `.grams_left` only for
  Bambu spools (their RFID tag).

```jinja
{% for s in mmu.happy_hare.unit0.slots %}
{{ s.label }}: {{ s.material or "empty" }}
{% endfor %}
```

## Pushraker values

Each notification by its name: `pushraker.complete`,
`pushraker.bed_cooled`, a custom one's own.

| Name | Value |
|---|---|
| `.enabled` `.push` `.email` | Ticked |
| `.priority` `.image` `.camera` | As set |
| `.fired` | Sent since Pushraker started; `.fired.time`, `.fired.ago` |
| `.count` `.job_count` | Times sent: since Pushraker started, in this print job |
| `.failed` | The last one didn't get through; `.failed.count` |
| `.when` `.when.state` `.evaluate` | Custom: its condition, its state, when it's checked |

And: `pushraker.enabled`, `pushraker.version`, `pushraker.started`,
`pushraker.push.enabled`, `pushraker.email.enabled`, `pushraker.last`.

[Do not disturb](guide.md#do-not-disturb), at this moment:

| Name | Value |
|---|---|
| `pushraker.do_not_disturb.active` | Yes while a set of times applies to this printer, for at least one destination |
| `pushraker.do_not_disturb.destinations` | The names of the destinations that such times apply to, also when they only lower the priority. A list, to test with `in`: `"Phone" in pushraker.do_not_disturb.destinations` |

In a System notification (such as **Pushraker errors**), both go by the
times that apply to Pushraker's own notifications.

⚠️ What was sent is forgotten when Moonraker restarts.

## machine

`machine.name`, `.model`, `.hostname`, `.ip`, `.pushraker_version`,
`.moonraker_version`, `.klipper_version`, `.links.web_ui` `.camera`
`.errors`.

`machine.cameras`: the printer's cameras by name, for
`{% set camera = "…" %}`; `machine.camera`: the default one.
