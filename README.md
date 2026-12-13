# pushraker

Push notifications for 3D printers running Klipper and Moonraker.

- **Notifications:** print started, paused, resumed, complete, cancelled,
  progress, first layer, errors, shutdowns.
- **Pictures:** camera snapshot or model preview.
- **Snapmaker U1 also gets:** power-loss recovery, chamber temperature,
  filament (Spoolman, backup spools, MMUs).
- **Sent to:** ntfy, Pushover, Gotify, Telegram, Discord, a webhook, email
  (through [Apprise](https://github.com/caronc/apprise)).
- **Set up** on its own web page. Changes apply at once: no Moonraker or
  Klipper restart.

<img width="340" alt="An error notification in the ntfy app: a foreign object on the print bed, with the printer's own text and a camera snapshot" src="docs/screenshots/ntfy-error-foreign-object.png" /><br>
<sub>Error notification</sub>

**Every notification is editable.** Title, contents and image are Jinja
templates, edited on the settings page with a live preview. They can use
Klipper's values and pushraker's own (print job, toolheads, filament,
queue). You can write your own notifications too: sent on a condition you
set, or from a macro.

<img width="760" alt="The editor for Print started: title, contents, the values they can use, the image, and a preview" src="docs/screenshots/editor-print-started.png" /><br>
<sub>Notification template editor</sub>

Built into the
[Snapmaker U1 Extended Firmware](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware),
where it started as the Push Notifications feature.

**Documentation:**
- Installing: [on the printer](docs/install-on-printer.md) or
  [standalone](docs/install-standalone.md).
- [User guide](docs/guide.md): setup, every notification, templates, backups.
- [Template values](docs/values.md), and [which printer has which](docs/values-by-printer.md).
- [Notification files](docs/notification-files.md): share or import one
  notification as a file. Includes a
  [prompt for an AI assistant](docs/notification-files.md#writing-one-with-an-ai-assistant)
  to write one for you.
- [Porting guide](docs/porting-guide.md): adding another printer.

**Questions, problems, ideas:** the
[pushraker channel](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord. [Join the server](https://discord.com/invite/snapmaker-official-1086575708903571536)
first, or the link won't open.

## Supported printers

Tested on two printers:

| Printer | How it's installed | Settings page |
|---|---|---|
| Snapmaker U1 | Built into the [Snapmaker U1 Extended Firmware](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware) | `http://<printer>/notifications/` |
| Snapmaker U1, stock firmware | With [Bespok3d](https://bespok3d.app/) ([how](docs/install-on-printer.md#bespok3d-snapmaker-u1-on-stock-firmware)) | `http://<printer>/server/pushraker/page` |
| Creality Hi | Stock firmware; one command over SSH ([how](docs/install-on-printer.md#creality-hi)) | `http://<printer>:7125/server/pushraker/page` |

**Run by contributors on their own printers:** Flashforge AD5X (Zmod
and Kiln OS), Flashforge Creator 5 (Zmod), FLSUN T1 Pro, Qidi Q2. They
have harnesses, but haven't been tested by this project.

**Other printers are untested.** They get the generic profile, written
for stock Klipper. What differs between printers lives in `harnesses/`.
To add a printer, see the [porting guide](docs/porting-guide.md).

### Features by printer

| Feature | Snapmaker U1 | Creality Hi |
|---|---|---|
| Print started/paused/resumed/complete/cancelled, progress, status reports, errors, Klipper shutdown, notifications from macros | ✅ | ✅ |
| Camera picture | ✅ | ✅ from the printer's own camera |
| Live Camera link | ✅ | ✅ |
| Model preview, time left and ETA | ✅ | ✅ |
| Layers (first layer, layer complete, upcoming pause) | ✅ | ✅ |
| Pre-print calibrations | ✅ listed in *Print started*, reported when done | ✅ reported when done |
| Bed cooled | ✅ | ✅ |
| Chamber temperature, driver temperature | ✅ | ❌ no such hardware |
| Filament: toolhead map, backup spools, MMU slots | ✅ | ❌ |
| Filament: Spoolman (not enough, running low) | ✅ | ➖ with Spoolman |
| Coded warnings, touchscreen calibrations, power-loss recovery | ✅ | ❌ |
| Printer on, Klipper restarted | ✅ | ✅ |
| Print-end and cancel snapshots | ✅ | ❌ ¹ |
| Per-object notifications, excluded objects | ✅ | ✅ |
| Software updates (Moonraker's update manager) | ➖ with `[update_manager]` | ➖ with `[update_manager]` |
| Printer URL filled in on first setup | ✅ its web UI | ✅ Fluidd (port 4408) |

¹ *Print complete* and *Print cancelled* are still sent; the picture is
taken after the printer has parked.

Full chart: [Features by printer](docs/guide.md#features-by-printer) in the guide.

<img width="520" alt="A sample of Not enough filament by email, with the spools the printer would refill from" src="docs/screenshots/email-not-enough-filament.png" /><br>
<sub>Not enough filament notification, by email</sub>

**Status: 0.4.4.1.** In use on the Snapmaker U1 since the first release.
Creality Hi support is new in 0.4. Notifications a printer can't send are
off and hidden; `pushraker.conf` can still turn one on.

## Install

Two ways to run it:

- **On the printer:** inside the printer's own Moonraker. Built into the
  Snapmaker U1 extended firmware; from [Bespok3d](https://bespok3d.app/)
  on a stock U1; one command over SSH on the Creality Hi; pip elsewhere.
  → [Installing on the printer](docs/install-on-printer.md)
- **Standalone:** on another computer (a Raspberry Pi, a NAS, any
  always-on machine with Docker), watching one printer or several.
  Nothing is installed on the printers. → [Installing standalone](docs/install-standalone.md)

## Layout

- `src/pushraker/component.py` — the Moonraker component
- `src/pushraker/settings.py` — the settings: validation, storage, the
  Apprise URLs built from them
- `src/pushraker/printers/` — the generic `Printer`, the base class
  harnesses extend
- `harnesses/` — what differs between printers, one folder per printer:
  `snapmaker_u1/`, `creality/` (the Creality Hi). Not in the package:
  downloaded when a printer needs one (`src/pushraker/extensions.py`)
- `plugins/` — extra hardware and firmware add-ons: `afc/`,
  `firmware_recovery/` (Zmod, Kiln OS, FLSUN T1). Downloaded the same way
- `src/pushraker/extensions.json` — the official harnesses and plugins and
  their checksums, generated by `tools/catalog.py`
- `src/pushraker/standalone/` — pushraker off the printer (port 4665),
  through each printer's Moonraker API; `Dockerfile`
- `docs/architecture.md` — how the core, harnesses, plugins and standalone
  fit together
- `src/pushraker/compat.py` — older Moonraker versions
- `src/pushraker/discover.py` — camera servers and web pages on the printer
- `src/pushraker/preprint.py` — pre-print calibrations from stock Klipper
- `src/pushraker/gmeta.py`, `src/pushraker/thumbs.py` — estimate, layers,
  filament and the render from the G-code file itself
- `src/pushraker/ntfy.py` — ntfy with an access token on Apprise versions
  that can't send one
- `src/pushraker/values.py`, `values_map.py` — the values a template uses,
  and which printers have them (`values_map.py` and `docs/values*.md` are
  generated by `tests/gen_values.py`)
- `src/pushraker/images.py` — spool pictures (Pillow)
- `src/pushraker/email_html.py`, `src/pushraker/discord.py` — email card,
  Discord senders
- `src/pushraker/web/index.html` — the settings page
- `plugins/helixscreen/screen/` — the HelixScreen screen plugin (Lua and
  XML), added to the printer from its General tab
- `harnesses/moonraker/pushraker.cfg` — the Klipper macro file (part of the Moonraker connector)
- `src/pushraker/__main__.py` — `python -m pushraker install|uninstall|status`
- `install.py` — the one-line install over SSH (standard library only; not
  part of the package)
- `docs/guide.md` — the user guide
- `docs/porting-guide.md` — bringing pushraker to another printer
- `tests/` — `python tests/test_pushraker.py` (the component against a
  stand-in Moonraker; also runs `test_settings.py`)
- `tests/test_install.py` — install.py against a fake `/proc` (also run by
  `test_pushraker.py`)
- `tests/test_helixscreen.py` — the HelixScreen plugin offline: its files,
  the methods it calls, the copy on install (also run by
  `test_pushraker.py`)
- `tests/check_deps.py` — whether pushraker works with the Apprise, Pillow and
  Jinja2 of a printer's Python, without sending anything: copy it and the
  package to the printer and run `<Moonraker's python> check_deps.py <dir
  holding pushraker/>`

## License and warranty

GPL-3.0-or-later ([LICENSE](LICENSE)).

pushraker comes with no warranty. You use it at your own risk: its
authors aren't responsible for damage to your printer or anything else,
failed prints, or notifications that don't arrive. Don't rely on it for
safety.

The goose tab icon is from [Noto Emoji](https://github.com/googlefonts/noto-emoji) (Google, Apache License 2.0).
