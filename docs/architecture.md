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
  standalone/             the standalone host (Moonraker API shim, web server)
harnesses/<id>/           a printer: harness.json + Python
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

## Conflicts in the brainstorm (newest won)

(Filled in at the end.)
