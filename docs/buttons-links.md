[Pushraker](../README.md) › [Guide](guide.md) › Notification buttons/links

# Notification buttons/links

<img width="640" alt="The Buttons/links tab: a sample notification with a Benchy and its buttons, each button's drop-down under it" src="screenshots/buttons-links.png" /><br>

Each printer's **Buttons/links** tab: up to three buttons on every
notification, and a **Fault** button. The sample notification shows what
you pick.

| Choice | Opens |
| --- | --- |
| Web UI | The printer's web page. On Bambu printers: **Handy app**, which opens Bambu Handy |
| Live Camera | The printer's live view. On Bambu printers: **Live Camera (bridge)**, Pushraker's [camera bridge](printers/bambu-lab.md#camera-bridge) |
| MFG error page | The maker's page for the fault's code, or its list of codes. Only for printers that have one (Snapmaker U1, Bambu Lab) |
| Spoolman | Your Spoolman. Only when the printer's Moonraker has Spoolman set up |
| MMU | The printer's MMU's web panel (BMCU, multiACE). Only on a printer with one, and its plugin installed. Pushraker finds where the panel answers when Klipper starts. Its link: the plugin's Settings, **Web UI** ([Plugins](plugins.md)) |
| Automatic | Every button's default; what it is depends on the button's place. Button 1: Web UI (or the maker's app). Button 2: Live Camera. Button 3: the MMU's panel, else Spoolman, else none. Fault: MFG error page |
| Custom URL | Any address, with the button text you choose |

**Fault:** only on errors, warnings and shutdowns. It comes after your
buttons, or takes button 3's place when all three are in use.

**Web UI and Live Camera** open `http://` + **General › Remote
access IP or hostname**, then the button's own port and path, shown under
it (`:4408/`, `/webcam/?action=stream`). Live Camera left empty: the
printer's camera. Bambu printers: both are fixed (the app, Pushraker's live
view).

## Away from home

Set **General › Remote access IP or hostname** to one that works
anywhere, such as the printer's Tailscale name ([Tailscale](tailscale.md),
standalone: **Use as remote access IP** fills it in). The buttons keep
their ports and paths, Spoolman follows, and a Custom URL on the old
address changes with it when you Save & Apply.

## What each destination shows

| Destination | Buttons |
| --- | --- |
| ntfy, email | As buttons |
| Pushover | The first only |
| Telegram, Discord, Gotify | As links in the text. Telegram ignores addresses without a dot (`http://u1`) |
| Webhook | As fields |

On an iPhone, Bambu Handy may show an "unsupported link" error: a
limitation of Bambu's app, and harmless.
