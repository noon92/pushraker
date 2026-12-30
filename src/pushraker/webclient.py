# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker's one web client, on Tornado: requests and websockets to
printers, on a printer and standalone alike. Standalone has a recent Tornado
(pyproject.toml). On a printer it is Moonraker's own, which stays as it is and
can be one of 2020 (6.1): component._load makes the Moonraker connector's
client there too. What only those need says so ("before 6.5").

    async with session.get(url, timeout=ClientTimeout(total=5)) as r:
        r.status, r.headers, await r.json(), r.content.iter_chunked(65536)
    ws = await session.ws_connect(url)

A request returns once the headers are in; the body comes in pieces, never
whole unless it is asked for (and then up to a limit). Each has a connection
of its own, closed at its end or as soon as the `with` is left.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import enum
import json as jsonlib
import logging
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse
from collections import deque
from concurrent.futures import Future as ConcurrentFuture
from concurrent.futures import ThreadPoolExecutor
from typing import (Any, AsyncIterator, Callable, Deque, Dict, List, Optional,
                    Tuple, Union)

import tornado
from tornado import (http1connection, httpclient, httputil, iostream,
                     netutil, simple_httpclient, tcpclient, websocket)


# Pieces of an answer (up to 64 KB each) that may wait for their reader:
# with more, the sender is held up. A download otherwise piled up in
# memory as fast as the network gave it (a 200 MB file: 100 MB and more)
AHEAD = 16
# The most of an answer read whole into memory (JSON, a configuration
# file), counted as it is unpacked: 1 MB on the wire can be 1 GB of zeros.
# Downloads have their own limits
WHOLE_MAX = 16 * 1024 * 1024
# How long a connection may take to be made
CONNECT_TIMEOUT = 20.
# Connections a session makes at once: a scan of a network asks hundreds of
# addresses, and a computer has only so many sockets (macOS: 256). The
# others wait their turn, within their own time limit
PLACES = 100
REDIRECTS = 5
# Names looked up at once, and the seconds a good answer is used again
NAMES = 24
KNOWN_FOR = 10.


class ClientError(Exception):
    """Whatever keeps a request or a websocket from working."""


class ClientConnectionError(ClientError, ConnectionError):
    """The connection failed, or was lost."""


class ClientConnectorError(ClientConnectionError):
    """Nothing answers at the address. os_error: what the system said."""

    def __init__(self, where: str, error: BaseException) -> None:
        said = getattr(error, "strerror", None) or str(error) \
            or type(error).__name__
        super().__init__(f"Cannot connect to {where}: {said}")
        self.os_error = error


class ClientPayloadError(ClientConnectionError):
    """The answer was cut off."""


class ServerTimeoutError(ClientConnectionError, asyncio.TimeoutError):
    """No answer in time."""


class ClientResponseError(ClientError):
    """An answer that says no (ClientResponse.raise_for_status)."""

    def __init__(self, status: int, message: str = "") -> None:
        super().__init__(message or f"HTTP {status}")
        self.status = self.code = status
        self.message = message or f"HTTP {status}"


class WSServerHandshakeError(ClientResponseError):
    """What answers isn't a websocket (a redirect isn't followed either)."""

    def __init__(self, status: int) -> None:
        super().__init__(status, f"no websocket: HTTP {status}")


class AnswerTooBig(ClientError):
    pass


# Standalone: an error as whoever still imports aiohttp knows it too
# (standalone/earlier.py)
also: Callable[[BaseException], BaseException] = lambda e: e


def _raised(e: Any, url: str, connected: bool = True) -> BaseException:
    """What Tornado ended a request with, as one of the errors above."""
    return also(_error(e, url, connected))


def _error(e: Any, url: str, connected: bool) -> BaseException:
    if isinstance(e, ClientError):
        return e
    if isinstance(e, iostream.StreamClosedError) and e.real_error:
        e = e.real_error
    text = str(e or "no answer")
    if isinstance(e, (asyncio.TimeoutError, TimeoutError,
                      simple_httpclient.HTTPTimeoutError)):
        return ServerTimeoutError(text or "Timeout")
    if isinstance(e, httpclient.HTTPClientError) and e.code != 599:
        return WSServerHandshakeError(e.code)
    if isinstance(e, ssl.SSLError):
        return ClientConnectionError(f"SSL: {text}")
    if isinstance(e, OSError) and not connected and \
            not isinstance(e, iostream.StreamClosedError):
        return ClientConnectorError(urllib.parse.urlsplit(url).netloc
                                    .rpartition("@")[2], e)
    return ClientConnectionError(text)


def loads(text: str) -> Any:
    """JSON, its texts fit to be written and sent: a file name that isn't
    Unicode (one from an old zip) comes as half characters, which no
    message, file or web request can carry."""
    data = jsonlib.loads(text)
    return _whole(data) if "\\ud" in text or "\\uD" in text else data


