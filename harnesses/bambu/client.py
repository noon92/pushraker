# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A Bambu Lab printer, made to look like a Moonraker to the rest of
pushraker: BambuClient has MoonrakerClient's interface (harnesses/
moonraker/client.py), so the Moonraker connector's Shim and the unchanged
component run on it.

What it does:
  MQTT (8883)   subscribes to device/<serial>/report: the printer pushes a
                full status once (pushall, asked for at connect and every
                PUSHALL_EVERY) and then only what changed. Merged here.
  status        translated into the Klipper objects the component reads
                (print_stats, virtual_sdcard, display_status, extruder,
                heater_bed, fan, idle_timeout, webhooks, toolhead,
                filament_switch_sensor) plus "bambu" (everything the
                printer reported, for templates) and "bambu_model <key>"
                (which printer: the harness matches on it); changes are
                pushed as notify_status_update
  faults        new HMS codes and print errors -> notify_exception_
                notification, with Bambu's own texts (protocol.py)
  files         the job's .gcode.3mf from the SD card (FTPS, 990): its
                plate's G-code, thumbnail and metadata, as Moonraker's file
                API would give them
  history       print jobs, worked out from gcode_state

  light         "bambu_lights chamber_light", for "Turn on light for pictures" (set_light)

Read only but for that light: nothing else is ever sent to the printer than
pushall and get_version (printer.gcode.script is accepted and dropped)."""

from __future__ import annotations

import asyncio
import itertools
import concurrent.futures
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from typing import (
    Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple)

from . import protocol as bp
from . import spools as ams_spools
from .moonraker import moonraker
from .words import T, in_english, words

# The Moonraker connector's error: the Shim catches that one
RpcError = moonraker().RpcError

log = logging.getLogger(__name__)

Handler = Callable[..., Any]
PUSHALL_EVERY = 300.        # seconds between full status reports asked for
QUIET_PUSHALL = 60.         # ask again after this long with nothing heard
CONNECT_TIMEOUT = 20.
RECONNECT_MAX = 30.
# (a whole status is about 30 KB)
MESSAGE_MAX = 1024 * 1024
WAITING = 20                # messages waiting to be read
RAW_MAX = 4 * 1024 * 1024   # what the printer said in all, as text
RAW_LOOK = 500              # messages between two looks at that
LIGHTS = bp.LIGHTS          # for pictures
LIGHT_ANSWER = 2.           # an answer to a command for the light, at most
LIGHT_DEAF = 600.           # none came: not switched on again for this long
# A status sent before the command can come after its answer (an X1 sends all
# of it about once a second): one that says otherwise so soon after the
# command counts only once no other has come for as long again
LIGHT_STALE = 3.
# A light as Klipper's color_data (red, green, blue, white), for pushraker's
# lights.py: on as it sets one that was off (lights.on_from), or on by a
# command somebody else gave since, which it then leaves alone
DARK, LIT, THEIRS = (0., 0., 0., 0.), (1., 1., 1., .01), (1., 1., 1., .02)
# A picture so soon after the light went on: not one from before the camera
# had got used to it. Waited for this long, at most
LIGHT_NEW = 5.
LIGHT_SETTLED = 1.
LIGHT_FRAME_WAIT = 2.5
# The job's file wasn't on the SD card once the print ran: once more after
# this long (seconds)
FILE_AGAIN = 20.
# How long the command that starts a print waits for that print (seconds:
# ha-bambulab's)
SLOTS_FOR = 600.
# An HMS message belongs to a pause when it came within this long of it
# (seconds)
HMS_NEAR = 30.
# A print's end first heard of within this long of the last message before
# it was seen, connection lost or not (seconds)
SEEN = 60.
# Printing hasn't begun: the layer, percentage and time left reported are
# still the last print's
BEFORE = ("PREPARE", "SLICING")
PROGRESS = ("layer_num", "mc_percent", "mc_remaining_time")
# A picture from the live view stands in for a new one while it's this
# recent (seconds)
LIVE_FRESH = 5.


def _no_description() -> str:
    return T("bambu.fault.unknown", "No description known")

# The stretches of video kept for a viewer who's a moment behind
VIDEO_KEPT = 4
# The job file copied for its metadata and G-code, at most this big
FILE_MAX = 300 * 1024 * 1024
# The current jobs' 3MF files on disk, of every client, and the number of
# the next one
JOB_FILES: set = set()
JOB_N = itertools.count(1)

# Every live client, by printer address: the harness's snapshot() finds
# its printer's here
CLIENTS: Dict[str, "BambuClient"] = {}


def _limited(mqtt: Any, most: int) -> Any:
    """paho's client, one that hangs up on a message announced as longer than
    `most`: it gathers up to 256 MB before anybody sees it."""
    class Client(mqtt.Client):      # type: ignore[misc]
        def _sock_recv(self, size: int) -> Any:
            # (it asks for all that is left of the message)
            if size > most:
                raise ConnectionError("the message is too large")
            return super()._sock_recv(size)
    return Client


def _merge(into: Dict[str, Any], new: Dict[str, Any]) -> None:
    for k, v in new.items():
        if isinstance(v, dict) and isinstance(into.get(k), dict):
            _merge(into[k], v)
        else:
            into[k] = v


# (an A1 mini's whole status has 64, one with what changed 17 at most)
FULL_FIELDS = 40


def _full_status(p: Dict[str, Any]) -> bool:
    """The answer to a pushall: everything, not only what changed. Its
    "msg" is 0, as an X1's, which always sends everything, is or has none
    (ha-bambulab). A message with only what changed has 1, and can have
    these two fields all the same; but one with this many fields is all of
    it, whatever a model puts in its "msg"."""
    return p.get("command") == "push_status" and "gcode_state" in p and \
        "nozzle_temper" in p and (not _num(p.get("msg"))
                                  or len(p) >= FULL_FIELDS)


def _is_status(p: Dict[str, Any]) -> bool:
    """Whether this `print` message is the printer's status. The printer
    also answers every command there, whoever sent it, with the command's
    own fields (project_file's `cfg` is the slicer's, clean_print_error's
    `print_error` the one to clear): those are never its status. Old
    firmware's status has no `command`."""
    return p.get("command") in (None, "push_status")


def _bits(v: Any) -> Optional[int]:
    try:
        return int(v, 16) if isinstance(v, str) else int(v)
    except (TypeError, ValueError):
        return None


def _merge_ams(old: Any, new: Dict[str, Any], full: bool) -> List[Any]:
    """The AMS units after a message (print.ams): it can list only some
    units and slots, and for a slot only what changed (Bambuddy #784, an
    H2D: {id, state}), so they are merged by their ids. A slot is empty
    when the message says so: no more than its id, no material, a state
    without a spool (spools.spool_there; an AMS HT says 9 with its spool
    in), or its bit in tray_exist_bits."""
    units = {str(u.get("id")): u for u in old or [] if isinstance(u, dict)}
    listed = []
    for u in new.get("ams") or []:
        if not isinstance(u, dict):
            continue
        uid = str(u.get("id"))
        listed.append(uid)
        was = units.get(uid) or {}
        trays = {str(t.get("id")): t for t in was.get("tray") or []
                 if isinstance(t, dict)}
        for t in u.get("tray") or []:
            if not isinstance(t, dict):
                continue
            tid = str(t.get("id"))
            if "tray_type" in t:
                empty = not t["tray_type"]
            else:
                empty = set(t) <= {"id"} or (
                    "state" in t and not ams_spools.spool_there(t["state"])
                    and _num(uid) < 128)
            trays[tid] = dict(t) if empty else {**trays.get(tid, {}), **t}
        units[uid] = {**was, **u}
        if trays:
            units[uid]["tray"] = [trays[k] for k in sorted(trays, key=_num)]
    # Unplugged: a full status doesn't list it, or its bit is off (known
    # for units 0-3 only)
    there = _bits(new.get("ams_exist_bits"))
    for uid in [k for k in units if k not in listed]:
        n = int(_num(uid, -1))
        if full or (there is not None and (
                (not there and not listed)
                or (0 <= n <= 3 and not there >> n & 1))):
            del units[uid]
    # (all off as the printer switches off says nothing about spools)
    spools = _bits(new.get("tray_exist_bits"))
    if spools is not None and (spools or new.get("power_on_flag", True)):
        for uid, u in units.items():
            n = int(_num(uid, -1))
            if not (0 <= n <= 3 or 128 <= n <= 135):
                continue
            u["tray"] = [
                t if spools >> (16 + n - 128 if n >= 128 else
                                n * 4 + int(_num(t.get("id")))) & 1
                else {"id": t.get("id")} for t in u.get("tray") or []]
    return [units[k] for k in sorted(units, key=_num)]



def _external_spool(t: Dict[str, Any], active: bool) -> Dict[str, Any]:
    """printer.external_spool: the spool on the printer's holder. Grams
    left only for Bambu's own (RFID) spools: the printer says 100% for any
    other."""
    material = str(t.get("tray_type") or "")
    try:
        remain = float(t.get("remain"))
        weight = float(t.get("tray_weight") or 0)
    except (TypeError, ValueError):
        remain, weight = -1., 0.
    grams = round(remain / 100. * weight) if 0 <= remain <= 100 and \
        weight > 0 and str(t.get("tag_uid") or "").strip("0") else None
    return {"status": "loaded" if active else "ready" if material
            else "empty",
            "material": material,
            "color": str(t.get("tray_color") or "")[:6],
            "brand": str(t.get("tray_sub_brands") or ""),
            "grams": grams, "active": active}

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


def _num(v: Any, default: float = 0.) -> float:
    """A number of the printer's; never NaN or endless."""
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return n if n == n and abs(n) != float("inf") else default


