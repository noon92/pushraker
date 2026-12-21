[Pushraker](../README.md) › [Guide](guide.md) › Notification buttons/links

# Notification buttons/links

A notification can carry buttons that open something when you tap them:
the printer's web page, its live camera, or an address of your own. This
page explains how to choose the buttons, on each printer's
**Buttons/links** tab.

<img width="640" alt="The Buttons/links tab: a sample notification with a Benchy and its buttons, each button's drop-down under it" src="screenshots/buttons-links.png" /><br>
<sub>The Buttons/links tab, with a sample notification</sub>

Every notification has up to three buttons. Fault notifications
(errors, warnings and shutdowns) can have one more, the **Fault**
button. On the tab, a sample notification shows the buttons as you
choose them, and each button has a drop-down with these choices:

| Choice | What the button opens |
| --- | --- |
| None | The button is left out |
| Web UI | The printer's web interface (Mainsail or Fluidd, for example). Bambu Lab printers have no web interface, so this choice is **Handy app**, which opens Bambu Lab's phone app, Bambu Handy |
| Live Camera | The printer's live camera view. On a Bambu Lab printer this choice is **Live Camera (bridge)**, which opens Pushraker's [camera bridge](printers/bambu-lab.md#camera-bridge) |
| MFG error page | The printer maker's web page about the fault's code, or the maker's list of codes. This choice is offered only for printers whose maker has such pages (the Snapmaker U1 and Bambu Lab printers) |
| Spoolman | Your Spoolman, the program that keeps track of filament spools. This choice is offered only when Spoolman is set up in the printer's Moonraker |
| MMU | The web page of the printer's multi-material unit, for units that have one (a BMCU with BMCU-Klipper, or multiACE). This choice is offered only when the unit's [plugin](plugins.md#a-plugin-with-its-own-web-page) is installed and added to the printer |
| Automatic | What suits the button's place: for button 1 the Web UI (or the maker's app), for button 2 the Live Camera, for button 3 the multi-material unit's web page, or Spoolman if there is none, or nothing if there is neither. For the Fault button, the MFG error page. Every button is set to Automatic until you change it |
| Custom URL | Any address you enter, with the button text you choose |

The **Fault** button is shown only on errors, warnings and shutdowns. It
comes after your other buttons. When all three buttons are in use, it
takes the place of button 3.

## Where Web UI and Live Camera lead

The **Web UI** and **Live Camera** buttons open an address made of two
parts. The first part is `http://` followed by **Remote access IP or
hostname**, which is set on the printer's **General** tab. The second
part is the button's own port and path, shown under the button on the
**Buttons/links** tab (for example, `:4408/` or
`/webcam/?action=stream`). If you leave the Live Camera's path empty,
the button opens the live view of the printer's camera.

On a Bambu Lab printer, neither button can be changed this way: the
first opens Bambu Handy and the second opens Pushraker's camera bridge.

## Away from home

A button only works where your phone can reach the address the button
opens. The printer's address on your home network works only at home.

To make the buttons work anywhere, set **Remote access IP or hostname**,
on the printer's **General** tab, to a name that works from anywhere,
such as the printer's Tailscale name. (Tailscale is a private network
between your own devices; see [Tailscale](tailscale.md). Standalone,
**Use as remote access IP** on the Tailscale tab fills the name in.)

When you change **Remote access IP or hostname** and press **Save &
Apply**, the buttons keep their ports and paths, the Spoolman button
follows, and a Custom URL that used the old address is changed to the
new one.

## What each destination shows

Not every destination can show buttons.

| Destination | How the buttons appear |
| --- | --- |
| ntfy, email | As buttons |
| Pushover | Only the first button |
| Telegram, Discord, Gotify | As links in the notification's text. Telegram ignores an address without a dot in its name, such as `http://u1` |
| Webhook | As fields in the data |

On an iPhone, Bambu Handy may show an "unsupported link" error when the
**Handy app** button opens it. This is a limitation of Bambu Lab's app
and does no harm.
