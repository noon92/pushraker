# Architecture: core, harnesses, plugins

Status: in progress on branch `architecture`. For people and LLMs working
on pushraker. Verbose on purpose.

## Goals (noon's decisions, newest wins)

1. **Core** handles notifications only: settings, templates, channels,
   pictures, Spoolman, the settings page. It runs:
   - **on the printer**, as a Moonraker component (as before), or
   - **standalone** (Docker, an SBC, an old laptop), talking to one or
     more printers by protocol. Moonraker printers are reached through
     Moonraker's API (websocket JSON-RPC). It only gathers data; G-code
     triggers arrive through the console, which the API reports.
2. **Harnesses** know a kind of printer (Snapmaker U1, Creality). **Plugins**
   know extra hardware (AFC, MMUs, dryers) or firmware add-ons (power-loss
   recovery on Zmod, Kiln OS, the FLSUN T1). Software plugins may come
   later. Several plugins can be active at once.
3. **Nothing unneeded on the printer.** Official harnesses and plugins
   live in this repo, in top-level `harnesses/` and `plugins/`, and are
   **not in the PyPI package**. pushraker downloads the ones a printer
   needs from this repo at its own release tag, checked against checksums
   built into the release (`src/pushraker/extensions.json`), the same way
   CodeMirror is installed.
4. **Third-party** harnesses and plugins install from a GitHub repo URL,
   at the user's own risk (like Home Assistant's custom repositories). No
   checksum is possible; the page says so before installing.
5. **Standalone** install: several printers from the start; port **4665**
   ("HONK" on a phone keypad), changeable; an optional password, off by
   default.
6. **Consent:** nothing is changed on a printer without the user's express,
   informed consent. A harness that wants to add macros to the printer
   (print-end camera lift) says exactly what it adds; the page shows it
   ("Learn more") and only an Install button press adds it.

## Layout

```
src/pushraker/            the core (the PyPI package)
  printers/__init__.py    Printer: the generic Klipper printer, the base
                          class harnesses extend; detect()
  extensions.py           the catalogue, loading, downloading, third-party
  extensions.json         official harnesses and plugins: what they match,
                          their files and checksums (generated)
  standalone/             the standalone host (web server, scan, pages)
harnesses/<id>/           a printer: harness.json + Python
harnesses/moonraker/      the Moonraker connection off the printer (client,
                          shim): a harness with "connection", no PRINTER
plugins/<id>/             hardware / add-ons: plugin.json + Python
tools/catalog.py          regenerates extensions.json from the folders
```

## Manifest (harness.json / plugin.json)

```json
{
  "id": "snapmaker_u1",
  "kind": "harness",
  "name": "Snapmaker U1",
  "description": "...",
  "module": "__init__.py",
  "match": {"objects_any": ["print_task_config"]},
  "rows": [],
  "printer_changes": []
}
```

- `match`: when it's needed, from the Klipper object list alone (no code
  runs before it's installed): `objects_any`, `objects_all`, and
  `paths_any` (files on the machine; only meaningful on the printer).
- `rows`: notification rows it makes available (information for the page).
- `printer_changes`: what it may add to the printer, each with the exact
  text shown before the user consents.

## Loading

- At Klipper's ready the core reads the object list, works out which
  official harnesses and plugins match, downloads the missing ones (into
  `<data>/pushraker/extensions/`), loads them, then picks the printer.
- Official ones download without asking: they are parts of pushraker,
  pinned to its release and checksummed. Third-party ones only by hand.
- A checkout of this repo (development, tests) loads them straight from
  `harnesses/` and `plugins/`.
- Offline printers and firmware images: `python -m pushraker extensions
  install <id>` at build time.

## On the printer: the API too (0.5)

One data path on and off the printer. On the printer pushraker is still a
Moonraker component, but Moonraker only **hosts** it: `load_component`
registers its endpoints and page through Moonraker and starts with it.
Everything else (Klipper's objects and status, console lines, the
macros' remote method, cameras, history, the job queue, Spoolman, file
metadata) goes over the printer's own API on 127.0.0.1, through the same
`MoonrakerClient` and `Shim` as standalone (`Shim(..., host=server)`).
The connection harness is downloaded at the first start (a firmware
image may carry it). What reads the printer's own disk still does
(`_on_printer`): G-code files are read where they are, never copied or
deleted; uptime, the U1's power-loss record and fault texts, the Hi's
camera, the Mainsail sidebar link.

**Moonrakers without remote methods** (the Creality Hi's, API 1.0.5:
`connection.register_remote_method` is "Method not found"): the client
records it (`remote_missing`), pushraker sets `_NTFY_HOOKS.via_console`
to 1, and `_NTFY_SEND` then says `RESPOND PREFIX=pushraker_hook
MSG="<event>"`, which pushraker reads from the console. Same timing as
the remote method (both fire and forget). A macro file from before 0.5
has no `via_console`: pushraker logs that the macros need adding again.