class Job:
    """One print job, from gcode_state."""

    def __init__(self, n: int, filename: str, now: float) -> None:
        self.id = "%06X" % n
        self.filename = filename
        self.start = now
        self.end: Optional[float] = None
        self.status = "in_progress"
        self.printing_since: Optional[float] = None
        self.printed = 0.            # seconds in RUNNING, not paused
        self.moved = 0.              # by how much the clock was set meanwhile
        # Whether all of it was seen, so that `printed` is its print time;
        # and whether its end was, so that `end` is when it ended
        self.whole = True
        self.end_seen = True
        self.meta: Dict[str, Any] = {}
        # The last print's progress, still reported (PROGRESS): not this
        # one's until another value comes
        self.stale: Dict[str, float] = {}
        # What tells this job from another one (_track_job)
        self.ids: Dict[str, str] = {}
        # Its print_error: in the pause it's in, and when it failed
        self.pause_error = 0
        self.error = 0
        # Its file (_fetch): on the SD card by now; printing; looked for
        # once without all of it found (Print started doesn't wait longer)
        self.file_there = asyncio.Event()
        self.printing = asyncio.Event()
        self.tried = asyncio.Event()
        # The files it can be, where the printer gives only its project
        self.names: List[str] = []
        # The plate it named itself
        self.plate = 0
        # The AMS slot of each of the slicer's filaments (spools.py);
        # None: not said
        self.slots: Optional[List[Any]] = None
        # The stages of its preparation, once the printer announced them,
        # and what the command that started it asks for (bp.preprint)
        self.stages: Optional[List[Any]] = None
        self.options: Optional[Dict[str, Optional[bool]]] = None

    def release(self) -> None:
        """Nothing waits for this job any more."""
        self.file_there.set()
        self.printing.set()

    def print_duration(self, now: float) -> float:
        extra = now - self.printing_since if self.printing_since else 0.
        return self.printed + extra

    def total(self, now: float) -> float:
        return (self.end or now) - self.start - self.moved

    def record(self, now: float) -> Dict[str, Any]:
        end = self.end or now
        return {"job_id": self.id, "filename": self.filename,
                "status": self.status, "start_time": self.start,
                "end_time": self.end if self.end_seen else None,
                "total_duration": self.total(end),
                "print_duration": self.print_duration(end),
                "print_time_known": self.whole,
                "filament_used": 0., "metadata": dict(self.meta),
                "exists": True}


class OtherPrinter(Exception):
    """Another printer's certificate at this printer's address."""


