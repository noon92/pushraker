# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Centauri Carbon 2 and the Centauri 2: the printer runs an MQTT
broker (1883, not encrypted), and its LAN Only mode has to be on
(NOTICE.md has the sources).

  login      user "elegoo", the printer's access code as the password
  register   a client says its name and is let in, or not: the printer
             takes about four. Pushraker has one, and waits a minute when
             it is told there are too many
  PING       every 10 s, or the printer forgets the client
  requests   {"id", "method", "params"}, never two within 2 seconds (a
             PING counts as one): after three quick ones the printer
             answers nobody for a while. Only those in READS are sent,
             none of which changes anything, and the light's (CHANGES)
             where somebody chose Turn on light for pictures
  status     one whole (method 1002), then only what changed (6000)"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import random
import re
import socket
import threading
import time
from typing import Any, Dict, List, Optional

from . import codes
from .base import (CHAMBER, CONNECT_TIMEOUT, THUMB_MAX, ElegooBase, Job,
                   RAW_MAX, SEEN, Refused, RpcError, Seen, answer, dropped,
                   file_name, no_answer, number, serial_of)
from .words import T

log = logging.getLogger(__name__)

PORT = 1883
USER = "elegoo"
FIND_PORT = 52700
FIND = b'{"id": 0, "method": 7000}'
ATTRIBUTES, STATUS, PRINT_LIST = 1001, 1002, 1036
FILE_PICTURE, FILE_DETAIL, CANVAS = 1045, 1046, 2005
SET_LIGHT = 1029
LIGHT_TIMEOUT = 2.
# The light's command is sent within this, or not at all: a picture waits
# for it
LIGHT_TURN = 4.
PUSHED, PUSHED_ATTRIBUTES = 6000, 6008
SPACING = 2.                # seconds between two requests, at least
PING_EVERY = 10.
# No answer to a PING for this long: the printer has forgotten this client.
# What it does on its own goes on arriving then
QUIET = 65.
ASK_TIMEOUT = 10.
WHOLE_EVERY, WHOLE_IDLE = 60., 300.     # a whole status again
CANVAS_EVERY = 60.
REFUSED_WAIT = 60.
# An error code belongs to a pause when it came this close to it (seconds)
NEAR = 30.
# A runout the printer goes on after (the Canvas takes another spool) is
# told by itself after this long
RUNOUT_ALONE = 6.


def ask_who(host: str, timeout: float = 1.5, tries: int = 2
            ) -> Dict[str, Any]:
    """What the printer at `host` says it is, without a login (blocking):
    {"sn", "machine_model", "lan_status", "token_status"...}; {} when it
    doesn't answer."""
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
                r = d.get("result") if isinstance(d, dict) else None
                if isinstance(r, dict):
                    return r
    except OSError:
        pass
    return {}


def look(raw: Dict[str, Any]) -> Seen:
    """What the status says of the print."""
    m, p = raw.get("machine_status"), raw.get("print_status")
    m = m if isinstance(m, dict) else {}
    p = p if isinstance(p, dict) else {}
    status = int(number(m.get("status"), -1.))
    sub = int(number(m.get("sub_status")))
    on = status == codes.M_PRINTING
    end = {codes.SUB_COMPLETE: "completed", codes.SUB_STOPPED: "cancelled"
           }.get(sub, "") if on or status == codes.M_IDLE else ""
    if p.get("state") == "error" and end != "completed" and \
            (end or status == codes.M_IDLE):
        end = "error"
    pct = number(m.get("progress"), -1.)
    if pct < 0:
        pct = number(p.get("progress"))
    used = number(p.get("filament_used"), -1.)
    return Seen(
        running=on and not end, idle=status == codes.M_IDLE, end=end,
        paused=on and sub in codes.SUB_PAUSED,
        stopping=on and sub == codes.SUB_STOPPING,
        file=file_name(p.get("filename")),
        task=str(p.get("uuid") or "").strip()[:200],
        pct=min(1., max(0., pct) / 100.),
        layer=int(max(0., number(p.get("current_layer")))),
        total=int(max(0., number(p.get("total_layer")))),
        printed=max(0., number(p.get("print_duration"))),
        left=max(0., number(p["remaining_time_sec"]))
        if p.get("remaining_time_sec") is not None else None,
        used=used if used >= 0 else None)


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


