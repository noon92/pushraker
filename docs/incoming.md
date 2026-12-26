[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Incoming notifications

# Incoming (external) notifications

Pushraker sends its own notifications about your printer. It can also
send notifications for something else: a line of G-code in a print
file, a macro on the printer, or another program such as Home
Assistant. That way, those notifications arrive at the same
destinations as the rest, with a picture from the printer's camera.

This page explains the two ways to send one:
[from G-code and macros](#from-g-code-and-macros), and through an
[incoming webhook](#incoming-webhooks), which is a secret address that
another program sends its notification to.

All of them are sent through one notification on the printer's **Stock
notifications** tab, **Incoming (external) notifications**. Its
destinations, its priority and its template apply to every incoming
notification. In its **Send to** column, tick at least one destination:
until you do, incoming notifications aren't sent.

In that notification's template, `event.source` says where a
notification came from: `gcode`, or the name of the incoming webhook.

## From G-code and macros

On a Klipper printer, a notification is sent with Klipper's `RESPOND`
command, in the printer's console, in a macro or in a print file:

```
RESPOND PREFIX=notify MSG="Print ejection complete || Ejected {printer.print_stats.filename}"
RESPOND PREFIX=notify MSG="Print ejection failed || Plate still occupied || max"
```

- The first example belongs in a macro: Klipper fills in
  `{printer.print_stats.filename}` only there.
- Klipper only has the `RESPOND` command when `printer.cfg` has a
  `[respond]` section. If the console answers "Unknown command", add a
  line with `[respond]` to `printer.cfg` and restart Klipper.
- The message has up to three parts, separated by `||`: the title, the
  text, and the priority. The priority is optional and is one of `min`,
  `low`, `default`, `high` and `max`.
- `\n` in the text starts a new line.
- The command can't contain a `;` anywhere, because Klipper treats
  everything after a `;` as a comment. A `*` cuts the message off the
  same way (to Klipper, what follows it is the line's checksum).
- In a macro, Klipper's own values can be used, such as
  `{printer.print_stats.filename}`.
- [Pushraker's values](pushraker-values.md) can be named too, and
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

This way of sending doesn't work on Bambu Lab printers, which have no
console that Pushraker can read. Use an incoming webhook instead.

To send one of your own custom notifications by its name, see
[Custom notifications](templates.md#custom-notifications).

## Incoming webhooks

An incoming webhook is a secret address that Pushraker makes for one
program. When the program sends data to the address, Pushraker sends a
notification. Each program gets its own address, so you can shut one
program out without affecting the others.

To make one, open the printer's **General** tab. Under **Incoming
(external) notifications**, type a name for the program (for example,
`Obico`) and press **Add incoming webhook**. Press **Copy** to copy the
address, and paste it into the program. To delete an incoming webhook,
press ✕ beside it, then **Save & Apply**.

The program sends an HTTP POST request with JSON data to the address.
For example, with the command-line tool curl:

```
curl -X POST "http://<printer>/server/pushraker/hook?key=<key>" \
  -H "Content-Type: application/json" \
  -d '{"title": "Possible spaghetti", "message": "Box Riser, layer 352", "priority": "high"}'
```

When Pushraker runs standalone, the address is on the computer
Pushraker runs on, not on the printer. **Copy** always gives the right
address.

| Field | Value |
|---|---|
| `title` | The notification's title. Required |
| `message` | The notification's text. Optional |
| `priority` | `min`, `low`, `default`, `high` or `max`. Optional |
| `image` | `camera` for a picture from the printer's camera, `none` for no picture, or a picture of your own encoded as base64 (JPEG or PNG, 10 MB at most). Optional |

- To send one of your custom notifications instead, send its name and
  any values for it:
  `{"notification": "bed_cool", "values": {"where": "Box Riser"}}`. The
  custom notification's template can use each value as `event.<name>`,
  in this example `event.where`.
- `title` and `message` are treated as plain text and are never run as
  a template. The notification's template can use them as `event.title`
  and `event.message`.
- One incoming webhook can send at most 6 notifications a minute. More
  are refused with the HTTP status 429.
- Pushraker answers `{"result": {"queued": true, "notification":
  "…"}}` when the notification was accepted (`notification` is the
  row it went to). When it wasn't accepted, `queued` is `false` and
  `why` gives the reason, although the HTTP status is still 200. For
  example, `Not sent: no destination ticked for Incoming (external)
  notifications` means that the notification has nowhere to go: tick a
  destination for it on the **Stock notifications** tab. `Not sent:
  notifications are disabled` means that **Enable notifications** is off
  for the printer.
- An incoming webhook works while Klipper is shut down or busy. G-code
  doesn't.
- Standalone, a notification from an incoming webhook is sent even when
  the printer is off or can't be reached. In a template,
  `machine.connected` says whether Pushraker can reach the printer. For
  example, this template adds a note when it can't:

  ```
  {{ event.message }}{% if not machine.connected %} (printer offline){% endif %}
  ```

⚠️ The address is the only protection. Anyone who has it can send
notifications through Pushraker, without logging in to Moonraker. Keep
it secret, and delete the incoming webhook if the address leaks.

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