class BambuClient:
    """One Bambu printer. `url`: bambu://<address>. The serial number
    comes as `username` and the LAN access code as `password` (the
    printer's settings keep them there)."""

    # Which connector this is (its diagnostics.py)
    CONNECTOR = "bambu"
    # A job's file can reach the SD card after its print started (the Shim
    # asks for its details again then)
    LATE_FILES = True

    def __init__(self, url: str, api_key: str = "", session: Any = None,
                 username: str = "", password: str = "",
                 agent: str = "") -> None:
        if "://" not in url:
            url = "bambu://" + url
        self.url = url.rstrip("/")
        self.serial = (username or "").strip().upper()
        self.code = (password or "").strip()
        self.api_key = api_key
        self.agent = agent or "pushraker"
        self.family, self.model_name = bp.model(self.serial)
        # MoonrakerClient's interface (the Shim sets and reads these)
        self.notify: Dict[str, Handler] = {}
        self.remote: Dict[str, Handler] = {}
        # Debug logging's recording (pushraker.debuglog): each report from
        # the printer, as it came (method "mqtt")
        self.tap: Optional[Callable[[str, Any], None]] = None
        # The live view (live()): viewers, the latest picture
        self._viewers = 0
        self._live_task: Optional[asyncio.Task] = None
        self._frame = b""
        self._frame_n = 0
        self._frame_at = 0.
        # Why the live view last stopped ("": it didn't, or was closed)
        self.live_error = ""
        # The live view as video (an RTSP camera's own, passed on): one
        # FFmpeg however many watch; the type and header every viewer
        # starts with, and the last few stretches of video, numbered
        self._vviewers = 0
        self._video_task: Optional[asyncio.Task] = None
        self._vstart: Optional[tuple] = None
        self._vparts: List[tuple] = []
        # Each run (live, video) once it's been told to stop
        self._stopping: Dict[str, List[bool]] = {}    # per run
        self._vn = 0
        self._vcond = asyncio.Condition()
        self.video_error = ""
        self._frame_cond = asyncio.Condition()
        # The nozzle in use, on a printer with two (kept while they
        # switch), and whether the AMS slot named for each nozzle is older
        # than tray_now (spools.slot_now)
        self._nozzle = ""
        self._snow_old = False
        # The last stage seen (stg_cur), for the end-of-print marker
        self._stage = -1
        self.requests: Dict[str, Callable[[Any], Awaitable[Any]]] = {}
        # No macros on a Bambu: no remote methods
        self.remote_missing: set = {"pushraker"}
        self.remote_taken: set = set()
        self.on_connect: Optional[Callable[[], Awaitable[None]]] = None
        self.on_disconnect: Optional[Callable[[], Awaitable[None]]] = None
        # Standalone: whether the certificate is this printer's (pushraker.
        # standalone.identity's Identity; None: not asked)
        self.identity: Any = None
        self.connected = asyncio.Event()
        self.last_error = ""
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._mqtt: Any = None
        self._task: Optional[asyncio.Task] = None
        self._closing = False
        # What the printer reported (merged), and when last
        self.raw: Dict[str, Any] = {}
        self._merges = 0
        self.version: Dict[str, Any] = {}
        self._heard = 0.
        # (the same by the clock, which goes on while this machine sleeps)
        self._heard_at = 0.
        self._clock = time.time() - _steady()   # (_now)
        self._full = asyncio.Event()
        self._sent: Dict[str, Dict[str, Any]] = {}
        self._subscribed = False
        # The lights: what the printer said last of each, and what a command
        # of Pushraker's made of it since, (mode, when); those on by
        # somebody else's command; Pushraker's commands without an answer
        # yet, by their sequence_id
        self._light_told: Dict[str, Tuple[str, float]] = {}
        self._light_set: Dict[str, Tuple[str, float]] = {}
        self._light_theirs: set = set()
        # One the printer refuses while the other goes on (it names a light
        # it doesn't have): not sent anything again, taken to be as asked
        self._light_never: Dict[str, str] = {}
        # Those of them that only didn't answer: they may have done it, so
        # they are told to go off with the other all the same
        self._light_unsure: set = set()
        self._light_waits: Dict[str, Tuple[
            str, str, "asyncio.Future[None]"]] = {}
        self._light_n = int(time.time() * 10) % 100000000
        self._light_mine: List[str] = []
        self._light_deaf = 0.
        self._lit_at = float("-inf")
        self._t0 = time.monotonic()
        # Jobs (history), newest last
        self.jobs: List[Job] = []
        # The menu calibration running (machine_state_manager.main_state)
        self._cal_state = 9
        self._job_n = int(time.time()) & 0xFFFFF
        self._state = ""
        self._hms_seen: set = set()
        # When each HMS message there is came, when the print_error did,
        # and when the print paused
        self._hms_at: Dict[tuple, float] = {}
        self._error_at = float("-inf")
        # The AMS slots named by the last command that starts a print, not
        # any job's yet (_track_slots)
        self._slots: Optional[List[Any]] = None
        self._slots_at = 0.
        self._options: Optional[Dict[str, Optional[bool]]] = None
        self._options_at = 0.
        # What else that command said of its print, for the job it starts
        # (_new_job)
        self._start: Dict[str, Any] = {}
        self._start_at = 0.
        self._paused_at: Optional[float] = None
        # Connected again: the first full status can be another job's.
        # How things were when last heard of (_lost)
        self._rejoin = False
        self._before = {"at": 0., "pct": 0., "layer": 0., "left": 0.}
        # What the printer reports, handled one at a time (_work)
        self._queue: "asyncio.Queue[Any]" = asyncio.Queue()
        self._worker: Optional[asyncio.Task] = None
        self._error_seen = 0
        # The job file's contents, by its name on the SD card
        self.files: Dict[str, Dict[str, Any]] = {}
        self._file_tasks: Dict[str, asyncio.Future] = {}
        self.cache = ""

    # ---- MoonrakerClient's interface ------------------------------------

    @property
    def host(self) -> str:
        return urllib.parse.urlsplit(self.url).hostname or ""

    @property
    def session(self) -> Any:
        raise RpcError("no HTTP session on a Bambu printer")

    def start(self) -> None:
        self._loop = asyncio.get_event_loop()
        CLIENTS[self.host] = self
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def close(self) -> None:
        self._closing = True
        if CLIENTS.get(self.host) is self:
            CLIENTS.pop(self.host, None)
        self._stop_mqtt()
        if self._worker is not None:
            self._worker.cancel()
        if self.jobs:
            # (a file still waited for: no longer)
            self.jobs[-1].release()
        if self._task:
            self._task.cancel()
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

    async def login(self) -> None:
        return None

    async def call(self, method: str, params: Optional[Dict[str, Any]] = None,
                   timeout: float = 30.) -> Any:
        p = params or {}
        if method == "printer.info":
            return {"state": "ready" if self.connected.is_set() else
                    "startup", "state_message": "Printer is ready",
                    "hostname": self.model_name, "software_version":
                    (self.version.get("ota") or ""), "app": "Bambu Lab"}
        if method == "printer.objects.list":
            return {"objects": list(self._status().keys())}
        if method in ("printer.objects.query", "printer.objects.subscribe"):
            if method.endswith("subscribe"):
                self._subscribed = True
            st = self._status()
            want = p.get("objects") or {}
            out: Dict[str, Any] = {}
            for obj, fields in want.items():
                if obj not in st:
                    continue
                if fields:
                    out[obj] = {f: st[obj][f] for f in fields
                                if f in st[obj]}
                else:
                    out[obj] = dict(st[obj])
            if method.endswith("subscribe"):
                self._sent = json.loads(json.dumps(st, default=str))
            return {"status": out, "eventtime": self._ept()}
        if method == "printer.gcode.script":
            # Read only: pushraker's macros don't exist on a Bambu
            return "ok"
        if method == "server.config":
            return {"config": {}}
        if method == "server.webcams.list":
            return {"webcams": []}
        if method == "server.history.list":
            limit = int(p.get("limit") or 50)
            now = self._now()
            jobs = [j.record(now) for j in reversed(self.jobs)][:limit]
            return {"count": len(jobs), "jobs": jobs}
        if method == "server.history.get_job":
            now = self._now()
            for j in self.jobs:
                if j.id == p.get("uid"):
                    return {"job": j.record(now)}
            raise RpcError("job not found", 404)
        if method == "server.job_queue.status":
            return {"queued_jobs": [], "queue_state": "ready"}
        if method == "server.files.metadata":
            return await self._metadata(str(p.get("filename") or ""))
        if method == "machine.proc_stats":
            return {}
        if method == "machine.system_info":
            return {"system_info": {"network": {}}}
        raise RpcError(f"{method}: not on a Bambu printer", -32601)

    async def http_json(self, method: str, path: str, **kw: Any) -> Any:
        raise RpcError("no HTTP API on a Bambu printer")

    async def download(self, path: str, dest: str,
                       limit: int = FILE_MAX) -> bool:
        """/server/files/gcodes/<name>: the job's G-code (its plate's,
        from the 3MF), or .thumbs/<name>.png: its thumbnail."""
        rel = urllib.parse.unquote(path.split("/server/files/gcodes/", 1)[-1])
        name = rel
        thumb = False
        if "/.thumbs/" in "/" + rel:
            thumb = True
            name = rel.split(".thumbs/", 1)[1].rsplit(".png", 1)[0]
            folder = rel.split(".thumbs/", 1)[0]
            name = folder + name
        f = await self._file(name)
        data = (f or {}).get("thumbnail" if thumb else "gcode")
        if not data or (thumb and len(data) > limit):
            return False
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        if not thumb:
            # Out of the 3MF, piece by piece, in a thread
            try:
                return await asyncio.get_event_loop().run_in_executor(
                    None, bp.extract, f["file"], data, dest, limit)
            except Exception as e:
                log.info("[pushraker] %s: the G-code of %s: %s", self.host,
                         name, e)
                return False
        with open(dest + ".part", "wb") as out:
            out.write(data)
        os.replace(dest + ".part", dest)
        return True

    async def upload(self, *a: Any, **k: Any) -> Any:
        raise RpcError("read only")

    async def delete_file(self, path: str) -> Any:
        raise RpcError("read only")

    async def fetch(self, path: str) -> Any:
        return 404, ""

    async def fetch_text(self, path: str) -> Optional[str]:
        return None

    # ---- the camera (the harness's snapshot()) --------------------------

    def snapshot(self) -> bytes:
        """Blocking: called in a thread. The X1/H2/P2 camera (RTSP on
        322) when the printer reports one, else the A1/P1 camera (port
        6000), then RTSP: whichever answers. Said plainly when the printer
        reports LAN Mode Liveview off."""
        # (the light has just gone on for this picture)
        lit = self._lit_at + LIGHT_SETTLED
        new = time.monotonic() - self._lit_at < LIGHT_NEW
        if new:
            end = time.monotonic() + LIGHT_FRAME_WAIT
            while self._live_task is not None and \
                    not self._live_task.done() and self._frame_at < lit \
                    and time.monotonic() < end:
                time.sleep(.05)
        if self._frame and self._live_task is not None \
                and not self._live_task.done() \
                and time.monotonic() - self._frame_at < LIVE_FRESH:
            # Someone is watching the live view: its newest picture (no
            # second connection to the camera)
            return self._frame
        rtsp = bp.rtsp_state(self.raw)
        if rtsp == "on":
            # Its camera is RTSP: straight there (it has no port 6000
            # camera, which may time out rather than refuse)
            return bp.rtsp_snapshot(self.host, self.code)
        try:
            if new:
                return bp.snapshot(self.host, self.code, after=lit,
                                   wait=LIGHT_FRAME_WAIT)
            return bp.snapshot(self.host, self.code)
        except Exception as e:
            first = e
        if rtsp == "off":
            raise bp.CameraOff(bp.liveview_off())
        try:
            return bp.rtsp_snapshot(self.host, self.code)
        except Exception as e:
            # Neither: the 6000 camera's reason on a model that doesn't
            # report RTSP at all, else the RTSP one's
            last = e if rtsp else first
            raise (bp.CameraOff if isinstance(last, bp.CameraOff)
                   else RuntimeError)(words(last)) from None

    # ---- the light for pictures (pushraker.lights) -----------------------

    def _light_mode(self, node: str) -> str:
        """How this light is: what the printer said last, or what a command
        since has made of it."""
        if node in self._light_never:
            return self._light_never[node]
        told, at = self._light_told.get(node) or ("off", 0.)
        mode, since = self._light_set.get(node) or (told, float("-inf"))
        if at <= since or told != mode and at < since + LIGHT_STALE and \
                time.monotonic() < since + 2 * LIGHT_STALE:
            return mode
        return told

    def _light_colors(self, nodes: Sequence[str]
                      ) -> List[Tuple[float, float, float, float]]:
        return [DARK if self._light_mode(n) == "off" else
                THEIRS if n in self._light_theirs else LIT
                for n in nodes]

    async def set_light(self, name: str, want: Sequence[
            Tuple[float, float, float, float]]) -> None:
        """Each light in the object's name on or off; one that is so already isn't sent anything.
        Done when the printer says so. Raises with its reason when it
        refuses, TimeoutError when it doesn't answer."""
        nodes = [(n, "on" if max(c) > .5 else "off") for n, c in zip(
            [n for n in name.split()[1:] if n in self._light_told], want)]
        for n, m in nodes:
            if n in self._light_never:
                self._light_never[n] = m
        send = [(n, m) for n, m in nodes
                if (self._light_mode(n) == "off") != (m == "off")]
        on = any(m == "on" for _n, m in send)
        if on and time.monotonic() < self._light_deaf:
            raise RuntimeError("the printer didn't answer the last time")
        if not on:
            for n, m in nodes:
                if m == "off" and n in self._light_unsure:
                    self._light_command(n, m)
        left = await self._light_send(send)
        if left and len(left) < len(send):
            if on:
                self._light_unsure |= {
                    n for n, _m, e in left
                    if isinstance(e, asyncio.TimeoutError)}
                self._light_never.update((n, m) for n, m, _e in left)
                left = []
            else:
                left = await self._light_send([(n, m) for n, m, _e in left])
        if left:
            why = left[0][2]
            if on and isinstance(why, asyncio.TimeoutError) and \
                    self.connected.is_set():
                self._light_deaf = time.monotonic() + LIGHT_DEAF
            raise why
        # (one left on by somebody else before: Pushraker's picture has it)
        self._light_theirs -= {n for n, m in nodes if m == "on"}
        if on:
            self._lit_at = time.monotonic()

    async def _light_send(self, send: List[Tuple[str, str]]
                          ) -> List[Tuple[str, str, BaseException]]:
        """The commands, and those that weren't done, with why."""
        waits: List["asyncio.Future[None]"] = []
        for node, mode in send:
            fut = asyncio.get_running_loop().create_future()
            waits.append(fut)
            self._light_command(node, mode, fut)
        try:
            if waits:
                await asyncio.wait(waits, timeout=LIGHT_ANSWER)
            return [(n, m, f.exception() or RuntimeError() if f.done() else
                     asyncio.TimeoutError("no answer from the printer"))
                    for (n, m), f in zip(send, waits)
                    if not f.done() or f.exception() is not None]
        finally:
            for sid in [s for s, w in self._light_waits.items()
                        if w[2] in waits]:
                del self._light_waits[sid]

    def _light_command(self, node: str, mode: str,
                       fut: "Optional[asyncio.Future[None]]" = None) -> None:
        self._light_n += 1
        sid = str(self._light_n)
        self._light_mine = self._light_mine[-19:] + [sid]
        if fut is not None:
            self._light_waits[sid] = (node, mode, fut)
        # (as Bambu Studio sends it)
        self._request({"system": {
            "sequence_id": sid, "command": "ledctrl", "led_node": node,
            "led_mode": mode, "led_on_time": 500, "led_off_time": 500,
            "loop_times": 1, "interval_time": 1000}})

    def _light_answer(self, s: Dict[str, Any]) -> None:
        """The printer's answer to a command for a light: Pushraker's, or
        somebody else's (they come to everybody who listens)."""
        node, mode = str(s.get("led_node")), str(s.get("led_mode"))
        result = str(s.get("result") or "").lower()
        if node not in LIGHTS or not result:
            return
        sid = str(s.get("sequence_id"))
        now = time.monotonic()
        if sid in self._light_mine:
            _n, _m, fut = self._light_waits.get(sid) or ("", "", None)
            if result == "success":
                self._light_set[node] = (mode, now)
                if fut is not None and not fut.done():
                    fut.set_result(None)
            elif fut is not None and not fut.done():
                fut.set_exception(RuntimeError("the printer refused: " + str(
                    s.get("reason") or result)))
        elif result == "success" and node in self._light_told:
            self._light_told[node] = (mode, now)
            self._light_set.pop(node, None)
            if mode == "off":
                self._light_theirs.discard(node)
            else:
                self._light_theirs.add(node)

    def _light_report(self, rows: Any) -> None:
        now = time.monotonic()
        for r in rows if isinstance(rows, list) else []:
            node = r.get("node") if isinstance(r, dict) else None
            if node not in LIGHTS or not isinstance(r.get("mode"), str):
                continue
            self._light_told[node] = (r["mode"], now)
            if self._light_mode(node) == "off":
                self._light_theirs.discard(node)
            for n, mode, fut in list(self._light_waits.values()):
                if n == node and mode == r["mode"] and not fut.done():
                    fut.set_result(None)

    async def live(self) -> Any:
        """The camera's pictures for pushraker's live view (the Live Camera
        link's bridge): one connection to the printer however many watch,
        open only while someone does; each JPEG passed on as it is (no
        re-encoding)."""
        self._viewers += 1
        try:
            await self._wait_out(self._live_task, "live")
            if self._live_task is None or self._live_task.done():
                # (its own stop flag from now: whoever comes before it
                # has run a line must not take it for the run before)
                self._stopping["live"] = [False]
                self._live_task = asyncio.ensure_future(self._live_run())
            seen = -1
            while not self._closing:
                async with self._frame_cond:
                    await self._frame_cond.wait_for(
                        lambda: self._frame_n != seen or self._live_task.done())
                if self._frame_n == seen:
                    break           # the camera stopped
                seen = self._frame_n
                yield self._frame
        finally:
            self._viewers -= 1

    async def live_video(self) -> Any:
        """The camera's own video for pushraker's live view, where the
        camera is RTSP (the X1, H2, X2D and P2S): first (mime, header),
        then stretches of fragmented MP4, each starting with a whole
        picture. One connection to the printer however many watch, open
        only while someone does; nothing decoded here. Ends at once, with
        video_error saying why, where there's no video to pass on (the
        A1 and P1 cameras send pictures: live())."""
        if bp.rtsp_state(self.raw) != "on":
            self.video_error = bp.liveview_off() \
                if bp.rtsp_state(self.raw) == "off" else \
                T("bambu.camera.no_video", "no video")
            return
        self._vviewers += 1
        try:
            await self._wait_out(self._video_task, "video")
            if self._video_task is None or self._video_task.done():
                self._vstart, self._vparts = None, []
                self._stopping["video"] = [False]
                self._video_task = asyncio.ensure_future(self._video_run())
            task = self._video_task
            async with self._vcond:
                await self._vcond.wait_for(
                    lambda: self._vstart is not None or task.done())
            if self._vstart is None:
                return              # (no video: video_error says why)
            yield self._vstart
            # From the newest stretch there is (a whole picture first),
            # then each as it comes
            seen = self._vparts[-1][0] - 1 if self._vparts else self._vn
            while not self._closing:
                async with self._vcond:
                    await self._vcond.wait_for(
                        lambda: self._vn > seen or task.done())
                new = [x for x in self._vparts if x[0] > seen]
                if not new:
                    break           # the camera stopped
                for n, part in new:
                    seen = n
                    yield part
        finally:
            self._vviewers -= 1

    @staticmethod
    def _own_thread(loop: Any, pump: Callable[[], None],
                    name: str) -> "asyncio.Future[None]":
        """pump() in a thread of its own (a watched camera would hold one
        of the event loop's few shared ones for as long as it's
        watched); the future is done when it ends."""
        fut = loop.create_future()

        def runner() -> None:
            try:
                try:
                    # (as every thread of pushraker's: never ahead of a
                    # print)
                    from pushraker import lowprio
                    lowprio.lower_this_thread()
                except Exception:
                    pass
                pump()
            finally:
                try:
                    loop.call_soon_threadsafe(
                        lambda: fut.done() or fut.set_result(None))
                except RuntimeError:
                    pass
        threading.Thread(target=runner, daemon=True, name=name).start()
        return fut

    async def _wait_out(self, task: Any, what: str) -> None:
        """A run already told to stop (its last viewer left) is waited
        out: whoever comes now gets a run of their own, not its end."""
        if task is not None and not task.done() \
                and (self._stopping.get(what) or [False])[0]:
            try:
                await asyncio.wait_for(asyncio.shield(task), 10)
            except Exception:
                pass

    async def _video_run(self) -> None:
        loop = asyncio.get_event_loop()
        # (a few stretches at most: the thread waits for them to be
        # taken, so a slow reader holds FFmpeg back, not memory)
        q: "asyncio.Queue[Any]" = asyncio.Queue(maxsize=4)
        # (this run's own: one before it, still ending in its thread,
        # never stops this one)
        stopping = self._stopping["video"]
        gone = [False]

        def stop() -> bool:
            # (once it's to stop it stays so: FFmpeg's end then isn't
            # taken for a failure)
            if self._vviewers <= 0 or self._closing or gone[0]:
                stopping[0] = True
            return stopping[0]

        def put(item: Any) -> None:
            fut = asyncio.run_coroutine_threadsafe(q.put(item), loop)
            while True:
                try:
                    fut.result(2)
                    return
                except concurrent.futures.TimeoutError:
                    if gone[0] or loop.is_closed() or not loop.is_running():
                        fut.cancel()
                        raise RuntimeError("stopped")

        def pump() -> None:
            self.video_error = ""
            try:
                for item in bp.rtsp_video(self.host, self.code, stop):
                    put(item)
            except Exception as e:
                self.video_error = str(e)
                log.info("[pushraker] %s camera video: %s", self.host,
                         in_english(e))
            try:
                put(None)
            except Exception:
                pass
        fut = self._own_thread(loop, pump, "pushraker-bambu-video")
        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                async with self._vcond:
                    if item[0] == "start":
                        self._vstart = (item[1], item[2])
                    else:
                        self._vn += 1
                        self._vparts.append((self._vn, item[1]))
                        del self._vparts[:-VIDEO_KEPT]
                    self._vcond.notify_all()
        finally:
            gone[0] = True
        await fut
        async with self._vcond:
            # (nothing of it kept once nobody watches)
            self._vstart, self._vparts = None, []
            self._vcond.notify_all()

    async def _live_run(self) -> None:
        loop = asyncio.get_event_loop()
        q: "asyncio.Queue[Any]" = asyncio.Queue(maxsize=2)
        stopping = self._stopping["live"]

        def stop() -> bool:
            if self._viewers <= 0 or self._closing:
                stopping[0] = True
            return stopping[0]

        def source() -> Any:
            """The camera the printer has, as snapshot() finds it: RTSP
            where the printer reports one (through the FFmpeg plugin),
            else the A1/P1 camera, then RTSP."""
            rtsp = bp.rtsp_state(self.raw)
            if rtsp == "on":
                yield from bp.rtsp_frames(self.host, self.code, stop)
                return
            got = False
            try:
                for jpg in bp.frames(self.host, self.code, stop):
                    got = True
                    yield jpg
                return
            except Exception as e:
                if got:
                    raise
                first = e
            if rtsp == "off":
                raise bp.CameraOff(bp.liveview_off())
            try:
                yield from bp.rtsp_frames(self.host, self.code, stop)
            except Exception as e:
                # Neither: the 6000 camera's reason on a model that
                # doesn't report RTSP at all, else the RTSP one's
                raise RuntimeError(words(e if rtsp else first)) from None

        def pump() -> None:
            self.live_error = ""
            try:
                for jpg in source():
                    loop.call_soon_threadsafe(self._put_frame, q, jpg)
            except Exception as e:
                # (why the live view shows nothing: for its page)
                self.live_error = str(e)
                log.info("[pushraker] %s camera: %s", self.host,
                         in_english(e))
            loop.call_soon_threadsafe(self._put_frame, q, None)
        fut = self._own_thread(loop, pump, "pushraker-bambu-live")
        while True:
            jpg = await q.get()
            if jpg is None:
                break
            async with self._frame_cond:
                self._frame, self._frame_n = jpg, self._frame_n + 1
                self._frame_at = time.monotonic()
                self._frame_cond.notify_all()
        await fut
        async with self._frame_cond:
            self._frame_cond.notify_all()

    @staticmethod
    def _put_frame(q: Any, jpg: bytes) -> None:
        if q.full():
            try:
                q.get_nowait()          # behind: drop the older picture
            except Exception:
                pass
        q.put_nowait(jpg)

    # ---- MQTT ------------------------------------------------------------

    async def _run(self) -> None:
        delay = 1.
        while not self._closing:
            try:
                if not self.serial or not self.code:
                    raise RpcError(T(
                        "bambu.connect.needs", "the serial number and "
                        "access code are needed"))
                await self._connect()
                delay = 1.
                await self._watch()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = words(e) or type(e).__name__
                log.info("[pushraker] %s: %s", self.host,
                         in_english(e) or type(e).__name__)
            finally:
                self._stop_mqtt()
                await self._lost()
            if self._closing:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def _connect(self) -> None:
        import paho.mqtt.client as mqtt
        client = _limited(mqtt, MESSAGE_MAX)
        loop = self._loop or asyncio.get_event_loop()
        up = asyncio.Event()
        failed: List[str] = []
        try:
            c = client(mqtt.CallbackAPIVersion.VERSION2,
                            client_id=f"{self.agent}-{os.getpid()}")
        except AttributeError:
            c = client(client_id=f"{self.agent}-{os.getpid()}")
        c.username_pw_set(bp.USER, self.code)
        c.tls_set_context(bp.tls())
        try:
            c.connect_timeout = CONNECT_TIMEOUT
        except Exception:
            pass

        def on_connect(cl: Any, _u: Any, _f: Any, rc: Any, *_r: Any) -> None:
            bad = rc.is_failure if hasattr(rc, "is_failure") else rc != 0
            if bad:
                failed.append(
                    T("bambu.connect.bad_code",
                      "the printer refused the access code")
                    if "auth" in str(rc).lower() or str(rc) in ("4", "5")
                    else T("bambu.connect.refused", "refused: {reason}",
                           reason=rc))
                loop.call_soon_threadsafe(up.set)
                return
            # Ready once the subscription is in place: a pushall asked
            # for before that would be answered to no one
            cl.subscribe(f"device/{self.serial}/report")

        def on_subscribe(*_a: Any) -> None:
            loop.call_soon_threadsafe(up.set)

        def on_disconnect(_c: Any, _u: Any, *_r: Any) -> None:
            # (this connection's own flag: an old client, stopped in its
            # own thread, can say so after the next connection is up)
            loop.call_soon_threadsafe(dropped.set)

        room = threading.Semaphore(WAITING)

        def take(body: Any) -> None:
            try:
                self._report(body)
            finally:
                room.release()

        def on_message(_c: Any, _u: Any, msg: Any) -> None:
            # (one that talks faster than it can be read waits)
            if len(msg.payload) > MESSAGE_MAX:
                return
            if not room.acquire(timeout=CONNECT_TIMEOUT):
                # (connected again: it then says everything once more)
                loop.call_soon_threadsafe(dropped.set)
                return
            try:
                body = json.loads(msg.payload)
                if self.tap is not None:
                    loop.call_soon_threadsafe(self.tap, "mqtt", body)
                loop.call_soon_threadsafe(take, body)
            except Exception:
                room.release()

        self._dropped = dropped = asyncio.Event()
        c.on_connect, c.on_disconnect, c.on_message = \
            on_connect, on_disconnect, on_message
        c.on_subscribe = on_subscribe
        who, cert = self.identity, [b""]

        def on_socket_open(_c: Any, _u: Any, sock: Any) -> None:
            # The printer's certificate, which has its serial number,
            # before the access code is sent
            try:
                cert[0] = sock.getpeercert(binary_form=True) or b""
                other = who.cert_other(cert[0])
            except Exception:
                return
            if other:
                sock.close()
                raise OtherPrinter()
        if who is not None:
            c.on_socket_open = on_socket_open
        try:
            await loop.run_in_executor(None, c.connect, self.host,
                                       bp.MQTT_PORT, 30)
        except OtherPrinter:
            raise RpcError(who.cert_refused(cert[0]))
        c.loop_start()
        self._mqtt = c
        try:
            await asyncio.wait_for(up.wait(), CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            raise RpcError(T("bambu.connect.no_answer",
                             "no answer from the printer"))
        if failed:
            raise RpcError((who and who.cert_refused(cert[0])) or failed[0])
        self._full.clear()
        self._light_deaf = 0.
        self._pushall()
        self._request({"info": {"sequence_id": "1",
                                "command": "get_version"}})
        try:
            await asyncio.wait_for(self._full.wait(), CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            raise RpcError((who and who.cert_refused(cert[0])) or T(
                "bambu.connect.no_status", "connected, but the printer sent "
                "no status (wrong serial number?)"))
        # The model it names itself (get_version): a moment more, so the
        # harness is picked by it; the serial's prefix if it doesn't come
        for _ in range(30):
            if self.version:
                break
            await asyncio.sleep(0.1)
        # What's already wrong when we connect isn't news: only later ones
        # are reported
        self._hms_seen = {(int(_num(h.get("attr"))), int(_num(h.get("code"))))
                          for h in self.raw.get("hms") or []
                          if isinstance(h, dict)}
        self._error_seen = int(_num(self.raw.get("print_error")))
        # What came before the connection dropped is handled first: never
        # after what the printer says now
        try:
            await asyncio.wait_for(self._queue.join(), CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            pass
        self.last_error = ""
        if who is not None:
            who.cert_good(cert[0])
        self.connected.set()
        # (another printer may be stored with this address too)
        CLIENTS[self.host] = self
        self._subscribed = False
        if self.on_connect:
            await self.on_connect()

    async def _watch(self) -> None:
        last_all = time.monotonic()
        while not self._closing:
            try:
                await asyncio.wait_for(self._dropped.wait(), 5.)
                raise RpcError(T("bambu.connect.dropped",
                                 "the connection dropped"))
            except asyncio.TimeoutError:
                pass
            now = time.monotonic()
            # (a printer that stays quiet: once each QUIET_PUSHALL)
            if now - last_all >= PUSHALL_EVERY or \
                    now - max(self._heard, last_all) >= QUIET_PUSHALL:
                last_all = now
                self._pushall()

    def _stop_mqtt(self) -> None:
        c, self._mqtt = self._mqtt, None
        if c is not None:
            # In a thread of its own: loop_stop waits for the client's
            # thread to end (up to a second, more mid-connect), and on
            # the event loop that held up every other printer each time
            # one dropped or was tried again
            def stop() -> None:
                try:
                    c.loop_stop()
                    c.disconnect()
                except Exception:
                    pass
            threading.Thread(target=stop, daemon=True,
                             name="pushraker-bambu-stop").start()

    async def _lost(self) -> None:
        was = self.connected.is_set()
        self.connected.clear()
        self._rejoin = True
        if was:
            job = self.jobs[-1] if self.jobs else None
            pct, layer, left = (0. if job is None or k in job.stale else
                                _num(self.raw.get(k)) for k in (
                                    "mc_percent", "layer_num",
                                    "mc_remaining_time"))
            self._before = {
                "at": self._heard_at,
                "pct": pct, "layer": layer, "left": left * 60.}
        if was and self.on_disconnect:
            try:
                await self.on_disconnect()
            except Exception:
                log.exception("[pushraker] on_disconnect")

    def _request(self, payload: Dict[str, Any]) -> None:
        if self._mqtt is not None:
            self._mqtt.publish(f"device/{self.serial}/request",
                               json.dumps(payload))

    def _pushall(self) -> None:
        self._request({"pushing": {"sequence_id": str(int(time.time())),
                                   "command": "pushall"}})

    def _report(self, body: Dict[str, Any]) -> None:
        """One message from the printer (in the event loop)."""
        self._heard = time.monotonic()
        self._heard_at = self._now()
        info = body.get("info")
        if isinstance(info, dict) and info.get("command") == "get_version" \
                and info.get("module"):
            self.version = {str(m.get("name")): m.get("sw_ver")
                            for m in info.get("module") or []
                            if isinstance(m, dict)}
            # The model as the printer names it (its serial's prefix may
            # be one this doesn't know)
            found = bp.model_from_modules(info.get("module"))
            if found:
                self.family, self.model_name = found
        led = body.get("system")
        if isinstance(led, dict) and led.get("command") == "ledctrl":
            self._light_answer(led)
        p = body.get("print")
        if not isinstance(p, dict):
            return
        if not _is_status(p):
            self._start_said(p)
            return
        self._light_report(p.get("lights_report"))
        was = {k: self.raw.get(k) for k in PROGRESS}
        full = _full_status(p)
        ams = p.get("ams")
        if isinstance(ams, dict) and isinstance(ams.get("ams"), list):
            old = self.raw.get("ams")
            p = dict(p, ams=dict(ams, ams=_merge_ams(
                old.get("ams") if isinstance(old, dict) else None,
                ams, full)))
        # (there already when it connected: of no known time)
        now = self._heard if self.connected.is_set() else float("-inf")
        if "print_error" in p and \
                _num(p["print_error"]) != _num(self.raw.get("print_error")):
            self._error_at = now
        # (a new value is newer than the starting command's)
        for k in [k for k in self._start
                  if k in p and p[k] != self.raw.get(k)]:
            del self._start[k]
        _merge(self.raw, p)
        self._merges += 1
        if self._merges % RAW_LOOK == 0 and \
                len(json.dumps(self.raw)) > RAW_MAX:
            # (new names in every message: no printer)
            log.warning("[pushraker] %s says more than a printer has to say: "
                        "started over", self.host)
            self.raw = dict(p)
        self._nozzle = bp.active_nozzle(self.raw) or self._nozzle
        if ams_spools.names_slot(p):
            self._snow_old = False
        elif isinstance(ams, dict) and "tray_now" in ams:
            self._snow_old = True
        if isinstance(p.get("hms"), list):
            self._hms_at = {k: self._hms_at.get(k, now)
                            for k in map(self._hms_key, p["hms"]) if k}
        if full:
            self._full.set()
        slots = ams_spools.job_slots(p)
        if slots is not None:
            self._slots, self._slots_at = slots, time.monotonic()
        self._track_job(p, was, full)
        self._track_slots(p)
        self._track_stages(p)
        if self.connected.is_set():
            self._faults(p)
            if self._subscribed:
                self._push_changes()
            self._end_marker()

    def _start_said(self, p: Dict[str, Any]) -> None:
        """The printer's answer to the command that starts a print: what it
        says of that print, by name, for the job it starts. Nothing of a
        refused one."""
        if p.get("command") != "project_file" or \
                str(p.get("result") or "success").lower() != "success":
            return
        now = time.monotonic()
        slots = ams_spools.job_slots(p)
        if slots is not None:
            self._slots, self._slots_at = slots, now
        options = bp.print_options(p)
        if options is not None:
            self._options, self._options_at = options, now
        self._start = {k: p[k] for k in (
            "project_id", "task_id", "subtask_id", "subtask_name") if k in p}
        self._start["plate_idx"] = int(_num(p.get("plate_idx"))) or \
            bp.plate_in(str(p.get("param") or ""))
        self._start_at = now

    def _track_slots(self, p: Dict[str, Any]) -> None:
        """Which AMS slots the job prints from. The command that started
        it says so, once, just before it begins; newer firmware repeats
        it in its status, where it can still be the last job's until this
        one prints."""
        job = self.jobs[-1] if self.jobs else None
        if job is None or job.status != "in_progress":
            return
        state = str(self.raw.get("gcode_state") or "")
        if self._slots is not None and (
                state in BEFORE or job.slots is None):
            # (a command no print followed isn't this one's)
            if time.monotonic() - self._slots_at <= SLOTS_FOR:
                job.slots = self._slots
            self._slots = None
        if job.slots is None and state not in BEFORE:
            job.slots = ams_spools.status_slots(p)

    def _track_stages(self, p: Dict[str, Any]) -> None:
        """What the job's preparation goes through: what the command that
        started it asks for (said once, just before it begins), and the
        stages the printer announces as it begins."""
        job = self.jobs[-1] if self.jobs else None
        if job is None or job.status != "in_progress":
            return
        before = str(self.raw.get("gcode_state") or "") in BEFORE
        if self._options is not None and (before or job.stages is None):
            if time.monotonic() - self._options_at <= SLOTS_FOR:
                job.options = self._options
            self._options = None
        # (while it is still being sent, they can be the last job's)
        if not before and isinstance(p.get("stg"), list) and p["stg"]:
            job.stages = list(p["stg"])

    @staticmethod
    def _hms_key(h: Any) -> Optional[tuple]:
        return (int(_num(h.get("attr"))), int(_num(h.get("code")))) \
            if isinstance(h, dict) else None

    def _end_marker(self) -> None:
        """The slicer's end G-code reached pushraker's line (M1002
        gcode_claim_action : 199, stage 199) while printing: the print is
        done, before the printer parks. Reported like Klipper's print-end
        hook, so the picture is taken now. Once per stage change."""
        r = self.raw
        try:
            stage = int(r.get("stg_cur"))
        except (TypeError, ValueError):
            stage = -1
        was, self._stage = self._stage, stage
        if stage != bp.END_STAGE or was == bp.END_STAGE or \
                str(r.get("gcode_state") or "") != "RUNNING":
            return
        fn = self.remote.get("pushraker")
        if fn is not None:
            # (now, not in the queue: the picture is of this moment)
            asyncio.ensure_future(self._marker(fn))

    @staticmethod
    async def _marker(fn: Handler) -> None:
        try:
            await fn(event="complete")
        except Exception:
            log.exception("[pushraker] end-of-print marker")

    # ---- jobs ------------------------------------------------------------

    def _job_name(self, p: Dict[str, Any]) -> str:
        """The job's file on the SD card. An X1 gives the plate's G-code
        in its own memory (/data/Metadata/plate_1.gcode), out of reach:
        its project's name then (ha-bambulab)."""
        r = self.raw
        name = str(r.get("gcode_file") or "").strip().lstrip("/")
        if name and not bp.plate_in(name):
            return name
        project = re.sub(r"[\\/]", "_",
                         str(r.get("subtask_name") or "").strip())
        if not project or not (name or p.get("subtask_name")):
            # (without a file, a project named earlier is the last job's)
            return name
        return project if project.lower().endswith((".3mf", ".gcode")) \
            else project + ".gcode.3mf"

    def _job_files(self) -> List[str]:
        """What a job named by its project can be called on the SD card:
        from Bambu's cloud <project>.3mf, else <project>.gcode.3mf."""
        r = self.raw
        if not bp.plate_in(str(r.get("gcode_file") or "")):
            return []
        project = bp.on_disk(str(r.get("subtask_name") or "").strip())
        if not project or project.lower().endswith((".3mf", ".gcode")):
            return [project] if project else []
        names = [project + ".gcode.3mf", project + ".3mf"]
        return names[::-1] if str(r.get("print_type") or "") == "cloud" \
            else names

    def _job_ids(self, p: Dict[str, Any]) -> Dict[str, str]:
        """What tells one job from another (an id of 0: none, as for a
        file sent over the local network)."""
        ids = {k: str(self.raw.get(k) or "").strip() for k in (
            "task_id", "subtask_id", "gcode_start_time")}
        ids["name"] = re.sub(r"(?i)(\.gcode)?\.3mf$", "", self._job_name(p))
        return {k: v for k, v in ids.items() if v.strip("0")}

    def _new_job(self, now: float, p: Dict[str, Any],
                 was: Dict[str, Any]) -> Job:
        r = self.raw
        state = str(r.get("gcode_state") or "")
        # What the command that started it said, where the status doesn't
        # (an A1 sends its ids only with its next full status)
        start, self._start = self._start, {}
        if time.monotonic() - self._start_at > SLOTS_FOR:
            start = {}
        plate = start.pop("plate_idx", 0)
        r.update((k, v) for k, v in start.items() if k not in p)
        # (the one before is over, and how it ended nobody saw: said to be
        # nothing, rather than an error)
        if self.jobs and self.jobs[-1].status == "in_progress":
            self._end_unseen(self.jobs[-1], now, "")
        name = self._job_name(p)
        self._job_n += 1
        job = Job(self._job_n, name, now)
        # The printer goes on reporting the last print's progress until
        # this one prints (an A1 mini: 6 seconds; Bambuddy #3317, an H2S:
        # once more after that)
        for k in PROGRESS:
            v, last = _num(r.get(k)), _num(was.get(k))
            if state in BEFORE:
                last = v or last
            elif v not in (0., last):
                last = 0.
            if last > 1 or (last and v):
                job.stale[k] = last
        self.jobs = self.jobs[-49:] + [job]
        # Its file: there already, unless it's one the printer downloads
        # first (from Bambu's cloud; gcode_file_prepare_percent). A
        # percentage from before this job says nothing
        pct = p.get("gcode_file_prepare_percent")
        job.plate = int(_num(p.get("plate_idx"))) or plate
        if state not in BEFORE:
            job.release()
        elif _num(pct) >= 99 or (
                pct is None and str(r.get("print_type") or "") != "cloud"):
            job.file_there.set()
        self._read_file(job)
        return job

    def _read_file(self, job: Job) -> None:
        """A new job's file, read again: the same name may be another
        slice, with another thumbnail and time."""
        # (and a read of the job before it still going: that's the file
        # as it was)
        for name in list(self._file_tasks):
            self._file_tasks.pop(name).cancel()
        job.tried.clear()
        job.names = self._job_files()
        if job.filename:
            self._drop_file(job.filename)
            self._prefetch(job.filename)

    @staticmethod
    def _end_job(job: Job, now: float, status: str) -> None:
        if job.printing_since:
            job.printed += now - job.printing_since
            job.printing_since = None
        job.end, job.status = now, status
        job.release()

    def _end_unseen(self, job: Job, now: float, status: str) -> None:
        """A job that was over when the printer could be reached again:
        when it ended isn't known. Its print time (for counting only) goes
        on for no more than was left."""
        at = self._before["at"]
        if now - at > SEEN:
            job.whole = job.end_seen = False
            now = max(job.printing_since or 0.,
                      min(now, at + self._before["left"]))
        self._end_job(job, now, status)

    def _went_back(self, state: str) -> bool:
        """Connected again: it isn't as far as before the connection was
        lost, so this is another print, of the same file. (Its layer alone
        doesn't say: printed object by object it goes back.)"""
        r, was = self.raw, self._before
        pct, layer = (0. if state in BEFORE else _num(r.get(k))
                      for k in ("mc_percent", "layer_num"))
        return pct < was["pct"] and (
            layer < was["layer"] or was["pct"] - pct >= 5)

    def _now(self) -> float:
        """The time. When the clock was set since the last look, what the
        running print is timed by is moved along with it."""
        now = time.time()
        off = now - _steady()
        by = off - self._clock
        if abs(by) >= CLOCK_SET:
            self._clock = off
            job = self.jobs[-1] if self.jobs else None
            if job is not None and job.status == "in_progress":
                job.moved += by
                if job.printing_since:
                    job.printing_since += by
            self._heard_at += by
            self._before["at"] += by
        return now

    def _track_job(self, p: Dict[str, Any], was: Dict[str, Any],
                   full: bool) -> None:
        r, now = self.raw, self._now()
        state = str(r.get("gcode_state") or "")
        job = self.jobs[-1] if self.jobs else None
        running = job is not None and job.status == "in_progress"
        active = state in ("PREPARE", "SLICING", "RUNNING", "PAUSE")
        if self._rejoin and not full:
            return      # (nothing is told from a part of the status)
        rejoined, self._rejoin = self._rejoin, False
        # (long enough to have missed something)
        missed = rejoined and now - self._before["at"] > SEEN
        if running and rejoined:
            ids = self._job_ids(p)
            if not active and not r.get("gcode_file"):
                ids.pop("name", None)   # (over: only its project's name)
            if any(job.ids.get(k, v) != v for k, v in ids.items()) or \
                    active and self._went_back(state):
                # Another print was started while disconnected (as far in
                # as it says, or over too)
                log.info("[pushraker] %s: another print started while "
                         "disconnected", self.host)
                self._state = state
                job = self._new_job(now, p, {})
                job.whole = state in BEFORE or not missed
                job.ids = ids
                if state == "RUNNING":
                    job.printing_since = now
                elif not active:
                    self._over(job, now, state, True)
                return
        if running and active:
            job.ids = {**job.ids, **self._job_ids(p)}
            name = self._job_name(p)
            if name and name != job.filename and (
                    not job.filename or state in BEFORE):
                # Its name came after its state
                job.filename = name
                self._read_file(job)
            self._job_progress(job, p, state)
        if job is None and full and not self._state and \
                state in ("FINISH", "FAILED") and \
                str(r.get("print_type") or "") != "system":
            # Over already at the first look since Pushraker started: a job
            # all the same, over, so that the component can tell the end of
            # the print it followed before (it says nothing of any other)
            self._found_over(p, now, state)
        if state == self._state:
            return
        old, self._state = self._state, state
        self._paused_at = time.monotonic() if state in ("PAUSE", "FAILED") \
            else None
        # A calibration from the printer's menu (print_type "system", e.g.
        # auto_cali_for_user_param.gcode) runs like a print but isn't a
        # print job: machine_state_manager reports it instead
        if active and str(r.get("print_type") or "") == "system" and \
                not running:
            return
        if active and not running:
            # (joined mid-job: a job all the same, from now)
            job = self._new_job(now, p, was if old else {})
            job.whole = state in BEFORE or bool(old) and not missed
            job.ids = self._job_ids(p)
        elif running and active and missed:
            job.whole = False   # (paused or resumed, nobody knows when)
        if job is None:
            return
        if job.status == "in_progress" and state in ("FINISH", "FAILED",
                                                     "IDLE") and old:
            self._over(job, now, state, rejoined)
            return
        if job.printing_since and state != "RUNNING":
            job.printed += now - job.printing_since
            job.printing_since = None
        if state == "RUNNING" and not job.printing_since:
            job.printing_since = now

    def _found_over(self, p: Dict[str, Any], now: float, state: str) -> None:
        """The print the printer shows was over before this connector
        looked: when it began and ended isn't known. Its file isn't read
        for it (most often there is nothing to tell)."""
        self._job_n += 1
        job = Job(self._job_n, self._job_name(p), now)
        job.names, job.ids = self._job_files(), self._job_ids(p)
        job.plate = int(_num(p.get("plate_idx")))
        self.jobs = [job]
        self._over(job, now, state, False)
        job.whole = job.end_seen = False
        job.tried.set()

    def _over(self, job: Job, now: float, state: str, unseen: bool) -> None:
        """The job ended, as the printer's state has it; `unseen`: while
        it couldn't be reached."""
        err = int(_num(self.raw.get("print_error")))
        status = "completed" if state == "FINISH" else (
            # (idle after a time nobody saw it, switched off maybe)
            "" if state == "IDLE" and unseen else
            "cancelled" if state == "IDLE" or not err or
            err in bp.NO_FAULT else "error")
        if unseen:
            self._end_unseen(job, now, status)
        else:
            self._end_job(job, now, status)
        if status == "error":
            job.error = err

    def _job_progress(self, job: Job, p: Dict[str, Any], state: str) -> None:
        """One message of the job running: whether its progress is this
        job's by now, and whether its file is on the SD card."""
        for k, last in list(job.stale.items()):
            # (another value than the last print's; a 0 in between isn't
            # the end of it, except where the last print's was a 1: this
            # one's own first layer)
            if k in p and _num(p[k]) != last and (_num(p[k]) or last <= 1):
                del job.stale[k]
        if state == "PAUSE":
            job.pause_error = int(_num(self.raw.get("print_error"))) or \
                job.pause_error
        elif state == "RUNNING":
            job.pause_error = 0
        job.plate = int(_num(p.get("plate_idx"))) or job.plate
        if state not in BEFORE:
            job.release()
        elif "gcode_file_prepare_percent" in p and not job.printing.is_set():
            # (99: a P1 doesn't always say 100)
            if _num(p["gcode_file_prepare_percent"]) >= 99:
                job.file_there.set()

    # ---- faults ----------------------------------------------------------

    def _faults(self, p: Dict[str, Any]) -> None:
        cb = self.notify.get("notify_exception_notification")
        if "hms" in p and isinstance(p["hms"], list):
            now = set()
            for h in p["hms"]:
                if not isinstance(h, dict):
                    continue
                key = attr, code = self._hms_key(h)
                now.add(key)
                if key in self._hms_seen or cb is None:
                    continue
                sev = (code >> 16) & 0xFFFF
                text = bp.hms_text(attr, code, self.family) or \
                    _no_description()
                self._call(cb, {
                    "id": attr, "index": 0, "code": code,
                    "level": 2 if sev in (1, 2) else 1,
                    "display": bp.hms_code(attr, code), "message": text,
                    "severity": bp.SEVERITY.get(sev, "")})
            self._hms_seen = now
        if "print_error" in p:
            err = int(_num(p.get("print_error")))
            if err and err != self._error_seen and cb is not None and \
                    err not in bp.NO_FAULT:
                paused = self.raw.get("gcode_state") in ("PAUSE", "FAILED")
                self._call(cb, self._error_fault(err, 2 if paused else 1))
            self._error_seen = err

    def _error_fault(self, err: int, level: int) -> Dict[str, Any]:
        return {"id": err >> 16, "index": 1, "code": err & 0xFFFF,
                "level": level, "display": bp.error_code(err),
                "message": bp.error_text(err, self.family) or
                _no_description()}

    def _call(self, fn: Handler, *args: Any) -> None:
        """In order, one at a time (as MoonrakerClient): a new print waits
        a few seconds for its file's details, and a cancel meanwhile must
        not overtake its start."""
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

    # ---- Klipper-style status --------------------------------------------

    def _ept(self) -> float:
        return time.monotonic() - self._t0

    def _status(self) -> Dict[str, Dict[str, Any]]:
        r = self.raw
        now = self._now()
        gs = str(r.get("gcode_state") or "IDLE")
        job = self.jobs[-1] if self.jobs else None
        err = int(_num(r.get("print_error")))
        state = {"RUNNING": "printing", "PREPARE": "printing",
                 "SLICING": "printing", "PAUSE": "paused",
                 "FINISH": "complete"}.get(gs, "standby")
        if gs == "FAILED":
            # (as it was when the job ended: the error is cleared on the
            # printer's screen later, and that's no cancel)
            if job is not None and job.status in ("cancelled", "error"):
                state, err = job.status, job.error
            else:
                state = "cancelled" if not err or err in bp.NO_FAULT \
                    else "error"
        if job is None and state in ("complete", "cancelled", "error"):
            state = "standby"       # nothing this connection saw ended
        system = str(r.get("print_type") or "") == "system"
        if system and (job is None or job.status != "in_progress"):
            state = "standby"       # a calibration, not a print job
        filename = job.filename if job else ""
        meta = (self.files.get(filename) or {}).get("meta") or {}
        # The last print's progress isn't this one's
        old = set(PROGRESS) if gs in BEFORE else set(
            job.stale) if job and gs != "FINISH" else set()
        pct = 0. if "mc_percent" in old else _num(r.get("mc_percent")) / 100.
        stg = int(_num(r.get("stg_cur"), -1))
        layer = 0 if "layer_num" in old else int(_num(r.get("layer_num")))
        total = 0 if gs in BEFORE else int(_num(r.get("total_layer_num")))
        msg, fault = "", None
        if err and err not in bp.NO_FAULT and state in ("paused", "error"):
            msg = bp.error_text(err, self.family) or bp.error_code(err)
            # The fault behind the pause or the end, as the component
            # knows it: told with it, not a second time by itself. Not one
            # that was there long before the pause. A print that fails
            # while paused for that same fault has ended all the same:
            # without it, so that's told too
            if (self._paused_at or 0.) - self._error_at <= HMS_NEAR \
                    if state == "paused" else \
                    job is None or err != job.pause_error:
                fault = self._error_fault(err, 2)
        printing = state in ("printing", "paused")
        # The AMS slot in use
        nozzle = int(self._nozzle[len("extruder"):] or 0) \
            if self._nozzle else None
        slot = ams_spools.slot_now(r, nozzle, self._snow_old)
        ft = _num(meta.get("filament_total"))
        out: Dict[str, Dict[str, Any]] = {
            "webhooks": {"state": "ready", "state_message": "Printer is ready"},
            "print_stats": {
                "state": state, "filename": filename,
                "print_duration": round(job.print_duration(now), 1)
                if job else 0.,
                "total_duration": round(job.total(now), 1)
                if job else 0.,
                "filament_used": round(ft * pct, 1) if ft else 0.,
                "message": msg, "exception": fault,
                "info": {"total_layer": total or None,
                         "current_layer": layer if total else None}},
            "virtual_sdcard": {"progress": pct, "is_active": state == "printing",
                               "file_path": filename, "file_position": 0},
            "display_status": {"progress": pct, "message": None},
            "idle_timeout": {"state": "Printing" if printing else "Ready"},
            "extruder": {"temperature": _num(r.get("nozzle_temper")),
                         "target": _num(r.get("nozzle_target_temper")),
                         "power": 0., "can_extrude": True},
            "heater_bed": {"temperature": _num(r.get("bed_temper")),
                           "target": _num(r.get("bed_target_temper")),
                           "power": 0.},
            "fan": {"speed": round(_num(r.get("cooling_fan_speed")) / 15., 2)},
            "toolhead": {"estimated_print_time": round(self._ept(), 1),
                         "homed_axes": "xyz"},
            "filament_switch_sensor filament": {
                "filament_detected": int(_num(r.get("hw_switch_state"))) == 1,
                "enabled": True},
            "bambu": dict(json.loads(json.dumps(r, default=str)),
                          stage=bp.STAGES.get(stg, "") if stg not in (-1, 255)
                          else "", model=self.model_name,
                          serial=self.serial, firmware=self.version,
                          pause_hms=self._pause_hms(),
                          print_ids=dict(job.ids) if job else {},
                          print_time_known=job is None or job.whole,
                          slot_now=list(slot) if slot else None,
                          job_slots=job.slots if job is not None and
                          job.status == "in_progress" else None,
                          preprint=bp.preprint(job.stages, job.options)
                          if job is not None and
                          job.status == "in_progress" else []),
        }
        if "mc_remaining_time" in old:
            out["bambu"]["mc_remaining_time"] = None
        out["bambu_model " + (self.family or "unknown")] = {
            "name": self.model_name}
        # Calibrations from the printer's menu, as Snapmaker's machine
        # state: main_state the calibration running (bp.CAL_STAGES; 9
        # until the first one is known), 0 idle, 7 failed
        cal = bp.CAL_STAGES.get(stg)
        if system and gs in ("PREPARE", "SLICING", "RUNNING", "PAUSE"):
            if cal is not None:
                self._cal_state = cal
            main = self._cal_state
        elif system and gs == "FAILED":
            main, self._cal_state = 7, 9
        else:
            main, self._cal_state = 0, 9
        out["machine_state_manager"] = {"main_state": main,
                                        "action_code": 1}
        # Two nozzles (H2D, X2D): each as its own extruder, from the
        # printer's device report; the one printing is the toolhead's
        for name, temp, target in bp.nozzles(r):
            out[name] = {"temperature": temp, "target": target,
                         "power": 0., "can_extrude": True}
        if self._nozzle:
            out["toolhead"]["extruder"] = self._nozzle
        # A camera that's RTSP only (X1/H2/P2): what offers the FFmpeg
        # plugin; liveview "on" or "off" as the printer reports it
        rtsp = bp.rtsp_state(r)
        if rtsp:
            out["rtsp_camera"] = {"liveview": rtsp}
        # The chamber temperature the printer reports (whether the model
        # has a real chamber sensor is its harness's to say)
        chamber = bp.chamber_temp(r)
        if chamber is not None:
            out[bp.CHAMBER_OBJECT] = {"temperature": chamber}
        # Its lights, for pictures
        for name in bp.LIGHTS_OBJECTS:
            nodes = name.split()[1:]
            if all(n in self._light_told for n in nodes):
                out[name] = {"color_data": self._light_colors(nodes)}
        # How damp it is in each AMS that measures it
        damp = ams_spools.humidity(r, self.family.startswith("a"))
        if damp:
            out["ams_humidity"] = {"units": damp}
        # ...and how long each one that dries filament still will
        out.update(ams_spools.dryers(r))
        # The spool on the printer's own holder, with or without an AMS
        # (one for each nozzle: that of the nozzle in use)
        vt = r.get("vt_tray") or ams_spools.holder(r, nozzle)
        if isinstance(vt, dict) and vt:
            out["external_spool"] = _external_spool(
                vt, slot is not None and slot[0] in ams_spools.HOLDERS)
        return out

    def _pause_hms(self) -> List[Dict[str, int]]:
        """The HMS messages that came with the pause (or the failure), not
        those there before it."""
        at = self._paused_at
        return [] if at is None else [
            {"attr": k[0], "code": k[1]} for k, came in self._hms_at.items()
            if abs(came - at) <= HMS_NEAR]

    def _push_changes(self) -> None:
        cb = self.notify.get("notify_status_update")
        if cb is None:
            return
        st = json.loads(json.dumps(self._status(), default=str))
        diff: Dict[str, Dict[str, Any]] = {}
        for obj, fields in st.items():
            if obj == "toolhead":
                # Its clock ticks (queried when needed); which nozzle is
                # printing is pushed
                fields = {k: v for k, v in fields.items()
                          if k == "extruder"}
            old = self._sent.get(obj) or {}
            ch = {k: v for k, v in fields.items() if old.get(k) != v}
            # The durations tick every second: sent with other changes
            if set(ch) <= {"print_duration", "total_duration"}:
                continue
            diff[obj] = ch
        if not diff:
            return
        for obj, ch in diff.items():
            self._sent.setdefault(obj, {}).update(ch)
        if "print_stats" in diff:
            for k in ("print_duration", "total_duration"):
                diff["print_stats"][k] = st["print_stats"][k]
        self._call(cb, diff, self._ept())

    # ---- the job's file --------------------------------------------------

    def _prefetch(self, name: str) -> None:
        if name not in self._file_tasks and name not in self.files:
            self._file_tasks[name] = asyncio.ensure_future(self._fetch(name))

    def _drop_file(self, name: str) -> None:
        """A job's file forgotten, its copy on disk too."""
        path = str((self.files.pop(name, None) or {}).get("file") or "")
        JOB_FILES.discard(path)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass        # (being read, on Windows: cleared later)

    def _job_of(self, name: str) -> Optional[Job]:
        """The job running, when that's its file."""
        job = self.jobs[-1] if self.jobs else None
        return job if job is not None and job.filename == name and \
            job.status == "in_progress" else None

    async def _file(self, name: str, soon: bool = False
                    ) -> Optional[Dict[str, Any]]:
        """A job's file, waited for until there's nothing more to try.
        soon: only until it was looked for once."""
        if name in self.files:
            if os.path.isfile(self.files[name]["file"]):
                return self.files[name]
            self._drop_file(name)       # (its copy was deleted: again)
        self._prefetch(name)
        while True:
            task = self._file_tasks.get(name)
            if task is None:
                return self.files.get(name)
            job = self._job_of(name)
            waits: List[Any] = [task]
            if soon and job is not None:
                waits.append(asyncio.ensure_future(job.tried.wait()))
            try:
                await asyncio.wait(waits,
                                   return_when=asyncio.FIRST_COMPLETED)
            finally:
                for w in waits[1:]:
                    w.cancel()
            if not task.done():
                return None
            if not task.cancelled():
                return None if task.exception() else task.result()
            # That read was of the job before (the same file started
            # again): the new job's
            if self._file_tasks.get(name) is task:
                return None

    async def _copy(self, name: str, dest: str) -> Optional[str]:
        """The job's file from the SD card to `dest`: where it was, None
        when it isn't there. Looked for once it can be there; when it
        isn't, again once the print runs, and once more a little later."""
        job = self._job_of(name)
        loop = asyncio.get_event_loop()
        failed: Optional[Exception] = None
        last = False
        while True:
            if job is not None:
                await job.file_there.wait()
                last = last or job.end is not None
                running = job.printing.is_set()
            for n in (job.names if job is not None else None) or [name]:
                try:
                    where = await loop.run_in_executor(
                        None, bp.download, self.host, self.code, n, dest,
                        FILE_MAX)
                    if where is not None:
                        return where
                except Exception as e:
                    failed = e
            if job is None or last or self._closing:
                if failed is not None:
                    raise failed
                return None
            job.tried.set()
            if running:
                await asyncio.sleep(FILE_AGAIN)
                last = True
            else:
                await job.printing.wait()

    async def _plate(self, name: str, dest: str) -> Optional[int]:
        """The plate being printed, in a file with several: as the printer
        named it, else (a P1S on 01.10 gives the file's name only) the one
        with as many layers as the print, once it runs. None: unknown."""
        loop = asyncio.get_event_loop()
        layers = await loop.run_in_executor(None, bp.plates, dest)
        job = self._job_of(name)
        if len(layers) < 2 or job is None:
            return 0
        said = bp.plate_in(str(self.raw.get("gcode_file") or "")) or job.plate
        if said in layers:
            return said
        if not job.printing.is_set():
            job.tried.set()
            await job.printing.wait()
        await asyncio.sleep(2)      # (this print's own count by then)
        said = job.plate or int(_num(self.raw.get("plate_idx")))
        if said in layers:
            return said
        total = int(_num(self.raw.get("total_layer_num")))
        same = [n for n, count in layers.items() if count == total]
        return same[0] if len(same) == 1 else None

    async def _fetch(self, name: str) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        folder = self.cache or os.path.join(
            os.path.expanduser("~"), ".cache", "pushraker-bambu",
            self.serial or "printer")
        os.makedirs(folder, exist_ok=True)
        # (a file of its own: a read of the job before, cancelled, may
        # still be writing in its thread, or this printer's connection
        # before this one closing)
        dest = os.path.join(folder, f"job-{os.getpid()}-{next(JOB_N)}.3mf")
        mine = asyncio.current_task()
        # (what a read cut short left behind, once it's surely done)
        for left in os.listdir(folder):
            path = os.path.join(folder, left)
            try:
                if re.fullmatch(r"job(-\d+)*\.3mf(\.part)?", left) and \
                        path not in JOB_FILES and \
                        time.time() - os.path.getmtime(path) > 600:
                    os.remove(path)
            except OSError:
                pass
        try:
            where = await self._copy(name, dest)
            if where is None:
                log.info("[pushraker] %s: %s isn't on the SD card", self.host,
                         name)
                return None
            plate = await self._plate(name, dest)
            # (which plate isn't known: no picture or estimate, rather
            # than another plate's)
            got = await loop.run_in_executor(
                None, bp.read_3mf, dest, plate) if plate is not None else {
                    "gcode": None, "thumbnail": None, "meta": {},
                    "objects": [], "plate": 0}
            got["path"] = where
            got["size"] = os.path.getsize(dest)
            got["modified"] = time.time()
            got["file"] = dest
            if self._file_tasks.get(name) is not mine or self._closing:
                return got          # (the job was started again since)
            # Only the current job's; its 3MF stays on disk until the next
            # job (its G-code is read out of it when asked for)
            for other in list(self.files):
                self._drop_file(other)
            JOB_FILES.add(dest)
            self.files = {name: got}
            if self._subscribed:
                self._push_changes()
            return got
        except Exception as e:
            log.info("[pushraker] %s: the job's file %s: %s", self.host,
                     name, e)
            return None
        finally:
            # (only its own entry: a newer read of the same name stays)
            if self._file_tasks.get(name) is mine:
                self._file_tasks.pop(name, None)
            for leftover in (dest, dest + ".part"):
                if leftover in JOB_FILES:
                    continue            # kept
                try:
                    os.remove(leftover)
                except OSError:
                    pass

    async def _metadata(self, filename: str) -> Dict[str, Any]:
        f = await self._file(filename, soon=True)
        if not f:
            raise RpcError(f"{filename}: no metadata", 404)
        meta = dict(f.get("meta") or {})
        meta.update(filename=filename, size=f.get("size"),
                    modified=f.get("modified"))
        png = f.get("thumbnail")
        if png:
            w, h = bp.png_size(png)
            meta["thumbnails"] = [{
                "width": w, "height": h, "size": len(png),
                "relative_path": f".thumbs/{os.path.basename(filename)}.png"}]
        return meta


# The interface the standalone host builds printers with
MoonrakerClient = BambuClient
__all__ = ["BambuClient", "MoonrakerClient", "RpcError", "CLIENTS"]
