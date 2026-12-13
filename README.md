# pushraker

Push notifications for 3D printers running Klipper and Moonraker.

- **Notifications:** print started, paused, complete, progress, errors,
  filament, chamber, power loss and [more](docs/notifications.md).
- **Pictures:** a camera snapshot or the model preview.
- **Sent to:** ntfy, Pushover, Gotify, Telegram, Discord, email, a webhook.
- **Runs** on the printer, or on another computer watching several
  printers.

<img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="docs/screenshots/ntfy-error-foreign-object.png" /><br>
<sub>Error notification</sub>

**Every notification is editable.** Titles, contents and pictures are
templates, edited with a live preview. You can write your own
notifications too.

<img width="760" alt="The editor for Print started: title, contents, the values they can use, the image, and a preview" src="docs/screenshots/editor-print-started.png" /><br>
<sub>Notification template editor</sub>

## Install

- **On the printer:** [Snapmaker U1](docs/printers/snapmaker-u1.md) ·
  [Creality Hi](docs/printers/creality-hi.md) ·
  [Qidi Q2](docs/printers/qidi-q2.md) ·
  [Flashforge](docs/printers/flashforge.md) ·
  [FLSUN T1](docs/printers/flsun-t1.md) ·
  [other Klipper printers](docs/printers/other-klipper.md)
- **Standalone**, on a Raspberry Pi, a NAS or any always-on computer:
  [Installing standalone](docs/install-standalone.md)

Then: [the beginner's guide](docs/guide.md).

## Printers

- **Tested:** Snapmaker U1 (built into the
  [Snapmaker U1 Extended Firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware)),
  Creality Hi, Qidi Q2, Flashforge AD5X and Creator 5 (Zmod, Kiln OS),
  FLSUN T1.
- **Other Klipper printers:** anything with Klipper and Moonraker.

What works on each: [features by printer](docs/printers.md). Adding a
printer: [porting guide](docs/porting-guide.md).

<img width="520" alt="A sample of Not enough filament by email, with the spools the printer would refill from" src="docs/screenshots/email-not-enough-filament.png" /><br>
<sub>Not enough filament, by email</sub>

## Documentation

- [Beginner's guide](docs/guide.md): setup, plugins, backups,
  troubleshooting.
- [Notifications](docs/notifications.md): every one, and when it's sent.
- [Destinations](docs/destinations.md): setting up each service.
- [Templates](docs/templates.md) and [their values](docs/pushraker-values.md).
- [Incoming](docs/incoming.md): notifications from G-code, macros and
  other programs.
- [Notification files](docs/notification-files.md): share one
  notification, or have an
  [AI assistant write one](docs/notification-files.md#writing-one-with-an-ai-assistant).
- For developers: [porting guide](docs/porting-guide.md),
  [contributing](CONTRIBUTING.md).

**Questions, problems, ideas:** the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord
([join the server first ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)).

## License and warranty

GPL-3.0-or-later ([LICENSE](LICENSE)).

pushraker comes with no warranty. You use it at your own risk: its
authors aren't responsible for damage to your printer or anything else,
failed prints, or notifications that don't arrive. Don't rely on it for
safety.

The goose tab icon is from [Noto Emoji ↗](https://github.com/googlefonts/noto-emoji) (Google, Apache License 2.0).
