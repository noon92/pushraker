[Pushraker](../README.md) › [Guide](guide.md) › Notification buttons/links

# Notification buttons/links

<img width="640" alt="The Buttons/links tab: a sample notification with a Benchy and its buttons, each button's drop-down under it" src="screenshots/buttons-links.png" /><br>

Each printer's **Buttons/links** tab: up to three buttons on every
notification, and a **Fault** button. The sample notification shows what
you pick.

| Choice | Opens |
| --- | --- |
| Web UI | The printer's web page. On Bambu printers: **Handy app**, which opens Bambu Handy |
| Live Camera | The printer's live view |
| MFG error page | The maker's page for the fault's code, or its list of codes. Only for printers that have one (Snapmaker U1, Bambu Lab) |
| Spoolman | Your Spoolman. Only when the printer's Moonraker has Spoolman set up |
| Custom URL | Any address, with the button text you choose |

**Fault:** only on errors, warnings and shutdowns. It comes after your
buttons, or takes button 3's place when all three are in use.

**Away from home:** the buttons open the address in **General › UI
link**. Set it to one that works anywhere, such as the printer's
Tailscale name ([Tailscale](tailscale.md), standalone). The Live Camera and Spoolman
buttons follow it, and a typed Live Camera link or a Custom URL on the
old address changes with it when you Save & Apply.

## What each destination shows

| Destination | Buttons |
| --- | --- |
| ntfy, email | As buttons |
| Pushover | The first only |
| Telegram, Discord, Gotify | As links in the text. Telegram ignores addresses without a dot (`http://u1`) |
| Webhook | As fields |

On an iPhone, Bambu Handy may show an "unsupported link" error: a
limitation of Bambu's app, and harmless.
