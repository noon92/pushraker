[pushraker](../README.md) › Guide

# Beginner's guide

## Setup

Nothing is sent until you set it up.

1. Open the settings page. Its address depends on how you
   [installed](installation.md) it.
2. Under **Destinations**, click **+ Add destination** and choose where
   notifications go: [Destinations](destinations.md). **Send Test** on
   its tab checks it.
3. On the printer's **General** tab, tick **Enable notifications**.
4. On **Stock notifications**, choose the ones you want: **Push** and/or
   **Email**, with a priority and picture.
   [What each one is](notifications.md).
5. Click **Save & Apply**. Changes take effect at once, mid-print too.

The tabs:

- **Pushraker:** General (backup and reset), Printers (standalone
  only), Plugins, About.
- **Destinations:** one tab each.
- **Your printer:** General, Stock notifications, Custom notifications.

**Further down:** [UI link](#ui-link) ·
[Camera](#camera) · [Time left and ETA](#time-left-and-eta) ·
[Plugins](#plugins) · [Print-end macros](#print-end-macros) ·
[Standalone](#standalone-off-the-printer) ·
[Backup](#backup) · [Reset](#reset) · [Updates](#updates) ·
[Diagnostics](#diagnostics) ·
[Troubleshooting](#troubleshooting)

## Other pages

| | |
|---|---|
| [Installation](installation.md) | Each printer, and [standalone](install-standalone.md) |
| [Notifications](notifications.md) | Every notification, and when it's sent |
| [Destinations](destinations.md) | ntfy, Gotify, Pushover, Telegram, Discord, email, webhooks |
| [Templates](templates.md) | Editing notifications, and writing your own |
| [pushraker's values](pushraker-values.md) | What a template can use |
| [Incoming](incoming.md) | Notifications from G-code, macros and other programs |
| [Features by printer](printers.md) | What works on which printer |
| [Configuration file](configuration-file.md) | `pushraker.conf` |

## UI link

The address the **Web UI** and **Live Camera** buttons open. **Fill in**
offers the printer's web page and each of its network addresses.

- **At home only:** the printer's LAN address (e.g. `192.168.1.50`).
- **Away from home too:** an address your phone reaches from anywhere,
  such as the printer's [Tailscale ↗](https://tailscale.com/) address.
- **Empty:** no buttons.

Telegram ignores addresses without a dot (`http://u1`).

## Notification buttons

The **Buttons/links** tab: up to three buttons on each notification, and a
**Fault** button. The sample notification shows what you pick.

| Choice | Opens |
| --- | --- |
| UI link | The [UI link](#ui-link) (on Bambu printers, Bambu Handy) |
| Live camera | The printer's live view |
| Error page | The maker's page for the fault's code, or its list of codes. Only for printers that have one (Snapmaker U1, Bambu Lab) |
| Custom URL | Any address, with a name of your choosing |

The **Fault** button is **added** on errors, warnings and shutdowns, or
**replaces** the last button.

What each service shows:

| Service | Buttons |
| --- | --- |
| ntfy | Up to three, as buttons. With the Fault button added to three, it replaces the third |
| Pushover | The first only |
| Email | All, as buttons |
| Telegram, Discord, Gotify | All, as links in the text |
| Webhook | All, as fields |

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
- one line, `[include pushraker.cfg]`, in `printer.cfg`.

Then:

- Restart Klipper.
- Call `_PRINT_END_NTFY` at the start of your `PRINT_END` macro and
  `_CANCEL_PRINT_NTFY` at the start of `CANCEL_PRINT`. pushraker never
  edits your macros.

**Remove macros** takes both out again. On the Snapmaker U1's extended
firmware they're built in.

If the printer already has older or newer macros, the General tab says
so and offers **Replace macros**.

### Removing by hand

Removing a printer from pushraker (standalone) takes off what pushraker
added to it. When the printer can't be reached, they stay. To remove them
yourself, in Mainsail or Fluidd's config files:

- **Macros:** delete `pushraker.cfg`, and the line `[include pushraker.cfg]`
  from `printer.cfg`. Then restart Klipper.
- **Mainsail sidebar link:** in `.theme/navi.json`, delete the entry
  titled "Push notifications".
- **HelixScreen plugin:** delete the folder `helixscreen/plugins/pushraker`.

## Standalone (off the printer)

pushraker on another computer, watching one printer or several. Nothing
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

- **Address:** the address you open pushraker with. Mainsail's sidebar
  link uses it.
- **Port:** 4665. In Docker, set it with `docker run` (`-p 8080:4665`).
- **Password:** to open pushraker's web UI. Off by default.

## On the printer screen (HelixScreen)

See [Plugins › HelixScreen](plugins.md#helixscreen).

## Backup

**Pushraker › General › Backup ▾**. Choose the printers and what goes in:

- General settings
- Stock notifications
- Custom notifications
- Destinations

Then **Download**, **Send by push** or **Send by email**.

⚠️ Never in a backup: tokens, passwords and webhook URLs. A topic on the
public ntfy.sh server is in it.

**Restore / Import…** opens a backup and asks which printer each one goes
onto. It happens at once, after a 5-second countdown.

- Tokens and passwords stay as they are.
- A backup from another printer model gets a warning.
- It also takes a single
  [notification file](notification-files.md).

## Reset

**Reset…** puts back what you tick to how pushraker came: parts of each
printer's settings, every destination, every plugin (uninstalled), and
the macros pushraker added to a printer. **Everything** ticks it all. At
once, after a 5-second countdown.

## Updates

**Pushraker › About › Updates**. pushraker never checks by itself:
press **Check for updates**.

| Installed with | Update |
|---|---|
| pip, or the one-command installer | **Update to …** on the page. Not while printing. |
| Bespok3d | In the Bespok3d app. |
| Docker | The commands shown on the page. |
| The Snapmaker U1's extended firmware | Comes with the firmware (no check). |

Updating restarts pushraker. On the printer, its web interface
reconnects in about a minute. Settings are kept.

## Diagnostics

**Pushraker › About › Download diagnostics**: one .zip with the logs,
configuration files, the last file printed, the printer's state and
pushraker's settings.

- Removed: passwords, tokens, keys, IP and MAC addresses, Wi-Fi names.
- ⚠️ May still contain identifying information.
- pushraker never sends it anywhere.

## Troubleshooting

- **Nothing arrives:** use **Send Test** on the destination's tab. Then look in
  `printer_data/logs/moonraker.log` for lines starting `[pushraker]`.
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

Questions: the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord
([join first ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)).
