# Pushraker

Push notifications for 3D printers: Klipper printers (through Moonraker)
and Bambu Lab.

- **Notifications:** print started, paused, complete, progress, errors,
  filament, chamber, power loss and [more](docs/notifications.md).
- **Pictures:** a camera snapshot or the model preview.
- **Sent to:** ntfy, Pushover, Gotify, Telegram, Discord, email, a webhook.
- **Runs** on a Klipper printer itself, or standalone on another
  computer watching any mix of printers.

<img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="docs/screenshots/ntfy-error-foreign-object.png" /><br>
<sub>Error notification</sub>

**Every notification is editable.** Titles, contents and pictures are
templates, edited with a live preview. You can write your own
notifications too.

<img width="760" alt="The editor for Print started: title, contents, the values they can use, the image, and a preview" src="docs/screenshots/editor-print-started.png" /><br>
<sub>Notification template editor</sub>

## Install

- **On the printer** (Klipper):
  [Snapmaker U1](docs/printers/snapmaker-u1.md) ·
  [Creality Hi](docs/printers/creality-hi.md) ·
  [Qidi Q2](docs/printers/qidi-q2.md) ·
  [Flashforge](docs/printers/flashforge.md) ·
  [FLSUN T1, T1 Pro](docs/printers/flsun-t1.md) ·
  [Elegoo Neptune 4](docs/printers/elegoo-neptune-4.md) ·
  [other Klipper printers](docs/printers/other-klipper.md)
- **Standalone**, on a Raspberry Pi, a NAS or any always-on computer, for
  any of them, and for [Bambu Lab](docs/printers/bambu-lab.md):
  [Installing standalone](docs/install-standalone.md)

Then: [the beginner's guide](docs/guide.md).

## Printers

- **Tested:** Snapmaker U1 (built into the
  [Snapmaker U1 Extended Firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware)),
  Creality Hi, Qidi Q2 (with Happy Hare; a stock Q2 is untested),
  Flashforge AD5X and Creator 5 (Zmod, Kiln OS), FLSUN T1, Elegoo Neptune
  4 Pro, Bambu Lab A1 mini.
- **Other Klipper printers:** anything with Klipper and Moonraker.
- **Other Bambu Lab printers:** the P1, X1 and H2 series, untested.

What works on each: [features by printer](docs/printers.md). To get your
printer supported: [Adding support for your printer](docs/adding-support.md). Adding a
printer: [porting guide](docs/porting-guide.md).

<img width="520" alt="A sample of Not enough filament by email, with the spools the printer would refill from" src="docs/screenshots/email-not-enough-filament.png" /><br>
<sub>Not enough filament, by email</sub>

## Documentation

- [Installation](docs/installation.md): every printer, and standalone.
- [Beginner's guide](docs/guide.md): setup, plugins, backups,
  troubleshooting.
- [Notifications](docs/notifications.md): every one, and when it's sent.
- [Destinations](docs/destinations.md): setting up each destination.
- [Templates](docs/templates.md) and [their values](docs/pushraker-values.md).
- [Incoming](docs/incoming.md): notifications from G-code, macros and
  other programs.
- [Plugins](docs/plugins.md): MMUs, dryers, a touchscreen.
- [Notification files](docs/notification-files.md): share one
  notification, or have an
  [AI assistant write one](docs/notification-files.md#writing-one-with-an-ai-assistant).
- [Adding support for your printer](docs/adding-support.md); for developers:
  [contributing](CONTRIBUTING.md).

**Questions, problems, ideas:** the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord
([join the server first ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)).

## License and warranty

GPL-3.0-or-later ([LICENSE](LICENSE)).

Pushraker is free software, provided as is. Pushraker comes with no
warranty of any kind. Use it at your own risk. Its authors aren't
responsible for damage to your printer or anything else, including failed
prints or notifications that don't arrive. **Don't rely on it for
safety.**

The goose tab icon is from [Noto Emoji ↗](https://github.com/googlefonts/noto-emoji) (Google, Apache License 2.0).

## Support this project

If Pushraker is useful to you, you can
[support this project on Ko-fi ↗](https://ko-fi.com/noon_).
