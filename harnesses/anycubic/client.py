# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An Anycubic Kobra in LAN mode, made to look like a Moonraker to the rest
of pushraker, as the Bambu connector does it: AnycubicClient has
MoonrakerClient's interface (harnesses/moonraker/client.py), so the
Moonraker connector's Shim and the unchanged component run on it.

  login     GET /info and POST /ctrl (18910; protocol.py), for each
            connection: the printer gives another login after a restart
  MQTT      (9883, TLS) subscribes to what the printer reports. It pushes
            temperatures and each step of a print; "info", which has
            everything, it sends every few minutes or when asked
  status    translated into the Klipper objects the component reads, plus
            "anycubic" (what the printer said, for templates) and
            "anycubic_model <key>" (the harness matches on it)
  prints    begun, paused and ended by "print" reports as they happen, and
            by "info" for whatever was missed. A print whose end the
            printer says nothing of is an error that says so
  job.json  the print being followed, for a restart of Pushraker

Read only: it only ever asks (ASKED; NOTICE.md has the list), but for the
light, for "Turn on light for pictures" (read_light, set_light)."""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import os
import re
import secrets
import socket
import ssl
import tempfile
import threading
import time
import urllib.parse
import uuid
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional, \
    Sequence, Tuple

from . import camera
from . import protocol as ap
from .moonraker import moonraker
from .words import T, in_english

# The Moonraker connector's error: the Shim catches that one
RpcError = moonraker().RpcError

log = logging.getLogger(__name__)
Handler = Callable[..., Any]

# Everything it asks the printer: type -> action ("multiColorBox" answers
# only getInfo: local, link, lan)
ASKED = {"info": "query", "multiColorBox": "getInfo",
         "peripherie": "query", "file": "fileDetails",
         # (only before a picture, where somebody chose the light for it)
         "light": "query"}
# The light's answer: a report within about 0.2 s (control, local)
LIGHT_TIMEOUT = 1.4
INFO_EVERY = 30.            # seconds between questions; while printing:
INFO_PRINTING = 15.
UNITS_EVERY = 60.
SILENT = 100.               # nothing heard for this long: connect again
CONNECT_TIMEOUT = 20.
RECONNECT_MAX = 30.
# A printer that takes no more connections, or ended this one, is left to
# whoever has it: the slicer comes first. Each wait is twice the one
# before: where the printer refuses, up to LEAVE_MAX (asking costs the other
# program nothing); where it ended a connection that worked, up to
# TAKEN_MAX, as a new one may end the other program's, until one has lasted
# STEADY; where it wants a certificate that isn't here, up to NEVER_MAX
LEAVE, LEAVE_MAX = 60., 300.
TAKEN_MAX, STEADY = 1800., 600.
NEVER_MAX = 3600.
SEEN = 60.                  # away for longer: something may be missed
# A printer that is free is asked again before its print counts as over
# with no word of how it ended
GONE = 10.
# A print that is over is still shown for a moment
LATE = 5.
KEEP_EVERY = 30.
# What is kept of what it says has a limit, whatever stands at its address:
# the longest message read (a file's picture is up to 3 MB), how many wait to
# be, how many temperatures and fans it can have
MESSAGE_MAX = 4 * 1024 * 1024
WAITING = 20
READINGS = 40
RECENT = 500
HISTORY = 10

# Every live client, by printer address: the harness finds its printer's
CLIENTS: Dict[str, "AnycubicClient"] = {}


# The computer's clock set by more than this (seconds) is taken out of what a
# print has taken (a Raspberry Pi has no clock of its own: hours off until
# the network has set it)
CLOCK_SET = 60.


def _steady() -> float:
    """Seconds that setting the clock doesn't change, and that go on while
    the computer sleeps (time.monotonic stands still then). Where there is
    no such count (not Linux), the clock itself."""
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return time.time()


def _last_print(p: Any) -> Any:
    """What tells one last_project from another."""
    if not isinstance(p, dict):
        return None
    return [ap.text(p.get(k), 300) if isinstance(p.get(k), str)
            else ap.num(p.get(k)) for k in (
                "filename", "state", "task_id", "localtask", "print_time",
                "supplies_usage", "curr_layer", "progress")]


def _limited(mqtt: Any, most: int) -> Any:
    """paho's client, one that hangs up on a message announced as longer than
    `most`: it gathers up to 256 MB before anybody sees it."""
    class Client(mqtt.Client):      # type: ignore[misc]
        def _packet_read(self) -> Any:
            rc = super()._packet_read()
            coming = getattr(self, "_in_packet", None)
            if isinstance(coming, dict) and \
                    (coming.get("remaining_length") or 0) > most:
                return mqtt.MQTT_ERR_PROTOCOL
            return rc
    return Client


class Job:
    """One print."""

    KEPT = ("id", "filename", "asked", "start", "end", "end_seen", "status",
            "state", "printed", "whole", "pct", "layer", "layers", "used",
            "minutes", "ids", "last", "code", "error", "pause_code",
            "failed", "moved")

    def __init__(self, asked: str) -> None:
        self.id = secrets.token_hex(6)
        # As the printer names it, and without its folder
        self.asked = asked
        self.filename = ap.job_name(asked)
        self.start = time.time()
        self.end: Optional[float] = None
        self.end_seen = True
        self.status = "in_progress"
        self.state = "printing"
        self.printing_since: Optional[float] = None
        self.printed = 0.               # seconds, without pauses
        self.moved = 0.                 # by how much the clock was set
        self.whole = True               # ...and whether that's all of it
        self.pct = 0.
        self.layer = self.layers = 0
        self.used = 0.                  # filament, mm
        self.minutes = 0.               # the printer's own print_time
        self.left: Optional[float] = None
        self.phase = ""
        # The printer's numbers for it, where it has any (lan: a print
        # from the slicer or the cloud; "-1" for most others)
        self.ids: Dict[str, str] = {}
        # The print before it, as last_project had it while this one ran
        self.last: Any = None
        # Why it is paused, or why it ended
        self.code = 0
        self.error = ""
        self.pause_code = 0
        # The printer said that it failed, and nothing after that
        self.failed = False

    @property
    def running(self) -> bool:
        return self.status == "in_progress"

    def duration(self, now: float) -> float:
        return self.printed + (max(0., now - self.printing_since)
                               if self.printing_since else 0.)

    def go(self, state: str) -> None:
        now = time.time()
        if self.printing_since and state != "printing":
            self.printed, self.printing_since = self.duration(now), None
        elif state == "printing" and self.printing_since is None:
            self.printing_since = now
        self.state = state

    def over(self, status: str, seen: bool, end: float) -> None:
        if self.printing_since:
            self.printed += max(0., end - self.printing_since)
            self.printing_since = None
        self.status, self.end, self.end_seen = status, end, seen
        self.whole = self.whole and seen
        self.left = None
        if status == "completed":
            self.pct, self.layer = 1., self.layers

    def total(self, now: float) -> float:
        return max(0., (self.end or now) - self.start - self.moved)

    def record(self, now: float) -> Dict[str, Any]:
        end = self.end or now
        return {"job_id": self.id, "filename": self.filename,
                "status": self.status, "start_time": self.start,
                "end_time": self.end if self.end_seen else None,
                "total_duration": self.total(end),
                "print_duration": self.duration(end),
                "print_time_known": self.whole,
                "filament_used": self.used, "metadata": {}, "exists": True,
                "message": self.error if self.status == "error" else ""}

    def kept(self) -> Dict[str, Any]:
        d = {k: getattr(self, k) for k in self.KEPT}
        d["printed"] = self.duration(time.time())
        return d

    @classmethod
    def load(cls, d: Any) -> Optional["Job"]:
        try:
            job = cls(str(d["asked"]))
            if not job.filename or not re.fullmatch(r"[0-9a-f]{12}",
                                                    str(d["id"])):
                return None
            for k in cls.KEPT:
                want = getattr(job, k)
                v = d.get(k, want)
                if k == "last" or k == "end" and v is None:
                    pass
                elif k in ("end", "start", "printed", "pct", "used",
                           "minutes", "moved"):
                    v = float(v)
                elif not isinstance(v, type(want)):
                    return None
                setattr(job, k, v)
            job.ids = {str(k): str(v) for k, v in job.ids.items()}
            return job
        except (KeyError, TypeError, ValueError):
            return None


class Kept:
    """The last messages, for diagnostics: so many, and not more than so
    many bytes of them as they came. One that is very long is kept as its
    size."""

    ONE, ALL = 64 * 1024, 2 * 1024 * 1024

    def __init__(self, most: int) -> None:
        self.most, self.size = most, 0
        self.rows: Deque[Any] = collections.deque()

    def __iter__(self) -> Any:
        return iter([row for _n, row in self.rows])

    def __len__(self) -> int:
        return len(self.rows)

    @classmethod
    def short(cls, clean: Any, size: int) -> Tuple[Any, int]:
        """(the message as it is kept, its size). `size`: as it came."""
        if size <= cls.ONE:
            return clean, size
        # (its picture is out already: most are short without it)
        size = len(json.dumps(clean, default=str))
        if size <= cls.ONE:
            return clean, size
        return {"type": ap.text(clean.get("type"), 40),
                "action": ap.text(clean.get("action"), 40),
                "left out": f"{size} characters"}, 200

    def append(self, row: Any, size: int) -> None:
        self.rows.append((size, row))
        self.size += size
        while len(self.rows) > self.most or self.size > self.ALL:
            self.size -= self.rows.popleft()[0]


class AnycubicClient:
    """One printer. `url`: anycubic://<address>. The serial number comes
    as `username`, where the printer gave one; there is no password."""

    CONNECTOR = "anycubic"
    LATE_FILES = True

    def __init__(self, url: str, api_key: str = "", session: Any = None,
                 username: str = "", password: str = "",
                 agent: str = "") -> None:
        if "://" not in url:
            url = "anycubic://" + url
        self.url = url.rstrip("/")
        self.serial = (username or "").strip()
        self.api_key = api_key
        self.agent = agent or "pushraker"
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
        self._mqtt: Any = None
        self._dropped = asyncio.Event()
        self._t0 = time.monotonic()
        self._sent: Dict[str, Dict[str, Any]] = {}
        self._subscribed = False
        self._queue: "asyncio.Queue[Any]" = asyncio.Queue()
        self._worker: Optional[asyncio.Task] = None
        # Which printer it is, by /info
        self.about: Dict[str, Any] = {}
        self.model_id = ""
        self.family, self.model_name = "unknown", "Anycubic printer"
        self.device = ""
        # The secrets of this connection, for diagnostics to take out
        self.hidden: List[str] = []
        self._ask_on = ""
        # What it said: "info" as it came, and what is kept of the rest
        self.info: Dict[str, Any] = {}
        self.temps: Dict[str, float] = {}
        self.fans: Dict[str, float] = {}
        self.units: Dict[int, Dict[str, Any]] = {}
        self.fitted: Dict[str, bool] = {}
        self.spool: Dict[str, Any] = {}
        self._camera = ""
        # Who waits for a word of the light: (its type, what, the answer)
        self._light_waits: List[Tuple[int, str, "asyncio.Future[bool]"]] = []
        self._first = asyncio.Event()
        self._heard = 0.
        # The certificate the printer gives out, once one is asked for
        self._with_cert = False
        self.cert_used = False
        self.recent = Kept(RECENT)
        # What went wrong with the connection, how often; and how the
        # broker took each login of the last try (diagnostics)
        self.trouble: Dict[str, int] = {}
        self.tries: List[Dict[str, Any]] = []
        self._trying: List[Dict[str, Any]] = []
        self._timed_out = False
        # Prints, the newest last; one that seems gone since, and when
        # "info" said so
        self.jobs: List[Job] = []
        self._gone: Optional[float] = None
        self._rejoin = True
        self._away_since = 0.
        self._clock = time.time() - _steady()   # (_now)
        self._kept_at = 0.
        self._kept_what: Any = None
        self.file: Dict[str, Any] = {}      # {"job", "thumbnail", "meta"}
        self._file_of = ""
        self._file_came = asyncio.Event()

    # ---- MoonrakerClient's interface ------------------------------------

    @property
    def host(self) -> str:
        return urllib.parse.urlsplit(self.url).hostname or ""

    @property
    def session(self) -> Any:
        raise RpcError("no HTTP session on an Anycubic printer")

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
        self._stop_mqtt()
        for t in (self._worker, self._task):
            if t is not None:
                t.cancel()
        if self._task:
            try:
                while not self._task.done():
                    # (again: before Python 3.12 a cancel can get lost
                    # in asyncio.wait_for, and this waited for ever)
                    self._task.cancel()
                    await asyncio.wait({self._task}, timeout=1)
                await self._task
            except BaseException:
                pass

    async def login(self) -> None:
        return None

    async def call(self, method: str, params: Optional[Dict[str, Any]] = None,
                   timeout: float = 30.) -> Any:
        p = params or {}
        if method == "printer.info":
            return {"state": "ready" if self.connected.is_set() else
                    "startup", "state_message": "Printer is ready",
                    "hostname": self.model_name, "software_version":
                    ap.text(self.info.get("version"), 60),
                    "app": "Anycubic"}
        if method == "printer.objects.list":
            return {"objects": list(self._status())}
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
            now = self._now()
            jobs = [j.record(now) for j in reversed(self.jobs)
                    if j.status][:int(p.get("limit") or 50)]
            return {"count": len(jobs), "jobs": jobs}
        if method == "server.history.get_job":
            for j in self.jobs:
                if j.id == p.get("uid"):
                    return {"job": j.record(self._now())}
            raise RpcError("job not found", 404)
        if method == "server.job_queue.status":
            return {"queued_jobs": [], "queue_state": "ready"}
        if method == "server.files.metadata":
            return await self._metadata(str(p.get("filename") or ""))
        if method == "machine.proc_stats":
            return {}
        if method == "machine.system_info":
            return {"system_info": {"network": {}}}
        raise RpcError(f"{method}: not on an Anycubic printer", -32601)

    async def http_json(self, method: str, path: str, **kw: Any) -> Any:
        raise RpcError("no Moonraker on an Anycubic printer")

    async def upload(self, *a: Any, **k: Any) -> Any:
        raise RpcError("read only")

    async def delete_file(self, path: str) -> Any:
        raise RpcError("read only")

    async def fetch(self, path: str) -> Any:
        return 404, ""

    async def fetch_text(self, path: str) -> Optional[str]:
        return None

    async def download(self, path: str, dest: str,
                       limit: int = 0) -> bool:
        """The print's picture (.thumbs/<name>.png). Its G-code can't be
        had: no source knows a way to read a file back."""
        png = self.file.get("thumbnail")
        job = self.jobs[-1] if self.jobs else None
        if "/.thumbs/" not in path or not png or job is None or \
                self.file.get("job") != job.id or limit and \
                len(png) > limit:
            return False
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        with open(dest + ".part", "wb") as f:
            f.write(png)
        os.replace(dest + ".part", dest)
        return True

    def snapshot(self) -> bytes:
        """Blocking: called in a thread."""
        return camera.snapshot(self.host, self._camera)

    # ---- the connection ---------------------------------------------------

    def _count(self, what: str) -> None:
        self.trouble[what] = self.trouble.get(what, 0) + 1

    async def _run(self) -> None:
        delay = 1.
        waits: Dict[str, float] = {}
        while not self._closing:
            kind, began = "", 0.
            try:
                await self._connect()
                began = time.monotonic()
                delay = 1.
                await self._watch()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = str(e) or type(e).__name__
                kind = getattr(e, "kind", "")
                self._count(kind or type(e).__name__)
                log.info("[pushraker] %s: %s", self.host,
                         in_english(e) or type(e).__name__)
            finally:
                self._stop_mqtt()
                await self._lost()
            if self._closing:
                break
            if began:
                taken = waits.get("taken", 0.) \
                    if time.monotonic() - began < STEADY else 0.
                waits = {"taken": taken} if taken else {}
            if kind == "taken" and not await self._still_there():
                kind = ""       # (it's off, or the network is gone)
                self.last_error = T("anycubic.connect.dropped",
                                    "the connection dropped")
            most = {"limit": LEAVE_MAX, "login": LEAVE_MAX,
                    "dropped": LEAVE_MAX, "taken": TAKEN_MAX,
                    "certificate": NEVER_MAX}.get(kind)
            if most is not None:
                wait = waits.get(kind) or LEAVE
                waits[kind] = min(wait * 2, most)
                await asyncio.sleep(wait)
                continue
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def _still_there(self) -> bool:
        """The connection is gone: whether the printer itself still
        answers, so that it was the printer that ended it."""
        if self._timed_out:
            return False
        try:
            await asyncio.get_event_loop().run_in_executor(
                None, ap.info, self.host, 3.)
            return True
        except Exception:
            return False

    def _who(self) -> None:
        """The printer at this address is this one."""
        found = ap.text(self.about.get("cn"), 80)
        who = self.identity
        if found and self.serial and found != self.serial:
            raise RpcError(
                who.serial_refused(found, "anycubic") if who is not None
                else T("anycubic.connect.other",
                       "another printer answers at this address"))

    async def _connect(self) -> None:
        loop = asyncio.get_event_loop()
        try:
            self.about = await loop.run_in_executor(None, ap.info, self.host)
            self._who()
            got = await loop.run_in_executor(None, ap.login, self.host,
                                             self.about)
        except OSError as e:
            raise RpcError(T("anycubic.connect.no_answer",
                             "no answer from the printer")) from e
        self.model_id = str(ap.whole(self.about.get("modelId")))
        self.family, self.model_name = ap.model(
            self.model_id, self.about.get("modelName"))
        self.device = got["device"]
        self.hidden = [x for x in (
            got["username"], got["password"], got["device"],
            str(self.about.get("token") or ""), self.serial,
            ap.text(self.about.get("cn"), 80)) if len(x) >= 4]
        self._trying = []
        try:
            await self._mqtt_up(got, self._with_cert)
        except ap.Refused as e:
            # Refused: with the certificate the printer itself gave, where
            # it gave one, or without it again
            if not got["cert"] or not got["key"]:
                raise await self._why([e.kind], got) from None
            self._stop_mqtt()
            try:
                await self._mqtt_up(got, not self._with_cert)
            except ap.Refused as again:
                raise await self._why([e.kind, again.kind], got) from None
            self._with_cert = not self._with_cert
        self.cert_used, self.tries = self._with_cert, self._trying
        await self._either(self._first, self._dropped)
        if not self._first.is_set():
            if self._dropped.is_set():
                raise ap.Refused(ap.taken(), "taken")
            raise RpcError(T("anycubic.connect.no_status",
                             "connected, but the printer sends no status"))
        # Its filament units: a moment more, so that they are there when
        # what the printer has is first looked at
        for _ in range(30):
            if self.fitted and (self.units or
                                not self.fitted.get("multiColorBox")):
                break
            await asyncio.sleep(.1)
        try:
            await asyncio.wait_for(self._queue.join(), CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            pass
        self.last_error = ""
        if self.identity is not None:
            self.identity.serial_good(ap.text(self.about.get("cn"), 80))
        self._subscribed = False
        self.connected.set()
        # (another printer may be stored with this address too)
        CLIENTS[self.host] = self
        if self.on_connect:
            await self.on_connect()

    @staticmethod
    async def _either(*events: asyncio.Event) -> None:
        """Until one of these, or CONNECT_TIMEOUT."""
        waits = [asyncio.ensure_future(x.wait()) for x in events]
        try:
            await asyncio.wait(waits, timeout=CONNECT_TIMEOUT,
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            for w in waits:
                w.cancel()

    async def _why(self, kinds: List[str], got: Dict[str, Any]
                   ) -> ap.Refused:
        """What the broker's refusals mean together (without a certificate,
        and with the printer's own, where it gave one)."""
        if "login" in kinds:
            self.tries = self._trying
            return ap.Refused(ap.busy(), "login")
        if "dropped" in kinds:
            # (a login sent at once can miss why TLS hung up: once more,
            # without one)
            self._stop_mqtt()
            seen = await asyncio.get_event_loop().run_in_executor(
                None, look, self.host, got)
            self.tries = self._trying + [dict(seen, login_sent=False)]
            if seen["result"] != "certificate":
                return ap.Refused(ap.unsure(), "dropped")
        else:
            self.tries = self._trying
        return ap.Refused(ap.certificate(), "certificate")

    async def _mqtt_up(self, got: Dict[str, Any], cert: bool) -> None:
        import paho.mqtt.client as mqtt
        client = _limited(mqtt, MESSAGE_MAX)
        loop = asyncio.get_event_loop()
        up, failed = asyncio.Event(), []       # type: ignore[var-annotated]
        self._dropped = dropped = asyncio.Event()
        said: List[str] = []    # what TLS said of the connection's end
        self._timed_out = False
        this: Dict[str, Any] = {"with_certificate": cert, "result": "ok"}
        self._trying.append(this)

        def refused(kind: str) -> ap.Refused:
            this.update(result=kind, tls=" ".join(said)[:300])
            return ap.Refused(ap.busy(), kind)
        self._first.clear()
        reports, self._ask_on = ap.topics(self.model_id, self.device)
        me = f"pushraker-{uuid.uuid4().hex[:8]}"
        try:
            c = client(mqtt.CallbackAPIVersion.VERSION2, client_id=me)
        except AttributeError:
            c = client(client_id=me)
        c.username_pw_set(got["username"], got["password"])
        c.tls_set_context(await loop.run_in_executor(
            None, tls, got if cert else None, this))
        try:
            c.connect_timeout = CONNECT_TIMEOUT
            # (_run decides when to try again, not paho)
            c.reconnect_delay_set(120, 120)
        except Exception:
            pass

        def soon(fn: Callable[..., Any], *args: Any) -> None:
            try:
                loop.call_soon_threadsafe(fn, *args)
            except RuntimeError:
                pass            # (Pushraker is stopping)

        def on_connect(cl: Any, _u: Any, _f: Any, rc: Any, *_r: Any) -> None:
            if rc.is_failure if hasattr(rc, "is_failure") else rc != 0:
                failed.append(rc)
                soon(up.set)
            else:
                cl.subscribe(reports + "/#")

        def on_subscribe(*_a: Any) -> None:
            soon(up.set)

        def on_disconnect(*a: Any) -> None:
            if self._mqtt is c and any(
                    "keep" in str(x).lower() and "alive" in str(x).lower()
                    or x == mqtt.MQTT_ERR_KEEPALIVE
                    for x in a[2:4] if x is not None):
                self._timed_out = True
            soon(dropped.set)

        def on_log(_c: Any, _u: Any, _level: Any, line: str) -> None:
            # (the only place where paho says why TLS failed)
            if "SSL" in line and not up.is_set():
                said.append(line)

        room = threading.Semaphore(WAITING)

        def take(topic: str, body: Any, size: int) -> None:
            try:
                self._message(topic, body, size)
            finally:
                room.release()

        def on_message(_c: Any, _u: Any, m: Any) -> None:
            if len(m.payload) > MESSAGE_MAX or self._mqtt is not c:
                return
            # (one that talks faster than it can be read waits)
            if not room.acquire(timeout=CONNECT_TIMEOUT):
                return
            try:
                body = json.loads(m.payload)
            except (ValueError, RecursionError):
                room.release()
                return
            soon(take, m.topic, body, len(m.payload))
        c.on_connect, c.on_subscribe = on_connect, on_subscribe
        c.on_disconnect, c.on_message = on_disconnect, on_message
        c.on_log = on_log
        self._mqtt = c
        try:
            await loop.run_in_executor(None, c.connect, self.host,
                                       got["port"], 30)
        except ssl.SSLError as e:
            said.append(str(e))
            raise refused(certificate_wanted(said)) from None
        except ConnectionError:
            # (it answered /ctrl a moment ago)
            raise refused("dropped") from None
        c.loop_start()
        await self._either(up, dropped)
        if failed:
            # (the login is a minute old at most, so it isn't that)
            this["code"] = ap.whole(getattr(failed[0], "value", failed[0]))
            raise refused("login")
        if dropped.is_set():
            raise refused(certificate_wanted(said))
        if not up.is_set():
            raise RpcError(T("anycubic.connect.no_answer",
                             "no answer from the printer"))
        for kind in ("peripherie", "multiColorBox", "info"):
            self._ask(kind)

    async def _watch(self) -> None:
        """Ask now and then, until the connection is gone."""
        asked = {"info": time.monotonic(), "multiColorBox": time.monotonic()}
        while not self._closing:
            try:
                await asyncio.wait_for(self._dropped.wait(), 1.)
                raise ap.Refused(ap.taken(), "taken")
            except asyncio.TimeoutError:
                pass
            now = time.monotonic()
            if now - self._heard > SILENT:
                raise RpcError(T("anycubic.connect.silent",
                                 "the printer stopped answering"))
            every = {"multiColorBox": UNITS_EVERY, "info":
                     GONE / 3 if self._gone is not None else
                     INFO_PRINTING if self.job else INFO_EVERY}
            for kind, wait in every.items():
                if now - asked[kind] >= wait:
                    asked[kind] = now
                    self._ask(kind)

    def _ask(self, kind: str, data: Any = None, action: str = "") -> None:
        if self._mqtt is not None:
            self._mqtt.publish(f"{self._ask_on}/{kind}", json.dumps({
                "type": kind, "action": action or ASKED[kind],
                "timestamp": int(time.time() * 1000),
                "msgid": str(uuid.uuid4()), "data": data}))

    # ---- the light for pictures (pushraker.lights) -----------------------

    async def read_light(self, name: str) -> bool:
        """Whether light "anycubic_light <type>" is on: asked now. Raises
        when the printer has no such light, or doesn't say."""
        return await self._light(name, "query", None)

    async def set_light(self, name: str, want: Sequence[
            Tuple[float, float, float, float]]) -> None:
        """Raises with the printer's reason when it refuses, TimeoutError
        when it doesn't answer."""
        on = max(want[0]) > .5
        await self._light(name, "control", {
            "type": int(name.split()[-1]), "status": int(on),
            "brightness": 100 if on else 0})

    async def _light(self, name: str, action: str, data: Any) -> bool:
        if self._mqtt is None or not self.connected.is_set():
            raise RpcError("not connected to the printer")
        f: "asyncio.Future[bool]" = \
            asyncio.get_running_loop().create_future()
        wait = (int(name.split()[-1]), action, f)
        self._light_waits.append(wait)
        try:
            self._ask("light", data, action)
            on = await asyncio.wait_for(f, LIGHT_TIMEOUT)
        finally:
            self._light_waits.remove(wait)
        if data is not None and on != bool(data["status"]):
            raise RpcError("the printer left its light as it was")
        return on

    def _light_said(self, body: Dict[str, Any], data: Dict[str, Any]
                    ) -> None:
        """A question is answered with every light the printer has, a
        command with the one it was for. (The msgid is the printer's own.)"""
        rows = data.get("lights")
        rows = rows if isinstance(rows, list) else [data]
        state = {ap.whole(r.get("type")): ap.whole(r.get("status")) == 1
                 for r in rows[:READINGS]
                 if isinstance(r, dict) and "status" in r}
        for kind, action, f in self._light_waits:
            if f.done() or body.get("action") not in (None, "", action):
                continue
            if body.get("state") == "failed":
                f.set_exception(RpcError(
                    f"the printer refused ({ap.whole(body.get('code'))} "
                    f"{ap.text(body.get('msg'), 80)})"))
            elif kind in state:
                f.set_result(state[kind])
            elif "lights" in data:
                f.set_exception(RpcError("the printer has no such light"))

    def _stop_mqtt(self) -> None:
        for _kind, _action, f in self._light_waits:
            if not f.done():
                f.set_exception(asyncio.TimeoutError())
        c, self._mqtt = self._mqtt, None
        if c is None:
            return

        def stop() -> None:
            # (says goodbye first, so that the printer has a free place
            # at once)
            try:
                c.disconnect()
                c.loop_stop()
            except Exception:
                pass
        threading.Thread(target=stop, daemon=True,
                         name="pushraker-anycubic-stop").start()

    async def _lost(self) -> None:
        was = self.connected.is_set()
        self.connected.clear()
        self._gone = None
        if was:
            self._rejoin, self._away_since = True, self._now()
            self._keep(True)
            if self.on_disconnect:
                try:
                    await self.on_disconnect()
                except Exception:
                    log.exception("[pushraker] on_disconnect")

    # ---- what the printer says ----------------------------------------------

    def _message(self, topic: str, body: Any, size: int = 0) -> None:
        """One message (in the event loop), `size` bytes long. Nothing in
        it can stop the next one."""
        if self._closing or not isinstance(body, dict):
            return
        self._heard = time.monotonic()
        self._now()
        at = topic.split("/")
        kind = ap.text(body.get("type"), 40) or (
            at[-2] if at[-1] == "report" and len(at) > 1 else "")
        if not kind or body.get("action") == "query" and \
                body.get("data") is None and "state" not in body:
            return              # (an empty answer, or a question)
        try:
            self._report(kind, body, size)
        except Exception:
            log.exception("[pushraker] %s: a %s message", self.host, kind)
        clean, size = Kept.short(ap.secrets_out(body), size)
        if kind != "tempature" and body.get("action") != "getSliceParam":
            self.recent.append({"t": round(time.time(), 1), "msg": clean},
                               size)
        if self.tap is not None:
            try:
                self.tap("mqtt", clean)
            except Exception:
                pass
        self._changed()

    def _report(self, kind: str, body: Dict[str, Any],
                size: int = 0) -> None:
        data = body.get("data")
        data = data if isinstance(data, dict) else {}
        if kind == "info":
            if "state" not in data:
                return          # (another "info": statistics, a new name)
            urls = data.get("urls")
            if isinstance(urls, dict):
                self._camera = str(urls.get("rtspUrl") or "")[:500]
            self.info = ap.secrets_out(data) if size <= Kept.ONE else {
                k: ap.text(data.get(k)) for k in (
                    "version", "state", "print_speed_mode", "printerName")}
            self._numbers(self.temps, data.get("temp"))
            self._numbers(self.fans, data)
            self._follow(data)
            self._first.set()
        elif kind == "tempature":       # (the printer's own spelling)
            self._numbers(self.temps, data)
        elif kind == "fan":
            self._numbers(self.fans, data)
        elif kind == "print":
            self._step(body, data)
        elif kind == "multiColorBox":
            self.units = ap.merge_units(self.units, data,
                                        self.family == "kobra_x")
        elif kind == "peripherie":
            self.fitted = {k: ap.whole(data.get(k)) == 1 for k in (
                "camera", "multiColorBox", "udisk") if k in data}
        elif kind == "extfilbox":
            self.spool = {"material": ap.text(data.get("type"), 40),
                          "color": ap._color(data.get("color")),
                          "loaded": ap.whole(data.get("loaded")) == 1}
        elif kind == "light":
            self._light_said(body, data)
        elif kind == "file" and body.get("action") == "fileDetails":
            self._details(data)

    @staticmethod
    def _numbers(into: Dict[str, float], data: Any) -> None:
        if isinstance(data, dict):
            for k, v in data.items():
                n = ap.num(v)
                if n is not None and re.fullmatch(
                        r"(curr|target)_\w{1,20}_temp|\w{0,10}fan_\w{1,12}",
                        str(k)) and (k in into or len(into) < READINGS):
                    into[k] = n

    # ---- prints ----------------------------------------------------------

    @property
    def job(self) -> Optional[Job]:
        j = self.jobs[-1] if self.jobs else None
        return j if j is not None and j.running else None

    def _now(self) -> float:
        """The time. When the clock was set since the last look, what the
        running print is timed by is moved along with it."""
        now = time.time()
        off = now - _steady()
        by = off - self._clock
        if abs(by) >= CLOCK_SET:
            self._clock = off
            if self.job is not None:
                self.job.moved += by
                if self.job.printing_since:
                    self.job.printing_since += by
            if self._away_since:
                self._away_since += by
        return now

    def _begin(self, p: Dict[str, Any]) -> Job:
        job = Job(ap.text(p.get("filename"), 400))
        # (found when it was well on its way: its beginning wasn't seen)
        job.whole = not self._rejoin or not ap.num(p.get("print_time"), 0.)
        self.jobs = (self.jobs + [job])[-HISTORY:]
        self._gone = None
        self.file, self._file_of = {}, ""
        self._file_came = asyncio.Event()
        return job

    def _end(self, job: Job, status: str, code: int = 0, said: Any = "",
             seen: bool = True) -> None:
        away = self._rejoin
        end = self._now()
        if away:
            seen = False
            # (its print time, for counting: no more than was left)
            end = min(end, (self._away_since or end) + (job.left or 0.))
        if status == "error":
            job.code = code
            job.error = ap.text(said) if code in ap.OK_CODES \
                else ap.fault_text(code, said)
        job.over(status, seen, end)
        self._gone = None
        self._file_came.set()
        self._keep(True)
        log.info("[pushraker] %s: print over: %s (code %s)", self.host,
                 status, code)

    def _end_unsaid(self, job: Job, last: Any = None) -> None:
        """It is over, and "print" didn't say so: as last_project has it,
        else as the printer's word that it failed, else not known."""
        how = self._verdict(job, last)
        if how and how != "error":
            self._end(job, how, seen=False)
        elif how or job.failed:
            self._end(job, "error", job.code, job.error, seen=False)
        else:
            self._end(job, "error", 0, ap.not_known(), seen=False)

    def _other(self, job: Job, p: Dict[str, Any]) -> bool:
        """Whether that's another print than the one followed."""
        name = ap.job_name(p.get("filename"))
        if name and not ap.same_file(name, job.filename):
            return True
        if any(job.ids.get(k, v) != v for k, v in self._ids(p).items()):
            return True
        # Connected again: not as far as it was. (While a print is being
        # prepared the printer says 0: control)
        return self._rejoin and ap.text(p.get("state"), 40) in ap.PRINTING \
            and ((ap.num(p.get("print_time"), 0.) or 0.) < job.minutes - 1
                 or (ap.num(p.get("progress"), 0.) or 0.) / 100.
                 < job.pct - .05)

    @staticmethod
    def _ids(p: Dict[str, Any]) -> Dict[str, str]:
        task = p.get("task_id") if "task_id" in p else p.get("taskid")
        ids = {"task": ap.text(task, 40),
               "local": ap.text(p.get("localtask"), 60)}
        return {k: v for k, v in ids.items() if v not in ("", "-1", "0")}

    def _progress(self, job: Job, p: Dict[str, Any], word: str = "") -> None:
        """How far it is. Never back: between two steps the printer can say
        0 (control). While it fetches the file, "progress" is how much of
        the file it has (lan): not the print's."""
        job.ids.update(self._ids(p))
        if word in ap.FETCHING:
            return
        job.pct = max(job.pct, min(1., (ap.num(p.get("progress"), 0.)
                                        or 0.) / 100.))
        job.layers = max(0, ap.whole(p.get("total_layers"))) or job.layers
        job.layer = max(job.layer, ap.whole(p.get("curr_layer")))
        # (millimetres; -1 at the end on a Kobra 4: cloud)
        job.used = max(job.used, ap.num(p.get("supplies_usage"), 0.) or 0.)
        left = ap.num(p.get("remain_time"))
        if left is not None and left >= 0:
            job.left = left * 60.
        # The printer's own print time, in minutes, stands in for what
        # wasn't seen, where it can be minutes (an S1 Max says seconds)
        said = max(0., ap.num(p.get("print_time"), 0.) or 0.)
        now = time.time()
        if said * 60. <= job.total(now) + 120.:
            if said * 60. > job.duration(now) + 60. and not job.whole:
                job.printed += said * 60. - job.duration(now)
            job.minutes = max(job.minutes, said)

    def _phase(self, job: Job, word: str, code: int = 0,
               said: Any = "") -> None:
        """The state it is in now."""
        if word in ap.BETWEEN or not word:
            if word == "pausing" and code not in ap.OK_CODES:
                job.code, job.error = code, ap.fault_text(code, said)
            return
        job.phase, job.failed = word, False
        if word in ap.PAUSED:
            if code not in ap.OK_CODES:
                job.code, job.error = code, ap.fault_text(code, said)
            job.pause_code = job.code
            if job.state != "paused":
                self._turn(job, "paused")
                self._fault(job)
        else:
            job.code, job.error, job.pause_code = 0, "", 0
            self._turn(job, "printing")
        self._ask_details(job)

    def _turn(self, job: Job, state: str) -> None:
        if self._rejoin and job.state != state and \
                time.time() - self._away_since > SEEN:
            job.whole = False       # (paused or resumed, nobody knows when)
        job.go(state)

    def _step(self, body: Dict[str, Any], data: Dict[str, Any]) -> None:
        """A "print" report: each step as it happens. The answers to other
        requests come the same way (getSliceParam, update) and say nothing
        of the print's state (bridge, control, link)."""
        word = ap.text(body.get("state"), 40)
        if body.get("action") not in ("start", "pause", "resume", "stop"):
            return
        code, job = ap.whole(body.get("code")), self.job
        if job is not None and data.get("filename") and self._other(
                job, data):
            # (what "info" says decides, how this one ended too)
            if word != "failed" and word not in ap.ENDS:
                self._ask("info")
            return
        if word == "failed":
            # A print that failed, or a request of the slicer's that was
            # refused: "info" says which (link)
            if job is not None and data.get("filename"):
                job.failed, job.code = True, code
                job.error = ap.text(body.get("msg")) \
                    if code in ap.OK_CODES else \
                    ap.fault_text(code, body.get("msg"))
            return
        if word in ap.ENDS:
            if job is not None:
                self._progress(job, data)
                how = ap.ENDS[word]
                if how == "cancelled" and code not in ap.CANCEL_CODES:
                    how = "error"
                elif how == "completed" and code not in ap.OK_CODES:
                    # (never seen: not told as complete)
                    log.info("[pushraker] %s: finished with code %s",
                             self.host, code)
                    self._end(job, "error", 0, ap.not_known())
                    return
                self._end(job, how, code, body.get("msg"))
            return
        if job is None:
            last = self.jobs[-1] if self.jobs else None
            if self._rejoin or not ap.job_name(data.get("filename")) or \
                    word in ap.BETWEEN or last is not None and last.end and \
                    time.time() - last.end < LATE:
                return          # (what "info" says decides)
            job = self._begin(data)
            # (which print was the last one, as this one runs: _verdict)
            self._ask("info")
        self._progress(job, data, word)
        self._phase(job, word, code, body.get("msg"))
        self._keep()

    def _follow(self, d: Dict[str, Any]) -> None:
        """An "info" report: what print there is, and what was missed."""
        p, last = d.get("project"), d.get("last_project")
        p = p if isinstance(p, dict) and p else {}
        word = ap.text(p.get("state"), 40)
        free = d.get("state") == "free"
        job = self.job
        name = ap.job_name(p.get("filename"))
        # (a printer that is free can still show the print that was
        # cancelled while paused: local issue 24)
        if name and not free and word not in ap.ENDS and \
                not self._still_told(p):
            if job is not None and self._other(job, p):
                self._end_unsaid(job, last)
                self._changed()     # (told before the next one begins)
                job = None
            if job is None:
                job = self._begin(p)
            self._gone = None
            job.last = _last_print(last)
            self._progress(job, p, word)
            if ap.whole(p.get("pause")) == 1 and word not in (
                    "resuming", "resumed", "stopping"):
                word = "paused"
            self._phase(job, word or "printing")
        elif job is not None:
            how: Optional[str] = None
            if word in ap.ENDS and ap.same_file(name, job.filename):
                self._progress(job, p)
                how = ap.ENDS[word]
            else:
                how = self._verdict(job, last) or None
            if how:
                self._end(job, how, job.code, job.error)
            elif self._gone is None:
                # Nothing says how it ended yet: "print" may be about to
                self._gone = time.monotonic()
            elif time.monotonic() - self._gone >= GONE:
                self._end_unsaid(job)
        if self._gone is None:
            self._rejoin = False
        self._keep()

    def _still_told(self, p: Dict[str, Any]) -> bool:
        """Whether "info" still shows, as if it ran, the print that "print"
        said was over: by its own numbers, so the same file printed again
        is a new print. One without numbers (started at the printer: lan):
        only just after its end, and as far as it was."""
        ended = self.jobs[-1] if self.jobs else None
        ids = self._ids(p)
        if ended is None or ended.running or not ended.end_seen or not \
                ap.same_file(ap.job_name(p.get("filename")), ended.filename):
            return False
        if ids or ended.ids:
            return bool(ids) and all(ended.ids.get(k) == v
                                     for k, v in ids.items())
        return time.time() - (ended.end or 0.) < LATE and (
            p.get("state") == "stopping" or 0. < ended.pct
            <= (ap.num(p.get("progress"), 0.) or 0.) / 100. + .05)

    def _verdict(self, job: Job, last: Any) -> str:
        """How the followed print ended, by last_project; "": it doesn't
        say. It must be of the same file, not what was there already as
        this print ran (a Kobra X can leave an earlier print there), and
        not have ended before it was last seen."""
        if not isinstance(last, dict) or _last_print(last) == job.last or \
                not ap.same_file(ap.job_name(last.get("filename")),
                                 job.filename) or \
                any(job.ids.get(k, v) != v
                    for k, v in self._ids(last).items()) or \
                0 < (ap.num(last.get("print_time"), 0.) or 0.) \
                < job.minutes - 1:
            return ""
        return ap.ENDS.get(ap.text(last.get("state"), 40), "")

    # -- job.json --

    def _keep(self, now: bool = False) -> None:
        if not self.cache or not now and \
                time.monotonic() - self._kept_at < KEEP_EVERY:
            return
        self._kept_at = time.monotonic()
        what = {"job": self.jobs[-1].kept()} if self.jobs else {}
        if what == self._kept_what:
            return
        self._kept_what = what
        path = os.path.join(self.cache, "job.json")
        try:
            os.makedirs(self.cache, exist_ok=True)
            with open(path + ".part", "w", encoding="utf-8") as f:
                json.dump(dict(what, at=time.time()), f)
            os.replace(path + ".part", path)
        except OSError as e:
            log.info("[pushraker] %s: job.json: %s", self.host, e)

    def _load_kept(self) -> None:
        try:
            with open(os.path.join(self.cache or "/nowhere", "job.json"),
                      encoding="utf-8") as f:
                d = json.load(f)
            job = Job.load(d.get("job"))
            if job is not None:
                self.jobs = [job]
                self._away_since = float(d["at"])
                if job.running:
                    # (what happened since isn't known: the printer's own
                    # print time stands in, _progress)
                    job.whole = False
                    job.state = "paused" if job.state == "paused" \
                        else "printing"
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass

    # ---- the print's picture and filament -----------------------------------

    def _ask_details(self, job: Job) -> None:
        """Once for each print, as it begins (as local and kobrax do)."""
        if self._file_of == job.id:
            return
        self._file_of = job.id
        self._ask("file", {"root": "local", "filename": job.asked})

    def _details(self, data: Dict[str, Any]) -> None:
        job = self.jobs[-1] if self.jobs else None
        got = ap.details(data)
        if got is None or job is None or not ap.same_file(
                ap.job_name(data.get("filename")), job.filename):
            return              # (another program's question)
        self.file = dict(got, job=job.id)
        self._file_came.set()

    async def _metadata(self, name: str) -> Dict[str, Any]:
        job = self.jobs[-1] if self.jobs else None
        if job is None or job.filename != name:
            raise RpcError(f"{name}: no metadata", 404)
        if job.running and self.file.get("job") != job.id:
            try:
                await asyncio.wait_for(self._file_came.wait(), 3.)
            except asyncio.TimeoutError:
                pass
        if self.file.get("job") != job.id:
            raise RpcError(f"{name}: no metadata", 404)
        meta = dict(self.file["meta"], filename=name, size=None,
                    modified=job.start)
        png = self.file.get("thumbnail")
        if png:
            w, h = ap.png_size(png)
            meta["thumbnails"] = [{
                "width": w, "height": h, "size": len(png),
                "relative_path": f".thumbs/{name}.png"}]
        return meta

    # ---- faults ------------------------------------------------------------

    def _fault_of(self, job: Job) -> Optional[Dict[str, Any]]:
        if job.code in ap.OK_CODES or job.code in (ap.USER_PAUSED,
                                                   ap.USER_STOPPED):
            return None
        return {"id": job.code // 100, "index": 0, "code": job.code,
                "level": 2, "display": str(job.code), "message": job.error}

    def _fault(self, job: Job) -> None:
        cb = self.notify.get("notify_exception_notification")
        fault = self._fault_of(job)
        if cb is not None and fault and self.connected.is_set():
            self._call(cb, fault)

    # ---- Klipper-style status --------------------------------------------

    def _ept(self) -> float:
        return time.monotonic() - self._t0

    def _status(self) -> Dict[str, Dict[str, Any]]:
        now = self._now()
        job = self.jobs[-1] if self.jobs else None
        state = "standby" if job is None else job.state if job.running else {
            "completed": "complete", "cancelled": "cancelled",
            "error": "error"}.get(job.status, "standby")
        shown = job if state != "standby" else None
        fault = self._fault_of(shown) if shown and state in (
            "paused", "error") else None
        why = shown.error if shown and fault else ""
        if shown and state == "error" and shown.code == shown.pause_code:
            fault = None    # (told as it paused: that it ended is news)
        if shown and state == "error" and shown.code in ap.OK_CODES:
            why = shown.error
        temp = self.temps.get
        pct = round(shown.pct, 4) if shown else 0.
        out: Dict[str, Dict[str, Any]] = {
            "webhooks": {"state": "ready",
                         "state_message": "Printer is ready"},
            "print_stats": {
                "state": state, "filename": shown.filename if shown else "",
                "print_duration": round(shown.duration(shown.end or now), 1)
                if shown else 0.,
                "total_duration": round(shown.total(now), 1)
                if shown else 0.,
                "filament_used": round(shown.used, 1) if shown else 0.,
                "message": why,
                "exception": fault,
                "info": {"total_layer": shown.layers or None,
                         "current_layer": shown.layer if shown.layers
                         else None} if shown else
                {"total_layer": None, "current_layer": None}},
            "virtual_sdcard": {"progress": pct,
                               "is_active": state == "printing",
                               "file_path": shown.filename if shown else "",
                               "file_position": 0},
            "display_status": {"progress": pct, "message": None},
            "idle_timeout": {"state": "Printing" if state in (
                "printing", "paused") else "Ready"},
            "extruder": {"temperature": temp("curr_nozzle_temp"),
                         "target": temp("target_nozzle_temp", 0.),
                         "power": 0., "can_extrude": True},
            "heater_bed": {"temperature": temp("curr_hotbed_temp"),
                           "target": temp("target_hotbed_temp", 0.),
                           "power": 0.},
            "fan": {"speed": round(self.fans.get("fan_speed_pct", 0.)
                                   / 100., 2)},
            "toolhead": {"estimated_print_time": round(self._ept(), 1),
                         "homed_axes": "xyz"},
            "anycubic": {
                "model": self.model_name,
                "firmware": ap.text(self.info.get("version"), 60),
                "state": ap.text(self.info.get("state"), 40),
                "phase": shown.phase if shown and shown.running else "",
                "speed_mode": ap.whole(self.info.get("print_speed_mode")),
                "aux_fan": self.fans.get("aux_fan_speed_pct"),
                "chamber_fan": self.fans.get("box_fan_level"),
                "time_left": shown.left if shown and shown.running
                else None,
                "code": shown.code if why and shown else 0,
                "user_paused": bool(shown and state == "paused"
                                    and shown.code == ap.USER_PAUSED),
                "units": [dict(u, id=k, slots=[
                    dict(u["slots"][i], index=i)
                    for i in sorted(u["slots"])])
                    for k, u in sorted(self.units.items())],
                "print_ids": {"print": job.id, "start": job.start}
                if job and state != "standby" else {},
                "print_time_known": job is None or job.whole},
            "anycubic_model " + self.family: {"name": self.model_name}}
        chamber = temp("curr_chamber_temp")
        if chamber:
            # (0 on one that has no sensor: lan)
            out["anycubic_chamber"] = {
                "temperature": chamber,
                "target": temp("target_chamber_temp", 0.)}
        if self.fitted.get("camera") and "/live/" in self._camera:
            # One that sends its picture to whoever asks (link, control);
            # an address with /flv says that it has to be started first
            # (local). This is what offers the FFmpeg plugin
            out["rtsp_camera"] = {"liveview": "on"}
        damp = [{"id": k, "percent": u["humidity"],
                 "drying": u.get("drying") == 1}
                for k, u in sorted(self.units.items())
                if 1 <= u.get("humidity", 0) <= 100]
        if damp:
            out["ace_humidity"] = {"units": damp}
        if self.spool and not self.units:
            out["external_spool"] = {
                "status": "loaded" if self.spool["loaded"] else "ready"
                if self.spool["material"] else "empty",
                "material": self.spool["material"],
                "color": self.spool["color"], "brand": "", "grams": None,
                "active": self.spool["loaded"]}
        return out

    def _changed(self) -> None:
        """Something changed: pushed to the component, only what differs."""
        cb = self.notify.get("notify_status_update")
        if cb is None or not self._subscribed or \
                not self.connected.is_set():
            return
        st = json.loads(json.dumps(self._status(), default=str))
        diff: Dict[str, Dict[str, Any]] = {}
        for obj, fields in st.items():
            if obj == "toolhead":
                continue        # (its clock ticks: asked for when needed)
            old = self._sent.get(obj) or {}
            ch = {k: v for k, v in fields.items() if old.get(k) != v}
            if set(ch) <= {"print_duration", "total_duration"}:
                continue        # (these tick: sent with other changes)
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


