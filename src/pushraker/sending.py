# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""From a destination's address to what sends to it.

An address is what settings.row_url(), email_url() and webhook_url() make of
a destination's settings (pntfy://server/topic?priority=high&...). Its kind,
before the ://, says which of Pushraker's senders it is for:

  services = Services()
  services.add(url)                 # False: nothing here can send to it
  await services.async_notify(title=..., body=..., attach=path)

A sender is a function registered with @sender(<its kinds>). It gets the
text, the picture's file and the address taken apart (read()), sends, and
returns whether it arrived; why not, it logs (LOG): component.SendLog hears
it, and short_cause() makes a few words of it. What it is answered is cut at
a limit (answers.py). Sends run in threads of their own at the lowest
priority, never on the event loop."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import logging
import os
import re
import socket
import ssl
import threading
import time
import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import unquote

from . import addresses, answers, diskroom, lowprio, services, web, wholefile, within

LOG = "pushraker.send"
NAME = "Pushraker"
AGENT = {"User-Agent": "pushraker"}
log = logging.getLogger(LOG)
# Those whose file is only loaded once somebody has a destination of theirs
# (a printer is short on memory)
LATER = {"mailto": "mailsend", "mailtos": "mailsend"}
# When what is being sent has to be over (time.monotonic), and how long one
# recipient's part of it may take. Whoever waits for a send gives it up some
# time (component._notify): it is cut off before that, or it would go on
# while the next attempt begins, and arrive twice
UNTIL: "ContextVar[Tuple[float, Optional[float]]]" = ContextVar(
    "pushraker_until", default=(float("inf"), None))
_part = threading.local()
_URL = re.compile(r"([a-z0-9]+)://([^/?#]*)(/[^?]*)?(?:\?(.*))?", re.I | re.S)


class Sender(NamedTuple):
    send: Callable[..., bool]
    # Whether an address can be sent to, and the server's name where the
    # user chose it ("": the service's own, Discord's say). None: it can't
    at: Callable[[Dict[str, Any]], Optional[str]]
    # A message sent on to another address as a GET (http to https) hasn't
    # arrived, whatever that answers; or when it hasn't (answers.limited)
    stay: Any


SENDERS: Dict[str, Sender] = {}


def its_own(_meta: Dict[str, Any]) -> Optional[str]:
    return ""


def its_host(meta: Dict[str, Any]) -> Optional[str]:
    """The server in the address, when it is a name or an IP address there
    can be: 192.168.1.300 is nobody's."""
    return addresses.host(meta["host"]) or None


def sender(*kinds: str, at: Callable[[Dict[str, Any]], Optional[str]]
           = its_own, stay: Any = False) -> Callable[..., Any]:
    def keep(fn: Callable[..., bool]) -> Callable[..., bool]:
        for kind in kinds:
            SENDERS[kind] = Sender(fn, at, stay)
        return fn
    return keep


def read(url: str) -> Optional[Dict[str, Any]]:
    """An address taken apart: kind, user, password, host (as it is
    written), port, netloc, fullpath, qsd (what is after the ?)."""
    m = _URL.fullmatch(str(url or "").strip())
    if m is None or "://" in (m.group(3) or ""):
        # (two addresses in one: the second's token would go to the first)
        return None
    netloc = m.group(2)
    login, _, place = netloc.rpartition("@")
    user, _, password = login.partition(":")
    host, port = place, None
    at = re.fullmatch(r"(\[[^\]]*\]|[^:]*):(\d{1,5})", place)
    if at:
        host, port = at.group(1), int(at.group(2))
        if not 0 < port < 65536:
            return None
    qsd = {}
    for part in (m.group(4) or "").split("&"):
        name, _, value = part.partition("=")
        if name:
            qsd[unquote(name)] = unquote(value)
    return {"kind": m.group(1).lower(), "user": unquote(user),
            "password": unquote(password), "host": host, "port": port,
            "netloc": netloc, "fullpath": unquote(m.group(3) or ""),
            "qsd": qsd}