Why: the public API is stable between Moonraker versions; its internal
component API is what changes. Rejected: a separate process on the
printer (Bespok3d, a new firmware service, its own port, more memory).

## Standalone

`python -m pushraker standalone` (or the Dockerfile): an aiohttp server on
port 4665. How it reaches a printer is a harness of its own, a
**connection** (`harnesses/moonraker/`, manifest `"connection":
"moonraker"`, no `match`, no `PRINTER`): not in the wheel or the Docker
image, downloaded when the first printer is added (or at start when
printers exist) and removed with the last. Printer harnesses name theirs
(`"connection": "moonraker"`); a later Bambu harness would bring an MQTT
one. The scanner's probers stay in the core: finding a printer must work
before anything is downloaded.

Each printer is a `MoonrakerClient` (its websocket JSON-RPC
API) and a `Shim`: Moonraker's server API as the component uses it
(endpoints, events, remote methods, klippy_apis, webcam, spoolman,
history, job_queue, file_manager, http_client), done over that API. The
component runs unchanged on top, one per printer, its settings in
`<data>/printers/<id>/config/`. Harnesses and plugins are shared in
`<data>/extensions/`.

- Klipper ready after a lost connection: Klipper's clock
  (toolhead.estimated_print_time, read once a minute) decides whether it
  really restarted, so a network blip doesn't send "Klipper restarted".
- A print job's metadata and thumbnails are fetched before the component
  sees the new job (5 s at most); the G-code itself in the background
  (at most 300 MB, the last 3 kept).
- The printer's uptime and boot come from machine.proc_stats.
- The printers page offers pushraker's Klipper macros: what changes is
  shown first (the file, one include line before SAVE_CONFIG), and only
  the Install button changes the printer. "Restart Klipper now" is a
  separate press, refused while printing.

Reached differently off the printer:
- The Creality Hi's camera: the live page's WebRTC (POST
  /call/webrtc_local on port 8000, base64 JSON both ways), with aiortc,
  which pushraker pip-installs into `<data>/extensions/_python` only
  when a printer using this harness is added off the printer (the
  manifest's `standalone_requires`; never on a printer, never in the
  Docker image). `Printer.remote_host` tells a harness it's off
  the printer.
- The U1's power-loss file is in /home/lava/printer_data/klippy, which
  Moonraker doesn't serve (Snapmaker's u1-klipper, virtual_sdcard.py):
  `virtual_sdcard.pl_env_valid` says there's a print to resume, and the
  file comes from Moonraker's job history.
- The U1's coded faults: its Moonraker registers
  snapmaker:exception_notification for API clients
  (exception_manager.py), so it arrives as notify_exception_notification.
- The U1's fault texts: the touchscreen app's file isn't published (not in
  Snapmaker's u1-klipper/u1-moonraker); the harness keeps its own copy,
  used when the printer's isn't there.

Only on the printer: the Mainsail sidebar link (hidden standalone),
Zmod's recovery record.

## Choosing a harness

Detected from the printer by default. Chosen by hand: standalone's
add-printer (when the model isn't recognised), or on the printer
`[pushraker] harness:` in moonraker.conf, written by `python -m pushraker
install --harness` and asked by the SSH installer (Find out
automatically / Snapmaker U1 / Creality Hi / any other Klipper printer).
`moonraker` (or `generic`) means none: a plain Klipper printer, and no
printer harness is downloaded (plugins still are).

## Test builds

A build from a branch whose harnesses aren't on main yet: run
`tools/catalog.py --ref <branch>` on the TEST ONLY commit, so printers
download from that branch first.

## Conflicts in the brainstorm (newest won)

- **Where harnesses live:** a separate "pushraker plugins" repository,
  then "same repo if PyPI needn't include everything". It needn't:
  top-level folders outside `src/` are never in the wheel. Same repo.
- **Names:** harness / plugin / extension. Final: harness (printers),
  plugin (hardware, later software). "Extensions" survives only as the
  code's umbrella word (`extensions.py`), never on the page.
- **Several printers standalone:** "can come later", then "No, from the
  start". From the start.
- **Switching printers:** a "switch" link, then a dropdown, then a
  stylized dropdown (the name underlined, a chevron), looking like a link
  on desktop too, only with several printers. The last.
- **Adding printers:** "the Plugins tab ... standalone, could also add
  new printers", and "this requires more thought". Built on the
  standalone printers page (`/`) instead: adding a printer happens before
  any printer's page exists.
- **Plugins are global** (11 Dec): standalone, Plugins sits under the
  Pushraker accordion (Printers, Plugins), not under a printer. Harnesses
  are never listed or added on their own: one comes with the printer that
  needs it and is removed with the last printer that uses it (after the
  removal dialog says so, with a backup offered first). Third-party
  plugins are added there and listed marked "Third party".
- **Design rules:** see [design.md](design.md).
