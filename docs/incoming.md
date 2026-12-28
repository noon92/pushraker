[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Send from a macro, script or another program

# Send a notification from a macro, a script or another program

Pushraker can send notifications for something else than itself: a line of
G-code in a print file, a macro on the printer, a script, or a program such as
Home Assistant. They arrive at the same destinations as the rest, with a
picture from the printer's camera.

- [First: choose where they go](#first-choose-where-they-go)
- [From G-code and macros](#from-g-code-and-macros), on Klipper printers
- [From a script or another program](#incoming-webhooks), with any printer
  - [With a script](#with-a-script)
  - [Home Assistant](#home-assistant)
  - [What can be sent](#what-can-be-sent), and [what Pushraker answers](#what-pushraker-answers)
- [Send one of your own notifications](#send-one-of-your-own-notifications) by its name
- [Mute a print from another program](#mute-a-print-from-another-program)

## First: choose where they go

All of them are sent through one notification, **Incoming (external)
notifications**, on the printer's **Stock notifications** tab. In its **Send
to** column, tick at least one destination, then press **Save & Apply**. Until
you do, incoming notifications aren't sent.

Its priority and its text apply to every incoming notification. In its text,
`event.source` says where a notification came from: `gcode`, or the name of the
incoming webhook.

## From G-code and macros

Klipper's `RESPOND` command sends a notification, in the printer's console, in a
macro or in a print file.

1. Klipper only has this command when `printer.cfg` has a `[respond]` section.
   If it isn't there, add a line with `[respond]` and restart Klipper.
2. Send a title and a text, with `||` between them:

   ```
   RESPOND PREFIX=notify MSG="Print ejection failed || Plate still occupied || max"
   ```

   The third part is the priority: `min`, `low`, `default`, `high` or `max`. You
   can leave it out.

In a macro, the message can have Klipper's own values:

```
RESPOND PREFIX=notify MSG="Print ejection complete || Ejected {printer.print_stats.filename}"
```

- `\n` in the text starts a new line.
- The command can't contain a `;` anywhere, because Klipper treats
  everything after a `;` as a comment. A `*` cuts the message off the
  same way (to Klipper, what follows it is the line's checksum).
- Klipper's own values, such as
  `{printer.print_stats.filename}`, only work in a macro. In the
  console or in a print file, Klipper sends them as they are written.
- [Pushraker's values](values.md) can be named too, and
  Pushraker fills them in. Only a value by its name: the text is never
  run as a template, so filters, sums, `{% if %}` and `{% set %}` are
  sent as written. Up to 20 values in one text; a value's name has up
  to 8 parts after the first (`printer.a.b`). In a macro, wrap the
  message in
  `{% raw %}…{% endraw %}`, so that Klipper leaves the values for
  Pushraker to fill in:

  ```
  RESPOND PREFIX=notify MSG="{% raw %}Ejected {{ job.file }} || Next ETA {{ job.queue.next.eta }}{% endraw %}"
  ```

- Inside `MSG="…"`, write any text in single quotes, because the double
  quotes end the message.
- G-code can't choose a notification's topic, camera or picture. Its
  priority only as the last part of the message, as above.

To stop G-code and macros from sending notifications, clear **Allow from
G-code and macros** on the printer's **General** tab. Incoming webhooks
keep working.

This way of sending doesn't work on printers without Klipper, such as Bambu Lab
printers, which have no console that Pushraker can read. Use an
[incoming webhook](#incoming-webhooks) instead.

<a id="incoming-webhooks"></a>

## From a script or another program

An incoming webhook is a secret address that Pushraker makes for one
program. When the program sends data to the address, Pushraker sends a
notification. Each program gets its own address, so you can shut one
program out without affecting the others.

1. Open the printer's **General** tab. Under **Incoming (external)
   notifications**, type a name for the program (for example, `Obico`) and press
   **Add incoming webhook**.
2. Press **Copy** to copy the address, and paste it into the program.

To delete an incoming webhook, press ✕ beside it, then **Save & Apply**.

⚠️ The address is the only protection. Anyone who has it can send
notifications through Pushraker, without logging in to Moonraker. Keep
it secret, and delete the incoming webhook if the address leaks.

### With a script

The script sends an HTTP POST request with JSON data to the address. For
example, with the command-line tool curl:

```
curl -X POST "http://<printer>/server/pushraker/hook?key=<key>" \
  -H "Content-Type: application/json" \
  -d '{"title": "Possible spaghetti", "message": "Box Riser, layer 352", "priority": "high"}'
```

When Pushraker runs standalone, the address is on the computer
Pushraker runs on, not on the printer. **Copy** always gives the right
address.

### Home Assistant

Home Assistant is a home automation program. To let it send
notifications through Pushraker, add this to Home Assistant's
`configuration.yaml`, with the address of your incoming webhook:

```yaml
rest_command:
  printer_notify:
    url: "http://<printer>/server/pushraker/hook?key=<key>"
    method: POST
    content_type: application/json
    payload: '{"title": "{{ title }}", "message": "{{ message }}", "priority": "{{ priority | default(''default'') }}"}'
```

### What can be sent

| Field | Value |
|---|---|
| `title` | The notification's title. Required |
| `message` | The notification's text. Optional |
| `priority` | `min`, `low`, `default`, `high` or `max`. Optional |
| `image` | `camera` for a picture from the printer's camera, `none` for no picture, or a picture of your own encoded as base64 (JPEG or PNG, 1 MB at most; the notification is sent without a larger one). Optional |

- `title` and `message` are treated as plain text and are never run as
  a template. The notification's template can use them as `event.title`
  and `event.message`.
- One incoming webhook can send at most 6 notifications a minute. More
  are refused with the HTTP status 429.
- The title, the message and any values can be 1 MB of text together. A
  message longer than 20,000 characters is cut. A request with more text,
  or one over 3 MB in all, is refused with the HTTP status 413, and
  **Pushraker errors** reports a request over 3 MB. When the key isn't in
  the address but in the data, the whole request can be 64 KB.
- An incoming webhook works while Klipper is shut down or busy. G-code
  doesn't.
- Standalone, a notification from an incoming webhook is sent even when
  the printer is off or can't be reached. In a template,
  `machine.connected` says whether Pushraker can reach the printer. For
  example, this template adds a note when it can't:

  ```
  {{ event.message }}{% if not machine.connected %} (printer offline){% endif %}
  ```

### What Pushraker answers

Pushraker answers `{"result": {"queued": true, "notification":
"…"}}` when the notification was accepted (`notification` is the
row it went to). A `note` says when its picture was left out because it
is too large. When it wasn't accepted, `queued` is `false` and
`why` gives the reason, although the HTTP status is still 200. For
example, `Not sent: no destination ticked for Incoming (external)
notifications` means that the notification has nowhere to go: tick a
destination for it on the **Stock notifications** tab. `Not sent:
notifications are disabled` means that **Enable notifications** is off
for the printer.

<a id="sending-a-custom-notification-from-g-code"></a>

## Send one of your own notifications

A [custom notification](custom-notifications.md) can be sent by its name,
whatever its condition says. It goes to its own destinations, with its own text
and picture. In these examples it is named `bed_cool`.

**From G-code or a macro,** on a Klipper printer:

```
RESPOND PREFIX=notify_custom MSG=pushraker.bed_cool
```

If the console answers "Unknown command", see
[From G-code and macros](#from-g-code-and-macros).

Text after the name is added at the end of the notification. The text
can name values, which Pushraker fills in:

```
RESPOND PREFIX=notify_custom MSG="pushraker.bed_cool Layer {{ job.layer }}"
```

- Only a value by its name is filled in: `{{ job.layer }}`,
  `{{ extruders[0].filament.material }}`. The text is never run as a template.
  Filters, sums, `{% if %}`, `{% for %}` and `{% set %}` are sent as
  written. Put those in the custom notification itself, on Pushraker's
  page. G-code can come from a file someone else made, so it gets no
  more than this.
- Inside `MSG="…"`, use single quotes, because the double quotes end
  the message.
- In a macro, wrap the message in `{% raw %}…{% endraw %}`, so that
  Klipper leaves the values for Pushraker to fill in.

**From a script or another program,** through its
[incoming webhook](#incoming-webhooks), send the name and any values for it:

```json
{"notification": "bed_cool", "values": {"where": "Box Riser"}}
```

The custom notification's text can use each value as `event.<name>`, in this
example `event.where`.

## Mute a print from another program

Another program, for example Home Assistant or a phone shortcut, can
mute and unmute the running print. On a printer, send `POST
http://<printer>:7125/server/pushraker/mute` with the JSON body
`{"mute": true}` (or `false`); `GET` on the same address answers whether
a print is running and whether it is muted. With standalone, send the
same request to
`http://<Pushraker's address>:<port>/p/<printer id>/server/pushraker/mute`
(it needs the login when a password is set). `<printer id>` is the part
after `/p/` in the address of that printer's settings page.

When a standalone Pushraker watches a Klipper printer, the other program
can also send the request to the printer's Moonraker, which passes it on to
Pushraker. To find the name to send it to, open
`http://<printer>:7125/server/extensions/list` and look for the one that
starts with `pushraker-`. Then send `POST
http://<printer>:7125/server/extensions/request` with the JSON body
`{"agent": "<the name>", "method": "post_mute", "arguments": {"mute": true}}`.
