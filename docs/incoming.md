[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › Incoming notifications

# Incoming (external) notifications

Notifications sent from outside Pushraker: by G-code and macros, or by
another program. They go out through the **Incoming (external)
notifications** row: its checkboxes, priority and templates.

In a template, `event.source` says who sent it: `gcode`, or the incoming
webhook's name.

A webhook's notification goes out even when the printer is off or
unreachable (standalone). `machine.connected` says whether Pushraker can
reach it; to say so in the message:

```
{{ event.message }}{% if not machine.connected %} (printer offline){% endif %}
```

## From G-code and macros

Klipper printers only. Bambu Lab printers have no console Pushraker can
read: use an incoming webhook.

```
RESPOND PREFIX=notify MSG="Print ejection complete || Ejected {printer.print_stats.filename}"
RESPOND PREFIX=notify MSG="Print ejection failed || Plate still occupied || max"
```

- `title || message || priority`. The priority (`min`, `low`, `default`,
  `high`, `max`) is optional.
- `\n` in the message is a line break.
- No `;` anywhere: Klipper ends the line there.
- In macros, Klipper's own values work (`{printer.print_stats.filename}`).
- Pushraker's values work inside `{% raw %}…{% endraw %}`:

  ```
  RESPOND PREFIX=notify MSG="{% raw %}Ejected {{ job.file }} || Next ETA {{ job.queue.next.eta }}{% endraw %}"
  ```

- Inside `MSG="…"`, write strings in single quotes.
- On the public ntfy.sh server, G-code can't set the topic.
- **Allow from G-code and macros** (General tab) turns all of this off.

To send one of your own notifications by name: see
[Custom notifications](templates.md#custom-notifications).

## Incoming webhooks

Each program gets its own secret URL. On the **General** tab, under
**Incoming (external) notifications**: type a name (e.g. `Obico`) and press
**Add incoming webhook**. **Copy** its URL into the program. ✕ deletes it.

The program sends a POST with JSON (standalone: to Pushraker's address
and port, not the printer's; **Copy** gives the right URL):

```
curl -X POST "http://<printer>/server/pushraker/hook?key=<key>" \
  -H "Content-Type: application/json" \
  -d '{"title": "Possible spaghetti", "message": "Box Riser, layer 352", "priority": "high"}'
```

| Field | |
|---|---|
| `title` | Required |
| `message` | Optional |
| `priority` | `min`, `low`, `default`, `high`, `max` |
| `image` | `camera`, `none`, or a picture as base64 (JPEG or PNG, up to 10 MB) |

- One of your custom notifications instead:
  `{"notification": "bed_cool", "values": {"where": "Box Riser"}}`. Its
  template gets each value as `event.<name>`.
- `title` and `message` are plain text, never run as a template. The
  notification's template has them as `event.title` and `event.message`.
- At most 6 a minute from one webhook; more are refused (HTTP 429).
- The answer says whether it was queued: `{"queued": true}`.
- It works while Klipper is shut down or busy, unlike G-code.

⚠️ The URL is the only lock: anyone who has it can send notifications. It
needs no Moonraker login.

**Home Assistant**, in `configuration.yaml`:

```yaml
rest_command:
  printer_notify:
    url: "http://<printer>/server/pushraker/hook?key=<key>"
    method: POST
    content_type: application/json
    payload: '{"title": "{{ title }}", "message": "{{ message }}", "priority": "{{ priority | default(''default'') }}"}'
```
