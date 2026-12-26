# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Debug logging (Pushraker › About): standard (the default) or debug.

pushraker's own log, pushraker.log (standalone: its data folder; on a
printer: Moonraker's logs folder, so it's in every diagnostics download):

- Standard: info and up, two files of 5 MB at most (pushraker.log and
  pushraker.log.1). On a printer pushraker's lines go to moonraker.log as
  always, and pushraker.log is only written in debug.
- Debug: everything, two files of debug_mb together at most (the page's
  Maximum log size), and a **recording**:
  every change of every printer object, console line and event, as the
  printer reports it (the porting guide's §3.3), so a diagnostics download
  shows what happened, field by field. Fast-changing values are kept at
  most every few seconds, a few left out (positions). And every 30 s a
  line on the memory in use (standalone's process; on a printer,
  Moonraker's, Pushraker in it).

Back to standard with the file over 5 MB: it's rotated at once, and the
new one stops at 5 MB.

One state for the whole process: standalone, every printer records while
it's on."""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import time
from typing import Any, Callable, Dict, List, Optional

from . import diskroom, i18n, old_defaults

NAME = "pushraker.log"
STANDARD_BYTES = 5 * 1024 * 1024
BACKUPS = 1
# Debug logging on: the log's maximum size (its two files together), in
# MB, as the page sets it
DEBUG_MB = 150
MB_MIN, MB_MAX = 10, 5000
debug_mb = DEBUG_MB

# The recording's lines: their own logger, never Moonraker's log
recording_log = logging.getLogger("pushraker.recording")
recording_log.propagate = False
recording_log.setLevel(logging.WARNING)

debug = False
handler: Optional[logging.handlers.RotatingFileHandler] = None
# Where the choice is kept (a file that exists while debug logging is on):
# standalone, its data folder; on a printer, <data>/pushraker
state_file = ""
# Called with the new state when it changes (a printer's connection
# subscribes to every object, or back to what it needs)
listeners: List[Callable[[bool], Any]] = []


# While debug logging is on: the process's memory in pushraker.log every
# MEMORY_SECONDS (one loop per process, started by whoever runs first:
# the component on a printer, the host on standalone)
MEMORY_SECONDS = 30
_memory_task: Any = None


def memory_line(where: str) -> str:
    """One line on the memory in use now, e.g. "memory (standalone): 84.2
    MB, peak 216.0 MB, own 80.1 MB, swap 0.0 MB, 11 threads". On a
    printer it's Moonraker's process, Pushraker in it. '' off Linux."""
    from . import resources
    st = resources.status()
    if not st:
        return ""
    mb = lambda k: st.get(k, 0) / 1024  # noqa: E731
    return (f"memory ({where}): {mb('VmRSS'):.1f} MB, peak "
            f"{mb('VmHWM'):.1f} MB, own {mb('RssAnon'):.1f} MB, swap "
            f"{mb('VmSwap'):.1f} MB, {st.get('Threads', 0)} threads")


def start_memory_log(where: str) -> None:
    """Every MEMORY_SECONDS while debug logging is on, memory_line in the
    pushraker.log (the recording's logger: never in moonraker.log). Once per
    event loop: Moonraker restarting inside the same process starts a new
    loop, and the old one's task with it is gone. Call it from a running
    event loop. Reading /proc is all it does."""
    global _memory_task
    import asyncio
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    t = _memory_task
    if t is not None and not t.done() and t.get_loop() is loop:
        return

    async def every() -> None:
        while True:
            await asyncio.sleep(MEMORY_SECONDS)
            if debug:
                line = memory_line(where)
                if line:
                    # (the recording's logger: it alone reaches
                    # pushraker.log on a printer, where the "pushraker"
                    # logger's debug lines go to moonraker.log and are
                    # dropped there)
                    recording_log.debug(line)
    _memory_task = loop.create_task(every())


def use_handler(h: logging.handlers.RotatingFileHandler) -> None:
    """pushraker.log's handler (standalone: hostlog's): sized and levelled
    by the state, and the recording written to it."""
    global handler
    if handler is not None:
        recording_log.removeHandler(handler)
    handler = h
    # (nothing written while the disk is almost full: diskroom.py. What
    # Moonraker or the console logs isn't Pushraker's file)
    h.addFilter(lambda _r: not diskroom.low(os.path.dirname(h.baseFilename)))
    recording_log.addHandler(h)
    _apply()


def printer_handler(logs_dir: str) -> None:
    """On a printer: pushraker.log in Moonraker's logs folder, for the
    recording only (pushraker's other lines are in moonraker.log)."""
    if handler is not None or not logs_dir:
        return
    try:
        os.makedirs(logs_dir, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(
            os.path.join(logs_dir, NAME), maxBytes=STANDARD_BYTES,
            backupCount=BACKUPS, encoding="utf-8", delay=True)
    except OSError:
        return
    h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    use_handler(h)


def load(path: str) -> None:
    """Where the choice is kept, and the choice kept there (once)."""
    global state_file
    if state_file:
        return
    state_file = path
    global debug_mb
    try:
        with open(path + "_mb", encoding="utf-8") as f:
            said = f.read()
        # (without a line's end: from when the default was written too)
        if said != str(old_defaults.DEBUG_MB):
            debug_mb = min(max(int(said.strip()), MB_MIN), MB_MAX)
    except (OSError, ValueError):
        pass
    if os.path.isfile(path):
        set_debug(True)


def clear() -> int:
    """Reset › Log files: pushraker.log emptied where it's written, its
    older file deleted. Bytes freed."""
    if handler is None:
        return 0
    freed = 0
    handler.acquire()
    try:
        base = handler.baseFilename
        for i in range(1, (handler.backupCount or 0) + 1):
            p = f"{base}.{i}"
            if os.path.exists(p):
                freed += os.path.getsize(p)
                os.remove(p)
        if os.path.exists(base):
            freed += os.path.getsize(base)
        if handler.stream is not None:
            handler.stream.flush()
            handler.stream.seek(0)
            handler.stream.truncate()
        elif os.path.exists(base):
            open(base, "w").close()
    finally:
        handler.release()
    return freed


def drop_old() -> int:
    """The disk is almost full: the log's older file deleted. Bytes
    freed."""
    if handler is None:
        return 0
    freed = 0
    handler.acquire()
    try:
        for i in range(1, (handler.backupCount or 0) + 1):
            p = f"{handler.baseFilename}.{i}"
            try:
                n = os.path.getsize(p)
                os.remove(p)
                freed += n
            except OSError:
                pass
    finally:
        handler.release()
    return freed


def free_mb() -> int:
    """Free space where the log is kept, in MB (-1: unknown)."""
    sp = diskroom.read(
        os.path.dirname(handler.baseFilename) if handler is not None
        else os.path.dirname(state_file))
    return int(sp.free // diskroom.MB) if sp else -1


def set_mb(mb: Any) -> None:
    """The debug log's maximum size, kept and applied at once. Raises
    ValueError for one that isn't a whole number of MB in range."""
    global debug_mb
    try:
        mb = int(str(mb).strip())
    except (TypeError, ValueError):
        raise ValueError(i18n.t("srv.log.size_number"))
    if not MB_MIN <= mb <= MB_MAX:
        raise ValueError(i18n.t("srv.log.size", min=MB_MIN, max=MB_MAX))
    debug_mb = mb
    if state_file:
        try:
            os.makedirs(os.path.dirname(state_file), exist_ok=True)
            if mb == DEBUG_MB:
                # (at its default: follows a later version's)
                if os.path.exists(state_file + "_mb"):
                    os.remove(state_file + "_mb")
            else:
                with open(state_file + "_mb", "w", encoding="utf-8") as f:
                    f.write(f"{mb}\n")
        except OSError:
            pass
    _apply()


def _debug_bytes() -> int:
    """Each of the two files' size with debug logging on: half the
    maximum, and never more than half the free space together (a full
    disk stops the printer's own software)."""
    mb = debug_mb
    free = free_mb()
    if free >= 0:
        # (no floor: with little space left, a small log, down to the
        # standard one's size)
        mb = min(mb, free // 2)
    return max(mb * 1024 * 1024 // (BACKUPS + 1), 1024 * 1024)


def _apply() -> None:
    if handler is not None:
        handler.setLevel(logging.DEBUG if debug else logging.INFO)
        handler.maxBytes = _debug_bytes() if debug else STANDARD_BYTES
    recording_log.setLevel(logging.DEBUG if debug else logging.WARNING)
    root = logging.getLogger()
    if handler is not None and handler in root.handlers and debug and \
            root.level > logging.DEBUG:
        # Standalone: the root logger lets debug lines through to the file
        root.setLevel(logging.DEBUG)


def set_debug(on: bool) -> None:
    """Debug logging on or off, at once."""
    global debug
    on = bool(on)
    if on == debug:
        return
    debug = on
    if state_file:
        try:
            if on:
                os.makedirs(os.path.dirname(state_file), exist_ok=True)
                open(state_file, "w").close()
            elif os.path.isfile(state_file):
                os.remove(state_file)
        except OSError:
            pass
    if not on and handler is not None:
        # Back to standard: a file already over the standard size starts
        # over now
        try:
            if handler.stream is not None:
                handler.stream.flush()
            path = handler.baseFilename
            if os.path.isfile(path) and \
                    os.path.getsize(path) > STANDARD_BYTES:
                handler.doRollover()
        except OSError:
            pass
    _apply()
    logging.info("[pushraker] debug logging %s", "on" if on else "off")
    for fn in list(listeners):
        try:
            fn(on)
        except Exception:
            logging.exception("[pushraker] debug logging: a listener")


# ---- the recording ---------------------------------------------------------

# As the porting recorder kept them (§3.3): every change, except values
# that change many times a second
DROP_OBJECTS = ("motion_report", "system_stats")
DROP_FIELDS = {"toolhead": ("position", "print_time", "estimated_print_time",
                            "stalls"),
               "gcode_move": ("position", "gcode_position", "speed")}
SLOW_FIELDS = ("print_duration", "total_duration", "filament_used",
               "progress", "file_position", "printing_time", "last_stats",
               "power", "temperature", "humidity", "pressure", "value",
               "speed", "rpm", "measured_min_temp", "measured_max_temp",
               "force_g", "min_force_g", "max_force_g", "gas", "eventtime",
               "high_level_tick", "duty_percent", "current", "age")
SLOW_EVERY = 30.
FLOAT_EVERY = 2.
# A value that is itself a group of readings (a sensor's {temp, age}): it
# changes with every report, so one every half minute
GROUP_EVERY = 30.
WHOLE_EVERY = 600.
SKIP_EVENTS = ("notify_proc_stat_update",)


def _has_float(v: Any) -> bool:
    """A group of readings: a dict or list with a decimal number in it
    (layer counts and states, whole numbers, are kept at once)."""
    if isinstance(v, dict):
        v = list(v.values())
    return isinstance(v, list) and any(
        isinstance(x, float) or _has_float(x) for x in v)


def _changed(new: Any, old: Any) -> Any:
    """What of a group differs from the one recorded last: its changed
    entries alone (a group inside it, the same way); None: nothing."""
    if not isinstance(new, dict) or not isinstance(old, dict):
        return None if new == old else new
    out = {}
    for k, v in new.items():
        if k not in old:
            out[k] = v
            continue
        d = _changed(v, old[k])
        if d is not None:
            out[k] = d
    # An entry that left the group: recorded as null
    for k in old:
        if k not in new:
            out[k] = None
    return out or None


class Recorder:
    """One printer's recording: lines [unix_time, kind, data] (kind:
    status_all, status, console, event, mqtt) in pushraker.log."""

    def __init__(self, printer: str = "") -> None:
        self.printer = printer
        self.last: Dict[Any, float] = {}
        # Each group as recorded last: only what changed is written again
        self.groups: Dict[Any, Any] = {}
        # A change held back by the thinning: the newest value of each
        # field, written once its time is up (Moonraker sends a change
        # once: dropped, the log would hold the old value for good)
        self.pending: Dict[Any, Any] = {}

    def write(self, kind: str, data: Any) -> None:
        if not debug:
            return
        line = json.dumps([round(time.time(), 3), kind, data], default=str)
        recording_log.debug("REC %s%s", f"[{self.printer}] "
                            if self.printer else "", line)

    def status(self, st: Dict[str, Any], first: bool = False) -> None:
        if not debug or not isinstance(st, dict):
            return
        now = time.time()
        if first:
            self.write("status_all", st)
            for obj, fields in st.items():
                for k, v in (fields.items() if isinstance(fields, dict)
                             else ()):
                    if isinstance(v, dict) and v:
                        self.groups[(obj, k)] = (now, v)
            return
        keep: Dict[str, Any] = {}
        due: Dict[str, Any] = {}
        for (obj, k), (v, every) in list(self.pending.items()):
            if now - self.last.get((obj, k), 0.) >= every:
                due.setdefault(obj, {})[k] = v
                del self.pending[(obj, k)]
        for obj, fields in st.items():
            if isinstance(fields, dict):
                due.setdefault(obj, {}).update(fields)
        for obj, fields in due.items():
            if obj in DROP_OBJECTS or not isinstance(fields, dict):
                continue
            drop = DROP_FIELDS.get(obj, ())
            out = {}
            for k, v in fields.items():
                if k in drop:
                    continue
                every = SLOW_EVERY if k in SLOW_FIELDS else \
                    FLOAT_EVERY if isinstance(v, float) else \
                    GROUP_EVERY if _has_float(v) else 0
                if every:
                    if now - self.last.get((obj, k), 0.) < every:
                        self.pending[(obj, k)] = (v, every)
                        continue
                    self.last[(obj, k)] = now
                    self.pending.pop((obj, k), None)
                if isinstance(v, dict) and v:
                    # A group: its changed entries alone (the first time,
                    # and in "status_all", all of it)
                    # (whole again every WHOLE_EVERY, for a log whose
                    # start has been rotated away)
                    at, was = self.groups.get((obj, k), (0., None))
                    if was is None or now - at >= WHOLE_EVERY:
                        self.groups[(obj, k)] = (now, v)
                    else:
                        self.groups[(obj, k)] = (at, v)
                        v = _changed(v, was)
                        if v is None:
                            continue
                out[k] = v
            if out:
                keep[obj] = out
        if keep:
            self.write("status", keep)

    def notification(self, method: str, params: Any) -> None:
        """Anything the printer's Moonraker sent."""
        if not debug or method in SKIP_EVENTS:
            return
        if method == "notify_status_update":
            st = params[0] if isinstance(params, list) and params else params
            self.status(st if isinstance(st, dict) else {})
        elif method == "notify_gcode_response":
            line = params[0] if isinstance(params, list) and params \
                else params
            self.write("console", line)
        else:
            self.write("event", {"method": method, "params": params})
