# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A Marlin printer, made to look like a Moonraker to the rest of
pushraker (octoprint.py asks and listens). As the Bambu connector:
MoonrakerClient's interface
(harnesses/moonraker/client.py), so that the Moonraker connector's Shim
and the component run on it unchanged.

  Job          one print: what is known of it now, and how it ended. The
               current one is kept in job.json (the connector's folder), so
               that a restart of Pushraker finds out whether the print it
               followed is still the one there, and how it ended
  MarlinBase   print_stats, virtual_sdcard, extruder... from the job and
               the temperatures; changes pushed as notify_status_update;
               the job history; the G-code file's details (metadata())

Read only: printer.gcode.script is accepted and dropped."""

from __future__ import annotations

import asyncio
import bisect
import collections
import itertools
import json
import logging
import os
import re
import secrets
import time
import unicodedata
import urllib.parse
from typing import (Any, Awaitable, Callable, Dict, List, Optional, Sequence,
                    Tuple)

from pushraker import gmeta, jobfile, lowprio, thumbs
try:
    from pushraker import webclient
except ImportError:
    # (back to 0.5.0b3 or older without internet: this connector stays)
    import aiohttp as webclient  # type: ignore

from .lines import Firmware, clean, explain
from .moonraker import moonraker
from .words import T

# The Moonraker connector's error: the Shim catches that one
RpcError = moonraker().RpcError

log = logging.getLogger(__name__)
Handler = Callable[..., Any]

CONNECT_TIMEOUT = 20.
RECONNECT_MAX = 30.
KEEP_EVERY = 30.            # seconds between looks at job.json
FILE_MAX = 300 * 1024 * 1024
THUMB_MAX = 4 * 1024 * 1024
NAME_MAX = 255
HISTORY = 10                # jobs kept
RECENT = 600
_FILE_N = itertools.count(1)

# Every live client, by its address: the harness finds its printer's here
CLIENTS: Dict[str, "MarlinBase"] = {}

RUNNING = ("printing", "paused")
# How a job ended -> Klipper's print_stats.state; "" isn't known
STATES = {"completed": "complete", "cancelled": "cancelled",
          "error": "error"}


def number(v: Any, default: float = 0.) -> float:
    """A number of the printer's or OctoPrint's; never NaN or endless."""
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return n if n == n and abs(n) < 1e15 else default


def not_known() -> str:
    """The text of a print that is over, and nothing says how: told as an
    error (somebody should look), never as complete."""
    return T("marlin.unseen", "Whether the print finished isn't known: the "
             "printer doesn't say")


def safe_path(path: Any) -> str:
    """A file's path as the printer or OctoPrint gives it, "" for one
    that isn't asked for: it could lead out of its folder, or break a
    request (control characters). Anything else is a name: a no-break
    space, joined emoji."""
    p = str(path or "").strip("/ ")
    if not p or len(p) > 1000 or "\\" in p or any(
            unicodedata.category(c) in ("Cc", "Cs") for c in p) or any(
            x in ("", ".", "..") or len(x.encode()) > NAME_MAX
            for x in p.split("/")):
        return ""
    return p


def job_name(path: Any) -> Tuple[str, bool]:
    """What a print is called, and whether its file can be asked for by
    that name. A print is told whatever its file is called: a name that
    isn't usable is cleaned, and the file left alone. "": no name."""
    good = safe_path(path)
    if good:
        return good, True
    out = "".join("_" if c in "\\" or unicodedata.category(c) in ("Cc", "Cs")
                  else c for c in str(path or "")[:1000])
    parts = [x.encode()[:NAME_MAX - 10].decode("utf-8", "ignore").strip()
             for x in out.split("/")]
    return "/".join(x for x in parts if x not in ("", ".", "..")), False


def unnamed() -> str:
    """A print whose file nobody names."""
    return T("marlin.unnamed", "Unnamed file")


class Job:
    """One print job."""

    def __init__(self, filename: str, origin: str = "",
                 start: Optional[float] = None) -> None:
        self.id = secrets.token_hex(6)
        self.filename = filename
        self.origin = origin        # local | sdcard (OctoPrint's words)
        self.known = True           # its file can be asked for by its name
        self.start = time.time() if start is None else start
        self.mark: Optional[float] = None   # OctoPrint's own start (epoch)
        self.end: Optional[float] = None
        self.end_seen = True
        self.status = "in_progress"
        self.state = "printing"
        self.printed = 0.           # seconds of printing
        self.whole = True           # ...and whether that is all of it
        self.pct = 0.               # 0 to 1, never back
        self.filepos: Optional[int] = None
        self.error = ""
        self.left: Optional[float] = None
        self.left_from = ""
        # The last layer known, [layer, of layers]: until its file is here
        # again after a restart. layers_off: this print's aren't told
        self.layer: Optional[List[int]] = None
        self.layers_off = False

    @property
    def running(self) -> bool:
        return self.status == "in_progress"

    def progress(self, share: float) -> None:
        self.pct = max(self.pct, min(1., max(0., share)))

    def over(self, status: str, error: str = "",
             end: Optional[float] = None, seen: bool = True) -> None:
        self.status, self.error = status, error
        self.end = time.time() if end is None else end
        self.end_seen = seen
        self.left = None
        if status == "completed":
            self.pct = 1.

    def record(self) -> Dict[str, Any]:
        end = self.end or time.time()
        return {"job_id": self.id, "filename": self.filename,
                "status": self.status, "start_time": self.start,
                "end_time": self.end if self.end_seen else None,
                "total_duration": max(0., end - self.start),
                "print_duration": self.printed,
                "print_time_known": self.whole,
                "filament_used": 0., "metadata": {}, "exists": True}

    KEPT = ("id", "filename", "origin", "start", "mark", "end", "status",
            "state", "printed", "whole", "pct", "filepos", "error",
            "layer", "known")

    def kept(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in self.KEPT}

    @classmethod
    def load(cls, d: Any) -> Optional["Job"]:
        try:
            job = cls(safe_path(d["filename"]), str(d["origin"]),
                      float(d["start"]))
            if not job.filename or not re.fullmatch(
                    r"[0-9a-f]{12}", str(d["id"])):
                return None
            job.id, job.known = d["id"], d.get("known") is not False
            job.mark = None if d["mark"] is None else float(d["mark"])
            job.end = None if d["end"] is None else float(d["end"])
            job.status, job.state = str(d["status"]), str(d["state"])
            job.printed, job.pct = float(d["printed"]), float(d["pct"])
            job.whole, job.error = bool(d["whole"]), str(d["error"])
            job.filepos = None if d["filepos"] is None else int(d["filepos"])
            job.layer = [int(x) for x in d["layer"]][:2] \
                if d.get("layer") else None
            return job
        except (KeyError, TypeError, ValueError):
            return None


class MarlinBase:
    CONNECTOR = "marlin"
    LATE_FILES = True

    def __init__(self, url: str, api_key: str = "", session: Any = None,
                 username: str = "", password: str = "",
                 agent: str = "") -> None:
        self.url = url.rstrip("/")
        self.api_key = (api_key or "").strip()
        self.agent = agent or "pushraker"
        self._session = session
        self._own_session: Any = None
        # MoonrakerClient's interface (the Shim sets and reads these)
        self.notify: Dict[str, Handler] = {}
        self.remote: Dict[str, Handler] = {}
        self.tap: Optional[Callable[[str, Any], None]] = None
        self.requests: Dict[str, Callable[[Any], Awaitable[Any]]] = {}
        self.remote_missing: set = {"pushraker"}
        self.remote_taken: set = set()
        self.on_connect: Optional[Callable[[], Awaitable[None]]] = None
        self.on_disconnect: Optional[Callable[[], Awaitable[None]]] = None
        self.identity: Any = None
        self.connected = asyncio.Event()
        self.last_error = ""
        self.cache = ""         # (standalone sets it: this printer's folder)
        self._task: Optional[asyncio.Task] = None
        self._closing = False
        self._t0 = time.monotonic()
        self._sent: Dict[str, Dict[str, Any]] = {}
        self._subscribed = False
        self._queue: "asyncio.Queue[Any]" = asyncio.Queue()
        self._worker: Optional[asyncio.Task] = None
        self.fw = Firmware()
        # The last lines and events, for a diagnostics download made after
        # something went wrong (diagnostics.py): a print's moves left out
        self.recent: "collections.deque[Any]" = collections.deque(
            maxlen=RECENT)
        # The printer answers (OctoPrint can run with none connected)
        self.operational = False
        self._told_operational = False
        self._seen_on = False       # ...answered since Pushraker started
        self._news = False          # something happened to its print unseen
        self.jobs: List[Job] = []
        self._kept_at = 0.
        self._kept_what: Any = None
        # What it has, for the object list: kept, so that it is the same
        # while the printer is off
        self.has: Dict[str, Any] = {"tools": 1, "bed": True,
                                    "chamber": False}
        self._listed: Sequence[str] = ()
        # The job's file, by its name: {"meta", "file", "layers", "thumb"}
        self.files: Dict[str, Dict[str, Any]] = {}
        self._reads: Dict[str, asyncio.Future] = {}

    # ---- MoonrakerClient's interface ------------------------------------

    @property
    def host(self) -> str:
        return urllib.parse.urlsplit(self.url).hostname or ""

    @property
    def session(self) -> Any:
        if self._session is not None:
            return self._session
        if self._own_session is None:
            self._own_session = webclient.ClientSession()
        return self._own_session

    def start(self) -> None:
        CLIENTS[self.url] = self
        self._load_kept()
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def close(self) -> None:
        self._closing = True
        if CLIENTS.get(self.url) is self:
            CLIENTS.pop(self.url, None)
        self._keep(True)
        for t in (self._task, self._worker, *self._reads.values()):
            if t is not None:
                t.cancel()
        if self._task:
            try:
                while not self._task.done():
                    # (again: before Python 3.12 a cancel can get lost
                    # in asyncio.wait_for, and this waited for ever)
                    self._task.cancel()
                    await asyncio.wait({self._task}, timeout=5)
                await self._task
            except BaseException:
                pass
        for name in list(self.files):
            self._drop_file(name)
        if self._own_session is not None:
            await self._own_session.close()

    async def login(self) -> None:
        return None

    async def call(self, method: str, params: Optional[Dict[str, Any]] = None,
                   timeout: float = 30.) -> Any:
        p = params or {}
        if method == "printer.info":
            # (ready also with the printer switched off: which printer it
            # is, is known; _follow_printer says that it is off)
            return {"state": "ready" if self.connected.is_set() else
                    "startup", "state_message": "Printer is ready",
                    "hostname": self.fw.name or self.host,
                    "software_version": self.fw.version, "app": "Marlin"}
        if method == "printer.objects.list":
            self._listed = tuple(sorted(self._status()))
            return {"objects": list(self._listed)}
        if method in ("printer.objects.query", "printer.objects.subscribe"):
            st = self._status()
            if method.endswith("subscribe"):
                self._subscribed = True
                self._sent = json.loads(json.dumps(st, default=str))
            out: Dict[str, Any] = {}
            for obj, fields in (p.get("objects") or {}).items():
                if obj in st:
                    out[obj] = {f: st[obj][f] for f in fields
                                if f in st[obj]} if fields \
                        else dict(st[obj])
            return {"status": out, "eventtime": self._ept()}
        if method == "printer.gcode.script":
            return "ok"         # (read only: dropped)
        if method == "server.config":
            return {"config": {}}
        if method == "server.webcams.list":
            return {"webcams": await self._webcams()}
        if method == "server.history.list":
            limit = int(p.get("limit") or 50)
            jobs = [j.record() for j in reversed(self.jobs)
                    if j.status][:limit]
            return {"count": len(jobs), "jobs": jobs}
        if method == "server.history.get_job":
            for j in self.jobs:
                if j.id == p.get("uid"):
                    return {"job": j.record()}
            raise RpcError("job not found", 404)
        if method == "server.job_queue.status":
            return {"queued_jobs": [], "queue_state": "ready"}
        if method == "server.files.metadata":
            return await self._metadata(str(p.get("filename") or ""))
        if method == "machine.proc_stats":
            return {}
        if method == "machine.system_info":
            return {"system_info": {"network": {}}}
        raise RpcError(f"{method}: not on a Marlin printer", -32601)

    async def http_json(self, method: str, path: str, **kw: Any) -> Any:
        raise RpcError("no Moonraker on a Marlin printer")

    async def upload(self, *a: Any, **k: Any) -> Any:
        raise RpcError("read only")

    async def delete_file(self, path: str) -> Any:
        raise RpcError("read only")

    async def fetch(self, path: str) -> Any:
        return 404, ""

    async def fetch_text(self, path: str) -> Optional[str]:
        return None

    async def fetch_bytes(self, path: str) -> Optional[bytes]:
        return None

    async def download(self, path: str, dest: str,
                       limit: int = FILE_MAX) -> bool:
        """/server/files/gcodes/<name>: the job's G-code, or
        .thumbs/<name>.png: the picture in it."""
        rel = urllib.parse.unquote(path.split("/server/files/gcodes/", 1)[-1])
        thumb = "/.thumbs/" in "/" + rel
        name = rel
        if thumb:
            folder, _, rest = rel.partition(".thumbs/")
            name = folder + rest.rsplit(".", 1)[0]
        f = await self._file(name)
        if not f:
            return False

        def write() -> bool:
            import shutil
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            part = dest + ".part"
            if thumb:
                if not f.get("thumb") or len(f["thumb"]) > limit:
                    return False
                with open(part, "wb") as out:
                    out.write(f["thumb"])
            else:
                if os.path.getsize(f["file"]) > limit:
                    return False
                shutil.copyfile(f["file"], part)
            os.replace(part, dest)
            return True
        try:
            return await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, write)
        except OSError as e:
            log.info("[pushraker] %s: copying %s: %s", self.host, name, e)
            return False

    # ---- octoprint.py's -------------------------------------------------

    async def _run(self) -> None:
        raise NotImplementedError

    async def _fetch(self, name: str, origin: str, dest: str) -> bool:
        """The job's G-code file to `dest`; False: it can't be had."""
        return False

    async def _webcams(self) -> List[Dict[str, Any]]:
        return []

    def _details(self) -> Dict[str, Any]:
        """More for the "marlin" object (what templates see)."""
        return {}

    # ---- connected, and the printer there ---------------------------------

    async def _up(self) -> None:
        """The other side answers, and what it said was read."""
        self.last_error = ""
        self.connected.set()
        # (OctoPrint back, and the printer still switched off: only what
        # became of its print is news)
        if self.operational or not self._seen_on or self._news:
            self._told_operational = True
            if self.on_connect:
                await self.on_connect()
        self._news = False
        self._follow_printer()

    async def _down(self) -> None:
        was = self.connected.is_set()
        self.connected.clear()
        self.operational = self._told_operational = False
        self._keep(True)
        if was and self.on_disconnect:
            try:
                await self.on_disconnect()
            except Exception:
                log.exception("[pushraker] on_disconnect")

    def _follow_printer(self) -> None:
        """The printer switched off or on with the other side still there:
        its connection lost and made again (not as Klipper's restart,
        which has a notification of its own). One that hasn't been there
        since Pushraker started isn't lost."""
        self._seen_on = self._seen_on or self.operational
        if not self.connected.is_set() or not self._seen_on or \
                self.operational == self._told_operational:
            return
        self._told_operational = self.operational
        cb = self.on_connect if self.operational else self.on_disconnect
        if cb is not None:
            self._call(cb)

    # ---- jobs --------------------------------------------------------------

    @property
    def job(self) -> Optional[Job]:
        """The job running, if one is."""
        j = self.jobs[-1] if self.jobs else None
        return j if j is not None and j.running else None

    def _begin(self, job: Job) -> Job:
        old = self.job
        if old is not None:
            # (its end wasn't seen, and nothing says how it ended)
            old.over("", end=time.time(), seen=False)
        self.fw.forget_job()
        self.jobs = (self.jobs + [job])[-HISTORY:]
        for name in list(self.files):
            if name != job.filename:
                self._drop_file(name)
        self._keep(True)
        self._changed()
        return job

    def _finish(self, status: str, error: str = "",
                end: Optional[float] = None, seen: bool = True) -> None:
        job = self.job
        if job is None:
            return
        job.over(status, error, end, seen)
        self._keep(True)
        self._changed()

    def _fault(self, said: str) -> None:
        """The printer's error with no print to end."""
        cb = self.notify.get("notify_exception_notification")
        if cb is None or not self.connected.is_set():
            return
        self._call(cb, {"id": 0, "index": 0,
                        # (one number for each error: the same one isn't
                        # told again and again)
                        "code": sum(said.encode()) % 10000, "level": 2,
                        "display": "Marlin", "message": explain(said)})

    # -- job.json --

    def _path(self, name: str) -> str:
        return os.path.join(self.cache, name) if self.cache else ""

    def _keep(self, now: bool = False) -> None:
        """What a restart of Pushraker has to know, written when it
        changed (its progress: every KEEP_EVERY)."""
        path = self._path("job.json")
        if not path or not now and time.monotonic() - self._kept_at < \
                KEEP_EVERY:
            return
        last = self.jobs[-1] if self.jobs else None
        what = {"job": last.kept() if last is not None else None,
                "m115": self.fw.m115, "caps": self.fw.caps,
                "has": self.has}
        self._kept_at = time.monotonic()
        if what == self._kept_what:
            return
        self._kept_what = json.loads(json.dumps(what))
        try:
            os.makedirs(self.cache, exist_ok=True)
            with open(path + ".part", "w", encoding="utf-8") as f:
                json.dump(what, f)
            os.replace(path + ".part", path)
        except OSError as e:
            log.info("[pushraker] %s: job.json: %s", self.host, e)

    def _load_kept(self) -> None:
        path = self._path("job.json")
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            job = Job.load(d.get("job"))
            if job is not None:
                self.jobs = [job]
            self.fw.m115 = {str(k): clean(v) for k, v in d["m115"].items()}
            self.fw.caps = {str(k): bool(v) for k, v in d["caps"].items()}
            has = d["has"]
            self.has = {"tools": min(8, max(1, int(has["tools"]))),
                        "bed": bool(has["bed"]),
                        "chamber": bool(has["chamber"])}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        # (what reads cut short left behind)
        try:
            for left in os.listdir(self.cache or "/nowhere"):
                if re.fullmatch(r"job-\d+\.gcode(\.part)?", left):
                    os.remove(os.path.join(self.cache, left))
        except OSError:
            pass

    # ---- Klipper-style status --------------------------------------------

    def _ept(self) -> float:
        return time.monotonic() - self._t0

    def _seen_temps(self) -> None:
        """What the temperatures say the printer has."""
        t = self.fw.temps
        if not t:
            return
        tools = [int(k[1:]) for k in t if re.fullmatch(r"T\d", k)]
        self.has = {"tools": max([self.has["tools"]] + [n + 1 for n in
                                                       tools]),
                    "bed": "B" in t, "chamber": "C" in t}

    def _heater(self, key: str) -> Dict[str, Any]:
        now, target = self.fw.temps.get(key, (None, None)) \
            if self.operational else (None, None)
        return {"temperature": now, "target": target or 0., "power": 0.}

    def _layer(self, job: Optional[Job]) -> Dict[str, Any]:
        """The layer, from how far the print is in its file: where the
        file is here and has its slicer's layer marks. Marlin itself
        doesn't know."""
        layers = (self.files.get(job.filename) or {}).get("layers") \
            if job is not None else None
        if job is not None and layers and not job.layers_off:
            if job.status == "completed":
                job.layer = [len(layers), len(layers)]
            elif job.filepos is not None:
                job.layer = [bisect.bisect_right(layers, job.filepos),
                             len(layers)]
        at, total = (job.layer if job is not None and job.layer
                     else (None, None))
        return {"total_layer": total, "current_layer": at}

    def _status(self) -> Dict[str, Dict[str, Any]]:
        job = self.jobs[-1] if self.jobs else None
        state = "standby" if job is None else job.state if job.running \
            else STATES.get(job.status, "standby")
        name = job.filename if job is not None and state != "standby" else ""
        active = state in RUNNING
        meta = (self.files.get(name) or {}).get("meta") or {}
        pct = job.pct if job is not None and name else 0.
        total = number(meta.get("filament_total"))
        out: Dict[str, Dict[str, Any]] = {
            "webhooks": {"state": "ready",
                         "state_message": "Printer is ready"},
            "print_stats": {
                "state": state, "filename": name,
                "print_duration": round(job.printed, 1) if name and job
                else 0.,
                "total_duration": round((job.end or time.time())
                                        - job.start, 1) if name and job
                else 0.,
                "filament_used": round(total * pct, 1),
                "message": job.error if state == "error" and job else "",
                "exception": None,
                "info": self._layer(job if name else None)},
            "virtual_sdcard": {
                "progress": round(pct, 4), "is_active": state == "printing",
                "file_path": name,
                "file_position": job.filepos if name and job else None},
            "display_status": {"progress": round(pct, 4),
                               "message": self.fw.message or None},
            "idle_timeout": {"state": "Printing" if active else "Ready"},
            "toolhead": {"estimated_print_time": round(self._ept(), 1),
                         "homed_axes": "xyz"},
            "marlin": dict({
                "firmware": self.fw.version,
                "machine": self.fw.name, "message": self.fw.message,
                "operational": self.operational,
                "why": list(self.fw.why) if state == "paused" else None,
                "time_left": job.left if active and job else None,
                "print_ids": {"print": job.id, "start": job.start}
                if name and job else {},
                "print_time_known": job is None or job.whole},
                **self._details())}
        for n in range(self.has["tools"]):
            out["extruder" + (str(n) if n else "")] = dict(
                self._heater(f"T{n}"), can_extrude=True)
        if self.has["bed"]:
            out["heater_bed"] = self._heater("B")
        if self.has["chamber"]:
            out["temperature_sensor chamber"] = {
                "temperature": self._heater("C")["temperature"]}
        return out

    def _changed(self) -> None:
        """Something changed: pushed to the component, only what differs."""
        self._keep()
        cb = self.notify.get("notify_status_update")
        if cb is None or not self._subscribed or \
                not self.connected.is_set():
            return
        st = json.loads(json.dumps(self._status(), default=str))
        if self._listed and tuple(sorted(st)) != self._listed and \
                self.job is None and self.operational:
            # (a second nozzle, a chamber, first heard of now)
            self._listed = tuple(sorted(st))
            if self.on_connect is not None:
                self._call(self.on_connect)
        diff: Dict[str, Dict[str, Any]] = {}
        for obj, fields in st.items():
            if obj == "toolhead":
                continue        # (its clock ticks: asked for when needed)
            old = self._sent.get(obj) or {}
            ch = {k: v for k, v in fields.items() if old.get(k) != v}
            # The durations tick: sent with other changes
            if set(ch) <= {"print_duration", "total_duration"}:
                continue
            diff[obj] = ch
            self._sent.setdefault(obj, {}).update(ch)
        if not diff:
            return
        if "print_stats" in diff:
            for k in ("print_duration", "total_duration"):
                diff["print_stats"][k] = st["print_stats"][k]
        self._call(cb, diff, self._ept())

    def _call(self, fn: Handler, *args: Any) -> None:
        """In order, one at a time: a cancel must not overtake its start."""
        self._queue.put_nowait((fn, args))
        if self._worker is None or self._worker.done():
            self._worker = asyncio.ensure_future(self._work())

    async def _work(self) -> None:
        while True:
            fn, args = await self._queue.get()
            try:
                r = fn(*args)
                if asyncio.iscoroutine(r):
                    await r
            except Exception:
                log.exception("[pushraker] %s", getattr(fn, "__name__", fn))
            finally:
                self._queue.task_done()

    def _tap(self, kind: str, what: Any) -> None:
        """Debug logging's recording, and the last of it always."""
        if self.tap is not None:
            try:
                self.tap(kind, what)
            except Exception:
                pass

    # ---- the job's file --------------------------------------------------

    def _drop_file(self, name: str) -> None:
        path = str((self.files.pop(name, None) or {}).get("file") or "")
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    async def _file(self, name: str) -> Optional[Dict[str, Any]]:
        """The job's file and what it says, read once for each job."""
        job = self.jobs[-1] if self.jobs else None
        if job is None or job.filename != name or not job.known:
            return None
        have = self.files.get(name)
        if have is not None and have["job"] == job.id:
            return have
        task = self._reads.get(job.id)
        if task is None:
            task = self._reads[job.id] = asyncio.ensure_future(
                self._read(job))
            task.add_done_callback(lambda _t: self._reads.pop(job.id, None))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.info("[pushraker] %s: the file of the print: %s", self.host,
                     type(e).__name__)
            return None

    async def _read(self, job: Job) -> Optional[Dict[str, Any]]:
        folder = self.cache or os.path.join(
            os.path.expanduser("~"), ".cache", "pushraker-marlin")
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, f"job-{next(_FILE_N)}.gcode")
        ok = False
        try:
            if not await self._fetch(job.filename, job.origin, dest):
                return None
            got = await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, read_gcode, dest)
            now = self.jobs[-1] if self.jobs else None
            if now is not job or self._closing:
                return None         # (another print began meanwhile)
            self._drop_file(job.filename)
            got.update(file=dest, job=job.id)
            self.files[job.filename] = got
            ok = True
            self._changed()
            return got
        finally:
            for left in (dest + ".part",) + (() if ok else (dest,)):
                try:
                    os.remove(left)
                except OSError:
                    pass

    async def _metadata(self, name: str) -> Dict[str, Any]:
        f = await self._file(name)
        if not f:
            raise RpcError(f"{name}: no metadata", 404)
        meta = dict(f["meta"], filename=name, size=f["size"],
                    modified=self.jobs[-1].start if self.jobs else 0.)
        if f.get("thumb"):
            base = os.path.basename(name)
            meta["thumbnails"] = [{
                "width": 300, "height": 300, "size": len(f["thumb"]),
                "relative_path": f".thumbs/{base}{f['thumb_ext']}"}]
        return meta


