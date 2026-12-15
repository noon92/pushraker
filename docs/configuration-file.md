[pushraker](../README.md) › [Guide](guide.md) › Configuration file

# Configuration file

Settings live in `printer_data/config/pushraker.conf`, a plain INI file.
The settings page writes it; you can edit it by hand too, and pushraker
re-reads it when it changes. Nothing needs a restart.

Tokens and passwords are in `printer_data/pushraker.secrets`, never here.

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

- Each notification: `<name>: on|off, <priority>, email|no_email`.
- Templates and images are stored only where they differ from the
  defaults: `<name>_title`, `_contents`, `_image`, `_camera`, `_card`,
  `_topic`.
- A notification the page leaves off for your printer can still be turned
  on here.
- Custom notifications are sections of their own:

```ini
[pushraker custom bed_cool]
notification: on, default, no_email
evaluate: poll
when: printer.heater_bed.temperature < 40
title: 🔔 {{ machine.name }} {{ event.name }}
contents: Bed {{ printer.heater_bed.temperature|round|int }}°C
image: camera
repeat: change
```

`evaluate`: `poll` (every 5 seconds), `layer`, `tool`, `object`,
`excluded`, `progress` or `console`. `repeat`: `change`, `job`,
`job_pause`, or a number of minutes.

**Other services** (Slack, Matrix, ...): add your own Moonraker
[`[notifier]` ↗](https://moonraker.readthedocs.io/en/latest/configuration/#notifier)
section.