def _whole(x: Any) -> Any:
    if isinstance(x, str):
        return x.encode("utf-8", "replace").decode("utf-8")
    if isinstance(x, list):
        return [_whole(v) for v in x]
    if isinstance(x, dict):
        return {_whole(k): _whole(v) for k, v in x.items()}
    return x


class WSMsgType(enum.IntEnum):
    TEXT = 1
    BINARY = 2
    CLOSED = 257
    ERROR = 258


def ping_timeout(heartbeat: Optional[float]) -> Optional[float]:
    """How long a ping's answer may take, for this Tornado. Its two
    families want opposite things: Tornado 6.5 and newer waits this long
    after each ping, and warns when it's longer than the interval between
    pings; older ones check at each ping how long ago the last answer
    came, so anything up to the interval closes a healthy connection at
    its first ping (every 30 seconds, 21 Dec: twice the interval there)."""
    if not heartbeat:
        return None
    return heartbeat if tornado.version_info >= (6, 5) else heartbeat * 2


class ClientTimeout:
    """total: for all of it. sock_read: the longest wait for the next piece.
    connect, sock_connect: for the connection, at most CONNECT_TIMEOUT."""

    def __init__(self, total: Optional[float] = None,
                 connect: Optional[float] = None,
                 sock_read: Optional[float] = None,
                 sock_connect: Optional[float] = None) -> None:
        self.total = total
        self.connect = connect
        self.sock_read = sock_read
        self.sock_connect = sock_connect


class Headers(httputil.HTTPHeaders):
    """An answer's headers, by name in any case; getall: each line of one
    that comes several times."""

    def getall(self, name: str, default: Any = ()) -> List[str]:
        return self.get_list(name) or list(default)


class FormData:
    """multipart/form-data, as /server/files/upload takes it."""

    def __init__(self) -> None:
        self._fields: List[Tuple[str, Any, Optional[str], str]] = []

    def add_field(self, name: str, value: Any, filename: Optional[str] = None,
                  content_type: str = "text/plain") -> None:
        self._fields.append((name, value, filename, content_type))

    def encode(self) -> Tuple[bytes, str]:
        boundary = "pushraker" + secrets.token_hex(12)
        out = b""
        for name, value, filename, ctype in self._fields:
            disp = f'form-data; name="{name}"'
            if filename is not None:
                disp += f'; filename="{filename}"'
            body = value if isinstance(value, bytes) else str(value).encode()
            out += (f"--{boundary}\r\nContent-Disposition: {disp}\r\n"
                    f"Content-Type: {ctype}\r\n\r\n").encode() + body + b"\r\n"
        out += f"--{boundary}--\r\n".encode()
        return out, f"multipart/form-data; boundary={boundary}"


class _Content:
    """The body as it arrives: never held whole (a log or G-code file can
    be tens of MB, and on a printer that memory is Moonraker's)."""

    def __init__(self, resp: "ClientResponse") -> None:
        self._resp = resp

    async def iter_chunked(self, n: int) -> AsyncIterator[bytes]:
        async for chunk in self._resp._chunks():
            for i in range(0, len(chunk), n):
                yield chunk[i:i + n]

    async def read(self, n: int) -> bytes:
        """The first n bytes (fewer when there aren't that many); the rest
        isn't read any more."""
        got = b""
        async for chunk in self._resp._chunks():
            got += chunk
            if len(got) >= n:
                break
        return got[:n]


class ClientResponse:
    def __init__(self, code: int, headers: Any,
                 queue: "asyncio.Queue[Optional[bytes]]",
                 task: "asyncio.Future[Any]", client: "_Client") -> None:
        self._room = client.room
        self.status = code
        self.headers: Headers = headers
        self._q = queue
        self._task = task
        self._client = client
        self._ended = False
        self.content = _Content(self)
        self.url = client.url
        self._request: Any = None

    @property
    def ok(self) -> bool:
        return self.status < 400

    def raise_for_status(self) -> None:
        if not self.ok:
            self.close()
            raise also(ClientResponseError(self.status))

    def close(self) -> None:
        """What is left of it isn't read. (Leaving the `with` does this;
        after `await session.get(...)` whoever asked does.)"""
        self._request.leave()

    async def __aenter__(self) -> "ClientResponse":
        return self

    async def __aexit__(self, *_a: Any) -> None:
        self.close()

    async def _chunks(self) -> AsyncIterator[bytes]:
        while not self._ended:
            chunk = await self._q.get()
            if self._q.qsize() <= AHEAD // 2:
                self._room.set()
            if chunk is None:
                self._ended = True
                try:
                    self._client.outcome(self._task)
                except ServerTimeoutError:
                    raise
                except ClientConnectionError as e:
                    raise also(ClientPayloadError(str(e))) from None
                return
            yield chunk

    async def read(self, most: int = WHOLE_MAX) -> bytes:
        got: List[bytes] = []
        size = 0
        async for c in self._chunks():
            size += len(c)
            if size > most:         # (leaving the `with` ends the rest)
                raise also(AnswerTooBig(
                    f"an answer of over {most >> 20} MB"))
            got.append(c)
        return b"".join(got)

    async def text(self) -> str:
        return (await self.read()).decode("utf-8", "replace")

    async def json(self, content_type: Any = None) -> Any:
        text = (await self.read()).decode("utf-8", "replace").strip()
        return loads(text) if text else None


