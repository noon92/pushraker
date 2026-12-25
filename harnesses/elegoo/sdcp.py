# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Centauri Carbon and the Centauri: SDCP v3 over a WebSocket on the
printer (3030, /websocket), without a login (NOTICE.md has the sources).

On these printers one program does everything, the print too, and a command
it doesn't know can crash it. So only the three commands in READS are ever
sent, each in the form Elegoo's own programs send it: they ask for the
status, for what the printer is, and for the record of one print. The
printer takes at most five connections; Pushraker has one, closed properly.

What the printer says of a print once it is over is little: its name and
id are gone at once, and the state "complete" can be gone by the next look.
Its record (Cmd 321) then says how it ended (base.py, _ended)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional

from . import codes
from .base import (CHAMBER, CONNECT_TIMEOUT, THUMB_MAX, ElegooBase, Job,
                   Refused, RpcError, Seen, dropped, file_name, merge,
                   no_answer, number)
from .words import T

log = logging.getLogger(__name__)

PORT = 3030
STATUS, ATTRIBUTES, PRINT_RECORD = 0, 1, 321
# Asked for a status when none came for this long (seconds): printing, not
POLL, POLL_IDLE = 4., 10.
PING_EVERY = 20.            # (silent for 60 s, it is disconnected)
QUIET = 45.                 # nothing heard: the connection is dead
ASK_TIMEOUT = 6.
MESSAGE_MAX = 4 * 1024 * 1024
TOO_MANY_WAIT = 60.


def parse(text: Any) -> Optional[Dict[str, Any]]:
    """One message. Some firmware writes its length in front of it."""
    if not isinstance(text, str):
        return None
    try:
        d = json.loads(re.sub(r"^\d+(?=\{)", "", text.strip()))
    except (ValueError, RecursionError):
        return None
    return d if isinstance(d, dict) else None


