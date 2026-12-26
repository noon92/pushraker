[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Edit a notification

# Edit a notification

You can change what every notification says, which picture it carries, how
urgent it is and which buttons it has. This page explains how, from changing
a few words to texts that depend on the print.

- **Start**
  - [Change what a notification says](#change-what-a-notification-says), step by step
  - [The editor](#the-editor), and [how often a notification is sent](#how-often-it-is-sent)
  - [Try it out](#set-preview-conditions) without starting a print, and [send yourself a test](#test)
- **The text**
  - [How a text is written](#writing-one)
  - [Let the text decide](#priority-topic-image): its priority, its picture, where it goes, or not to send it
  - [Filters](#filters): how a value is shown, for example "1h 12m"
- **The rest**
  - [Picture](#image)
  - [Buttons](#buttons)
- **On other pages**
  - [Write your own notification](custom-notifications.md), sent when a condition is true
  - [Values for templates](values.md): everything a text can show
  - [Share a notification](notification-files.md) as a file

## Change what a notification says

For example, to change the text of **Print complete**:

1. Open Pushraker's settings page. In the menu, under **Printers**, choose
   your printer and then its **Stock notifications** tab.
2. Press **Edit** beside **Print complete**. The editor opens.
3. Change the **Title** or the **Contents**. The **Preview** shows the
   notification as you type. To add a value, such as the time the print took,
   put the cursor where it should be and click the value under **Objects**.
4. Press **Test** to receive the notification as it is now.
5. Press **Save**, and then **Save & Apply** at the bottom of the page.

**Reset**, in the editor, puts Pushraker's own text back.

A notification that you wrote yourself is edited in the same way, on the
**Custom notifications** tab.

## The editor

<img width="760" alt="The editor for Print started" src="screenshots/editor-print-started.png" /><br>
<sub>The editor, open on the Print started notification</sub>

The editor has the notification's **Title**, **Contents** and **Image**, and
a **Preview** that shows the notification as it would be sent, with its
buttons. Under the preview you choose what each [button](#buttons) opens.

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
- A red `*` on a notification's **Edit** button means that the notification
  was changed from Pushraker's default. **Reset** puts the default back.
- **Export** saves the notification as a file, to
  [share it or keep it](notification-files.md).
- Pushraker stores only what you change. Everything else follows
  Pushraker's defaults, including improved defaults in later versions.
- **Install CodeMirror**, above **Contents**, adds a better text editor to
  the editing fields, with line numbers, colours and autocomplete. It is
  installed at once, and what you have typed stays. It is one of
  Pushraker's [plugins](plugins.md#codemirror): turn it off, update it or
  uninstall it in **Plugins and harnesses**. The link is gone once it is
  installed.

### How often it is sent

**At most one every**, in the editor, limits how often a notification is
sent. A notification that would be sent again within the time you
choose is dropped. The time can be from 1 minute to 1 hour. There is no
limit unless you set one.

**Repeat until dealt with**, in the editor of **Print paused**, **Error**
and **Klipper shutdown**, does the opposite: it sends the notification
again for as long as the printer waits. See
[Repeat until dealt with](notifications.md#repeat-until-dealt-with).

## Set preview conditions

A notification often depends on something that isn't happening while you
write it: a certain material, a pause, a Tuesday morning. **Preview
conditions**, beside **Preview**, is how you try the notification out
without waiting for it. It opens the window **Set preview conditions**,
which lists every value that the notification uses. Change any of them,
and the preview shows the notification as it would be sent under those
conditions.

<img width="760" alt="The window Set preview conditions beside the preview: the material set to ASA, the date and time to a Tuesday morning, and the state of the condition: True" src="screenshots/editor-preview-conditions.png" /><br>
<sub>Trying out a notification for prints with ASA</sub>

[Write your own notification](custom-notifications.md#for-example-petg-and-longer-than-three-hours)
goes through an example.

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


<a id="writing-one"></a>

## How a text is written

A notification's title and text are a template: text with placeholders that
Pushraker fills in when it sends the notification. Templates are written in
[Jinja ↗](https://jinja.palletsprojects.com/en/stable/templates/), the same
template language that Klipper macros use. You don't need to know Jinja to
make small changes: the editor inserts the pieces for you.

For example:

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

[Values for templates](values.md) lists every value.

<a id="priority-topic-image"></a>

## Let the text decide

A notification's priority, picture and other settings are set in its editor.
Its text can also set them, with a line that isn't sent. One notification can
then behave differently depending on what happened. For example, this line
raises the priority when a pause was planned in the file:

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
| `button1`, `button2`, `button3` | What that button opens: `ui`, `camera`, `error`, `spoolman`, `mmu`, `mute`, `stop`, `none`, or the name of a custom button. See [Buttons on one notification](buttons-links.md#buttons-on-one-notification) |
| `timezone` | A time zone for this notification's ETA, for example `"Europe/Warsaw"` |
| `card` | `false` leaves out the [status card](destinations.md#status-card) |
| `destinations` | The only destinations to send to, by name: `["ntfy", "Email"]` |
| `skip` | Destinations to leave out, by name: `["ntfy 2"]` |
| `send` | `false` stops the notification from being sent. For example: `{% if "ASA" not in job.filaments.materials %}{% set send = false %}{% endif %}` |

**Only for some prints.** This example keeps **Print complete** from being
sent unless the print took longer than three hours by the slicer's estimate
and used PETG. Put it in the notification's **Contents**, above the text:

```jinja
{% if not ("PETG" in job.filaments.materials and job.time.estimated > 3 * 60 * 60) %}
{% set send = false %}
{% endif %}
```

**Another destination while one is quiet.** This example sends the
notification to a destination named `Phone`, and to one named `Email`
instead while [Do not disturb](quiet.md#do-not-disturb) applies to `Phone`:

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

<img width="340" alt="A pause written into the print job, sent at the highest priority, in the ntfy app" src="screenshots/ntfy-paused-by-print-job.png" /><br>
<sub>A pause planned in the print job, sent at max priority</sub>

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

<a id="image"></a>

## Picture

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

## Buttons

A notification has up to three buttons, such as **Web UI** and **Live
Camera**. Which ones it has is set for all of a printer's notifications on
its **Buttons/links** tab. To give one notification other buttons, use the
three drop-downs under the **Preview**, or a line in its text:
[Buttons on one notification](buttons-links.md#buttons-on-one-notification).

## Sections on other pages

Earlier versions of Pushraker link to these sections here.

- <a id="custom-notifications"></a>[Custom notifications](custom-notifications.md)
- <a id="name-when-and-send"></a>[Name, When and Send](custom-notifications.md#when-it-is-sent)
- <a id="something-that-lasts-for-3-minutes"></a>[Something that lasts](custom-notifications.md#something-that-lasts)
- <a id="examples-to-load"></a>[Examples to load](custom-notifications.md#examples-to-load)
- <a id="sending-a-custom-notification-from-g-code"></a>[Sending a custom notification from G-code](incoming.md#send-one-of-your-own-notifications)