def _address(url: str, headers: Dict[str, str]) -> str:
    """The address as it is asked: what may not stand in one (a space, a
    letter of another alphabet) written as %XX. A user name and password in
    it go in a header, as they are meant."""
    p = urllib.parse.urlsplit(url)
    if p.username is not None:
        login = ":".join(urllib.parse.unquote(x or "")
                         for x in (p.username, p.password))
        headers.setdefault("Authorization", "Basic " + base64.b64encode(
            login.encode("utf-8")).decode("ascii"))
    path = re.sub(r"[^\x21-\x7e]+", lambda m: urllib.parse.quote(m.group(0)),
                  p.path + ("?" + p.query if p.query else ""))
    return f"{p.scheme}://{p.netloc.rpartition('@')[2]}{path}"


class _Places:
    """So many requests at a time, the others in turn. (Not asyncio's
    Semaphore: with Python 3.9 one whose waiters were given up just as their
    turn came never let anybody in again.)"""

    def __init__(self, most: int) -> None:
        self.free = most
        self._waiting: "Deque[asyncio.Future[None]]" = deque()

    async def acquire(self) -> None:
        if self.free > 0 and not self._waiting:
            self.free -= 1
            return
        turn = asyncio.get_event_loop().create_future()
        self._waiting.append(turn)
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled():
                self.release()      # (its place, already given to it)
            else:
                with contextlib.suppress(ValueError):
                    self._waiting.remove(turn)
            raise

    def release(self) -> None:
        while self._waiting:
            turn = self._waiting.popleft()
            if not turn.done():
                turn.set_result(None)
                return
        self.free += 1


