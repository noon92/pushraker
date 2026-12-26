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

All text is scrubbed (pushraker.scrub), the names of the files in it too;
what is written as JSON, value by value before it's written. Names of
files, printers and people in logs and settings stay."""

from __future__ import annotations

import datetime
import gzip
import io
import json
import os
import re
import shutil
import tempfile
import time
import urllib.parse
import zipfile
import zlib
from typing import (Any, Callable, Dict, Iterator, List, Optional, Sequence,
                    Set, Tuple)

from pushraker import scrub as scrubbing
from pushraker.scrub import literals_from, scrub_text

LOGS_MAX = 150 * 1024 * 1024        # logs, uncompressed
LOG_DAYS = 3                        # logs: only the last this many days
_MONTHS = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}
# A log line's time, in the ways printers' logs write it
_LOG_TIME = re.compile(
    r"(?im)^[ \t\[]*(?:"
    r"(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})[ T_](?P<h>\d{2}):(?P<mi>\d{2})"
    r"|(?P<mo2>\d{1,2})/(?P<d2>\d{1,2})/(?P<y2>\d{2,4})[ ,]+(?P<h2>\d{2}):"
    r"(?P<mi2>\d{2})"
    r"|(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec) +"
    r"(?P<d3>\d{1,2}) (?P<h3>\d{2}):(?P<mi3>\d{2})"
    r"|(?P<unix>1[6-9]\d{8})(?:\.\d+)?[\],\s])"
    # Klipper's log dates only its starts: "Start printer at Tue Dec 15
    # 17:13:53 2026"
    r"|Start printer at \w{3} (?P<mon4>\w{3}) +(?P<d4>\d{1,2}) "
    r"(?P<h4>\d{2}):(?P<mi4>\d{2}):\d{2} (?P<y4>\d{4})")
GCODE_MAX = 40 * 1024 * 1024        # the last file, whole, up to this
FILE_MAX = 60 * 1024 * 1024         # any one download
# On the printer itself, pushraker runs inside Moonraker, on a small
# computer: far less gathered there (Moonraker kept responsive)
PRINTER_LOGS_MAX = 20 * 1024 * 1024
PRINTER_FILE_MAX = 10 * 1024 * 1024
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
- logs/: the printer's logs from the last 3 days (files not changed since
  then left out, and older lines cut from the rest).
- config/: the printer's configuration files.
- gcode/: the last file printed{gcode_note}, and its details.
- api-check.txt: which parts of Moonraker's API pushraker can use here.
- notification-history/: the notifications pushraker kept for this
  printer, including photos.

Removed: passwords, keys, tokens, IP and MAC addresses, e-mail
addresses, phone numbers, card and bank account numbers, notification
addresses, self-hosted server names, Wi-Fi and host names, serial numbers,
user names in folder paths, what a photo's file says besides the picture
(its place, camera and owner), and any file named like a secrets file.

It may still contain identifying information. Use caution when sharing
it.
{notes}"""


_STEP = 64 * 1024        # a log is searched this much at a time


def redact(text: str, literals: List[str] = ()) -> str:
    """A config file: secrets, addresses and anything else private out
    (pushraker.scrub)."""
    return scrub_text(text, literals)


def scrub(text: str, literals: List[str] = (),
          progress: Optional[Callable[[int], None]] = None) -> str:
    """Any text going into the package (pushraker.scrub)."""
    return scrub_text(text, literals, progress)


def as_json(value: Any, literals: Sequence[str] = ()) -> str:
    """JSON going into the package: its values scrubbed, then written.
    (With an older Pushraker, which can't: its text scrubbed.)"""
    data = getattr(scrubbing, "scrub_data", None)
    if data is None:
        return scrub(json.dumps(value, indent=1, default=str), literals)
    return json.dumps(data(value, literals), indent=1, default=str)


# A .json file up to this size is read as what it is (it takes several
# times its size in memory); a larger one is scrubbed as text
JSON_MAX = 1 << 20


