[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Templates

# Templates and custom notifications

Each notification's title and contents are
[Jinja ↗](https://jinja.palletsprojects.com/en/stable/templates/) templates,
the language of Klipper macros.

**On this page:** [The editor](#the-editor) · [Writing one](#writing-one) ·
[Priority, topic, image](#priority-topic-image) · [Filters](#filters) ·
[Custom notifications](#custom-notifications)

**Values a template can use:** [Pushraker's values](pushraker-values.md) ·
[full list](values.md) · [by printer](values-by-printer.md)

## The editor

<img width="760" alt="The editor for Print started" src="screenshots/editor-print-started.png" /><br>
<sub>Notification template editor</sub>

**Edit** on a notification opens it: **Title**, **Contents**, **Image**
and a live **Preview**.

- **Objects** inserts a value at the cursor. **Simple** lists them by what
  they are; **Advanced** by their name.
- The buttons beside **Objects** insert `if`, `elif`, `else`,
  `for each`, `set` and a comment.
- A red `*` on **Edit**: changed from the default. **Reset** puts it back.
- Only what you change is stored. The rest follows the defaults, new ones
  in later versions too.
- **Install CodeMirror** adds line numbers, colours and autocomplete
  (≈330 KB).

## Writing one

```jinja
{{ job.file }}
{# Only when the slicer said how long #}
{% if job.time.estimated %}
Estimated {{ job.time.estimated|duration("H:MM") }}, ETA {{ job.time.eta }}
{% endif %}
Bed {{ printer.heater_bed.temperature|round|int }}°C
{% for f in job.filaments %}
{{ f.extruder|toolhead }}: {{ f.material }} {{ f.name }}, {{ f.grams|round|int }} g
{% endfor %}
```

- `{{ … }}` prints a value, `{% … %}` is logic, `{# … #}` a comment.
- A missing value reads `n/a` and counts as false.
- A line with only tags leaves no empty line.
- A template with a mistake can't be saved. One that fails when sent
  sends the default, with "⚠️ Template error" under it.
- Templates only read values. They can't change anything.

| Name | What |
|---|---|
| `printer.*` | Klipper's objects, as in macros ([reference ↗](https://www.klipper3d.org/Status_Reference.html)) |
| `job.*` | The print job |
| `extruders.*` | Every toolhead |
| `event.*` | What this notification is about |
| `machine.*` | The printer |
| `mmu.*` | Each MMU and its slots |
| `pushraker.*` | Pushraker's settings, and what was sent |

Each one explained: [Pushraker's values](pushraker-values.md).

## Priority, topic, image

Set in the editor, or by the template itself:

```jinja
{% if event.planned %}
{% set priority = "max" %}
{% endif %}
```

| Set | To |
|---|---|
| `priority` | `min`, `low`, `default`, `high`, `max` |
| `image` | `none`, `render`, `camera`, `graphic` |
| `camera` | A camera by name, from `machine.cameras`: `{% if event.kind == "first_layer" %}{% set camera = "Nozzle" %}{% endif %}`. One the printer doesn't have: the notification's own |
| `topic` | ntfy: another topic. Telegram: a topic of the chat, by its ID |
| `timezone` | e.g. `"Europe/Warsaw"`, for that notification's ETA |
| `card` | `false`: no [status card](destinations.md#status-card) |
| `destinations` | Only these, by name: `["ntfy", "Email"]` |
| `skip` | All but these, by name: `["ntfy 2"]` |
| `send` | `false`: not sent at all, e.g. `{% if "ASA" not in job.filaments.materials %}{% set send = false %}{% endif %}` |

**At most one every:** in the editor, under the topic. A notification
sent again within that time is dropped. No limit by default; 1 minute to
1 hour.

<img width="340" alt="A pause written into the print job, sent at the highest priority, in the ntfy app" src="screenshots/ntfy-paused-by-print-job.png" /><br>
<sub>Paused by the print job, at max priority</sub>

**Image**

- **None**, **Render** (the model preview), **Camera** (pick one, or the
  **Default camera**), **Graphic** (the spool picture, on filament
  notifications).
- A printer with more than one camera shows each as a picture: click
  the one to use.
- One picture per notification, on every destination.
- **Show filament remaining** puts the amounts on the spool picture.

<img width="760" alt="The editor for Spool in MMU ran out, with Graphic chosen as its image" src="screenshots/editor-spool-in-ace-slot-ran-out.png" /><br>
<sub>The spool picture as the image</sub>

## Filters

Jinja's own (`round`, `int`, `default`, `join`, `upper`, …:
[list ↗](https://jinja.palletsprojects.com/en/stable/templates/#list-of-builtin-filters)),
and:

| Filter | Example |
|---|---|
| `duration(pattern)` | `"H:MM"` → `76:05`, `"D H:MM"` → `3 4:05`. No pattern: `76h 05m` |
| `clock(pattern)` | `"HH:MM"` → `09:05`, with `+1d ` when it's tomorrow |
| `toolhead(pattern)` | `extruder1` → `Toolhead 2`. `"T#"` → `T2` |
| `pct(decimals)` | `0.42` → `42%` |
| `plural(one, many)` | `3\|plural("a pause", "pauses")` → `3 pauses` |
| `ordinal` | `2` → `2nd` |
| `lines` | A list, one item per line |

## Custom notifications

Your own, on the **Custom notifications** tab. **➕ Add custom
notification** opens the editor with three more fields.

**Name:** letters, digits and `_`. G-code sends it as `pushraker.<name>`.

**When:** a condition, as in an `if`. **State** shows whether it's true
now. Its drop-down says when it's evaluated: every 5 seconds (sent when
it turns true), or at an event (sent each time it's true then):

| Event | `event.*` |
|---|---|
| Each layer change | `layer`, `previous_layer` |
| Each tool change | `toolhead`, `previous_toolhead` |
| Each object change | `object`, `previous_object` |
| An object is excluded | `object` |
| Each 1% of progress | `progress` |
| Each console message | `message` |

**Send:** each time, once per print job, once per print job resetting
after a pause, or at most every so many minutes.

```jinja
printer.heater_bed.temperature < 40 and not printer.heater_bed.target
job.progress >= 90 and job.filaments.count > 1
```

At an event:

```jinja
job.layer % 5 == 0
extruders.current.filament.material == "TPU"
"Probe" in event.message
```

**From G-code or a macro**, whatever its condition (Klipper printers; on
a Bambu Lab printer, an [incoming webhook](incoming.md#incoming-webhooks)):

```
RESPOND PREFIX=notify_custom MSG=pushraker.bed_cool
```

Text after the name is added to the notification, and can use values:

```
RESPOND PREFIX=notify_custom MSG="pushraker.bed_cool Layer {{ job.layer }}{% set priority = 'high' %}"
```

- Inside `MSG="…"`, use single quotes.
- In a macro, wrap it in `{% raw %}…{% endraw %}`.

**From another program:** [Incoming webhooks](incoming.md#incoming-webhooks).

**As a file:** [notification files](notification-files.md).