class _Untrusted:
    """The email accounts whose server had a certificate that isn't trusted
    when it was last sent to: the settings page says so, with the checkbox
    that is the answer, also after a restart (where email is the only
    destination, no notification can). Until its certificate is accepted; an
    account that is changed is another one."""
    MOST = 20

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._path = ""
        self._marks: List[str] = []

    def at(self, path: str) -> None:
        """The file they are kept in."""
        with self._lock:
            if path == self._path:
                return
            self._path, self._marks = path, []
            try:
                with open(path, encoding="utf-8") as f:
                    self._marks = [x for x in json.load(f)
                                   if isinstance(x, str)][-self.MOST:]
            except (OSError, ValueError, TypeError):
                pass

    @staticmethod
    def _mark(meta: Dict[str, Any]) -> str:
        """(a hash, and never of the password)"""
        q = meta["qsd"]
        return hashlib.sha256(json.dumps([
            meta["kind"], meta["user"], meta["host"].lower(), meta["port"],
            q.get("mode", ""), q.get("from", ""), verified(meta)
        ]).encode("utf-8", "replace")).hexdigest()[:16]

    def has(self, url: str) -> bool:
        meta = read(url)
        return bool(meta) and self._mark(meta or {}) in self._marks

    def now(self, meta: Dict[str, Any], bad: bool) -> None:
        """After sending to one (in a thread)."""
        mark = self._mark(meta)
        with self._lock:
            if (mark in self._marks) == bad:
                return
            self._marks = [x for x in self._marks if x != mark] + (
                [mark] if bad else [])
            del self._marks[:-self.MOST]
            try:
                if not self._path:
                    pass
                elif not self._marks:
                    os.unlink(self._path)
                elif not diskroom.low():
                    os.makedirs(os.path.dirname(self._path), exist_ok=True)
                    wholefile.put_here(self._path,
                                       json.dumps(self._marks).encode())
            except FileNotFoundError:
                pass
            except OSError as e:
                logging.info("[pushraker] %s: %s", self._path,
                             type(e).__name__)


UNTRUSTED = _Untrusted()


def server(meta: Dict[str, Any], secure: bool) -> str:
    """The web address of its server."""
    host = addresses.host(meta["host"])
    host = f"[{host}]" if ":" in host else host
    return ("https" if secure else "http") + f"://{host}" + (
        f":{meta['port']}" if meta["port"] else "")


def verified(meta: Dict[str, Any]) -> bool:
    """Whether its server's certificate is checked: always, but for an email
    account or an SMS provider with "Don't check the server's certificate"
    ticked, and an address written by hand in moonraker.conf with verify=no in
    it."""
    return meta["qsd"].get("verify", "").strip().lower() not in (
        "no", "n", "false", "f", "0", "off", "never", "deny", "disable",
        "disabled")


def tls(meta: Dict[str, Any]) -> Dict[str, Any]:
    """The same as an argument for web.request."""
    return {} if verified(meta) else {"verify": False}


def why(e: Exception, own: str = "cert_own") -> str:
    """What went wrong with a connection, in the words component.short_cause
    knows: by the kind of error, as a system can say it in its own language
    (and never with the address: a token can be in it). own: the reason for a
    certificate that nobody known here has signed."""
    if isinstance(e, (web.Timeout, socket.timeout, TimeoutError)):
        return "timed out"
    if isinstance(e, (web.SSLError, ssl.SSLError)):
        name = services.cert_cause(e, own)
        return services.cause(name) if name else "SSL error"
    if isinstance(e, socket.gaierror):
        return "failed to resolve"
    if isinstance(e, ConnectionRefusedError):
        return "connection refused"
    if isinstance(e, web.ConnectionError):
        # (its text is ours)
        return next((x for x in ("connection refused", "failed to resolve")
                     if x in str(e)), "could not connect")
    if isinstance(e, ConnectionError) or isinstance(e, OSError) and e.errno:
        return "could not connect"
    return type(e).__name__


def picture(attach: Any) -> Optional[str]:
    """The file to send along, when it is there."""
    return next((x for x in attach or [] if x and os.path.exists(x)), None)


class Service:
    """One address, and how it is sent to. component.py sets headers (an
    email's thread) and wraps send() (SendLog, discord.carry_card)."""

    def __init__(self, url: str, meta: Dict[str, Any], made: Sender,
                 host: str) -> None:
        self.url, self.meta, self.kind = url, meta, meta["kind"]
        self.stay, self.host = made.stay, host
        self.headers: Dict[str, str] = {}
        self._send = made.send

    @property
    def people(self) -> int:
        """How many get a message of their own, one after the other."""
        if self.kind == "tgram":
            return len(self.meta["fullpath"].strip("/").split("/"))
        return max(1, len(addresses.emails(self.meta["qsd"].get("to", ""))
                          .split(","))) if "mailto" in self.kind else 1

    def send(self, body: str = "", title: str = "",
             notify_type: str = "info",
             attach: Optional[List[str]] = None) -> bool:
        return bool(self._send(body, title, notify_type, attach,
                               dict(self.meta, headers=self.headers)))