def _config(name: str, text: str, literals: Sequence[str]) -> str:
    """A configuration file's text, scrubbed; as it was, when nothing in
    it is private."""
    data = getattr(scrubbing, "scrub_data", None)
    if data and name.lower().endswith(".json") and len(text) <= JSON_MAX:
        try:
            value = json.loads(text)
            clean = data(value, literals)
        except (ValueError, RecursionError):
            return redact(text, literals)       # (not JSON after all)
        return text if clean == value else \
            json.dumps(clean, indent=1, ensure_ascii=False)
    return redact(text, literals)


def _entry(folder: str, name: str, literals: Sequence[str],
           used: Set[str]) -> str:
    """A file's name in the package, scrubbed as its text is (a print
    called after the customer's e-mail address)."""
    named = getattr(scrubbing, "scrub_name", None)
    return f"{folder}/" + (named(name, literals, used) if named else name)


def _pieces(f: Any, size: int) -> Iterator[List[Any]]:
    """An open file's lines, about `size` at a time."""
    of = getattr(scrubbing, "pieces", None)
    if of is not None:
        yield from of(f, size)
        return
    while True:
        lines = f.readlines(size)
        if not lines:
            return
        yield lines


def _line_time(m: "re.Match[str]", now: float) -> Optional[float]:
    """A _LOG_TIME match as Unix time (local), or None."""
    g = m.groupdict()
    try:
        if g["unix"]:
            return float(g["unix"])
        if g["y"]:
            y, mo, d, h, mi = (int(g[k]) for k in ("y", "mo", "d", "h", "mi"))
        elif g["y2"]:
            y = int(g["y2"])
            y += 2000 if y < 100 else 0
            mo, d, h, mi = (int(g[k]) for k in ("mo2", "d2", "h2", "mi2"))
        elif g["mon"]:
            # No year (syslog): this year, or last year if that's ahead
            mo = _MONTHS[g["mon"].lower()]
            d, h, mi = int(g["d3"]), int(g["h3"]), int(g["mi3"])
            y = datetime.datetime.fromtimestamp(now).year
            t = datetime.datetime(y, mo, d, h, mi).timestamp()
            return t if t <= now + 86400 else datetime.datetime(
                y - 1, mo, d, h, mi).timestamp()
        else:
            mo = _MONTHS.get(g["mon4"].lower()[:3], 0)
            y, d, h, mi = (int(g[k]) for k in ("y4", "d4", "h4", "mi4"))
        return datetime.datetime(y, mo, d, h, mi).timestamp()
    except (ValueError, KeyError, OverflowError):
        return None


def recent(text: str, now: Optional[float] = None,
           days: float = LOG_DAYS) -> str:
    """A log's last `days` days: everything from the first line dated
    since then (logs are written in order; undated lines go with the
    dated line before them). With no line that recent, from the last
    dated line (Klipper dates only its starts); with no dated line at
    all, the whole text."""
    now = time.time() if now is None else now
    cutoff = now - days * 86400
    last = None
    # Searched a piece at a time, cut at line ends: megabytes of undated
    # lines (Klipper's log) searched in one go can't be interrupted, and
    # Moonraker waits for it
    pos, n = 0, len(text)
    while pos < n:
        end = text.find("\n", min(n, pos + _STEP), pos + 2 * _STEP)
        end = min(n, pos + 2 * _STEP) if end < 0 else end + 1
        for m in _LOG_TIME.finditer(text, pos, end):
            t = _line_time(m, now)
            if t is None:
                continue
            start = text.rfind("\n", 0, m.start()) + 1
            if t >= cutoff:
                return text[start:] if start else text
            last = start
        pos = end
    return text if last is None else text[last:]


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


# Streaming (21 Dec): a log is never read whole. Its text goes from the
# file into the zip a piece of whole lines at a time, scrubbed on the way;
# memory stays about PIECE however big the log is
PIECE = 1 << 20
# The end of a file's name here when its text starts in the middle of a
# line (only the last part of a long log): that line goes, as half of it
# can be the end of a password
TAIL = "-tail"


def _whole_lines(path: str, begin: int = 0) -> int:
    """The first line's start at `begin` or after it."""
    with open(path, "rb") as f:
        if begin:
            f.seek(begin - 1)
            if f.read(1) == b"\n":
                return begin
        elif not path.endswith(TAIL):
            return 0
        while True:
            piece = f.readline(PIECE)
            if not piece or piece.endswith(b"\n"):
                return f.tell()


