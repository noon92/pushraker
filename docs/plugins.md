[Pushraker](../README.md) › [Guide](guide.md) › Plugins

# Plugins and harnesses

Pushraker sends notifications about your printers. Two kinds of add-on
let it connect to printers and other hardware:

- A **harness** defines the interface between Pushraker and a specific
  printer model: what the printer is called, how many toolheads it has,
  where its camera is, and what its errors mean.
- A **plugin** extends what Pushraker can work with: hardware connected
  to a printer, such as a multi-material unit or a filament dryer, or
  software, such as a touchscreen app.

This page explains the **Plugins and harnesses** section of Pushraker's
settings (**Pushraker › Plugins and harnesses**), then describes each
plugin.

[Installing a plugin](#installing-a-plugin) ·
[Turning a plugin off](#turning-a-plugin-off) ·
[Updating](#updating-plugins-and-harnesses) ·
[Going back to an earlier version](#going-back-to-an-earlier-version) ·
[Third-party plugins and harnesses](#third-party-plugins-and-harnesses) ·
[Harnesses](#harnesses) · [The plugins](#the-plugins)

## Installing a plugin

Every plugin is listed in the Plugins and harnesses section, each with an
**Install** button.

1. Find the plugin for your hardware. Under its Install button,
   **Detected** means Pushraker found that hardware on one of your
   printers. **Not detected** means it didn't; you can still install the
   plugin.
2. Press **Install**, then **Save & Apply** at the bottom of the page.
   Pushraker will download the plugin.
3. If Pushraker runs standalone (on its own computer, watching one or
   more printers), choose which printers the plugin is for. After the
   plugin is installed, its **Settings** button
   pulses to show where to go: press **Settings**, press **Add** next to
   each printer, then **Save & Apply**. A printer where the
   plugin's hardware wasn't detected can't be chosen. FFmpeg, Obico,
   Home Assistant and CodeMirror have no printers to add: one install serves every
   printer.

Pushraker never installs a plugin without your consent. When a printer has
hardware that a plugin supports and the plugin isn't installed, a banner
at the top of the settings page says so, with a link to install it.

Plugins and harnesses can't be installed, updated or removed during a
print. When Pushraker runs standalone, that means while any of your
printers is printing.

To uninstall a plugin, press **Settings** next to it, then **Uninstall**,
then **Save & Apply**. Its settings, tokens and links are removed with it.

Some plugins have notifications of their own, such as Obico. If you changed
any of them (the texts, the priority or the destinations), they are kept, and
they are back as you left them when you install the plugin again. To
delete them too, tick the box for it in the window that opens when you press
**Save & Apply**.

### Turning a plugin off

To stop a plugin without uninstalling it, press **Settings** next to it,
turn off **Enable plugin** at the top, press **Done**, then **Save &
Apply**. The plugin then does nothing, on any printer: its notifications
aren't sent, and its [values](values.md) are empty in your templates.
Nothing is lost: turn it on again and everything is as it was. In the list,
the plugin says **Disabled**.

A plugin can't be turned on or off during a print. HelixScreen has no such
switch, because that plugin only puts Pushraker on a printer's screen.

### A plugin with its own web page

Some plugins have a web page of their own on the printer (BMCU-Klipper
and multiACE do). A notification button can open that page: choose
**MMU** for the button (see
[Buttons and links](buttons-links.md)). Pushraker finds the page's
address by itself. The plugin's **Settings** shows the address for each
printer. To use another address, press **Change** next to it: the
printer's **Buttons/links** tab opens, where the address is set under
[Button/link URLs](buttons-links.md#buttonlink-urls).

<a id="updates"></a>

## Updating plugins and harnesses

A plugin or harness can be updated without updating Pushraker.

- Pushraker checks for updates once a day, when **Check for updates
  automatically** is on in **Pushraker › About**. It doesn't check
  during a print. You can also press **Check for updates** at the top of
  the Plugins and harnesses section.
- When an update is found, the plugin or harness shows **Update
  available** with the new version number. Press **Update**, then
  **Save & Apply**.
- If an update needs a newer version of Pushraker, the listing says
  which version instead of offering the update.
- The **Pushraker updates** notification tells you once about each new
  update.

For most plugins, updating changes nothing on the printer itself. The
exception is the HelixScreen plugin, which adds Pushraker's settings to
HelixScreen's touchscreen interface: updating it also updates it on
each printer it was installed on.

<a id="another-version"></a>

## Going back to an earlier version

If a new version of a plugin or harness has a problem, you can go back
to an earlier one. Press **Settings** next to it, choose **Install
another version**, choose a version from the list, then press **Save &
Apply**.

- Pushraker keeps that version, marked **Held**, until you choose **Back
  to the newest**. Updating Pushraker doesn't change a held version, and
  you get no update notifications for it.
- A version that needs a newer version of Pushraker can't be chosen.

<a id="third-party-plugins"></a>

## Third-party plugins and harnesses

Plugins and harnesses written by other people can be added too. Under
**Third-party plugins**, paste the plugin's GitHub address and press
**Add**, or press **Upload** and choose the plugin's .zip file. A
harness is added the same way.

⚠️ A plugin runs inside Pushraker and can read everything Pushraker can,
including your destinations' passwords and tokens. Only add plugins you
trust.

If a third-party plugin replaces one of Pushraker's own (a fixed version
someone shared, for example), you're asked first. It's then marked
**Custom**, and Pushraker doesn't update it. To bring Pushraker's own
version back, press **Revert to Pushraker's release** in the plugin's
**Settings**.

To write your own, see [Writing a plugin](writing-plugins.md).

## Harnesses

The **Harnesses** list shows each printer harness installed in
Pushraker, and the printers using it. Harnesses marked
**[experimental]** should work, but haven't been tested enough on a real
printer.

A harness is installed when you add a printer that needs it, and
uninstalled when you remove the last printer that uses it. In this list,
a harness can only be updated or set to another version.

**Other harnesses**, folded under the list, shows every other printer
harness available in Pushraker. **Stock Klipper** covers any printer
running Klipper with Moonraker that has no harness of its own.

Is your printer missing, or does it miss some notifications? See
[Adding support for your printer](adding-support.md).

## The plugins

### multiACE

The Anycubic ACE is Anycubic's multi-spool unit: it feeds filament from
several spools to a printer, so the printer can switch filaments without
you changing spools by hand.
[multiACE ↗](https://github.com/decay71/multiACE) lets up to four ACE
units feed a Snapmaker U1.

With this plugin, each ACE's slots appear in notifications, and a slot
that runs out is named. When multiACE pauses a print (for example, an
ACE disconnected), the notification says why and what to do.

### AFC

AFC ([Automated Filament Control ↗](https://github.com/AFCProject/AFC-Klipper-Add-On))
is Klipper software that runs multi-filament units such as the Box
Turtle, an open-source four-spool unit. AFC calls each spool's path a
lane.

With this plugin, notifications say when a lane is loaded or unloaded,
and when a backup lane takes over from an empty one. On the Snapmaker
U1, notifications about loading and unloading come from the printer's own
feeders, so a lane that AFC loads isn't reported. With
[Spoolman](notifications.md#spoolman), **Not enough filament** and
**Spool running low** check the spool assigned to each lane that the
print uses. When AFC fails (a
filament that didn't reach the toolhead, a lane that ran out with no
backup), you get an **Error** notification that says what happened and
what to do.

### Happy Hare

[Happy Hare ↗](https://github.com/moggieuk/Happy-Hare) is Klipper
software that runs multi-material units (MMUs): units that switch a
printer between several filaments automatically, such as the Qidi Box,
the ERCF and the Tradrack.

With this plugin, notifications show each slot's filament, say when a
filament change starts and finishes during a print, and say when
filament is loaded or unloaded outside a print. With
[Spoolman](notifications.md#spoolman), **Not enough filament** and
**Spool running low** check the spool assigned to each gate that the
print uses. For units with a
built-in dryer, you're told when drying is done and when humidity is
high. When Happy Hare pauses a print, the notification says why and what
to do.

### BMCU-Klipper

**[experimental]**: tested on one Snapmaker U1 so far.

The BMCU is an open-source four-spool feeder, built to work like Bambu
Lab's AMS lite. [BMCU-Klipper ↗](https://github.com/jarczakpawel/BMCU-Klipper)
lets a Klipper printer use one. (On a Bambu Lab printer, a BMCU works as
an AMS and needs no plugin.)

With this plugin, notifications show each BMCU channel's material and
colour, the tool it stands for, and whether it's loaded or empty. When
BMCU-Klipper reports an error (a channel's sensor failing, the BMCU
disconnecting), you get one **Error** notification that says what
happened and what to do.

### Flashforge VDS

The Flashforge VDS is a filament dryer with two drying chambers.
[ff-vds ↗](https://github.com/DIEHARDave/ff-vds) connects it to a
Klipper printer.

With this plugin, you're told when drying is done in either chamber,
when the dryer reports a fault or stops responding, and when humidity
is high.

### FFmpeg

Pushraker can attach a picture from a printer's camera to its
notifications. Most cameras hand over a single picture when asked. Some
only send a live video stream over RTSP (Real Time Streaming Protocol,
the standard way security cameras and many printer cameras send live
video). The cameras on Bambu Lab's X1, H2 and P2 printers work this way.
Pushraker can't take a picture from an RTSP stream by itself.

FFmpeg is a widely used free program for working with video. This
plugin gives Pushraker a small copy of FFmpeg, which takes one picture
from an RTSP stream whenever a notification needs one.

- Pushraker offers this plugin when one of your printers has a camera
  that only sends RTSP. You can also install it yourself: a camera that
  sends RTSP as well as single pictures is then listed twice, once with
  "(RTSP)" after its name.
- One install serves every printer.
- A camera that only sends RTSP gets a camera bridge: a page of
  Pushraker's own that plays the camera's video, because no browser can
  open RTSP. The **Live Camera** button of the printer's notifications
  opens that page. This applies to the Bambu Lab X1, H2, X2D and P2S
  (see the [camera bridge](printers/bambu-lab.md#camera-bridge)) and to
  a Klipper printer whose chosen camera only sends RTSP, with standalone
  Pushraker and with Pushraker on the printer itself.
- The camera bridge passes the camera's video on without decoding it, so
  it takes almost no processor time. FFmpeg runs only while someone is
  watching, and always at the lowest processor priority.
- Standalone, a browser that can't play the camera's video (for example
  H.265 on a device without a decoder for it) gets about one picture a
  second instead. On a printer there are no such pictures, because
  making them takes most of a processor core: the page says the browser
  can't play the video.
- **On a printer, the camera bridge shares the printer's processor with
  the print.** Measured on a Snapmaker U1 that wasn't printing, with one
  person watching 1080p video: about 2% more of the processor and about
  8 MB more memory. It has not been measured on other printers or
  during a print. If a printer with a weak processor prints worse while
  someone watches, set the **Live Camera** button to something else
  under [Button/link URLs](buttons-links.md#buttonlink-urls).
- On a printer, the camera bridge doesn't start while the printer is short
  of free memory. If memory runs short while someone is watching, the video
  stops.
- On a printer, the camera bridge's page is served through Moonraker
  (`/server/pushraker/live`, at the Web UI's address) and needs the same
  access to Moonraker as the Web UI does.
- Pushraker downloads the copy of FFmpeg made for the computer it runs
  on: Linux (including Docker and a Raspberry Pi), macOS or Windows.
- Pictures are taken one at a time, so two notifications at once never
  run FFmpeg twice side by side.
- On a computer with less than 2 GB of memory (most printers, a small
  Raspberry Pi), FFmpeg uses one processor core, which keeps its memory use low: about 23 MB
  while it takes a picture. On a bigger computer it uses every core,
  for faster pictures. Pushraker works this out by itself.
- On a printer, Pushraker skips a picture when the printer is short of
  free memory, and the notification says so.

**On a Bambu Lab printer, LAN Mode Liveview must be on.** Bambu Lab
printers only send their camera's stream to other programs on your
network when the printer's **LAN Mode Liveview** setting is on. With it
off, notifications from that printer come without a picture and say
why. To turn it on, open **Settings** on the printer's touchscreen and
switch on **LAN Mode Liveview** (on most models it's on the **LAN Only**
page). If pictures still don't arrive, restart the printer.

This copy of FFmpeg is cut down to what Pushraker needs: it only reads
RTSP streams and writes one JPEG picture. It's built from
[FFmpeg ↗](https://ffmpeg.org) (LGPL 3) and
[Mbed TLS ↗](https://www.trustedfirmware.org/projects/mbed-tls/)
(Apache 2.0); each release lists the exact sources it was built from.

### CodeMirror

[CodeMirror ↗](https://codemirror.net) is a free text editor for web
pages. With this plugin, the boxes in which you write a notification's
contents and conditions have line numbers, colours and autocomplete: as
you type, a list offers the values and words that fit.

The plugin is a stripped-down version of CodeMirror 6.36.8 (MIT licence),
made for Pushraker.
It has only what the notification editor needs, which keeps the download
at about 340 KB.

- You can install it like any other plugin, or while you are editing a
  notification: press **Install CodeMirror** above **Contents**, then
  **Install**. It is then installed at once, without **Save & Apply**, and
  what you have typed stays.
- One install serves every printer.
- Your notifications work the same with and without it. If you turn it off
  or uninstall it, you write them in plain text boxes.
- If you installed CodeMirror in an earlier version of Pushraker, updating
  Pushraker turns it into this plugin. There is nothing you need to do.

CodeMirror runs in your browser, not on the printer. It is under the MIT
licence.

### HelixScreen

[HelixScreen ↗](https://github.com/prestonbrown/helixscreen) is a
touchscreen app for Klipper printers. With this plugin (and HelixScreen
1.1.0 or newer), you can change Pushraker's main settings from the
printer's touchscreen: which notifications are sent, their priority, and
whether each one is sent by email. You can also send a test notification.

1. Install the plugin.
2. The plugin's **Settings** button pulses. Press **Settings**, then
   **Install** next to each printer you want it on, then **Save &
   Apply**.
3. On the printer's touchscreen, open **Settings › Plugins ›
   Pushraker**.

Once it's on a printer, updating the plugin updates it on that printer
too, and uninstalling the plugin removes it. To remove it from one
printer only, press **Settings** next to the plugin, then **Uninstall**
next to that printer.

First written by [DIEHARDave ↗](https://projects.die-hard.net).

### Home Assistant

**[experimental]**

[Home Assistant ↗](https://www.home-assistant.io) is a self-hosted home
automation program: it connects lamps, speakers, plugs and other devices,
and runs automations ("when this happens, do that").

With this plugin, each of your printers is a device in Home Assistant. This
also works for a printer that Home Assistant has no integration for. The
plugin is separate from the [Home Assistant
destination](destinations.md#home-assistant), which sends notifications to
Home Assistant's phone app. You can use either one, or both.

| In Home Assistant | What it is |
|---|---|
| Notification | Every notification that Pushraker sends, as an event that an automation can start from, with its title and text |
| Needs attention, Attention reason | On while the printer waits for you, and why: for example, "Filament ran out" |
| Status | `idle`, `printing`, `paused`, `complete`, `cancelled`, `error` or `offline` |
| Progress, ETA, Layer, Total layers, File | The print that is running |
| Next planned pause | When the print will stop at the next pause in its file |
| Not enough filament | On when a spool doesn't have enough for the rest of the print. Pushraker must know how much is on the spool, for example from Spoolman |
| Maintenance due | On when a maintenance reminder is due, with the names of the jobs |
| Picture | The camera picture of the last notification that had one |

Pushraker only sends to Home Assistant. Home Assistant can't start, pause or
stop a print through this plugin.

#### Connect Pushraker to Home Assistant

The plugin needs an MQTT broker. MQTT is a way for devices to pass messages
to each other, and the broker is the program that passes them on. If your
Home Assistant already has one, start at step 3. Home Assistant 2024.11 or
later is needed.

1. In Home Assistant, open **Settings > Apps > Install app**, choose
   **Mosquitto broker**, install it and start it. (Home Assistant Container
   has no apps: run a broker such as Mosquitto beside it.)
2. Open **Settings > Devices & services**. If **MQTT** isn't set up there,
   press **Add integration** and choose **MQTT**.
3. Under **Settings > People > Users**, add a user for Pushraker, for
   example `printers`. The Mosquitto broker app accepts the name and
   password of any Home Assistant user.
4. In Pushraker, install the plugin, then press **Settings** next to it.
5. **MQTT broker**: enter the broker's address. With the Mosquitto broker
   app, that is Home Assistant's address, for example `192.168.1.30`.
6. Enter the **User name** and **Password** from step 3, then press
   **Connect**. Next to the button it says **Connected**, or what is wrong.

Your printers are now in Home Assistant, under **Settings > Devices &
services > MQTT**.

#### An example automation

This automation turns a lamp red when a print pauses or fails. In Home
Assistant, open **Settings > Automations & scenes**, create an automation,
choose **Edit in YAML** in its menu, and paste this. Replace `martha` with
your printer's name and `light.desk` with your lamp.

```yaml
alias: Red lamp when a print needs me
triggers:
  - trigger: state
    entity_id: event.martha_notification
    not_from: unavailable
conditions:
  - condition: template
    value_template: >-
      {{ state_attr(trigger.entity_id, 'event_type') in ['paused', 'error'] }}
actions:
  - action: light.turn_on
    target:
      entity_id: light.desk
    data:
      color_name: red
```

- `event_type` says which notification it is. The names are those in
  [Notification files](notification-files.md#a-stock-notifications-settings), for example `complete` or
  `filament_short`. A custom notification is `custom`, and the attribute
  `notification` has its name.
- The other attributes are `title`, `message`, and, when there is one,
  `file`, `reason` and `code` (an error's code). For example,
  `{{ state_attr('event.martha_notification', 'title') }}` is the title.

#### Good to know

- Home Assistant gets the notifications that go to at least one of your
  [destinations](destinations.md). One that goes to none is off, for Home
  Assistant too. The other values, such as **Needs attention**, don't
  depend on your notifications.
- Do not disturb applies to destinations, not to Home Assistant. Mute this
  print applies to both.
- When the broker can't be reached, Pushraker keeps trying. Your other
  notifications aren't delayed. A notification that couldn't reach the
  broker within a minute isn't sent to Home Assistant later.
- An encrypted broker has an address that starts with `mqtts://`, or the port
  8883. If its certificate isn't one that your computer can confirm,
  Pushraker asks whether you trust it.
- Removing a printer from Pushraker, or uninstalling the plugin, also
  removes the printer from Home Assistant. If the broker can't be reached
  while you uninstall the plugin, the printers stay in Home Assistant:
  delete them there.
- Turning the plugin off keeps the printers in Home Assistant, as
  unavailable.
- The password isn't in a backup. After you restore a backup, enter it
  again.

### Obico

**[experimental]**

[Obico ↗](https://www.obico.io) is a program that watches a printer's
camera with AI and looks for prints that are failing, such as a print
that came loose and turned into a tangle of filament ("spaghetti"). When
it sees one, Obico raises an alert, and it can pause the print.

With this plugin, Pushraker reads what Obico sees and adds the following.
Its two notifications are on each printer's **Custom notifications** tab,
under **Created by plugins**.

- **Possible print failure**, sent when Obico raises an alert. It has
  Obico's own picture, with the failure marked, Obico's score (how much the
  print looks like a failure, from 0% to 100%), and an **Obico** button
  that opens the printer in Obico. Each new alert is a new notification.
- **Obico isn't watching this print**, sent once for a print that Obico
  doesn't watch, with the reason: AI failure detection is turned off for
  the printer, alerts are muted for this print, the account is out of AI
  Detection Hours, or the printer isn't connected to Obico. It is sent
  about a minute after the print starts, or about a minute after Obico
  stops watching. It is also sent when Obico hasn't answered for 5 minutes
  during a print: Pushraker then can't tell you if the print fails.
- The reason in **Print paused**, when it was Obico that paused the
  print, with Obico's picture. **Possible print failure** is then sent
  only when **Print paused** isn't sent to any destination, or when Obico
  took too long to answer and **Print paused** was sent without the
  reason.
- [Values](values.md#obico-obico) for your own notifications, such as
  `obico.score`, which says how much the print looks like a failure.

Pushraker only reads from Obico. It doesn't send pictures to Obico, and
it doesn't pause a print, cancel a print or answer an alert.

**The plugin only works with an Obico server that you run yourself**
("self-hosted"). It doesn't work with Obico's own cloud service,
app.obico.io: there, a program can only connect after Obico has
registered it, and Pushraker isn't registered.

#### Make an access token

An access token is a password that lets one program read from Obico. You
make it with a command on the computer that runs your Obico server.

1. On that computer, open a terminal, paste this command, and press
   Enter:

   ```
   docker exec $(docker ps -qf publish=3334) python manage.py shell -c "import secrets, datetime; from django.utils.timezone import now; from app.models import Printer; from oauth2_provider.models import AccessToken; print('TOKEN:', AccessToken.objects.create(user=Printer.objects.first().user, token=secrets.token_hex(24), scope='read', expires=now() + datetime.timedelta(days=3650)).token)"
   ```

2. The last line that appears is `TOKEN:` followed by a long row of
   letters and digits. Copy that row, without `TOKEN:`. You need it in
   the next section.

- The token can only read, and works for 10 years. It belongs to the
  Obico account that has your printers, so connect a printer to Obico
  before you run the command. If your server has several accounts, it is
  the account of the first printer that was added.
- 3334 is the port that Obico uses unless it was changed. If yours is
  another, change the number in the command.
- To remove a token, open `/admin/oauth2_provider/accesstoken/` on your
  Obico server, tick the token, and run the action **Revoke selected
  access tokens**.

#### Connect Pushraker to Obico

1. Install the plugin, then press **Settings** next to it.
2. **Obico server**: enter your server's address, for example
   `http://192.168.1.20:3334`. If Obico runs on the computer that
   Pushraker runs on, tick **Same computer as Pushraker** instead:
   Pushraker fills in that computer's address. (Standalone only.)
3. **Access token**: enter the token, then press **Connect**. Next to the
   button it says **Connected**, or what is wrong.
4. **Associate printers**: next to each of your printers, choose which
   printer it is in Obico. Leave **Not in Obico** for a printer that Obico
   doesn't watch.
5. Press **Done**, then **Save & Apply**.

One server and one token serve all your printers. In the list of plugins, a
green dot next to **Settings** means that Pushraker is connected to Obico.

#### Good to know

- Pushraker asks Obico every 5 seconds during a print, and once a minute
  otherwise.
- When Obico can't be reached, the plugin's line in **Plugins and
  harnesses** says why, and Pushraker keeps trying. When Obico hasn't
  answered for 5 minutes of a print, **Obico isn't watching this print**
  is sent.
- The access token isn't in a backup. After you restore a backup, enter
  the token again. It also has to be entered again when you change the
  server's address.
- Obico sends notifications of its own. To get only Pushraker's, turn
  Obico's off in Obico.