class _Request:
    """`async with session.get(...) as r`: the request runs on entering,
    which returns once the headers are in; the body streams after. (Or
    `r = await session.get(...)`, and r.close() when done with it.)"""

    def __init__(self, method: str, url: str, headers: Optional[Dict] = None,
                 json: Any = None, data: Any = None,
                 timeout: Union[ClientTimeout, float, None] = None,
                 params: Any = None, allow_redirects: bool = True,
                 ssl: Any = None, places: Any = None,
                 unix: str = "") -> None:
        self.method = method.upper()
        url = str(url)
        if params:
            url += ("&" if "?" in url else "?") + \
                urllib.parse.urlencode(params)
        self.headers = dict(headers or {})
        self.url = _address(url, self.headers)
        # A redirect isn't followed with a key or a login: they would go
        # along, to whatever address the answer names. Nor is what changes
        # something
        self.redirects = allow_redirects and not unix and \
            self.method == "GET" and not {
                "x-api-key", "authorization", "cookie"} & {
                    k.lower() for k in self.headers}
        self.tls = _tls(ssl)
        self.unix = unix
        self._places = places
        self._placed = False
        self.body: Optional[bytes] = None
        if json is not None:
            self.body = jsonlib.dumps(json).encode()
            self.headers.setdefault("Content-Type", "application/json")
        elif isinstance(data, FormData):
            self.body, ctype = data.encode()
            self.headers["Content-Type"] = ctype
        elif data is not None:
            self.body = data if isinstance(data, bytes) else str(data).encode()
        if isinstance(timeout, (int, float)):
            timeout = ClientTimeout(total=timeout)
        t = getattr(timeout, "total", None)
        self.timeout = float(t) if t else 3600.
        self.until = 0.             # (when that is over)
        self.connecting = min(float(x) for x in (
            CONNECT_TIMEOUT, getattr(timeout, "connect", None),
            getattr(timeout, "sock_connect", None)) if x)
        # The longest wait for the next piece (a download): Tornado has
        # no such limit, so _watch() keeps it. A slow download that keeps
        # moving may take as long as it needs
        self.idle = float(getattr(timeout, "sock_read", None) or 0.)
        self._open = True
        self._heard = False
        self._client: Optional[_Client] = None
        self._task: "Optional[asyncio.Future[Any]]" = None
        self._watcher: "Optional[asyncio.Future[Any]]" = None
        self._timer: Any = None
        self._over = False          # no request after this one

    def __await__(self) -> Any:
        return self.__aenter__().__await__()

    async def _place(self) -> None:
        """Its turn, where many are under way: part of its time limit."""
        if self._places is None:
            return
        try:
            await asyncio.wait_for(self._places.acquire(), self.timeout)
        except asyncio.TimeoutError:
            raise also(ServerTimeoutError(
                "Timeout before connecting")) from None
        self._placed = True

    async def __aenter__(self) -> ClientResponse:
        self.until = time.monotonic() + self.timeout
        await self._place()
        # Whatever happens, it is over then: Tornado's own limit isn't
        # reached by every way a request can go wrong
        self._timer = asyncio.get_event_loop().call_later(
            max(0., self.until - time.monotonic()) + .5, self._end)
        try:
            r = await self._follow()
            r._request = self
            return r
        except BaseException:
            self.leave()
            raise
        finally:
            self._over = True
            if self._task is None or self._task.done():
                self._free()

    async def _follow(self) -> ClientResponse:
        """The answer, after its redirects: in the time of one request, and
        each target asked as an address of its own."""
        plain = self.headers
        for _n in range(REDIRECTS + 1):
            self.timeout = max(.001, self.until - time.monotonic())
            r = await self._begin()
            to = r.headers.get("Location")
            if not self.redirects or not to or \
                    r.status not in (301, 302, 303, 307, 308):
                return r
            self.leave()
            if self._watcher is not None:
                self._watcher.cancel()
            url = urllib.parse.urljoin(self.url, to)
            if not re.match(r"(?i)https?://[^/]", url):
                raise also(ClientConnectionError(
                    "sent on to an address that isn't a web page's"))
            # (a login in that address is for that one alone)
            self.headers = dict(plain)
            self.url = _address(url, self.headers)
            self._open, self._heard = True, False
        raise also(ClientConnectionError("sent on too often"))

    def _end(self) -> None:
        if self._client is not None and not self._client.abort("timed out"):
            self._client.ended_by = "timed out"
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._over = True
        self._free()

    def _free(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        if self._placed:
            self._placed = False
            self._places.release()

    async def _begin(self) -> ClientResponse:
        body = self.body
        if body is None and self.method in ("POST", "PUT", "PATCH"):
            body = b""
        loop = asyncio.get_event_loop()
        q: "asyncio.Queue[Optional[bytes]]" = asyncio.Queue()
        got_headers = loop.create_future()
        # Set: the reader keeps up, more may come
        room = asyncio.Event()
        room.set()
        state: Dict[str, Any] = {"code": 0,
                                 "headers": Headers()}

        def on_header(line: str) -> None:
            self._heard = True
            if line.startswith("HTTP/"):
                state["code"] = int(line.split()[1])
                state["headers"] = Headers()
            elif line.strip() == "":
                if not got_headers.done():
                    got_headers.set_result(True)
            else:
                # (added as it is: parse_line leaves some Tornados' line
                # ends in the value)
                name, _, value = line.partition(":")
                state["headers"].add(name, value.strip())

        def on_chunk(chunk: bytes) -> None:
            # Left the `with` early (too big, an error): the transfer
            # stopped, not read to its end and dropped (on a printer that
            # was Moonraker sending itself a whole G-code file)
            if not self._open:
                raise _Left()
            self._heard = True
            q.put_nowait(chunk)
            if q.qsize() >= AHEAD:
                room.clear()

        # (Tornado never follows a redirect here: before 6.6.1 one to an
        # address that can't be reached never ended, and each had the whole
        # time again. _follow does)
        req = httpclient.HTTPRequest(
            self.url, method=self.method, headers=self.headers, body=body,
            follow_redirects=False, ssl_options=self.tls,
            request_timeout=self.timeout, connect_timeout=self.connecting,
            allow_nonstandard_methods=True,
            header_callback=on_header, streaming_callback=on_chunk)
        # A client of its own: the shared one is Moonraker's too, with 10
        # places, and gives no way to end one transfer
        client = self._client = _Client(force_instance=True,
                                        max_body_size=1024 * 1024 * 1024)
        client.tcp_client = _TCP(min(self.timeout, self.connecting),
                                 self.unix)
        client.room = room
        client.url = self.url
        task = self._task = asyncio.ensure_future(
            client.fetch(req, raise_error=False))
        task.add_done_callback(lambda _t: q.put_nowait(None))
        task.add_done_callback(lambda _t: self._finished(client))
        # A transfer stopped on leaving ends in an error nobody asks for
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        if self.idle:
            self._watcher = asyncio.ensure_future(self._watch())
        try:
            await asyncio.wait([got_headers, task],
                               return_when=asyncio.FIRST_COMPLETED)
        except BaseException:       # (whoever asked was cancelled)
            self.leave()
            raise
        if not got_headers.done():
            # No answer at all (refused, timed out): raised
            r = client.outcome(task)
            return ClientResponse(r.code, Headers(r.headers), q, task,
                                  client)
        return ClientResponse(state["code"], state["headers"], q, task,
                              client)

    async def __aexit__(self, *_a: Any) -> None:
        self.leave()

    def leave(self) -> None:
        # Left before its end (too big, an error): the connection is closed
        # now, not when the next piece comes (a stalled one's never does)
        self._open = False
        if self._client is not None:
            # (one held up for its reader goes on, to its end or into
            # the closed connection)
            self._client.room.set()
        if self._task is not None and not self._task.done() \
                and self._client is not None:
            if not self._client.abort():
                self._client.tcp_client.left = True

    def _finished(self, client: "_Client") -> None:
        client.close()
        client.over()
        if client is not self._client:
            return                  # (the one before a redirect)
        if self._watcher is not None:
            self._watcher.cancel()
        if self._over:
            self._free()

    async def _watch(self) -> None:
        """Ends the transfer once nothing has come for `idle` seconds.
        Counted in quarters, each a turn of the event loop: a loop that
        was busy that long itself isn't a stall."""
        quiet = 0
        while quiet < 4 or not self._client.abort("timed out"):
            await asyncio.sleep(self.idle / 4)
            # (held up for its reader: that isn't a sender gone quiet)
            held = self._client is not None and \
                not self._client.room.is_set()
            quiet = 0 if self._heard or held else quiet + 1
            self._heard = False


def _tls(ssl_: Any) -> Any:
    """What `ssl=` says: None or True, certificates are checked; False, they
    aren't; or a context of one's own."""
    if ssl_ is None or ssl_ is True:
        return None
    if ssl_ is False:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    if isinstance(ssl_, ssl.SSLContext):
        return ssl_
    raise TypeError(f"ssl: a context, True or False, not {ssl_!r}")


# Seconds until a name's next address is tried beside the one before it
NEXT_AFTER = .25
_lookups: Optional[ThreadPoolExecutor] = None
_Where = Tuple[str, int, int]
# Names being looked up, for all who wait for them; and those found: (until
# when that is good, the addresses)
_asked: "Dict[_Where, ConcurrentFuture[List[Any]]]" = {}
_found: Dict[_Where, Tuple[float, List[Any]]] = {}
_names_lock = threading.Lock()


def _usable(found: List[Any]) -> List[Any]:
    """Without the IPv6 addresses where this computer has no IPv6 at all:
    Tornado (6.5.10) gives up at the first of them, and never tries the
    others."""
    others = [x for x in found if x[0] != socket.AF_INET6]
    if others and len(others) < len(found):
        try:
            socket.socket(socket.AF_INET6, socket.SOCK_STREAM).close()
        except OSError:
            return others
    return found


def _look_up(where: _Where) -> List[Any]:
    """In a thread of its own (the lock is never held meanwhile)."""
    try:
        found = _usable(socket.getaddrinfo(
            where[0], where[1], where[2], socket.SOCK_STREAM))
        with _names_lock:
            now = time.monotonic()
            for k in [k for k, v in _found.items() if v[0] <= now]:
                del _found[k]
            _found[where] = now + KNOWN_FOR, found
        return found
    finally:
        with _names_lock:
            _asked.pop(where, None)


def _known(where: _Where) -> "Union[List[Any], ConcurrentFuture[List[Any]]]":
    """A name's addresses, or the lookup that is under way for them."""
    global _lookups
    with _names_lock:
        good = _found.get(where)
        if good and good[0] > time.monotonic():
            return good[1]
        if where not in _asked:
            if _lookups is None:
                _lookups = ThreadPoolExecutor(NAMES, "names")
            # (it can't end before it is in there: it takes the lock)
            _asked[where] = _lookups.submit(_look_up, where)
        return _asked[where]


class _Names(netutil.Resolver):
    """An IP address is one at once. (Tornado asks the loop's own threads
    even for that: with those busy, every printer was lost together.) Names
    are looked up in threads of their own, each once for all who ask: a
    switched-off printer's can take half a minute not to be found. limit:
    the seconds Tornado waits."""

    def initialize(self, limit: float = 0.) -> None:    # type: ignore
        self.limit = limit

    async def resolve(self, host: str, port: int,       # type: ignore
                      family: Any = socket.AF_UNSPEC) -> List[Any]:
        host = host.replace("%25", "%")     # (fe80::1%25eth0, in a URL)
        try:
            found = socket.getaddrinfo(
                host, port, family, socket.SOCK_STREAM, 0,
                socket.AI_NUMERICHOST)
        except socket.gaierror:
            found = await self._by_name((host, port, int(family)))
        return [(x[0], x[4]) for x in found]

    async def _by_name(self, where: _Where) -> List[Any]:
        start = time.monotonic()
        got = _known(where)
        if isinstance(got, list):
            return got
        loop = asyncio.get_event_loop()
        there = asyncio.Event()

        def tell(_f: Any) -> None:
            with contextlib.suppress(RuntimeError):     # (a loop that ended)
                loop.call_soon_threadsafe(there.set)
        got.add_done_callback(tell)
        # (given up alone: the lookup goes on for the others)
        await there.wait()
        try:
            return got.result()
        except Exception:
            if self.limit and time.monotonic() > start + self.limit - .05:
                # Nobody waits any more. (Tornado writes an error that
                # comes now to the log, with its traceback)
                await asyncio.sleep(.1)
                return []
            raise


class _Unix(netutil.Resolver):
    """Every name leads to a program's socket on this computer."""

    def initialize(self, path: str = "") -> None:       # type: ignore
        self.path = path

    async def resolve(self, host: str, port: int,       # type: ignore
                      family: Any = socket.AF_UNSPEC) -> List[Any]:
        return [(socket.AF_UNIX, self.path)]


class _TCP(tcpclient.TCPClient):
    """Tornado's, with our own way to a name's addresses: each has a start of
    NEXT_AFTER on the one after it, and the first that is there is taken.
    (Tornado's waits for a dead one until the time is over: a printer's cable
    unplugged, its Wi-Fi on. Its attempts and timers also outlived the
    request, and all that belongs to it: a scan asks two thousand
    addresses.)"""

    def __init__(self, limit: float, unix: str = "") -> None:
        super().__init__(resolver=_Unix(path=unix) if unix else _Names(limit=limit))
        self.limit = limit
        self.left = False       # nobody waits for this request any more

    async def connect(self, host: str, port: int,           # type: ignore
                      af: Any = socket.AF_UNSPEC, ssl_options: Any = None,
                      max_buffer_size: Any = None, **_kw: Any) -> Any:
        try:
            stream = await asyncio.wait_for(self._first(
                host, port, af, ssl_options, max_buffer_size), self.limit)
        except Exception as e:
            if isinstance(e, asyncio.TimeoutError):
                e = asyncio.TimeoutError("Timeout while connecting")
            # (in this wrapping Tornado says nothing of one that comes after
            # the request was over: it logged each as an error)
            raise iostream.StreamClosedError(real_error=e) from None
        if self.left:
            # (given up meanwhile: it isn't sent any more)
            stream.close()
            raise iostream.StreamClosedError(
                real_error=ConnectionResetError("given up"))
        return stream

    async def _first(self, host: str, port: int, af: Any, tls: Any,
                     most: Any) -> Any:
        addresses = list(await self.resolver.resolve(host, port, af))
        going: Dict[Any, Any] = {}
        error: BaseException = OSError("no address for this name")
        try:
            while addresses or going:
                if addresses:
                    family, addr = addresses.pop(0)
                    try:
                        stream, there = self._start(family, addr, host, tls,
                                                    most)
                    except Exception as e:
                        # (a kind of address this computer doesn't have)
                        error = e
                        continue
                    # (one that ends when nobody waits any more)
                    there.add_done_callback(
                        lambda f: f.cancelled() or f.exception())
                    going[there] = stream
                done, _ = await asyncio.wait(
                    list(going), timeout=NEXT_AFTER if addresses else None,
                    return_when=asyncio.FIRST_COMPLETED)
                for there in done:
                    stream = going.pop(there)
                    if not there.cancelled() and not there.exception():
                        return stream
                    stream.close()
                    if not there.cancelled():
                        error = there.exception()
                        if isinstance(error, ssl.SSLError):
                            # (somebody was there: that is the reason)
                            raise error
            raise error
        finally:
            for stream in going.values():
                stream.close()

    def _start(self, family: Any, addr: Any, host: str, tls: Any,
               most: Any) -> Any:
        # The connection is a TLS one from its start. Tornado's own way puts
        # that on one that is there already, and before 6.6.2 left it open
        # when the time was over in between
        so = socket.socket(family)
        try:
            if tls is None:
                stream = iostream.IOStream(so, max_buffer_size=most)
                return stream, stream.connect(addr)
            stream = iostream.SSLIOStream(so, ssl_options=tls,
                                          max_buffer_size=most)
            there = stream.connect(addr, server_hostname=host)
            if stream.closed():
                # (no way to it: what is waited for would never end)
                raise stream.error or OSError("no connection")
            return stream, there
        except BaseException:
            so.close()
            raise


class _Connection(http1connection.HTTP1Connection):
    """Tornado's reading of an answer, where its older versions (printers
    have one of 2020) or a printer's web server need help."""

    def _parse_headers(self, data: bytes) -> Any:
        # (an answer without a reason, "HTTP/1.1 200", is fine)
        return super()._parse_headers(re.sub(
            rb"\A(HTTP/1\.[0-9] [0-9]{3})(\r?\n)", rb"\1 -\2", data))

    async def read_response(self, delegate: Any) -> bool:   # type: ignore
        try:
            return await super().read_response(delegate)
        finally:
            # One that isn't HTTP: told now, not when the time is over
            if delegate.final_callback is not None:
                delegate._handle_exception(
                    ClientConnectionError, ClientConnectionError(
                        "the answer can't be read"), None)

    async def _read_body_until_close(self, delegate: Any) -> None:
        # An answer that doesn't say its size: a piece at a time (before
        # 6.5.9, a printer's: all of it was in Moonraker's memory before
        # anybody saw any)
        size = 0
        while True:
            try:
                piece = await self.stream.read_bytes(65536, partial=True)
            except iostream.StreamClosedError as e:
                if e.real_error and not isinstance(
                        e.real_error, ConnectionResetError):
                    raise
                return
            size += len(piece)
            if size > self._max_body_size:
                raise httputil.HTTPInputError("the answer is too long")
            ret = delegate.data_received(piece)
            if ret is not None:
                await ret


class _Paced(simple_httpclient._HTTPConnection):
    """One request. (self.client: its _Client)"""

    # Tornado waits for what this returns before it reads on, so the sender
    # is held up while the reader is behind
    def data_received(self, chunk: bytes) -> Any:
        super().data_received(chunk)
        room = self.client.room
        return None if room is None or room.is_set() else room.wait()

    def _create_connection(self, stream: Any) -> Any:
        c = super()._create_connection(stream)
        return _Connection(stream, True, c.params, c.context)

    def on_connection_close(self) -> None:
        # Reset partway: told now. (Tornado before 6.6.2 logged it and went
        # on waiting until the request's time was over)
        error = getattr(self.stream, "error", None)
        if error is not None and self.final_callback is not None:
            self._handle_exception(type(error), error, error.__traceback__)
        else:
            super().on_connection_close()


class _Client(simple_httpclient.SimpleAsyncHTTPClient):
    """Tornado's client for one request, whose connection can be closed."""

    _conn: Any = None
    ended_by = ""       # why abort() ended it
    url = ""
    room: Any = None    # (an asyncio.Event; _Request sets it)

    connected = False   # there was a connection (told once it's over)

    def over(self) -> None:
        """Its parts let go of each other: gone at once, not when Python
        next looks for such circles."""
        self.connected = getattr(self._conn, "stream", None) is not None
        self._conn = None

    def _connection_class(self) -> Any:
        return self._connect

    def _connect(self, *a: Any, **kw: Any) -> Any:
        self._conn = _Paced(*a, **kw)
        return self._conn

    def outcome(self, task: "asyncio.Future[Any]") -> Any:
        """The request's end: Tornado's response, or why it has none (what
        abort() was told, else what went wrong) raised."""
        if self.ended_by:
            raise also(ServerTimeoutError(self.ended_by))
        try:
            r = task.result()
        except asyncio.CancelledError:
            raise also(ClientConnectionError(
                "the connection was closed")) from None
        except Exception as e:
            raise _raised(e, self.url, self.connected) from None
        if r.code == 599:
            raise _raised(r.error, self.url, self.connected)
        return r

    def abort(self, reason: str = "") -> bool:
        """Closes the connection: the request ends in an error (`reason`)
        at once. False: not connected yet (connect_timeout ends that)."""
        stream = getattr(self._conn, "stream", None)
        if stream is None:
            return False
        self.ended_by = reason
        stream.close()
        if self.room is not None:
            self.room.set()
        return True


class _Left(Exception):
    """Raised into Tornado to stop a transfer nobody reads any more."""


def _not_left(record: Any) -> bool:
    """Tornado logs what a streaming callback raises as "Uncaught
    exception": not this one, which is how a transfer is stopped. (Then
    it raises one of its own in its place, which is logged as well when
    nobody waits for the request any more.)"""
    exc = record.exc_info[1] if record.exc_info else None
    return not (isinstance(exc, _Left) or
                type(exc).__name__ == "_QuietException" and
                isinstance(exc.__context__, _Left))


logging.getLogger("tornado.application").addFilter(_not_left)


class _Msg:
    def __init__(self, type_: WSMsgType, data: Any = None) -> None:
        self.type = type_
        self.data = data

    def json(self) -> Any:
        return loads(self.data)


class ClientWebSocketResponse:
    def __init__(self, conn: websocket.WebSocketClientConnection) -> None:
        self._conn = conn
        self.closed = False

    async def __aenter__(self) -> "ClientWebSocketResponse":
        return self

    async def __aexit__(self, *_a: Any) -> None:
        await self.close()

    def __aiter__(self) -> "ClientWebSocketResponse":
        return self

    async def __anext__(self) -> _Msg:
        if self.closed:
            raise StopAsyncIteration
        return await self.receive()

    async def receive(self) -> _Msg:
        """The next message (pings are answered by themselves), a TEXT one
        or a BINARY one (its bytes); CLOSED once there are no more."""
        msg = None if self.closed else await self._conn.read_message()
        if msg is None:
            self.closed = True
            return _Msg(WSMsgType.CLOSED)
        if isinstance(msg, bytes):
            return _Msg(WSMsgType.BINARY, msg)
        return _Msg(WSMsgType.TEXT, msg)

    async def send_str(self, text: str) -> None:
        if self.closed:
            raise also(ClientConnectionError("websocket closed"))
        try:
            await self._conn.write_message(text)
        except (websocket.WebSocketClosedError,
                iostream.StreamClosedError) as e:
            self.closed = True
            raise also(ClientConnectionError("websocket closed")) from e

    async def send_json(self, data: Any) -> None:
        await self.send_str(jsonlib.dumps(data))

    async def close(self) -> None:
        if not self.closed:
            self.closed = True
            let_go(self._conn)


class _AsWritten(httputil.HTTPHeaders):
    """A websocket's headers in the letters the standard writes them in, as
    every other client does: Tornado sends Sec-Websocket-Key. The case
    doesn't matter to a web server, but a printer's own may be less than
    one."""

    def get_all(self) -> Any:
        for name, value in super().get_all():
            yield name.replace("Websocket", "WebSocket"), value


class _Socket(websocket.WebSocketClientConnection):
    def __init__(self, url: str, headers: Dict[str, str], limit: float,
                 tls: Any, **kw: Any) -> None:
        super().__init__(httpclient._RequestProxy(      # type: ignore
            httpclient.HTTPRequest(
                url, headers=httputil.HTTPHeaders(headers),
                connect_timeout=limit, request_timeout=limit,
                ssl_options=tls),
            httpclient.HTTPRequest._DEFAULTS), **kw)
        # (nothing has been asked yet: that begins with the loop's next turn)
        self.tcp_client = _TCP(limit)

    def _on_http_response(self, response: Any) -> None:
        if not response.error and not self.connect_future.done():
            self.connect_future.set_exception(
                WSServerHandshakeError(response.code))
        else:
            super()._on_http_response(response)

    def _create_connection(self, stream: Any) -> Any:
        self.request.headers = _AsWritten(self.request.headers)
        c = super()._create_connection(stream)
        return _Connection(stream, True, c.params, c.context)


def let_go(conn: Any) -> None:
    """Closes a websocket nobody reads any more (its end not read yet).
    Tornado goes on reading until the other side has closed too, one
    message ahead: with two more on their way it would wait for a reader
    for ever, so they are read here."""
    conn.close()

    async def rest() -> None:
        while await conn.read_message() is not None:
            pass
    # (its end goes to one reader only: not to this one, if another reads)
    asyncio.ensure_future(asyncio.wait({asyncio.ensure_future(rest())},
                                       timeout=10)).add_done_callback(_over)


def _over(waited: "asyncio.Future[Any]") -> None:
    if not waited.cancelled():
        for task in waited.result()[1]:
            task.cancel()


def _close_unwanted(coming: "asyncio.Future[Any]") -> None:
    if not coming.cancelled() and coming.exception() is None:
        let_go(coming.result())


class ClientSession:
    """Requests that share their number at once (PLACES). unix: all of them
    to a program's socket on this computer, whatever their address says."""

    # (Marlin 1.0.9 and older hand these on to a session of their own)
    connector = cookie_jar = None

    def __init__(self, unix: str = "") -> None:
        self.closed = False
        self.unix = unix
        self._places: Any = None

    def request(self, method: str, url: Any, **kw: Any) -> _Request:
        if self.closed:
            raise ClientError("the session is closed")
        if self._places is None:
            # (only for a session that asks anything)
            self._places = _Places(PLACES)
        return _Request(method, url, places=self._places, unix=self.unix,
                        **kw)

    def get(self, url: str, **kw: Any) -> _Request:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> _Request:
        return self.request("POST", url, **kw)

    def put(self, url: str, **kw: Any) -> _Request:
        return self.request("PUT", url, **kw)

    def delete(self, url: str, **kw: Any) -> _Request:
        return self.request("DELETE", url, **kw)

    async def ws_connect(self, url: Any, heartbeat: Optional[float] = None,
                         max_msg_size: int = 4 * 1024 * 1024,
                         timeout: float = CONNECT_TIMEOUT,
                         headers: Optional[Dict[str, str]] = None,
                         ssl: Any = None, autoping: bool = True
                         ) -> ClientWebSocketResponse:
        """timeout: for the connection and the answer to it. (Pings are
        always answered.)"""
        if not autoping:
            raise TypeError("autoping: always on")
        headers = dict(headers or {})
        url = _address(str(url), headers)
        conn = _Socket(url, headers, timeout, _tls(ssl),
                       ping_interval=heartbeat,
                       ping_timeout=ping_timeout(heartbeat),
                       max_message_size=max_msg_size)
        coming = asyncio.ensure_future(conn.connect_future)
        try:
            await asyncio.shield(coming)
        except asyncio.CancelledError:
            # Given up on: Tornado goes on connecting, and that connection
            # would stay open with nobody to close it
            coming.add_done_callback(_close_unwanted)
            raise
        except Exception as e:
            raise _raised(e, url, hasattr(conn, "stream")) from None
        return ClientWebSocketResponse(conn)

    async def __aenter__(self) -> "ClientSession":
        return self

    async def __aexit__(self, *_a: Any) -> None:
        await self.close()

    async def close(self) -> None:
        self.closed = True
