# Pushraker

Pushraker sends notifications about your 3D printer to your phone, your
email or your own software: when a print starts, pauses or finishes,
when something goes wrong, when filament runs low, and more.

- **[Install Pushraker](docs/installation.md)**
- **[Compare printers](docs/printers.md):** what works on which printer
- **[Compare destinations](docs/destinations.md#choosing-a-destination):**
  which app or service shows the notifications
- **[Beginner's guide](docs/guide.md):** your first notification, and all
  other pages

<a id="supported-printers"></a><a id="printers"></a>

## Does it work with my printer?

| Printer | Tested? | Where Pushraker runs |
|---|---|---|
| [Anycubic Kobra 3, S1, 4, X](docs/printers/anycubic-kobra.md) | Experimental. Their LAN mode must be on, which [removes the printer from your Anycubic account](docs/printers/anycubic-kobra.md#lan-mode) | Another computer |
| [Bambu Lab A1, A1 mini, A2L, H2, P1, P2S, X1, X2D](docs/printers/bambu-lab.md) | A1 mini, H2D, P1S, P2S and X2D tested. A2L and X1 experimental | Another computer |
| [Creality Hi](docs/printers/creality-hi.md) | Tested | The printer, or another computer |
| [Elegoo Centauri Carbon, Centauri, Centauri Carbon 2, Centauri 2](docs/printers/elegoo-centauri.md) | Experimental | Another computer |
| [Elegoo Neptune 4 Pro, Plus, Max](docs/printers/elegoo-neptune-4.md) | Pro tested. Plus and Max experimental | The printer, or another computer |
| [Flashforge AD5X, Adventurer 5M, Creator 5](docs/printers/flashforge.md), with the Zmod or Kiln OS firmware | AD5X and Creator 5 tested | The printer, or another computer |
| [FLSUN T1, T1 Pro](docs/printers/flsun-t1.md) | Tested | The printer, or another computer |
| [Printers that run Marlin](docs/printers/marlin.md), through OctoPrint | Experimental | Another computer |
| [Prusa CORE One, MK4, MK4S, MK3.9, MK3.5, XL, MINI](docs/printers/prusa.md) | Experimental. No camera pictures. The MK3, MK3S and MK3S+ aren't supported | Another computer |
| [Qidi Q2](docs/printers/qidi-q2.md) | Tested with Happy Hare running its Qidi Box. Qidi's own firmware is untested | The printer, or another computer |
| [Snapmaker U1](docs/printers/snapmaker-u1.md) | Tested. Built into the [extended firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware) | The printer, or another computer |
| [Any other printer with Klipper and Moonraker](docs/printers/other-klipper.md), for example a Voron | Works. What it can report depends on the printer | The printer, or another computer |

- **Experimental** means that support was written for the printer but hasn't
  been tested on a real one yet.
- **Another computer** is one that is always on, such as a Raspberry Pi, a
  NAS or a PC. It can watch several printers.
- **Klipper** is an open-source printer firmware, and **Moonraker** is the
  program that lets other software talk to it.
- Your printer isn't in the table, or some notifications don't work on it?
  See [Adding support for your printer](docs/adding-support.md).

## What it does

<img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="docs/screenshots/ntfy-error-foreign-object.png" /><br>
<sub>An error notification in the ntfy app</sub>

- **Pictures.** A notification can carry a picture from the printer's
  camera, or the preview picture of the model being printed.
- **Destinations.** Notifications can go to Bark, Discord, email, Gotify,
  Home Assistant, Matrix, MQTT, ntfy, Pushover, Signal, Slack, Telegram or a
  webhook (an address of your own that receives each notification as data),
  and to many other services by an address.
- **Quiet when you want it.** [Do not disturb](docs/quiet.md#do-not-disturb)
  makes Pushraker quieter on a schedule, or whenever you turn it on.
  [Mute this print](docs/quiet.md#mute-this-print) stops the notifications
  about the print that is running, except faults.
- **An ETA that learns from your prints.** On Klipper printers, Pushraker
  measures how long your printer takes to heat up and calibrate, and allows
  for it in the ETA of the next print.
- **Maintenance reminders.** Pushraker can
  [remind you of maintenance jobs](docs/printer-settings.md#maintenance-reminders),
  such as greasing the rails, after so many hours of printing.

<img width="300" alt="A Garmin watch showing a notification from a Snapmaker U1 with the camera picture of the print" src="docs/screenshots/garmin-watch-picture.jpg" /><br>
<sub>A notification's camera picture, passed on from the phone to a Garmin watch</sub>

**Every notification can be edited.** The title, the text and the picture
of each notification are templates that you edit on Pushraker's settings
page, with a live preview. You can [set the conditions of the
preview](docs/templates.md#set-preview-conditions), such as another material
or time, to try a notification out without starting a print. You can also
[write notifications of your own](docs/custom-notifications.md).

<img width="760" alt="The editor for Print started: title, contents, the values they can use, the image, and a preview" src="docs/screenshots/editor-print-started.png" /><br>
<sub>The notification editor</sub>

<a id="install-on-the-creality-hi"></a><a id="install-with-bespok3d-snapmaker-u1-on-stock-firmware"></a>

## Install

- **[On a Klipper printer](docs/install-klipper.md):** Pushraker is installed
  on the printer itself.
- **[On another computer](docs/install-standalone.md)** (standalone):
  Pushraker watches one printer or several over your network. This works with
  every printer in the table.

Then [get your first notification](docs/guide.md#setup).

## Documentation

- **Start**
  - [Installation](docs/installation.md): both ways, and the way for your
    printer
  - [Beginner's guide](docs/guide.md): setting up Pushraker, and the settings
    page
  - [Compare printers](docs/printers.md): what works on which printer
  - [Destinations](docs/destinations.md): choosing an app or service, and
    setting it up
- **Your printers**
  - [Add, change or remove a printer](docs/manage-printers.md)
  - [A printer's settings](docs/printer-settings.md): camera, ETA,
    maintenance reminders, print cost
  - [Print-end macros](docs/print-end-macros.md): a picture before the
    printer parks
  - [Plugins and harnesses](docs/plugins.md): add-ons for multi-material
    units, filament dryers, touchscreens, video-only cameras and Obico (a
    program that looks for failing prints)
- **Your notifications**
  - [Notifications](docs/notifications.md): every notification, and when it
    is sent
  - [Do not disturb and muting](docs/quiet.md)
  - [Edit a notification](docs/templates.md), and the
    [values](docs/values.md) it can show
  - [Write your own notification](docs/custom-notifications.md)
  - [Buttons on notifications](docs/buttons-links.md)
  - [Send from a macro, script or another program](docs/incoming.md)
  - [Share a notification, or have an AI write one](docs/notification-files.md)
- **Looking after Pushraker**
  - [Updates](docs/updates.md)
  - [Backup, moving to another computer, and reset](docs/backup.md)
  - [Open Pushraker away from home](docs/tailscale.md)
  - [Troubleshooting, history and diagnostics](docs/troubleshooting.md)
  - [Configuration file](docs/configuration-file.md)
- **Taking part**
  - [Adding support for your printer](docs/adding-support.md): for owners, no
    programming
  - [Translating Pushraker](docs/translating.md): no programming either
  - [Contributing](CONTRIBUTING.md), [writing plugins](docs/writing-plugins.md)
    and the [porting guide](docs/porting-guide.md): for developers

## Questions, problems and ideas

They are welcome in the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord server. You need to
[join the server ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)
before the channel opens.

## License and warranty

Pushraker is licensed under GPL-3.0-or-later ([LICENSE](LICENSE)).

Pushraker is free software, provided as is. Pushraker comes with no
warranty of any kind. Use it at your own risk. Its authors aren't
responsible for damage to your printer or anything else, including failed
prints or notifications that don't arrive. **Don't rely on it for
safety.**

Pushraker uses other people's free software.
[Third-party software](docs/third-party.md) lists all of it, with the licenses.

## Support this project

If Pushraker is useful to you, you can
[support this project on Ko-fi ↗](https://ko-fi.com/noon_).
