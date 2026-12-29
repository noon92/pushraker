# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A time limit for the whole of a web answer.

A socket's timeout is for each read: a camera or server that sends one
byte now and then never runs into it, headers and all, and the thread
waiting for it is lost. Here a timer ends the connection."""

from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import threading
import time
import urllib.request
import weakref
from typing import Any, Iterator, Optional, Tuple
from urllib.parse import urlsplit

# Those going on now (soon), and when they have to be over (0: no end is near)
_going: "weakref.WeakSet[Limit]" = weakref.WeakSet()
_over = 0.
_going_lock = threading.Lock()
# This thread's send: its connection, from before it is made (whole)
_here = threading.local()


class TooLong(TimeoutError):
    """The answer wasn't whole in time."""


class Limit:
    """with Limit(10.) as limit: limit.on(sock) and read from it: after
    ten seconds the connection is shut, and `late` is true. None: no limit
    of its own (soon)."""

    def __init__(self, seconds: Optional[float]) -> None:
        self.late = self._ended = False
        self._sock: Any = None
        self._twin: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self._timer = threading.Timer(seconds or 0., self._cut)
        self._timer.daemon = True
        self._end = float("inf") if seconds is None else \
            time.monotonic() + seconds

    def __enter__(self) -> "Limit":
        if self._end < float("inf"):
            self._begin(self._timer)
        with _going_lock:
            _going.add(self)
            over = _over
        if over:
            self.sooner(max(0., over - time.monotonic()))
        return self

    def __exit__(self, *_a: Any) -> None:
        with _going_lock:
            _going.discard(self)
        with self._lock:
            self._ended = True
            self._timer.cancel()
            self._sock = None
            if self._twin is not None:
                self._twin.close()
                self._twin = None

    def on(self, sock: Any) -> None:
        """The connection it is about (another one after a redirect)."""
        with self._lock:
            if self._twin is not None:
                self._twin.close()
                self._twin = None
            self._sock = sock
            if type(sock) is socket.socket:
                # (its own handle to the same connection: TLS takes the
                # socket over, and the limit is for its greeting too)
                with contextlib.suppress(OSError):
                    self._twin = sock.dup()
            if self.late:
                self._shut()

    def sooner(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        timer = threading.Timer(seconds, self._cut)
        timer.daemon = True
        with self._lock:
            if self._ended or end >= self._end:
                return
            self._timer.cancel()
            self._timer, self._end = timer, end
            # (within the lock: nobody cancels one that hasn't begun)
            self._begin(timer)

    @property
    def left(self) -> float:
        return self._end - time.monotonic()

    @staticmethod
    def _begin(timer: threading.Timer) -> None:
        # (no thread to be had: without a limit then, but for the socket's
        # own. The message may be out already, and an error here would have
        # it sent again)
        with contextlib.suppress(RuntimeError):
            timer.start()

    def _cut(self) -> None:
        with self._lock:
            self.late = True
            self._shut()

    def _shut(self) -> None:
        sock = self._twin or self._sock
        if sock is None:
            return
        with contextlib.suppress(Exception):
            if isinstance(sock, socket.socket):
                # (not SSLSocket's own, which lets go of the TLS state
                # under the thread that reads)
                socket.socket.shutdown(sock, socket.SHUT_RDWR)
            else:
                sock.shutdown(socket.SHUT_RDWR)


def soon(seconds: float = 5.) -> None:
    """Pushraker (or Moonraker with it) is ending: what is still waited for
    has only this long. The process ends when its threads have, and a server
    that takes a message and says nothing would keep it for half a minute."""
    global _over
    with _going_lock:
        _over = time.monotonic() + seconds
        going = list(_going)
    for limit in going:
        limit.sooner(seconds)


def on_again() -> None:
    """Moonraker has restarted within the same process."""
    global _over
    _over = 0.


@contextlib.contextmanager
def whole(seconds: Optional[float] = None) -> Iterator[None]:
    """One send, of this thread: soon() ends it wherever it is, also while
    its connection is still being made, or greeted by TLS or a mail
    server. seconds: how long it may take in all. Within another it is a
    part of that one: its own time at most, never more than what is left."""
    outer = getattr(_here, "limit", None)
    if outer is not None:
        if seconds is None:
            yield
            return
        seconds = max(0., min(seconds, outer.left))
    with Limit(seconds) as limit:
        _here.limit = limit
        try:
            yield
        finally:
            _here.limit = outer


def late() -> bool:
    """Whether this thread's send has had its time (whole)."""
    limit = getattr(_here, "limit", None)
    return limit is not None and (limit.late or limit.left <= 0)


def connection(address: Tuple[str, int], timeout: Any = None,
               source: Any = None, options: Any = None,
               family: Any = socket.AF_UNSPEC) -> socket.socket:
    """socket.create_connection, for whole()."""
    limit = getattr(_here, "limit", None)
    last: Optional[OSError] = None
    host = address[0].strip("[]")
    for af, kind, proto, _name, at in socket.getaddrinfo(
            host, address[1], family, socket.SOCK_STREAM):
        sock = None
        try:
            sock = socket.socket(af, kind, proto)
            for x in options or ():
                sock.setsockopt(*x)
            if isinstance(timeout, (int, float)) or timeout is None:
                sock.settimeout(timeout)
            if source:
                sock.bind(source)
            if limit is not None:
                limit.on(sock)
                if limit.late:
                    raise socket.timeout("timed out")
            sock.connect(at)
            if limit is not None and limit.late:
                raise socket.timeout("timed out")
            return sock
        except OSError as e:
            last = e
            if sock is not None:
                sock.close()
            if limit is not None and limit.late:
                raise socket.timeout("timed out") from None
    raise last or OSError("the name has no address")


def _connection(base: Any, limit: Limit) -> Any:
    class Watched(base):        # type: ignore[valid-type, misc]
        _line: Any = None

        @property
        def sock(self) -> Any:
            return self._line

        @sock.setter
        def sock(self, value: Any) -> None:
            self._line = value
            if value is not None and not isinstance(value, ssl.SSLSocket):
                limit.on(value)
    return Watched


class _Answer:
    """urlopen's answer, whose reads end in TooLong, never in a part taken
    for the whole."""

    def __init__(self, resp: Any, limit: Limit) -> None:
        self._resp, self._limit = resp, limit

    def __getattr__(self, name: str) -> Any:
        return getattr(self._resp, name)

    def read(self, most: int) -> bytes:
        return self._read(self._resp.read, most)

    def read1(self, most: int) -> bytes:
        """What has arrived (read waits for all of `most`)."""
        return self._read(self._resp.read1, most)

    def _read(self, fn: Any, most: int) -> bytes:
        try:
            out: bytes = fn(most)
        except (OSError, http.client.HTTPException):
            if self._limit.late:
                raise TooLong("timed out") from None
            raise
        if self._limit.late:
            raise TooLong("timed out")
        return out


class _Careful(urllib.request.HTTPRedirectHandler):
    """A login goes along to the same server only (from http to https too),
    not to wherever a redirect points."""

    def redirect_request(self, req: Any, fp: Any, code: Any, msg: Any,
                         headers: Any, newurl: str) -> Any:
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and not same_server(req.full_url, new.full_url):
            for k in ("Authorization", "Cookie", "X-api-key"):
                new.remove_header(k)
        return new


def same_server(old: str, new: str) -> bool:
    a, b = urlsplit(old), urlsplit(new)
    try:
        ports = [x.port or {"https": 443}.get(x.scheme, 80) for x in (a, b)]
    except ValueError:
        return False
    if a.hostname != b.hostname:
        return False
    return (a.scheme, ports[0]) == (b.scheme, ports[1]) or \
        (a.scheme, b.scheme) == ("http", "https") and \
        ports[1] in (ports[0], 443)


@contextlib.contextmanager
def urlopen(request: Any, timeout: float, within: float,
            *handlers: Any) -> Iterator[_Answer]:
    """urllib's urlopen, over after `within` seconds in all. `timeout`: for
    each read, and to connect."""
    with Limit(within) as limit:
        class Http(urllib.request.HTTPHandler):
            def http_open(self, req: Any) -> Any:
                return self.do_open(_connection(
                    http.client.HTTPConnection, limit), req)

        class Https(urllib.request.HTTPSHandler):
            def https_open(self, req: Any) -> Any:
                return self.do_open(_connection(
                    http.client.HTTPSConnection, limit), req,
                    context=getattr(self, "_context", None))
        opener = urllib.request.build_opener(Http, Https, *(
            handlers or (_Careful,)))
        try:
            resp = opener.open(request, timeout=timeout)
        except (OSError, http.client.HTTPException):
            if limit.late:
                raise TooLong("timed out") from None
            raise
        with resp:
            yield _Answer(resp, limit)