def _plain(path: str, limit: int = FILE_MAX,
           moved: Optional[Callable[[int], None]] = None) -> str:
    """A downloaded log as plain text on disk: a .gz unpacked into a file
    next to it, a piece at a time; anything else as it is. Of what it
    unpacks to, at least its last `limit` bytes and never more than twice
    that on the way (a small .gz can hold hundreds of MB). moved(0):
    called at each piece (it raises to stop: Cancel, a print starting,
    memory)."""
    with open(path, "rb") as f:
        if f.read(2) != b"\x1f\x8b":
            return path
    out, before = path + ".txt", path + ".before"
    whole = False
    o = open(out, "wb")
    try:
        with gzip.open(path, "rb") as g:
            while True:
                piece = g.read(PIECE)
                if not piece:
                    break
                if o.tell() >= limit:
                    # (enough after it: what came before it goes)
                    o.close()
                    os.replace(out, before)
                    o = open(out, "wb")
                o.write(piece)
                if moved:
                    moved(0)
        whole = True
    except (OSError, EOFError, ValueError, zlib.error):
        # Not really gzip after all, or cut short: what unpacked, or the
        # file as it is
        pass
    finally:
        o.close()
    if os.path.exists(before):
        with open(before, "ab") as b, open(out, "rb") as f:
            shutil.copyfileobj(f, b, PIECE)
        os.replace(before, out)
        os.replace(out, out + TAIL)
        return out + TAIL
    return out if whole or os.path.getsize(out) else path


def _recent_from(path: str, begin: int = 0, now: Optional[float] = None,
                 days: float = LOG_DAYS) -> int:
    """Where, in bytes, a log's last `days` days start: recent()'s rules
    (the first line dated since then; with none, the last dated line; with
    no dated line, `begin`), found a line at a time, never the whole text
    in memory."""
    now = time.time() if now is None else now
    cutoff = now - days * 86400
    last = None
    off = begin
    with open(path, "rb") as f:
        f.seek(begin)
        while True:
            lines = f.readlines(PIECE)
            if not lines:
                break
            for ln in lines:
                m = _LOG_TIME.search(ln.decode("utf-8", "replace"))
                if m is not None:
                    t = _line_time(m, now)
                    if t is not None:
                        if t >= cutoff:
                            return off
                        last = off
                off += len(ln)
    return begin if last is None else last


