[Pushraker](../README.md) › [Guide](guide.md) › Buttons on notifications

# Buttons on notifications

A notification can carry buttons that open something when you tap them:
the printer's web page, its live camera, or an address of your own. They are
set on each printer's **Buttons/links** tab.

- [Choose the buttons](#choosing-the-buttons)
  - [The button "Automatic"](#automatic)
  - [The Fault button](#the-fault-button), on errors, warnings and shutdowns
- [Add a button of your own](#custom-buttons)
- [Buttons on one notification](#buttons-on-one-notification), different from the others
- [The address each button opens](#buttonlink-urls)
- [Away from the printer's network](#away-from-the-printers-network): buttons that work anywhere
- [What each destination shows](#what-each-destination-shows)

<img width="640" alt="The Buttons/links tab: a sample notification with a Benchy and its buttons, each button's drop-down under it, and under them Button/link URLs with each button's address" src="screenshots/buttons-links.png" /><br>
<sub>The Buttons/links tab, with a sample notification</sub>

The sample buttons on the tab can be clicked: each opens, in a new tab,
what its button opens from a notification.

<a id="choosing-the-buttons"></a>

## Choose the buttons

Every notification has up to three buttons. Under **Notification
buttons/links**, the sample notification shows them as you choose them, with a
drop-down under each. To start with, button 1 is the Web UI, button 2 is the
Live Camera and button 3 is Automatic. The drop-downs have these choices:

| Choice | What the button opens |
| --- | --- |
| None | The button is left out |
| Web UI | The printer's web interface (Mainsail or Fluidd, for example). Bambu Lab printers have no web interface, so this choice is **Handy app**, which opens Bambu Lab's phone app, Bambu Handy |
| Live Camera | The printer's live camera view. On a printer whose camera a browser can't open by itself (a Bambu Lab printer, for example), the choice reads **Live Camera (bridge)**: the button opens Pushraker's [camera bridge](printers/bambu-lab.md#camera-bridge). The button on the notification is named **Live Camera** either way |
| MFG error page | The printer maker's web page about the fault's code, or the maker's list of codes or problems. This choice is offered only for printers whose maker has such pages: Anycubic Kobra printers, Bambu Lab printers, the Creality Hi, Elegoo Centauri printers, the Flashforge AD5X and Creator 5, the FLSUN T1, the Qidi Q2 and the Snapmaker U1 |
| Spoolman | Your Spoolman, the program that keeps track of filament spools. This choice is offered only when Spoolman is set up in the printer's Moonraker |
| MMU | The web page of the printer's multi-material unit, for units that have one (multiACE, for example). This choice is offered only when the unit's [plugin](plugins.md#a-plugin-with-its-own-web-page) is installed and added to the printer, and Pushraker found the unit's page or you entered its address under [Button/link URLs](#buttonlink-urls) |
| Mute this print | A small Pushraker page with one button, which stops the notifications about the print that is running ([Mute this print](quiet.md#mute-this-print)). This choice is offered when Pushraker has an address for the page: on the printer, the address of the Web UI button; with standalone, Pushraker's own address (**Pushraker › General**) |
| A custom button's name | A button of your own, added under [Button/link URLs](#custom-buttons) |
| Automatic | For button 3 only. What it opens depends on the notification: see [Automatic](#automatic) |

### Automatic

Button 3 is **Automatic** unless you change it. It is then:

- **Spoolman** on a notification about how much filament there is (**Not
  enough filament**, **Spool running low**, **Switched to backup spool**,
  **Spool in MMU ran out**), if the printer has Spoolman.
- **Mute this print** on any other notification about a running print.
- **Stop reminding** on **Print paused**, if you set it to be
  [repeated](notifications.md#repeat-until-dealt-with). On a printer without an
  MFG error page, the same is true of **Error** and **Klipper shutdown**.
- **Spoolman** on every other notification, for example **Print complete**, if
  Spoolman is set up in the printer's Moonraker. Otherwise the button is left
  out. This is also so when Pushraker has no address for its own pages.

### The Fault button

An error, a warning or a shutdown has a **Fault** button: the MFG error page, on
printers that have one, unless you choose something else in the **Fault** line
under the three buttons. A notification has three buttons at most, so the Fault
button takes the place of button 3. Without an error page, button 3 stays.

- If one of the three places is empty, because it is set to None or the printer
  has no camera for it, the other buttons move up and the Fault button comes
  last. None is lost then. This is only so while the notification has no
  buttons of its own.
- If you chose button 3 for that notification
  [in its editor](#buttons-on-one-notification), yours stays, and there is no
  Fault button.

<a id="custom-buttons"></a>

## Add a button of your own

Press **Add custom button** to add a button of your own. Type its name
on the button at the left and its address in the box beside it. The
button is then offered in every drop-down of **Notification
buttons/links**, by its name. A printer can have up to four custom
buttons.

The red **✕** deletes a custom button. A place that showed the button
is then set to None. A notification that opened the button from one of
its own buttons goes back to the default for that button.

## Buttons on one notification

One notification can have other buttons than the rest. Press **Edit** beside it
on the **Stock notifications** or **Custom notifications** tab. The three
drop-downs under the **Preview**, on the line **Buttons**, set what each one
opens:

- **Default** is the button from the **Buttons/links** tab. On an error, a
  warning or a shutdown, the default for button 3 is
  [the Fault button](#the-fault-button). On **Maintenance due**, the defaults
  for buttons 2 and 3 are the maker's page about maintenance and your list of
  [maintenance reminders](notifications.md#maintenance-due).
- The other choices are the ones the **Buttons/links** tab has, with your own
  buttons by their names. Notifications that can be repeated have one more,
  [Stop reminding](quiet.md#stop-reminding).
- **None** leaves the button out.

A button in the preview can be clicked: it opens, in a new tab, what the
button on the notification will open. An empty button with a dotted
outline is one the notification won't have, for example the Live Camera
on a printer without a camera.

A template can set the buttons too, and what the template sets is used
instead of the choice in the drop-down. For example, this line in a
filament notification makes button 3 open the web page of the printer's
MMU (multi-material unit):

```jinja
{% set button3 = "mmu" %}
```

| Value | What the button opens |
|---|---|
| `ui` | The printer's web page, or the maker's app on printers that use one |
| `camera` | The live camera |
| `error` | The printer maker's error page |
| `spoolman` | Spoolman |
| `mmu` | The web page of the printer's MMU |
| `mute` | Pushraker's page for [muting the print that is running](quiet.md#mute-this-print) |
| `stop` | Pushraker's page for [stopping the repeats](quiet.md#stop-reminding) of this notification. Left out when the notification isn't repeated |
| `none` | Nothing: the button is left out |
| A custom button's name | That button, for example `{% set button1 = "Bed camera" %}`. Capital letters don't matter |

If the printer has nothing for the value (`mmu` on a printer without an
MMU, for example), or no custom button has that name, the line changes
nothing.

## Button/link URLs

**Button/link URLs** lists the buttons this printer can have, with the
address each one opens. A button opens the same address in whichever
place you choose it.

- **Web UI.** The address starts with `http://` and **Remote access IP
  or hostname**, which is shown in grey and can't be typed over. After
  it comes the web interface's port and path (`:4408/`, for example),
  which you can change. On a Bambu Lab printer the button opens Bambu
  Handy, so there is nothing to change.
- **Live Camera.** The address is made the same way, from **Remote
  access IP or hostname** and the camera's port and path (for example,
  `/webcam/?action=stream`). On a printer that uses the camera bridge,
  the line is a drop-down with two choices: **Pushraker camera bridge**,
  and **Custom URL**, which lets you enter the whole address of another
  camera page. The arrow at the right of the address goes back to the
  camera bridge.
- **MMU.** The web page of the printer's multi-material unit. The line
  is shown when the unit's plugin is added to the printer.
- **Spoolman.** The line is shown when Spoolman is set up in the
  printer's Moonraker, and starts with the address Moonraker has for
  it. You can enter another address, for example one that works away
  from the printer's network.

The round arrow at the end of a line is **Reset**: it puts the line
back to the address Pushraker found. It is grey while the line is
already at that address.

When the address entered for Spoolman, or as the Live Camera's
**Custom URL**, only works on the printer's own network, the line
**Local address: may not work away from printer's network.** is shown
under it.

To change **Remote access IP or hostname**, press **Change printer
remote access IP/hostname** next to the section's title. It opens the
printer's **General** tab at that setting.

<a id="away-from-home"></a>

## Away from the printer's network

A button only works where your phone can reach the address the button
opens. The printer's address on its own network works only on that
network.

To make the buttons work anywhere, set **Remote access IP or hostname**,
on the printer's **General** tab, to a name that works from anywhere,
such as the printer's Tailscale name. (Tailscale is a private network
between your own devices; see [Tailscale](tailscale.md). Standalone,
**Use as remote access IP** on the Tailscale tab fills the name in.)

When you change **Remote access IP or hostname** and press **Save &
Apply**, the buttons keep their ports and paths, and every address
that used the old one is changed to the new one: Spoolman's, the MMU's,
the Live Camera's Custom URL and the custom buttons'. An address
somewhere else, or one you changed in the same save, is left as it is.

## What each destination shows

Not every destination can show buttons.

| Destination | How the buttons appear |
| --- | --- |
| Bark | Opens the first button's address when the notification is tapped |
| Discord | As links in the notification's text |
| Email | As buttons |
| Gotify | As links in the notification's text |
| Home Assistant | As buttons |
| Matrix | As links in the notification's text |
| MQTT | Not included |
| ntfy | As buttons |
| Other (Apprise address) | As addresses under the notification's text |
| Pushover | Only the first button |
| Signal | As addresses under the notification's text |
| Slack | As links in the notification's text |
| Telegram | As links in the notification's text. Telegram ignores an address without a dot in its name, such as `http://u1` |
| Webhook | As fields in the data. A button that a template sets isn't in them |

On an iPhone, Bambu Handy may show an "unsupported link" error when the
**Handy app** button opens it. This is a limitation of Bambu Lab's app
and does no harm.
