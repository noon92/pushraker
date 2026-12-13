# Installing pushraker on the printer

pushraker runs inside the printer's Moonraker. Pick the way that fits your
printer. (To run it on another computer instead, see
[Installing standalone](install-standalone.md).)

| Printer | Way |
|---|---|
| Snapmaker U1, extended firmware | [Built in](#snapmaker-u1-extended-firmware) |
| Snapmaker U1, stock firmware | [Bespok3d](#bespok3d-snapmaker-u1-on-stock-firmware) |
| Creality Hi | [One command over SSH](#creality-hi) |
| Other Klipper printers (untested) | [pip](#other-printers-pip) |

## Snapmaker U1, extended firmware

pushraker is part of the
[Snapmaker U1 Extended Firmware](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware):
nothing to install. Open **Push Notifications** from the Links list at the
top of [Firmware Config](https://snapmakeru1-extended-firmware.pages.dev/firmware_config),
or `http://<printer>/notifications/`. It's updated with each firmware
release.

## Requirements

For Bespok3d, the SSH installer and pip.

The installer checks these:

- **Moonraker** with its `job_state` component (in Moonraker since
  November 2021; the Creality Hi's has it).
- **Python** 3.7 or newer (3.9 for `pip install`), with apprise 1.2+,
  Jinja2 3.0+ and requests.
- **Pillow** 8.2+ is optional with the SSH installer (pip installs it).
  Without it: no spool pictures or model previews.

## Bespok3d (Snapmaker U1 on stock firmware)

[Bespok3d](https://bespok3d.app/) adds plugins to a printer on stock
firmware. Nothing is flashed.

1. Set up the [Bespok3d app](https://bespok3d.app/) with your printer.
   Turn on **Advanced mode** on the printer's screen (Settings >
   Maintenance > Advanced Mode).
2. Install **pushraker** from the app's store, with the printer idle.
   ([Its page on bespok3d.app](https://bespok3d.app/docs/plugins/pushraker/).)
3. Open **Notifications** from the printer's links in the app, or
   `http://<printer>/server/pushraker/page`.

Good to know:

- **Print-end and cancel pictures** are taken before the printer parks, as
  on the extended firmware. A small Klipper extra runs pushraker's macros
  at the start of `PRINT_END` and `CANCEL_PRINT`; the printer's own macros
  aren't changed.
- **Uninstalling** from the app removes everything except your settings
  (`pushraker.conf`).
- **After a firmware update**, press **Recover** in the app.
- **Without the store:** download `pushraker-bespok3d-<version>.b3` from the
  [latest release](https://github.com/noon92/pushraker/releases/latest)
  and drop it on the app window. It shows as "unknown publisher" (that
  file isn't signed). The `-signed.b3` file only installs from the store.
- **Source:** [`bespok3d/`](../bespok3d/).

## Creality Hi

Turn on root access in the printer's settings, log in over SSH as `root`,
and run:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install.py').read())"
```

What the installer (`install.py`) does:

- Finds the running Moonraker and checks the requirements.
- Asks which printer this is: **Find out automatically** (recommended),
  Snapmaker U1, Creality Hi, or **any other Klipper printer** (no printer
  harness). `--harness` answers it ahead of time.
- Leaves the printer's own Python packages alone.
- Downloads pushraker from PyPI (sha256 checked) into
  `/mnt/UDISK/pushraker-install`. It never deletes a folder it didn't make.
- Adds `/usr/share/moonraker/components/pushraker.py` and a `[pushraker]`
  section in `/usr/share/moonraker/moonraker.conf` (backed up first as
  `moonraker.conf.bak-pushraker`).
- Restarts Moonraker (never while printing) and checks pushraker loaded.
- Prints the settings page's address:
  `http://<printer>:7125/server/pushraker/page`. Moonraker serves it; no
  web server change.

Settings are kept in `/mnt/UDISK/printer_data/config/pushraker.conf`.
Klipper's configuration and Creality's macros are left alone.

**After a firmware update, or to update pushraker:** run the same command
again. Settings are kept.

**Options** go after the command (`python3 -c "..." --uninstall`):

- `--uninstall`: removes pushraker, even when Moonraker no longer starts.
  `--purge` also removes the settings.
- `--version X`, `--wheel FILE`, `--name`, `--no-restart`.
- `python3 install.py --help` lists them all.

How it works on the Hi: see [Creality Hi](guide.md#creality-hi) in
the guide. In short, it works with Creality's older Moonraker and Apprise,
reads the preview, estimate and filament from the G-code file, takes
layers from Creality's own count, and takes pictures from the Hi's camera
through the firmware's ffmpeg.

The installer should also find Moonraker on other printers whose Moonraker
came with the firmware, but it has only been tested on the Hi.

## Other printers (pip)

Not yet tested on a printer. For a printer where you installed Moonraker
yourself:

```sh
pip install pushraker            # into the Python Moonraker runs with
python -m pushraker install      # ~/moonraker and ~/printer_data by default
```

Then restart Moonraker and Klipper.

⚠️ The second command is what makes it an install **on the printer**:
pushraker then runs inside this printer's Moonraker. `pip install` alone
sets nothing up, and `python -m pushraker standalone` would run it
standalone instead ([Installing standalone](install-standalone.md)).

What `install` does:

- Puts a one-file shim into Moonraker's `components/` folder.
- Adds `[pushraker]` to `moonraker.conf`.
- Includes the Klipper macro file from `printer.cfg` (`--no-klipper` skips
  it).

pushraker writes `printer_data/config/pushraker.conf` at its first start.

**Settings page:** `/server/pushraker/page` on Moonraker's port (7125
unless `moonraker.conf` sets another).

**Snapshots before parking:** call `_PRINT_END_NTFY` at the start of your
`PRINT_END` macro and `_CANCEL_PRINT_NTFY` at the start of `CANCEL_PRINT`.
(The U1 extended firmware does this through its hook system.)

**Options:** `python -m pushraker install --help` lists paths and options
(include directories, the printer's default name, the error-code index
link, moving settings over from an INI section).

**Uninstall:** `python -m pushraker uninstall`. `--purge` also removes the
settings and secrets.

**Optional: serve the page from nginx**, the one that serves Fluidd or
Mainsail. The page's folder is `src/pushraker/web/` (find it with `python
-c "import pushraker, os; print(os.path.dirname(pushraker.__file__) +
'/web')"`):

```nginx
location /notifications/ {
    alias /path/to/site-packages/pushraker/web/;
    index index.html;
}
```

Then open `http://<printer>/notifications/`.

- The page reaches Moonraker through that nginx's `/server/` proxy.
- Without a proxy it uses Moonraker's own port. That needs the page's
  origin in `cors_domains` under `[authorization]` in `moonraker.conf`.
- With Moonraker's authorization on, the page asks for an API key the
  first time.

**Or let install write it** (it tests nginx's config, reloads nginx, and
uninstall removes it):

- `--page-include-dir <folder>`: the `/notifications/` location, in a folder
  your Fluidd/Mainsail server includes.
- `--page-port 81`: a server of its own on a free port,
  `http://<printer>:81/notifications/`, with Moonraker's API behind it. For
  printers whose web UI can't reach Moonraker (no `/server/` proxy) or whose
  Moonraker port is closed to the network. `--page-conf-dir` says where
  (default `/etc/nginx/conf.d` or `sites-enabled`); `--nginx-test` and
  `--nginx-reload` for an nginx started another way.

Which one a printer can use: [porting guide §4.6.1](porting-guide.md#461-where-the-settings-page-is-served).

## Where things live on the printer

- `printer_data/config/pushraker.conf`: the settings, a plain INI file
  (also editable by hand; the component re-reads it when it changes).
- `printer_data/pushraker.secrets`: tokens and passwords, mode 0600,
  outside the config folder so Moonraker never serves it.
- `printer_data/pushraker/extensions/`: the harness and plugins this
  printer uses, downloaded when it needs them (the Plugins tab).
- Moonraker endpoints: `GET /server/pushraker/page` (the settings page),
  `GET/POST /server/pushraker/config`, `POST /server/pushraker/test`,
  `GET /server/pushraker/status`, `POST /server/pushraker/backup`, and the
  page's helpers (`objects`, `preview`, `preview_image`, `codemirror`,
  `codemirror_js`, `extensions`); all but the page also under
  `/server/push_notifications/`, the 0.1 names.