class Cc2Client(ElegooBase):
    WAY = "cc2"
    SCHEME = "elegoo2"
    CAMERA_PORT = 8080
    READS = {"1001": "what the printer is: model, firmware, serial number",
             "1002": "the whole status",
             "1036": "the printer's list of prints: how one ended",
             "1045": "the picture of the print's file",
             "1046": "the print's file: layers, time, filament",
             "2005": "what the Canvas holds",
             "api_register": "lets this client in",
             "PING": "keeps this client registered",
             "UDP 7000": "which printer it is, before the access code goes "
                         "there"}
    CHANGES = {"1029": "the light on or off, for a picture"}

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self._mqtt: Any = None
        # Named as Elegoo's own programs name themselves (whether the
        # printer takes another kind of name isn't known). The same name
        # each time: the printer may hold a lost client's place for a while
        self._cid = self._new_name()
        self._held = False          # let in as one it still knew
        self._asked_as = ""         # the name it was last asked in under
        self._followed = False      # connected before, in this run
        self._gone = asyncio.Event()
        self._answers: Dict[int, asyncio.Future] = {}
        self._registered: Optional[asyncio.Future] = None
        self._serial_heard: Optional[asyncio.Future] = None
        self._n = 0
        self._ask_lock = asyncio.Lock()
        self._pace = asyncio.Lock()
        self._sent_at = 0.          # when anything was last asked
        self._ponged = 0.           # when a PING was last answered
        self._answered: Dict[Any, str] = {}     # method -> its last answer
        self._whole = False         # a whole status is there to add to
        self._seq: Optional[int] = None
        self._missed = False
        self._state: Any = None
        self.canvas: Dict[str, Any] = {}
        self._fault_at: Dict[int, float] = {}
        self._later: set = set()

    # ---- the connection --------------------------------------------------

    @staticmethod
    def _new_name() -> str:
        return f"1_PC_{random.randint(1000, 9999)}"

    async def _connect(self) -> None:
        loop = asyncio.get_running_loop()
        if not self.code:
            raise Refused(T("elegoo.connect.code", "the access code is "
                            "needed"), REFUSED_WAIT)
        who = await loop.run_in_executor(None, ask_who, self.host)
        # (which printer it is, before the access code goes there)
        known = self.serial or (self.identity is not None and
                                self.identity.known.get("serial"))
        self._check_serial(who.get("sn"))
        if known and not serial_of(who.get("sn")):
            # (off, or something else has its address now)
            if await loop.run_in_executor(None, self._listens):
                raise RpcError(T(
                    "elegoo.connect.who", "the printer didn't say which "
                    "one it is (UDP port 52700), so the access code wasn't "
                    "sent"))
            raise RpcError(no_answer())
        if who:
            self._named(who.get("machine_model"), None)
        cloud = "lan_status" in who and not int(number(who["lan_status"]))
        try:
            await self._log_in(loop)
        except RpcError as e:
            if cloud:
                raise Refused(T(
                    "elegoo.connect.lan_only", "turn on LAN Only mode on "
                    "the printer, in its network settings"),
                    getattr(e, "wait", 0.))
            raise
        self._whole, self._seq, self._missed = False, None, False
        self._looks.clear()
        away = time.time() - self.heard_at
        got = await self._ask(ATTRIBUTES)
        if got:
            self._attributes(got)
        elif self._held:
            # (it keeps the old place, and answers nobody there)
            self._cid = self._new_name()
            raise RpcError(no_answer())
        for _ in range(2):
            if await self._ask(STATUS) and self._whole:
                break
        else:
            raise RpcError(T("elegoo.connect.no_status", "connected, but "
                             "the printer sent no status"))
        self._read_canvas(await self._ask(CANVAS))
        # What is wrong already isn't news. After a short drop, what wasn't
        # there before it is (_watch tells it)
        now = set(self._codes_now())
        self._faults = self._faults & now \
            if self._followed and away <= SEEN else now
        self._followed = True
        self._fault_at = {}
        self._looks.clear()
        had = self.jobs[-1].faults if self.jobs else None
        await self._follow(look(self.raw))
        job = self.jobs[-1] if self.jobs else None
        fault = self._job_fault(job) if job is not None and \
            job.faults != had else None
        if fault is not None:       # (told with its pause or its end)
            self._faults.add(fault["code"])

    def _listens(self) -> bool:
        """Whether anything takes connections on the printer's port
        (blocking). Nothing is sent."""
        try:
            with socket.create_connection((self.host, PORT), 3.):
                return True
        except OSError:
            return False

    async def _log_in(self, loop: Any) -> None:
        import paho.mqtt.client as mqtt
        client = _limited(mqtt, 2 * THUMB_MAX)
        # (never by itself again after a drop: the access code goes only to
        # the printer that _connect found there)
        how = {"client_id": self._cid, "reconnect_on_failure": False}
        try:
            c = client(mqtt.CallbackAPIVersion.VERSION2, **how)
        except AttributeError:
            c = client(**how)
        c.username_pw_set(USER, self.code)
        up: asyncio.Future = loop.create_future()
        gone = self._gone = asyncio.Event()

        def put(f: asyncio.Future, what: Any) -> None:
            if not f.done():
                f.set_result(what)

        def on_connect(_c: Any, _u: Any, _f: Any, rc: Any, *_r: Any) -> None:
            bad = rc.is_failure if hasattr(rc, "is_failure") else rc != 0
            loop.call_soon_threadsafe(put, up, str(rc) if bad else "")

        def on_disconnect(*_a: Any) -> None:
            loop.call_soon_threadsafe(gone.set)

        def on_message(_c: Any, _u: Any, msg: Any) -> None:
            if len(msg.payload) > 2 * THUMB_MAX:
                return
            try:
                body = json.loads(msg.payload)
            except (ValueError, RecursionError):
                return
            if isinstance(body, dict):
                loop.call_soon_threadsafe(self._message, str(msg.topic),
                                          body, len(msg.payload))
        c.on_connect, c.on_disconnect, c.on_message = \
            on_connect, on_disconnect, on_message
        try:
            c.connect_timeout = CONNECT_TIMEOUT
        except Exception:
            pass
        try:
            await loop.run_in_executor(None, c.connect, self.host, PORT, 60)
        except OSError:
            raise RpcError(no_answer())
        c.loop_start()
        self._mqtt = c
        try:
            bad = await asyncio.wait_for(up, CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            raise RpcError(no_answer())
        if bad:
            low = bad.lower()
            if "auth" in low or "password" in low or bad in ("4", "5"):
                raise Refused(T("elegoo.connect.bad_code", "the printer "
                                "refused the access code"), REFUSED_WAIT)
            raise RpcError(T("elegoo.connect.refused", "refused: {reason}",
                             reason=bad))
        if not self.serial:
            # (it didn't say: its own status messages are named after it)
            heard = self._serial_heard = loop.create_future()
            c.subscribe("elegoo/+/api_status")
            try:
                self._check_serial(await asyncio.wait_for(heard, 8.))
            except asyncio.TimeoutError:
                pass
            finally:
                self._serial_heard = None
                c.unsubscribe("elegoo/+/api_status")
            if not self.serial:
                raise RpcError(T("elegoo.connect.no_serial", "the printer "
                                 "didn't say its serial number"))
        await self._register(loop)

    async def _register(self, loop: Any) -> None:
        base, cid, rid = f"elegoo/{self.serial}", self._cid, self._cid + "_req"
        for topic in (f"{base}/{rid}/register_response",
                      f"{base}/{cid}/api_response", f"{base}/api_status"):
            self._mqtt.subscribe(topic)
        said = ""
        new, self._asked_as = self._asked_as != cid, cid
        for again in range(2):
            f = self._registered = loop.create_future()
            await self._paced(f"{base}/api_register",
                              {"client_id": cid, "request_id": rid})
            try:
                said = str(await asyncio.wait_for(f, 4.))
                break
            except asyncio.TimeoutError:
                continue
            finally:
                self._registered = None
        # (it still has the place of a connection that dropped: that one is
        # this client's, and is gone on with. No answer there: _connect)
        if "already registered" in said and new and not again:
            # (a name never asked under before: the place is another
            # program's, the owner's slicer say, which is left its name)
            self._cid = self._new_name()
            raise RpcError(no_answer())
        self._held = "already registered" in said
        if said == "ok" or self._held:
            self._connected()
            self._ponged = time.monotonic()
            self._soon(self._ping())
            return
        if "too many" in said:
            raise Refused(T("elegoo.connect.too_many", "too many programs "
                            "are connected to the printer: close one (a "
                            "slicer, a browser page)"), REFUSED_WAIT)
        raise RpcError(T("elegoo.connect.refused", "refused: {reason}",
                         reason=said[:60]) if said else no_answer())

    async def _ping(self) -> None:
        """In a task of its own: _watch can be busy for longer than the
        printer waits for one."""
        try:
            while True:
                await asyncio.sleep(PING_EVERY)
                await self._paced(self._topic("api_request"),
                                  {"type": "PING"})
        except RpcError:
            pass                    # (hung up)

    def _alive(self) -> bool:
        return not self._gone.is_set() and \
            time.monotonic() - self._ponged <= 2.5 * PING_EVERY

    async def _watch(self) -> None:
        whole = time.monotonic()
        canvas = whole - CANVAS_EVERY / 2       # (not with `whole`)
        self._new_faults(self.raw)              # (from during a drop)
        while not self._closing:
            now = time.monotonic()
            if self._gone.is_set():
                raise RpcError(dropped())
            if now - self._ponged > QUIET:
                raise RpcError(no_answer())
            every = WHOLE_EVERY if self.job is not None else WHOLE_IDLE
            if now - whole >= every or self._missed and now - whole >= 10.:
                # (missed: a message between two that came)
                whole, self._missed = now, False
                self._soon(self._ask(STATUS))
            if self.canvas and now - canvas >= CANVAS_EVERY:
                canvas = now
                self._soon(self._look_at_canvas())
            try:
                raw = await asyncio.wait_for(self._looks.get(), 1.)
            except asyncio.TimeoutError:
                continue
            if raw is not None:
                self._new_faults(raw)
                await self._follow(look(raw))

    def _soon(self, what: Any) -> None:
        t = asyncio.ensure_future(what)
        self._later.add(t)
        t.add_done_callback(self._later.discard)

    async def _hang_up(self) -> None:
        for t in list(self._later):
            t.cancel()
        for f in list(self._answers.values()):
            if not f.done():
                f.cancel()
        self._answers.clear()
        c, self._mqtt = self._mqtt, None
        if c is None:
            return

        # In a thread of its own: loop_stop waits for the client's thread.
        # Goodbye first, so that the printer lets go of the place at once
        def stop() -> None:
            try:
                c.disconnect()
                c.loop_stop()
            except Exception:
                pass
        threading.Thread(target=stop, daemon=True,
                         name="pushraker-elegoo-stop").start()

    # ---- messages --------------------------------------------------------

    def _topic(self, name: str) -> str:
        return f"elegoo/{self.serial}/{self._cid}/{name}"

    def _publish(self, topic: str, what: Dict[str, Any]) -> None:
        if self._mqtt is None:
            raise RpcError(dropped())
        self._mqtt.publish(topic, json.dumps(what))

    async def _paced(self, topic: str, what: Dict[str, Any]) -> None:
        """Sent at least SPACING after whatever was sent before it."""
        async with self._pace:
            wait = self._sent_at + SPACING - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._sent_at = time.monotonic()
            self._publish(topic, what)

    async def _ask(self, method: int, params: Optional[Dict[str, Any]] = None
                   ) -> Optional[Dict[str, Any]]:
        """One of READS, and its answer; None: none, or refused."""
        if str(method) not in self.READS:
            raise ValueError(f"method {method} is never sent")
        try:
            got = await self._request(method, params, ASK_TIMEOUT)
        except (asyncio.TimeoutError, RpcError):
            return None
        if not isinstance(got, dict) or int(number(got.get("error_code"))):
            return None
        return got

    async def _switch_light(self, on: bool) -> None:
        if self._light_told[0] is None:
            raise RpcError("the printer reports no light")
        got = await self._request(SET_LIGHT, {"power": int(on)},
                                  LIGHT_TIMEOUT, LIGHT_TURN)
        code = number(got.get("error_code"), -1.) \
            if isinstance(got, dict) else -1.
        if code != 0:
            raise RpcError(f"the printer refused (error {code:g})")

    async def _request(self, method: int, params: Optional[Dict[str, Any]],
                       timeout: float, turn: float = 0.) -> Any:
        """One request and its answer. In its turn behind the others; with
        `turn`, ahead of those that wait (only spaced from what was sent
        last), and not sent at all when that takes longer."""
        if not turn:
            async with self._ask_lock:
                return await self._asked(method, params, timeout, 0.)
        return await self._asked(method, params, timeout, turn)

    async def _asked(self, method: int, params: Optional[Dict[str, Any]],
                     timeout: float, turn: float) -> Any:
        self._n += 1
        n = self._n
        f = self._answers[n] = asyncio.get_running_loop().create_future()
        what = {"id": n, "method": method, "params": params or {}}
        try:
            if turn:
                try:
                    # (given up before anything is sent: _paced sends last)
                    await asyncio.wait_for(self._paced(
                        self._topic("api_request"), what), turn)
                except asyncio.TimeoutError:
                    raise RpcError("the printer is busy with other "
                                   "requests") from None
            else:
                await self._paced(self._topic("api_request"), what)
            return await answer(f, timeout)
        finally:
            self._answers.pop(n, None)

    def _message(self, topic: str, d: Dict[str, Any], size: int = 0
                 ) -> None:
        """One message (in the event loop), `size` bytes long."""
        if size > 4 * RAW_MAX and d.get("method") != FILE_PICTURE:
            return                  # (nothing else of theirs is that long)
        parts = topic.split("/")
        if len(parts) < 3 or parts[0] != "elegoo":
            return
        if self._serial_heard is not None and parts[-1] == "api_status":
            if not self._serial_heard.done():
                self._serial_heard.set_result(parts[1])
            return
        if parts[1] != self.serial:
            return
        if parts[-1] == "register_response":
            if self._registered is not None and not self._registered.done() \
                    and d.get("client_id") in (None, self._cid):
                self._registered.set_result(str(d.get("error") or "fail"))
            return
        if d.get("type") == "PONG":
            self.heard = self._ponged = time.monotonic()
            return
        method, r = d.get("method"), d.get("result")
        if not isinstance(r, dict):
            r = {}
        if method == PUSHED:
            self._pushed(d, r, size)
            return
        self._hear(d, self._says_new(method, r), size)
        if method == PUSHED_ATTRIBUTES:
            self._attributes(r)
            return
        if method == STATUS and not int(number(r.get("error_code"))) and \
                isinstance(r.get("machine_status"), dict):
            # (a refusal or a part of one never stands in for the status)
            before, self.raw = self.raw, {}
            raw = self._merged(r)
            if raw is None:
                self.raw = before
            else:
                self._whole, self._seq = True, None
                self._led(r)
                self._looks.put(self._state, raw)
        try:
            f = self._answers.pop(int(number(d.get("id"), -1.)), None)
        except (ValueError, OverflowError):
            f = None
        if f is not None and not f.done():
            f.set_result(r)

    def _led(self, r: Dict[str, Any]) -> None:
        led = r.get("led")
        if isinstance(led, dict):
            self._light_says(led.get("status"))

    @staticmethod
    def _state_of(raw: Dict[str, Any]) -> Any:
        """What makes a status say something new: not a temperature or a
        second more."""
        m, p, x = (raw.get(k) for k in (
            "machine_status", "print_status", "exception"))
        m, p, x = (v if isinstance(v, dict) else {} for v in (m, p, x))
        return [str(v)[:200] for v in (
            m.get("status"), m.get("sub_status"), m.get("exception_status"),
            x.get("exception_code"), p.get("state"), p.get("uuid"),
            p.get("filename"))]

    def _says_new(self, method: Any, r: Dict[str, Any]) -> bool:
        """Whether an answer is worth keeping for a diagnostics file: the
        status and the Canvas are asked for every minute."""
        if method == FILE_PICTURE:
            return False
        if method == STATUS and isinstance(r.get("machine_status"), dict):
            state = self._state_of(r)
            new, self._state = state != self._state, state
            return new
        if method not in (ATTRIBUTES, STATUS, CANVAS):
            return True
        said = json.dumps(r)[:RAW_MAX]
        new = said != self._answered.get(method)
        self._answered[method] = said
        return new

    def _pushed(self, d: Dict[str, Any], r: Dict[str, Any], size: int
                ) -> None:
        """Only what changed. Numbered: one left out is asked after."""
        seq = d.get("id")
        if isinstance(seq, int):
            if self._seq is not None and seq == self._seq:
                return              # (it comes on two topics)
            if self._seq is not None and seq != self._seq + 1:
                self._missed = True
            self._seq = seq
        if not self._whole:
            self._hear(d, True, size)
            return
        if isinstance(r.get("exception"), dict) and "exception" in self.raw:
            self.raw["exception"] = {}      # (all of them, each time)
        raw = self._merged(r)
        state = self._state_of(self.raw)
        note, self._state = state != self._state, state
        self._hear(d, note, size)
        if raw is None:
            return                          # (far too long for a status)
        self._led(r)
        if isinstance(r.get("canvas_info"), dict):
            self._read_canvas(r)
        self._looks.put(state, raw)

    def _attributes(self, r: Dict[str, Any]) -> None:
        self.attributes = r
        v = r.get("software_version")
        self._named(r.get("machine_model"),
                    v.get("ota_version") if isinstance(v, dict) else None)

    # ---- error codes -----------------------------------------------------

    def _codes_now(self, raw: Optional[Dict[str, Any]] = None) -> List[int]:
        raw = self.raw if raw is None else raw
        m, x = raw.get("machine_status"), raw.get("exception")
        found = codes.numbers(m.get("exception_status") or []) \
            if isinstance(m, dict) else []
        x = x.get("exception_code") if isinstance(x, dict) else None
        if isinstance(x, dict):
            found += codes.numbers(list(x))
        return [n for n in dict.fromkeys(found) if n > 0][:50]

    def _new_faults(self, raw: Dict[str, Any]) -> None:
        now = self._codes_now(raw)
        self._fault_at = {n: t for n, t in self._fault_at.items()
                          if n in now or time.monotonic() - t <= NEAR}
        for n in now:
            if n in self._faults:
                continue
            self._fault_at[n] = time.monotonic()
            if n not in codes.RUNOUT_CODES:
                self._fault(codes.error_fault(n))
            elif self.job is not None:
                # The pause tells it. Without one: another spool goes on
                self._soon(self._runout_alone(n))
        self._faults = set(now)

    async def _runout_alone(self, n: int) -> None:
        await asyncio.sleep(RUNOUT_ALONE)
        job = self.job
        if job is not None and job.state == "printing" and \
                look(self.raw).running and not look(self.raw).paused:
            self._fault(dict(codes.error_fault(n), level=1))

    async def _why(self, job: Job, seen: Seen) -> None:
        now = time.monotonic()
        # (found paused at the first look: whatever is wrong now)
        job.faults = [n for n in self._codes_now() if
                      now - self._fault_at.get(n, float("-inf")) <= NEAR
                      or not self.connected.is_set()]
        if not job.faults and self.connected.is_set():
            # Its code can come just after the pause
            for _ in range(4):
                await asyncio.sleep(.4)
                new = [n for n in self._codes_now() if n not in self._faults]
                if new:
                    job.faults = new
                    return

    # ---- a print's details -----------------------------------------------

    async def _history(self, task: str) -> Optional[Dict[str, Any]]:
        got = await self._ask(PRINT_LIST)
        if got is None:
            return None
        rows = got.get("history_task_list")
        for x in rows if isinstance(rows, list) else []:
            if isinstance(x, dict) and str(x.get("task_id") or "") == task:
                # (its times are by a clock nobody sets: not used)
                return {"status": codes.HISTORY.get(
                    int(number(x.get("task_status"))), "")}
        return {"status": ""}

    async def _file_details(self, job: Job) -> None:
        got = await self._ask(FILE_DETAIL, {"storage_media": "local",
                                            "filename": job.filename})
        if not got:
            return              # (printed from a USB drive)
        layers = number(got.get("layer") or got.get("TotalLayers"))
        if layers > 0:
            job.meta["layer_count"] = int(layers)
            job.total = job.total or int(layers)
        if number(got.get("print_time")) > 0:
            job.meta["estimated_time"] = number(got["print_time"])
        if number(got.get("total_filament_used")) > 0:
            job.meta["filament_weight_total"] = number(
                got["total_filament_used"])
        got = await self._ask(FILE_PICTURE, {"storage_media": "local",
                                             "file_name": job.filename})
        text = str((got or {}).get("thumbnail") or "")
        if text and len(text) < THUMB_MAX:
            try:
                data = base64.b64decode(re.sub(r"^data:[^,]*,", "", text))
            except (ValueError, binascii.Error):
                return
            job.thumb = data if self.picture_kind(data) else None

    # ---- the Canvas ------------------------------------------------------

    async def _look_at_canvas(self) -> None:
        self._read_canvas(await self._ask(CANVAS))
        self._changed()

    def _read_canvas(self, got: Optional[Dict[str, Any]]) -> None:
        """What the Canvas holds; as it was when it didn't say."""
        info = (got or {}).get("canvas_info")
        if not isinstance(info, dict):
            return
        units = []
        listed = info.get("canvas_list")
        for u in listed if isinstance(listed, list) else []:
            if not isinstance(u, dict) or not int(number(
                    u.get("connected"), 1.)):
                continue
            trays = u.get("tray_list")
            units.append({"id": int(number(u.get("canvas_id"))), "trays": [{
                "id": int(number(t.get("tray_id"))),
                "there": int(number(t.get("status"))) > 0,
                "material": str(t.get("filament_type") or "")[:40],
                "name": str(t.get("filament_name") or "")[:60],
                "brand": str(t.get("brand") or "")[:40],
                "color": str(t.get("filament_color") or "").lstrip("#")[:6]}
                for t in (trays if isinstance(trays, list) else [])[:16]
                if isinstance(t, dict)]})
        self.canvas = {
            "units": units[:8],
            "unit": int(number(info.get("active_canvas_id"), -1.)),
            "tray": int(number(info.get("active_tray_id"), -1.)),
            "auto_refill": bool(info.get("auto_refill"))} if units else {}

    # ---- as Klipper's objects --------------------------------------------

    def _objects(self) -> Dict[str, Dict[str, Any]]:
        def group(name: str, where: Any = None) -> Dict[str, Any]:
            v = (self.raw if where is None else where).get(name)
            return v if isinstance(v, dict) else {}
        nozzle, bed = group("extruder"), group("heater_bed")
        out: Dict[str, Dict[str, Any]] = {
            "extruder": {"temperature": number(nozzle.get("temperature")),
                         "target": number(nozzle.get("target")),
                         "power": 0., "can_extrude": True},
            "heater_bed": {"temperature": number(bed.get("temperature")),
                           "target": number(bed.get("target")),
                           "power": 0.},
            "fan": {"speed": round(number(group("fan", group("fans")).get(
                "speed")) / 255., 2)}}
        if "filament_detected" in nozzle:
            out["filament_switch_sensor filament"] = {
                "filament_detected": bool(number(
                    nozzle["filament_detected"])),
                "enabled": bool(number(nozzle.get(
                    "filament_detect_enable"), 1.))}
        box = group("ztemperature_sensor") or group("chamber")
        if "temperature" in box:
            out[CHAMBER] = {"temperature": number(box["temperature"])}
        if self.canvas:
            out["elegoo_canvas"] = dict(self.canvas)
        return out

    def _more(self) -> Dict[str, Any]:
        m = self.raw.get("machine_status")
        m = m if isinstance(m, dict) else {}
        status, sub = int(number(m.get("status"), -1.)), int(number(
            m.get("sub_status")))
        return {"state": codes.SUB_NAMES.get(sub, "printing")
                if status == codes.M_PRINTING else
                "idle" if status == codes.M_IDLE else str(status),
                "codes": [str(n) for n in self._codes_now()]}
