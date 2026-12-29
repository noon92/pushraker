# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A Prusa printer, asked over PrusaLink (protocol.py) and made to look like
a Moonraker to the rest of pushraker. As the Bambu connector: MoonrakerClient's
interface (harnesses/moonraker/client.py), so that the Moonraker connector's
Shim and the component run on it unchanged.

  Job          one print: what is known of it, and how it ended. The last one
               is kept in job.json (the connector's folder), so that a restart
               of Pushraker finds the print it followed
  PrusaClient  asks, follows the print, and answers what the Shim asks

What is asked (GET only, see GETS), one request at a time:
  /api/v1/status   every 3 s during a print, every 10 s otherwise
  /api/v1/job, /api/job   once as a print begins: its file's name; whether it
                   isn't being cancelled already
  /thumb/l/...     once for each print: the picture in its file
  /api/version, /api/v1/info   once for each connection: which printer it is

PrusaLink says only that a printer needs attention, not why; it has no
layers, no error codes and no texts. What it doesn't say isn't guessed."""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import os
import re
import secrets
import time
import urllib.parse
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

try:
    from pushraker import webclient
    _asked: Any = str
except ImportError:
    # (back to 0.5.0b3 or older without internet: this connector stays)
    import aiohttp as webclient  # type: ignore

    def _asked(url: str) -> Any:
        # (the login is for the address letter for letter)
        from yarl import URL
        return URL(url, encoded=True)

from . import protocol
from .moonraker import moonraker
from .protocol import BadAnswer, Status
from .words import T, in_english

# The Moonraker connector's error: the Shim catches that one
RpcError = moonraker().RpcError

log = logging.getLogger(__name__)
Handler = Callable[..., Any]

STATUS, JOB, OLD_JOB, VERSION, INFO = GETS = (
    "/api/v1/status", "/api/v1/job", "/api/job", "/api/version",
    "/api/v1/info")
THUMB = "/thumb/l/"
JSON_MAX, THUMB_MAX = 64 * 1024, 2 * 1024 * 1024
ANSWER_TIME = 10.           # seconds for one whole answer
GAP = .3                    # ...between two requests
PERIOD_BUSY, PERIOD_IDLE = 3., 10.
# Lost: no usable answer this many times in a row, for this long. (The web
# server has a few places only, and other programs ask it too)
LOST_TRIES, LOST_AFTER = 3, 15.
RECONNECT_MIN, RECONNECT_MAX = 2., 30.
REFUSED_WAIT = 60.          # a wrong password isn't tried more often
# A print is over once the printer has said IDLE for this long: it can say so
# for a moment as one begins (printer_state.cpp:399, PrintInit). After a
# restart of the printer longer: it finds the print it was at (power panic)
IDLE_SURE, IDLE_RESTARTED = 5., 60.
# No print is on (a question before one begins, somebody at the screen):
# told when it still stands after this long. During a print: at once
ATTENTION_WAIT = 10.
# ATTENTION again within this long is the same one: the next question of the
# same dialogue. Unless it then stays this long: told again, once
ATTENTION_AGAIN = 30.
# "About now", for a pause or filament change that is in the file (its
# M73 C counts minutes)
CHANGE_NOW = 60.
NAME_TRIES = 3              # looks at a print's name before it goes unnamed
THUMB_WAIT = 8.
KEEP_EVERY = 30.
HISTORY = 10
RECENT = 600

# Every live client, by its address: the harness finds its printer's here
CLIENTS: Dict[str, "PrusaClient"] = {}

ENDED = ("completed", "cancelled")
# How a job ended -> Klipper's print_stats.state; "" isn't known
ENDS = {"completed": "complete", "cancelled": "cancelled", "error": "error"}


class Refused(Exception):
    """The password isn't right."""


def not_known() -> str:
    """The text of a print that is over, and nothing says how: told as an
    error (somebody should look), never as complete."""
    return T("prusa.unseen", "Whether the print finished isn't known: its "
             "end wasn't seen")


def restarted_away() -> str:
    return T("prusa.restart.gone", "The printer was restarted during the "
             "print (a power cut, for example), and the print didn't go on")


class Job:
    """One print job. `pid`: the printer's own number for it, one higher for
    each (marlin_server.cpp:2399), questions before it begins included."""
    KEPT = ("id", "pid", "filename", "start", "end", "end_seen", "status",
            "state", "printed", "pct", "error", "why")

    def __init__(self, pid: int, filename: str, start: float) -> None:
        self.id = secrets.token_hex(6)
        self.pid, self.filename, self.start = pid, filename, start
        self.end: Optional[float] = None
        self.end_seen = True
        self.status, self.state = "in_progress", "printing"
        self.printed = self.pct = 0.
        self.error = ""
        self.why = ""           # paused: "restart"; "" isn't known
        self.left: Optional[float] = None
        self.change_in: Optional[float] = None
        self.thumb_at, self.thumb = "", b""

    @property
    def running(self) -> bool:
        return self.status == "in_progress"

    def over(self, status: str, error: str = "", seen: bool = True) -> None:
        self.status, self.error, self.end_seen = status, error, seen
        self.end = time.time()
        self.left = self.change_in = None
        if status == "completed":
            self.pct = 1.

    def record(self) -> Dict[str, Any]:
        end = self.end or time.time()
        return {"job_id": self.id, "filename": self.filename,
                "status": self.status, "start_time": self.start,
                "end_time": self.end if self.end_seen else None,
                "total_duration": max(0., end - self.start),
                "print_duration": self.printed,
                "filament_used": 0., "metadata": {}, "exists": True}

    def kept(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in self.KEPT}

    @classmethod
    def load(cls, d: Any) -> Optional["Job"]:
        try:
            job = cls(int(d["pid"]), protocol.job_name(d["filename"]),
                      float(d["start"]))
            if not re.fullmatch(r"[0-9a-f]{12}", str(d["id"])) or \
                    not job.filename or d["status"] not in (
                        "in_progress", "", *ENDS) or d["state"] not in (
                        "printing", "paused"):
                return None
            job.id, job.status, job.state = d["id"], d["status"], d["state"]
            job.end = None if d["end"] is None else float(d["end"])
            job.end_seen = d["end_seen"] is True
            job.printed, job.pct = float(d["printed"]), float(d["pct"])
            job.error, job.why = str(d["error"]), str(d["why"])
            return job
        except (KeyError, TypeError, ValueError, OverflowError):
            return None


class PrusaClient:
    CONNECTOR = "prusa"
    LATE_FILES = False

    def __init__(self, url: str, api_key: str = "", session: Any = None,
                 username: str = "", password: str = "",
                 agent: str = "") -> None:
        # (username: the serial number, once it is known)
        self.url = url.rstrip("/")
        self.base = "http://" + re.sub(r"^\w+://", "", self.url)
        self.serial = (username or "").strip().upper()
        self.password = (password or "").strip()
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
        self._asking = asyncio.Lock()
        self._asked_at = 0.
        self._nonce = ""
        self._refusals = -1         # -1: the password was never right yet
        # The part of a nonce that is new after each start of the printer
        self.boot = ""
        self._restarted = False     # ...it was, and its print isn't clear
        self.restarts = 0
        # What it says of itself; kept, so that it is known while it is off
        self.firmware = self.model_key = self.model_name = ""
        self.mmu: Optional[bool] = None
        self.nozzle: Optional[float] = None
        self.now: Optional[Status] = None
        self.jobs: List[Job] = []
        self._nameless = (0, 0)     # (a print, looks at its name)
        self._idle_at: Optional[float] = None
        # Its print wasn't watched for a while (no connection, Pushraker
        # restarted), and hasn't been seen going since
        self._unwatched = True
        self._change_in: Optional[float] = None
        # ATTENTION: since when, whether told, when it was last seen
        self._attention_at: Optional[float] = None
        self._attention_told = False
        self._attention_seen = -1e9
        self._attention_n = 0
        self._later: List[Tuple[str, int]] = []
        self._error_told = False
        self._thumb_task: Optional[asyncio.Task] = None
        self._kept_at = 0.
        self._kept_what: Any = None
        # The last changes of state, for a diagnostics download made after
        # something went wrong (diagnostics.py)
        self.recent: "collections.deque[Any]" = collections.deque(
            maxlen=RECENT)
        self._recent_was: Any = None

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
        for t in (self._task, self._worker, self._thumb_task):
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
                    "hostname": self.model_name or self.host,
                    "software_version": self.firmware, "app": "PrusaLink"}
        if method == "printer.objects.list":
            return {"objects": sorted(self._status())}
        if method in ("printer.objects.query", "printer.objects.subscribe"):
            st = self._status()
            if method.endswith("subscribe"):
                self._subscribed = True
                self._sent = json.loads(json.dumps(st))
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
        raise RpcError(f"{method}: not on a Prusa printer", -32601)

    async def http_json(self, method: str, path: str, **kw: Any) -> Any:
        raise RpcError("no Moonraker on a Prusa printer")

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
        """The print's picture (.thumbs/...). Never its G-code: a large file,
        from a small web server that is printing it."""
        rel = urllib.parse.unquote(path.split("/server/files/gcodes/", 1)[-1])
        job = self.jobs[-1] if self.jobs else None
        if job is None or not job.thumb or rel != self._thumb_path(job) or \
                len(job.thumb) > limit:
            return False
        try:
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            with open(dest + ".part", "wb") as out:
                out.write(job.thumb)
            os.replace(dest + ".part", dest)
        except OSError as e:
            log.info("[pushraker] %s: the print's picture: %s", self.host,
                     type(e).__name__)
            return False
        return True

    # ---- PrusaLink -----------------------------------------------------------

    async def get(self, path: str, most: int = JSON_MAX) -> Tuple[int, bytes]:
        """(status, body): the only place that asks the printer. A redirect
        isn't followed: the login would go with it."""
        if path not in GETS and not path.startswith(THUMB):
            raise ValueError("not one of the paths that are asked")
        async with self._asking:
            for attempt in (1, 2):
                wait = self._asked_at + GAP - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                try:
                    status, body, nonce = await asyncio.wait_for(
                        self._get(path, most), ANSWER_TIME)
                finally:
                    self._asked_at = time.monotonic()
                if status != 401:
                    self._refusals = 0
                    return status, body
                # No nonce yet, or one that is over 300 seconds old, or the
                # printer was restarted
                if not nonce:
                    raise BadAnswer
                self._nonce = nonce
                if attempt == 2 or not self.password:
                    raise Refused
                self._booted(nonce[:8])
            raise Refused

    async def _get(self, path: str, most: int) -> Tuple[int, bytes, str]:
        headers = {"Accept": "application/json"} if path in GETS else {}
        if self._nonce:
            headers["Authorization"] = protocol.digest(
                self.password, self._nonce, path)
        async with self.session.get(
                _asked(self.base + path), headers=headers,
                allow_redirects=False) as r:
            body = b""
            async for chunk in r.content.iter_chunked(16384):
                body += chunk
                if len(body) > most:
                    raise BadAnswer
            return r.status, body, protocol.nonce_of(
                r.headers.getall("WWW-Authenticate", [])) \
                if r.status == 401 else ""

    def _booted(self, boot: str) -> None:
        """The first half of a nonce: another one means that the printer was
        restarted since (switched off, a power cut, a crash)."""
        if self.boot and boot != self.boot:
            self.restarts += 1
            self._restarted = self.job is not None
            log.info("[pushraker] %s: the printer was restarted", self.host)
        self.boot = boot

    async def ask(self, path: str) -> Optional[Dict[str, Any]]:
        """What it answers; None for "there is none" (204) and for a path
        this firmware doesn't have."""
        status, body = await self.get(path)
        if status in (204, 404):
            return None
        if status != 200:
            raise BadAnswer
        d = protocol.parse(body)
        # (which printer it is stays out of the recordings)
        self._tap(path, {k: v for k, v in d.items()
                         if k not in ("serial", "hostname")})
        return d

    # ---- the connection --------------------------------------------------

    async def _run(self) -> None:
        delay = RECONNECT_MIN
        while not self._closing:
            try:
                await self._hello()
                delay = RECONNECT_MIN
                await self._watch()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = why(e)
                log.info("[pushraker] %s: %s", self.host,
                         in_english(self.last_error))
                if isinstance(e, Refused):
                    # (one that was right before is tried again soon, once)
                    first, self._refusals = self._refusals == 0, 1
                    if not first:
                        delay = REFUSED_WAIT
            finally:
                await self._down()
            if self._closing:
                break
            await asyncio.sleep(delay)
            delay = min(max(delay, RECONNECT_MIN) * 2, RECONNECT_MAX)

    async def _hello(self) -> None:
        """Which printer answers, and what it is doing."""
        serial, mmu, nozzle = protocol.info_of(await self.ask(INFO) or {})
        if serial and self.serial and serial != self.serial:
            raise RpcError(T("prusa.why.other", "Another printer answers at "
                             "this address"))
        self.serial = serial or self.serial
        self.mmu, self.nozzle = mmu, nozzle
        fw, key, name = protocol.version_of(await self.ask(VERSION) or {})
        self.firmware = fw or self.firmware
        if key:
            self.model_key, self.model_name = key, name
        await self._look()
        self.last_error = ""
        self.connected.set()
        if self.on_connect:
            await self.on_connect()
        later, self._later = self._later, []
        for text, level in later:
            self._warn(text, level)
        self._tell_attention()
        self._keep(True)

    async def _watch(self) -> None:
        """Until the printer is lost: raises then."""
        failed, since = 0, 0.
        while True:
            busy = self.job is not None or self._attention_at is not None
            await asyncio.sleep(PERIOD_BUSY if busy or failed
                                else PERIOD_IDLE)
            try:
                await self._look()
            except (asyncio.CancelledError, Refused):
                raise
            except Exception:
                failed += 1
                since = since or time.monotonic()
                if failed >= LOST_TRIES and \
                        time.monotonic() - since >= LOST_AFTER:
                    raise
                continue
            failed, since = 0, 0.
            self._tell_attention()
            self._changed()

    async def _down(self) -> None:
        was = self.connected.is_set()
        self.connected.clear()
        self._unwatched = True
        self._idle_at = self.now = None
        self._keep(True)
        if was and self.on_disconnect:
            try:
                await self.on_disconnect()
            except Exception:
                log.exception("[pushraker] on_disconnect")

    # ---- the print -----------------------------------------------------------

    @property
    def job(self) -> Optional[Job]:
        """The job running, if one is."""
        j = self.jobs[-1] if self.jobs else None
        return j if j is not None and j.running else None

    async def _look(self) -> None:
        """One /api/v1/status, and what it means for the print."""
        d = await self.ask(STATUS)
        if d is None:
            raise BadAnswer
        s = Status(d)
        self._note(s)
        if s.state in ("PRINTING", "PAUSED") or (
                s.state == "ATTENTION" and s.job is not None):
            await self._going(s)
        elif s.state in ("FINISHED", "STOPPED", "ERROR"):
            self._over(s.state)
        # (BUSY has no job even in the middle of one: crash recovery, and
        # going on after a power cut, printer_state.cpp:409. Nor has
        # ATTENTION over a print's end. What follows says what became of it)
        if s.state in ("IDLE", "READY"):
            self._idle()
        else:
            self._idle_at = None
        if s.state != "ERROR":
            self._error_told = False
        self._attention(s)
        # (only once all of it is known: what the component reads)
        self.now = s

    async def _going(self, s: Status) -> None:
        """A print is on, or is being asked about before it begins."""
        job, pid = self.job, s.job or 0
        if job is None or job.pid != pid:
            last = self.jobs[-1] if self.jobs else None
            if s.state == "ATTENTION" or (
                    last is not None and last.pid == pid
                    and last.status in ENDED):
                # A question before it begins (it can still be refused), or
                # a message over the end of one
                return
            job = await self._begin(s, pid)
            if job is None:
                return
        self._unwatched = False
        if s.progress is not None:
            job.pct = max(job.pct, s.progress / 100.)
        if s.printed is not None:
            job.printed = max(job.printed, s.printed)
        job.left, job.change_in = s.left, s.change_in
        if s.state == "ATTENTION":
            # (whether it goes on printing meanwhile isn't said: a fan's
            # warning doesn't stop it, a filament change does)
            return
        self._change_in = s.change_in
        was, now = job.state, "paused" if s.state == "PAUSED" else "printing"
        if was == "paused" and now == "printing" and await self._stopping():
            now = was
        job.state = now
        if self._restarted:
            self._restarted = False
            if job.state == "paused" and was == "printing":
                job.why = "restart"
            else:
                self._warn(T(
                    "prusa.restart.paused", "The printer was restarted during "
                    "the print (a power cut, for example) and is paused")
                    if job.state == "paused" else T(
                        "prusa.restart.printing", "The printer was restarted "
                        "during the print (a power cut, for example) and is "
                        "printing on"))
        if job.state == "printing":
            job.why = ""

    async def _stopping(self) -> bool:
        """Whether a print is being cancelled: it says "PRINTING" all the
        while (Aborting_*, printer_state.cpp), and only /api/job says so."""
        try:
            # (over by the time it is asked: "Operational")
            return (await self.ask(OLD_JOB) or {}).get("state") not in (
                None, "", "Printing")
        except (asyncio.CancelledError, Refused):
            raise
        except Exception:
            return False

    async def _begin(self, s: Status, pid: int) -> Optional[Job]:
        """A print that is new here; None: not yet, or none at all."""
        n = self._nameless[1] + 1 if self._nameless[0] == pid else 1
        self._nameless = (pid, n)
        name = pic = ""
        try:
            # One that is refused at the question before it is "PRINTING" for
            # a moment (printer_state.cpp:399, Aborting_Preview): only
            # /api/job says "Cancelling" (basic_gets.cpp:327)
            old = await self.ask(OLD_JOB) or {}
            if self.job is None and old.get("state") == "Cancelling":
                return None
            name, pic = protocol.file_of(await self.ask(JOB) or {})
        except (asyncio.CancelledError, Refused):
            raise
        except Exception as e:
            log.info("[pushraker] %s: the print's name: %s", self.host,
                     type(e).__name__)
        if not name and n < NAME_TRIES:
            return None
        before = self.job
        if before is not None:
            # (its end wasn't seen, and nothing says how it ended)
            before.over(*(("error", restarted_away()) if self._restarted
                          else ("",)), seen=False)
        job = Job(pid, name or T("prusa.unnamed", "Unnamed file"),
                  time.time() - (s.printed or 0.))
        job.thumb_at = pic
        self._restarted = False
        self.jobs = (self.jobs + [job])[-HISTORY:]
        self._keep(True)
        if pic:
            self._thumb_task = asyncio.ensure_future(self._fetch_thumb(job))
        return job

    def _over(self, state: str) -> None:
        job = self.job
        if state == "ERROR":
            text = T("prusa.error", "The printer reports an error. Its "
                     "screen says which")
            if job is not None:
                job.over("error", text)
            elif not self._error_told:
                self._warn(text, 2)
            self._error_told = True
        elif job is not None:
            job.over("completed" if state == "FINISHED" else "cancelled")
        self._ended()

    def _idle(self) -> None:
        """No print any more, and neither FINISHED nor STOPPED was seen:
        both go when somebody presses a button at the printer."""
        job, now = self.job, time.monotonic()
        if job is None:
            self._ended()
            return
        if self._idle_at is None:
            self._idle_at = now
        if now - self._idle_at < (IDLE_RESTARTED if self._restarted
                                  else IDLE_SURE):
            return
        if self._restarted:
            job.over("error", restarted_away(), seen=False)
        elif job.pct >= 1.:
            # (100 % is only said by the end of the file: while it has no
            # M73 the printer stops at 99, marlin_server.cpp:3733)
            job.over("completed")
        elif not job.printed and not job.pct and not self._unwatched:
            # Given up at a question before it began (the wrong filament,
            # say): the printer goes to IDLE, without STOPPED. (Not where
            # it can have printed meanwhile)
            job.over("cancelled")
        else:
            job.over("error", not_known(), seen=False)
        self._ended()

    def _ended(self) -> None:
        if self.job is None:
            self._restarted, self._change_in = False, None

    # ---- ATTENTION -------------------------------------------------------

    def _attention(self, s: Status) -> None:
        now = time.monotonic()
        if s.state != "ATTENTION":
            self._attention_at, self._kept_attention = None, False
            self._attention_again = None
            return
        if self._attention_at is None:
            self._attention_at = now
            if now - self._attention_seen > ATTENTION_AGAIN:
                self._attention_told = self._kept_attention
            elif self._attention_told:
                # (or another one, just after the first: told if it stays)
                self._attention_again = now
        self._kept_attention = False
        self._attention_seen = now

    _kept_attention = False     # told before Pushraker was restarted
    # Back within ATTENTION_AGAIN of one that was told: since when
    _attention_again: Optional[float] = None

    def _tell_attention(self) -> None:
        """The printer waits for somebody, or warns: it doesn't say which or
        why, so neither does this. Not an error (printer_state.cpp:211,
        get_state: questions, a filament change or runout, a fan, the
        door...)."""
        now = time.monotonic()
        if self._attention_told and self._attention_again is not None and \
                now - self._attention_again >= ATTENTION_AGAIN:
            # Not a next question that somebody at the printer answers: a
            # runout just after a filament change looks the same
            self._attention_told = False
        if self._attention_at is None or self._attention_told or (
                self.job is None and now - self._attention_at
                < ATTENTION_WAIT):
            return
        self._attention_again = None
        self._attention_told = True
        text = T("prusa.attention", "The printer needs attention. Its screen "
                 "says why")
        if self.job is not None and self._change_in is not None and \
                self._change_in <= CHANGE_NOW:
            text = T("prusa.attention.change", "The printer needs attention. "
                     "A pause or filament change was planned for about now")
        self._warn(text)
        self._keep(True)

    def _warn(self, text: str, level: int = 1) -> None:
        cb = self.notify.get("notify_exception_notification")
        if cb is None:
            return
        if not self.connected.is_set():
            self._later.append((text, level))   # (once it is: _hello)
            return
        # (a new number for each: the same words an hour later are news)
        self._attention_n = (self._attention_n + 1) % 10000
        self._call(cb, {"id": 0, "index": 0, "code": self._attention_n,
                        "level": level, "display": "Prusa",
                        "message": text})

    # ---- job.json --------------------------------------------------------

    def _path(self) -> str:
        return os.path.join(self.cache, "job.json") if self.cache else ""

    def _keep(self, now: bool = False) -> None:
        """What a restart of Pushraker has to know, written when it changed
        (a print's progress: every KEEP_EVERY)."""
        path = self._path()
        if not path or not now and time.monotonic() - self._kept_at < \
                KEEP_EVERY:
            return
        what = {"job": self.jobs[-1].kept() if self.jobs else None,
                "boot": self.boot, "serial": self.serial,
                "restarted": self._restarted,
                "firmware": self.firmware, "model": self.model_key,
                "attention": self._attention_at is not None
                and self._attention_told}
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
            log.info("[pushraker] %s: job.json: %s", self.host,
                     type(e).__name__)

    def _load_kept(self) -> None:
        try:
            with open(self._path() or os.devnull, encoding="utf-8") as f:
                d = json.load(f)
            serial = str(d["serial"])
            if serial and self.serial and serial != self.serial:
                return              # (the printer's settings, another printer)
            self.serial = self.serial or serial
            job = Job.load(d["job"])
            if job is not None:
                self.jobs = [job]
            self.boot = str(d["boot"])
            self._restarted = d["restarted"] is True and job is not None
            self.firmware = str(d["firmware"])
            self._kept_attention = d["attention"] is True
            for key, name in protocol.MODELS.values():
                if key == d["model"]:
                    self.model_key, self.model_name = key, name
        except (OSError, ValueError, TypeError, KeyError):
            pass

    # ---- Klipper-style status --------------------------------------------

    def _ept(self) -> float:
        return time.monotonic() - self._t0

    def _web(self) -> str:
        """The printer's own page, as Printer.web_page has it."""
        port = urllib.parse.urlsplit(self.base).port
        return "http://{host}" + (f":{port}" if port else "") + "/"

    def _status(self) -> Dict[str, Dict[str, Any]]:
        job = self.jobs[-1] if self.jobs else None
        s = self.now
        v = s.values if s is not None else {}
        state = "standby" if job is None else job.state if job.running \
            else ENDS.get(job.status, "standby")
        if state == "standby":
            job = None
        active = job is not None and job.running
        pct = round(job.pct, 4) if job is not None else 0.
        name = job.filename if job is not None else ""
        # (the one nozzle PrusaLink tells of: an XL's is the one in use)
        return {
            "webhooks": {"state": "ready",
                         "state_message": "Printer is ready"},
            "print_stats": {
                "state": state, "filename": name,
                "print_duration": round(job.printed, 1) if job else 0.,
                "total_duration": round(
                    (job.end or time.time()) - job.start, 1) if job else 0.,
                "filament_used": 0.,
                "message": job.error if job and state == "error" else "",
                "exception": None,
                "info": {"total_layer": None, "current_layer": None}},
            "virtual_sdcard": {
                "progress": pct, "is_active": state == "printing",
                "file_path": name, "file_position": None},
            "display_status": {"progress": pct, "message": None},
            "idle_timeout": {"state": "Printing" if active else "Ready"},
            "toolhead": {"estimated_print_time": round(self._ept(), 1),
                         "homed_axes": "xyz"},
            "extruder": {"temperature": v.get("temp_nozzle"),
                         "target": v.get("target_nozzle") or 0.,
                         "power": 0., "can_extrude": True},
            "heater_bed": {"temperature": v.get("temp_bed"),
                           "target": v.get("target_bed") or 0., "power": 0.},
            "prusa_model " + (self.model_key or "unknown"): {
                "name": self.model_name},
            "prusa": {
                "state": s.state if s is not None else "",
                "time_left": job.left if job and active else None,
                "filament_change_in": job.change_in if job and active
                else None,
                "why": job.why if job and state == "paused" else "",
                "print_ids": {"print": job.pid} if job else {},
                "firmware": self.firmware, "mmu": self.mmu,
                "nozzle_diameter": self.nozzle,
                "web": self._web(),
                **{k: v.get(k) for k in (
                    "axis_z", "speed", "flow", "fan_print", "fan_hotend")}}}

    def _changed(self) -> None:
        """Something changed: pushed to the component, only what differs."""
        self._keep()
        cb = self.notify.get("notify_status_update")
        if cb is None or not self._subscribed or \
                not self.connected.is_set():
            return
        st = json.loads(json.dumps(self._status()))
        diff: Dict[str, Dict[str, Any]] = {}
        for obj, fields in st.items():
            if obj == "toolhead":
                continue        # (its clock ticks: asked for when needed)
            old = self._sent.get(obj) or {}
            ch = {k: v for k, v in fields.items()
                  if k not in old or old[k] != v}
            # The durations tick: sent with other changes
            if not set(ch) - {"print_duration", "total_duration"}:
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

    def _tap(self, path: str, what: Any) -> None:
        """Debug logging's recording."""
        if self.tap is not None:
            try:
                self.tap("prusalink", {"path": path, "body": what})
            except Exception:
                pass

    def _note(self, s: Status) -> None:
        """A change of state, or of the print, for diagnostics."""
        what = (s.state, s.job)
        if what != self._recent_was:
            self._recent_was = what
            self.recent.append({
                "t": round(time.time(), 1), "state": s.state, "job": s.job,
                "progress": s.progress, "time_remaining": s.left,
                "time_printing": s.printed,
                "filament_change_in": s.change_in, "restarts": self.restarts})

    # ---- the print's picture ---------------------------------------------

    @staticmethod
    def _thumb_path(job: Job) -> str:
        return f".thumbs/{job.id}.png"

    async def _fetch_thumb(self, job: Job) -> None:
        try:
            status, body = await self.get(job.thumb_at, THUMB_MAX)
            if status == 200 and body.startswith(b"\x89PNG\r\n\x1a\n"):
                job.thumb = body
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.info("[pushraker] %s: the print's picture: %s", self.host,
                     type(e).__name__)

    async def _metadata(self, name: str) -> Dict[str, Any]:
        job = self.jobs[-1] if self.jobs else None
        if job is None or job.filename != name:
            raise RpcError("no metadata", 404)
        if self._thumb_task is not None and not self._thumb_task.done():
            await asyncio.wait([self._thumb_task], timeout=THUMB_WAIT)
        meta: Dict[str, Any] = {"filename": name, "size": 0,
                                "modified": job.start}
        if job.thumb:
            meta["thumbnails"] = [{
                "width": 300, "height": 300, "size": len(job.thumb),
                "relative_path": self._thumb_path(job)}]
        return meta


def why(e: BaseException) -> str:
    """A failed connection, in words a user can act on. Nothing that came
    from the printer is in it."""
    if isinstance(e, RpcError):
        return str(e)
    if isinstance(e, Refused):
        return T("prusa.why.password", "The printer doesn't accept the "
                 "password")
    if isinstance(e, BadAnswer):
        return T("prusa.why.other_answer", "What answers at this address "
                 "isn't PrusaLink")
    s = f"{type(e).__name__} {e}".lower()
    if isinstance(e, asyncio.TimeoutError) or "timeout" in s:
        return T("prusa.why.timeout", "No answer: timed out")
    if "refused" in s or "cannot connect" in s or "unreachable" in s:
        return T("prusa.why.refused", "Nothing answered at this address")
    return T("prusa.why.lost", "Connection lost")
