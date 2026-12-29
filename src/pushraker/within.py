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
from typing import Any, Iterator, Optional
from urllib.parse import urlsplit

# Those going on now (soon)
_going: "weakref.WeakSet[Limit]" = weakref.WeakSet()


class TooLong(TimeoutError):
    """The answer wasn't whole in time."""


class Limit:
    """with Limit(10.) as limit: limit.on(sock) and read from it: after
    ten seconds the connection is shut, and `late` is true."""

    def __init__(self, seconds: float) -> None:
        self.late = False
        self._sock: Any = None
        self._twin: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self._timer = threading.Timer(seconds, self._cut)
        self._timer.daemon = True
        self._end = time.monotonic() + seconds

    def __enter__(self) -> "Limit":
        self._begin()
        _going.add(self)
        return self

    def __exit__(self, *_a: Any) -> None:
        _going.discard(self)
        self._timer.cancel()
        with self._lock:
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
        if time.monotonic() + seconds >= self._end:
            return
        self._timer.cancel()
        self._timer = threading.Timer(seconds, self._cut)
        self._timer.daemon = True
        self._begin()

    def _begin(self) -> None:
        # (no thread to be had: without a limit then, but for the socket's
        # own. The message may be out already, and an error here would have
        # it sent again)
        with contextlib.suppress(RuntimeError):
            self._timer.start()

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
    for limit in list(_going):
        limit.sooner(seconds)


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
