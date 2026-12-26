# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Centauri Carbon and the Centauri: SDCP v3 over a WebSocket on the
printer (3030, /websocket), without a login (NOTICE.md has the sources).

On these printers one program does everything, the print too, and a command
it doesn't know can crash it. So only the three commands in READS are ever
sent, each in the form the protocol's maker describes, with the printer's
own board id: they ask for the status, for what the printer is, and for the
record of one print. And the two in CHANGES, each as the printer's own web
page sends it: the light, where somebody chose Turn on light for pictures,
and the camera switched on, when a picture is wanted and it sends none.
Until the board id is known, only what the printer is is asked for, with an
empty id as its web page does, and only when nothing else said it. The
printer takes at most five connections; Pushraker has one, closed properly.

What the printer says of a print once it is over is little: its name and
id are gone at once, and the state "complete" can be gone by the next look.
Its record (Cmd 321) then says how it ended (base.py, _ended)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import codes
from .base import (CHAMBER, CONNECT_TIMEOUT, THUMB_MAX, ElegooBase, Job,
                   RAW_MAX, Refused, RpcError, Seen, dropped, file_name,
                   no_answer, number, serial_of)
from .words import T

log = logging.getLogger(__name__)

PORT = 3030
FIND_PORT, FIND = 3000, b"M99999"
# How long the printer has to say its board id by itself, once connected
WHO_WAIT = 2.
WHO_ANSWER = 4.             # ...and to answer who it is
STATUS, ATTRIBUTES, PRINT_RECORD = 0, 1, 321
# The light: this command changes whatever is named in it (NOTICE.md)
CHANGE = 403
LIGHT_TIMEOUT = 2.
# A status this new is as good as one asked for (seconds)
LIGHT_FRESH = .3
# The camera on or off, for everybody. Asked again only after so long, when
# no picture came of it
CAMERA = 386
CAMERA_TIMEOUT, CAMERA_AGAIN = 2., 60.
# Asked for a status when none came for this long (seconds): printing, not
POLL, POLL_IDLE = 4., 10.
PING_EVERY = 20.            # (silent for 60 s, it is disconnected)
QUIET = 45.                 # nothing heard: the connection is dead
ASK_TIMEOUT = 6.
MESSAGE_MAX = 4 * 1024 * 1024
TOO_MANY_WAIT = 60.