def _stream_into(z: "zipfile.ZipFile", arc: str, path: str, begin: int,
                 end: Optional[int], literals: List[str],
                 moved: Optional[Callable[[int], None]] = None,
                 done: Optional[List[int]] = None) -> None:
    """Bytes begin to end (None: the end) of a text file into the zip as
    `arc`, scrubbed a piece of whole lines at a time."""
    info = zipfile.ZipInfo(arc, time.localtime()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    with open(path, "rb") as f, z.open(info, "w", force_zip64=True) as out:
        f.seek(begin)
        left = None if end is None else max(0, end - begin)
        for lines in _pieces(f, PIECE if left is None else min(PIECE, left)):
            if left == 0:
                break
            raw = b"".join(lines)
            if left is not None:
                raw = raw[:left]
                left -= len(raw)
            text = raw.decode("utf-8", "replace")
            out.write(scrub(text, literals, moved).encode("utf-8"))
            if done is not None:
                done[0] += len(raw)
            if moved:
                moved(0)


# The folder it works in (its name's start)
WORK = "pushraker-diag-"


def _sweep(folder: str) -> None:
    """Working folders left in `folder` (one run at a time: none is in
    use)."""
    for n in os.listdir(folder):
        if n.startswith(WORK):
            shutil.rmtree(os.path.join(folder, n), ignore_errors=True)


async def collect(client: Any, extra: Dict[str, Any], version: str,
                  printer: str, run_in_thread: Callable[..., Any],
                  progress: Optional[Callable[..., None]] = None,
                  out_path: str = "",
                  now: Optional[datetime.datetime] = None,
                  literals: Sequence[str] = ()
                  ) -> Tuple[str, Any]:
    """(file name, the .zip): with `out_path`, the .zip written there, a
    piece at a time, and that path given back (never all of it in memory);
    without, its bytes (an older caller). `client`: the connector's
    MoonrakerClient;
    `extra`: pushraker.json; `run_in_thread`: the work that isn't I/O
    (unzipping, scrubbing, zipping) at the lowest priority; `progress`:
    told how far along it is (0 to 100) and the stage, "gathering" then
    "anonymizing" (the page's progress bar); `now`: when it was asked for,
    in the settings' time zone (its name); `literals`: more to remove
    wherever it is (the settings' own names)."""
    on_printer = bool(extra.get("on_printer"))
    # (on a printer beside the .zip, on the disk Pushraker found the room
    # on: its /tmp is often memory. One left by a power cut goes first)
    beside = os.path.dirname(out_path) if on_printer and out_path else ""
    if beside:
        await run_in_thread(_sweep, beside)
    tmp = tempfile.mkdtemp(prefix=WORK, dir=beside or None)
    notes: List[str] = []
    logs_max = PRINTER_LOGS_MAX if on_printer else LOGS_MAX
    file_max = PRINTER_FILE_MAX if on_printer else FILE_MAX
    gcode_max = PRINTER_FILE_MAX if on_printer else FILE_MAX * 4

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
            files = [f for f in files or [] if not _not_a_log(f.get("path"))]
            total = 0
            since = time.time() - LOG_DAYS * 86400
            old = [f for f in files or []
                   if float(f.get("modified") or 0) < since]
            if old:
                notes.append(f"Left out: {len(old)} log files not changed in "
                             f"the last {LOG_DAYS} days")
            ordered = sorted((f for f in files or []
                              if float(f.get("modified") or 0) >= since),
                             key=lambda x: -float(x.get("modified") or 0))
            for i, f in enumerate(ordered):
                at(10 + 45 * i / max(1, len(ordered)))
                size = int(f.get("size") or 0)
                mine = _debug_log(f.get("path")) if on_printer else ""
                if mine:
                    # Debug logging is on: pushraker's own recording,
                    # whole, read where it is (no copy) and zipped a piece
                    # at a time; not counted against the other logs
                    logs.append((f["path"], mine))
                    extra.setdefault("whole_logs", []).append(f["path"])
                    continue
                if size > file_max:
                    # A long log: its newest part (a compressed one can't
                    # be cut)
                    dest = os.path.join(tmp, f"log{len(logs)}{TAIL}")
                    if total + file_max <= logs_max \
                            and not f["path"].endswith(".gz") \
                            and await client.download(
                                "/server/files/logs/" + urllib.parse.quote(
                                    f["path"]), dest, file_max, tail=True):
                        total += file_max
                        logs.append((f["path"], dest))
                        notes.append(f"logs/{f['path']}: only its last "
                                     f"{file_max // (1024 * 1024)} MB")
                    else:
                        notes.append(f"Left out (over the size limit): "
                                     f"logs/{f['path']}")
                    continue
                if total + size > logs_max:
                    notes.append(f"Left out (over the size limit): "
                                 f"logs/{f['path']}")
                    continue
                dest = os.path.join(tmp, f"log{len(logs)}")
                if await client.download(
                        "/server/files/logs/" + urllib.parse.quote(
                            f["path"]), dest, file_max):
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
                # Klipper's automatic backups (printer-20261215_123456.cfg)
                # and other backup copies: the current file is enough
                if re.search(r"-\d{8}_\d{6}\.cfg$|\.(bak|bkp|backup)$|"
                             r"\.cfg\.\d+$", base):
                    continue
                if "secret" in base or base.startswith(".") or \
                        not base.endswith(CONFIG_EXT) or \
                        int(f.get("size") or 0) > 4 * 1024 * 1024:
                    continue
                dest = os.path.join(tmp, f"cfg{len(configs)}")
                if await client.download(
                        "/server/files/config/" + urllib.parse.quote(p),
                        dest, file_max):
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
                    dest, gcode_max)
                gcode = (name, dest if ok else "", meta)
                if not ok:
                    notes.append(f"Last printed file left out: {name} "
                                 "(over the size limit, or unreadable)")
        except Exception as e:
            notes.append(f"Last printed file: {type(e).__name__}: {e}")
        at(85)
        api = await run_in_thread(_api_check, client.url, client.headers())
        at(100)
        # (now: when it was asked for, in the settings' time zone)
        now = now or datetime.datetime.now()
        made = now.strftime("%Y-%m-%d %H:%M")
        stamp = now.strftime("%Y-%m-%d-%H%M")
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", printer).strip("-") \
            or "printer"
        at(0, "anonymizing")
        dest = out_path or os.path.join(tmp, "out.zip")
        await run_in_thread(_zip, state, logs, configs, gcode, api,
                            extra, notes, made, version, printer,
                            lambda pct: at(pct, "anonymizing"), dest, tmp,
                            literals)
        at(100, "anonymizing")
        fname = f"pushraker-diagnostics-{name}-{stamp}.zip"
        if out_path:
            return fname, out_path
        with open(dest, "rb") as f:
            return fname, f.read()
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
    ac.lines.append("Result: " + ("everything Pushraker needs works." if not
                                  bad else f"{len(bad)} problem(s): "
                                  + "; ".join(bad)))
    return "\n".join(ac.lines) + "\n"


