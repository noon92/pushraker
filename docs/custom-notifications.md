[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Write your own notification

# Write your own notification

A custom notification is one that you write yourself. It is sent when a
condition that you choose becomes true: a print with PETG started, a certain
layer is reached, the chamber has been too warm for 3 minutes.

- [Make one](#make-one)
  - [For example: PETG and longer than three hours](#for-example-petg-and-longer-than-three-hours)
  - [For example: ASA on a weekday](#for-example-asa-on-a-weekday), tried out in the preview
- [When it is sent](#when-it-is-sent)
  - [A condition checked every 5 seconds](#every-5-seconds)
  - [Something that lasts](#something-that-lasts), such as a pause of 20 minutes
  - [At an event](#at-an-event), such as a new layer or a message in the console
- [How often it is sent](#how-often-it-is-sent)
- [Examples to load](#examples-to-load): twelve that are ready to use
- [Send it from a macro or a program](#send-it-from-a-macro-or-a-program), and [share it](#share-it)

Everything about its text, picture and buttons is the same as for
Pushraker's own notifications: [Edit a notification](templates.md).

## Make one

1. Open Pushraker's settings page. In the menu, under **Printers**, choose
   your printer and then its **Custom notifications** tab.
2. Press **➕ Add new**. The editor opens. To start from a ready-made one
   instead, press **Load example** and choose from the
   [examples](#examples-to-load).
3. Enter a **Name**: up to 32 letters, digits and `_`, starting with a letter.
4. In **When**, write the [condition](#when-it-is-sent). Under **Send**, choose
   [how often](#how-often-it-is-sent) the notification may be sent.
5. Write the **Title** and the **Contents**.
6. [Try it out](templates.md#set-preview-conditions): press **Preview
   conditions** to see it under other conditions, and **Test** to receive it.
7. Press **Save**. In the list, tick where the notification goes in the
   **Send to** column, then press **Save & Apply**.

### For example: PETG and longer than three hours

This notification is sent when a print starts that uses PETG and takes longer
than three hours.

- **When**, with **every 5 seconds** beside it:

  ```jinja
  job.state == "printing" and "PETG" in job.filaments.materials and job.time.estimated > 3 * 60 * 60
  ```

- **Send:** once per print job.
- **Title:**

  ```jinja
  🔔 {{ machine.name }}: a long PETG print started
  ```

- **Contents:**

  ```jinja
  {{ job.file }}, about {{ job.time.estimated|duration }}, ETA {{ job.time.eta }}
  ```

What the condition says, part by part:

- `job.state == "printing"` is true while the printer prints.
- `"PETG" in job.filaments.materials` is true when PETG is one of the
  materials that the print uses. For prints that use nothing but one PETG
  filament, add `and job.filaments.count == 1`. Write the material as your
  slicer does: `PETG` isn't `PETG-CF`.
- `job.time.estimated` is the slicer's estimate, in seconds, so three hours
  are `3 * 60 * 60`. If the file has no estimate, nothing is sent.

To get such a message at the **end** of the print, change `"printing"` to
`"complete"`. To receive Pushraker's own **Print complete** only for these
prints, let [its text decide](templates.md#priority-topic-image).

### For example: ASA on a weekday

Suppose you want a reminder to ventilate the room when a print with ASA
starts, but only from Monday to Friday.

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
5. Press [**Test**](templates.md#test) to receive the notification on your phone or
   computer, then **Save**.

## When it is sent

**When** is a condition, written like the condition of a Jinja `if`. Under the
field, **State** shows whether it is true at the moment, or under the
[conditions you set for the preview](templates.md#set-preview-conditions). The
drop-down beside **When** chooses when Pushraker checks it: every 5 seconds, or
at an event. [Values for templates](values.md) lists what a condition can use.

### Every 5 seconds

The notification is sent when the condition turns from false to true. Here are
two examples: the bed has cooled below 40 °C with its heater off, and a print
with more than one filament has reached 90%.

```jinja
printer.heater_bed.temperature < 40 and not printer.heater_bed.target
job.progress >= 90 and job.filaments.count > 1
```

If you leave **When** empty, the notification is only sent
[from a macro or a program](#send-it-from-a-macro-or-a-program).

<a id="something-that-lasts-for-3-minutes"></a>

### Something that lasts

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

### At an event

The notification is sent each time the event happens while the condition is
true. With an empty **When**, it is sent every time. Each event adds values of
its own, which the condition and the text can use:

| Event | `event.*` |
|---|---|
| Each layer change | `layer`, `previous_layer` |
| Each tool change | `toolhead`, `previous_toolhead` |
| Each object change | `object`, `previous_object` |
| An object is excluded | `object` |
| Each 1% of progress | `progress` |
| Each console message | `message` |

Here are three examples: every 5th layer (at each layer change), a tool change
to a toolhead loaded with TPU (at each tool change), and a console message that
contains "Probe" (at each console message).

```jinja
job.layer % 5 == 0
extruders.current.filament.material == "TPU"
"Probe" in event.message
```

## How often it is sent

**Send** chooses how often the notification may be sent:

- each time the condition turns true, at most once a minute (at an event, at
  most once in 10 seconds);
- once per print job;
- once per print job, and again after a pause;
- at most once in a number of minutes that you choose.

## Examples to load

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
| The print has been paused for 20 minutes | `for 20 minutes` waits until the condition has been true for that long: [Something that lasts](#something-that-lasts) |
| The chamber has been above 60° for 3 minutes | A value of the printer's own, `printer["…"].temperature`. The example has the name of your printer's chamber sensor in it |
| The bed is still hot 30 minutes after the print | Brackets make `for 30 minutes` count for two conditions together. In **Contents**, an `if` adds a line only when the bed's heater is on |
| A print with ASA started | `"ASA" in job.filaments.materials` looks for a word in a list: the materials that the print uses |
| A print longer than 10 hours started | `job.time.estimated` is the slicer's estimate, in seconds. If the file has no estimate, nothing is sent |
| In the morning: a print is done | `job.state` stays `complete` until the next print starts, so a condition can wait for an hour of the day: `event.time.hour == 7`. A print that finished at 3:00 is told at 7:00. The file comes from `printer.print_stats.filename`, because `job.file` is empty a few minutes after a print ends. **Send** is once per print job. A print that finished the day before is told too, if no other print has started since |
| Every Sunday: what the week's prints cost | A day of the week and an hour together: `event.time.weekday == "Sunday" and event.time.hour >= 9` turns true once a week. `machine.cost.week_text` is the cost of all prints that ended in the last 7 days. It is only right when the prices under [Print cost](printer-settings.md#print-cost) are filled in accurately. In **Contents**, an `if` adds a line only when a print was left out because its cost isn't known |
| The nozzle is 10° below its target during a print | Two values compared with each other. `job.layer >= 1` leaves out the heating before the print, and `for 1 minute` leaves out a toolhead that is still heating after a tool change |
| Obico's failure score stays high | A value of a plugin's. `obico.score` is empty while Obico can't be reached, and an empty value is never over 0.6. Needs the [Obico plugin](plugins.md#obico) |

## Send it from a macro or a program

On a Klipper printer, G-code or a macro can send a custom notification by its
name. On any printer, a script or another program can. See
[Send one of your own notifications](incoming.md#send-one-of-your-own-notifications).

## Share it

**Export**, in the editor, saves the notification as a file for somebody else,
or to keep. An AI assistant can also write one for you. See
[Share a notification](notification-files.md).
