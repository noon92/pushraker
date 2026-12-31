[Pushraker](../README.md) › [Guide](guide.md) › Configuration file

# Configuration file

Pushraker keeps its settings in a text file named `pushraker.conf`. The
settings page writes this file, so most people never need to open it.
This page describes the file for those who want to edit settings by
hand, copy them between printers, or change the few settings that
aren't on the settings page.

- [Settings set by hand](#settings-set-by-hand) (standalone only): the ones
  that aren't on the settings page
- [Where the file is, and how it is read](#where-the-file-is)
- [Defaults](#defaults): why a line starts with `#`
- [An example](#an-example) of the whole file
- [Notifications](#notifications)
- [Custom notifications](#custom-notifications)
- [Other notification services](#other-notification-services)

To go back to an older version of Pushraker with its settings, see
[Go back to an older version](updates.md#going-back-to-an-older-version).

## Settings set by hand

Three of Pushraker's settings aren't on the settings page. They are set
in a file, `pushraker.conf`, in Pushraker's data folder
(`~/pushraker-data` with pip, the
`pushraker-data` volume with Docker). Pushraker reads the file whenever
a setting is used, so no restart is needed.

```ini
[pushraker]
# countdown: 3        # seconds before a confirmation's red button works (Reset, Remove, Restore); 0: none
allowed_hosts: pushraker.example.com   # names besides the local ones that may open Pushraker (a reverse proxy's), comma-separated
trusted_proxies: 192.168.1.5            # a reverse proxy's IP address, comma-separated
```

- `countdown` is the number of seconds you must wait before the red
  button in a confirmation window (Reset, Remove, Restore) can be
  pressed. The default is 3. To change it, delete the `#` and the space
  after it, and write another number (0 to 60). With 0 there is no wait.
- `allowed_hosts` lists more names under which Pushraker's settings page
  may be opened. You need it only when you open Pushraker by several
  names of your own: for one name, enter it under **Pushraker › General ›
  Address** (see
  [Opening Pushraker by a name of your own](tailscale.md#opening-pushraker-by-a-name-of-your-own)).
- `trusted_proxies` is for a reverse proxy, a web server through which you
  open Pushraker. Write the proxy's IP address, or its network (for
  example `172.17.0.0/16`), as Pushraker sees it. Pushraker holds logins
  back after 5 wrong passwords from one address. Without this setting,
  everyone who comes through the proxy counts as one address, so somebody
  else's wrong passwords can keep you from logging in. With it, each
  visitor is counted separately. The proxy must send the
  `X-Forwarded-For` header, which most do.

The file `standalone.json` in the data folder is Pushraker's own record
of the printers and the password. Don't edit it.

## Where the file is

- When Pushraker is installed on a printer, the file is
  `printer_data/config/pushraker.conf`. It is a plain INI file: sections
  in square brackets, and one `name: value` setting on each line.
- Pushraker reads the file again whenever the file changes, so an edit
  takes effect without restarting anything.
- If a number in the file is outside the range its setting allows,
  Pushraker uses the nearest allowed number and keeps working. It sends
  a **Pushraker errors** notification that names the setting, and the
  settings page offers to save the corrected number.
- Tokens and passwords are never in this file. They are kept in
  `printer_data/pushraker.secrets`.
- A line that starts with `#` is a comment. A setting you have never
  changed is written as a comment, with its default as the value. See
  [Defaults](#defaults).
- A setting that is on or off can be written as `true` or `false`, `yes` or
  `no`, `on` or `off`, `1` or `0`.
- A destination or custom notification that Pushraker can't read (for
  example, one with a misspelled type) isn't used. It stays in the file,
  marked with a comment.
- If something in a settings file can't be read at all, the next save keeps
  a copy of the file as it was, in the same folder. The copy's name ends in
  `.unread`.
- Pushraker keeps a copy of the last settings that worked in the same
  folder. The copy's name ends in `.last`. If a settings file is damaged,
  for example by a power cut, Pushraker uses the copy, sends a **Pushraker
  errors** notification, and says so on the settings page. Press **Save &
  Apply** to repair the file.
- The last line of each settings file is `# end`. Keep that line when you
  edit a file by hand: without it, Pushraker takes the file as damaged.

When Pushraker runs standalone, the files are in Pushraker's data
folder (written `<data>` below):

- Each printer's settings are in
  `<data>/printers/<id>/config/pushraker.conf`.
- The destinations, which all printers share, are in
  `<data>/destinations.conf`, and their tokens and passwords in
  `<data>/destinations.secrets`.
- The `countdown` setting, which applies to every printer, is in
  `<data>/pushraker.conf`. See
  [Settings set by hand](#settings-set-by-hand).

## Defaults

A setting you have never changed stays at its default. If a later version of
Pushraker has another default for that setting, your install follows it. A
setting you have changed keeps the value you chose.

The file shows which is which:

```ini
# driver_temp: 105
bed_cool_temp: 45
```

Here `driver_temp` is at its default, 105, and `bed_cool_temp` was changed to
45. To change a setting that is at its default, delete the `#` and the space
after it, and write another value. To put a setting back to its
default, delete its line. The next save writes the line again as a comment.

A setting whose value is the same as its default counts as one that was never
changed. The next save turns its line into a comment.

Some lines hold more than one setting:

- At the end of a notification's line, `unchanged=` lists the parts of the
  line that are at their defaults. For example, in
  `started: on, high, no_email, to=push, unchanged=on` the priority was
  changed to `high`, and `on` is the default. You don't need to edit
  `unchanged=` when you change a line by hand: a part you change no longer
  matches it, and counts as changed. `on` or `off` there means that you
  never changed which destinations the notification goes to.
  Notifications that are off by default still go to a webhook and to MQTT,
  so such a line can start with `on` and have `unchanged=off`. With a list
  of destinations, `email` or `no_email` there says whether email accounts
  get the notification by default.
- In `buttons`, a button whose `kind` is `auto` opens its default.

A few settings have no default to follow, because they describe your own
install: whether notifications are enabled, the printer's name, the time
zone, and the addresses. They are always written.

Older versions of Pushraker (up to 0.5.0b2) wrote every setting into the
file. In such a file, a value that was the default at the time counts as
never changed. The line `format: 3` says that a file was written the new way.
Leave that line as it is.

The file can also have the line `web_ui_default: unknown`. Pushraker writes it
while it doesn't know the printer's own Web UI address, for example because the
printer hasn't been reached yet. It means that the port and path in
`printer_url` may be your own choice. Pushraker removes the line by itself.

## An example

The comments after `#` explain each setting. The names of the printer,
the addresses and the destinations are examples.

A comment starts with a space and `#`. After a camera's name, a comment needs
two spaces before the `#`. A title, a text or a condition can't have a
comment after it: a `#` in it is part of the text.

```ini
[pushraker]
format: 3
enabled: true
remote_host: 100.64.0.10      # Remote access IP or hostname: the Web UI and Live Camera buttons open http://<it><the button's own port and path>
printer_url: http://100.64.0.10:8123/   # made from remote_host and the Web UI button (kept for templates and webhooks)
camera: case                 # a camera name from the page; none: no camera; empty: the printer's own, if it has one
name: U1
# picture_light: false         # the printer's light at 100% while a picture is taken, then back as it was: true | false
# picture_turn: auto           # a camera flipped or rotated in Fluidd, Mainsail or OctoPrint: its pictures too: auto (yes, where the picture and the video come from one address) | yes | no
# macros_update: true          # Pushraker's macros on this printer brought up to date when Pushraker starts: true | false
# layers_complete: 2
# driver_temp: 105             # °C, X or Y stepper driver
# bed_cool_temp: 40            # °C, the bed after a print (Bed cooled)
# dryer_humidity: 40           # %, a dryer chamber that isn't drying (Dryer humidity high)
# mmu_humidity: 40             # %, an AMS or ACE that isn't drying (AMS or ACE humidity high)
# disk_limit: 5%               # Disk almost full: less than this is free on the printer's disk, in MB (800) or as a percentage (5%). Empty: about 2 %
# upcoming_pause_layers: 3     # layers before each pause in the file (Upcoming pause)
# maintenance_repeat_days: 0   # Maintenance due sent again every so many days while a job is due; 0: never
# maintenance_repeat_times: 0  # ...so many times; 0: until it is done
# update_times: 09:00          # Software updates: when to check (HH:MM, comma-separated)
# update_days: daily           # daily, weekdays, weekends, or days: mon, wed, fri
# update_notify: changes       # changes: only when something new turns up; always
# update_ignore:               # update manager entries left out, e.g. system, mainsail
# mute_codes:                  # error codes that send no notification of their own, e.g. 0002-0532-0000-0002, 0003-0523-0000-0001 (Mute error codes)
# cost_currency:               # Print cost: written with the cost, e.g. € or USD; empty: the one chosen in Spoolman, if any
# cost_per_kg:                 # prices per kilogram where Spoolman has none; used before the price in the file, e.g. PLA=20, PETG=24.5, other=30
# cost_watts:                  # the printer's average power while printing, in watts; empty: electricity isn't counted
# cost_kwh:                    # the price of a kilowatt-hour of electricity
# When printing by object: each | once
# first_layer_objects: each
# complete_objects: each
# progress_marks: 25,50,75     # the Progress row's ticked marks (its three slots, named 25, 50, 75)
# progress_values: 25,50,75    # each slot's percentage, 1 to 99
# progress_over: 30            # Progress only for prints longer than this many minutes, 0 to 9999; 0: for every print
# time_left:                   # time-left method; empty for the printer's default
# console: all                 # Klipper console lines about sends: all | failures | none
# mainsail_link: hidden        # "Push notifications" in Mainsail's sidebar: shown | hidden
# countdown: 3                 # seconds before a confirmation's red button works (Reset, Remove, Restore...); 0: none. Only here
# <notification>: on|off, <priority>, email|no_email, to=<destination ids, joined by +>
# unchanged=<what in the line is at its default>
started: on, high, no_email, to=push, unchanged=on
paused: on, default, no_email, to=push, unchanged=on+default
error: on, max, email, to=push+d2, unchanged=on+max
...
# Each destination's channel for this printer: the ntfy topic, the email
# recipients, another Telegram chat or Discord user
dest_channels: {"push": "u1-printer", "d2": "me@gmail.com"}
# The same for the system notifications (Pushraker's own). A destination
# that isn't here uses the printer's channel
system_channels: {"push": "pushraker-system"}
# The buttons on each notification (Buttons/links)
# "urls": each button's address (the Web UI's and Live Camera's port and path, Spoolman's whole address); "custom": your own buttons, chosen in a place by their id
buttons: {"slots": [{"kind": "auto"}, {"kind": "auto"}, {"kind": "custom", "id": "c1"}], "fault": {"kind": "auto"}, "urls": {"ui": ":8123/"}, "custom": [{"id": "c1", "name": "Bed camera", "url": "http://100.64.0.10:8081/"}]}
# Maintenance reminders (General): each job, how often in hours of printing (every), and the hours on its count when it
# was added (used: more than 0 from a backup). A new id starts a new count
reminders: [{"id": "5f0c1a2b", "name": "Grease the rails", "every": 300, "used": 0}]
# Templates and images, where they differ from the defaults (\n for a line break):
# <notification>_title, _contents, _image (none|render|camera|graphic),
# _camera (a camera name from the page), _remaining (true|false: filament
# left on the graphic), _card (true|false: the status card on Discord and
# email), _topic (ntfy, Telegram), _limit (at most one every N minutes),
# _buttons (what its three buttons open, where not as in buttons above)
started_contents: {{ job.file }}\nToolheads: {{ job.extruders.names|toolhead }}
paused_image: none
error_card: false
complete_camera: case
complete_limit: 5
...

# Each destination: its type, name, on or off, and its own settings (its
# token or password is in pushraker.secrets, as <id>.secret,
# <id>.email_password or <id>.webhook_url)
[pushraker destination push]
type: ntfy                   # discord_dm, discord, email, homeassistant, ntfy, telegram, webhook, bark, gotify, matrix, mqtt, pushover, signal, slack, sms
name: ntfy
enabled: true
server: https://ntfy.example.com
auth: token
format: 3

[pushraker destination d2]
type: email
name: Email
enabled: true
email_host: smtp.gmail.com
# email_port: 587
# email_security: starttls
# email_check_certificate: true   # false: "Don't check the server's certificate"
email_username: me@gmail.com
email_from: me@gmail.com
format: 3

# Do not disturb: a line for each set of times, <name>: <days> <from>-<to>
# <what> to=<destinations> on=<printers>. The names can be anything. Days:
# mon, tue, wed, thu, fri, sat, sun, with commas. What: lower (the priority
# by 1; lower,by2 by 2, up to lower,by4), faults (only faults and errors),
# off (nothing is sent), dark (Dark mode: the light isn't turned on for
# pictures). lower, faults and dark can go together, with commas.
# to: destinations' ids (above), joined by +. on: printers' ids, joined by
# + (the printer itself is printer; standalone, the name in the printer's
# address on the settings page), and @pushraker for Pushraker's own
# notifications. *: all, also ones added later. -: none
[pushraker do_not_disturb]
1: mon,tue,wed,thu,fri 22:00-07:00 lower,faults to=* on=*
2: sat 00:00-24:00 off to=d2 on=printer
3: now 8h faults to=* on=* name=Evening off
4: now stay off to=* on=* name=Guests
```

In a Do not disturb line, `now 8h` in place of the days and times is one
that you turn on yourself, for 8 hours; `now stay` lasts until you turn it
off. While it is on, `until=` says when it ends, in seconds since 1970, or
`until=on` when it has no end. `paused` after `on=` is a schedule that is
turned off. `id=` is the settings page's own. The name comes last; a `#` in
it is written `%23`, and a `%` as `%25`.

The types `bark`, `homeassistant`, `matrix`, `mqtt`, `signal`, `slack` and
`sms` share four settings. Each type uses the ones that its tab shows:

| Setting | What it is |
|---|---|
| `service_server` | The server's address. SMS: the API address |
| `service_user` | Signal and SMS: the sender. MQTT: the user name |
| `service_channel` | The channel, room, recipients, notify action or topic of a printer that has none of its own in `dest_channels` |
| `service_mention` | Who is mentioned at high and max priority |

The type `sms` has nine more, which say how the SMS provider wants a message:

| Setting | What it is |
|---|---|
| `service_key_name` | The provider's name for the API key's field, or `Authorization` |
| `service_sender_name` | The provider's name for the sender's field |
| `service_to_name` | The provider's name for the recipient's field |
| `service_text_name` | The provider's name for the message's field |
| `service_format` | `json` or `form` |
| `service_parts` | The longest message, in SMSs: `1` to `5` |
| `service_extra` | Other fields the provider requires: `name=value; name2=value2` |
| `service_balance` | The address that **Check balance** asks |
| `service_check_certificate` | `false`: **Don't check the server's certificate** |

## Notifications

Each stock notification has one line in the `[pushraker]` section:

```
<notification>: on|off, <priority>, email|no_email, to=<destination ids, joined by +>, unchanged=<parts at their defaults, joined by +>
```

- A notification set to `off` isn't sent, whatever its list of
  destinations says.
- A notification set to `on` with an empty `to=` goes to every push service,
  every email account if the line has `email`, and every webhook.
- `unchanged=` is explained under [Defaults](#defaults). Pushraker writes it.
- The notifications' names are listed in
  [Notification files](notification-files.md#a-stock-notifications-settings).
- A notification that the settings page doesn't show for your printer
  can still be turned on in the file.

A notification's template, picture and other settings are written to
the file only where they differ from Pushraker's defaults. Each is the
notification's name followed by one of these endings:

| Ending | Setting |
|---|---|
| `_title`, `_contents` | The notification's title and text, as [templates](templates.md). `\n` starts a new line |
| `_title_language`, `_contents_language` | The code of the language Pushraker was set to when you changed the title or the text, for example `pl`. Pushraker writes it, and leaves it out for English. It isn't the language of your text, and changing it doesn't translate anything |
| `_image` | The picture: `none`, `render` (the model preview), `camera` or `graphic` (the spool picture) |
| `_camera` | The camera to use, by its name on the settings page |
| `_remaining` | `true` or `false`: whether the spool picture shows how much filament is left |
| `_card` | `true` or `false`: whether Discord and email show the [status card](destinations.md#status-card) |
| `_topic` | Another ntfy topic, or a Telegram topic, for this notification |
| `_limit` | **At most one every**, in minutes: 1, 2, 3, 5, 10, 20, 30 or 60. 0 means no limit |
| `_remind` | **Repeat until dealt with**, for `paused`, `error` and `shutdown`: every 5, 10, 15, 30 or 60 minutes. 0 means the notification isn't repeated |
| `_buttons` | What the notification's three [buttons](templates.md#buttons) open, separated by commas: `ui`, `camera`, `error`, `spoolman`, `mmu`, `mute`, `stop`, `none`, or `custom:` and the `id` of one of your own buttons. Empty means the button from the Buttons/links tab. For example, `,,mmu` changes only the third button |
| `_conditions` | What you set in [Set preview conditions](templates.md#set-preview-conditions): the values and what each is set to, as JSON. Only the preview and **Test** use it |

## Custom notifications

Each [custom notification](custom-notifications.md) is a
section of its own, named `[pushraker custom <name>]`:

```ini
[pushraker custom bed_cool]
notification: on, default, no_email, unchanged=on+default+no_email
when: printer.heater_bed.temperature < 40
# evaluate: poll
# title: 🔔 {{ machine.name }} {{ event.name }}
contents: Bed {{ printer.heater_bed.temperature|round|int }}°C
# image: camera
# repeat: change
```

- `evaluate` says when the condition in `when` is checked: `poll`
  (every 5 seconds), `layer`, `tool`, `object`, `excluded`, `progress`
  or `console`.
- `conditions`, when it is there, is what you set in
  [Set preview conditions](templates.md#set-preview-conditions), as JSON.
  Only the preview and **Test** use it.
- `repeat` says how often the notification may be sent: `change`,
  `job`, `job_pause`, or a number of minutes.

[A custom notification's settings](notification-files.md#a-custom-notifications-settings)
explains each value.

## Other notification services

Pushraker sends to the services on the
[Destinations](destinations.md) page. For a service that isn't there, send
the notifications to a program of your own with a
[webhook](destinations.md#webhook) and let that program pass them on. When
Pushraker is installed on a printer, Moonraker's own
[`[notifier]` ↗](https://moonraker.readthedocs.io/en/latest/configuration/#notifier)
section can also send notifications to other services. It is separate from
Pushraker.

<a id="going-back-to-an-older-version"></a>

Going back to an older version has moved to
[Updates](updates.md#going-back-to-an-older-version).
