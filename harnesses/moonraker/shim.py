# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Moonraker's server API, for the component, over a printer's Moonraker
API (client.py): what pushraker's component calls on Moonraker, done from
another machine.

What it stands in for, and how:
  klippy_apis     printer.objects.list/query/subscribe, printer.gcode.script,
                  printer.info
  events          notify_klippy_ready/shutdown/disconnected,
                  notify_status_update, notify_gcode_response
  remote methods  connection.register_remote_method (the macros' calls)
  webcam          server.webcams.list (addresses made absolute: the
                  printer's, not this machine's)
  spoolman        server.config's [spoolman] server
  history         server.history.list / get_job
  job_queue       server.job_queue.status
  file_manager    G-code files and their thumbnails copied here when a
                  print job starts (metadata first, then the file), so
                  the component reads them as on the printer
  http_client     Tornado (tornado_http.py)
  the printer's uptime and boot: machine.proc_stats, machine.system_info

What doesn't work from another machine (it reads the printer's own disk):
the Snapmaker U1's power-loss record and fault texts, the Creality Hi's
own camera capture, the Mainsail sidebar link, Zmod's recovery record.

On the printer (host= Moonraker's own server): the same, over the
printer's API on 127.0.0.1, with Moonraker only hosting the component
(its pages and endpoints, its start). G-code files are read where they
are: nothing is copied or deleted.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set

# Talking to Moonraker: on Tornado, everywhere (Moonraker's own library, so
# on every printer; standalone installs it). One client, one code path.
from . import tornado_http as web_client

from pushraker import compat, debuglog, discover
from .client import MoonrakerClient, NotConnected, RpcError

# The macros' remote method (pushraker.cfg here, _PUSHRAKER_SEND)
REMOTE_METHOD = "pushraker"

log = logging.getLogger(__name__)

# A print job's G-code copied here: at most this big, and this many kept
GCODE_MAX = 300 * 1024 * 1024
GCODE_KEEP = 3
# ...and a download that was stopped half-way (its .part file), once it
# hasn't grown for this long
PART_KEEP = 3600.
# ...and this many of the thumbnails (a file has two to five), and of the
# files' details
THUMBS_KEEP = 40
META_KEEP = 50
# How long a status update with a new print job waits for its metadata
META_WAIT = 5.
# Seconds between looks at Klipper's clock
EPT_EVERY = 60.


class ServerError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class KlippyState(Enum):
    DISCONNECTED = 1
    STARTUP = 2
    READY = 3
    ERROR = 4
    SHUTDOWN = 5


class Loop:
    def create_task(self, coro: Any) -> asyncio.Task:
        return asyncio.ensure_future(coro)

    async def run_in_thread(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_event_loop().run_in_executor(None, fn,
                                                              *args)


class Config:
    """[pushraker]'s options, from the host's settings for this printer."""

    def __init__(self, server: "Shim", values: Dict[str, Any]) -> None:
        self.server = server
        self.values = values

    def get_server(self) -> "Shim":
        return self.server

    def get_name(self) -> str:
        return "pushraker"

    def error(self, msg: str) -> Exception:
        return ServerError(msg)

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    def getint(self, key: str, default: Any = None, **_kw: Any) -> Any:
        v = self.values.get(key, default)
        return int(v) if v is not None else None

    def getfloat(self, key: str, default: Any = None, **_kw: Any) -> Any:
        v = self.values.get(key, default)
        return float(v) if v is not None else None

    def getboolean(self, key: str, default: Any = None, **_kw: Any) -> Any:
        v = self.values.get(key, default)
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "yes", "on")
        return v

    def gettemplate(self, key: str, default: Any = None, **_kw: Any) -> Any:
        raise ServerError("templates aren't supported here")


def _number(x: Any) -> bool:
    """A number that can be reckoned with (not Infinity, NaN, or one with
    more digits than a float has)."""
    try:
        return isinstance(x, (int, float)) and math.isfinite(x)
    except OverflowError:
        return False


PS_TEXTS = ("filename", "state", "message")
PS_NUMBERS = ("print_duration", "total_duration", "filament_used")
PS_LAYERS = ("current_layer", "total_layer")


def tidy(status: Dict[str, Any]) -> Dict[str, Any]:
    """A status without what isn't of its kind in print_stats: one odd
    value there kept the whole update, with the print's start or end in
    it, from being read."""
    ps = status.get("print_stats")
    if ps is None:
        return status
    out = dict(status)
    if not isinstance(ps, dict):
        del out["print_stats"]
        return out
    ps = {k: v for k, v in ps.items() if v is None
          or (k not in PS_TEXTS or isinstance(v, str))
          and (k not in PS_NUMBERS or _number(v))
          and (k != "info" or isinstance(v, dict))}
    if ps.get("info"):
        ps["info"] = {k: v for k, v in ps["info"].items() if v is None
                      or k not in PS_LAYERS or _number(v)}
    out["print_stats"] = ps
    return out


class KlippyAPIs:
    def __init__(self, shim: "Shim") -> None:
        self.shim = shim

    async def get_object_list(self, default: Any = None) -> Any:
        try:
            r = await self.shim.client.call("printer.objects.list")
            return list(r.get("objects") or [])
        except Exception:
            if default is not None:
                return default
            raise

    async def query_objects(self, objects: Dict[str, Any],
                            default: Any = None) -> Any:
        try:
            r = await self.shim.client.call("printer.objects.query",
                                            {"objects": objects})
            return tidy(r.get("status") or {})
        except Exception:
            if default is not None:
                return default
            raise

    async def subscribe_objects(self, objects: Dict[str, Any],
                                callback: Any = None,
                                default: Any = None) -> Any:
        self.shim.status_cb = callback
        self.shim.subscribed = dict(objects)
        # Updates wait until this answer is the component's: one that came
        # just behind it (the print paused, the filament ran out) was told
        # first, and the answer, older, put back over it
        # (one gate for all that are asked at once, open when the last is
        # answered: a second one's answer, the first to come, let the
        # updates through, and the first one's, older, came over them)
        self.shim._asking += 1
        if self.shim._answering is None:
            self.shim._answering = asyncio.get_event_loop().create_future()
        try:
            status = await self.shim.subscribe_now()
            self.shim.seen_status(status)
            ps = status.get("print_stats") or {}
            running = ps.get("state") in ("printing", "paused")
            if ps.get("filename") and (running or ps.get("state") in (
                    "complete", "cancelled", "error")):
                # A print job already running (this host just started, or
                # reconnected), or one that ended meanwhile (its filament,
                # its cost): its file too
                try:
                    await asyncio.wait_for(self.shim.files.fetch_metadata(
                        ps["filename"]), META_WAIT)
                except Exception:
                    pass
                if running:
                    self.shim.files.fetch_file(ps["filename"])
            return status
        except Exception:
            if default is not None:
                return default
            raise
        finally:
            self.shim._asking -= 1
            if not self.shim._asking:
                gate, self.shim._answering = self.shim._answering, None
                if gate is not None and not gate.done():
                    gate.set_result(None)

    async def run_gcode(self, script: str, default: Any = None) -> Any:
        try:
            return await self.shim.client.call(
                "printer.gcode.script", {"script": script}, timeout=600.)
        except Exception:
            if default is not None:
                return default
            raise

    async def get_klippy_info(self, default: Any = None) -> Any:
        try:
            return await self.shim.client.call("printer.info")
        except Exception:
            if default is not None:
                return default
            raise


class Webcam:
    def __init__(self, shim: "Shim", d: Dict[str, Any]) -> None:
        self.shim = shim
        self.name = str(d.get("name") or "")
        self.snapshot_url = str(d.get("snapshot_url") or "")
        self.stream_url = str(d.get("stream_url") or "")
        self.enabled = bool(d.get("enabled", True))
        self.service = str(d.get("service") or "")
        # How Fluidd and Mainsail turn it (pushraker/turn.py)
        self.flip_horizontal = bool(d.get("flip_horizontal"))
        self.flip_vertical = bool(d.get("flip_vertical"))
        self.rotation = d.get("rotation") or 0

    async def get_snapshot_url(self, convert_local: bool = False) -> str:
        return self.shim.absolute(self.snapshot_url)


class Webcams:
    def __init__(self, shim: "Shim") -> None:
        self.shim = shim

    async def get_webcams(self) -> Dict[str, Webcam]:
        r = await self.shim.client.call("server.webcams.list")
        return {str(c.get("name")): Webcam(self.shim, c)
                for c in (r.get("webcams") or []) if c.get("name")}


class Spoolman:
    spoolman_url = ""


class Job:
    def __init__(self, start_time: Optional[float]) -> None:
        self.start_time = start_time


# The printer has no print
IDLE = ("standby", "complete", "cancelled", "error")


class History:
    """What the component reads: the job in progress's start, the last
    jobs' ids, a job by id. Refreshed when the print state changes."""

    def __init__(self, shim: "Shim") -> None:
        self.shim = shim
        self.current_job: Optional[Job] = None
        self.current_job_id: Optional[str] = None
        self.cached_job_ids: List[str] = []
        self.lost_id: Any = None

    async def refresh(self, state: str = "") -> None:
        """state: what the printer does now, by its print_stats ("": not
        known)."""
        try:
            r = await self.shim.client.call("server.history.list",
                                            {"limit": 5, "order": "desc"})
        except Exception:
            # (not the print before's: asked again, _track_ept)
            self.current_job = self.current_job_id = None
            return
        jobs = r.get("jobs") or []
        self.cached_job_ids = [str(j.get("job_id")) for j in reversed(jobs)]
        # (only the newest can be: one lost in a power cut stays "in_progress"
        # for good, below the print that went on with it as a new job)
        cur = jobs[0] if jobs and jobs[0].get("status") == "in_progress" \
            else None
        # (nor is the one that was there while nothing printed, once
        # something prints: Moonraker hasn't listed the new one yet, and is
        # asked again, _track_ept)
        if state in IDLE:
            if cur:
                # (still so? What was heard can be older than the list,
                # with the next print in it)
                try:
                    r = await self.shim.client.call(
                        "printer.objects.query",
                        {"objects": {"print_stats": ["state"]}})
                    state = str(((r.get("status") or {}).get("print_stats")
                                 or {}).get("state") or state)
                except Exception:
                    pass
            if state in IDLE:
                self.lost_id = cur.get("job_id") if cur else None
        elif state and cur and cur.get("job_id") == self.lost_id \
                and self.lost_id is not None:
            cur = None
        self.current_job = Job(cur.get("start_time")) if cur else None
        # (which print this is, after a time the printer couldn't be
        # reached: the component compares it)
        self.current_job_id = str(cur.get("job_id")) \
            if cur and cur.get("job_id") is not None else None

    async def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        try:
            r = await self.shim.client.call("server.history.get_job",
                                            {"uid": job_id})
            return r.get("job")
        except Exception:
            return None


class JobQueue:
    def __init__(self, shim: "Shim") -> None:
        self.shim = shim
        self.queued_jobs: Dict[str, str] = {}
        self.queue_state = "ready"

    async def refresh(self) -> None:
        try:
            r = await self.shim.client.call("server.job_queue.status")
        except Exception:
            self.queued_jobs = {}
            return
        self.queued_jobs = {str(j.get("job_id")): str(j.get("filename"))
                            for j in r.get("queued_jobs") or []}
        # ("starting": the first of them is the print that begins)
        self.queue_state = str(r.get("queue_state") or "ready")


class UpdateManager:
    """Moonraker's update manager over its API (machine.update.*): what
    the Software updates notification checks. present: Moonraker's config
    has [update_manager] (read at each connection)."""

    def __init__(self, shim: "Shim") -> None:
        self.shim = shim
        self.present = False

    async def status(self, refresh: bool) -> Optional[Dict[str, Any]]:
        """version_info, entry name -> its status (what
        /machine/update/status answers); None without [update_manager].
        refresh: Moonraker looks for updates first (as Check for updates
        does); it refuses while printing or updating, and the status is
        read anyway."""
        if not self.present:
            return None
        if refresh:
            try:
                await self.shim.client.call("machine.update.refresh",
                                            timeout=300.)
            except Exception as e:
                log.info("[pushraker] update check: %s", e)
        try:
            r = await self.shim.client.call("machine.update.status")
        except RpcError as e:
            if e.code in (404, -32601):
                self.present = False
                return None
            raise
        info = (r or {}).get("version_info")
        return info if isinstance(info, dict) else None


class Metadata(dict):
    def get(self, key: Any, default: Any = None) -> Any:
        return super().get(key, default)


class FileManager:
    """G-code files: a copy of the print job's file (and its thumbnails)
    under <data>/gcodes, fetched when a job starts. On the printer
    (local=True) the files are already there: only the metadata is read."""

    def __init__(self, shim: "Shim", gcodes: str,
                 local: bool = False) -> None:
        self.shim = shim
        self.gcodes = gcodes
        self.on_printer = local
        self.meta = Metadata()
        self._fetching: Dict[str, asyncio.Task] = {}
        # Files whose details were asked for and didn't come
        self._no_meta: Set[str] = set()

    def get_directory(self, root: str = "gcodes") -> str:
        return self.gcodes

    def get_metadata_storage(self) -> Metadata:
        return self.meta

    def local(self, path: str) -> Optional[str]:
        """Where a file of the printer's gcodes folder goes here, or None
        for a path that would land outside it (absolute, ../)."""
        if not path or path.startswith(("/", "\\")) or "\\" in path or \
                ".." in path.split("/"):
            return None
        try:
            root = os.path.realpath(self.gcodes)
            dest = os.path.realpath(os.path.join(root, path))
        except ValueError:      # (a character no file name has)
            return None
        if os.path.commonpath([root, dest]) != root or dest == root:
            return None
        return dest

    async def fetch_metadata(self, filename: str,
                             keep: bool = False) -> None:
        """The file's metadata and thumbnails (small, waited for). Again
        when the file changed on the printer (sliced again, same name).
        keep: the copy here is the file as it is now."""
        if not filename or self.local(filename) is None:
            return
        self._no_meta.add(filename)
        try:
            meta = await self.shim.client.call("server.files.metadata",
                                               {"filename": filename})
        except Exception as e:
            log.info("[pushraker] metadata of %s: %s", filename, e)
            return
        self._no_meta.discard(filename)
        old = self.meta.get(filename) or {}
        changed = (old.get("modified"), old.get("size")) != (
            meta.get("modified"), meta.get("size"))
        self.meta.pop(filename, None)       # (the newest last)
        self.meta[filename] = meta
        while len(self.meta) > META_KEEP:
            self.meta.pop(next(iter(self.meta)))
        if self.on_printer:
            return
        same = bool(old) and not changed
        dest = self.local(filename)
        if not same and dest and os.path.isfile(dest) and not keep:
            os.remove(dest)         # the old file: fetched again
        folder = os.path.dirname(filename)
        for th in meta.get("thumbnails") or []:
            rel = str(th.get("relative_path") or "")
            path = "/".join(p for p in (folder, rel) if p)
            dest = self.local(path) if rel else None
            if dest is None:
                continue
            if same and os.path.isfile(dest):
                try:
                    os.utime(dest)      # (in use again: among the newest)
                except OSError:
                    pass
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            await self.shim.client.download(
                "/server/files/gcodes/" + _quote(path), dest, 4 * 1024 * 1024)
        if not same:
            self._prune_thumbs()

    def _prune_thumbs(self) -> None:
        """The oldest thumbnails go: each new file's stayed until the
        printer was removed. (Never on the printer, whose own they are.)"""
        found = []
        for dirpath, _d, names in os.walk(self.gcodes):
            if ".thumbs" not in os.path.relpath(
                    dirpath, self.gcodes).split(os.sep):
                continue
            for n in names:
                p = os.path.join(dirpath, n)
                try:
                    found.append((os.path.getmtime(p), p))
                except OSError:
                    pass
        found.sort(reverse=True)
        for _t, p in found[THUMBS_KEEP:]:
            try:
                os.remove(p)
            except OSError:
                pass

    def fetch_file(self, filename: str) -> None:
        """The G-code itself, in the background (it can be large)."""
        if not filename or self.local(filename) is None or \
                filename in self._fetching or self.on_printer:
            return
        self._fetching[filename] = asyncio.ensure_future(
            self._fetch(filename))

    async def _fetch(self, filename: str) -> None:
        try:
            dest = self.local(filename)
            # (a Bambu Lab printer can still be downloading the file when
            # its print starts: its details once it has it)
            late = filename in self._no_meta and \
                getattr(self.shim.client, "LATE_FILES", False)
            if dest is None or (os.path.isfile(dest) and not late):
                return
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            ok = await self.shim.client.download(
                "/server/files/gcodes/" + _quote(filename), dest, GCODE_MAX)
            if late:
                await self.fetch_metadata(filename, keep=ok)
                if not ok and filename not in self._no_meta:
                    self.shim.send_event("pushraker:file_ready", filename)
            if ok:
                self._prune(keep=dest)
                # The job started before its file was here: read it now
                self.shim.send_event("pushraker:file_ready", filename)
        finally:
            self._fetching.pop(filename, None)

    def coming(self, filename: str) -> bool:
        """Whether the file is still being downloaded."""
        return filename in self._fetching

    def _prune(self, keep: str) -> None:
        files = []
        for dirpath, _d, names in os.walk(self.gcodes):
            if ".thumbs" in dirpath.split(os.sep):
                continue
            for n in names:
                p = os.path.join(dirpath, n)
                if n.endswith(".part"):
                    # A download in progress; one stopped half-way
                    # (Pushraker closed) is never finished: gone once
                    # nothing has been written to it for an hour
                    try:
                        if time.time() - os.path.getmtime(p) > PART_KEEP:
                            os.remove(p)
                    except OSError:
                        pass
                    continue
                files.append((os.path.getmtime(p), p))
        files.sort(reverse=True)
        for _t, p in files[GCODE_KEEP:]:
            if p != keep:
                try:
                    os.remove(p)
                except OSError:
                    pass


def _quote(path: str) -> str:
    import urllib.parse
    return urllib.parse.quote(path)


class HttpResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        return web_client.loads(self._body.decode("utf-8") or "null")


class HttpClient:
    def __init__(self, shim: "Shim") -> None:
        self.shim = shim

    async def get(self, url: str, enable_cache: bool = False,
                  **_kw: Any) -> HttpResponse:
        async with self.shim.client.session.get(
                url, timeout=web_client.ClientTimeout(total=30)) as r:
            return HttpResponse(r.status, await r.read())


class KlippyConnection:
    def __init__(self) -> None:
        self.state = KlippyState.DISCONNECTED


AGENT_PREFIX = "/server/pushraker/"
# What reaches Pushraker through the printer's Moonraker (anyone who can
# reach that Moonraker, past standalone's password): HelixScreen's plugin's
# settings and test, and only what that plugin changes (_screen_only)
# ...and Mute this print (get_mute, post_mute: a Home Assistant or phone
# shortcut; whoever reaches that Moonraker can cancel the print anyway)
RELAYED = ("config", "test", "mute")
SCREEN_ROW_KEYS = ("enabled", "priority", "email")


async def _screen_only(handler: Callable[..., Any],
                       args: Dict[str, Any]) -> Dict[str, Any]:
    """A settings change through the relay: only what HelixScreen's plugin
    changes. Notifications on or off as a whole; each notification on or
    off, its priority, email; each destination on or off (the rest of
    each destination as it is)."""
    out: Dict[str, Any] = {}
    if "enabled" in args:
        out["enabled"] = bool(args["enabled"])
    rows = args.get("rows")
    if isinstance(rows, dict):
        out["rows"] = {str(k): {x: v[x] for x in SCREEN_ROW_KEYS if x in v}
                       for k, v in rows.items() if isinstance(v, dict)}
    dests = args.get("destinations")
    if isinstance(dests, list):
        on = {str(d.get("id")): bool(d.get("enabled")) for d in dests
              if isinstance(d, dict) and "id" in d and "enabled" in d}
        cur = await handler(_Request("GET", {}))
        out["destinations"] = [
            dict(d, enabled=on.get(str(d.get("id")), d.get("enabled")))
            for d in (cur or {}).get("destinations") or []]
    return out


# What the plugin reads of the settings: each part's fields (None: as it
# is). Everything else stays here (topics, accounts, addresses, texts)
SCREEN_DEST = ("id", "name", "type", "enabled", "ready")
SCREEN_ROW = SCREEN_ROW_KEYS + ("to",)      # (to: its destinations' ids)
SCREEN_META = ("version", "spoolman", "summary")
SCREEN_META_ROW = ("id", "label", "group", "available", "hidden")


def _screen_view(view: Any) -> Dict[str, Any]:
    """The settings as they go through the relay: only what HelixScreen's
    plugin shows."""
    def only(d: Any, keys: Any) -> Dict[str, Any]:
        return {k: d[k] for k in keys if k in d} if isinstance(d, dict) \
            else {}
    view = view if isinstance(view, dict) else {}
    meta = view.get("meta") or {}
    out = only(view, ("enabled", "notes"))
    out["rows"] = {k: only(v, SCREEN_ROW)
                   for k, v in (view.get("rows") or {}).items()}
    out["destinations"] = [only(d, SCREEN_DEST)
                           for d in view.get("destinations") or []]
    out["meta"] = dict(only(meta, SCREEN_META), rows=[
        only(r, SCREEN_META_ROW) for r in meta.get("rows") or []])
    return out


class _Request:
    """Moonraker's WebRequest, for a relayed request."""

    def __init__(self, action: str, args: Dict[str, Any]) -> None:
        self.action, self.args = action, args

    def get_action(self) -> str:
        return self.action

    def get_args(self) -> Dict[str, Any]:
        return self.args


# A Klipper ready this soon after connecting: maybe Moonraker's own start
UPTIME_TRIES = 10      # asking for the printer's uptime after a (re)connect
UPTIME_RETRY = 3.      # seconds between
READY_AFTER_CONNECT = 90.


class Shim:
    """One printer: Moonraker's server API for its component."""

    def error(self, msg: str, status_code: int = 400) -> Exception:
        """On the printer, Moonraker's own error, so Moonraker answers
        with its code and message (any other exception reads as an
        Internal Server Error, the message lost); standalone, ours."""
        if self.host is not None and hasattr(self.host, "error"):
            return self.host.error(msg, status_code)
        return ServerError(msg, status_code)

    def __init__(self, pid: str, client: MoonrakerClient, data_dir: str,
                 app_args: Optional[Dict[str, Any]] = None,
                 host: Any = None) -> None:
        # host: Moonraker's own server, when this runs on the printer
        self.host = host
        self.pid = pid
        self.client = client
        self.data_dir = data_dir
        self.app_args = dict(app_args or {})
        self.loop = Loop()
        self.handlers: Dict[str, List[Callable[..., Any]]] = {}
        self.endpoints: Dict[str, Any] = {}
        self.remote: Dict[str, Callable[..., Any]] = {}
        self.status_cb: Optional[Callable[..., Any]] = None
        self.subscribed: Dict[str, Any] = {}
        # Debug logging: this printer's recording (pushraker.debuglog),
        # every notification as the client gets it; and every object
        # subscribed while it's on
        self.recorder = debuglog.Recorder(pid)
        client.tap = self.recorder.notification
        debuglog.listeners.append(self._debug_changed)
        self.conn = KlippyConnection()
        self.webcams = Webcams(self)
        self.spoolman = Spoolman()
        self.history = History(self)
        self.job_queue = JobQueue(self)
        self.update_manager = UpdateManager(self)
        self.files = FileManager(self, os.path.join(data_dir, "gcodes"),
                                 local=host is not None)
        self.components: Dict[str, Any] = {
            "klippy_apis": KlippyAPIs(self),
            "webcam": self.webcams, "spoolman": self.spoolman,
            "history": self.history, "job_queue": self.job_queue,
            "update_manager": self.update_manager,
            "file_manager": self.files, "http_client": HttpClient(self),
            "klippy_connection": self.conn}
        self._filename = ""
        self._state = ""
        self._uptime: Optional[float] = None
        self._uptime_at = 0.
        self._boot = ""
        # (Klipper's estimated_print_time, when seen): a reconnection that
        # finds it further on is the same Klipper, not a restart
        self._ept: Optional[float] = None
        self.same_klipper = False
        # One look at the printer at a time (_on_ready). (Made when it is
        # first needed: before Python 3.10 a lock belongs to a loop)
        self._ready_turn: Optional[asyncio.Lock] = None
        # While the component is told of a shutdown: found so when the
        # printer was reached, not heard as it happened
        self.shutdown_found = False
        # Klipper ready after the printer was switched off and on (a new
        # boot): its first ready, for the component (Printer on, power
        # loss), though this host saw an earlier one
        self.new_boot = False
        self._ps: Dict[str, Any] = {}
        # While a subscription's answer is on its way to the component
        # (KlippyAPIs.subscribe_objects): status updates wait for it
        self._answering: Optional["asyncio.Future[Any]"] = None
        self._asking = 0
        self._ready = False
        self._ept_task: Optional[asyncio.Task] = None
        # When the printer stopped answering (None: it answers)
        self._lost_at: Optional[float] = None
        # Whether it has answered since Pushraker started
        self._answered = False
        client.notify.update({
            "notify_klippy_ready": self._on_ready,
            "notify_klippy_shutdown": self._on_shutdown,
            "notify_klippy_disconnected": self._on_disconnected,
            "notify_status_update": self._on_status,
            "notify_gcode_response": self._on_gcode,
            "notify_webcams_changed": self._on_webcams,
            # The U1's Moonraker passes its coded faults on to API clients
            # (exception_manager: register_notification)
            "notify_exception_notification": self._on_exception,
        })
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_lost
        os.makedirs(self.files.gcodes, exist_ok=True)

    # -- Moonraker's server API --

    def get_event_loop(self) -> Loop:
        return self.loop

    def get_app_args(self) -> Dict[str, Any]:
        if self.host is not None:
            return dict(self.host.get_app_args(), **self.app_args)
        return dict(self.app_args, data_path=self.data_dir,
                    pushraker_remote=True, pushraker_host=self.client.host)

    def get_host_info(self) -> Dict[str, Any]:
        if self.host is not None:
            return self.host.get_host_info()
        import urllib.parse
        p = urllib.parse.urlsplit(self.client.url)
        return {"hostname": p.hostname, "port": p.port or (
            443 if p.scheme == "https" else 80)}

    def get_klippy_state(self) -> KlippyState:
        return self.conn.state

    def register_event_handler(self, name: str,
                               fn: Callable[..., Any]) -> None:
        self.handlers.setdefault(name, []).append(fn)

    def send_event(self, name: str, *args: Any) -> None:
        for fn in self.handlers.get(name, []):
            r = fn(*args)
            if asyncio.iscoroutine(r):
                asyncio.ensure_future(r)

    async def emit(self, name: str, *args: Any) -> None:
        for fn in list(self.handlers.get(name, [])):
            try:
                r = fn(*args)
                if asyncio.iscoroutine(r):
                    await r
            except Exception:
                log.exception("[pushraker] %s handler", name)

    def register_remote_method(self, name: str,
                               fn: Callable[..., Any]) -> None:
        self.remote[name] = fn
        self.client.remote[name] = fn

    def register_endpoint(self, path: str, methods: List[str],
                          handler: Callable[..., Any], **kw: Any) -> None:
        self.endpoints[path] = (list(methods), handler, kw)
        if self.host is not None:
            self.host.register_endpoint(path, methods, handler, **kw)
        elif path.startswith(AGENT_PREFIX) and kw.get("wrap_result", True):
            # Off the printer, other programs on the printer (HelixScreen's
            # plugin) reach these through Moonraker:
            # server.extensions.request {agent: "pushraker", method:
            # "get_config"} as server.pushraker.get_config would on it
            name = path[len(AGENT_PREFIX):]
            if name not in RELAYED:
                return
            for m in methods:
                rpc = name if len(methods) == 1 else f"{m.lower()}_{name}"
                self.client.requests[rpc] = self._relay(handler, m, name)

    @staticmethod
    def _relay(handler: Callable[..., Any], action: str,
               name: str = "") -> Any:
        async def call(params: Any) -> Any:
            args = dict(params) if isinstance(params, dict) else {}
            if name == "config":
                args = await _screen_only(handler, args) \
                    if action == "POST" else {}
                return _screen_view(await handler(_Request(action, args)))
            if name == "mute" and action == "POST" and "mute" not in args:
                # (another website's form, passed on by an older
                # Moonraker, comes without: never taken for a yes)
                raise ServerError('"arguments" must be {"mute": true} or '
                                  '{"mute": false}', 400)
            if name == "test":
                # The saved settings, nothing passed in: whoever reaches
                # the printer's Moonraker could otherwise send through
                # the owner's email account to an address of their own
                args = {}
                res = await handler(_Request(action, args))
                # (the lines before the last name each topic and address)
                return dict(res, lines=list(res.get("lines") or [])[-1:])
            return await handler(_Request(action, args))
        return call

    @property
    def console_hooks(self) -> bool:
        """The print hooks report through a console line: this Moonraker
        has no remote methods (the Creality Hi's)."""
        return REMOTE_METHOD in self.client.remote_missing

    def lookup_component(self, name: str, default: Any = KeyError) -> Any:
        if name in self.components:
            return self.components[name]
        if default is KeyError:
            raise ServerError(f"no component {name}")
        return default

    # -- the subscription: what the component asked for; with debug
    # logging, every object (recorded, pushraker.debuglog) --

    async def subscribe_now(self) -> Dict[str, Any]:
        objects: Dict[str, Any] = dict(self.subscribed)
        if debuglog.debug:
            try:
                r = await self.client.call("printer.objects.list")
                for o in r.get("objects") or []:
                    objects[o] = None
            except Exception:
                pass
        r = await self.client.call("printer.objects.subscribe",
                                   {"objects": objects})
        status = tidy(r.get("status") or {})
        if debuglog.debug:
            self.recorder.status(status, first=True)
        return status

    def _debug_changed(self, on: bool) -> None:
        """Debug logging turned on or off: subscribed again (every object,
        or what the component needs)."""
        if not self.subscribed or not self.client.connected.is_set():
            return

        async def again() -> None:
            try:
                status = await self.subscribe_now()
                if not on:
                    return
                # (what's new to the component is ignored by it)
                if self.status_cb is not None:
                    r = self.status_cb({o: v for o, v in status.items()
                                        if o in self.subscribed}, None)
                    if asyncio.iscoroutine(r):
                        await r
            except Exception as e:
                log.warning("[pushraker] debug logging: subscribing: %s", e)
        asyncio.ensure_future(again())

    def forget(self) -> None:
        """This printer removed: no more debug logging calls."""
        if self._debug_changed in debuglog.listeners:
            debuglog.listeners.remove(self._debug_changed)

    # -- the printer's uptime (component._uptime / _boot_id) --

    def printer_uptime(self) -> Optional[float]:
        if self._uptime is None:
            return None
        return self._uptime + (time.monotonic() - self._uptime_at)

    def printer_boot_id(self) -> str:
        return self._boot

    async def _read_uptime(self) -> bool:
        """The printer's uptime; True when it booted since the last look
        (its boot time moved: no boot id over the API). Moonraker just
        started can't answer yet (seen on a U1 after a power loss: the
        first answer came a minute later): asked again for a while."""
        try:
            up = None
            for _ in range(UPTIME_TRIES):
                try:
                    r = await self.client.call("machine.proc_stats")
                except Exception:
                    await asyncio.sleep(UPTIME_RETRY)
                    continue
                up = r.get("system_uptime")
                break
            if up is None:
                return False
            # (up for less than it would be by now: not by this machine's
            # clock, which can be set while the printer stays on)
            due = self.printer_uptime()
            self._uptime = float(up)
            self._uptime_at = time.monotonic()
            booted = time.time() - self._uptime
            new = due is not None and self._uptime < due - 30
            if not self._boot or new:
                self._boot = str(int(booted))
            return new
        except Exception:
            return False

    # -- the absolute address of something on the printer --

    def absolute(self, url: str) -> str:
        if not url:
            return url
        if "://" not in url:
            return f"http://{discover.netloc(self.client.host)}/" + url.lstrip("/")
        return discover.local_url(url, self.client.host)

    # -- the connection --

    async def _on_connect(self) -> None:
        self._connected_at = time.monotonic()
        # (answered: the printer said something back, if only "no such
        # method". A connection that opens and drops before any answer
        # isn't the printer being back: the time unreachable runs on, so a
        # printer that keeps doing that is still reported lost)
        answered = False
        try:
            cfg = await self.client.call("server.config")
            answered = True
            names = ((cfg or {}).get("config") or {}).keys()
            self.update_manager.present = any(
                n == "update_manager" or n.startswith("update_manager ")
                for n in names)
            server = (((cfg or {}).get("config") or {}).get("spoolman")
                      or {}).get("server") or ""
            self.spoolman.spoolman_url = self.absolute(str(server)) \
                if server else ""
        except RpcError as e:
            # (an error Moonraker sent is an answer; the connection gone
            # while waiting isn't)
            answered = not isinstance(e, NotConnected)
            self.spoolman.spoolman_url = ""
        except Exception:
            self.spoolman.spoolman_url = ""
        failed: Optional[BaseException] = None
        info: Dict[str, Any] = {}
        try:
            info = await self.client.call("printer.info")
            answered = True
        except RpcError as e:
            answered = answered or not isinstance(e, NotConnected)
        except Exception as e:
            # (Klipper not answering: Moonraker did, above. Said back
            # before this goes on as it did)
            failed = e
        # Back after a time unreachable: Connection lost / restored decides
        if self._lost_at is not None and answered:
            down, self._lost_at = time.time() - self._lost_at, None
            await self.emit("pushraker:reconnected", down)
        elif answered and not self._answered:
            # (the first answer since Pushraker started: a Connection lost
            # from before gets its Connection restored)
            await self.emit("pushraker:reconnected", 0.)
        self._answered = self._answered or answered
        if failed is not None:
            raise failed
        if info.get("state") == "ready":
            await self._on_ready(reconnect=True)
        elif info.get("state") == "shutdown":
            # Klipper shut down while nobody listened (the connection was
            # away, Pushraker restarted): Moonraker doesn't say so again.
            # Also when the component knew of a shutdown before: this one
            # can be another (Klipper restarted meanwhile). The component
            # tells it only when its message isn't the one it told
            await self._on_shutdown(found=True)
        else:
            self.conn.state = KlippyState.STARTUP

    async def _on_webcams(self, *args: Any) -> None:
        # (not waited for: the cameras are asked for, and the printer's
        # status goes on meanwhile)
        self.send_event("webcam:webcams_changed", *args)

    async def _on_ready(self, reconnect: bool = False) -> None:
        # (another printer at its address, known by its size now: that
        # one's Klipper. The Bambu connector's client has no such question)
        still_same = getattr(self.client, "still_same", None)
        if still_same is not None and not await still_same():
            return
        # Soon after connecting, Klipper's ready can be Moonraker's own
        # start (Moonraker restarted, Klipper kept running): told apart the
        # same way, by Klipper's clock, so it isn't a firmware restart
        soon = time.monotonic() - getattr(self, "_connected_at", -1e9) \
            < READY_AFTER_CONNECT
        # Connected again, and Moonraker's own "Klipper is ready" just
        # after it: one after the other. Side by side, both found the same
        # print over and told its end twice
        if self._ready_turn is None:
            self._ready_turn = asyncio.Lock()
        async with self._ready_turn:
            await self._ready_now(reconnect or soon)

    async def _ready_now(self, maybe_same: bool) -> None:
        same, state = False, ""
        try:
            r = await self.client.call(
                "printer.objects.query",
                {"objects": {"toolhead": ["estimated_print_time"],
                             "print_stats": ["state"]}})
            state = str(((r.get("status") or {}).get("print_stats") or {})
                        .get("state") or "")
            ept = float(((r.get("status") or {}).get("toolhead") or {})
                        .get("estimated_print_time") or 0)
            same = maybe_same and self._ready and \
                self._ept is not None and ept >= self._ept
            # (kept from the start: the next one, waiting for this one, is
            # known to be the same Klipper. One that restarts meanwhile
            # says so, and it is forgotten: _on_disconnected)
            self._ept = ept or self._ept
        except Exception:
            pass
        self.conn.state = KlippyState.READY
        was_ready = self._ready
        self._ready = True
        new_boot = await self._read_uptime() and was_ready
        if new_boot:
            same = False
        await self.history.refresh(state)
        await self.job_queue.refresh()
        self.same_klipper = same
        self.new_boot = new_boot
        try:
            await self.emit("server:klippy_ready")
        finally:
            self.same_klipper = False
            self.new_boot = False
        if self._ept_task is None or self._ept_task.done():
            self._ept_task = asyncio.ensure_future(self._track_ept())

    async def _track_ept(self) -> None:
        """Klipper's clock, once a minute while connected: after the
        connection drops, a Klipper that restarted meanwhile shows a
        smaller one."""
        while self.client.connected.is_set():
            try:
                r = await self.client.call(
                    "printer.objects.query",
                    {"objects": {"toolhead": ["estimated_print_time"]}})
                self._ept = float(((r.get("status") or {}).get("toolhead")
                                   or {}).get("estimated_print_time") or 0)
            except Exception:
                pass
            if self._state in ("printing", "paused") and \
                    self.history.current_job_id is None:
                # Asked at the print's start, before Moonraker had listed
                # it
                await self.history.refresh(self._state)
            await asyncio.sleep(EPT_EVERY)

    async def _on_lost(self) -> None:
        """The connection to Moonraker dropped (this machine's network, or
        the printer is off)."""
        if self._lost_at is None:
            self._lost_at = time.time()
            # Connection lost / restored decides (after its minutes)
            await self.emit("pushraker:connection_lost")
        self.conn.state = KlippyState.DISCONNECTED
        await self.emit("server:klippy_disconnect")

    async def _on_shutdown(self, *_a: Any, found: bool = False) -> None:
        self.conn.state = KlippyState.SHUTDOWN
        self.shutdown_found = found
        try:
            await self.emit("server:klippy_shutdown")
        finally:
            self.shutdown_found = False

    async def _on_disconnected(self, *_a: Any) -> None:
        self.conn.state = KlippyState.DISCONNECTED
        self._ept = None
        await self.emit("server:klippy_disconnect")

    async def _on_exception(self, excep: Any = None, *_a: Any) -> None:
        if isinstance(excep, dict):
            await self.emit("snapmaker:exception_notification", excep)

    async def _on_gcode(self, line: Any = "", *_a: Any) -> None:
        await self.emit("server:gcode_response", str(line))

    def seen_status(self, status: Dict[str, Any]) -> None:
        ps = status.get("print_stats") or {}
        self._ps.update(ps)
        if "filename" in ps:
            self._filename = str(ps.get("filename") or "")
        if "state" in ps:
            self._state = str(ps.get("state") or "")

    async def _on_status(self, status: Any = None, eventtime: Any = None,
                         *_a: Any) -> None:
        if not isinstance(status, dict):
            return
        while self._answering is not None:
            # (shielded: this one stopped, the connection gone, must not
            # stop the answer)
            await asyncio.shield(self._answering)
        status = tidy(status)
        ps = status.get("print_stats") or {}
        new_file = str(ps.get("filename") or "") if "filename" in ps \
            else None
        # (the same file printed again, sliced again under the same name
        # or not: only the state changes then, or the printer gives the
        # name it gave before, as it did to a Pushraker that has started
        # since and never read this file's metadata)
        again = ps.get("state") == "printing" and \
            self._state not in ("printing", "paused")
        if again:
            new_file = new_file or self._filename or None
        if new_file and (again or new_file != self._filename):
            # A new print job: its metadata and thumbnails before the
            # component sees it (its Print started uses them), the file
            # itself in the background
            try:
                await asyncio.wait_for(self.files.fetch_metadata(new_file),
                                       META_WAIT)
            except Exception:
                pass
            self.files.fetch_file(new_file)
        if "state" in ps and ps.get("state") != self._state:
            await self.history.refresh(str(ps.get("state") or ""))
            await self.job_queue.refresh()
        prev = dict(self._ps)
        self.seen_status(status)
        head = status.get("toolhead")
        if isinstance(head, dict) and _number(
                head.get("estimated_print_time")):
            self._ept = float(head["estimated_print_time"])
        if self.status_cb is not None:
            r = self.status_cb(status, eventtime)
            if asyncio.iscoroutine(r):
                await r
        else:
            await self.emit("server:status_update", status)
        if ps.get("state") == "error" and \
                self.conn.state == KlippyState.READY:
            # A shutdown that failed the print: Moonraker passes the print's
            # state on first, and one notification tells of both
            got = await self.components["klippy_apis"].query_objects(
                {"webhooks": ["state"]}, default={})
            if (got.get("webhooks") or {}).get("state") == "shutdown":
                self.conn.state = KlippyState.SHUTDOWN
        await self._job_event(prev, dict(self._ps))

    async def _job_event(self, prev: Dict[str, Any],
                         new: Dict[str, Any]) -> None:
        """Moonraker's job_state events (print started, paused, resumed,
        complete, cancelled, error), from print_stats.state as its
        job_state component works them out."""
        old, state = prev.get("state"), new.get("state")
        if not old or not state or old == state:
            return
        JobEvent = compat.JobEvent
        if state == "printing":
            event = JobEvent.RESUMED if old == "paused" else JobEvent.STARTED
        else:
            event = getattr(JobEvent, str(state).upper(), None)
            if event is None:
                return
        if compat.HAS_JOB_EVENT:
            await self.emit("job_state:state_changed", event, prev, new)
        else:
            await self.emit(f"job_state:{event.name.lower()}", prev, new)
