[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Templates

# Templates and custom notifications

The title and the text of every notification are templates: text with
placeholders that Pushraker fills in when it sends the notification,
such as the file's name or the time left. This page explains how to
edit a notification's template, and how to write notifications of your
own (custom notifications).

Templates are written in
[Jinja ↗](https://jinja.palletsprojects.com/en/stable/templates/), the
same template language that Klipper macros use. You don't need to know
Jinja to make small changes: the editor inserts the pieces for you.

[The editor](#the-editor) · [Writing one](#writing-one) ·
[Priority, topic, image](#priority-topic-image) ·
[Buttons](#buttons) · [Filters](#filters) ·
[Custom notifications](#custom-notifications) ·
[Set preview conditions](#set-preview-conditions)

The values a template can show are listed on three pages:
[Pushraker's values](pushraker-values.md) explains them,
[the full list](values.md) has every value, and
[values by printer](values-by-printer.md) shows which printers have
which values.

## The editor

<img width="760" alt="The editor for Print started" src="screenshots/editor-print-started.png" /><br>
<sub>The editor, open on the Print started notification</sub>

Press **Edit** next to a notification to open its editor. The editor
has the notification's **Title**, **Contents** and **Image**, and a
**Preview** that shows the notification as it would be sent, with its
buttons, updated as you type. Under the preview you choose what each
[button](#buttons) opens.

- **Objects** lists the values you can use. Click a value to insert it
  where the cursor is. **Simple** groups the values by what they are
  (temperatures, fans, toolheads). **Advanced** groups them by the names
  a template uses for them.
- The buttons above **Objects** insert the Jinja pieces `if`, `elif`,
  `else`, `for each` and `set`, and a comment.
- **Preview conditions**, beside **Preview**, shows the notification as it
  would be for another material, at another time or during a pause, and
  **Test** sends it to you. See
  [Set preview conditions](#set-preview-conditions).
- A red `*` on a notification's **Edit** button means that the
  notification was changed from Pushraker's default. **Reset**, in the
  editor, puts the default back.
- Pushraker stores only what you change. Everything else follows
  Pushraker's defaults, including improved defaults in later versions.
- **Install CodeMirror**, above **Contents**, adds a better text editor to
  the editing fields, with line numbers, colours and autocomplete. It is
  installed at once, and what you have typed stays. It is one of
  Pushraker's [plugins](plugins.md#codemirror): turn it off, update it or
  uninstall it in **Plugins and harnesses**. The link is gone once it is
  installed.

## Writing one

A template is the notification's text with Jinja mixed in. For example:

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

- `{{ … }}` shows a value. `{% … %}` is logic, such as `if` and `for`.
  `{# … #}` is a comment, which isn't sent.
- A value that doesn't exist on your printer shows as `n/a`, and counts
  as false in an `if`.
- A line that holds only logic or a comment leaves no empty line in the
  notification.
- The editor doesn't save a template that has a mistake in it. If a
  saved template fails when a notification is sent, Pushraker sends the
  default text instead, with "⚠️ Template error" under it.
- A template can only read values. It can't change anything on the
  printer.

Values are grouped under these names:

| Name | What |
|---|---|
| `printer.*` | Klipper's objects, as in macros ([reference ↗](https://www.klipper3d.org/Status_Reference.html)) |
| `job.*` | The print job |
| `extruders.*` | Every toolhead |
| `event.*` | What this notification is about |
| `machine.*` | The printer |
| `mmu.*` | Each MMU and its slots |
| `pushraker.*` | Pushraker's settings, and what was sent |

[Pushraker's values](pushraker-values.md) explains each group.

## Priority, topic, image

A notification's priority, picture and other settings are set in its
editor. A template can also set them itself, which lets one
notification behave differently depending on what happened. For
example, this template raises the priority when a pause was planned in
the file:

```jinja
{% if event.planned %}
{% set priority = "max" %}
{% endif %}
```

| Name | What a template can set it to |
|---|---|
| `priority` | `min`, `low`, `default`, `high` or `max` |
| `image` | `none`, `render` (the model preview), `camera` or `graphic` (the spool picture) |
| `camera` | The name of a camera, from `machine.cameras`. For example: `{% if event.kind == "first_layer" %}{% set camera = "Nozzle" %}{% endif %}`. If the printer has no camera of that name, the notification's own camera is used |
| `topic` | For ntfy, another topic. For Telegram, a topic of the chat, by the topic's ID |
| `button1`, `button2`, `button3` | What that button opens: `ui`, `camera`, `error`, `spoolman`, `mmu`, `mute`, `stop`, `none`, or the name of a custom button. See [Buttons](#buttons) |
| `timezone` | A time zone for this notification's ETA, for example `"Europe/Warsaw"` |
| `card` | `false` leaves out the [status card](destinations.md#status-card) |
| `destinations` | The only destinations to send to, by name: `["ntfy", "Email"]` |
| `skip` | Destinations to leave out, by name: `["ntfy 2"]` |
| `send` | `false` stops the notification from being sent. For example: `{% if "ASA" not in job.filaments.materials %}{% set send = false %}{% endif %}` |

**Another destination while one is quiet.** This example sends the
notification to a destination named `Phone`, and to one named `Email`
instead while [Do not disturb](guide.md#do-not-disturb) applies to `Phone`:

```jinja
{% if "Phone" in pushraker.do_not_disturb.destinations %}
{% set destinations = ["Email"] %}
{% else %}
{% set destinations = ["Phone"] %}
{% endif %}
```

Tick both destinations for the notification, in the **Send to** column: a
template chooses among the ticked destinations, and can't add one that
isn't ticked. Do not disturb still applies to the destination that the
template chooses.

**At most one every**, in the editor, limits how often a notification is
sent. A notification that would be sent again within the time you
choose is dropped. The time can be from 1 minute to 1 hour. There is no
limit unless you set one.

**Repeat until dealt with**, in the editor of **Print paused**, **Error**
and **Klipper shutdown**, does the opposite: it sends the notification
again for as long as the printer waits. See
[Repeat until dealt with](notifications.md#repeat-until-dealt-with).

<img width="340" alt="A pause written into the print job, sent at the highest priority, in the ntfy app" src="screenshots/ntfy-paused-by-print-job.png" /><br>
<sub>A pause planned in the print job, sent at max priority</sub>

### Image

**Image**, in the editor, chooses the notification's picture:

- **None** sends no picture.
- **Render** sends the model preview, which is the picture of the model
  that the slicer saves in the file.
- **Camera** sends a picture from a camera. On a printer with more than
  one camera, the editor shows a picture from each; click the camera to
  use, or keep the printer's **Default camera**.
- **Graphic** sends Pushraker's drawing of the spools. It is offered on
  filament notifications. **Show filament remaining** adds the amount
  of filament left to the drawing.

A notification carries one picture, which is the same at every
destination.

<img width="760" alt="The editor for Spool in MMU ran out, with Graphic chosen as its image" src="screenshots/editor-spool-in-ace-slot-ran-out.png" /><br>
<sub>The spool drawing chosen as a notification's image</sub>

### Buttons

A notification has up to three buttons that open something when you tap
them, such as the printer's web page. Every notification starts with the
buttons chosen on the printer's
[Buttons/links tab](buttons-links.md). In the editor, you can choose
other buttons for one notification.

The buttons are shown in the **Preview**, and the three drop-downs under
the preview, on the line **Buttons**, set what each one opens:

- **Default** is the button from the **Buttons/links** tab. On an error,
  a warning or a shutdown, the default for button 3 is the **Fault**
  button from that tab, which is the printer maker's error page unless
  you change it. On **Maintenance due**, the defaults for buttons 2 and 3
  are the maker's page about maintenance and your list of
  [maintenance reminders](notifications.md#maintenance-due).
- The other choices are the ones the **Buttons/links** tab has, with
  your custom buttons by their names. Custom buttons are added on that
  tab.
- **None** leaves the button out.

A button in the preview can be clicked: it opens, in a new tab, what the
button on the notification will open. An empty button with a dotted
outline is one the notification won't have, for example the Live Camera
on a printer without a camera.

A template can set the buttons too, and what the template sets is used
instead of the choice in the drop-down. For example, this line in a
filament notification makes button 3 open the web page of the printer's
MMU (multi-material unit):

```jinja
{% set button3 = "mmu" %}
```

| Value | What the button opens |
|---|---|
| `ui` | The printer's web page, or the maker's app on printers that use one |
| `camera` | The live camera |
| `error` | The printer maker's error page |
| `spoolman` | Spoolman |
| `mmu` | The web page of the printer's MMU |
| `mute` | Pushraker's page for [muting the print that is running](guide.md#mute-this-print) |
| `stop` | Pushraker's page for [stopping the repeats](guide.md#stop-reminding) of this notification. Left out when the notification isn't repeated |
| `none` | Nothing: the button is left out |
| A custom button's name | That button, for example `{% set button1 = "Bed camera" %}`. Capital letters don't matter |

If the printer has nothing for the value (`mmu` on a printer without an
MMU, for example), or no custom button has that name, the line changes
nothing.

Telegram, Discord, Gotify, Slack, Matrix and Signal show the buttons as
links in the text, and Pushover shows only the first one. A webhook's fields follow the
drop-downs, but not a button set by a template.

## Filters

A filter changes how a value is shown. It is written after the value,
with a `|` between them: `{{ job.time.remaining|duration }}`. Jinja has
many filters of its own, such as `round`, `int`, `default`, `join` and
`upper`
([Jinja's list ↗](https://jinja.palletsprojects.com/en/stable/templates/#list-of-builtin-filters)).
Pushraker adds these:

| Filter | Example |
|---|---|
| `duration(pattern)` | `"H:MM"` → `76:05`, `"D H:MM"` → `3 4:05`. No pattern: `76h 05m` |
| `clock(pattern)` | `"HH:MM"` → `09:05`, with `+1d ` when it's tomorrow |
| `toolhead(pattern)` | `extruder1` → `Toolhead 2`. `"T#"` → `T2` |
| `pct(decimals)` | `0.42` → `42%` |
| `plural(one, many)` | `3\|plural("a pause", "pauses")` → `3 pauses` |
| `plural(…, rule="polish")` | The same for a language that counts in other ways: one text for each of its forms, `{n}` in them for the number |
| `ordinal` | `2` → `2nd` |
| `lines` | A list, one item per line |

## Custom notifications

A custom notification is one you write yourself, sent when a condition
you choose becomes true: the bed has cooled, a certain layer is
reached, a message appears in the console. Custom notifications are on
each printer's **Custom notifications** tab. Press **➕ Add
new** to open the editor, which has three more fields for a
custom notification: [**Name**, **When** and **Send**](#name-when-and-send).

### Set preview conditions

A notification often depends on something that isn't happening while you
write it: a certain material, a pause, a Tuesday morning. **Preview
conditions**, beside **Preview**, is how you try the notification out
without waiting for it. It opens the window **Set preview conditions**,
which lists every value that the notification uses. Change any of them,
and the preview shows the notification as it would be sent under those
conditions.

<img width="760" alt="The window Set preview conditions beside the preview: the material set to ASA, the date and time to a Tuesday morning, and the state of the condition: True" src="screenshots/editor-preview-conditions.png" /><br>
<sub>Trying out a notification for prints with ASA</sub>

**An example: ASA on a weekday.** Suppose you want a reminder to
ventilate the room when a print with ASA starts, but only from Monday to
Friday.

1. On the **Custom notifications** tab, choose **A print with ASA started**
   under **Load example**. The editor opens with the
   notification filled in.
2. Add the weekday at the end of **When**, so that it reads:

   ```jinja
   job.state == "printing" and "ASA" in job.filaments.materials and event.time.weekday_number <= 5
   ```

   The days are numbered from Monday, which is 1.
3. Press **Preview conditions**. Set **Print state** to `printing`,
   **Filaments: material** to `ASA`, and **Date and time** to a Tuesday.
   **State**, at the top of the window, says **True**: the notification
   would be sent, and the preview shows what it would say.
4. Set **Date and time** to a Saturday. **State** changes to **False**:
   the notification wouldn't be sent.
5. Press [**Test**](#test) to receive the notification on your phone or
   computer, then **Save**.

Good to know when you fill in the window:

- Some values have several parts, such as the materials of a print. Type
  commas between the parts: `PLA, PETG`. A part that has a comma of its
  own goes in double quotes.
- Type a length of time as `1h 20m`. An empty box means that the value
  is empty.
- **Date and time** sets the clock for the whole notification: the
  weekday, the hour and the ETA follow from it. The ETA also follows from
  the time remaining.
- A condition that has to last, such as `for 3 minutes`, counts as having
  lasted long enough.
- **Back to actual** puts one value back to what it really is, and
  **Reset** puts all of them back. While any value is set, the line above
  the preview says how many: **2 set by you**, for example.
- Values that are the same every time aren't listed, such as the
  printer's name, its addresses and Pushraker's own settings. A value that
  a template reads through a name it works out itself (`job[name]`) isn't
  listed either.

The conditions are saved with the notification when you press **Save** and
then **Save & Apply**, so they are there the next time you open the editor.
They are part of an exported notification and of a backup. They are only
for the preview and for **Test**: the notifications that Pushraker sends
by itself always go by what the printer is really doing.

Until you set anything, the preview goes by the printer as it is at that
moment. While nothing is printing, it shows a sample print job.

### Test

**Test** sends the notification at once, as the preview shows it, to the
destinations chosen for it, with its own topic, priority, picture and
buttons. Changes that aren't saved yet are included. It is sent even when
the notification's condition is false or Do not disturb is on, and it
doesn't count for **At most one every** or once per print job.

### Name, When and Send

**Name** is the notification's name: letters, digits and `_`. G-code
sends the notification by this name, as `pushraker.<name>`.

**When** is the condition, written like the condition of a Jinja `if`.
Under the field, **State** shows whether the condition is true at the
moment, or under the [conditions you set](#set-preview-conditions). The drop-down beside **When** chooses when Pushraker checks the
condition:

- **every 5 seconds.** The notification is sent when the condition
  turns from false to true.
- At an event, such as each layer change. The notification is sent each
  time the event happens while the condition is true. Each event adds
  values of its own, which the condition and the template can use:

| Event | `event.*` |
|---|---|
| Each layer change | `layer`, `previous_layer` |
| Each tool change | `toolhead`, `previous_toolhead` |
| Each object change | `object`, `previous_object` |
| An object is excluded | `object` |
| Each 1% of progress | `progress` |
| Each console message | `message` |

**Send** chooses how often the notification may be sent: each time the
condition turns true (at most once a minute), once per print job, once
per print job and again after a pause, or at most once in a number of
minutes that you choose.

Two examples of conditions checked every 5 seconds: the bed has cooled
below 40 °C with its heater off, and a print with more than one
filament has reached 90%.

```jinja
printer.heater_bed.temperature < 40 and not printer.heater_bed.target
job.progress >= 90 and job.filaments.count > 1
```

#### Something that lasts: `for 3 minutes`

A condition checked every 5 seconds can end with how long it has to stay
true before the notification is sent. This one is sent when the chamber
of a Snapmaker U1 has been above 60 °C for 3 minutes:

```jinja
printer["temperature_sensor cavity"].temperature > 60 for 3 minutes
```

- Write `for`, a number, and `seconds`, `minutes` or `hours`, from 1
  second to 24 hours.
- For several conditions together, use brackets. In the first line
  below, both have to be true for 10 minutes. In the second, only the
  temperature does.

```jinja
(job.state == "paused" and printer.heater_bed.target > 0) for 10 minutes
job.state == "printing" and (printer.heater_bed.temperature < 50 for 2 minutes)
```

- If the condition is false at one of the checks, even briefly, the time
  starts again from zero. If a temperature goes back and forth around
  your limit, choose a limit a little lower or higher.
- The time also starts again when Pushraker restarts, when you change
  **When**, and when the printer hasn't answered for a while (15 seconds
  to a minute, depending on the time you wrote).
- The notification is sent once. It can be sent again after the
  condition has been false and then true for the whole time again.
  **Send** can limit that further, for example to once per print job.
- `for 3 minutes` works only in **When**, with **every 5 seconds**
  chosen beside it. Under the field, **State** shows how long the
  condition of a saved notification has been true.

Three examples of conditions checked at an event: every 5th layer (at
each layer change), a tool change to a toolhead loaded with TPU (at
each tool change), and a console message that contains "Probe" (at each
console message).

```jinja
job.layer % 5 == 0
extruders.current.filament.material == "TPU"
"Probe" in event.message
```

### Examples to load

**Load example**, to the right of **Import…**, opens the editor
with a ready-made notification. Nothing is saved until you press **Save**
in the editor and then **Save & Apply**. The first line of its
**Contents** is a comment that says what to change. The list has only the
examples that suit your printer: the one about the chamber needs a chamber
sensor, and the one about Obico needs the Obico plugin.

Each example also shows one way to write a condition:

| Example | What it shows |
|---|---|
| Layer 120 is done | A condition checked at each layer change. `event.previous_layer <= 120 and event.layer > 120` is true at the change from layer 120 to the next one |
| Every 50 layers | `%` gives what is left after a division. `event.layer % 50 == 0` is true at layers 50, 100, 150 and so on. **Send** is each time |
| 30 minutes left | Times are in seconds, so `30 * 60` is 30 minutes. `not job.time.estimated < 30 * 60` leaves out prints shorter than that. **Send** is once per print job, because the time left can go up again |
| The print has been paused for 20 minutes | `for 20 minutes` waits until the condition has been true for that long: [Something that lasts](#something-that-lasts-for-3-minutes) |
| The chamber has been above 60° for 3 minutes | A value of the printer's own, `printer["…"].temperature`. The example has the name of your printer's chamber sensor in it |
| The bed is still hot 30 minutes after the print | Brackets make `for 30 minutes` count for two conditions together. In **Contents**, an `if` adds a line only when the bed's heater is on |
| A print with ASA started | `"ASA" in job.filaments.materials` looks for a word in a list: the materials that the print uses |
| A print longer than 10 hours started | `job.time.estimated` is the slicer's estimate, in seconds. If the file has no estimate, nothing is sent |
| In the morning: a print is done | `job.state` stays `complete` until the next print starts, so a condition can wait for an hour of the day: `event.time.hour == 7`. A print that finished at 3:00 is told at 7:00. The file comes from `printer.print_stats.filename`, because `job.file` is empty a few minutes after a print ends. **Send** is once per print job. A print that finished the day before is told too, if no other print has started since |
| Every Sunday: what the week's prints cost | A day of the week and an hour together: `event.time.weekday == "Sunday" and event.time.hour >= 9` turns true once a week. `machine.cost.week_text` is the cost of all prints that ended in the last 7 days. It is only right when the prices under [Print cost](guide.md#print-cost) are filled in accurately. In **Contents**, an `if` adds a line only when a print was left out because its cost isn't known |
| The nozzle is 10° below its target during a print | Two values compared with each other. `job.layer >= 1` leaves out the heating before the print, and `for 1 minute` leaves out a toolhead that is still heating after a tool change |
| Obico's failure score stays high | A value of a plugin's. `obico.score` is empty while Obico can't be reached, and an empty value is never over 0.6. Needs the [Obico plugin](plugins.md#obico) |

### Sending a custom notification from G-code

On a Klipper printer, G-code or a macro can send a custom notification
by its name, whatever its condition says. For example, for a custom
notification named `bed_cool`:

```
RESPOND PREFIX=notify_custom MSG=pushraker.bed_cool
```

If the console answers "Unknown command", see
[From G-code and macros](incoming.md#from-g-code-and-macros).

Text after the name is added at the end of the notification. The text
can name values, which Pushraker fills in:

```
RESPOND PREFIX=notify_custom MSG="pushraker.bed_cool Layer {{ job.layer }}"
```

- Only a value by its name is filled in: `{{ job.layer }}`,
  `{{ extruders[0].material }}`. The text is never run as a template.
  Filters, sums, `{% if %}`, `{% for %}` and `{% set %}` are sent as
  written. Put those in the custom notification itself, on Pushraker's
  page. G-code can come from a file someone else made, so it gets no
  more than this.
- Inside `MSG="…"`, use single quotes, because the double quotes end
  the message.
- In a macro, wrap the message in `{% raw %}…{% endraw %}`, so that
  Klipper leaves the values for Pushraker to fill in.

Bambu Lab printers can't send notifications from G-code. Use an
[incoming webhook](incoming.md#incoming-webhooks) instead.

### Other ways to use a custom notification

- Another program can send a custom notification through an
  [incoming webhook](incoming.md#incoming-webhooks).
- A custom notification can be saved as a file, to share or to keep.
  See [Notification files](notification-files.md).
