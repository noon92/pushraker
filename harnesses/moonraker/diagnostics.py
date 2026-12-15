# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Diagnostics (Pushraker › About › Download diagnostics): everything a
developer needs to fix a problem or write a harness for this printer, in
one .zip, read over Moonraker's API (the same on the printer and off it).

In it:
- README.txt: what is in it and what was removed.
- pushraker.json: what pushraker made of the printer (harness, plugins,
  MMUs, notifications it can't send here), from the component.
- state/: Moonraker's and Klipper's answers: versions, every Klipper
  object and its values, webcams, the job history, the console's recent
  lines, the update manager, system info.
- logs/: every log Moonraker lists (Klipper's, Moonraker's and others),
  the older rotated ones too (unzipped), newest first, up to LOGS_MAX.
- config/: the configuration files (.cfg, .conf, .json...), without any
  file named like a secrets file; passwords, tokens and keys in them are
  replaced with <removed>.
- gcode/: the last printed file (whole up to GCODE_MAX, else its start,
  its filament and tool change lines and its end) and its metadata.
- api-check.txt: which parts of Moonraker's API pushraker can use here
  (api_check.py; it changes nothing on the printer).

Everything text is scrubbed of IP and MAC addresses and Wi-Fi names (as
far as they can be recognised). Names of files, printers and people in
logs and settings stay."""

from __future__ import annotations

import datetime
import gzip
import io
import json
import os
import re
import shutil
import tempfile
import urllib.parse
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

from pushraker.scrub import literals_from, scrub_text

LOGS_MAX = 150 * 1024 * 1024        # logs, uncompressed
GCODE_MAX = 40 * 1024 * 1024        # the last file, whole, up to this
FILE_MAX = 60 * 1024 * 1024         # any one download
CONFIG_EXT = (".cfg", ".conf", ".json", ".ini", ".txt", ".yaml", ".yml")
STATE = ("/server/info", "/printer/info", "/printer/objects/list",
         "/server/webcams/list", "/server/history/list?limit=50",
         "/machine/system_info", "/machine/proc_stats",
         "/server/database/list", "/server/spoolman/status",
         "/machine/update/status", "/server/gcode_store?count=1000",
         "/server/config")

CHANGE_LINE = re.compile(
    r"(?i)^\s*(T\d+\b|M600\b|M6\d\d\b|M0\b|M1\b|M25\b|PAUSE\b|RESUME\b|"
    r"MMU_|_MMU|BOX_|AFC_|ACE_|SET_PRINT_STATS_INFO|CHANGE_FILAMENT|"
    r"FILAMENT_|;\s*(CP TOOLCHANGE|TOOLCHANGE|FILAMENT_CHANGE|"
    r"filament change|MMU))")

README = """pushraker diagnostics
Made {made} by pushraker {version}, for {printer}.

What's in it
- pushraker.json: what pushraker made of this printer.
- state/: Moonraker's and Klipper's answers (versions, every Klipper
  object and its values, webcams, job history, recent console lines,
  updates, system info).
- logs/: every log the printer keeps, older ones included.
- config/: the printer's configuration files.
- gcode/: the last file printed{gcode_note}, and its details.
- api-check.txt: which parts of Moonraker's API pushraker can use here.

Removed: passwords, keys, tokens, IP and MAC addresses, e-mail
addresses, phone numbers, card and bank account numbers, notification
addresses, self-hosted server names, Wi-Fi and host names, user names in
folder paths, and any file named like a secrets file.

It may still contain identifying information. Use caution when sharing
it.
{notes}"""


def redact(text: str, literals: List[str] = ()) -> str:
    """A config file: secrets, addresses and anything else private out
    (pushraker.scrub)."""
    return scrub_text(text, literals)


def scrub(text: str, literals: List[str] = (),
          progress: Optional[Callable[[int], None]] = None) -> str:
    """Any text going into the package (pushraker.scrub)."""
    return scrub_text(text, literals, progress)


def _text_size(path: str) -> int:
    """About how much text a file holds (a .gz: its unpacked size)."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if f.read(2) == b"\x1f\x8b":
                f.seek(-4, os.SEEK_END)
                size = int.from_bytes(f.read(4), "little") or size * 6
        return size
    except OSError:
        return 0


async def collect(client: Any, extra: Dict[str, Any], version: str,
                  printer: str, run_in_thread: Callable[..., Any],
                  progress: Optional[Callable[..., None]] = None,
                  ) -> Tuple[str, bytes]:
    """(file name, the .zip). `client`: the connector's MoonrakerClient;
    `extra`: pushraker.json; `run_in_thread`: the work that isn't I/O
    (unzipping, scrubbing, zipping) at the lowest priority; `progress`:
    told how far along it is (0 to 100) and the stage, "gathering" then
    "anonymizing" (the page's progress bar)."""
    tmp = tempfile.mkdtemp(prefix="pushraker-diag-")
    notes: List[str] = []

    def at(pct: float, stage: str = "gathering") -> None:
        if progress:
            progress(int(pct), stage)
    try:
        at(2)
        state: Dict[str, Any] = {}
        for path in STATE:
            try:
                state[path] = await client.http_json("GET", path)
            except Exception as e:
                state[path] = f"({type(e).__name__}: {e})"
        try:
            objs = state["/printer/objects/list"]["objects"]
            q = "&".join(urllib.parse.quote(o) for o in objs)
            state["/printer/objects/query (every object)"] = \
                await client.http_json("GET", "/printer/objects/query?" + q)
        except Exception as e:
            state["/printer/objects/query (every object)"] = f"({e})"
        at(10)
        # Logs, newest first, up to LOGS_MAX
        logs: List[Tuple[str, str]] = []
        try:
            files = await client.http_json("GET",
                                           "/server/files/list?root=logs")
            total = 0
            ordered = sorted(files or [], key=lambda x: -float(
                x.get("modified") or 0))
            for i, f in enumerate(ordered):
                at(10 + 45 * i / max(1, len(ordered)))
                size = int(f.get("size") or 0)
                if total + size > LOGS_MAX:
                    notes.append(f"Left out (over the size limit): "
                                 f"logs/{f['path']}")
                    continue
                dest = os.path.join(tmp, f"log{len(logs)}")
                if await client.download(
                        "/server/files/logs/" + urllib.parse.quote(
                            f["path"]), dest, FILE_MAX):
                    total += size
                    logs.append((f["path"], dest))
        except Exception as e:
            notes.append(f"Logs: {type(e).__name__}: {e}")
        at(55)
        # Config files (never one named like a secrets file)
        configs: List[Tuple[str, str]] = []
        try:
            files = await client.http_json("GET",
                                           "/server/files/list?root=config")
            for i, f in enumerate(files or []):
                at(55 + 20 * i / max(1, len(files)))
                p = str(f.get("path") or "")
                base = os.path.basename(p).lower()
                if "secret" in base or base.startswith(".") or \
                        not base.endswith(CONFIG_EXT) or \
                        int(f.get("size") or 0) > 4 * 1024 * 1024:
                    continue
                dest = os.path.join(tmp, f"cfg{len(configs)}")
                if await client.download(
                        "/server/files/config/" + urllib.parse.quote(p),
                        dest, FILE_MAX):
                    configs.append((p, dest))
        except Exception as e:
            notes.append(f"Configuration: {type(e).__name__}: {e}")
        at(75)
        # The last file printed
        gcode: Optional[Tuple[str, str, Any]] = None
        try:
            jobs = (state.get("/server/history/list?limit=50") or {}) \
                .get("jobs") or []
            name = next((j.get("filename") for j in jobs
                         if j.get("filename")), "")
            if name:
                meta = await client.http_json(
                    "GET", "/server/files/metadata?filename="
                    + urllib.parse.quote(name))
                dest = os.path.join(tmp, "gcode")
                ok = await client.download(
                    "/server/files/gcodes/" + urllib.parse.quote(name),
                    dest, FILE_MAX * 4)
                gcode = (name, dest if ok else "", meta)
        except Exception as e:
            notes.append(f"Last printed file: {type(e).__name__}: {e}")
        at(85)
        api = await run_in_thread(_api_check, client.url, client.headers())
        at(100)
        made = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M")
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", printer).strip("-") \
            or "printer"
        at(0, "anonymizing")
        data = await run_in_thread(_zip, state, logs, configs, gcode, api,
                                   extra, notes, made, version, printer,
                                   lambda pct: at(pct, "anonymizing"))
        at(100, "anonymizing")
        return f"pushraker-diagnostics-{name}-{stamp}.zip", data
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _api_check(url: str, headers: Dict[str, str]) -> str:
    from . import api_check as ac
    parts = urllib.parse.urlsplit(url)
    ac.QUIET = True
    ac.EXTRA_HEADERS = dict(headers or {})
    ac.lines.clear()
    ac.results.clear()
    try:
        ac.run(parts.hostname or "127.0.0.1", parts.port or 80,
               parts.hostname in ("127.0.0.1", "localhost"),
               lambda q: False)     # never the console line: no changes
    except Exception as e:
        ac.lines.append(f"(stopped: {type(e).__name__}: {e})")
    bad = [n for n, ok in ac.results if ok is False]
    ac.lines.append("")
    ac.lines.append("Result: " + ("everything pushraker needs works." if not
                                  bad else f"{len(bad)} problem(s): "
                                  + "; ".join(bad)))
    return "\n".join(ac.lines) + "\n"


def _read(path: str, name: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    if name.endswith(".gz") or raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError:
            pass
    return raw.decode("utf-8", "replace")


def _gcode_text(path: str) -> Tuple[str, bool]:
    """The whole file up to GCODE_MAX, else its start, its change lines and
    its end; True when whole."""
    size = os.path.getsize(path)
    if size <= GCODE_MAX:
        return _read(path, ""), True
    lines = []
    with open(path, "rb") as f:
        for n, line in enumerate(f, 1):
            text = line.decode("utf-8", "replace")
            if n <= 2000 or CHANGE_LINE.match(text):
                lines.append(f"{n}: {text}")
    with open(path, "rb") as f:
        f.seek(max(0, size - 2 * 1024 * 1024))
        tail = f.read().decode("utf-8", "replace")
    return "".join(lines) + "\n; ----- the last 2 MB -----\n" + tail, False


def _zip(state: Dict[str, Any], logs: List[Tuple[str, str]],
         configs: List[Tuple[str, str]], gcode: Any, api: str,
         extra: Dict[str, Any], notes: List[str], made: str, version: str,
         printer: str, say: Optional[Callable[[int], None]] = None) -> bytes:
    literals = literals_from(state)
    buf = io.BytesIO()
    gcode_note = ""
    # Progress by how much text is anonymized, of about how much there is
    states = {path: json.dumps(value, indent=1, default=str)
              for path, value in state.items()}
    total = max(1, sum(len(t) for t in states.values())
                + sum(_text_size(p) for _, p in logs + configs)
                + (min(_text_size(gcode[1]), GCODE_MAX)
                   if gcode and gcode[1] else 0))
    done = [0]

    def moved(n: int) -> None:
        if say:
            say(min(99, int(100 * (done[0] + n) / total)))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=6) as z:
        def put(name: str, text: str) -> None:
            z.writestr(name, scrub(text, literals, moved))
            done[0] += len(text)
            moved(0)
        for path, text in states.items():
            fname = re.sub(r"[^A-Za-z0-9._-]+", "_", path.strip("/"))[:80]
            put(f"state/{fname}.json", text)
        put("pushraker.json", json.dumps(extra, indent=1, default=str))
        for name, path in logs:
            put("logs/" + re.sub(r"\.gz$", "", name), _read(path, name))
        for name, path in configs:
            put("config/" + name, _read(path, name))
        if gcode:
            fname, path, meta = gcode
            base = os.path.basename(fname)
            put(f"gcode/{base}.metadata.json", json.dumps(meta, indent=1,
                                                          default=str))
            if path:
                text, whole = _gcode_text(path)
                put(f"gcode/{base}" if whole else f"gcode/{base}.excerpt",
                    text)
                gcode_note = "" if whole else \
                    " (start, filament and tool changes, and end: too big " \
                    "to include whole)"
        put("api-check.txt", api)
        z.writestr("README.txt", README.format(
            made=made, version=version, printer=printer,
            gcode_note=gcode_note,
            notes=("\nNotes\n" + "\n".join("- " + n for n in notes) + "\n")
            if notes else ""))
    return buf.getvalue()