# ---- a G-code file ---------------------------------------------------------

def _cura(path: str) -> Dict[str, Any]:
    """What Cura writes at the top of a file (";TIME:6666", ";LAYER_COUNT:
    120", ";Filament used: 2.05m, 0m"), which pushraker.gmeta doesn't read
    (Moonraker does it for a Klipper printer)."""
    with open(path, "rb") as f:
        head = f.read(gmeta.HEAD_BYTES).decode("utf-8", "replace")
    out: Dict[str, Any] = {}
    m = re.search(r"(?m)^;TIME:(\d{1,9})\s*$", head)
    # (6666 is what Cura writes for "not known yet")
    if m and m.group(1) != "6666":
        out["estimated_time"] = float(m.group(1))
    m = re.search(r"(?m)^;LAYER_COUNT:(\d{1,7})\s*$", head)
    if m:
        out["layer_count"] = int(m.group(1))
    m = re.search(r"(?m)^;Filament used: ([\d.m, ]{1,100})$", head)
    if m:
        used = sum(number(x.strip().rstrip("m")) for x in
                   m.group(1).split(","))
        if used > 0:
            out["filament_total"] = round(used * 1000., 2)
    m = re.search(r"(?m)^;Generated with (Cura)_SteamEngine ([\w.+-]{1,30})",
                  head)
    if m:
        out["slicer"], out["slicer_version"] = m.group(1), m.group(2)
    return out