def part(msg: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    """"Status" or "Attributes" of a message: at its top, or in its Data."""
    data = msg.get("Data")
    inner = data.get("Data") if isinstance(data, dict) else None
    for where in (msg, data, inner):
        if isinstance(where, dict) and isinstance(where.get(name), dict):
            return dict(where[name])
    return None


def look(raw: Dict[str, Any]) -> Seen:
    """What a status says of the print."""
    info = raw.get("PrintInfo")
    info = info if isinstance(info, dict) else {}
    machine = codes.numbers(raw.get("CurrentStatus"))
    state = int(number(info.get("Status"), -1.))
    on = codes.MACHINE_PRINTING in machine
    idle = not on and codes.MACHINE_IDLE in machine
    end = codes.ENDS.get(state, "")
    if state == codes.ERROR and idle:
        end = "error"
    done, total = number(info.get("CurrentTicks")), number(
        info.get("TotalTicks"))
    layer, layers = number(info.get("CurrentLayer")), number(
        info.get("TotalLayer"))
    pct = number(info.get("Progress"), -1.)
    if pct < 0:
        pct = 100. * layer / layers if layers > 0 else 0.
    return Seen(
        running=on and not end, idle=idle, end=end,
        paused=on and state == codes.PAUSED,
        failed=on and state == codes.ERROR,
        file=file_name(info.get("Filename")),
        task=str(info.get("TaskId") or "").strip()[:200],
        pct=min(1., pct / 100.), layer=int(max(0., layer)),
        total=int(max(0., layers)), printed=max(0., done),
        left=max(0., total - done) if total > 0 else None)


class SdcpClient(ElegooBase):
    WAY = "sdcp"
    CAMERA_PORT = 3031
    LIST_KNOWS_ERRORS = True
    READS = {"Cmd 0": "the status, sent again",
             "Cmd 1": "what the printer is: model, firmware, board id",
             "Cmd 321": "the record of one print: how it ended, why it "
                        "paused, its picture's address",
             "ping": "keeps the connection open"}

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self._ws: Any = None
        self._reader: Optional[asyncio.Task] = None
        self._looks: "asyncio.Queue[Optional[Dict[str, Any]]]" = \
            asyncio.Queue()
        self._answers: Dict[str, asyncio.Future] = {}
        self._first = asyncio.Event()
        self._who = asyncio.Event()
        self._board = ""
        self._status_at = 0.
        self._clock: Optional[float] = None     # the printer's, less ours
        self._state: Any = None

    # ---- the connection --------------------------------------------------

    async def _connect(self) -> None:
        import aiohttp
        where = f"[{self.host}]" if ":" in self.host else self.host
        self._looks = asyncio.Queue()
        self._first.clear()
        self._who.clear()
        self._board = ""
        try:
            self._ws = await asyncio.wait_for(self.session.ws_connect(
                f"ws://{where}:{PORT}/websocket", autoping=True,
                max_msg_size=MESSAGE_MAX), CONNECT_TIMEOUT)
        except aiohttp.WSServerHandshakeError as e:
            if e.status == 500:
                raise Refused(T(
                    "elegoo.connect.too_many", "too many programs are "
                    "connected to the printer: close one (a slicer, a "
                    "browser page)"), TOO_MANY_WAIT)
            raise RpcError(T("elegoo.connect.not_elegoo",
                             "what answers there isn't an Elegoo printer "
                             "(HTTP {status})", status=e.status))
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
            raise RpcError(no_answer())
        self._reader = asyncio.ensure_future(self._read(self._ws))
        await self._send(ATTRIBUTES)
        await self._send(STATUS)
        try:
            await asyncio.wait_for(self._first.wait(), CONNECT_TIMEOUT / 2)
        except asyncio.TimeoutError:
            if self._ws.closed:
                raise RpcError(dropped())
            await self._send(STATUS)
            try:
                await asyncio.wait_for(self._first.wait(),
                                       CONNECT_TIMEOUT / 2)
            except asyncio.TimeoutError:
                raise RpcError(T("elegoo.connect.no_status",
                                 "connected, but the printer sent no "
                                 "status"))
        try:
            await asyncio.wait_for(self._who.wait(), 4.)
        except asyncio.TimeoutError:
            pass                    # (its model isn't known, then)
        self._check_serial(self._board)
        await self._take(await self._looks.get())

    async def _watch(self) -> None:
        pinged = asked = time.monotonic()
        while not self._closing:
            now = time.monotonic()
            if self._ws is None or self._ws.closed:
                raise RpcError(dropped())
            if now - self.heard > QUIET:
                raise RpcError(no_answer())
            if now - pinged >= PING_EVERY:
                pinged = now
                await self._say("ping")
            wait = POLL if self.job is not None else POLL_IDLE
            if now - max(self._status_at, asked) >= wait:
                asked = now
                await self._send(STATUS)
            try:
                raw = await asyncio.wait_for(self._looks.get(), 1.)
            except asyncio.TimeoutError:
                continue
            await self._take(raw)

    async def _hang_up(self) -> None:
        ws, self._ws = self._ws, None
        reader, self._reader = self._reader, None
        if ws is not None:
            try:
                await asyncio.wait_for(ws.close(), 3.)
            except Exception:
                pass
        if reader is not None:
            reader.cancel()
        for f in list(self._answers.values()):
            if not f.done():
                f.cancel()
        self._answers.clear()

    async def _read(self, ws: Any) -> None:
        import aiohttp
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    try:
                        self._message(msg.data)
                    except Exception:
                        log.exception("[pushraker] %s: a message", self.host)
        finally:
            self._looks.put_nowait(None)

    def _message(self, text: str) -> None:
        d = parse(text)
        if d is None:
            if text.strip() == "pong":
                self.heard = time.monotonic()
            return
        status, attributes = part(d, "Status"), part(d, "Attributes")
        if status is not None:
            info = status.get("PrintInfo")
            info = info if isinstance(info, dict) else {}
            state = (status.get("CurrentStatus"), info.get("Status"),
                     info.get("TaskId"))
            note, self._state = state != self._state, state
        else:
            note = True
        self._hear(d, note)
        data = d.get("Data")
        board = d.get("MainboardID") or (
            data.get("MainboardID") if isinstance(data, dict) else "")
        if board and not self._board:
            self._board = str(board)[:64]
        if attributes is not None:
            self.attributes = attributes
            self._board = str(attributes.get("MainboardID")
                              or self._board)[:64]
            self._named(attributes.get("MachineName"),
                        attributes.get("FirmwareVersion"))
            self._who.set()
        if status is not None:
            self._status_at = time.monotonic()
            stamp = number(d.get("TimeStamp"))
            if stamp > 1e11:
                stamp /= 1000.      # (milliseconds)
            self._clock = stamp - time.time() if stamp > 1e9 else None
            if not self._first.is_set():
                self.raw = {}       # (not what it was before the drop)
            merge(self.raw, status)
            self._looks.put_nowait(json.loads(json.dumps(self.raw)))
            self._first.set()
        elif isinstance(data, dict):
            f = self._answers.pop(str(data.get("RequestID")), None)
            if f is not None and not f.done():
                f.set_result(data.get("Data"))

    async def _take(self, raw: Optional[Dict[str, Any]]) -> None:
        if raw is not None:
            await self._follow(look(raw))

    async def _say(self, text: str) -> None:
        ws = self._ws
        if ws is None or ws.closed:
            raise RpcError(dropped())
        try:
            await asyncio.wait_for(ws.send_str(text), 10.)
        except (OSError, RuntimeError, asyncio.TimeoutError):
            raise RpcError(dropped())

    async def _send(self, cmd: int, data: Optional[Dict[str, Any]] = None
                    ) -> str:
        """One of READS, never another."""
        if cmd not in (STATUS, ATTRIBUTES, PRINT_RECORD):
            raise ValueError(f"Cmd {cmd} is never sent")
        rid, board = uuid.uuid4().hex, self._board or self.serial
        await self._say(json.dumps({
            "Id": uuid.uuid4().hex, "Topic": f"sdcp/request/{board}",
            "Data": {"Cmd": cmd, "Data": data or {}, "RequestID": rid,
                     "MainboardID": board, "TimeStamp": int(time.time()),
                     "From": 0}}))
        return rid

    # ---- a print's record ------------------------------------------------

    async def _record(self, task: str) -> Optional[Dict[str, Any]]:
        """The printer's record of a print; {}: it has none. None: no
        answer."""
        if not task:
            return None
        try:
            rid = await self._send(PRINT_RECORD, {"Id": [task]})
        except RpcError:
            return None
        f = self._answers[rid] = asyncio.get_running_loop().create_future()
        try:
            got = await asyncio.wait_for(f, ASK_TIMEOUT)
        except asyncio.TimeoutError:
            return None
        except asyncio.CancelledError:
            if f.cancelled():
                return None         # (hung up meanwhile)
            raise
        finally:
            self._answers.pop(rid, None)
        rows = got.get("HistoryDetailList") if isinstance(got, dict) else None
        found: List[Dict[str, Any]] = [
            x for x in rows if isinstance(x, dict)
            and str(x.get("TaskId") or "") == task] \
            if isinstance(rows, list) else []
        return found[0] if found else {}

    async def _history(self, task: str) -> Optional[Dict[str, Any]]:
        rec = await self._record(task)
        if rec is None:
            return None
        end = number(rec.get("EndTime"))
        return {"status": codes.TASK_STATUS.get(
                    int(number(rec.get("TaskStatus"))), ""),
                "reason": int(number(rec.get("ErrorStatusReason"))),
                "end": end - self._clock
                if end > 1e9 and self._clock is not None else None}

    async def _why(self, job: Job, seen: Seen) -> None:
        for wait in (0., 1.):
            if wait:
                await asyncio.sleep(wait)
            rec = await self._record(job.task)
            if rec is None:
                return
            job.reason = int(number(rec.get("ErrorStatusReason")))
            if job.reason:
                return

    async def _file_details(self, job: Job) -> None:
        rec = await self._record(job.task)
        if not rec:
            return
        sliced = rec.get("SliceInformation")
        sliced = sliced if isinstance(sliced, dict) else {}
        took = number(sliced.get("print_time"))
        if took > 0:
            job.meta["estimated_time"] = took
        layers = number(sliced.get("total_layer_numbers"))
        if layers > 0:
            job.meta["layer_count"] = int(layers)
        job.thumb = await self._picture(str(rec.get("Thumbnail") or ""))

    async def _picture(self, url: str) -> Optional[bytes]:
        """The print's picture, from this printer only: whatever address
        its record gives, only the path is used."""
        import aiohttp
        try:
            u = urllib.parse.urlsplit(url)
            port = u.port
        except ValueError:
            return None
        if u.scheme not in ("http", "") or not u.path or not re.search(
                r"\.(png|jpe?g)$", u.path, re.I):
            return None
        where = f"[{self.host}]" if ":" in self.host else self.host
        try:
            async with self.session.get(
                    f"http://{where}:{port if port == PORT else 80}/"
                    + urllib.parse.quote(urllib.parse.unquote(
                        u.path.lstrip("/"))),
                    allow_redirects=False,
                    timeout=aiohttp.ClientTimeout(total=8)) as r:
                if r.status != 200:
                    return None
                data = b""
                async for part_ in r.content.iter_chunked(65536):
                    data += part_
                    if len(data) > THUMB_MAX:
                        return None
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
            return None
        return data if self.picture_kind(data) else None

    # ---- as Klipper's objects --------------------------------------------

    def _objects(self) -> Dict[str, Dict[str, Any]]:
        r = self.raw
        fans = r.get("CurrentFanSpeed")
        fans = fans if isinstance(fans, dict) else {}
        out: Dict[str, Dict[str, Any]] = {
            "extruder": {"temperature": number(r.get("TempOfNozzle")),
                         "target": number(r.get("TempTargetNozzle")),
                         "power": 0., "can_extrude": True},
            "heater_bed": {"temperature": number(r.get("TempOfHotbed")),
                           "target": number(r.get("TempTargetHotbed")),
                           "power": 0.},
            "fan": {"speed": round(number(fans.get("ModelFan")) / 100., 2)}}
        if "TempOfBox" in r:
            out[CHAMBER] = {"temperature": number(r.get("TempOfBox"))}
        return out

    def _more(self) -> Dict[str, Any]:
        info = self.raw.get("PrintInfo")
        info = info if isinstance(info, dict) else {}
        state = int(number(info.get("Status"), -1.))
        return {"state": codes.STATE_NAMES.get(state, str(state)),
                "speed": number(info.get("PrintSpeedPct"), 100.)}