def ask_board(host: str, timeout: float = 1., tries: int = 2) -> str:
    """The board id of the printer at `host`, asked over UDP (blocking); ""
    when it doesn't answer, as firmware 1.4.49 may not."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.connect((host, FIND_PORT))
            for _ in range(tries):
                try:
                    s.send(FIND)
                    d = json.loads(s.recv(8192))
                except (OSError, ValueError, RecursionError):
                    continue
                data = d.get("Data") if isinstance(d, dict) else None
                if isinstance(data, dict):
                    return serial_of(data.get("MainboardID"))
    except OSError:
        pass
    return ""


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
             "ping": "keeps the connection open",
             "UDP M99999": "which printer it is, where it didn't say so "
                           "by itself"}
    CHANGES = {"Cmd 403": "the light on or off, for a picture",
               "Cmd 386": "the camera switched on, when a picture is wanted "
                          "and it sends none"}

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self._ws: Any = None
        self._reader: Optional[asyncio.Task] = None
        self._answers: Dict[str, asyncio.Future] = {}
        self._first = asyncio.Event()
        self._who = asyncio.Event()
        self._board = ""
        self._board_known = asyncio.Event()
        self._status_at = 0.
        self._clock: Optional[float] = None     # the printer's, less ours
        self._state: Any = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._light_heard = asyncio.Event()     # a status with the light

    # ---- the connection --------------------------------------------------

    async def _connect(self) -> None:
        import aiohttp
        self._loop = asyncio.get_running_loop()
        where = f"[{self.host}]" if ":" in self.host else self.host
        self._looks.clear()
        self._first.clear()
        self._who.clear()
        self._board_known.clear()
        self._board, self._no_records = "", False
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
        await self._learn_board()
        if not self._who.is_set():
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
        self._connected()
        await self._take(await self._looks.get())

    async def _learn_board(self) -> None:
        """The board id, before anything is sent. A printer that is idle or
        prints says it by itself as one connects. One that is paused or
        stopped by an error doesn't, nor may an idle one with firmware
        1.4.49: asked over UDP, else it is the one this printer had, else the
        printer is asked as its own web page asks. Another printer's is
        refused."""
        try:
            await asyncio.wait_for(self._board_known.wait(), WHO_WAIT)
        except asyncio.TimeoutError:
            if self._ws.closed:
                raise RpcError(dropped())
            said = await asyncio.get_running_loop().run_in_executor(
                None, ask_board, self.host)
            self._board = self._board or said
        self._check_serial(self._board)
        if not (self._board or self.serial):
            await self._send(ATTRIBUTES)
            try:
                await asyncio.wait_for(self._who.wait(), WHO_ANSWER)
            except asyncio.TimeoutError:
                pass
            self._check_serial(self._board)
        if not (self._board or self.serial):
            raise RpcError(T("elegoo.connect.no_serial", "the printer "
                             "didn't say its serial number"))

    def _alive(self) -> bool:
        return self._ws is not None and not self._ws.closed and \
            time.monotonic() - self.heard <= QUIET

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
            self._looks.wake()

    def _message(self, text: str) -> None:
        if len(text) > 4 * RAW_MAX:
            return                  # (nothing of theirs is that long)
        d = parse(text)
        if d is None:
            if text.strip() == "pong":
                self.heard = time.monotonic()
            return
        status, attributes = part(d, "Status"), part(d, "Attributes")
        if status is not None:
            info = status.get("PrintInfo")
            info = info if isinstance(info, dict) else {}
            state = [str(x)[:200] for x in (
                status.get("CurrentStatus"), info.get("Status"),
                info.get("TaskId"), info.get("Filename"))]
            note, self._state = state != self._state, state
        else:
            state = None
            # (that a status was asked for is nothing new)
            note = not (isinstance(d.get("Data"), dict)
                        and d["Data"].get("Cmd") == STATUS)
        self._hear(d, note, len(text))
        data = d.get("Data")
        board = attributes.get("MainboardID") if attributes else ""
        self._board = serial_of(board) or self._board or serial_of(
            d.get("MainboardID")) or serial_of(
            data.get("MainboardID") if isinstance(data, dict) else "")
        if self._board:
            self._board_known.set()
        if attributes is not None:
            self.attributes = attributes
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
            raw = self._merged(status)
            if raw is None:
                return              # (far too long for a status)
            light = status.get("LightStatus")
            if isinstance(light, dict):
                self._light_says(light.get("SecondLight"))
                self._light_heard.set()
            self._looks.put(state, raw)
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
        """One of READS or CHANGES, never another."""
        if cmd not in (STATUS, ATTRIBUTES, PRINT_RECORD, CHANGE, CAMERA):
            raise ValueError(f"Cmd {cmd} is never sent")
        rid, board = uuid.uuid4().hex, self._board or self.serial
        if not board and cmd != ATTRIBUTES:
            raise RpcError(no_answer())     # (_learn_board)
        self._light_sent |= cmd == CHANGE
        await self._say(json.dumps({
            "Id": uuid.uuid4().hex, "Topic": f"sdcp/request/{board}",
            "Data": {"Cmd": cmd, "Data": data or {}, "RequestID": rid,
                     "MainboardID": board, "TimeStamp": int(time.time()),
                     "From": 0}}))
        return rid

    async def _change(self, cmd: int, data: Dict[str, Any], timeout: float
                      ) -> None:
        """One of CHANGES, done: raises when the printer refuses, a
        TimeoutError when it doesn't answer."""
        rid = await self._send(cmd, data)
        f = self._answers[rid] = asyncio.get_running_loop().create_future()
        try:
            got = await asyncio.wait_for(f, timeout)
        except asyncio.CancelledError:
            if f.cancelled():           # (hung up meanwhile: maybe over it)
                raise asyncio.TimeoutError() from None
            raise
        finally:
            self._answers.pop(rid, None)
        ack = number(got.get("Ack"), -1.) if isinstance(got, dict) else -1.
        if ack != 0:
            raise RpcError(f"the printer refused (Ack {ack:g})")

    # ---- the light's first time ------------------------------------------

    _light_sent = False
    # The firmware that did what Cmd 403 says; None: not read yet
    _light_known: Optional[str] = None

    async def set_light(self, name: str, want: Sequence[
            Tuple[float, float, float, float]]) -> None:
        """A command this printer's one program can't take ends the print
        with it. So the light's first one with each firmware is only sent
        while the printer says that it is idle; once that firmware has done
        it, in prints too (kept in light.json)."""
        known = self._light_tried()
        self._light_first()
        self._light_sent = False
        await super().set_light(name, want)
        if self._light_sent and not known and self.firmware:
            self._light_known = self.firmware
            try:
                os.makedirs(self.cache, exist_ok=True)
                with open(self._path("light.json") + ".part", "w",
                          encoding="utf-8") as f:
                    json.dump({"works": self.firmware}, f)
                os.replace(self._path("light.json") + ".part",
                           self._path("light.json"))
            except OSError as e:        # (tried once more after a restart)
                log.info("[pushraker] %s: light.json: %s", self.host, e)

    def _light_tried(self) -> bool:
        if self._light_known is None:
            self._light_known = self._light_read()
        return bool(self.firmware) and self._light_known == self.firmware

    def _light_first(self) -> None:
        """Raises where the light's command would be this firmware's first
        and the printer isn't idle: by what was followed, and by the newest
        status too (a print can begin while the light is asked after)."""
        if self._light_tried():
            return
        last, newest = self._last, look(self.raw)
        if not self.connected.is_set() or self.job is not None or \
                last is None or not last.idle or not newest.idle:
            raise RpcError("not tried with this firmware yet, which waits "
                           "until nothing prints")

    def _light_read(self) -> str:
        try:
            with open(self._path("light.json"), encoding="utf-8") as f:
                return str(json.load(f)["works"])
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    # ---- the light -------------------------------------------------------

    async def _light_asked(self) -> Optional[bool]:
        """Whether the light is on, as a status from now says."""
        self._light_heard.clear()
        await self._send(STATUS)
        await asyncio.wait_for(self._light_heard.wait(), LIGHT_TIMEOUT)
        return self._light_told[0]

    async def read_light(self, _name: str = "") -> Optional[bool]:
        """None: the printer reports no light."""
        told, at = self._light_told
        if told is None or time.monotonic() - at <= LIGHT_FRESH:
            return told
        return await self._light_asked()

    async def _switch_light(self, on: bool) -> None:
        """As the printer's own web page sends it, and only to a printer
        that reports this light. Some firmware (1.1.46) switches over
        whatever is asked for: sent only when the light isn't as wanted, and
        looked at again after it."""
        try:
            now = await self.read_light()
        except asyncio.TimeoutError:
            # (nothing was sent that could still switch it)
            raise RpcError("the printer didn't say whether its light is on"
                           ) from None
        if now is None:
            raise RpcError("the printer reports no light")
        if now == on:
            return
        self._light_first()     # (asked again: that took a moment)
        await self._change(CHANGE, {"LightStatus": {
            "SecondLight": on, "RgbLight": [0, 0, 0]}}, LIGHT_TIMEOUT)
        for wait in (0., .5):
            # (a status from before it can still be on its way)
            await asyncio.sleep(wait)
            if await self._light_asked() == on:
                return
        raise asyncio.TimeoutError("the light hasn't changed")

    # ---- the camera ------------------------------------------------------

    def wake_camera(self) -> None:
        """Off after a power cycle, and after somebody closed it on the
        printer's web page. On again, it is on for everybody; it is never
        switched off."""
        loop, now = self._loop, time.monotonic()
        if loop is None or not self.connected.is_set() or \
                now - self._camera_asked < CAMERA_AGAIN:
            return
        self._camera_asked = now
        try:
            asyncio.run_coroutine_threadsafe(self._change(
                CAMERA, {"Enable": 1}, CAMERA_TIMEOUT), loop
                ).result(CAMERA_TIMEOUT + 1.)
        except Exception as e:
            log.info("[pushraker] %s: the camera wasn't switched on: %s",
                     self.host, str(e) or type(e).__name__)

    # ---- a print's record ------------------------------------------------

    async def _record(self, task: str) -> Optional[Dict[str, Any]]:
        """The printer's record of a print; {}: it has none. None: no
        answer. That it is safe is known of the firmware that answers it
        (NOTICE.md): after no answer, it isn't asked again on this
        connection."""
        if not task or self._no_records:
            return None
        try:
            rid = await self._send(PRINT_RECORD, {"Id": [task]})
        except RpcError:
            return None
        f = self._answers[rid] = asyncio.get_running_loop().create_future()
        try:
            got = await asyncio.wait_for(f, ASK_TIMEOUT)
        except asyncio.TimeoutError:
            self._no_records = True
            log.info("[pushraker] %s: no answer to Cmd %d: not asked again "
                     "on this connection", self.host, PRINT_RECORD)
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
