[Pushraker](../README.md) › [Adding support for your printer](adding-support.md) › Porting guide

# Porting Pushraker to a new printer

**Scope: printers that run Klipper with Moonraker (§1–§10), Bambu Lab
printers (§11), printers that run Marlin (§13) and Prusa's printers (§14).**
Other firmware (RepRapFirmware) can't be ported with this guide.

Other firmware needs a new **connector** first: the part of Pushraker that
talks to a printer. Pushraker has, among others: Moonraker's API (Klipper),
Bambu Lab's MQTT, Marlin's (through OctoPrint) and Prusa's PrusaLink. A new one would
speak the printer's own interface (RepRapFirmware's HTTP API) and
translate its state and events into what Pushraker reads, as
`harnesses/bambu/` does for Bambu Lab. That is a larger job than a harness, and Pushraker's diagnostics
can't be gathered from such a printer until it exists. To ask for one,
[create an issue](https://github.com/noon92/pushraker/issues/new) with the
printer, its firmware and how it's reached on the network (its web
interface or app).

How to write a **harness**: the part of Pushraker that knows one kind of
printer. For people, and for the AI assistants helping them. Start from a
diagnostics file taken after the steps in
[Adding support for your printer](adding-support.md) (§3), or SSH access
to the printer. It assumes no knowledge of the project's history.
Placeholders look like `<this>`. Finished: [§12](#12-adding-your-harness-to-pushraker).

**With an AI assistant:** paste this into it. It asks what it needs:

```text
pushraker sends 3D printer notifications from Klipper (Moonraker) and Bambu Lab printers. Help me add support for my printer by writing a pushraker printer harness.

First read these, and follow the porting guide's rules for AI agents:
https://raw.githubusercontent.com/noon92/pushraker/main/docs/porting-guide.md
https://raw.githubusercontent.com/noon92/pushraker/main/docs/adding-support.md

Then ask me for what you need, one question at a time: my printer's make, model and firmware; whether pushraker runs on the printer or on another computer; and the diagnostics file (Download diagnostics, after the steps in Adding support for your printer). If you can read the pushraker repository and run code, use it; if you can't, tell me what that leaves out.

Tell me what you found and what you propose before writing anything, and never change anything on my printer without asking me first. When the harness is ready, give me its files and tell me how to add it to pushraker (§12).
```

> **If you are an AI agent**
> - Work **read-only** until the printer's owner says otherwise. Read files, logs and HTTP GETs; change nothing.
> - **Ask the owner before** anything that restarts Moonraker or Klipper, installs or removes anything, writes outside your own scratch folder, or runs a vendor binary. Never start, pause or cancel a print, move an axis or heat anything unless the owner explicitly asks for that one action.
> - A tool or permission refusal is final: don't route around it. Stage the files and give the owner the one command to run.
> - **Report** after the survey (section 3), after each decision you can't make from the tables (section 4), and before any change on the printer: what you found, what you propose, how to undo it.
> - **Stop and ask** when: the printer is printing; Moonraker has no `job_state` component; the only route needs writing into the firmware beyond the two items in section 1; a step would replace or upgrade a vendor package; you can't tell what a binary or script does.
> - Never print, store or commit secrets (tokens, passwords, webhook URLs, e-mail addresses): logs and configs on printers contain them. Never keep camera pictures of the room.

## Contents

1. [What a port is](#1-what-a-port-is)
2. [Ground rules](#2-ground-rules)
3. [Survey](#3-survey)
4. [Decision tables](#4-decision-tables)
5. [The harness API](#5-the-harness-api)
6. [Testing](#6-testing)
7. [install.py](#7-installpy)
8. [Known traps](#8-known-traps)
9. [Done checklist](#9-done-checklist)
10. [Worked example: the Creality Hi](#10-worked-example-the-creality-hi)
11. [Bambu Lab](#11-bambu-lab)
12. [Adding your harness to Pushraker](#12-adding-your-harness-to-pushraker)
13. [Marlin](#13-marlin)
14. [Prusa](#14-prusa)

## 1. What a port is

- **The same core on every printer.** Pushraker detects what it can: Klipper's objects, Moonraker's features, cameras, web pages, slicer metadata. Detection beats configuration.
- **The same code on the printer and off it.** Pushraker runs either on the printer (a Moonraker component) or **standalone** on another computer (Docker, a Raspberry Pi), and in both cases reads the printer through Moonraker's API. A port that only needs to work standalone needs nothing installed on the printer: skip everything below about Moonraker's Python, `moonraker.conf`, restarts and install.py.
- **On the printer, Pushraker is two things**: one component file in Moonraker's `components/` folder, and a `[pushraker]` section in `moonraker.conf`. Everything else lives outside the firmware:
  - the code: `pushraker-install/` next to Moonraker's data folder (install.py), or site-packages (pip);
  - the settings: `<data_path>/config/pushraker.conf` and `<data_path>/pushraker.secrets`.
- **A harness** (`harnesses/<id>/`, §5) only for what can't be detected: a vendor camera, vendor objects that carry standard values (e.g. layers), the model name, the web UI address, vendor faults or calibrations, a firmware's own power-loss record.
- **A plugin** (`plugins/<id>/`) for extra hardware that isn't one printer: an MMU, a dryer, a screen. A harness is never called a plugin, or the reverse.
- **Not a port:** changing templates or the `job.*` / `pushraker.*` values per printer (they stay universal; only where a value comes from differs), editing the vendor's nginx or macros, replacing the vendor's Moonraker or Python packages.
- A printer may need **no harness at all**: the generic `Printer` is written for stock Klipper, and printers run on it as it is (the Qidi Q2 did before it had a harness). Verify yours as in §6.

### 1.1 Where things are

```
src/pushraker/            the core (the PyPI package)
  component.py            the Moonraker component: events, notifications
  settings.py             settings: validation, storage, destinations
  printers/__init__.py    Printer: the generic Klipper printer, the base
                          class every harness extends
  extensions.py           the catalogue: matching, downloading, loading
  extensions.json         the official harnesses and plugins: what they
                          match, their files and checksums (generated)
  standalone/             pushraker off the printer (web server, scan)
  values.py, values_map.py  template values, and which printers have them
  web/index.html          the settings page
harnesses/<id>/           one printer: harness.json + Python
harnesses/moonraker/      the Moonraker connector: the API client every
                          printer is read through, the macro file
                          (pushraker.cfg; §1.3), diagnostics.py, api_check.py
plugins/<id>/             extra hardware: plugin.json + Python
  locales/                (a harness's too) its texts in other languages
tools/catalog.py          regenerates extensions.json from the folders
install/                  ways to install: install.py (the one-line install over
                          SSH, §7), bespok3d/ (the Bespok3d package),
                          plugin/ (the plugin installs: Zmod, Kiln OS, FLSUN)
tests/                    test_pushraker.py (the component against a
                          stand-in Moonraker), test_standalone.py,
                          test_extensions.py and the other test_*.py;
                          klipper/: the wrappers on Klipper itself (§1.3)
```

### 1.2 How a harness reaches a printer

- The Moonraker connector (`harnesses/moonraker/`) comes in the package, as every Klipper printer needs it. Harnesses and plugins are **not in the PyPI package** (printers are short on space). When Klipper is ready, the core reads the object list, finds the official harness whose `match` fits, downloads it into `<data>/pushraker/extensions/` (checked against the checksums in `extensions.json`), loads it, and picks the printer class.
- The harness is for the printer the user chose, so it downloads without asking. **Plugins never do**: matching hardware is suggested on the printer's pages and the user installs it.
- A checkout of this repository (development, tests) loads both straight from `harnesses/` and `plugins/`.
- A firmware image or an offline printer gets them at build time: `python -m pushraker extensions install <id>`.
- Chosen by hand instead of detected: standalone's Add printer (when the model isn't recognised), or on the printer `harness:` under `[pushraker]` in `moonraker.conf` (written by `python -m pushraker install --harness`); on a printer install, otherwise chosen on Pushraker › Printer at first launch. `moonraker` or `generic` means none: a plain Klipper printer.
- A build from a branch whose harnesses aren't on main yet: `tools/catalog.py --ref <branch>`, so downloads come from that branch.

### 1.3 The print hooks and their wrappers

For a picture before the print head parks, something has to run at the start of the printer's print-end and cancel macros. `harnesses/moonraker/pushraker.cfg` has the hooks (`_PUSHRAKER_PRINT_END`, `_PUSHRAKER_CANCEL_PRINT`: lift, then a console line every Pushraker reads). Three ways get them run, and a port uses the first that applies:

1. **The firmware's own macros call them** (the Snapmaker U1's extended firmware, which runs every macro whose name begins with `_PRINT_END_` or `_CANCEL_PRINT_`: `_PRINT_END_PUSHRAKER`, `_CANCEL_PRINT_PUSHRAKER`). `macros.status` says `elsewhere`; Pushraker adds and changes nothing.
2. **A firmware mechanism made for it** (Zmod's `_NOTIFY`, Kiln OS's plugin file, the Bespok3d package's Klipper module): `install/plugin/`, `install/bespok3d/`.
3. **The wrappers**, everywhere else (`src/pushraker/macros.py`: `wants`, `wrap_text`, `wrap_sync`, `heal`). Add macros writes a second file, `pushraker_wrap.conf`, with one section for each of `PRINT_END`, `END_PRINT` and `CANCEL_PRINT` (`macros.WRAPPED`) that the printer has a macro of its own for:

   ```
   [gcode_macro print_end]
   description: Pushraker: a picture, then this printer's PRINT_END
   rename_existing: _PUSHRAKER_WRAPPED_PRINT_END
   gcode:
       {% if "gcode_macro _PUSHRAKER_PRINT_END" in printer %}
       _PUSHRAKER_PRINT_END
       {% endif %}
       _PUSHRAKER_WRAPPED_PRINT_END {rawparams}
   ```

   **The owner's macros are never edited** (design.md, Consent and the printer). What makes this work, each point found by running Klipper itself (`tests/klipper/prove.py`: klippy's batch mode on mainline of December 2021, 2022, 2023, 2024 and 2026 and on Kalico; `tests/klipper/mini.py`: the real `gcode.py`, `configfile.py` and `gcode_macro.py` of Creality's K1, K2 and Hi sources and of Snapmaker's U1 source):

   - A section's name is kept as written; its command is the name in capitals. `[gcode_macro print_end]` beside `[gcode_macro PRINT_END]` is another section, another object (`printer["gcode_macro PRINT_END"]` and `SET_GCODE_VARIABLE MACRO=PRINT_END` stay the owner's) and the same command. The wrapper's section name is the macro's in other case (`wants` picks one no macro of the printer has).
   - A macro without `rename_existing` takes its command when its section is read; one with it takes the command over at `klippy:connect`, in the order the sections were read. So a wrapper always comes after a plain macro, whatever the order. A macro with a `rename_existing` of its own (CANCEL_PRINT on most printers) is only wrapped from outside when the wrapper is read after it: read before it, everything still runs once, but the hook runs after the owner's macro (after the park). So the wrappers' include is kept **the last line of printer.cfg** (`_wrap_last`, before SAVE_CONFIG's block), and the file's name doesn't end in `.cfg`, so an owner's `[include *.cfg]` doesn't read it early.
   - `{rawparams}` hands on exactly what the command was called with (quotes, `;`, `*`, lower case); Klipper has it since November 2021. A line Klipper refuses (`PRINT_END S1`) is refused the same with and without a wrapper.
   - A macro's text is rendered whole before its commands run, and an error stops the chain: the wrapper reads nothing of the printer but whether the hook exists, so nothing in it can fail before the owner's macro runs. An unknown command is only said (`Unknown command`), also in the makers' Klippers.
   - **`rename_existing` with nothing to rename keeps Klipper from starting**: "Existing command 'PRINT_END' not found in gcode_macro rename" (Creality wraps the same words in JSON). No configuration can prevent that: a second section that would supply the command either collides with the owner's or, read after it, silently replaces the owner's macro, which is worse. So: wrappers only for macros the running configuration has (`configfile`'s `config`); `component._wraps_follow` brings the file in line each time Klipper is ready; `component._wraps_heal` (run after every Klipper disconnect and when Pushraker starts) reads Klipper's error, takes that wrapper out, restarts Klipper and reports a Pushraker error; and the comment above the include line in printer.cfg tells an owner without Pushraker what to delete. `CANCEL_PRINT` has Klipper's own command under it (`[pause_resume]`), so its wrapper survives the owner's macro going.
   - A macro that already runs the hook gets no wrapper. Where both happen (the hook reached through another macro), the hooks report each end once: they remember the print job and the place in its file.

   A port needs nothing for this unless the printer's end macro has another name: then add the name to `macros.WRAPPED` with its hook, and a case to `tests/test_wrappers.py`.

## 2. Ground rules

- [ ] **Read-only first.** Survey, read, report, then change.
- [ ] **Change log.** Every change on the printer: file, what, how to undo. Back up a file before changing it (`<file>.bak-pushraker`).
- [ ] **Never change the vendor's packages**: Moonraker's Python, `/usr/lib/python3*`, opkg/apt. Old firmware depends on exactly those versions.
- [ ] **Never run a vendor binary with arguments you don't understand.** `-h` may not mean help: read `strings`, configs and the vendor's own scripts instead. Without binutils: `python3 -c "import re,sys; print(b'\n'.join(re.findall(rb'[\x20-\x7e]{4,}', open(sys.argv[1],'rb').read())).decode())" <binary>`.
- [ ] **Never open `/dev/video*`** while the vendor's camera process holds it.
- [ ] **Check `print_stats.state` before anything that restarts Moonraker or Klipper**, every time:
  `python3 -c "import json,urllib.request as u; print(json.load(u.urlopen('http://127.0.0.1:7125/printer/objects/query?print_stats=state'))['result']['status']['print_stats']['state'])"`
- [ ] **No prints, no motion, no heating.** The owner runs or explicitly OKs anything that restarts services.
- [ ] Note the printer's clock and time zone (`date`): vendor clocks are often UTC or another zone. Convert before reporting times.

## 3. Survey

Two sources. Use the first when you can; add the second for an install on the printer.

### 3.1 Pushraker's own diagnostics (no SSH)

Where Pushraker already talks to the printer (on it without a harness, or standalone from another computer: Add printer needs only the printer's IP address), the owner opens **Pushraker › About › Download diagnostics** and sends you the .zip. It is gathered over Moonraker's API, changes nothing on the printer, and is scrubbed by `pushraker.scrub` (`tests/test_scrub.py` lists what goes and what stays; `tests/test_planted.py` puts a made-up secret in every setting and file, and names the place of one that is still there): anything that looks like an IP or MAC address, e-mail address, phone number, card or bank account number, password, key, token, chat id, notification address, self-hosted server name, serial number or user name in a folder path, whatever its field is called; Wi-Fi and host names; commented-out secrets; in an address, every part of the path and every value that isn't one of the words cameras and services use (`/live/<key>/snap.jpg` becomes `/live/<removed>/snap.jpg`). Dates, decimals, bed meshes, G-code, versions and object, macro and file names stay, as ports need them. The scrubbing isn't perfect: the owner is told to use caution when sharing it.

In it (`harnesses/moonraker/diagnostics.py`):

| File | Holds | Answers |
|---|---|---|
| `README.txt` | what's in it, what was removed | |
| `pushraker.json` | the harness and plugins Pushraker chose, MMUs found, notifications it can't send here | what already works |
| `memory.json` (standalone; on a printer, `memory` in `pushraker.json`) | what the memory is used for: the process (resident, peak), Python's objects by type, each Pushraker's biggest attributes, asyncio tasks, heavy libraries loaded | a memory leak: compare two downloads hours apart |
| `state/` | Moonraker's and Klipper's versions, **every Klipper object with its values**, webcams, job history, recent console lines, update manager, system info | `matches`, `status_fields`, layers, calibrations, chamber, drivers, model name (§4.4, 4.5, 4.7) |
| `logs/` | the logs Moonraker lists from the last 3 days (older files left out, older lines cut) | faults, vendor events, what a print looks like |
| `standalone-logs/` | standalone only: Pushraker's own log (`pushraker.log` and `.1`; each line names its printer). With debug logging on, also the **recording** (§3.3) | what Pushraker received and sent, and when; with the recording, every field change |
| `config/` | the configuration files, secrets removed | macros, sensors, vendor sections |
| `gcode/` | the last printed file (or its start, filament and tool change lines, and end) and its metadata | slicer, thumbnails, `SET_PRINT_STATS_INFO` (§4.4) |
| `api-check.txt` | which parts of Moonraker's API Pushraker can use here | §4.1 |

That is enough to write and test a harness (§5, §6.2), and all a standalone-only port needs. For what a notification looks like while it happens (a filament change, a power cut), ask for a second download taken just after the event: the logs and console lines then hold it.

**Not in it** (they aren't reachable through the API): Moonraker's Python and its packages, how Moonraker restarts, the filesystems, the web server's ports and config, vendor camera processes, whether PyPI is reachable. Those matter only for installing on the printer; get them with 3.2.

### 3.2 Over SSH: survey.sh

Run on the printer and save the output (read-only; `sh -s` takes the script from stdin):

```sh
ssh <user>@<printer> 'sh -s' < survey.sh > survey-<printer>.txt 2>&1
```

`survey.sh`:

```sh
#!/bin/sh
# pushraker survey: read-only. Writes, installs and restarts nothing.
sec() { echo; echo "===== $1 ====="; }
# Moonraker's processes (from /proc: BusyBox may have no pgrep)
mpids() { for d in /proc/[0-9]*; do tr '\0' ' ' 2>/dev/null < $d/cmdline | grep -q '[m]oonraker' && echo ${d#/proc/}; done; }
# The Python a process runs, as a command: the first word of its command
# line (/proc/<pid>/exe resolves a venv's python to the base interpreter,
# without the venv's packages), inside the process's chroot if it has one
pyof() { x=$(tr '\0' '\n' < /proc/$1/cmdline | head -1); case $x in /*) ;; *) x=$(readlink /proc/$1/exe);; esac
         r=$(readlink /proc/$1/root); if [ "$r" = / ]; then echo "$x"; else echo "chroot $r $x"; fi; }
# Python for the HTTP sections: the host's, else Moonraker's (Zmod's host has none)
py=python3; command -v python3 >/dev/null 2>&1 || for p in $(mpids); do py=$(pyof $p); break; done
get() { $py -c "import sys,urllib.request as u; print(u.urlopen(sys.argv[1], timeout=8).read().decode('utf-8','replace'))" "$1" 2>&1; }
sec system;      uname -a; cat /etc/os-release /etc/openwrt_release 2>/dev/null; date; busybox 2>&1 | head -1
sec disk;        df -h 2>/dev/null; mount | awk '{print $1, $3, $5, $6}'
sec processes;   ps w 2>/dev/null || ps aux
sec ports;       (netstat -tlnp 2>/dev/null || ss -tlnp 2>/dev/null) | head -40
sec moonraker;   for p in $(mpids); do echo "pid $p:"; tr '\0' ' ' < /proc/$p/cmdline; echo; tr '\0' '\n' < /proc/$p/environ | grep -E '^(HOME|PATH|MOONRAKER)'; ls -l /proc/$p/exe /proc/$p/root; done
sec server_info; get http://127.0.0.1:7125/server/info
sec printer;     get http://127.0.0.1:7125/printer/info
sec objects;     get http://127.0.0.1:7125/printer/objects/list
sec webcams;     get http://127.0.0.1:7125/server/webcams/list
sec python;      for p in $(mpids); do pyof $p; done | sort -u | while read -r p; do echo "$p: $($p -V 2>&1)"; $p -c "
for m in ('jinja2','certifi','PIL','tornado'):
    try:
        x=__import__(m); print(m, getattr(x,'__version__','?'))
    except Exception as e: print(m, 'MISSING', e)"; done
sec web;         ls /etc/nginx /etc/nginx/conf.d 2>/dev/null; grep -h -E 'listen|root|location|proxy_pass' /etc/nginx/nginx.conf /etc/nginx/conf.d/* /etc/nginx/sites-enabled/* 2>/dev/null | head -60
sec camera;      ls -l /dev/video* /dev/v4l/by-id 2>/dev/null; ps w 2>/dev/null | grep -i -E 'cam|mjpg|ustream|stream|webrtc|go2rtc' | grep -v grep
sec reach;       $py -c "import urllib.request as u; print(u.urlopen('https://pypi.org/pypi/pushraker/json', timeout=8).status)" 2>&1
# Where the settings page can be served (§4.6): which ports answer, which
# of them pass /server/ to Moonraker, nginx's config and include folders
sec page_ports;  for p in 80 81 82 83 4408 4409 7125 8080 8888; do printf '%s: ' $p; $py -c "
import sys,urllib.request as u
b='http://127.0.0.1:'+sys.argv[1]
def st(path):
    try:
        r=u.urlopen(b+path, timeout=4); return str(r.status)+' '+r.read(200).decode('utf-8','replace').replace(chr(10),' ')[:60]
    except Exception as e:
        return getattr(e,'code',None) and str(e.code) or type(e).__name__
print('/ =', st('/'), '| /server/info =', st('/server/info'))" $p; done
sec nginx;       command -v nginx; nginx -v 2>&1; ps w 2>/dev/null | grep -E '[n]ginx|[h]ttpd|[l]ighttpd|[c]addy' | head
                 for f in /etc/nginx/nginx.conf $(ps w 2>/dev/null | sed -n 's/.*nginx.* -c \([^ ]*\).*/\1/p'); do [ -f "$f" ] && { echo "--- $f"; grep -n -E 'include|listen|location /server|location /websocket|proxy_pass' "$f"; }; done
sec page_dirs;   for d in /etc/nginx/conf.d /etc/nginx/sites-enabled /data/ad5x/nginx /data/ad5x/nginx/port81.d /opt/config/mod_data/dualweb.d; do [ -d "$d" ] && echo "$d $( [ -w "$d" ] && echo writable || echo read-only ): $(ls "$d" | tr '\n' ' ')"; done
sec auth;        get http://127.0.0.1:7125/access/info; for c in $(for q in $(pgrep -f moonraker); do tr '\0' '\n' < /proc/$q/cmdline | sed -n '/^-c$/{n;p}'; done) $HOME/printer_data/config/moonraker.conf /home/*/printer_data/config/moonraker.conf; do [ -f "$c" ] && { echo "--- $c"; sed -n '/^\[authorization\]/,/^\[/p;/^\[server\]/,/^\[/p' "$c" | grep -v -i -E 'secret|password|token|key'; }; done
```

Record, and what each answer decides:

| Record | Where | Decides |
|---|---|---|
| Moonraker running, its pid, command line (`-c`, `-d`, `-l`), `HOME` | `ps`, `/proc/<pid>/cmdline`, `environ` | data path (`-d`, else `$HOME/printer_data`), config path, install route |
| `api_version`, `components` list (needs `job_state`) | `/server/info` (don't save `/server/config`: it can hold other components' secrets) | supported or not (§4.1) |
| Layout: flat `moonraker.py` + `components/`, or the `moonraker/` package | the executable's path | compat paths (§4.1) |
| Moonraker's Python and its packages | the first word of `/proc/<pid>/cmdline` (a venv's python; `/proc/<pid>/exe` is the base interpreter), `/proc/<pid>/root` (a chroot), imports | §4.2 |
| How Moonraker restarts | systemd unit, `/etc/init.d/*`, BusyBox `S??` | install.py's restart (§7) |
| Filesystems: squashfs/overlay vs user partition | `mount`, `df` | what survives a firmware update (§1) |
| Web server, its ports and `/server/` proxy | nginx config, `netstat`, `page_ports` | page route, web page URL (§4.3, §4.6) |
| Which ports pass `/server/` to Moonraker; nginx's include folders and whether they're writable; Moonraker bound to 0.0.0.0 or 127.0.0.1; `[authorization]` (trusted_clients, cors_domains) | `page_ports`, `nginx`, `page_dirs`, `ports`, `auth` | where the settings page is served (§4.6.1) |
| Klipper objects | `/printer/objects/list` | harness detection (`matches`), layers, calibrations, chamber, drivers (§4.4–4.5) |
| Cameras: Moonraker webcams, ports 8080/8081, vendor camera processes | `/server/webcams/list`, `ps`, ports | §4.3 |
| Slicer of the user's files; `SET_PRINT_STATS_INFO`; thumbnails; Moonraker's metadata for one file | the G-code head, `/server/files/metadata?filename=<file>` | layers, render, time left (§4.4) |
| Model name: hostname pattern, vendor config files | `/printer/info` hostname, vendor configs | `model()` (§4.7) |
| PyPI reachable | the `reach` section | install from PyPI or `--wheel` |

**Never date a Moonraker by the printer's age.** Vendors ship old Moonraker on new hardware. Detect features, not versions.

### 3.3 A recording of the printer at work

The owner turns on **Debug logging** (Pushraker › About), does the steps
in [Adding support for your printer](adding-support.md)
(calibrations, load and unload, one print with a pause, a runout and a
power cut, a cancel, a drying cycle), then downloads the diagnostics.

While debug logging is on, Pushraker subscribes to **every** printer
object and writes a **recording** into `pushraker.log` (two files, up to
the Maximum log size together, 150 MB by default): on a printer in Moonraker's logs folder (`logs/` in the
diagnostics), standalone in `standalone-logs/`. Each recording line is

```
<time> REC [<printer id>] [<unix_time>, "<kind>", <data>]
```

with the same kinds as the recorder below (`status_all` when it starts
or reconnects, then `status`, `console`, `event`; Bambu Lab: `mqtt`, each
report as the printer sent it). Fast values are thinned the same way.
A field that is a group (`{"chamber": {"temp": 24.1, "age": 3.2}}`) is
whole the first time, every ten minutes and in `status_all`; between
those only its changed entries are written, so merge it into the last
one when replaying.
Match each step to the changes around it: the owner doesn't note times.

The project's own recorders, used with owners we work with directly, have
the same format in a file of their own:

**Klipper recorder** (`logrecord`): runs on the printer up to 4 hours,
then sends a `.tar.gz`:

| File | Holds |
|---|---|
| `recording.jsonl` | one JSON array a line: `[unix_time, kind, data]` |
| `recorder-notes.txt` | when it ran, anything it changed and put back (e.g. Happy Hare's log level) |
| `state.json` | the full snapshot at the start, by API path (`/printer/objects/query (all)`, `/server/webcams/list`, `/server/pushraker/status`, ...) |
| `home_*/printer_data/logs/` | klippy.log, moonraker.log, the MMU's log... (the tail of each) |
| `home_*/printer_data/config/` | the configuration, secrets removed |
| `survey.txt`, `printer_data_dirs.txt` | the machine (Python, OS, folders) |

`kind` in `recording.jsonl`:
- `status_all`: once, first: every subscribed object with all its fields.
- `status`: what changed since (a Moonraker `notify_status_update`: only
  the changed fields). Fast-changing values (temperatures, positions,
  progress) are kept at most every few seconds.
- `console`: a console line (`notify_gcode_response`).
- `event`: any other Moonraker notification (`notify_history_changed`,
  `notify_active_spool_set`, a vendor's own...).
- `note`: the recorder's own remarks.

**Bambu recorder:** runs on another computer (it survives the printer's
power cut); one JSON report a line from the printer's MQTT, plus its own
log and the camera frames it took. §11.

**How to read one** (what worked on the Qidi Q2):
1. Replay it into a dict of the current state, and print only the
   **changes** of the fields you care about, with the time
   (`HH:MM:SS field old → new`). Leave out the noisy ones (timelapse
   frames, pressure advance lines, positions).
2. Match each step to the changes around it. That gives
   the exact sequence for each step: e.g. a Happy Hare filament change is
   `operation` → `toolchange`, `action` Unloading … Loading … Purging,
   `gate`/`tool` switch, then `operation` → "" with `num_toolchanges` + 1.
3. Look for what **isn't** what it seems: a field that changes for more
   than one reason (Happy Hare marks a gate empty (`gate_status` 0) both on
   a real runout and when a load fails with filament still there). Decide
   from fields that tell them apart, never from console text.
4. Note what didn't happen (a step skipped, a feature off in the owner's
   settings: check `/server/pushraker/status` in `state.json` for the
   rows that are off) before concluding something doesn't work.
5. Write the sequence down (the project keeps one per printer) and build
   tests from it: seed the fake state from `status_all`, feed the
   recorded changes one by one (`_on_status_update`), check what's sent.
   The object list from `status_all` (its keys) becomes
   `tests/fixtures/objects-<printer>.json`: object names only, check them
   for anything private first.

**Privacy:** treat every file as private. Scrub before quoting anything
anywhere (issues, commits, docs, tests): IP and MAC addresses, e-mail
addresses, phone numbers, serial numbers, access codes, tokens, Wi-Fi
names, NFC tag ids, people's names in file names. Fixtures get object
names and invented values only.

## 4. Decision tables

### 4.1 Moonraker

| Found | Then |
|---|---|
| no Moonraker | stop: not supported (installing Moonraker is the owner's call) |
| Moonraker without `job_state` (before Nov 2021) | stop: not supported; install.py refuses and says why |
| flat layout (`moonraker.py` + `components/`, before Feb 2023) | supported: `compat.py` covers it (table below) |
| packaged layout (`moonraker/moonraker/components`) | supported, nothing special |
| `moonraker.conf` inside the firmware (not under the data path) | supported: install.py edits it (backed up) and re-running it restores after a firmware update |

What `compat.py` covers on old Moonraker:

| Missing | Pushraker's way (feature-detected) |
|---|---|
| `moonraker.common` (`JobEvent`, `KlippyState`) | fallback enums |
| `job_state:state_changed` | the per-state events `job_state:started/paused/…` |
| `subscribe_objects(..., callback)` | `server:status_update` |
| `klippy_connection` as a component | `server.klippy_connection`, `get_klippy_state()` |
| `register_endpoint(content_type=, auth_required=)` | plain text/html result |
| Orca-family metadata (OrcaSlicer, Creality Print, Snapmaker Orca, Bambu Studio): "Unknown" slicer, no thumbnail | `gmeta.py` (time, layers, filament from the file's comments) and `thumbs.py` (the file's own thumbnail); Moonraker's values win where it has them |

### 4.2 Dependencies (Moonraker's Python)

| Package | Needed | If missing or older |
|---|---|---|
| Python | ≥ 3.7 | not supported |
| Jinja2 | ≥ 3.0 | install.py refuses and names it; never add or upgrade it yourself |
| certifi | optional | without: certificates are checked by the printer's own list; with neither, nothing goes out over https |
| Pillow | optional, ≥ 8.2 | without: no spool pictures or preview images |

Every service has a sender of Pushraker's own (`sending.py` and the files it names), so nothing else is needed to send. Verify with `check_deps.py` on the printer's own Python (§6.1).

### 4.3 Camera

| Found | Then |
|---|---|
| a Moonraker webcam with a snapshot URL that returns a JPEG/PNG | nothing to build: offered as is |
| a camera server Moonraker doesn't list (mjpg-streamer, ustreamer/crowsnest, camera-streamer on 8080/8081 or nginx `/webcam/`) | nothing to build: `discover.py` finds it at Klippy ready ("Camera (port 8080)") |
| a webcam whose snapshot gives no picture, or an `iframe` webcam | not offered (unless already chosen) |
| vendor camera with no HTTP snapshot (WebRTC-only, vendor IPC) | harness: `cameras()` + `snapshot()` (§5.5). Cheapest first: the vendor's live stream if it can be read passively; the vendor's capture command; a decoder already in the firmware (ffmpeg); never a WebRTC client; never a big download |
| a vendor live-view page in a browser | its port/path as the camera's `stream` (`":8000/"`): the Live Camera link on the UI link's host |
| nothing | no camera: notifications use the render or no image |

### 4.4 Layers, time, render

| Found | Then |
|---|---|
| the slicer writes `SET_PRINT_STATS_INFO` | layers come from `print_stats.info`: nothing to build |
| the vendor's Klipper counts layers elsewhere (Creality: `virtual_sdcard.layer`/`layer_count`) | generic `adjust_status` already copies those two fields; another vendor's fields: `status_fields` + `adjust_status` (§5.3) |
| no layer source | layer notifications aren't sent; progress, time left and status still work |
| Moonraker's metadata has the estimate and thumbnails | nothing to build |
| metadata "Unknown"/empty for the user's slicer | `gmeta.py`/`thumbs.py` already read the file; check with one real file |

#### 4.4.1 The default time-left method, and the line under the choices

**The default (`time_default`) is the method the printer itself uses on
its screen**, so that a notification and the screen say the same. Find
out how the screen's number is worked out: compare it with the generic
methods at several points of one print, or read the maker's source. If
none of them gives it, add it as a method of the printer's own
(`time_methods`, `left_seconds()`). The default stays the screen's method
even where another one is more accurate. Only where the printer shows no
time left, or its method can't be found out, leave `time_default` alone
(`blend`), and tell the user.

**Where there is enough data, `time_note` tells the user which method was
the most accurate on this model**, in one short line under the choices:
"Most accurate on the U1: Blend for prints under 30 minutes, M73 for
longer". Enough data is:

- at least 20 completed prints of different files, without pauses, from
  this very model. Never count other models' prints or guess from them;
- the real time left compared with every method's, at 25, 50, 75 and 90 %
  of the file. Moonraker's job history, `klippy.log` (`sd_pos`),
  Pushraker's own notices in `moonraker.log` and the G-code files (`M73`,
  filament, layer 1) have what is needed, all of it only read;
- a lead that holds when the files are drawn again at random (a paired
  bootstrap by file). Look at short and long prints separately: the best
  method can differ.

Without that, leave `time_note` empty: no line is better than a guess.
Write the average misses in a comment next to it. Leave out how many prints
there were and when: that tells about the person whose printer it is.

### 4.5 Calibrations and hardware rows

| Found | Then |
|---|---|
| `bed_mesh`, `z_tilt` or `quad_gantry_level` | generic pre-print watch (`preprint.py`): *Pre-print calibrations complete* at the first layer, with what ran and how long. Nothing to build |
| the vendor announces the calibrations a job will run (a status object) | harness: `preprint_calibrations` + `preprint_codes` (§5.8): also listed in *Print started* |
| touchscreen calibrations, coded faults, power-loss records, toolhead maps, MMUs | harness attributes (§5.9); otherwise those rows stay unavailable |
| no `heater_generic`/purifier/DragonBreath | chamber rows hidden (`missing_rows`) |
| no TMC2240/TMC5160 on X/Y (a delta: A/B/C) | *Driver running hot* hidden |
| no `heater_bed` | *Bed cooled* hidden |

### 4.6 Settings page and web page URL

| Found | Then |
|---|---|
| any printer | the page is served by Moonraker: `http://<printer>:<Moonraker's port>/server/pushraker/page` (7125 unless `moonraker.conf` sets another; install.py prints it). Nothing to build |
| nginx serving Fluidd/Mainsail, and you may edit its config (your own setup) | optionally `location = /notifications/ { proxy_pass http://127.0.0.1:7125/server/pushraker/page; }`, with the `proxy_set_header` lines that server's `/server/` has. Never an `alias` to the package's `web/` folder: Pushraker fills in the page's texts when it serves it |
| vendor nginx in the firmware | don't edit it; use Moonraker's route |
| the web UI's address is fixed for the model | harness: `web_page` + `web_page_name` (§5.6). It becomes the UI link's default and first Fill-in choice |
| the printer spends minutes preparing before it prints (heating, homing, calibrations) | harness: `prep_minutes` (Snapmaker U1: 5.0, Creality Hi: 8), and `prep_steps` for each calibration the job can choose (§5.8.1). Added to the ETA until printing begins; *Print started* shows that ETA with "~". 0 (the default) when not known |
| not fixed | nothing: Fill in offers the web pages found on the printer (`discover.web_pages`), never Moonraker's port |

#### 4.6.1 Where the settings page is served

The page is always Moonraker's: `/server/pushraker/page`. What differs is how a
browser on the network gets to it. Pick the first row the survey allows:

| | Route | When (survey) | Install |
|---|---|---|---|
| a | **The web UI's address**: `http://<printer>/server/pushraker/page` | a port in `page_ports` answers `/server/info` with Moonraker's JSON (its nginx passes `/server/` on) | nothing |
| b | **A location in the web UI's own nginx server**: `http://<printer>/notifications/` | (a) works, and that server includes a folder you may write (`page_dirs`: writable, survives a firmware update) | `--page-include-dir <folder>` |
| c | **A server of its own** on a free port: `http://<printer>:81/notifications/` (also passes `/server/`, `/machine/`, `/printer/`, `/access/`, `/websocket` to Moonraker) | no port passes `/server/` (or the web UI's nginx is in the firmware), nginx is installed, and nginx.conf includes a folder you may write | `--page-port <port> [--page-conf-dir <folder>] [--nginx-test …] [--nginx-reload …]` |
| d | **Moonraker's own port**: `http://<printer>:7125/pushraker` | Moonraker listens on 0.0.0.0 (`ports`) and `[authorization]` trusts the browser's network (or the user enters an API key on the page) | nothing |
| – | none of these | no nginx you may change, Moonraker on 127.0.0.1 only | not supported without a web server: report it |

The `--page-*` and `--nginx-*` options belong to `python -m pushraker
install`; `install/install.py` has none of them.

(c) and (b) need nginx to accept the change: install runs `nginx -t` first
and puts the file back if it fails, then reloads nginx (`--nginx-test`,
`--nginx-reload` for a firmware that runs nginx another way, e.g. `-c` with its
own config). Both send the browser's address on (`X-Real-IP`), so Moonraker's
`trusted_clients` still judge the browser, not nginx. With (c), the page
doesn't offer its own server as the UI link (it isn't a web UI);
`status` says which route was installed and uninstall removes it.

What we know per firmware (from surveys; *unverified* = not surveyed with
this script):

| Printer / firmware | Web UI and nginx | Route |
|---|---|---|
| MainsailOS, KIAUH, FluiddPi | nginx in `/etc/nginx`, `/server/` proxied on 80; `conf.d`, `sites-enabled` writable | (a); (b) for a short URL |
| Kiln OS (Flashforge AD5X) | Fluidd on 80 from nginx in the read-only image; `nginx.conf` includes `/data/ad5x/nginx/*.conf` (writable, kept across updates) | (a); (c) with `--page-conf-dir /data/ad5x/nginx`; (b) in a plugin's server if one includes a folder (e.g. a second UI on 81) |
| Zmod (Flashforge AD5X, AD5M, Creator 5), Zmod's screen server on (`web_screen = 1`) | Zmod's nginx on 80, its config rebuilt from a template at every start (edits are lost) | (a) |
| Zmod, `web_screen = 0` | Zmod runs `zmod_httpd` on 80 instead: static files and `/webcam/` only, no `/server/`, no `/websocket` | (d) if Moonraker is reachable, else (c) through a second nginx (a plugin that runs one, e.g. a second web UI on 81 with an include folder: (b) there) |
| FLSUN T1 / T1 Pro (with an upstream Moonraker) | FLSun's nginx: Mainsail on 80, `/server/` proxied; `/etc/nginx/sites-enabled` writable | (a); (b) or (c) |
| Snapmaker U1 (extended firmware) | its own web UI on 80 with `/server/` proxied *(unverified with this script)* | (a) |
| Creality Hi / K1 family | Fluidd on 4408 (nginx, `/server/` proxied); 80 is Creality's own service (404 at `/`) | (a) on 4408 (harness `web_page`) |
| Stock firmware without nginx, Moonraker on 127.0.0.1 | – | not supported |

### 4.7 Model name (backups' "from", restore rules)

| Found | Then |
|---|---|
| the vendor's default hostname carries the model ("Creality Hi-A1B2") | harness `model()`: parse it |
| renamed printers keep a model code in a vendor file | a short code → name table, only codes seen first-hand |
| neither | `model_name`, else the harness name |

<a id="5-the-printer-profile-api"></a>

## 5. The harness API

A harness is a subclass of `pushraker.printers.Printer` in the repository's `harnesses/<id>/__init__.py`, exported as `PRINTER`, with a `harness.json` beside it. Harnesses are **not** in the PyPI package: Pushraker downloads the one a printer needs at Klippy ready, from the repository at its release tag, checked against `src/pushraker/extensions.json` (regenerate it with `python3 tools/catalog.py` after any change in `harnesses/` or `plugins/`; CI fails otherwise). Keep it to what can't be detected.

Extra hardware or a firmware add-on that isn't one printer (an MMU, a dryer, a firmware's own recovery) is a **plugin**: `plugins/<id>/` with `plugin.json`, used by the core through `pushraker.extensions.active(id, objects)`. A plugin in its own repository, added by users from the Plugins tab: [Writing a plugin](writing-plugins.md).

```python
# harnesses/acme/__init__.py
from typing import Any, Dict, Sequence
from pushraker.printers import Printer      # never a relative import

class Acme(Printer):
    name = "acme"
    model_name = "Acme X1"

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return "acme_box" in objects          # an object only this vendor has

PRINTER = Acme
```

```json
// harnesses/acme/harness.json: when to download it, from the object list
// alone (no code runs before it's installed). The same test as matches().
{"id": "acme", "name": "Acme X1", "version": "1.0.0",
 "maker": "Acme", "models": ["Acme X1"], "experimental": ["Acme X2"],
 "description": "Acme's firmware: its box and its camera.",
 "match": {"objects_any": ["acme_box"]},
 "events": []}
```

`version`: the harness's own (a plugin's too), shown at the top of the printer's page and in the add-printer console. Raise it with every change to the harness's files: the last number for a fix or small change, the middle one for a significant change, the first for a very significant one (one that needs the user to do something, say). Each number counts on past 9 (1.6.10, 1.6.11). `maker` and `models`: how the add-printer list shows it (by maker, a line per model); `experimental`: models it should work on, not yet tested, listed with [experimental]. `model_by`: for a harness covering several models that only a Klipper setting tells apart, `{"config": [section, option], "ranges": [[up to, model], ...]}`; the scan and the connected printer name the first range the value is at most (the Neptune 4 Pro, Plus and Max by `stepper_y` `position_max`).

`locales/`: the harness's texts in other languages, optional; without it, or on a Pushraker from before languages, the harness is shown in English. How: [Writing a plugin › Other languages](writing-plugins.md#other-languages) (the same for a harness). A text a class holds (`calibrations`, `time_methods`, `RESUME`, `toolhead_labels`) must be looked up when it's read, not when the class is made: the `Words` descriptor in `harnesses/snapmaker_u1/` does that. Camera names (`cameras()`) and model names are stored, so they are never translated. For a harness or plugin in this repository, `python3 tools/locales.py check` compares the English in the code with `locales/<id>.pot`. A new or changed `.po` file is part of the download: raise `version`. The `.pot` file isn't downloaded.

`standalone_requires`: Python packages the harness needs only off the printer, `[{"pip": "aiortc>=1.6", "import": "aiortc"}]`; Pushraker pip-installs them into its data folder when a printer using the harness is added to a standalone install, never on a printer.

`hardware`: objects every printer of the harness's models has, where the printer can't be read before it's added (a Bambu Lab printer, added by its serial number): `["rtsp_camera"]` on the X1, H2, X2D and P2S harnesses. Adding such a printer asks about the plugins that match them (the FFmpeg plugin), as adding a Klipper printer asks about the plugins for what its object list shows.

`match` keys: `objects_any`, `objects_all`, `object_prefixes_any`, `paths_any` (files on the printer; ignored standalone); all must hold unless `"any": true`. `events`: Moonraker events the harness reports faults on (listened for before it's loaded, with Pushraker on the printer; standalone, only the Snapmaker U1's, `snapmaker:exception_notification`, reaches Pushraker). In tests, load it with `pushraker.extensions.REGISTRY.module("acme")` (a checkout loads straight from `harnesses/`).

A harness that reads the printer's own disk (files, a local camera socket) only works with Pushraker on the printer; standalone, Pushraker reaches the printer through Moonraker's API alone. Say which features need the printer's disk.

### 5.1 `matches(objects)`

Detect by Klipper objects only the vendor has (never by hostname). Called with `/printer/objects/list` at Klippy ready.

### 5.2 `status_fields`

`{object: [fields]}` subscribed with the component's own. Klipper leaves out fields an object doesn't have.

```python
status_fields = {"virtual_sdcard": ["layer", "layer_count"], "acme_box": ["slot"]}
```

### 5.3 `adjust_status(data, status)`

Fill a **standard** value from the vendor's fields, in place in `status` (the merged status), after each update `data`. Call `super()` to keep the generic layer copy.

```python
def adjust_status(self, data, status):
    super().adjust_status(data, status)
    box = status.get("acme_box") or {}
    if "layer" in box:
        status.setdefault("print_stats", {})["info"] = {
            "current_layer": box["layer"], "total_layer": box.get("layers")}
```

### 5.4 Rows: `rows_unavailable`, `missing_rows()`

- `rows_unavailable`: rows the printer can never produce (left off the page, off by default). The generic default lists the U1-only ones; set `()` when your harness produces all.
- `rows_newly`: those that your harness couldn't produce in 0.5.0b2 and before and now can. They are off in those versions' settings without anybody's choice, so an upgrade takes them as never changed.
- `missing_rows()` hides rows for absent hardware from the object list (chamber, drivers, bed). Override only for vendor hardware the generic table can't see; never change saved settings.

```python
rows_unavailable = ("calibration", "filament_change", "spool_switch",
                    "slot_empty", "power_loss", "warning", "preprint_done")
```

### 5.5 Camera: `cameras()`, `snapshot()`, `Frame`, `frame_note`

- `cameras()` → `{name: {"snapshot": "printer:<id>", "stream": "<path, :port/path or URL>"}}`. A `printer:` snapshot is served by `snapshot()`.
- `snapshot(name, ctx)` → `(jpeg_bytes, "")` or `(None, "why")`. Blocking: runs in a thread. `ctx`: `state` (print_stats.state), `since_end` (seconds since a print ended, or None). Put the reason in plain words: it is appended to the notification ("Error sending camera image: <why>").
- A picture taken earlier: return `Frame(jpeg, taken=<time.time() it was taken>)`. Over 60 s old, the text ends with "Camera image from 74 s ago: `<frame_note>`."
- `frame_note`: why it can be old ("Creality takes one per layer"), or `""` for the age alone.
- A Moonraker webcam's `flip_horizontal`, `flip_vertical` and `rotation` are applied to its pictures (`turn.py`, **Flip or rotate pictures**). A `printer:` picture never is: return it the right way up.
- Never leave pictures on disk: decode in a temp folder, remove it in `finally`.

```python
from . import Frame, Printer

class Acme(Printer):
    frame_note = "the printer takes one per layer"

    def cameras(self):
        return {"Printer camera": {"snapshot": "printer:cam", "stream": ":8080/"}}

    def snapshot(self, name, ctx):
        jpeg, taken = read_vendor_frame()          # yours
        if jpeg is None:
            return None, "the camera is off"
        return Frame(jpeg, taken), ""
```

### 5.6 Web page: `web_page`, `web_page_name`

The web UI as a URL with `{host}` (the printer's address as the browser reaches it). The page uses it as the UI link's placeholder, first Fill-in choice, and fills it in on first setup and after restoring another model's backup.

```python
web_page = "http://{host}:4408/"
web_page_name = "Fluidd"
```

### 5.7 `model(hostname)`

The most specific model name ("Creality Hi"), from Klipper's hostname (`printer.info`) or a vendor file. Used in backups' "from": restoring another model's backup keeps this printer's UI link and camera.

```python
def model(self, hostname=""):
    m = re.fullmatch(r"(Acme [A-Z0-9]+)-[0-9A-F]{4}", hostname.strip())
    return m.group(1) if m else self.model_name
```

### 5.8 Pre-print calibrations

- Generic (default): `bed_mesh`/`z_tilt`/`quad_gantry_level` present and the harness declares none → reported at the first layer.
- A maker's program that calibrates before the print starts (Creality's, for prints from its app): follow its console lines in `preprint_console(line)`, and return what ran from `preprint_before()`, with its seconds. *Print started* lists it.
- *Print started* lists what certainly runs, on every Klipper printer with the generic watch: `startmacro.py` reads the top of the job's file and the macros as Klipper loaded them (once for each start of Klipper, never under a print), and follows them the way Klipper runs them. A condition it can't tell is followed both ways, and only what comes either way is listed. A harness adds only what the text can't show:
  - `preprint_known(status)`: what the start macro reads and also changes itself, as it was when the print began (the Creality Hi: `START_PRINT`'s variable `prepare`), with the object in `status_fields`.
  - `preprint_commands = {"G29.0": "Bed mesh"}`: the maker's own commands that certainly calibrate. Never one that only checks whether it has to (`CX_PRINT_LEVELING_CALIBRATION` of the K1).
  - `preprint_ahead(status)`: where the macros can't be read. With `preprint_follow = True` it is asked again until layer 1, and its names are shown as they are (Bambu Lab's announced stages).
  - A new printer's real macros go into `tests/fixtures/start-macros.json`, with what they run in `tests/test_start_macros.py`. A list with something false in it is worse than none.
- `preprint_homing = ("Z tilt",)`: which of the generic watch's steps (`"Bed mesh"`, `"Z tilt"`, `"Gantry level"`) are part of homing on this printer. They are left out of both notifications, and *Pre-print calibrations complete* isn't sent when nothing else ran. The Creality Hi lines up its Z motors each time it homes, and says so in the words of Klipper's Z tilt.
- After `preprint_before()` said that a print was prepared, its ETA allows for `prep_minutes_after` instead of `prep_minutes`.
- A vendor that announces the job's calibrations: `preprint_calibrations = {<flag in a status object>: "<name>"}` and `preprint_codes = {<action code>: (<flag>, <toolhead or None>)}`, as in `harnesses/snapmaker_u1/__init__.py`. They are then also listed in *Print started*.

#### 5.8.0 Restarting Klipper

`restart_call`: how Pushraker restarts Klipper so that it reads new macros: `"printer.restart"` (the default), or `"printer.firmware_restart"` for a printer that can't home after a RESTART (the Creality Hi). Try it on the real printer: restart, then home.

`cancel_errors`: what Klipper says in the console ("!! ...") when a print is being canceled, on a firmware that pauses it for a moment first (Zmod). Print paused isn't sent then.

`shutdown_said(line)`: why Klipper shuts down, from a console line just before "Klipper state: Shutdown", on a firmware that says it only there (FLSUN); `""` for any other line.

`plain_include`: True for a printer whose Klipper can't save its configuration while `printer.cfg` includes a file by a pattern (Creality's `CXSAVE_CONFIG`). Pushraker then includes its files by their plain names. Try it on the real printer: add the macros, then run the command its start macro saves with.

#### 5.8.0b Error texts

`error_words(text)`: the printer's own error text as people should read it, for a printer that wraps it in something else (Creality's Klipper: JSON).

#### 5.8.1 Pre-print timings

The ETA before printing begins adds the printer's preparation:
`prep_minutes` (what every print does: heating, homing, bed detection,
the purge line, as measured) plus `prep_steps[<flag>]` for each
calibration chosen for the job (a per-toolhead one, from
`preprint_codes`, once per toolhead it runs on) with 10% more, rounded
to the minute; the notification shows it with "~". *Print started* says
"ETA to start of first layer ~N min" only when every calibration chosen
has a `prep_steps` time (none chosen: `prep_minutes` alone), and only
on a harness that can tell which calibrations a job chose
(`preprint_calibrations`). A harness with no timings, or one that
can't tell, still works: the line is simply left out.

These numbers are for a printer's first prints. Pushraker measures each
print from its start to its first layer (`preptimes.py`, kept in
`prep.json`) and uses the middle one of the last five like the print that
starts: the same calibrations, a bed about as far from its temperature.
One is used as it is, two by their average. From three on, where the
harness has a time of its own, they must agree and have been clearly
closer than it. A harness without
`prep_minutes` gets an estimate that way too, unless its default time
left is the printer's own, which may include the preparation already.
A printer without Klipper never gets one: its own time left may have the
preparation in it (6 of 10 minutes in a small cube from Bambu Studio).
What is measured needs the first layer: `print_stats.info.current_layer`,
or layer markers in the file. `prep_minutes` still matters. Measure;
don't guess:

1. Get a diagnostics file from a session with several prints: one with
   no calibration chosen, one with every calibration the printer offers
   (bed levelling, flow or pressure-advance calibration, input shaping,
   vibration compensation…), and, for a per-toolhead calibration, one
   that uses two toolheads. The [support guide](adding-support.md)'s
   test prints ask for exactly this: the first with every calibration
   on, the cancelled one with none.
2. Find the printer's console history with times: Moonraker's
   `state/server_gcode_store_count_1000.json` (the last 1000 lines,
   each with `time`), or a vendor screen log that copies the console
   (the U1's `logs/gui.log`, times in UTC). The print command itself
   often says what was chosen (U1: `SDCARD_PRINT_FILE_WITH_PARAMETERS
   … BED_LEVEL="1" FLOW_CALIBRATE="1"`).
3. Per print, time the marks: the job's start (U1: "Changed main state
   to PRINTING"), each calibration's start and end (U1: "Set action
   code BED_PREHEATING" to the next "IDLE" for bed levelling;
   "EXTRUDER<n>_FLOW_CALIBRATING" to "IDLE" per toolhead), and the end
   of preparation (U1: "PRINT_PREEXTRUDING", the purge line).
4. `prep_minutes` = start to end of preparation with nothing chosen;
   `prep_steps[flag]` = the calibration's own time (per toolhead where
   it runs per toolhead). Check: a print with calibrations should come
   to about the sum.
5. Leave out waits that aren't the printer's own: a chamber macro
   waiting for heat, a person (manual cleaning), a door. They vary too
   much to estimate.
6. Write the measurements in a comment next to the numbers (date,
   firmware, how many prints).

The U1's (18 and 20 Dec 2026), start to first layer:

| What | Measured | Used |
| --- | --- | --- |
| Nothing chosen | 5 min 10 s to 5 min 34 s (three prints, 18 Dec); 4 min 33 s; 4 min 23 s (worked out from a print with both, 20 Dec) | 5.0 min |
| Bed levelling | 6 min 26 s, 6 min 27 s, 6 min 26 s | 6.5 min |
| Flow calibration, per toolhead | 4 min 20 s, 4 min 28 s (18 Dec); 3 min 30 s, 3 min 18 s (20 Dec) | 3.9 min |

A print with bed levelling and flow calibration on two of its three
toolheads (20 Dec) took 17 min 46 s; the estimate says ~21 (5 + 1.1 ×
(6.5 + 2 × 3.9)), on the safe side. Which toolheads calibrate is
`print_task_config.flow_calib_extruders` (true only for the ones chosen). Input shaper calibration is in
the U1's firmware but not offered at a print's start, so it isn't a
pre-print calibration there.

### 5.9 Other attributes (see `printers/__init__.py` for each one's comment)

| Attribute / method | For |
|---|---|
| `exception_event`, `exception_text_paths`, `runout_exception_id` | vendor fault events with coded texts |
| `fault_skip()` | a coded fault that isn't one to report (the U1's power-loss codes, reported as power loss when it's back) |
| `fault_code_example`, `fault_code_pattern` | a printer whose faults have codes a user sees: one code as a notification writes it, and a regular expression for a code reduced to its letters and digits, upper case. With an example set, the printer's General tab has **Mute error codes** |
| `refill_fault_ids`, `action_refilling` | a refill from a backup spool that fails: the exception modules whose fault then says so, and `machine_state_manager`'s `action_code` while the printer refills |
| `calibrations`, `msm_idle`, `msm_abnormal`, `manual_clean` | touchscreen calibrations and steps waiting for a person |
| `chamber_sensor`, `action_preheat_chamber` | chamber temperature and the vendor's chamber wait. `chamber_object()` is the object that Load example uses: `chamber_sensor`, else a sensor or heater with chamber, cavity or enclosure in its name |
| `power_loss_env_paths` | power-loss recovery records |
| `extruders`, `toolhead_map`, `filament_extruder()`, `extruder_values()`, `extruder_catalogue()` | multi-toolhead filament, refills, MMU slots |
| `time_methods`, `time_default`, `left_seconds()` | the vendor's own time-left estimate; the default is what the printer's screen shows (§4.4.1) |
| `time_note` | one short line under the time-left choices: which was the most accurate on this model. Only from enough prints measured on it (§4.4.1); empty otherwise |
| `hidden_objects`, `hint()`, `fan_catalogue()` | the template editor's object picker |
| `lift_ceiling` | the print-end snapshot lift's Z limit |
| `error_index_url`, `error_page(code)`, `error_index(model)` | the maker's page of error codes, its page for one code, and its page for one model when a harness covers several (the Error page button) |
| `maintenance_url`, `maintenance_urls` | the maker's own page about looking after the printer (greasing, belts, screws): the **Maintenance guide** button of the Maintenance due notification. One address for the harness, or `{model: address}` where the models' pages differ, the model as `model()` names it; a model that isn't in it has `maintenance_url`, and with neither there is no such button. Data only, in the harness, never in a connector. An `https://` page of the maker's official site or wiki, in English, that you have opened: never a shop or a video |
| `went_on(print_stats)` | whether the job that starts is the print a power cut interrupted, gone on with as a new job: **Print resumed** is sent then, not **Print started** (`harnesses/creality`) |
| `recovery_kind()`, `interrupted_print()`, `RESUME`, `recovery_resume()` | a firmware's own power-loss recovery: which one is there, its record of the interrupted print, and how to resume (`harnesses/flashforge`, `harnesses/flsun_t1`). `find_recovery()` calls `recovery_kind()` at Klippy ready, unless `power_loss_env_paths` is set |
| `chamber_heaters()`, `runout_sensors()`; `find_mmu()`, `mmu_heaters`, `mmu_setup`, `find_dryers()` | which heaters and filament sensors are the printer's own, not an MMU's; `find_dryers()`: the filament dryers, an MMU's by the names `mmu_setup` has. Override `chamber_heaters()` when a `heater_generic` isn't the chamber's (`harnesses/elegoo_neptune4`) |
| `find_model()` | the model, read from Klipper's settings at connect, where the manifest has `model_by` |
| `app_urls` | the maker's phone app as a choice for the first button (Bambu Handy) |
| `own_addresses()` | on the printer: network addresses that Moonraker leaves out of its list (Tailscale) |
| `finds_cameras`, `web_ports` | whether camera servers Moonraker does not list are looked for on the printer, and on which ports its web pages are. For a printer with a program of its own on those ports: `finds_cameras = False` leaves its camera alone |
| `preprint_ids` | each pre-print calibration's id in templates (`job.preprint.<id>`) |
| `msm_other` | states of the printer that aren't calibrations; every other state is then reported as one |
| `remote_host` | standalone: the printer's address, set by Pushraker; None on the printer itself |
| `picture_light`, `light_gcode()`, `light_direct`, `light_requests()`, `light_by_harness`, `light_read()`, `light_set()`, `light_by_client` | the light for **Turn on light for pictures** (§5.10) |

### 5.10 The light for pictures: `picture_light`

**Turn on light for pictures** (`lights.py`) uses the light that the printer's harness names, in the way the harness says, and no other. A printer without a harness, or whose harness names no light, or whose named light isn't among its objects, doesn't show the setting. A Yes that was saved before stays in the settings and does nothing.

Which of these ways to use:

| The light is | In the harness | Example |
|---|---|---|
| a Klipper light with `color_data` (`led`, `neopixel`, `dotstar`, `pca9533`, `pca9632`) | `picture_light = "led cavity_led"` | Snapmaker U1, Flashforge |
| a Klipper `output_pin` | `picture_light = "output_pin caselight"` | Qidi Q2, Neptune 4 |
| another Klipper object with a `value` (1 on, 0 off), and a command of its own | `picture_light` and `light_gcode(name, on)`, which returns the G-code | FLSUN T1 |
| not Klipper's: another program on the printer has it | `picture_light` (any name), `light_by_harness = True`, `light_read()`, `light_set(on)` | Creality Hi |
| a printer without Klipper | `picture_light` and `light_by_client = True`; the connector's client has `set_light` | Bambu Lab, Elegoo Centauri, Anycubic |

Before you name a light, turn it on and off yourself with the same command, and look at a camera picture each time. A name proves nothing: the Creality Hi has an `output_pin LED` that changes when it is set and lights nothing the camera sees. Write where you know it from (the printer's configuration, a public description, your own test) in a comment. Then add the printer to the table in [Turn on light for pictures](guide.md#turn-on-light-for-pictures), as experimental until the setting itself has been seen working on a real one.

- Pushraker sets a light with `color_data` with `SET_LED ... SYNC=0 TRANSMIT=1`, after an empty command has shown that Klipper is free. While printing, Klipper runs it between two lines of the file; a heat-up, homing or a macro (PRINT_END) is one command, and holds it up to its end. A picture waits 3 seconds at most; one taken by the print-end or cancel hook doesn't wait at all, so the light goes on about 30 seconds before a print's end.
- An `output_pin` is set with `SET_PIN`, in its own `scale`. Klipper answers at once, but while printing the pin follows the moves planned so far, up to about 2 seconds: Pushraker waits until the pin has its value and the printer has reached that moment. One with a `static_value`, or whose configuration can't be read, is left alone.
- `light_direct = True` and `light_requests(name, colors)`, only for firmware with a request of its own that doesn't wait: the `(path, JSON)` POST requests to Moonraker that set each LED's red, green, blue and white (0 to 1). Pushraker looks for the first address after each start of Klipper, with a method Moonraker has for no request (PUT: 405 where it exists, 404 where it doesn't), and uses `SET_LED` where it isn't there. The Snapmaker U1: `/printer/control/led`, in the Klipper that Snapmaker publishes, not in firmware 2.2.0.
- White is set to 1 where the light has it (Klipper's `configfile`: `white_pin`, `color_order` with W), else red, green and blue; never all four. A trace of 0.01 in a colour the light doesn't have (white at 0.99 where it has all four) marks the state as Pushraker's (an `output_pin` that dims: 0.99; one that is only on or off can't be marked), so that a light set to full by another program is left as it is.
- `light_gcode(name, on)`: sent as `SET_LED` is, when Klipper is free. Pushraker then waits until the object's `value` is what was asked for.
- `light_by_harness = True`: `await light_read()` returns whether the light is on (None: it isn't known, and the light is left alone), `await light_set(on)` changes it and returns when the printer says that it has changed. Both raise an exception when the printer refuses or can't be asked, and `asyncio.TimeoutError` when it doesn't answer. Neither may block the event loop. They are called only for a picture, and only when the setting is Yes. A light that doesn't answer isn't asked again for ten minutes (`LIGHT_DEAF`), so that it can't delay every picture; putting it back is always tried.
- `light_by_client = True`, for a printer without Klipper: `picture_light` is the name of an object that the connector makes, with `color_data` or with `value`. If the printer reports its light only when asked, there is no object: the client then has `await client.read_light(name)`, and the harness's `light()` returns the name (Anycubic). Pushraker sets it with `await client.set_light(name, colors)`. That returns when the printer has done it, and raises `TimeoutError` when the printer doesn't answer (it may still do it) or another exception, with the reason, when it refuses. The object must then read exactly as it was set, and otherwise once somebody else has set the light. The Bambu connector is the example (`harnesses/bambu/client.py`). Which lights a model has is its own harness's to say, not the connector's.

## 6. Testing

### 6.1 Dependencies on the printer's own Python

Copy `tests/check_deps.py` and the package to a temp folder on the printer, run it with **Moonraker's Python**, then remove the folder:

```sh
ssh <user>@<printer> 'mkdir -p /tmp/prk'
scp -r src/pushraker tests/check_deps.py <user>@<printer>:/tmp/prk/
ssh <user>@<printer> '<moonraker python> /tmp/prk/check_deps.py /tmp/prk; rm -rf /tmp/prk'
```

It builds every service's request with the network replaced by recorders (nothing leaves the printer), and asserts, per service:
- the request was built;
- **it carries what the server needs** (auth header or credentials, topic or chat, …);
- priority high and a picture attached where the service supports them;
- the webhook's JSON fields, and the email for STARTTLS, SSL and plain SMTP;
- Jinja and Pillow: templates load, the spool picture, problem picture and email card render.

A request that is merely built proves nothing.

### 6.2 In the repository

```sh
python3 tests/test_pushraker.py      # the component against a stand-in Moonraker (also runs test_settings.py, test_install.py)
python3 tests/test_settings.py
python3 tests/test_creality_camera.py; python3 tests/test_preprint.py; python3 tests/test_start_macros.py; python3 tests/test_discover.py; python3 tests/test_ntfy.py
python3 tests/test_values.py         # also: the generated values docs match the Objects tree
python3 tests/gen_values.py          # after changing what the Objects tree offers: regenerate them
python3 tests/serve_page.py 7813     # the settings page in a browser, no printer
```

- A new harness: its object list (from the diagnostics' `state/`, §3.1, or the survey's `objects` section) in `tests/fixtures/objects-<printer>.json` and a row in `tests/gen_values.py`'s `PRINTERS`, so the values docs and the Import notices know it; a test with the vendor's object list (detection, rows, status mapping), fake vendor files or servers for its camera (see `test_creality_camera.py`: fake `capture`, fake ffmpeg, a fake Unix-socket stream server with slow, refusing and closing variants).
- Page JS: `node --check` on the extracted `<script>`, and a load in headless Chrome to catch errors only real data triggers.

### 6.3 A second Moonraker on another port (no risk to the vendor's)

1. Copy the vendor's Moonraker source to user data.
2. Give it its own config: `port: 7126`, its own data path, a **copy** of the database (so it doesn't re-parse every G-code file), Klipper's socket.
3. Start it only while the printer is idle: `( <python> <copy>/moonraker.py -d <data> -c <conf> & echo $! > pid )` (BusyBox has no `nohup`).
4. Test, then stop it (`kill $(cat pid)`) and remove the copy.

It runs the vendor's exact Moonraker with your component and touches nothing of theirs.

### 6.4 On a real print (the owner starts it)

- [ ] *Print started* (render), *Pre-print calibrations complete* (what ran, how long), *First layer started*, *Layer complete*, 25/50/75 %, status reports
- [ ] *Print complete* with a **current** camera picture and the render; *Print cancelled* from a cancel
- [ ] *Bed cooled* after the print
- [ ] time left and ETA plausible, the default method the one on the printer's screen (§4.4.1); layer numbers match the file
- [ ] the vendor's own features still work (timelapse video, cloud view, live view)

## 7. install.py

The one command, over SSH, for printers whose Moonraker came with the firmware (no pip needed):

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

What it detects and does:
- finds the running Moonraker from `/proc` (several: `--pid <pid>`): its Python, components folder (flat or packaged), `moonraker.conf`, data path, restart method;
- checks Python ≥ 3.7, `job_state`, Jinja2 ≥ 3.0; refuses and names what's missing; never adds, upgrades or removes a package;
- gets the wheel from PyPI (sha256-checked) or `--wheel <file>`; unpacks into `pushraker-install/lib` next to the data folder, atomically;
- has the package write the component file and `[pushraker]` (`moonraker.conf` backed up as `moonraker.conf.bak-pushraker`);
- restarts Moonraker (never while printing), waits for Pushraker to load, **rolls back** if it doesn't, prints the page URL.

The `install.py` at the top of the repository runs the same installer. It
is the address that versions up to 0.4.8 give to update, so it has to
stay there, on main.

Flags: `--uninstall` (`--purge`: the settings, secrets, history, plugins and logs too), `--version <x>`, `--wheel <file>`, `--name <printer name>`, `--install-dir <dir>`, `--klipper` (adds the print-end snapshot macro file and its `[include]`), `--no-restart`, `--pid <pid>`.

Safety rules it keeps:
- [ ] a **marker file** in its folder: it never deletes a folder without one, and refuses a non-empty folder without one;
- [ ] restarts only the init script or unit that names this Moonraker's script or config (else `/server/restart`);
- [ ] `--uninstall` works with Moonraker down, from the paths the marker recorded, and never acts on a different Moonraker.

Testing an unreleased build:

```sh
python3 -m pip wheel --no-deps -w dist .                       # on your machine
scp dist/pushraker-<version>-py3-none-any.whl install/install.py <user>@<printer>:<staging dir>/
ssh <user>@<printer> 'python3 <staging dir>/install.py --wheel <staging dir>/pushraker-<version>-py3-none-any.whl'
```

## 8. Known traps

| Symptom | Cause | Fix |
|---|---|---|
| ETAs or log times an hour off | the printer's clock or zone differs from the user's | the page's **Time zone** setting; convert vendor log times when reporting |
| "Unknown" slicer, no render or estimate | old Moonraker's metadata doesn't parse the Orca family | `gmeta.py`/`thumbs.py` read the file (already on) |
| a restored backup's links open the old printer | UI link restored from another model | restore keeps this printer's UI link and camera when the backup's "from" model differs |
| Web UI button opens Moonraker's API | the page was served by Moonraker; its port isn't the web UI's | Fill in offers the harness's or the discovered web pages, never `:7125` |
| no camera picture, the camera "works in the browser" | WebRTC-only camera: no HTTP snapshot | a harness `snapshot()` (§5.5) |
| the vendor's live page is white for ~45 s | it waits for full ICE gathering before connecting (a STUN server) | not Pushraker's; tell the user to wait or reload |
| Pushraker gone after a firmware update | the firmware area (component file, `moonraker.conf`) is reset | re-run the install command; settings survive in user data |
| a tool refuses a write in the firmware area | your permission system | stage the files, the owner runs install.py |
| *Bed cooled* missing after an update | a Moonraker restart while the bed was hot | resumed at Klippy ready from Moonraker's job history |
| moonraker.log tracebacks "Command (ss -ltn) failed" | Moonraker's webcam `convert_local` needs `ss` | Pushraker converts local addresses itself |
| a camera choice that never gives a picture | an iframe webcam or a dead snapshot URL | not offered unless already chosen |
| Klipper: "Existing command 'PRINT_END' not found in gcode_macro rename" | the owner deleted or renamed a macro that Pushraker wraps (§1.3) | Pushraker mends it by itself when it runs (`_wraps_heal`); by hand: delete `[include pushraker_wrap.con?]` from printer.cfg |
| `PRINT_END` / `END_PRINT` gone from Mainsail's macro list; a second `print_end` in Fluidd's | the wrappers (§1.3): Klipper reports settings by lower-case section name, so macro and wrapper are one entry there, with the wrapper's `rename_existing`, and Mainsail leaves out every macro whose entry has one | harmless; type the command in the console, or hide Fluidd's second entry in its macro settings |
| a camera frame shows a person | test captures | keep frames local, delete them, never commit or publish |

## 9. Done checklist

- [ ] Survey saved; decisions from §4 written down
- [ ] Harness (if any): `matches`, only the needed hooks, a test with the vendor's object list
- [ ] All test suites pass; page JS checks
- [ ] `check_deps.py` passes on the printer's own Python
- [ ] Installed with install.py (or pip); Moonraker log clean; `GET /server/pushraker/status` answers; the page loads; Send Test arrives with a picture and the right Web UI / Live Camera links
- [ ] A real print: the list in §6.4
- [ ] Docs: `docs/printers/<printer>.md`, installation.md, printers.md (Features by printer) and the README's lists
- [ ] Change log handed over: every change on the printer and how to undo it

## 10. Worked example: the Creality Hi

| Topic | Found | Done |
|---|---|---|
| Moonraker | 1.0.5-era flat layout in the firmware (`/usr/share/moonraker`), data in `/mnt/UDISK/printer_data`, procd init script | `compat.py`; install.py edits the firmware's `moonraker.conf` (backed up), code in `/mnt/UDISK/pushraker-install` |
| Python | 3.9, Pillow 8.2, no pip, no curl | `urllib` everywhere but in the senders |
| Harness | objects `box`, `filament_rack` | `harnesses/creality/` |
| Layers | `virtual_sdcard.layer`/`layer_count` (counted at layer markers); `layer_count` 0 for Orca files | generic `adjust_status`; total from the file (`gmeta`) |
| Camera | USB UVC camera encoding H.264; `cam_app` sends every frame to up to 6 clients of `/var/run/h264_uds`; live page on `:8000` (WebRTC) | `snapshot()` reads one keyframe from the socket (≤ 2.5 s), decodes with the firmware's ffmpeg; fallback: Creality's `capture`, with its timelapse file restored unless that would cut Creality's own frame; stream `":8000/"` for Live Camera |
| Calibrations | `START_PRINT` meshes the bed on Fluidd-started prints | generic pre-print watch |
| Web UI | Fluidd on 4408; port 80 is Creality's own service (404 at `/`) | `web_page = "http://{host}:4408/"` |
| Model | hostname "Creality Hi-A1B2"; model code in `system_config.json` | `model()` |
| Hooks | no print hooks | *Print complete* / *Cancelled* from the job event |


<a id="bambu-lab"></a>
## 11. Bambu Lab

Everything above assumes Moonraker. Bambu Lab printers have no Moonraker
and nothing can be installed on them, so they get two layers instead of
one: the **Bambu connector** (`harnesses/bambu/`: how Pushraker talks to
any Bambu printer) and a **harness** per model group, as for Klipper
printers. The Elegoo Centauri printers are done the same way
(`harnesses/elegoo/`; its `NOTICE.md` says where each fact is from and
what isn't known; `tests/fake_elegoo.py` plays the printers).
Printers that run Marlin too (§13), and Prusa's (§14).

### 11.1 The design: make it look like Moonraker

`harnesses/bambu/client.py`'s `BambuClient` has `MoonrakerClient`'s
interface (`call()`, `download()`, `notify`, `remote`, `connected`,
`on_connect`, `on_disconnect`, `last_error`, `start()`, `close()`). The
Moonraker connector's `Shim` (Moonraker's server API for the component)
then runs on it unchanged, and so does the component. The connector:

- answers the Moonraker RPCs the Shim makes (`printer.info`,
  `printer.objects.list/query/subscribe`, `server.history.*`,
  `server.files.metadata`, `server.job_queue.status`, `server.config`,
  `server.webcams.list`); anything else raises the Moonraker connector's
  own `RpcError` (the Shim catches that class, not a look-alike: import it,
  `moonraker.py`)
- translates the printer's state into the Klipper objects the component
  reads: `webhooks`, `print_stats` (state, filename, durations,
  filament_used, message, info.current_layer/total_layer),
  `virtual_sdcard`, `display_status`, `idle_timeout`, `extruder`,
  `heater_bed`, `fan`, `toolhead` (only `estimated_print_time`, a clock),
  `filament_switch_sensor filament`
- adds an object with everything the printer reported, unchanged (`bambu`:
  templates reach it as `printer.bambu.*`), and a marker object the
  harnesses match on (`bambu_model <key>`)
- pushes changes as `notify_status_update` (only what changed; the
  durations only with another change)
- reports the printer's coded faults as `notify_exception_notification`
  with `display` (the code as the maker writes it; `format_code` uses it),
  `message` (the maker's text) and `level` (2 = error, 1 = warning)
- keeps print jobs itself (`server.history`), from the printer's state
- serves the job's file for `download()` (the Shim copies it for the
  component's file reading: upcoming pauses, objects) and its thumbnail
- never sends the printer anything but requests for its status, unless a
  person asked for a specific action or turned on a setting that needs one
  (**Turn on light for pictures**, §5.10)

What every Bambu printer has is the connector's `BambuPrinter`
(`harnesses/bambu/printer.py`): `klipper = False` (the page leaves out
macros, the Klipper console, the Mainsail link and HelixScreen),
`mmu_units()` (the AMS), `pause_reason()`, `fault_there()` (whether a
fault is still reported: Repeat until dealt with ends when it isn't),
`print_ids()` (the printer's own ids for its print: whether it is still the
same print after a restart, `pushraker/whichprint.py`),
`print_time_known()` (False for a print seen only in part: its print time
isn't told), `fault_row()` (an AMS spool
taken over), `mmu_humidity()` with `humidity_object` (how damp each AMS is, for MMU
humidity high), `own_dryers()` (an AMS that dries filament, for Drying
done: the adapters of `pushraker/dryers.py`), `own_spools()` (what the AMS says is left, for Not enough
filament and Spool running low: `spools.py`, the shape in
`printers.Printer`) and `spool_notes()` (what the two need, for their rows
on the page), `cameras()`/`snapshot()` (port 6000), `time_methods`/
`left_seconds()`, `mmu_word = "AMS"`. A model with no harness gets it as
is (the connector's `FALLBACK`, `printers.detect`). A harness
(`harnesses/bambu_a1/`) subclasses it for what its models add or change:
`matches()`, names, `prep_minutes`, `ams_name`.

### 11.2 Bambu Lab's local API (checked on an A1 mini, firmware 01.03.30)

| What | How |
|---|---|
| Status | MQTT over TLS on 8883, user `bblp`, password the LAN access code; subscribe `device/<serial>/report`. The A1/P1 send a full status only when asked (`{"pushing": {"command": "pushall"}}` on `device/<serial>/request`), then only what changed: merge. Ask again every few minutes. The printer also answers every command there, whoever sent it, as `print` with that `command` and its fields (`project_file` has a `cfg` of the slicer's): only `push_status`, or no `command`, is its status. |
| Serial number | The TLS certificate on 8883 is issued by "BBL CA" to the serial number: read without logging in (`scan.probe_bambu`). Its first three characters are the model (`protocol.MODELS`). |
| TLS | Cap at TLS 1.2: a TLS 1.3 hello with a post-quantum key share (Python 3.14's OpenSSL) didn't fit through a WireGuard tunnel. The certificate isn't checked (Bambu's CA, CN = serial). |
| State | `print.gcode_state`: IDLE, PREPARE, RUNNING, PAUSE, FINISH, FAILED. A cancel is FAILED with `print_error` 0x0300400C ("The task was canceled"), cleared a few seconds later. After a power cycle, FAILED becomes IDLE. |
| Stage | `print.stg_cur` (`protocol.STAGES`; set by Bambu's own G-code, `M1002 gcode_claim_action : <n>`): 2 heatbed preheating, 4 changing filament, 3 vibration compensation, 14 cleaning nozzle, 54 waiting for the bed, 1 bed levelling, 8 extrusion calibration, 0 printing, 6 paused for a runout, 22 unloading, 255 idle. A pause from the screen kept stage 0. |
| Errors | `print.hms`: a list of {attr, code}; the code `HMS_<attr hex>_<code hex>` in groups of 4; severity = code >> 16 (1 fatal, 2 serious, 3 common, 4 info). `print.print_error`: one number, written `XXXX_XXXX`. Texts: `hms_en.json.gz` (ha-bambulab, MIT), some of them for certain models only. Not errors: 0300_8001, paused by the user, and 0300_8013, paused by the file (`protocol.PAUSE_ERRORS`; on an H2S 0300_8001 is the file's, by Bambuddy: `pause_errors` in its harness). |
| Runout with a matching spool | `HMS_1200_2300_0003_0001` ("…filament has run out. Purging the old filament…") then `…_0003_0002` ("…automatically switched to the slot with the same filament"): no pause. 12 is an AMS Lite, 07 an AMS, 18 an AMS HT; then the unit, and the slot. Runout at the end-of-print unload: `HMS_1200_2200_0003_0001`, no pause either. |
| Failed load | `print_error` 0x12008006 ("Unable to feed filament into the extruder…"), PAUSE. |
| AMS | `print.ams.ams[].tray[]`: `tray_type`, `tray_color` (RRGGBBAA), `remain` (% of `tray_weight` grams, whole numbers, only with RFID spools: `tag_uid` not all zeros; others say 100, 0 or -1, and 0 with a tag means not measured), `remain_g` (newer firmware: grams), `tray_now` (255 = none; else unit × 4 + tray). Newer models: `device.extruder.info[].snow` for each nozzle, unit × 256 + tray (65535 = none; units 254 and 255 the spool holders, listed in `vir_slot`), and `tray_now` is only the tray (Bambu Studio, Bambuddy; not seen on a printer here). `device.extruder.state`, bits 4 to 7: the nozzle in use, 15 while they switch. A BMCU reports itself as an AMS Lite. `hw_switch_state`: the toolhead's filament sensor. |
| AMS amounts (from Bambu Studio's source, not seen on a printer) | Good only with "Update remaining capacity" on: `home_flag` bit 7, `cfg` bit 17 on newer firmware. A unit's `info` (hex), bits 30 and 31: 1 accurate, 0 a coarse estimate; Bambu Studio compares only accurate ones with a print's need, 5 % either way. `state` bits 5 to 7: still being read. |
| Which slot a print uses | `ams_mapping` in the `project_file` command that starts it, repeated once on the report topic: by slicer filament, unit × 4 + tray, -1 unused, 16 to 23 an AMS HT. Newer firmware also has `mapping` in the status: unit × 256 + tray, 65535 unused. |
| Job file | Implicit FTPS on 990 (`bblp` + access code; data connections reuse the control connection's TLS session). The job is `print.gcode_file` (e.g. `Cube.gcode.3mf`) at the SD card's top level; `/cache` holds plate G-code. A `.gcode.3mf` has `Metadata/plate_N.gcode`, `plate_N.png`, `slice_info.config` (prediction, weight, filament used per slot, objects). |
| G-code | Layers: `; CHANGE_LAYER`; the slicer's pause: `M400 U1`. Machine start/end G-code is baked into each file by the slicer (no macros on the printer). |
| Camera | A1/P1: TLS on 6000, an 80-byte login (`bblp` + access code), then JPEG frames behind a 16-byte header (about 1680×1080 on the A1 mini). X1/H2/P2S: RTSPS on 322 when LAN liveview is on. |
| Light | `{"system": {"command": "ledctrl", "led_node": "chamber_light", "led_mode": "on"/"off", ...}}`: answered with `result: success`, reported back in `lights_report` within 2 s (seen on an A1 mini, sent by Bambu Studio). The answers go to everybody who listens. The H2 series also reports `chamber_light2`. Pushraker sends it for **Turn on light for pictures** (`client.set_light`); not yet tried on a printer, nor whether firmware with authorization control takes it without Developer Mode (owners report that it does). |
| Ports open | 990, 6000, 8883 (21, 80, 322, 1883, 2021 closed on the A1 mini). Discovery: SSDP on UDP 2021 (not tested). |

### 11.3 Adding another Bambu model

1. Get **Download diagnostics** from one, taken after the steps in
   [Adding support for your printer](adding-support.md) with debug
   logging on (`harnesses/bambu/diagnostics.py`):

   | File | Holds | Answers |
   |---|---|---|
   | `state.json` | its full status, model and family as Pushraker read them, firmware versions, jobs seen | the status fields, AMS kind, chamber sensor |
   | `mqtt.jsonl` | a minute of live messages, with times; the `get_version` reply (every module, its `hw_ver` and firmware) | the model code (`protocol.MODELS`), toolheads, AMS units |
   | `announce.txt` | the printer's network announcement (`DevModel.bambu.com`, the model code) | `protocol.MODELS` when `get_version` doesn't name it |
   | `ports.txt` | which ports answer: 8883, 990, 6000 (A1/P1 camera), 322 (RTSP camera) | which camera |
   | `sdcard.txt` | the SD card's file list | |
   | `job/` | the last job's metadata, objects and its G-code (whole, or start, changes and end) | stages (`M1002 gcode_claim_action`), pauses (`M400 U1`), the machine end G-code |
   | `standalone-logs/` | Pushraker's log; with debug logging on, every MQTT message during the steps (§3.3) | each event as it happened |

2. Copy `harnesses/bambu_a1/` to `harnesses/bambu_<family>/`: its
   `match` (`bambu_model <key>`, keys in `protocol.MODELS`), its camera
   (RTSP for X1/H2: a `stream` URL in `cameras()`; a picture through an
   RTSP grab), `prep_minutes`, a chamber sensor where it has one (map
   `chamber_temper` in the connector's status, then `chamber_sensor`).
3. `tests/test_bambu.py` replays a recording against a stand-in printer:
   record one of the new model and add it as a fixture.

<a id="anycubic"></a>
### 11.4 Anycubic Kobra (experimental)

The **Anycubic connector** (`harnesses/anycubic/`) is built the same way
as the Bambu one: `AnycubicClient` looks like Moonraker to the component,
and a harness per model group (`anycubic_kobra3`, `anycubic_kobra_s1`,
`anycubic_kobra4`) runs on it. Nobody has tried it on a printer:
`harnesses/anycubic/NOTICE.md` says which public source each fact is
from, where the sources differ, and every request that is sent.
`tests/anycubic_printer.py` is a stand-in printer that speaks the
protocol by those sources. A Kobra with Rinkhals has Moonraker and doesn't
use this connector.

## 12. Adding your harness to Pushraker

A harness is a folder: `harness.json` and its Python (§5). Three ways to
use it:

1. **From a repository:** put the folder in a GitHub repository. Then
   Pushraker › Plugins and harnesses › **Third-party plugins**: paste the repository's
   URL, and **Add**.
2. **From a file:** zip the folder. Then Pushraker › Plugins and harnesses ›
   **Third-party plugins** › **Upload**, and choose the .zip.
3. **In Pushraker itself:** submit it to the Pushraker project: a pull
   request adding `harnesses/<id>/` (§9's checklist), or a
   [printer support issue](https://github.com/noon92/pushraker/issues/new?template=issue.yml)
   with the files attached. Every Pushraker user then gets it.

The first two are at your own risk: Pushraker can't check a harness it
didn't ship, and says so before adding it.

## 13. Marlin

`harnesses/marlin/` is the connector, `harnesses/marlin_generic/` the one
harness: any printer that runs Marlin. As with Bambu Lab (§11.1), the client
has `MoonrakerClient`'s interface, so the Shim and the component run on it
unchanged; `octoprint.py` asks and listens, `base.py` has the print job and
the Klipper-style status, `lines.py` what Marlin writes on its serial port.

### 13.1 How the printer is reached

Marlin has no network of its own, only a serial port, and one program can
use it at a time. OctoPrint holds it. Its push socket (`/sockjs/websocket`)
gives the state, the job, temperatures, the terminal's lines and OctoPrint's
events; REST gives the file, the record of its last print and the webcam. A
read-only key is enough (`STATUS`, `MONITOR_TERMINAL`, `FILES_LIST`,
`FILES_DOWNLOAD`, `SETTINGS_READ`). How a print ended comes from OctoPrint's
event, or, when nobody watched, from the file's record; a print with neither
is told as an error, never as complete. No redirect is followed with the key
or the login.

The serial port itself isn't used, neither over USB nor over
a Wi-Fi module (ESP3D, ESP-Link): opening a USB port restarts many boards, and
questions to a printer that waits for somebody fill its receive buffer.
Pushraker never sends anything to ports 23 and 2323, where such a module has
the printer's serial port, for any kind of printer (`scan.SERIAL_PORTS`).

### 13.2 What differs between Marlins

- Host actions (`//action:paused`, `prompt_begin`) are off by default in
  many vendors' builds; `Cap:HOST_ACTION_COMMANDS` in M115 says which it is.
- M115's `Cap:` lines and the automatic reports each
  depend on the build: nothing may rely on one.
- A filament change (M600, a runout) says `echo:busy: paused for user` every
  two seconds while it waits. OctoPrint doesn't know it is paused then unless
  the firmware has host actions; the connector does.

### 13.3 A harness for one model

Get the diagnostics file (`docs/printers/marlin.md` says how):
`firmware.json` has `MACHINE_TYPE` and the capabilities, `recent.jsonl` and
`recording.jsonl` the lines. Subclass `MarlinPrinter` for what the model
adds (its name, `maintenance_url`, `prep_minutes`); model-specific things
never go into the connector. `tests/test_marlin.py` replays recordings of
OctoPrint 1.11.8 and 2.0.3 on a real Marlin: add one of the new model.

## 14. Prusa

`harnesses/prusa/` is the connector, for Prusa's printers with a network
connection of their own (Buddy firmware), over PrusaLink, the web server in
the printer. `prusa_coreone`, `prusa_mk4`, `prusa_xl` and `prusa_mini` are the
harnesses. **Experimental: written from Prusa's source, not yet tried on a
printer;** `harnesses/prusa/NOTICE.md` says which file each fact is from.

- **Asked:** `GET /api/v1/status` every 3 seconds during a print, every 10
  otherwise; a few other paths once for each connection or print
  (`client.GETS`). Never another method, never the print's file: the web
  server is small, and the printer is printing.
- **The login** is HTTP Digest without qop, user `maker`. It is only answered
  when the challenge is exactly PrusaLink's. Half of the nonce is new after
  each start of the printer: that is how a power cut is told from a network
  that went away (`client._booted`).
- **A print** is known by the printer's own job number. `FINISHED` and
  `STOPPED` come without it, and are gone when somebody leaves that screen: a
  print whose end wasn't seen is told as an error that says so, never as
  complete.
- **`ATTENTION`** is all the printer says when it wants somebody, whatever the
  reason. It is told as a Warning, not as a pause or an error, and no reason is
  made up. The print's state stays as it was.
- **The next pause:** `filament_change_in` (seconds). `Printer.pause_by_time`
  and `pause_ahead()` make **Upcoming pause** go by it, for any printer that
  says a time and has no layers.
- **Models:** `/api/version` has the model from firmware 6.5 on
  (`protocol.MODELS`; the scan has the same list). Before that the owner
  chooses the harness.
- **Tests:** `tests/prusa_printer.py` is a stand-in printer. `tests/test_prusa.py
  path/to/recording.jsonl` replays a recording of the test kit for Prusa owners
  and prints what Pushraker would have sent at each step.
