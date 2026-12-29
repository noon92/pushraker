# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A Marlin printer through OctoPrint, which holds its serial port
(OctoPrint 1.4 and newer; checked on 1.11.8 and 2.0.3).

  GET /api/version, POST /api/login (passive)   the key, and a session for
                                                the push socket
  /sockjs/websocket   "history" and "current" (state, job, progress,
                      temperatures, the terminal's lines), "event"
                      (PrintStarted, PrintDone, Error...). Not what
                      OctoPrint's plugins say
  GET /api/settings   the webcam's addresses, which plugins there are
  GET /api/files/...  how a file's last print ended; its G-code

The key needs to read only: a user in OctoPrint's "Read-only Access" group
is enough. Nothing but these is asked, and nothing is ever sent to the
printer. (What M115 answers is seen when OctoPrint itself asks, as it
connects: a diagnostics file needs Disconnect and Connect pressed there.)

What tells how a print ended is OctoPrint's event; for one that ended
unseen, its record of the file's last print. OctoPrint keeps no record of a
print it was stopped in the middle of: one with neither record nor end is
told as an error, never as complete."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

try:
    from pushraker import webclient
except ImportError:
    # (back to 0.5.0b3 or older without internet: this connector stays)
    import aiohttp as webclient  # type: ignore

from .base import (CONNECT_TIMEOUT, FILE_MAX, RECONNECT_MAX, Job, MarlinBase,
                   RpcError, job_name, not_known, number, unnamed, why)
from .lines import clean, explain
from .words import T, in_english

log = logging.getLogger(__name__)

ANSWER_MAX = 8 * 1024 * 1024        # any one JSON answer
MESSAGE_MAX = 4 * 1024 * 1024       # a message of the push socket
QUIET = 90.             # nothing heard this long: connected again
# "busy: paused for user" is said every 2 seconds while the printer waits;
# it goes on once that long nothing was said
WAIT_OVER = 8.
# The clocks of the two machines, and OctoPrint's whole seconds
CLOCK_SLACK = 3.
# A print that began isn't seen running at once (seconds), and a pause is
# told without a reason after this long
START_WAIT = 15.
# A print without a name of its file: told without one after this long
NAME_WAIT = 5.
# OctoPrint's mark for a print's start is this near to its event (seconds)
MARK_NEAR = 5.
# Found in the middle of a print: how long its file may take, whose layers
# tell which ones are over already (seconds)
FILE_WAIT = 25.
PAUSE_WAIT = 10.
# A print cancelled by nobody: its end waits this long for word that the
# printer restarted (seconds), which counts when it came this near to it
CANCEL_HOLD = 1.
RESET_NEAR = 10.
RX_NUMBERS = re.compile(r"(0x[0-9a-f]*|\d+)(\.(0x[0-9a-f]*|\d+))*\.?")
# An error is said again within this long of the print it ended (seconds)
ERROR_AGAIN = 15.
# OctoPrint connected to the printer again: how long until it has found a
# print from the SD card that goes on (seconds)
SD_WAIT = 20.
# A line of its terminal: ">>> M105", "<<< ok" (2.0), "Send: ", "Recv: "
# ...and those that say nothing by themselves, hundreds a minute
RX_DULL = re.compile(r"^(Recv|<<<|Send|>>>):? ?(N\d+ )?(G[0-3] |ok\s*$|"
                     r"ok T:| *T:|X:|M105|wait\s*$|"
                     r"echo:busy: processing)")
RX_LINE = re.compile(r"^(Recv|<<<|Send|>>>):? ?(.*)$", re.S)


def base_url(url: str) -> str:
    """octoprint://host:port/path (or http, https) -> its http address."""
    u = url.strip().rstrip("/")
    u = re.sub(r"^octoprint://", "http://", u)
    u = re.sub(r"^octoprints://", "https://", u)
    return u if re.match(r"^https?://", u) else "http://" + u


class OctoPrintClient(MarlinBase):
    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.base = base_url(self.url)
        self.server = ""            # OctoPrint's version
        self.user = ""              # (never shown: diagnostics removes it)
        self.permissions: List[str] = []
        self.plugins: List[str] = []
        # OctoPrint's settings as read last (only diagnostics.py's choice of
        # them leaves this computer)
        self.settings_seen: Dict[str, Any] = {}
        self.cur: Dict[str, Any] = {}       # the last "current", merged
        self._offset = 0.           # OctoPrint's clock minus this one's
        self._error = ""            # the last Error event's text
        # The printer's error for which OctoPrint cancels the print: said
        # with PrintCancelling only
        self._cancel_error = ""
        # A print the printer restarted in is cancelled by OctoPrint itself:
        # when the printer was last seen to restart, and the end of a print
        # nobody cancelled, not told until that is known (CANCEL_HOLD)
        self._reset_at = float("-inf")
        self._held: Optional[asyncio.TimerHandle] = None
        self._why_user = False      # paused by somebody in OctoPrint
        # A "current" can be older than the event before it: whether the
        # print that began was seen running, whether the one that ended
        # was seen gone, and since when it failed with no reason given
        self._begun_at = 0.
        self._gone = True
        self._joining = False       # found running as it connected
        self._failed = False
        self._pausing = 0.          # since when it is about to pause
        self._waited = 0.           # "paused for user" last said
        self._waited_at: Optional[int] = None
        self._heard = 0.
        self._rejoined = True
        # A print from the printer's own SD card, before OctoPrint was
        # away: until when it may turn up again
        self._sd_wait = 0.
        self._nameless = 0.         # running, its file not named: since
        self._cams: Optional[List[Dict[str, Any]]] = None

    # ---- OctoPrint's API --------------------------------------------------

    def headers(self) -> Dict[str, str]:
        return {"X-Api-Key": self.api_key} if self.api_key else {}

    async def get(self, path: str, body: Any = None) -> Tuple[int, Any]:
        """(status, JSON): a GET, or a POST with `body`. A redirect isn't
        followed: the key would go with it."""
        async with self.session.request(
                "GET" if body is None else "POST", self.base + path,
                headers=self.headers(), json=body, allow_redirects=False,
                timeout=webclient.ClientTimeout(total=CONNECT_TIMEOUT)) as r:
            data = b""
            async for chunk in r.content.iter_chunked(65536):
                data += chunk
                if len(data) > ANSWER_MAX:
                    raise RpcError(f"{path}: too big an answer")
            try:
                return r.status, json.loads(data) if data else None
            except ValueError:
                return r.status, None

    async def _sign_in(self) -> Dict[str, Any]:
        """The key checked; the session the push socket asks for."""
        if not self.api_key:
            raise RpcError(T("marlin.octo.no_key", "OctoPrint's API key is "
                             "needed"))
        status, v = await self.get("/api/version")
        if status in (401, 403):
            raise RpcError(T("marlin.octo.key", "OctoPrint doesn't accept "
                             "the API key"))
        if status in (502, 503, 504):
            raise RpcError(T("marlin.octo.starting", "OctoPrint is "
                             "starting"))
        # (Moonraker answers slicers as an OctoPrint would)
        if status != 200 or not isinstance(v, dict) or "server" not in v \
                or "moonraker" in str(v.get("text")).lower():
            raise RpcError(T("marlin.octo.other", "What answers at this "
                             "address isn't OctoPrint"))
        self.server = clean(v.get("server"), 40)
        status, me = await self.get("/api/login", {"passive": True})
        if status != 200 or not isinstance(me, dict) or \
                not me.get("session"):
            raise RpcError(T("marlin.octo.key", "OctoPrint doesn't accept "
                             "the API key"))
        self.user = str(me.get("name") or "")
        # What the key may do: OctoPrint's names of its permissions
        status, who = await self.get("/api/currentuser")
        may = who.get("permissions") if status == 200 and \
            isinstance(who, dict) else None
        self.permissions = sorted(clean(x, 60) for x in may or []
                                  if isinstance(x, str))[:200]
        return me

    # ---- the connection --------------------------------------------------

    async def _run(self) -> None:
        if re.match(r"(?!https?:|octoprints?:)\w+://", self.url):
            # (a printer added by a test version, at its Wi-Fi module)
            self.last_error = T(
                "marlin.octo.only", "Printers that run Marlin are only "
                "reached through OctoPrint: remove this printer and add "
                "OctoPrint")
            return
        delay = 1.
        while not self._closing:
            began = time.monotonic()
            try:
                await self._session_run()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = str(e) if isinstance(e, RpcError) \
                    else why(e)
                log.info("[pushraker] %s: %s", self.host, in_english(
                    e if isinstance(e, RpcError) else why(e)))
            finally:
                self._rejoined = True
                # A cancelled print's end still held: told while there is
                # a connection to tell it over. Pushraker stopping: left
                # running, and its next start finds out how it ended
                if self._closing and self._held is not None:
                    self._held.cancel()
                    self._held = None
                self._cancel_told()
                await self._down()
            if self._closing:
                break
            if time.monotonic() - began > 60.:
                delay = 1.
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def _session_run(self) -> None:
        me = await self._sign_in()
        await self._read_settings()
        await self._listen(me)

    async def _listen(self, me: Dict[str, Any]) -> None:
        """The push socket, until it is lost."""
        ws_url = re.sub(r"^http", "ws", self.base) + "/sockjs/websocket"
        try:
            ws = await asyncio.wait_for(self.session.ws_connect(
                ws_url, heartbeat=30, max_msg_size=MESSAGE_MAX),
                CONNECT_TIMEOUT)
        except webclient.WSServerHandshakeError as e:
            if 300 <= e.status < 400:
                # (a redirect is never followed: the login would go with it)
                raise RpcError(T("marlin.octo.other", "What answers at this "
                                 "address isn't OctoPrint"))
            raise
        try:
            if getattr(getattr(ws, "_response", None), "history", None):
                # (aiohttp follows it all the same)
                raise RpcError(T("marlin.octo.other", "What answers at this "
                                 "address isn't OctoPrint"))
            await ws.send_json({"auth": f"{me['name']}:{me['session']}"})
            # (one message a second at most, half of what a browser gets)
            await ws.send_json({"throttle": 2})
            await ws.send_json({"subscribe": {
                "state": {"logs": True, "messages": False},
                "events": True, "plugins": False}})
            while True:
                m = await asyncio.wait_for(ws.receive(), QUIET)
                if m.type != webclient.WSMsgType.TEXT:
                    raise RpcError(T("marlin.why.lost", "Connection lost"))
                try:
                    data = json.loads(m.data)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    await self._message(data)
        except asyncio.TimeoutError:
            raise RpcError(T("marlin.why.lost", "Connection lost"))
        finally:
            await ws.close()

    async def _message(self, data: Dict[str, Any]) -> None:
        for kind, what in data.items():
            self._tap("octoprint", {kind: self._private(kind, what)})
            if kind == "reauthRequired":
                raise RpcError(T("marlin.octo.key", "OctoPrint doesn't "
                                 "accept the API key"))
            if not isinstance(what, dict):
                continue
            if kind == "connected":
                self.server = clean(what.get("version"), 40) or self.server
            elif kind in ("history", "current"):
                await self._current(what, kind == "history")
            elif kind == "event":
                payload = what.get("payload")
                self._event(str(what.get("type") or ""),
                            payload if isinstance(payload, dict) else {})

    @staticmethod
    def _private(kind: str, what: Any) -> Any:
        """A message for the recording, without what is private in it or
        says nothing: the "connected" one's configuration, the files'
        owners, the addresses of others who are signed in."""
        if not isinstance(what, dict):
            return what
        if kind == "connected":
            return {k: what.get(k) for k in ("version", "safe_mode")}
        if kind == "event" and re.match(r"(Client|User)", str(
                what.get("type"))):
            return {"type": what.get("type")}

        def strip(v: Any) -> Any:
            if isinstance(v, dict):
                return {k: strip(x) for k, x in v.items() if k not in (
                    "user", "owner", "remoteAddress", "username")}
            return [strip(x) for x in v] if isinstance(v, list) else v
        return strip(what)

    # ---- state -------------------------------------------------------------

    async def _current(self, cur: Dict[str, Any], history: bool) -> None:
        self._heard = time.monotonic()
        for k, v in cur.items():
            if k in ("progress", "job", "markings", "state"):
                self.cur[k] = v
        if number(cur.get("serverTime")):
            self._offset = number(cur["serverTime"]) - time.time()
        self._lines(cur.get("logs"), history)
        if not history:
            self._cancel_told()     # (its lines say whether it restarted)
        self._temps(cur.get("temps"))
        st = cur.get("state")
        st = st if isinstance(st, dict) else {}
        flags = st.get("flags")
        flags = flags if isinstance(flags, dict) else {}
        text = str(st.get("text") or "")
        self.operational = bool(flags.get("operational")) and \
            not flags.get("closedOrError")
        if self._rejoined:
            self._rejoined = False
            await self._rejoin(flags, text)
            await self._up()
            return
        self._track(flags, text, str(st.get("error") or ""))
        self._follow_printer()
        self._changed()

    def _lines(self, logs: Any, history: bool) -> None:
        """The terminal's lines: what the printer says, and M600 sent to
        it. In "history" they are old: only what identifies the printer."""
        for raw in logs if isinstance(logs, list) else []:
            text = str(raw)[:600]
            if not RX_DULL.match(text) and not (history and self.recent):
                self.recent.append((round(time.time(), 1), text))
            m = RX_LINE.match(text)
            if not m:
                continue
            sent, line = m.group(1) in ("Send", ">>>"), m.group(2)
            if not sent and not history and line.strip() == "start" \
                    and self.job is not None:
                self._reset_at = time.monotonic()
            if sent:
                if not history and re.match(r"(N\d+ )?M600\b", line):
                    self.fw.why = self.fw.why if self.fw.why[0] == "runout" \
                        else ("filament_change", "")
                continue
            if history:
                if "FIRMWARE_NAME:" in line or line.startswith("Cap:"):
                    self.fw.line(line)
                continue
            waited = "paused for" in line and "busy:" in line
            if self.fw.line(line):
                self._waited_at = None
            if waited:
                self._waited = time.monotonic()
                if self._waited_at is None:
                    self._waited_at = self._filepos()

    def _filepos(self) -> int:
        p = self.cur.get("progress")
        return int(number((p or {}).get("filepos"))) \
            if isinstance(p, dict) else 0

    def _temps(self, temps: Any) -> None:
        last = temps[-1] if isinstance(temps, list) and temps else None
        if not isinstance(last, dict):
            return
        out: Dict[str, Tuple[float, Optional[float]]] = {}
        for key, name in [("bed", "B"), ("chamber", "C")] + [
                (f"tool{n}", f"T{n}") for n in range(8)]:
            v = last.get(key)
            if isinstance(v, dict) and v.get("actual") is not None:
                out[name] = (number(v["actual"]), number(v.get("target")))
        if out:
            self.fw.temps = out
            self._seen_temps()

    @staticmethod
    def _active(flags: Dict[str, Any], text: str) -> bool:
        return not flags.get("cancelling") and (any(flags.get(k) for k in (
            "printing", "paused", "pausing", "resuming", "finishing"))
            or text.startswith("Starting"))

    def _file_now(self) -> Tuple[str, str, bool]:
        """The file selected: its name ("": none), where it is, and whether
        it can be asked for."""
        job = self.cur.get("job")
        f = job.get("file") if isinstance(job, dict) else None
        f = f if isinstance(f, dict) else {}
        name, known = job_name(f.get("path") or f.get("name"))
        return name, str(f.get("origin") or "local"), known

    def _mark(self) -> Optional[float]:
        """When OctoPrint says that its last print began (its temperature
        chart's mark; from 1.9 on)."""
        out = None
        marks = self.cur.get("markings")
        for m in marks if isinstance(marks, list) else []:
            if isinstance(m, dict) and m.get("type") == "print":
                out = number(m.get("time")) or out
        return out

    def _track(self, flags: Dict[str, Any], text: str, error: str) -> None:
        """One "current" while connected."""
        job, active = self.job, self._active(flags, text)
        if job is None:
            self._gone = self._gone or not active
            self._nameless = self._nameless if active else 0.
            if active and self._gone:
                # (PrintStarted wasn't seen, or came without its file)
                self._joined(whole=text.startswith("Starting"))
                job = self.job
            if job is None:
                return
        elif self._failed:
            self._over("error", self._explained(error or self._error))
            return
        elif not active and not flags.get("cancelling"):
            if self._begun_at and time.monotonic() - self._begun_at < \
                    START_WAIT:
                return
            if job.origin == "sdcard" and self._sd_wait:
                if not self.operational or \
                        time.monotonic() < self._sd_wait:
                    return
                self._over("error", not_known(), seen=False)
                return
            # Its end came with no event of its own: gone with the
            # printer's connection, or not known
            self._over("error", self._explained(error or self._error)
                       or not_known())
            return
        elif flags.get("cancelling"):
            return              # (PrintCancelled says it)
        self._sd_wait = self._begun_at = 0.
        self._progress(job)
        paused = bool(flags.get("paused"))
        if flags.get("pausing"):
            # Who or what pauses it is said a moment later
            self._pausing = self._pausing or time.monotonic()
            paused = self._why_user or self.fw.why != ("", "") or \
                time.monotonic() - self._pausing > PAUSE_WAIT
        else:
            self._pausing = 0.
        if not paused and self._waited_at is not None:
            # The printer waits for somebody and OctoPrint doesn't know:
            # a filament change of a firmware without host actions
            over = time.monotonic() - self._waited > WAIT_OVER
            if over or flags.get("resuming"):
                self._waited_at, self.fw.waiting = None, False
            else:
                paused = True
        if paused:
            if self._why_user:
                self.fw._because("octoprint")
            job.state = "paused"
        else:
            if job.state == "paused":
                self.fw.why, self._why_user = ("", ""), False
                self._waited_at = None
            job.state = "printing"

    def _over(self, status: str, error: str = "", seen: bool = True) -> None:
        """The print ended: what is still said of it as running is old."""
        self._gone = self._failed = False
        self._begun_at = 0.
        self._finish(status, error, seen=seen)

    def _joined(self, whole: bool = False,
                start: Optional[float] = None) -> None:
        """A print found running."""
        path, origin, known = self._file_now()
        if not path:
            now = time.monotonic()
            self._nameless = self._nameless or now
            if now - self._nameless < NAME_WAIT:
                return              # (it comes a moment later)
            path, known = unnamed(), False
        self._nameless = 0.
        p = self.cur.get("progress")
        took = number(p.get("printTime")) if isinstance(p, dict) else 0.
        # (one that began just now: the mark is still the last print's)
        mark = self._mark() if self._joining else None
        job = Job(path, origin, start if start is not None else
                  mark - self._offset if mark else time.time() - took)
        job.mark, job.whole, job.known = mark, True, known
        self._begin(job)

    def _progress(self, job: Job) -> None:
        p = self.cur.get("progress")
        if not isinstance(p, dict) or self._file_now()[0] != job.filename \
                and job.filename != unnamed():
            return
        if p.get("completion") is not None:
            job.progress(number(p["completion"]) / 100.)
        if p.get("filepos") is not None:
            job.filepos = max(0, int(number(p["filepos"])))
        if p.get("printTime") is not None:
            job.printed = max(job.printed, number(p["printTime"]))
        job.left = number(p["printTimeLeft"]) \
            if p.get("printTimeLeft") is not None else None
        job.left_from = clean(p.get("printTimeLeftOrigin") or "", 30)
        if job.mark is None:
            # (the last print's mark is still there for a moment)
            mark = self._mark()
            if mark and abs(mark - self._offset - job.start) < MARK_NEAR:
                job.mark = mark

    def _explained(self, text: str) -> str:
        """OctoPrint's or the printer's error, for people."""
        low = text.lower()
        if "serialexception" in low or "serialtimeout" in low or \
                "device disconnected" in low or "oserror" in low:
            return T("marlin.octo.serial", "OctoPrint lost its connection to "
                     "the printer (the USB cable, or the printer switched "
                     "off).")
        if "timeout" in low and "consecutive" in low or low == "timeout":
            return T("marlin.octo.timeout", "The printer stopped answering "
                     "OctoPrint.")
        return explain(text) if text else ""

    def _event(self, kind: str, p: Dict[str, Any]) -> None:
        """What OctoPrint says happened. A pause is told at the next
        "current", which has the lines that say why."""
        if kind.startswith(("Print", "Error", "Connect", "Disconnect",
                            "Filament", "Command", "Firmware")):
            self.recent.append((round(time.time(), 1), {
                "event": kind, "payload": self._private("event", {
                    "payload": {k: v for k, v in p.items()
                                if k != "logs"}})["payload"]}))
        if kind == "PrintStarted":
            self._cancel_told()
            path, known = job_name(p.get("path") or p.get("name"))
            path = path or unnamed()
            job = self.job
            if job is not None and job.filename == path and \
                    time.time() - job.start < START_WAIT:
                # The "current" that has it running came first: the same
                # print, by the id it was told with
                self._failed, self._begun_at = False, time.monotonic()
            else:
                self._error = self._cancel_error = ""
                job = Job(path, str(p.get("origin") or "local"))
                job.known = known
                self._waited_at, self._why_user = None, False
                self._failed, self._begun_at = False, time.monotonic()
                self._begin(job)
        elif kind == "PrintDone":
            self._took(p)
            self._over("completed")
        elif kind == "PrintCancelling":
            self._cancel_error = clean(p.get("firmwareError") or "", 300)
        elif kind == "PrintCancelled":
            self._took(p)
            fw = str(p.get("firmwareError") or "") or self._cancel_error
            self._cancel_error = ""
            if fw:
                self._over("error", self._explained(fw))
            else:
                self._cancelled(p)
        elif kind == "PrinterReset":
            if self.job is not None:    # (not one of before the print)
                self._reset_at = time.monotonic()
            self._cancel_told()
        elif kind == "PrintFailed":
            self._took(p)
            if p.get("reason") == "cancelled":
                self._cancelled(p)
            elif self.job is not None:
                said = str(p.get("error") or "")
                if said in ("", "unknown"):
                    said = self._error
                if said:
                    self._over("error", self._explained(said))
                else:
                    self._failed = True     # (the next "current" says why)
        elif kind == "Error":
            said = clean(p.get("error") or "", 300)
            # (its print's end comes next, with PrintFailed)
            self._error = said
            last = self.jobs[-1] if self.jobs else None
            just = last is not None and last.status == "error" and \
                time.time() - (last.end or 0.) < ERROR_AGAIN
            if self.job is None and said and not just and str(
                    p.get("reason") or "firmware") == "firmware":
                self._fault(said)
        elif kind == "PrintPaused":
            self._why_user = bool(p.get("user"))
        elif kind == "PrintResumed":
            self._why_user, self._waited_at = False, None
        elif kind == "FilamentChange":
            if self.fw.why[0] != "runout":
                self.fw.why = ("filament_change", "")
        elif kind == "CommandSuppressed":
            # M0 and M1, which OctoPrint pauses for itself, with the
            # message the slicer or the user wrote behind it
            m = re.match(r"M[01]\s+(?:[SP]\d+\s*)*(\S.*)",
                         str(p.get("command") or ""))
            if m and self.fw.why[0] != "runout":
                self.fw.why = ("prompt", clean(m.group(1)))
        elif kind == "FirmwareData":
            data = p.get("data")
            if isinstance(data, dict):
                self.fw.m115 = {clean(k, 40): clean(v) for k, v in
                                list(data.items())[:20]}

    def _cancelled(self, p: Dict[str, Any]) -> None:
        """Cancelled: by somebody, or by OctoPrint because the printer
        restarted (its events say "cancelled" for both). With nobody named
        it is told once the next "current" or PrinterReset has come, which
        say that it restarted: CANCEL_HOLD at most."""
        if self.job is None or self._held is not None:
            return
        if p.get("user"):
            self._over("cancelled")
        elif self._restarted():
            self._cancel_told(True)
        else:
            self._held = asyncio.get_running_loop().call_later(
                CANCEL_HOLD, self._cancel_told)

    def _restarted(self) -> bool:
        return time.monotonic() - self._reset_at < RESET_NEAR

    def _cancel_told(self, now: bool = False) -> None:
        """The held end of a cancelled print (`now`: one not held)."""
        held, self._held = self._held, None
        if held is not None:
            held.cancel()
        elif not now:
            return
        if self._restarted():
            self._over("error", T(
                "marlin.octo.reset", "The printer restarted during the "
                "print."))
        else:
            self._over("cancelled")

    def _took(self, p: Dict[str, Any]) -> None:
        job = self.job
        if job is not None and number(p.get("time")) > 0:
            job.printed = number(p["time"])

    # ---- a print and the time nobody watched -------------------------------

    async def _rejoin(self, flags: Dict[str, Any], text: str) -> None:
        """Connected (again, or for the first time since Pushraker
        started): is the print followed before still there, and if not,
        how did it end?"""
        self._waited_at, self._gone, self._failed = None, True, False
        self._begun_at = 0.
        job, active = self.job, self._active(flags, text)
        path, _o, _k = self._file_now()
        path = path or unnamed()
        self._news = job is not None
        if job is not None:
            last = await self._last_print(job)
            ended = bool(last) and \
                number(last.get("date")) - self._offset > \
                job.start - CLOCK_SLACK
            mark = self._mark()
            other = active and (path != job.filename or ended or bool(
                mark and job.mark and abs(mark - job.mark) > 1.))
            if active and not other:
                log.info("[pushraker] %s: the same print goes on", self.host)
            elif ended and last is not None:
                self._ended_unseen(job, last)
            elif job.origin == "sdcard" and not active:
                # Printed by the printer itself: it can go on without
                # OctoPrint, which finds that out once it is connected
                self._sd_wait = time.monotonic() + SD_WAIT
            elif job.origin == "sdcard" or last == {}:
                job.over("error", not_known(), end=time.time(), seen=False)
            else:
                job.over("error", T(
                    "marlin.octo.restarted", "OctoPrint was restarted or "
                    "switched off during the print."), end=time.time(),
                    seen=False)
                job.whole = False
            self._keep(True)
        if active:
            if self.job is None:
                self._joining = True
                self._joined()
                self._joining = False
            if self.job is not None:
                self._track(flags, text, "")
            if self.job is not None and self.job.origin != "sdcard":
                try:
                    await asyncio.wait_for(self._file(self.job.filename),
                                           FILE_WAIT)
                except asyncio.TimeoutError:
                    # (a layer that is long past isn't told as new)
                    self.job.layers_off = self.job.layer is None

    def _ended_unseen(self, job: Job, last: Dict[str, Any]) -> None:
        end = min(time.time(), number(last.get("date")) - self._offset)
        good = last.get("success") is True
        if good and number(last.get("printTime")) > 0:
            job.printed = number(last["printTime"])
        else:
            job.whole = False
        # (a failure's record doesn't say which: with the file still
        # selected it was cancelled, after an error OctoPrint lets it go)
        cancelled = self._file_now()[0] == job.filename and self.operational
        job.over("completed" if good else "cancelled" if cancelled
                 else "error", "" if good or cancelled else T(
                     "marlin.octo.failed", "The print failed. OctoPrint's "
                     "log says why."), end=end)

    async def _last_print(self, job: Job) -> Optional[Dict[str, Any]]:
        """OctoPrint's record of how the file's last print ended; {}: the
        file is gone, and its record with it."""
        if job.origin == "sdcard" or not job.known:
            return None
        try:
            status, f = await self.get(
                f"/api/files/{urllib.parse.quote(job.origin, safe='')}/"
                + urllib.parse.quote(job.filename))
        except Exception as e:
            log.info("[pushraker] %s: how the last print ended: %s",
                     self.host, type(e).__name__)
            raise
        if status == 404:
            return {}
        prints = f.get("prints") if status == 200 and isinstance(f, dict) \
            else None
        last = prints.get("last") if isinstance(prints, dict) else None
        return last if isinstance(last, dict) else None

    # ---- the file, the webcam, OctoPrint's settings ----------------------

    async def _fetch(self, name: str, origin: str, dest: str) -> bool:
        if origin == "sdcard":
            return False        # (it can't be read from there)
        path = f"/downloads/files/{urllib.parse.quote(origin, safe='')}/" + \
            urllib.parse.quote(name)
        loop = asyncio.get_event_loop()
        size = 0
        async with self.session.get(
                self.base + path, headers=self.headers(),
                allow_redirects=False, timeout=webclient.ClientTimeout(
                    total=None, sock_read=30, sock_connect=20)) as r:
            if r.status != 200:
                log.info("[pushraker] %s: the print's file: HTTP %d",
                         self.host, r.status)
                return False
            with open(dest + ".part", "wb") as out:
                async for chunk in r.content.iter_chunked(262144):
                    size += len(chunk)
                    if size > FILE_MAX:
                        return False
                    await loop.run_in_executor(None, out.write, chunk)
        os.replace(dest + ".part", dest)
        return True

    async def _read_settings(self) -> None:
        """The webcams and which plugins there are. A key that may not
        read the settings: neither."""
        try:
            status, s = await self.get("/api/settings")
        except Exception:
            return
        if status != 200 or not isinstance(s, dict):
            return
        plugins = s.get("plugins")
        self.plugins = sorted(clean(k, 60) for k in plugins)[:300] \
            if isinstance(plugins, dict) else []
        self._cams = cameras(s.get("webcam"), self.base)
        self.settings_seen = s

    async def _webcams(self) -> List[Dict[str, Any]]:
        out = []
        for cam in self._cams or []:
            found = cam["snapshots"][0] if cam["snapshots"] else ""
            for url in cam["snapshots"]:
                if await self._is_picture(url):
                    found = url
                    break
            out.append({"name": cam["name"], "enabled": True,
                        "service": "mjpegstreamer", "snapshot_url": found,
                        "stream_url": cam["stream"], **cam["turn"]})
        return out

    async def _is_picture(self, url: str) -> bool:
        """Whether a picture comes from there: OctoPrint's snapshot
        address is often one only its own machine reaches."""
        try:
            async with self.session.get(
                    url, allow_redirects=False,
                    timeout=webclient.ClientTimeout(total=5)) as r:
                return r.status == 200 and (await r.content.read(3)
                                            ).startswith(b"\xff\xd8")
        except Exception:
            return False

    def _web(self) -> str:
        """OctoPrint's page, as Printer.web_page has it."""
        u = urllib.parse.urlsplit(self.base)
        return f"{u.scheme}://{{host}}" + (f":{u.port}" if u.port else "") \
            + u.path + "/"

    def _details(self) -> Dict[str, Any]:
        st = self.cur.get("state")
        return {"octoprint": self.server, "web": self._web(),
                "state": clean(st.get("text"), 80)
                if isinstance(st, dict) else ""}


def cameras(webcam: Any, base: str) -> List[Dict[str, Any]]:
    """OctoPrint's webcams: [{"name", "stream", "snapshots": addresses to
    try, the likeliest first}]. The addresses are OctoPrint's to say, so
    they are checked: http and https, and none on this machine."""
    if not isinstance(webcam, dict) or webcam.get("webcamEnabled") is False:
        return []
    found = []
    many = webcam.get("webcams")
    for c in many[:8] if isinstance(many, list) else []:
        if isinstance(c, dict):
            compat = c.get("compat")
            compat = compat if isinstance(compat, dict) else {}
            found.append((clean(c.get("displayName") or c.get("name") or "",
                                40), compat.get("snapshot"),
                          compat.get("stream"), c))
    if not any(s or t for _n, s, t, _c in found):
        found = [("", webcam.get("snapshotUrl"), webcam.get("streamUrl"),
                  webcam)]
    out: List[Dict[str, Any]] = []
    for name, snapshot, stream, cam in found:
        shot, live = address(snapshot, base), address(stream, base)
        shots = [shot] if shot else []
        # Its snapshot address is often http://127.0.0.1:8080/..., closed
        # to other machines; the stream's own server gives pictures too
        if live and "action=stream" in live:
            shots.append(live.replace("action=stream", "action=snapshot"))
        if not shots and not live:
            continue
        name = name if name and name != "Classic Webcam" else "Webcam"
        n, plain = 2, name
        while any(c["name"] == name for c in out):
            name, n = f"{plain} {n}", n + 1
        out.append({"name": name, "stream": live,
                    "snapshots": list(dict.fromkeys(shots)),
                    "turn": turning(cam)})
    return out


def turning(cam: Dict[str, Any]) -> Dict[str, Any]:
    """How OctoPrint shows a webcam, in Moonraker's words. OctoPrint flips
    it, then turns it a quarter anticlockwise; Moonraker's is a turn
    clockwise, then the flips."""
    flips = [cam.get(k) is True for k in ("flipH", "flipV")]
    return {"flip_horizontal": flips[0], "flip_vertical": flips[1],
            "rotation": 0 if cam.get("rotate90") is not True else
            90 if flips[0] != flips[1] else 270}


def address(url: Any, base: str) -> str:
    """A webcam's address as this machine reaches it: a relative one is
    OctoPrint's own, one on "localhost" is OctoPrint's machine. "" for one
    that isn't a webcam's (another scheme, a link-local address)."""
    u = str(url or "").strip()
    if not u or len(u) > 1000 or not u.isprintable():
        return ""
    try:
        full = urllib.parse.urljoin(base + "/", u)
        p, home = urllib.parse.urlsplit(full), urllib.parse.urlsplit(base)
        host = (p.hostname or "").lower()
        port = p.port
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not host:
        return ""
    try:
        ip = ipaddress.ip_address(host)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        local = ip.is_loopback or ip.is_unspecified
        if not local and (ip.is_link_local or ip.is_multicast
                          or ip.is_reserved):
            return ""
    except ValueError:
        # ("127.1", "2130706433" and "0x7f.1" are 127.0.0.1 to the system)
        if RX_NUMBERS.fullmatch(host):
            return ""
        local = host.rstrip(".") == "localhost" or \
            host.rstrip(".").endswith(".localhost")
    if not local:
        return full
    name = home.hostname or ""
    name = f"[{name}]" if ":" in name else name
    login = p.netloc.rpartition("@")[0]
    return urllib.parse.urlunsplit(p._replace(
        netloc=(login + "@" if login else "") + name
        + (f":{port}" if port else "")))