def _not_a_log(name: Any) -> bool:
    """A file in the logs folder that isn't one: Pushraker's own last
    diagnostics file (it is kept there to be downloaded) or the one being
    made, or any other archive. Read as text it is unreadable, and large."""
    base = os.path.basename(str(name or "")).lower()
    return base.startswith("pushraker-diagnostics-") or \
        base.endswith((".zip", ".part", ".tar", ".tgz", ".7z", ".tar.gz"))


def _debug_log(name: Any) -> str:
    """Where pushraker's own debug log of this name is on this computer,
    while debug logging is on; '' otherwise (an older pushraker too)."""
    try:
        from pushraker import debuglog
        h = debuglog.handler
        if not debuglog.debug or h is None:
            return ""
        base = os.path.basename(str(name or ""))
        if base not in (debuglog.NAME, debuglog.NAME + ".1"):
            return ""
        path = os.path.join(os.path.dirname(h.baseFilename), base)
        return path if os.path.isfile(path) else ""
    except Exception:
        return ""


def _read(path: str, name: str, limit: int = FILE_MAX) -> str:
    """A downloaded file's text; a compressed one unpacked, its last
    `limit` bytes at most (a small .gz can unpack to hundreds of MB,
    more than a printer has)."""
    with open(path, "rb") as f:
        packed = f.read(2) == b"\x1f\x8b"
        f.seek(0)
        if not packed:
            return f.read().decode("utf-8", "replace")
        try:
            kept: List[bytes] = []
            size = 0
            with gzip.GzipFile(fileobj=f) as g:
                while True:
                    piece = g.read(1024 * 1024)
                    if not piece:
                        break
                    kept.append(piece)
                    size += len(piece)
                    while size - len(kept[0]) >= limit:
                        size -= len(kept.pop(0))
            raw = b"".join(kept)[-limit:]
        except (OSError, EOFError, ValueError, zlib.error):
            f.seek(0)
            raw = f.read()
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
         printer: str, say: Optional[Callable[[int], None]] = None,
         dest: str = "", tmp: str = "",
         more: Sequence[str] = ()) -> Any:
    """The .zip, written to `dest` a piece at a time (bytes when there's
    no `dest`: an older caller). Compressed at the lightest level: logs
    shrink nearly as much, for a fraction of a small printer's CPU."""
    literals = literals_from(state) + list(more)
    buf: Any = dest or io.BytesIO()
    gcode_note = ""
    # Progress by how much text is anonymized, of about how much there is
    sizes = {path: len(json.dumps(value, default=str))
             for path, value in state.items()}
    total = max(1, sum(sizes.values())
                + sum(_text_size(p) for _, p in logs + configs)
                + (min(_text_size(gcode[1]), GCODE_MAX)
                   if gcode and gcode[1] else 0))
    done = [0]

    def moved(n: int) -> None:
        if say:
            say(min(99, int(100 * (done[0] + n) / total)))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=1) as z:
        used: Dict[str, Set[str]] = {"logs": set(), "config": set()}

        def put(name: str, text: str) -> None:
            z.writestr(name, scrub(text, literals, moved))
            done[0] += len(text)
            moved(0)
        for path, value in state.items():
            fname = re.sub(r"[^A-Za-z0-9._-]+", "_", path.strip("/"))[:80]
            z.writestr(f"state/{fname}.json", as_json(value, literals))
            done[0] += sizes[path]
            moved(0)
        z.writestr("pushraker.json", as_json(extra, literals))
        limit = PRINTER_FILE_MAX if extra.get("on_printer") else FILE_MAX
        whole = set(extra.get("whole_logs") or [])
        for name, path in logs:
            if name in whole:
                # Many MB: scrubbed and written a piece at a time (whole
                # lines), never all of it in memory
                info = zipfile.ZipInfo(
                    _entry("logs", name, literals, used["logs"]),
                    time.localtime()[:6])
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(path, encoding="utf-8", errors="replace") as f, \
                        z.open(info, "w", force_zip64=True) as out:
                    for lines in _pieces(f, 1 << 20):
                        text = "".join(lines)
                        out.write(scrub(text, literals,
                                        moved).encode("utf-8"))
                        done[0] += len(text)
                        moved(0)
                continue
            # Its last `limit` bytes, from where its last days start, a
            # piece at a time (a .gz unpacked to disk first)
            plain = _plain(path, limit, moved)
            size = os.path.getsize(plain)
            begin = _recent_from(plain, _whole_lines(
                plain, max(0, size - limit)))
            _stream_into(z, _entry("logs", re.sub(r"\.gz$", "", name),
                                   literals, used["logs"]), plain,
                         begin, None, literals, moved, done)
            if plain != path:
                try:
                    os.remove(plain)
                except OSError:
                    pass
        for name, path in configs:
            text = _read(path, name)
            z.writestr(_entry("config", name, literals, used["config"]),
                       _config(name, text, literals))
            done[0] += len(text)
            moved(0)
        if gcode:
            fname, path, meta = gcode
            base = _entry("gcode", os.path.basename(fname), literals, set())
            z.writestr(f"{base}.metadata.json", as_json(meta, literals))
            if path:
                whole = os.path.getsize(path) <= GCODE_MAX
                if whole:
                    _stream_into(z, base, path, 0, None,
                                 literals, moved, done)
                else:
                    _gcode_excerpt(z, f"{base}.excerpt", path, literals)
                gcode_note = "" if whole else \
                    " (start, filament and tool changes, and end: too big " \
                    "to include whole)"
        put("api-check.txt", api)
        z.writestr("README.txt", README.format(
            made=made, version=version, printer=printer,
            gcode_note=gcode_note,
            notes=scrub("\nNotes\n" + "\n".join("- " + n for n in notes)
                        + "\n", literals) if notes else ""))
    return dest if dest else buf.getvalue()


def _gcode_excerpt(z: "zipfile.ZipFile", arc: str, path: str,
                   literals: List[str]) -> None:
    """A G-code file too big to include whole: its first 2000 lines, its
    filament and tool change lines, and its last 2 MB, written as they're
    found (_gcode_text's content, never all of it in memory)."""
    info = zipfile.ZipInfo(arc, time.localtime()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    size = os.path.getsize(path)
    with open(path, "rb") as f, z.open(info, "w", force_zip64=True) as out:
        piece: List[str] = []
        held = 0
        for n, line in enumerate(f, 1):
            text = line.decode("utf-8", "replace")
            if n <= 2000 or CHANGE_LINE.match(text):
                piece.append(f"{n}: {text}")
                held += len(text)
                if held >= PIECE:
                    out.write(scrub("".join(piece), literals).encode("utf-8"))
                    piece, held = [], 0
        if piece:
            out.write(scrub("".join(piece), literals).encode("utf-8"))
        out.write(b"\n; ----- the last 2 MB -----\n")
        f.seek(_whole_lines(path, max(0, size - 2 * 1024 * 1024)))
        for lines in _pieces(f, PIECE):
            out.write(scrub(b"".join(lines).decode("utf-8", "replace"),
                            literals).encode("utf-8"))
