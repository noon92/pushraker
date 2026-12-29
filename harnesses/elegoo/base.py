# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An Elegoo printer, made to look like a Moonraker to the rest of
pushraker, whichever of the two ways it talks (sdcp.py, cc2.py): the part
both share. As the Bambu connector: MoonrakerClient's interface
(harnesses/moonraker/client.py), so that the Moonraker connector's Shim and
the component run on it unchanged.

  Seen        one look at the printer, in the same words for both ways
  Job         one print: what is known of it, and how it ended. The last
              one is kept in job.json (the connector's folder): both
              printers forget a print's name and id the moment it is over,
              so after a restart of Pushraker only that says which print
              to look up in the printer's own list
  ElegooBase  a print followed from look to look (_follow), print_stats and
              the other Klipper objects from it, changes pushed as
              notify_status_update, faults

How a print ended is only ever what the printer says: the state it is in as
it ends, else its own list of prints (_ended). Where neither says, nothing
is told: a wrong "complete" is worse than none.

Read only but for the light, for "Turn on light for pictures" (set_light),
and a camera that is switched off (wake_camera): printer.gcode.script is accepted and dropped. Every request the two ways send
is in their READS, and what changes something in their CHANGES."""

from __future__ import annotations

import asyncio
import collections
import dataclasses
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.parse
from typing import (Any, Awaitable, Callable, Deque, Dict, List, Optional,
                    Sequence, Tuple)

try:
    from pushraker import webclient
except ImportError:
    # (back to 0.5.0b3 or older without internet: this connector stays)
    import aiohttp as webclient  # type: ignore

from . import camera, codes
from .moonraker import moonraker
from .words import T, in_english, words

# The Moonraker connector's error: the Shim catches that one
RpcError = moonraker().RpcError

log = logging.getLogger(__name__)
Handler = Callable[..., Any]

CONNECT_TIMEOUT = 15.
RECONNECT_MAX = 30.
KEEP_EVERY = 30.            # seconds between looks at job.json
THUMB_MAX = 4 * 1024 * 1024
NAME_MAX = 255
HISTORY = 10                # jobs kept
RECENT = 400                # messages kept for a diagnostics file
# What a printer sends is held in memory only up to a size (characters of
# JSON): one message kept, all of those kept, the merged status
NOTE_MAX, NOTES_MAX = 64 * 1024, 2 * 1024 * 1024
RAW_MAX = 256 * 1024
LOOKS_MAX = 50              # looks waiting to be followed
STEADY = 60.                # a connection that lasted this long was good
# A print that was told to be over is still shown running for a moment
LATE = 10.
# A connection lost for longer than this may have hidden another print
SEEN = 60.
# How long the printer's own list is asked how a print ended (seconds
# after it is found over): it may write the print into it a little later
ASK_AGAIN = (0., 3., 6., 12.)
LIVE_FRESH = 5.
CHAMBER = "temperature_sensor chamber"

# Every live client, by its address: the harness finds its printer's here
CLIENTS: Dict[str, "ElegooBase"] = {}
RUNNING = ("printing", "paused")
# How a job ended -> Klipper's print_stats.state; "" isn't known
STATES = {"completed": "complete", "cancelled": "cancelled",
          "error": "error"}

# What the printers call themselves -> (the key harnesses match on, what
# people call it); the longest name that fits
MODELS = {"centauri carbon 2": ("centauri_carbon_2",
                                "Elegoo Centauri Carbon 2"),
          "centauri 2": ("centauri_2", "Elegoo Centauri 2"),
          "centauri carbon": ("centauri_carbon", "Elegoo Centauri Carbon"),
          "centauri": ("centauri", "Elegoo Centauri")}


def model_of(said: Any) -> Tuple[str, str]:
    """(key, name) for what a printer says its model is; ("", what it says)
    for one that isn't known."""
    s = re.sub(r"\s+", " ", str(said or "")).strip()[:60]
    low = re.sub(r"^elegoo ", "", s.lower())
    for name in sorted(MODELS, key=len, reverse=True):
        if low == name or low.startswith(name + " "):
            return MODELS[name]
    return "", s if s.isprintable() else ""


def number(v: Any, default: float = 0.) -> float:
    """A number of the printer's; never NaN or endless."""
    if isinstance(v, (list, tuple)):
        v = v[-1] if v else None
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return n if n == n and abs(n) < 1e15 else default


def file_name(v: Any) -> str:
    """A print's name: the last part of its path on the printer
    (/local/cube.gcode), "" for one that isn't usable."""
    s = str(v or "").strip().replace("\\", "/").rstrip("/").split("/")[-1]
    if not s or s in (".", "..") or not s.isprintable():
        return ""
    while len(s.encode("utf-8", "replace")) > NAME_MAX:
        root, dot, ext = s.rpartition(".")
        s = root[:-1] + dot + ext if root else s[:-1]
    return s


def serial_of(v: Any) -> str:
    """A serial number or board id, "" for what can't be one."""
    s = str(v or "").strip()
    return s if re.fullmatch(r"[0-9A-Za-z_-]{6,64}", s) else ""


def merge(into: Dict[str, Any], new: Dict[str, Any]) -> None:
    for k, v in new.items():
        if isinstance(v, dict) and isinstance(into.get(k), dict):
            merge(into[k], v)
        else:
            into[k] = v


class Looks:
    """The statuses that came and wait to be followed (_follow can take a
    while: it asks the printer how a print ended). Each that says something
    new is kept, in order: "complete" is often gone with the next message.
    Of those that differ only in progress, the newest."""

    def __init__(self) -> None:
        self._waiting: Deque[Tuple[Any, Optional[str]]] = collections.deque()
        self._came = asyncio.Event()

    def put(self, state: Any, raw: str) -> None:
        w = self._waiting
        if w and (w[-1][0] == state and w[-1][1] is not None
                  or len(w) >= LOOKS_MAX):
            w.pop()
        w.append((state, raw))
        self._came.set()

    def wake(self) -> None:
        """The connection is gone: get() gives None."""
        self._waiting.append((None, None))
        self._came.set()

    def clear(self) -> None:
        self._waiting.clear()

    async def get(self) -> Optional[Dict[str, Any]]:
        while not self._waiting:
            self._came.clear()
            await self._came.wait()
        raw = self._waiting.popleft()[1]
        return None if raw is None else json.loads(raw)


@dataclasses.dataclass
class Seen:
    """What the printer says of its print now."""
    running: bool = False       # a print is on (whatever it is doing)
    idle: bool = False          # nothing at all is going on
    paused: bool = False
    failed: bool = False        # stopped by an error, not over yet
    stopping: bool = False      # being cancelled
    end: str = ""               # "completed" | "cancelled": over, as it says
    file: str = ""
    task: str = ""              # the printer's id of this print
    pct: float = 0.             # 0 to 1
    layer: int = 0
    total: int = 0
    printed: Optional[float] = None     # seconds, by the printer
    left: Optional[float] = None
    used: Optional[float] = None        # mm of filament


class Job:
    """One print."""

    def __init__(self, seen: Seen, start: Optional[float] = None) -> None:
        self.id = secrets.token_hex(6)
        self.filename, self.task = seen.file, seen.task
        self.start = time.time() if start is None else start
        self.end: Optional[float] = None
        self.end_seen = True
        self.status = "in_progress"
        self.state = "printing"
        self.printed = 0.
        self.whole = True           # whether `printed` is all of it
        self.pct = 0.
        self.layer = self.total = 0
        self.used = 0.
        self.left: Optional[float] = None
        self.reason = 0             # why it paused or failed (codes.py)
        self.faults: List[int] = []     # ...the Centauri Carbon 2's
        self.told_reason = 0        # the one its pause was told with
        # The last print's figures, still shown as this one begins
        self.stale: Dict[str, float] = {}
        # What the printer says of the file: estimated_time, layer_count...
        self.meta: Dict[str, Any] = {}
        self.thumb: Optional[bytes] = None
        self.detailed = False       # those were asked for

    @property
    def running(self) -> bool:
        return self.status == "in_progress"

    def look(self, seen: Seen) -> None:
        """One more look at it, while it runs."""
        if not (seen.file or seen.task) and self.task:
            return              # (its figures go with its name, as it ends)
        self.task = self.task or seen.task
        now = {"pct": seen.pct, "layer": float(seen.layer),
               "total": float(seen.total), "printed": seen.printed or 0.}
        for k, old in list(self.stale.items()):
            if now[k] != old:
                del self.stale[k]
        if any(now[k] and k not in self.stale
               for k in ("pct", "layer", "printed")):
            # (the number of layers can be the last print's as well)
            self.stale.pop("total", None)
        if "pct" not in self.stale:
            self.pct = min(1., max(0., seen.pct))
        if "layer" not in self.stale:
            self.layer = max(0, seen.layer)
        if seen.total > 0 and "total" not in self.stale:
            self.total = seen.total
        if seen.printed is not None and "printed" not in self.stale:
            self.printed = max(self.printed, seen.printed)
            self.left = seen.left
        if seen.used is not None:
            self.used = max(self.used, seen.used)

    def over(self, status: str, end: Optional[float] = None,
             at_once: bool = True) -> None:
        self.status = status
        self.end = time.time() if end is None else end
        self.end_seen = at_once or end is not None
        self.whole = self.whole and at_once
        self.left = None
        if status == "completed":
            self.pct = 1.
            self.layer = self.total or self.layer

    def record(self) -> Dict[str, Any]:
        end = self.end or time.time()
        return {"job_id": self.id, "filename": self.filename,
                "status": self.status, "start_time": self.start,
                "end_time": self.end if self.end_seen else None,
                "total_duration": max(0., end - self.start),
                "print_duration": self.printed,
                "print_time_known": self.whole,
                "filament_used": self.used, "metadata": dict(self.meta),
                "exists": True}

    KEPT = ("id", "filename", "task", "start", "end", "end_seen", "status",
            "state", "printed", "whole", "pct", "layer", "total", "used",
            "reason", "told_reason", "faults")

    def kept(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in self.KEPT}

    @classmethod
    def load(cls, d: Any) -> Optional["Job"]:
        try:
            job = cls(Seen(file=file_name(d["filename"]),
                           task=str(d["task"])[:200]), float(d["start"]))
            if not job.filename or not re.fullmatch(
                    r"[0-9a-f]{12}", str(d["id"])):
                return None
            job.id = d["id"]
            job.end = None if d["end"] is None else float(d["end"])
            job.status, job.state = str(d["status"]), str(d["state"])
            for k in ("printed", "pct", "used"):
                setattr(job, k, number(d[k]))
            for k in ("layer", "total", "reason", "told_reason"):
                setattr(job, k, int(d[k]))
            job.whole, job.end_seen = bool(d["whole"]), bool(d["end_seen"])
            job.faults = codes.numbers(d.get("faults") or [])[:50]
            return job
        except (KeyError, TypeError, ValueError):
            return None


# The printer's light, 1 or 0 as its status has it, for pictures
LIGHT = "elegoo_light"
# A status from before a command can come after its answer: one that says
# otherwise so soon after counts only once no other has come for as long again
LIGHT_STALE = 3.


class ElegooBase:
    CONNECTOR = "elegoo"
    # "sdcp" | "cc2"
    WAY = ""
    SCHEME = "elegoo"
    CAMERA_PORT = 0
    # The printer's list of prints tells an error from a cancel
    LIST_KNOWS_ERRORS = False
    # The requests sent, and what each only reads (diagnostics.py)
    READS: Dict[str, str] = {}
    # Those that change something: only when somebody chose it
    CHANGES: Dict[str, str] = {}

    def __init__(self, url: str, api_key: str = "", session: Any = None,
                 username: str = "", password: str = "",
                 agent: str = "") -> None:
        self.url = url.rstrip("/")
        self.api_key = api_key
        self.agent = agent or "pushraker"
        # What the printer is asked by: its mainboard's id (Centauri
        # Carbon) or its serial number (Centauri Carbon 2)
        self.serial = (username or "").strip()
        self.code = (password or "").strip()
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
        self._listed: Tuple[str, ...] = ()
        # What is told, in order, one at a time (_tell_out)
        self._queue: "asyncio.Queue[Any]" = asyncio.Queue()
        self._worker: Optional[asyncio.Task] = None
        # The printer: what it reported (merged), its model and firmware
        self.raw: Dict[str, Any] = {}
        self.attributes: Dict[str, Any] = {}
        self.key, self.model_name = "", ""
        self.firmware = ""
        self.heard = 0.             # monotonic
        self.heard_at = 0.          # by the clock (this machine may sleep)
        # The last messages, for a diagnostics file made after something
        # went wrong
        self.recent: Deque[Any] = collections.deque()
        self._recent_sizes: Deque[int] = collections.deque()
        self._looks = Looks()
        self._no_records = False    # its list isn't asked any more
        # Prints, newest last
        self.jobs: List[Job] = []
        self._last: Optional[Seen] = None
        self._looked = 0.       # when it was last looked at (_follow)
        self._gap = 0.          # not heard of for this long, before now
        self._kept_at = 0.
        self._kept_what: Any = None
        self._details: Dict[str, asyncio.Future] = {}
        # Faults there now, and those told (or there before we looked)
        self._faults: set = set()
        # The live view (live()): viewers, the latest picture
        self._viewers = 0
        # When the camera was asked to stream, and no picture came since
        self._camera_asked = float("-inf")
        self._live_task: Optional[asyncio.Future] = None
        self._live_stop: List[bool] = [False]
        self._frame, self._frame_n, self._frame_at = b"", 0, 0.
        self._frame_cond = asyncio.Condition()
        self.live_error = ""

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
        CLIENTS[self.host] = self
        self._load_kept()
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def close(self) -> None:
        self._closing = True
        if CLIENTS.get(self.host) is self:
            CLIENTS.pop(self.host, None)
        self._keep(True)
        for t in (self._task, self._worker, *self._details.values()):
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
        if self._own_session is not None:
            await self._own_session.close()

    async def login(self) -> None:
        return None

    async def call(self, method: str, params: Optional[Dict[str, Any]] = None,
                   timeout: float = 30.) -> Any:
        p = params or {}
        if method == "printer.info":
            return {"state": "ready" if self.connected.is_set() else
                    "startup", "state_message": "Printer is ready",
                    "hostname": self.model_name or "Elegoo",
                    "software_version": self.firmware, "app": "Elegoo"}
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
            return {"webcams": []}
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
        raise RpcError(f"{method}: not on an Elegoo printer", -32601)

    async def http_json(self, method: str, path: str, **kw: Any) -> Any:
        raise RpcError("no Moonraker on this printer")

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
                       limit: int = THUMB_MAX) -> bool:
        """The print's picture (.thumbs/...). Its G-code can't be had: the
        printer doesn't serve files while it prints."""
        rel = urllib.parse.unquote(path.split("/server/files/gcodes/", 1)[-1])
        job = self.jobs[-1] if self.jobs else None
        if "/.thumbs/" not in "/" + rel or job is None or not job.thumb or \
                self._thumb_path(job) != rel or len(job.thumb) > limit:
            return False
        try:
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            with open(dest + ".part", "wb") as out:
                out.write(job.thumb)
            os.replace(dest + ".part", dest)
        except OSError as e:
            log.info("[pushraker] %s: the print's picture: %s", self.host, e)
            return False
        return True

    # ---- to be done by each way -----------------------------------------

    async def _connect(self) -> None:
        """Connected, and the printer's first status read. Raises with the
        reason."""
        raise NotImplementedError

    async def _watch(self) -> None:
        """Until the connection is lost: raises then."""
        raise NotImplementedError

    async def _hang_up(self) -> None:
        raise NotImplementedError

    def _alive(self) -> bool:
        """Whether the printer still answers this connection."""
        return True

    async def _history(self, task: str) -> Optional[Dict[str, Any]]:
        """What the printer's own list has of a print: {"status":
        "completed" | "cancelled" | "error" | "" (not in it, or not said),
        "reason", "end"}. None: no answer."""
        return None

    async def _why(self, job: Job, seen: Seen) -> None:
        """Job.reason: why it paused or failed, where that is asked for."""

    async def _file_details(self, job: Job) -> None:
        """Job.meta and Job.thumb, from what the printer knows."""

    def _objects(self) -> Dict[str, Dict[str, Any]]:
        """The temperatures and the like, as Klipper's objects."""
        return {}

    def _more(self) -> Dict[str, Any]:
        """More for the "elegoo" object (what templates see)."""
        return {}

    # ---- the connection --------------------------------------------------

    async def _run(self) -> None:
        delay = 1.
        while not self._closing:
            up = 0.
            try:
                await self._connect()
                up = time.monotonic()
                self.last_error = ""
                self.connected.set()
                # (another printer may be stored with this address too)
                CLIENTS[self.host] = self
                self._subscribed = False
                if self.on_connect:
                    await self.on_connect()
                await self._watch()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = words(e) or type(e).__name__
                log.info("[pushraker] %s: %s", self.host,
                         in_english(e) or type(e).__name__)
                delay = max(delay, float(getattr(e, "wait", 0.)))
            finally:
                await self._down()
            if self._closing:
                break
            if up and time.monotonic() - up >= STEADY:
                # (one that lets Pushraker in and drops it at once is
                # asked less and less often)
                delay = 1.
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def _down(self) -> None:
        was = self.connected.is_set()
        self.connected.clear()
        try:
            await self._hang_up()
        except Exception:
            pass
        self._keep(True)
        if was and self.on_disconnect:
            try:
                await self.on_disconnect()
            except Exception:
                log.exception("[pushraker] on_disconnect")

    def _hear(self, what: Any, note: bool = True, size: int = 0) -> None:
        """A message came, `size` characters long. `note`: it says
        something new."""
        now = time.time()
        if self.heard_at:
            self._gap = max(self._gap, now - self.heard_at)
        self.heard, self.heard_at = time.monotonic(), now
        if note:
            if size > NOTE_MAX:
                what, size = f"(a message of {size} characters)", 40
            self.recent.append({"t": round(now, 2), "msg": what})
            self._recent_sizes.append(size)
            while len(self.recent) > RECENT or \
                    sum(self._recent_sizes) > NOTES_MAX:
                self.recent.popleft()
                self._recent_sizes.popleft()
        if self.tap is not None:
            try:
                self.tap(self.WAY, what)
            except Exception:
                pass

    # ---- the light for pictures (pushraker.lights) -----------------------

    # As the printer said last, and as a command of Pushraker's made it
    # since: (on, when)
    _light_told: Tuple[Optional[bool], float] = (None, 0.)
    _light_made: Tuple[Optional[bool], float] = (None, float("-inf"))

    def _light_says(self, v: Any) -> None:
        n = number(v, -1.)
        if n >= 0:
            self._light_told = (n > 0, time.monotonic())

    def _light_now(self) -> Optional[bool]:
        """None: this printer doesn't say."""
        (told, at), (made, since) = self._light_told, self._light_made
        if told is None or made is None:
            return told
        if at <= since or told != made and at < since + LIGHT_STALE and \
                time.monotonic() < since + 2 * LIGHT_STALE:
            return made
        return told

    async def set_light(self, _name: str, want: Sequence[
            Tuple[float, float, float, float]]) -> None:
        """Raises with the printer's reason when it refuses, TimeoutError
        when it doesn't answer."""
        on = max(want[0]) > .5
        await self._switch_light(on)
        self._light_made = (on, time.monotonic())

    async def _switch_light(self, on: bool) -> None:
        raise NotImplementedError

    def _merged(self, new: Dict[str, Any]) -> Optional[str]:
        """What came added to self.raw; the whole as JSON, or None (and
        nothing added) when that would be too much for a status."""
        try:
            raw = json.loads(json.dumps(self.raw))
            merge(raw, new)
            text = json.dumps(raw)
        except (ValueError, RecursionError):
            return None
        if len(text) > RAW_MAX:
            return None
        self.raw = raw
        return text

    def _named(self, model: Any, firmware: Any) -> None:
        """The printer said its model."""
        if model:
            self.key, self.model_name = model_of(model)
        if firmware:
            self.firmware = str(firmware)[:40]

    def _check_serial(self, said: Any) -> None:
        """The id the printer names: another printer's is refused. (Kept as
        this printer's by _connected only.)"""
        s = serial_of(said)
        if not s:
            return
        if self.identity is not None and \
                self.identity.serial_other(s, self.CONNECTOR):
            raise RpcError(self.identity.serial_refused(s, self.CONNECTOR))
        self.serial = s

    def _connected(self) -> None:
        """It let us in and sent its status: this is the printer."""
        if self.identity is not None and self.serial:
            self.identity.serial_good(self.serial)

    # ---- the print, from look to look ------------------------------------

    @property
    def job(self) -> Optional[Job]:
        """The print that is on, if one is."""
        j = self.jobs[-1] if self.jobs else None
        return j if j is not None and j.running else None

    @staticmethod
    def _another(job: Job, seen: Seen) -> bool:
        """Whether that is certainly another print than `job`."""
        if job.task and seen.task:
            return job.task != seen.task
        if seen.file and seen.file != job.filename:
            return True
        return not (job.task or seen.task) and seen.printed is not None \
            and "printed" not in job.stale \
            and seen.printed + SEEN < job.printed

    async def _follow(self, seen: Seen) -> None:
        """One look at the printer. One at a time, in order (_connect and
        _watch wait for it)."""
        job, gap, self._gap = self.job, self._gap, 0.
        before, self._last = self._last, seen
        try:
            await self._look(seen, before, job, gap)
        except RpcError:
            self._gap = max(self._gap, gap)     # (looked at again)
            raise
        finally:
            self._looked = time.time()

    async def _look(self, seen: Seen, before: Optional[Seen],
                    job: Optional[Job], gap: float) -> None:
        if seen.running:
            if job is not None and self._another(job, seen):
                await self._ended(job, seen, gap)
                job = None
            if job is None:
                job = self._begins(seen, before, gap)
                if job is None:
                    self._changed()
                    return
            state = "paused" if seen.paused or seen.failed else "printing"
            if seen.stopping:
                # (cancelled while paused: it isn't resumed for that)
                state = job.state
            if state != job.state:
                if state == "paused":
                    await self._why(job, seen)
                else:
                    job.reason, job.faults = 0, []
                job.state = state
            job.look(seen)
            if not job.detailed:
                # (a new print, or one from before a restart)
                job.detailed = True
                self._details[job.id] = asyncio.ensure_future(
                    self._detail(job))
        elif job is not None:
            if seen.end and not (seen.task and job.task
                                 and seen.task != job.task) and (
                    gap <= SEEN or seen.task and seen.task == job.task):
                await self._ends(job, seen)
            elif seen.end or seen.idle:
                await self._ended(job, seen, gap)
        self._changed()

    def _begins(self, seen: Seen, before: Optional[Seen], gap: float
                ) -> Optional[Job]:
        """The print the printer has now, when it's a new one."""
        if not seen.file:
            return None         # (its name comes with the next look)
        last = self.jobs[-1] if self.jobs else None
        if last is not None and seen.task and last.task == seen.task:
            if not last.status:
                # Nobody could say how it ended, and it goes on (resumed
                # after a power cut): the same print
                last.status, last.end, last.end_seen = "in_progress", None, \
                    True
                last.whole = False
                last.state = "printing"
                self._keep(True)
                return last
            if time.time() - (last.end or 0.) < LATE:
                return None     # (a late message of the print just over)
        start = time.time() - (seen.printed or 0.)
        job = Job(seen, start)
        if gap > SEEN and before is not None and seen.printed and \
                seen.printed != before.printed:
            pass                # (begun while it couldn't be reached)
        elif before is not None and not before.running:
            # The last print's figures are shown until this one's come
            job.start = time.time()
            job.stale = {k: v for k, v in (
                ("pct", before.pct), ("layer", float(before.layer)),
                ("total", float(before.total)),
                ("printed", before.printed or 0.)) if v}
        self.jobs = (self.jobs + [job])[-HISTORY:]
        self._keep(True)
        return job

    async def _ends(self, job: Job, seen: Seen) -> None:
        """Over, and the printer says how."""
        status = seen.end
        # Its last seconds: the printer still shows its time
        last = seen.printed or 0.
        if job.printed < last <= job.printed + 2 * SEEN + (
                time.time() - self._looked):
            job.printed = last
        if status == "cancelled" and self.LIST_KNOWS_ERRORS and job.task:
            # Stopped by a person, or by an error? Its own list may know
            how = await self._history(job.task)
            if how is not None and how["status"] == "error":
                status = "error"
                job.reason = how.get("reason") or job.reason
        elif status == "error" and not (job.reason or job.faults):
            await self._why(job, seen)
        self._over(job, status, None, True)

    async def _ended(self, job: Job, seen: Seen, gap: float) -> None:
        """Over, and what the printer says now doesn't say how: its own
        list of prints does, or nobody."""
        how: Optional[Dict[str, Any]] = None
        # (as it connects, not for long: nothing else is told meanwhile)
        waits = ASK_AGAIN if self.connected.is_set() else ASK_AGAIN[:2]
        for wait in waits if job.task else ():
            if wait:
                await asyncio.sleep(wait)
            how = await self._history(job.task)
            if how is not None and how["status"] or self._no_records:
                break
            if how is not None and (gap > SEEN or seen.running):
                break       # (over for a while: its list won't change)
        if how is None and job.task and not self._alive():
            # Nobody heard the question: asked again once reconnected
            raise RpcError(no_answer())
        if how is None or not how["status"]:
            log.info("[pushraker] %s: %s is over; the printer doesn't say "
                     "how it ended", self.host, job.filename)
            self._over(job, "", None, gap <= SEEN)
            return
        if how["status"] == "error":
            job.reason = how.get("reason") or job.reason
        end = how.get("end")
        # (by the printer's clock, which can be wrong: only one that lies
        # between the last look at the print and now)
        now = time.time()
        if end is not None and not now - gap - SEEN <= end <= now + SEEN:
            end = None
        self._over(job, how["status"], min(end, now) if end else None,
                   gap <= SEEN)

    def _over(self, job: Job, status: str, end: Optional[float],
              at_once: bool) -> None:
        job.over(status, end, at_once)
        self._keep(True)

    async def _detail(self, job: Job) -> None:
        try:
            await asyncio.wait_for(self._file_details(job), 30.)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.info("[pushraker] %s: details of the print: %s", self.host,
                     in_english(e) or type(e).__name__)
        finally:
            self._details.pop(job.id, None)
            self._changed()

    # -- job.json --

    def _path(self, name: str) -> str:
        return os.path.join(self.cache, name) if self.cache else ""

    def _keep(self, now: bool = False) -> None:
        """What a restart of Pushraker has to know, written when it changed
        (a print's progress: every KEEP_EVERY)."""
        path = self._path("job.json")
        if not path or not now and time.monotonic() - self._kept_at < \
                KEEP_EVERY:
            return
        last = self.jobs[-1] if self.jobs else None
        what = {"job": last.kept() if last is not None else None,
                "heard": round(self.heard_at) if self.job else 0}
        self._kept_at = time.monotonic()
        if last is None and self._kept_what is None or \
                what == self._kept_what:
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
        try:
            with open(self._path("job.json"), encoding="utf-8") as f:
                d = json.load(f)
            job = Job.load(d.get("job"))
            if job is not None:
                self.jobs = [job]
                self.heard_at = number(d.get("heard"))
        except (OSError, ValueError, AttributeError):
            pass

    # ---- faults ----------------------------------------------------------

    def _fault(self, fault: Dict[str, Any]) -> None:
        cb = self.notify.get("notify_exception_notification")
        if cb is not None and self.connected.is_set():
            self._call(cb, fault)

    # ---- Klipper-style status --------------------------------------------

    def _ept(self) -> float:
        return time.monotonic() - self._t0

    def _job_fault(self, job: Job) -> Optional[Dict[str, Any]]:
        """The fault behind a pause or a failure, as the component knows
        it: told with it, not a second time by itself. Not a runout, which
        is a pause with its reason."""
        if job.reason and job.reason not in codes.RUNOUT_REASONS:
            return codes.reason_fault(job.reason)
        for n in job.faults:
            if n not in codes.RUNOUT_CODES:
                return codes.error_fault(n)
        return None

    def _status(self) -> Dict[str, Dict[str, Any]]:
        job = self.jobs[-1] if self.jobs else None
        state = "standby" if job is None else job.state if job.running \
            else STATES.get(job.status, "standby")
        if job is not None and state == "standby":
            job = None          # (over, nobody knows how: nothing to show)
        name = job.filename if job is not None else ""
        active = state in RUNNING
        pct = job.pct if job is not None else 0.
        fault = self._job_fault(job) if job is not None and state in (
            "paused", "error") else None
        message = ""
        if state == "error" and job is not None:
            message = fault["message"] if fault else codes.runout() \
                if job.reason or job.faults else ""
            if fault and fault["code"] == job.told_reason:
                fault = None    # (its pause was told with it already)
        out: Dict[str, Dict[str, Any]] = {
            "webhooks": {"state": "ready",
                         "state_message": "Printer is ready"},
            "print_stats": {
                "state": state, "filename": name,
                "print_duration": round(job.printed, 1) if job else 0.,
                "total_duration": round((job.end or time.time())
                                        - job.start, 1) if job else 0.,
                "filament_used": round(job.used, 1) if job else 0.,
                "message": message, "exception": fault,
                "info": {"total_layer": job.total or None if job else None,
                         "current_layer": job.layer
                         if job and (job.total or job.layer) else None}},
            "virtual_sdcard": {
                "progress": round(pct, 4), "is_active": state == "printing",
                "file_path": name, "file_position": 0},
            "display_status": {"progress": round(pct, 4), "message": None},
            "idle_timeout": {"state": "Printing" if active else "Ready"},
            "toolhead": {"estimated_print_time": round(self._ept(), 1),
                         "homed_axes": "xyz"},
            "elegoo": dict({
                "way": self.WAY, "model": self.model_name,
                "firmware": self.firmware,
                "failed": bool(active and self._last and self._last.failed),
                "reason": job.reason if job and state != "printing" else 0,
                "faults": list(job.faults) if job and state != "printing"
                else [],
                "time_left": job.left if active and job else None,
                "print_ids": dict({"task": job.task} if job.task else
                                  {"print": job.id},
                                  start=str(job.start)) if job else {},
                "print_time_known": job is None or job.whole},
                **self._more()),
            "elegoo_model " + (self.key or "unknown"): {
                "name": self.model_name}}
        out.update(self._objects())
        light = self._light_now()
        if light is not None:
            out[LIGHT] = {"value": int(light)}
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
                self.job is None:
            # (what it has isn't what it had: a Canvas plugged in)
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
        ps = diff.get("print_stats")
        if ps is not None:
            for k in ("print_duration", "total_duration"):
                ps[k] = st["print_stats"][k]
            job = self.job
            if job is not None and ps.get("state") == "paused":
                job.told_reason = int((st["print_stats"]["exception"] or {})
                                      .get("code") or 0)
        self._call(cb, diff, self._ept())

    def _call(self, fn: Handler, *args: Any) -> None:
        """In order, one at a time: a cancel must not overtake its start."""
        self._queue.put_nowait((fn, args))
        if self._worker is None or self._worker.done():
            self._worker = asyncio.ensure_future(self._tell_out())

    async def _tell_out(self) -> None:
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

    # ---- the print's details ---------------------------------------------

    @staticmethod
    def picture_kind(data: Any) -> str:
        """"png" or "jpg" for a picture, "" for anything else."""
        if not isinstance(data, bytes) or len(data) > THUMB_MAX:
            return ""
        return "png" if data.startswith(b"\x89PNG\r\n\x1a\n") else \
            "jpg" if data.startswith(b"\xff\xd8\xff") else ""

    def _thumb_path(self, job: Job) -> str:
        return f".thumbs/{job.id}.{self.picture_kind(job.thumb)}"

    async def _metadata(self, name: str) -> Dict[str, Any]:
        job = self.jobs[-1] if self.jobs else None
        if job is None or job.filename != name:
            raise RpcError(f"{name}: no metadata", 404)
        task = self._details.get(job.id)
        if task is not None:
            # (asked for as it began)
            await asyncio.wait([task], timeout=12.)
        meta = dict(job.meta, filename=name, size=0, modified=job.start)
        if job.total:
            meta.setdefault("layer_count", job.total)
        if self.picture_kind(job.thumb):
            meta["thumbnails"] = [{
                "width": 300, "height": 300, "size": len(job.thumb or b""),
                "relative_path": self._thumb_path(job)}]
        return meta

    # ---- the camera ------------------------------------------------------

    def snapshot(self) -> bytes:
        """Blocking: called in a thread. While someone watches the live
        view, its newest picture (no second connection to the camera)."""
        if self._frame and self._live_task is not None \
                and not self._live_task.done() \
                and time.monotonic() - self._frame_at < LIVE_FRESH:
            return self._frame
        jpg = camera.snapshot(self.host, self.CAMERA_PORT, self.wake_camera)
        self._camera_asked = float("-inf")
        return jpg

    def wake_camera(self) -> None:
        """The camera is open and sends no picture: the printer asked to
        switch it on, where it has a request for that. Blocking: called in
        a thread, once at most for each picture or live view."""

    async def live(self) -> Any:
        """The camera's pictures for Pushraker's live view: one connection
        to the printer however many watch, open only while someone does."""
        self._viewers += 1
        try:
            if self._live_task is not None and not self._live_task.done() \
                    and self._live_stop[0]:
                # (one told to stop as its last viewer left: waited out)
                await asyncio.wait([self._live_task], timeout=10)
            if self._live_task is None or self._live_task.done():
                self._live_stop = [False]
                self._live_task = self._live_run(self._live_stop)
            seen, task = -1, self._live_task
            while not self._closing:
                async with self._frame_cond:
                    await self._frame_cond.wait_for(
                        lambda: self._frame_n != seen or task.done())
                if self._frame_n == seen or task.done():
                    break           # the camera stopped
                seen = self._frame_n
                yield self._frame
        finally:
            self._viewers -= 1
            if self._viewers <= 0:
                self._live_stop[0] = True

    def _live_run(self, stop: List[bool]) -> "asyncio.Future[None]":
        """The camera read in a thread of its own; done when it ends."""
        loop = asyncio.get_running_loop()
        done: "asyncio.Future[None]" = loop.create_future()

        async def show(jpg: Optional[bytes]) -> None:
            if jpg is None and not done.done():
                done.set_result(None)
            async with self._frame_cond:
                if jpg is not None:
                    self._frame, self._frame_n = jpg, self._frame_n + 1
                    self._frame_at = time.monotonic()
                self._frame_cond.notify_all()

        def pump() -> None:
            try:
                # (as every thread of pushraker's: never ahead of a print)
                from pushraker import lowprio
                lowprio.lower_this_thread()
            except Exception:
                pass
            self.live_error = ""
            shown = 0.
            try:
                for jpg in camera.frames(self.host, self.CAMERA_PORT,
                                         lambda: stop[0] or self._closing,
                                         wake=self.wake_camera):
                    self._camera_asked = float("-inf")
                    # (about ten a second come: five are plenty)
                    if time.monotonic() - shown < .2:
                        continue
                    shown = time.monotonic()
                    asyncio.run_coroutine_threadsafe(
                        show(jpg), loop).result(10)
            except Exception as e:
                self.live_error = words(e)
                log.info("[pushraker] %s camera: %s", self.host,
                         in_english(e))
            try:
                asyncio.run_coroutine_threadsafe(show(None), loop)
            except RuntimeError:
                pass
        threading.Thread(target=pump, daemon=True,
                         name="pushraker-elegoo-live").start()
        return done


class HungUp(asyncio.TimeoutError):
    """The connection went while an answer was waited for."""


async def answer(f: "asyncio.Future[Any]", timeout: float) -> Any:
    """What the printer answered. A TimeoutError: nothing in time; HungUp:
    the connection went (_hang_up cancels `f`). Cancelled only when the
    task that waits is: asyncio.wait_for can't tell the two apart."""
    done, _ = await asyncio.wait([f], timeout=timeout)
    if not done:
        raise asyncio.TimeoutError()
    if f.cancelled():
        raise HungUp()
    return f.result()


class Refused(RpcError):
    """The printer didn't let us in: tried again only after `wait`."""

    def __init__(self, message: str, wait: float = 0.) -> None:
        super().__init__(message)
        self.wait = wait


def no_answer() -> str:
    return T("elegoo.connect.no_answer", "no answer from the printer")


def dropped() -> str:
    return T("elegoo.connect.dropped", "the connection dropped")