class Services(List[Service]):
    """Those one notification goes to at once (a destination has one)."""

    def add(self, url: str) -> bool:
        meta = read(url)
        made = _sender(meta["kind"]) if meta else None
        host = made.at(meta) if made and meta else None
        if made is None or meta is None or host is None:
            return False
        self.append(Service(url, meta, made, host))
        return True

    def notify(self, **note: Any) -> bool:
        """Sent from this thread, one after the other."""
        note = _note(**note)
        return bool(self) and all([_one(x, note, *UNTIL.get())
                                   for x in self])

    async def async_notify(self, **note: Any) -> bool:
        note = _note(**note)
        return bool(self) and all(await asyncio.gather(*(
            _in_thread(x, note) for x in self)))


def known(url: str) -> bool:
    """Whether there is a sender for addresses of this kind."""
    meta = read(url)
    return bool(meta and _sender(meta["kind"]))


def _sender(kind: str) -> Optional[Sender]:
    if kind not in SENDERS and kind in LATER:
        try:
            importlib.import_module("." + LATER[kind], __package__)
        except Exception as e:
            logging.warning("[pushraker] %s unavailable: %s", LATER[kind], e)
    return SENDERS.get(kind)


def _note(title: str = "", body: str = "", notify_type: str = "info",
          attach: Any = None) -> Dict[str, Any]:
    # (half a character, from a file's name that isn't UTF-8, can't be sent)
    title, body = (str(x or "").encode("utf-8", "replace").decode("utf-8")
                   for x in (title, body))
    return {"title": title.strip(), "body": body.rstrip(),
            "notify_type": notify_type,
            "attach": [str(attach)] if attach else None}


def recipient() -> Any:
    """One of several recipients' part of a send."""
    return within.whole(getattr(_part, "each", None))


def _one(service: Service, note: Dict[str, Any], until: float,
         each: Optional[float]) -> bool:
    left = until - time.monotonic()
    if left <= 0:
        _tell(service, "%s: timed out", service.kind)
        return False
    try:
        _part.each = each
        with answers.limited(service.stay,
                             None if until == float("inf") else left):
            ok = bool(service.send(**note))
        if ok and note["attach"] and not picture(note["attach"]):
            # (its file is gone: the text is there. Notification history
            # says it, services.no_picture)
            _tell(service, "%s: %s", service.kind, services.NO_PICTURE)
        return ok
    except Exception as e:
        # A mistake of ours, or an answer nobody expected. (What it says can
        # hold the address, and so a token: where it was, and what kind)
        at = traceback.extract_tb(e.__traceback__)[-1:]
        _tell(service, "%s: %s%s", service.kind, type(e).__name__, "".join(
            f" ({os.path.basename(x.filename)}:{x.lineno})" for x in at))
        return False


async def _in_thread(service: Service, note: Dict[str, Any]) -> bool:
    # (its own Future, not the pool's: a computer that is out of threads
    # makes submit() fail, with the job in the pool's queue all the same. It
    # would be sent whenever a thread is there, besides the next attempt)
    job: "Future[bool]" = Future()
    until = UNTIL.get()

    def run() -> None:
        if job.set_running_or_notify_cancel():
            job.set_result(_one(service, note, *until))
    try:
        _pool.submit(run)
    except RuntimeError as e:
        if job.cancel():
            # (SendLog wraps send(), so what is logged here would be nobody's)
            _tell(service, "%s: not sent: %s", service.kind, e)
            return False
    # (cancelling this wait doesn't take back what is being sent; what hasn't
    # begun is taken back)
    return await asyncio.wrap_future(job)


def _tell(service: Service, text: str, *a: Any) -> None:
    """A warning from outside a send, for that send's own list of messages
    (component.SendLog.tag) too."""
    log.warning(text, *a)
    mine = getattr(service, "_pushraker_msgs", None)
    if mine is not None:
        mine.append(text % a)


def _threads(most: int) -> ThreadPoolExecutor:
    return ThreadPoolExecutor(most, thread_name_prefix="pushraker-send",
                              initializer=lowprio.lower_this_thread)


_pool = _threads(lowprio.WORKERS)


def threads(most: int) -> None:
    """Standalone, in its event loop: as many threads as this, for every
    printer together, and as many for what else runs in the loop's own. (One
    server that takes messages and says nothing would hold up every
    printer's faults at all the others.)"""
    global _pool
    _pool = _threads(most)
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(most))
