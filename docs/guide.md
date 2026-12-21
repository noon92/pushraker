[Pushraker](../README.md) › Guide

# Beginner's guide

## Setup

Nothing is sent until you set up Pushraker.

1. Open the settings page. Its address depends on how you
   [installed](installation.md) Pushraker.
2. Under **Destinations**, click **+ Add destination** and choose where
   notifications go: [Destinations](destinations.md). **Send Test** on
   the destination's tab checks the destination.
3. On the printer's **General** tab, tick **Enable notifications**.
4. On **Stock notifications**, choose the ones you want: tick where each
   one goes (**Destinations ▾**), with a priority and picture.
   [What each one is](notifications.md).
5. Click **Save & Apply**. Changes take effect at once, mid-print too.

The tabs:

- **Pushraker:** General (backup, notification history, Pushraker's own
  notifications, reset), Printers (standalone
  only), Plugins, [Tailscale](tailscale.md) (standalone only), About.
- **Destinations:** one tab each.
- **Your printer:** General, [Buttons/links](buttons-links.md), Stock
  notifications, Custom notifications,
  [Notification history](#notification-history).

**Further down:** [Camera](#camera) · [Time left and ETA](#time-left-and-eta) ·
[Mainsail sidebar link](#mainsail-sidebar-link) ·
[Plugins](#plugins) · [Print-end macros](#print-end-macros) ·
[Standalone](#standalone-off-the-printer) ·
[On the printer screen](#on-the-printer-screen-helixscreen) ·
[Notification history](#notification-history) ·
[Backup](#backup) · [Reset](#reset) · [Updates](#updates) ·
[Diagnostics](#diagnostics) ·
[Troubleshooting](#troubleshooting)

## Other pages

| | |
|---|---|
| [Installation](installation.md) | Each printer, and [standalone](install-standalone.md) |
| [Notifications](notifications.md) | Every notification, and when it's sent |
| [Destinations](destinations.md) | ntfy, Gotify, Pushover, Telegram, Discord, email, webhooks |
| [Notification buttons/links](buttons-links.md) | The buttons on each notification |
| [Templates](templates.md) | Editing notifications, and writing your own |
| [Pushraker's values](pushraker-values.md) | What a template can use |
| [Incoming](incoming.md) | Notifications from G-code, macros and other programs |
| [Features by printer](printers.md) | What works on which printer |
| [Configuration file](configuration-file.md) | `pushraker.conf` |

## Camera

**Default camera** lists what can give a picture:

- Moonraker's webcams.
- The printer's own camera (Creality Hi).
- A camera server found on the printer.

A webcam that only shows a web page isn't offered.

## Time left and ETA

**Print time remaining estimation method**, on the General tab. The
printer picks the default.

| Method | How | |
|---|---|---|
| Blend | The slicer's estimate at first, then more and more the print's own pace | The most accurate in testing |
| Slicer | The slicer's estimate minus the time printed | Early by the length of the start routine |
| Slicer from first layer | The same, counted from layer 1 | |
| File | By progress through the file | Wild early, good late |
| Filament | By filament used | |
| M73 | The slicer's own time-left markers | PrusaSlicer, OrcaSlicer and forks |
| Snapmaker (U1) | What the touchscreen shows | Drifts on slow prints |

- The ETA uses the **Time zone** setting.
- Templates can use any method: `job.time.remaining.blend`.

## Mainsail sidebar link

**Mainsail sidebar link** (General tab) set to **Shown** adds **Push
notifications** to Mainsail's sidebar.

- Set **Address** under Pushraker › General first (standalone only).
- Fluidd has no custom sidebar links.

## Plugins

Plugins add extra hardware: MMUs (multiACE, AFC, Happy Hare), dryers,
HelixScreen. See [Plugins](plugins.md).

Your printer's own support (its *harness*) comes with the printer and
isn't listed.

## Print-end macros

For a picture of completed or cancelled prints, taken before the print
head parks over the part. **Add macros** changes two things on the
printer:

- a file, `pushraker.cfg`, in its config folder;
- one line, `[include pushraker.cf[g]]`, in `printer.cfg`. Written this
  way, Klipper still starts if the file is ever missing.

Pushraker then restarts Klipper so they take effect, unless the printer
is printing. Then:

- Call `_PRINT_END_NTFY` at the start of your `PRINT_END` macro and
  `_CANCEL_PRINT_NTFY` at the start of `CANCEL_PRINT`. Pushraker never
  edits your macros.

**Remove macros** takes both out again. On the Snapmaker U1's extended
firmware they're built in.

If the printer already has older or newer macros, the General tab says
so and offers **Replace macros**.

### Removing by hand

Removing a printer from Pushraker (standalone) takes off what Pushraker
added to it. When the printer can't be reached, they stay. To remove them
yourself, in Mainsail or Fluidd's config files:

- **Macros:** first take the `_PRINT_END_NTFY` and `_CANCEL_PRINT_NTFY`
  lines out of your own macros. Then delete `pushraker.cfg`, and the line
  `[include pushraker.cf[g]]` (or `[include pushraker.cfg]`) from
  `printer.cfg`. Then restart Klipper.
- **Mainsail sidebar link:** in `.theme/navi.json`, delete the entry
  titled "Push notifications".
- **HelixScreen plugin:** delete the folder `helixscreen/plugins/pushraker`.

## Standalone (off the printer)

Pushraker on another computer, watching one printer or several. Nothing
is installed on the printers.
[Installing standalone](install-standalone.md).

**Adding printers** (Pushraker › Printers, standalone only)

1. **Scan**, and pick one under **Found printers…**. Or choose **Manually
   enter IP address**.
2. **Add printer**. Add as many as you like.
3. **Save & Apply**. For each new printer you're asked whether to add its
   [macros](#print-end-macros).

Each printer gets its own tabs. Destinations are shared.

**Pushraker › General** (Address, Port and Password: standalone only)

- **Address:** the address you open Pushraker with. Mainsail's sidebar
  link uses it.
- **Port:** 4665. In Docker, set by the `docker run` command (see
  [Docker](install-standalone.md#with-docker)).
- **Password:** to open Pushraker's web UI. Off by default. Logging out
  signs out every browser. After 5 wrong passwords in a row from one address, each login from it
  waits a little longer (up to 5 seconds) until the right password is
  entered from it.

## On the printer screen (HelixScreen)

See [Plugins › HelixScreen](plugins.md#helixscreen).

## Notification history

**Pushraker › History**: every notification sent, the system
notifications and every printer's together, newest first, 9 to a page (6
on a phone), Send Test included. Each says whose it is. **Filter** shows
All, System notifications, or one printer. **Pushraker › General** sets
how many each printer keeps and how many MB at most, whichever is less;
the oldest go first.

- Click one: the notification as each destination got it, and **Sent
  to**: each destination's result, attempts and time, and every attempt.
- From G-code or an incoming webhook: it says so at the top ("Notification
  sent by G-code command", or by incoming external webhook and the
  webhook's name), with what Pushraker received.
- ⚠️ on a notification: a destination didn't get it.
- **Clear history** asks whose: All, System notifications, or the
  printers you tick. Deleted at once, after a 4-second countdown.
  **Refresh** reads it again.

**Pushraker › General › Notification history:**

- **Keep:** how many notifications per printer, or how many MB, whichever
  is less, with the space every printer's together takes beside it. 0
  turns history off. On a printer: up to 500 notifications (27 by
  default) and 200 MB (5 by default). Standalone: any number (50 and 5
  MB by default). Saved with **Save & Apply**. A smaller Keep than
  what's there says, in red, how many notifications it will delete.
- **A printer's General › Enable notification history:** off, that
  printer's notifications are deleted on **Save & Apply** and no more
  are kept (the red text beside the box says so). System notifications
  are kept whatever it says.
- **Clear history**: as on the History tab.
- Kept on the printer (standalone: on Pushraker's computer). Never sent
  anywhere. With history off, Pushraker's log still records when each
  notification was sent and to where, not what it said.

## Backup

**Pushraker › General › Backup ▾**. Choose what goes in:

- **Pushraker › General:** notification history size, debug logging,
  update checks, System notifications
- **Address and port** and **Tailscale** (standalone): where Pushraker is
  reached; the site number and the printers chosen for remote access
- **Destinations**
- **Plugins and harnesses:** which are installed, their versions, and the
  printers each plugin is on. An uploaded one's file isn't in the backup;
  the dialog names it
- Each printer's **General settings** (its incoming webhooks by name),
  **Buttons/links**, **Stock notifications** and **Custom notifications**,
  and where the printer is (its address and harness)

Without **Destinations**, nothing about them is in the file: not which
destinations a notification goes to, nor topics and recipients.

Not in a backup: the notification history itself, the macros on a
printer, and anything secret (below).

Then **Download**, **Send by push** or **Send by email**.

⚠️ Never in a backup: tokens, passwords and webhook URLs. A topic on the
public ntfy.sh server is in it.

**Restore / Import…** opens a backup and asks which printer each one goes
onto. The restore happens at once, after a 4-second countdown.

- Tokens and passwords stay as they are.
- A backup's destinations are matched to the ones here by kind and name,
  so a backup from another install lands on the right ones: each
  notification still goes where it went, and topics and recipients follow.
- A destination with no match here is added switched off, until its token
  or password is entered.
- A backup without destinations leaves each notification going where it
  goes here.
- A backup from another printer model gets a warning.
- A printer set to **Don't restore** is left alone. Standalone, **Create
  new printer** adds it again at the backup's address (under "Name 2"
  when the name is taken), then restores onto it. For a Bambu Lab
  printer the dialog asks for its access code, which isn't in a backup.
- Standalone, before any printer is added: **Pushraker › General ›
  Restore…** opens the same window, each printer set to **Create new
  printer**. Restore adds them at their addresses and restores the rest;
  the console shows each step.
- Incoming webhooks that aren't here are made again with new URLs: their
  keys aren't in a backup.
- **Plugins and harnesses** are installed again at their newest versions,
  except one the backup has held at a version (Install another version),
  which comes back held at it. Pushraker's from its catalogue, someone else's from its own address (at
  your own risk, as when it was added). An uploaded one has to be
  uploaded again. HelixScreen comes back as a plugin; put it on each
  printer's screen again from its Settings.
- **Tailscale:** the site number and printers are restored; **Advertise
  the routes** is asked, since it changes what this computer advertises.
  Where Pushraker can't reach this computer's Tailscale (Docker, say) it
  is greyed out: route advertising is unavailable there
  ([Tailscale](tailscale.md)).
- **Address and port** is ticked only when the backup's address is this
  install's.
- **Restore / Import…** also takes a single
  [notification file](notification-files.md).

## Reset

**Reset…** puts back what you tick to how Pushraker came. **Everything**
ticks every part. The reset happens at once, after a 4-second countdown.

- **Pushraker**: General (notification history size, debug logging, update
  checks, system notifications, the no-warranty notice, which is asked
  again; standalone: its address, port and password too), Tailscale, every destination, plugins and harnesses
  (every plugin uninstalled, harnesses back to Pushraker's releases),
  and **Notification history** (all of it, every printer's).
  Pushraker's own notifications come back on, to every destination,
  with the topics and recipients of the first printer added.
  Standalone: **Remove all printers**, with the macros Pushraker added
  to them.
- **Printers**: each printer's General (its incoming webhooks and
  remote access IP or hostname with it; each destination's topic or
  recipients for the printer stay, with the destinations), Buttons/links, Stock
  notifications, Custom notifications, and the macros Pushraker added.
  With more than one printer that's a grid: tick a cell, a printer's
  whole row, or a column for every printer.

Standalone, when General moves Pushraker back to port 4665: the box says
so in red first, and **Reset complete** gives the new address.
**Reset complete** lists what was done, and with ⚠️ what couldn't be
(a printer that isn't connected keeps its macros).

## Updates

**Pushraker › About › Updates**. **Check for updates automatically** (on
by default) checks once a day. A new version shows a banner at the top of
the page (closed, that version is skipped: the banner is back with the
next version, or when you press Check for updates) and sends
[Pushraker updates](notifications.md#pushraker). Or press **Check for
updates**.

| Installed with | Update |
|---|---|
| pip, or the one-command installer | **Update to …** on the page. Not while printing. |
| Bespok3d | In the Bespok3d app. |
| Docker | The commands shown on the page (the same as [installing](install-standalone.md#with-docker)). |
| The Snapmaker U1's extended firmware | Comes with the firmware (no check). |

Updating restarts Pushraker. On the printer, its web interface
reconnects in about a minute. Settings are kept.

## Diagnostics

**Pushraker › About › Download diagnostics**: one .zip with the logs,
configuration files, the last file printed, the printer's state and
Pushraker's settings. Standalone, it also holds Pushraker's own log.
On a printer with debug logging on, Pushraker's whole debug log is in it (other logs: their newest part).
It asks what to include: **All diagnostics**, or **Pushraker only** (its
settings summary, its own log lines and the notification history, nothing
else of the printer's; standalone: Pushraker's own log and what is
installed, nothing from a printer). Standalone with several printers, one
printer too.
**Cancel**, by the bar, stops it.

It runs in the background: you can close the page. When it's done, a
**Diagnostics ready** notification (Pushraker › General › System
notifications) sends its link, and Pushraker › About shows it, with
**Delete**, for 24 hours; then it's deleted. A new download replaces it.
On a printer the file is in Moonraker's logs folder; standalone, in its
data folder. It's built on disk a piece at a time, so it takes little
memory however big the logs are; on a printer it's refused while
printing, stopped if a print starts, and refused when the printer has
less than 100 MB of disk free.

**Debug logging** (Pushraker › About): records everything the printer
reports, for [adding support for your printer](adding-support.md), and
the memory in use every 30 seconds. It
turns on or off as soon as you tick or clear it, without Save & Apply.
Standalone, it's in Pushraker › About before you add any printer too, so
the first printer is recorded from the moment it's added.
The log grows from 10 MB at most to the **Maximum log size** beside it
(150 MB unless you change it; the free disk space is shown, and the log
never takes more than half of it). Turn debug logging off when you're done.

- Removed: passwords, keys and tokens; IP, MAC and e-mail addresses;
  phone and card numbers; notification and server addresses; Wi-Fi
  names, serial numbers and user names.
- ⚠️ May still contain identifying information.
- Pushraker never sends the .zip anywhere: the notification carries its link, not the file.

## Troubleshooting

- **Nothing arrives:** use **Send Test** on the destination's tab. Then look in
  `printer_data/logs/moonraker.log` for lines starting `[pushraker]`
  (standalone: `pushraker.log` in its data folder).
- **What was sent:** Fluidd's and Mainsail's console shows each
  notification, and each failure with why. **Reports to Klipper console**
  turns that down.
- **No pictures:** the notification's last line says why. On your own
  ntfy server, [turn on attachments](destinations.md#ntfy-server).
- **iPhone, own ntfy server, no alert:** see
  [step 7](destinations.md#ntfy-server).
- **No emails:** check spam. `535`: wrong username or password (Gmail
  needs an app password, Brevo an SMTP key). `525` on Brevo: see
  [Email](destinations.md#email).
- **Telegram: "press Start":** send your bot any message and try again.
- **Discord: "the bot can't message you":** see
  [Discord](destinations.md#discord).
- **No layer notifications:** turn on layer information in the slicer.
- **"Pushraker paused itself"** (installed on a printer): Pushraker
  protects your printer. If Moonraker goes down within 5 minutes of
  starting, 3 times in a row (a power cut counts), Pushraker stops
  loading so the printer starts as if Pushraker weren't there. Pushraker's
  page says so, with **Turn Pushraker back on**. Then
  [download diagnostics](#diagnostics) and
  [tell us](https://github.com/noon92/pushraker/issues).

Questions: the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord
([join first ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)).