def certificate_wanted(said: List[str]) -> str:
    """How the broker hung up before the login: "certificate" when TLS says
    that ours (or none) wasn't accepted, "dropped" when it says nothing of
    the kind."""
    words = " ".join(said).upper().replace(" ", "_")
    return "certificate" if any(w in words for w in (
        "CERTIFICATE_REQUIRED", "BAD_CERTIFICATE", "UNKNOWN_CA",
        "CERTIFICATE_UNKNOWN", "UNSUPPORTED_CERTIFICATE",
        "HANDSHAKE_FAILURE", "ACCESS_DENIED")) else "dropped"


def look(host: str, got: Dict[str, Any]) -> Dict[str, Any]:
    """What the broker does with the certificate it gave out itself, with no
    login sent: hangs up over it, or waits for the login ("open").
    (Blocking.)"""
    said, how = [], ""
    this = {"with_certificate": bool(got["cert"] and got["key"])}
    try:
        with socket.create_connection((host, got["port"]), timeout=8) as s, \
                tls(got, this).wrap_socket(s) as t:
            t.settimeout(3)
            how = "dropped" if not t.recv(1) else "open"
    except socket.timeout:
        how = "open"
    except OSError as e:
        said.append(str(e))
        how = certificate_wanted(said)
    return dict(this, result=how, tls=" ".join(said)[:300])


def tls(got: Optional[Dict[str, Any]],
        note: Optional[Dict[str, Any]] = None) -> ssl.SSLContext:
    """The printer signs its own certificate, so there is nothing to check
    it against (local, lan, link). `got`: with the certificate the printer
    gave out for this connection; Python reads one only from a file, which
    is gone again at once. One that couldn't be used is said in `note`
    (last_try in the diagnostics). (Blocking.)"""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if got:
        fd, path = tempfile.mkstemp(suffix=".pem")      # (only ours to read)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(got["cert"].strip() + "\n" + got["key"].strip()
                        + "\n")
            try:
                ctx.load_cert_chain(path)
            except ssl.SSLError:
                # (signed with SHA-1, or a short key: too weak for OpenSSL's
                # own rules, but it is the printer that asks for it)
                ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
                ctx.load_cert_chain(path)
        except (ssl.SSLError, ValueError) as e:
            if note is not None:        # (without, then)
                note.update(with_certificate=False,
                            not_loaded=str(e)[:200])
        finally:
            os.remove(path)
    return ctx


# The interface the standalone host builds printers with
MoonrakerClient = AnycubicClient
__all__ = ["AnycubicClient", "MoonrakerClient", "RpcError", "CLIENTS"]