def read_gcode(path: str) -> Dict[str, Any]:
    """A G-code file's details, where its layers begin and the picture in
    it. Blocking."""
    meta = gmeta.merged(gmeta.from_file(path), _cura(path))
    _m, pauses = jobfile.scan(path, {jobfile.PAUSES})
    layers = list(pauses.clock.layers)
    if layers:
        meta["layer_count"] = len(layers)
    got = thumbs.extract(path)
    data, ext = got if got is not None and len(got[0]) <= THUMB_MAX \
        else (None, "")
    return {"meta": meta, "layers": layers, "thumb": data, "thumb_ext": ext,
            "size": os.path.getsize(path)}


def why(e: BaseException) -> str:
    """A failed connection, in words a user can act on."""
    s = f"{type(e).__name__} {e}".lower()
    if isinstance(e, asyncio.TimeoutError) or "timeout" in s or \
            "timed out" in s:
        return T("marlin.why.timeout", "No answer: timed out")
    if "refused" in s or "cannot connect" in s or "unreachable" in s:
        return T("marlin.why.refused", "Nothing answered at this address")
    if "ssl" in s or "certificate" in s:
        return T("marlin.why.tls", "Its https certificate isn't valid: use "
                 "OctoPrint's http address")
    return T("marlin.why.lost", "Connection lost")
