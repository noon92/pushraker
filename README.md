# Pushraker

Pushraker sends notifications about your 3D printer to your phone, your
email or your own software: when a print starts, pauses or finishes,
when something goes wrong, when filament runs low, and
[more](docs/notifications.md).

It works with printers that run Klipper (the open-source printer firmware)
together with Moonraker (the program that lets other software talk to
Klipper), with Bambu Lab printers, and (experimental) with Elegoo's
Centauri, Anycubic's Kobra, Prusa's printers and printers that run Marlin.

- **Pictures.** A notification can carry a picture from the printer's
  camera, or the preview picture of the model being printed.
- **Destinations.** Notifications can go to Discord, email, Home
  Assistant, ntfy, Telegram or a webhook (an address of your own that
  receives each notification as data), to Bark, Gotify, Matrix,
  Pushover, Signal or Slack, and to many other services by an address. See
  [Destinations](docs/destinations.md).
- **Quiet when you want it.**
  [Do not disturb](docs/guide.md#do-not-disturb) makes Pushraker quieter on
  a schedule, or whenever you turn it on.
  [Mute this print](docs/guide.md#mute-this-print) stops the notifications
  about the print that is running, except faults.
- **An ETA that learns from your prints.** Pushraker measures how long
  your printer takes to heat up and calibrate, and allows for it in the
  ETA of the next print.
- **Maintenance reminders.** Pushraker can
  [remind you of maintenance jobs](docs/guide.md#maintenance-reminders),
  such as greasing the rails, after so many hours of printing.
- **Where Pushraker runs.** Pushraker can be installed on a Klipper
  printer itself. It can also run standalone, which means on another
  computer that watches one printer or several over your network.

<img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="docs/screenshots/ntfy-error-foreign-object.png" /><br>
<sub>An error notification in the ntfy app</sub>

<img width="300" alt="A Garmin watch showing a notification from a Snapmaker U1 with the camera picture of the print" src="docs/screenshots/garmin-watch-picture.jpg" /><br>
<sub>A notification's camera picture, passed on from the phone to a Garmin watch</sub>

**Every notification can be edited.** The title, the text and the picture
of each notification are templates that you edit on Pushraker's settings
page, with a live preview. You can [set the conditions of the
preview](docs/templates.md#set-preview-conditions), such as another material
or time, to try a notification out without starting a print. You can also
write notifications of your own.

<img width="760" alt="The editor for Print started: title, contents, the values they can use, the image, and a preview" src="docs/screenshots/editor-print-started.png" /><br>
<sub>The notification editor</sub>

<a id="install-on-the-creality-hi"></a><a id="install-with-bespok3d-snapmaker-u1-on-stock-firmware"></a>

## Install

There are two ways to install Pushraker.

**On the printer.** This works on Klipper printers. Each of these pages
has the steps for one printer:
[Snapmaker U1](docs/printers/snapmaker-u1.md),
[Creality Hi](docs/printers/creality-hi.md),
[Qidi Q2](docs/printers/qidi-q2.md),
[Flashforge AD5X, Adventurer 5M and Creator 5](docs/printers/flashforge.md),
[FLSUN T1 and T1 Pro](docs/printers/flsun-t1.md),
[Elegoo Neptune 4](docs/printers/elegoo-neptune-4.md) and
[other Klipper printers](docs/printers/other-klipper.md).

**Standalone.** Pushraker runs on a Raspberry Pi, a NAS or any other
computer that is always on, and nothing is installed on the printers.
This works for every printer above, and it is the only way for
[Bambu Lab](docs/printers/bambu-lab.md),
[Elegoo Centauri](docs/printers/elegoo-centauri.md),
[Anycubic Kobra](docs/printers/anycubic-kobra.md),
[Prusa](docs/printers/prusa.md) and
[Marlin](docs/printers/marlin.md) printers. See
[Installing Pushraker standalone](docs/install-standalone.md).

After installing, follow the [beginner's guide](docs/guide.md) to set up
Pushraker.

<a id="supported-printers"></a>

## Printers

- **Tested:** Snapmaker U1 (Pushraker is built into the
  [Snapmaker U1 Extended Firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware)),
  Creality Hi, Qidi Q2 (tested with Happy Hare running its Qidi Box; a
  Q2 on Qidi's own firmware is untested), Flashforge AD5X and Creator 5
  (on the Zmod or Kiln OS firmware), FLSUN T1, Elegoo Neptune 4 Pro, and
  Bambu Lab A1 mini, P1S, H2D, X2D and P2S.
- **Other Klipper printers:** any printer that runs Klipper and
  Moonraker.
- **Elegoo Centauri printers** (Centauri Carbon, Centauri, Centauri
  Carbon 2, Centauri 2): experimental, not yet tested on one. See
  [Elegoo Centauri](docs/printers/elegoo-centauri.md).
- **Other Bambu Lab printers:** support for the A2L, X1, X1 Carbon and
  X1E is experimental. It hasn't been tested on these models yet.
- **Anycubic Kobra 3, S1, 4 and X:** experimental, not tested on a real
  printer yet. Their LAN mode has to be on, which
  [removes the printer from your Anycubic account](docs/printers/anycubic-kobra.md#lan-mode).
- **Prusa CORE One, MK4, MK3.9, MK3.5, XL and MINI:** experimental, not
  tested on a real printer yet. See [Prusa](docs/printers/prusa.md).
- **Printers that run Marlin**, through OctoPrint: experimental, not tested
  on a real printer yet. See [Marlin](docs/printers/marlin.md).

[Features by printer](docs/printers.md) shows what works on each printer.
[Compare destinations](docs/compare-destinations.md) shows what each
notification service can do.
If your printer is missing, or some notifications don't work on it, see
[Adding support for your printer](docs/adding-support.md).

<img width="520" alt="A sample of Not enough filament by email, with the spools the printer would refill from" src="docs/screenshots/email-not-enough-filament.png" /><br>
<sub>The Not enough filament notification, by email</sub>

## Documentation

- [Installation](docs/installation.md) lists every way to install
  Pushraker, for each printer and standalone.
- The [beginner's guide](docs/guide.md) covers setup, cameras, backups,
  updates and troubleshooting.
- [Notifications](docs/notifications.md) describes every notification
  and when it is sent.
- [Destinations](docs/destinations.md) explains how to set up each place
  notifications can go.
- [Templates](docs/templates.md) explains how to edit a notification and
  how to write your own.
  [Pushraker's values](docs/pushraker-values.md) lists what a template
  can show.
- [Incoming notifications](docs/incoming.md) explains how G-code, macros
  and other programs can send a notification through Pushraker.
- [Plugins and harnesses](docs/plugins.md) describes the add-ons for
  multi-material units, filament dryers and touchscreens, for cameras that
  only send video, for Obico (a service that watches prints for failures),
  and for a better text editor in the notification editor.
- [Notification files](docs/notification-files.md) explains how to share
  one notification as a file, or have an
  [AI assistant write one](docs/notification-files.md#writing-one-with-an-ai-assistant).
- [Adding support for your printer](docs/adding-support.md) is for
  owners. [Contributing](CONTRIBUTING.md) is for developers.
- [Translating Pushraker](docs/translating.md) is for people who want
  Pushraker in their own language. It needs no programming.

**Questions, problems and ideas** are welcome in the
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

The goose tab icon is from [Noto Emoji ↗](https://github.com/googlefonts/noto-emoji) (Google, Apache License 2.0).

## Support this project

If Pushraker is useful to you, you can
[support this project on Ko-fi ↗](https://ko-fi.com/noon_).
