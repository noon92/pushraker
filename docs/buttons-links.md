[Pushraker](../README.md) › [Guide](guide.md) › Notification buttons/links

# Notification buttons/links

A notification can carry buttons that open something when you tap them:
the printer's web page, its live camera, or an address of your own. This
page explains how to choose the buttons and set the address that each
button opens, on each printer's **Buttons/links** tab.

<img width="640" alt="The Buttons/links tab: a sample notification with a Benchy and its buttons, each button's drop-down under it, and under them Button/link URLs with each button's address" src="screenshots/buttons-links.png" /><br>
<sub>The Buttons/links tab, with a sample notification</sub>

The sample buttons on the tab can be clicked: each opens, in a new tab,
what its button opens from a notification.

The tab has two sections. **Notification buttons/links** is where you
choose which button goes in which place. **Button/link URLs** is where
you set the address that each button opens.

## Choosing the buttons

Every notification has up to three buttons, and the sample notification
on the tab shows them as you choose them. Under each button is its
drop-down. Fault notifications (errors, warnings and shutdowns) can have
one more, the **Fault** button, which has a line of its own under the
three: a sample of the button, then its drop-down. To start with,
button 1 is the Web UI, button 2 is the Live Camera, button 3 is
Automatic, and the Fault button is the MFG error page on printers that
have one. The drop-downs have these choices:

| Choice | What the button opens |
| --- | --- |
| None | The button is left out |
| Web UI | The printer's web interface (Mainsail or Fluidd, for example). Bambu Lab printers have no web interface, so this choice is **Handy app**, which opens Bambu Lab's phone app, Bambu Handy |
| Live Camera | The printer's live camera view. On a printer whose camera a browser can't open by itself (a Bambu Lab printer, for example), the choice reads **Live Camera (bridge)**: the button opens Pushraker's [camera bridge](printers/bambu-lab.md#camera-bridge). The button on the notification is named **Live Camera** either way |
| MFG error page | The printer maker's web page about the fault's code, or the maker's list of codes or problems. This choice is offered only for printers whose maker has such pages: the Snapmaker U1, Bambu Lab printers, the Creality Hi, the Qidi Q2, the FLSUN T1, the Flashforge AD5X and Creator 5, Anycubic Kobra printers and Elegoo Centauri printers |
| Spoolman | Your Spoolman, the program that keeps track of filament spools. This choice is offered only when Spoolman is set up in the printer's Moonraker |
| MMU | The web page of the printer's multi-material unit, for units that have one (multiACE, for example). This choice is offered only when the unit's [plugin](plugins.md#a-plugin-with-its-own-web-page) is installed and added to the printer, and Pushraker found the unit's page or you entered its address under [Button/link URLs](#buttonlink-urls) |
| Mute this print | A small Pushraker page with one button, which stops the notifications about the print that is running ([Mute this print](guide.md#mute-this-print)). This choice is offered when Pushraker has an address for the page: on the printer, the address of the Web UI button; with standalone, Pushraker's own address (**Pushraker › General**) |
| A custom button's name | A button of your own, added under [Button/link URLs](#custom-buttons) |
| Automatic | Offered for button 3 only. On a notification about how much filament there is (**Not enough filament**, **Spool running low**, **Switched to backup spool**, **Spool in MMU ran out**) the button is **Spoolman**, if the printer has it. On any other notification about a running print the button is **Mute this print**, or **Stop reminding** if **Print paused** is set to be [repeated](notifications.md#repeat-until-dealt-with) (also **Error** and **Klipper shutdown**, on a printer without an MFG error page). On every other notification, for example Print complete, and when Pushraker has no address for its page, the button opens Spoolman if Spoolman is set up in the printer's Moonraker, and is left out otherwise |

The **Fault** button is shown only on errors, warnings and shutdowns. It
comes after your other buttons. When all three buttons are in use, it
takes the place of button 3.

A notification can also have buttons of its own, chosen
[in its editor](templates.md#buttons). Notifications that can be repeated
have one more choice there, [Stop reminding](guide.md#stop-reminding).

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

### Custom buttons

Press **Add custom button** to add a button of your own. Type its name
on the button at the left and its address in the box beside it. The
button is then offered in every drop-down of **Notification
buttons/links**, by its name. A printer can have up to four custom
buttons.

The red **✕** deletes a custom button. A place that showed the button
is then set to None. A notification that opened the button from one of
its own buttons goes back to the default for that button.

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
| ntfy, email | As buttons |
| Pushover | Only the first button |
| Home Assistant | As buttons |
| Bark | Opens the first button's address when the notification is tapped |
| Slack, Matrix | As links in the notification's text |
| Signal, Other (Apprise address) | As addresses under the notification's text |
| Telegram, Discord, Gotify | As links in the notification's text. Telegram ignores an address without a dot in its name, such as `http://u1` |
| Webhook | As fields in the data |
| MQTT | Not included |

On an iPhone, Bambu Handy may show an "unsupported link" error when the
**Handy app** button opens it. This is a limitation of Bambu Lab's app
and does no harm.
