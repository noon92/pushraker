# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker's one web client, on Tornado: requests and websockets to
printers, on a printer and standalone alike. (On a printer Moonraker brings
Tornado: it is built on it, some with a Tornado of 2020. Standalone installs
its own.)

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
import enum
import json as jsonlib
import logging
import re
import secrets
import socket
import ssl
import time
import urllib.parse
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

import tornado
from tornado import (httpclient, httputil, iostream, netutil,
                     simple_httpclient, tcpclient, websocket)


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


class ServerTimeoutError(ClientConnectionError, asyncio.TimeoutError):
    """No answer in time."""


class WSServerHandshakeError(ClientError):
    """What answers isn't a websocket (a redirect isn't followed either)."""

    def __init__(self, status: int) -> None:
        super().__init__(f"no websocket: HTTP {status}")
        self.status = self.code = status


class AnswerTooBig(ClientError):
    pass


def _raised(e: Any, url: str, connected: bool = True) -> BaseException:
    """What Tornado ended a request with, as one of the errors above."""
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
    def __init__(self, total: Optional[float] = None,
                 sock_read: Optional[float] = None, **_kw: Any) -> None:
        self.total = total
        self.sock_read = sock_read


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

    async def _chunks(self) -> AsyncIterator[bytes]:
        while not self._ended:
            chunk = await self._q.get()
            if self._q.qsize() <= AHEAD // 2:
                self._room.set()
            if chunk is None:
                self._ended = True
                self._client.outcome(self._task)    # (cut off partway?)
                return
            yield chunk

    async def read(self, most: int = WHOLE_MAX) -> bytes:
        got: List[bytes] = []
        size = 0
        async for c in self._chunks():
            size += len(c)
            if size > most:         # (leaving the `with` ends the rest)
                raise AnswerTooBig(f"an answer of over {most >> 20} MB")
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


class _Request:
    """`async with session.get(...) as r`: the request runs on entering,
    which returns once the headers are in; the body streams after."""

    def __init__(self, method: str, url: str, headers: Optional[Dict] = None,
                 json: Any = None, data: Any = None,
                 timeout: Optional[ClientTimeout] = None,
                 params: Optional[Dict] = None,
                 allow_redirects: bool = True, places: Any = None,
                 unix: str = "") -> None:
        self.method = method.upper()
        url = str(url)
        if params:
            url += ("&" if "?" in url else "?") + \
                urllib.parse.urlencode(params)
        self.headers = dict(headers or {})
        self.url = _address(url, self.headers)
        self.redirects = allow_redirects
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
        t = timeout.total if timeout else None
        self.timeout = float(t) if t else 3600.
        # The longest wait for the next piece (a download): Tornado has
        # no such limit, so _watch() keeps it. A slow download that keeps
        # moving may take as long as it needs
        self.idle = float(timeout.sock_read or 0.) if timeout else 0.
        self._open = True
        self._heard = False
        self._client: Optional[_Client] = None
        self._task: "Optional[asyncio.Future[Any]]" = None
        self._watcher: "Optional[asyncio.Future[Any]]" = None

    async def _place(self) -> None:
        """Its turn, where many are under way: part of its time limit."""
        if self._places is None:
            return
        began = time.monotonic()
        try:
            await asyncio.wait_for(self._places.acquire(), self.timeout)
        except asyncio.TimeoutError:
            raise ServerTimeoutError("Timeout before connecting") from None
        self._placed = True
        self.timeout = max(.001, self.timeout - (time.monotonic() - began))

    async def __aenter__(self) -> ClientResponse:
        await self._place()
        try:
            return await self._begin()
        except BaseException:
            if self._task is None:
                self._leave()
            raise

    def _leave(self) -> None:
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
                state["code"] = httputil.parse_response_start_line(
                    line.strip()).code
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

        # A redirect isn't followed with a key or a login: they would go
        # along, to whatever address the answer names. Nor is what changes
        # something
        secret = {"x-api-key", "authorization"} & {
            k.lower() for k in self.headers}
        req = httpclient.HTTPRequest(
            self.url, method=self.method, headers=self.headers, body=body,
            follow_redirects=self.redirects and self.method == "GET"
            and not secret,
            request_timeout=self.timeout, connect_timeout=CONNECT_TIMEOUT,
            allow_nonstandard_methods=True,
            header_callback=on_header, streaming_callback=on_chunk)
        # A client of its own: the shared one is Moonraker's too, with 10
        # places, and gives no way to end one transfer
        client = self._client = _Client(force_instance=True,
                                        max_body_size=1024 * 1024 * 1024)
        client.tcp_client = _TCP(min(self.timeout, CONNECT_TIMEOUT),
                                 self.unix)
        client.room = room
        client.url = self.url
        task = self._task = asyncio.ensure_future(
            client.fetch(req, raise_error=False))
        task.add_done_callback(lambda _t: q.put_nowait(None))
        task.add_done_callback(lambda _t: self._finished())
        # A transfer stopped on leaving ends in an error nobody asks for
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        if self.idle:
            self._watcher = asyncio.ensure_future(self._watch())
        try:
            await asyncio.wait([got_headers, task],
                               return_when=asyncio.FIRST_COMPLETED)
        except BaseException:       # (whoever asked was cancelled)
            await self.__aexit__()
            raise
        if not got_headers.done():
            # No answer at all (refused, timed out): raised
            r = client.outcome(task)
            return ClientResponse(r.code, Headers(r.headers), q, task,
                                  client)
        return ClientResponse(state["code"], state["headers"], q, task,
                              client)

    async def __aexit__(self, *_a: Any) -> None:
        # Left before its end (too big, an error): the connection is closed
        # now, not when the next piece comes (a stalled one's never does)
        self._open = False
        if self._client is not None:
            # (one held up for its reader goes on, to its end or into
            # the closed connection)
            self._client.room.set()
        if self._task is not None and not self._task.done() \
                and self._client is not None:
            self._client.abort()
        return None

    def _finished(self) -> None:
        if self._watcher is not None:
            self._watcher.cancel()
        if self._client is not None:
            self._client.close()
        self._leave()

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


class _Unix(netutil.Resolver):
    """Every name leads to a program's socket on this computer."""

    def initialize(self, path: str = "") -> None:       # type: ignore
        self.path = path

    async def resolve(self, host: str, port: int,       # type: ignore
                      family: Any = socket.AF_UNSPEC) -> List[Any]:
        return [(socket.AF_UNIX, self.path)]


class _TCP(tcpclient.TCPClient):
    """Tornado's, whose attempts end with the time limit. (Its own go on
    after the request has timed out, until the system gives up, minutes
    later: a scan of a network left a thousand open.)"""

    def __init__(self, limit: float, unix: str = "") -> None:
        super().__init__(resolver=_Unix(path=unix) if unix else None)
        self.limit = limit

    async def connect(self, *a: Any, **kw: Any) -> Any:     # type: ignore
        kw["timeout"] = self.limit
        return await super().connect(*a, **kw)


class _Client(simple_httpclient.SimpleAsyncHTTPClient):
    """Tornado's client for one request, whose connection can be closed."""

    _conn: Any = None
    ended_by = ""       # why abort() ended it
    url = ""
    room: Any = None    # (an asyncio.Event; _Request sets it)

    @property
    def connected(self) -> bool:
        return getattr(self._conn, "stream", None) is not None

    def _connection_class(self) -> Any:
        cls = super()._connection_class()
        client = self

        class Paced(cls):       # type: ignore[valid-type, misc]
            # Tornado waits for what this returns before it reads on, so
            # the sender is held up while the reader is behind
            def data_received(self, chunk: bytes) -> Any:
                super().data_received(chunk)
                room = client.room
                return None if room is None or room.is_set() \
                    else room.wait()

            def on_connection_close(self) -> None:
                # Reset partway: told now. (Tornado before 6.6.2 logged it
                # and went on waiting until the request's time was over)
                error = getattr(self.stream, "error", None)
                if error is not None and self.final_callback is not None:
                    self._handle_exception(type(error), error,
                                           error.__traceback__)
                else:
                    super().on_connection_close()

        def connect(*a: Any, **kw: Any) -> Any:
            self._conn = Paced(*a, **kw)
            return self._conn
        return connect

    def outcome(self, task: "asyncio.Future[Any]") -> Any:
        """The request's end: Tornado's response, or why it has none (what
        abort() was told, else what went wrong) raised."""
        if self.ended_by:
            raise ServerTimeoutError(self.ended_by)
        try:
            r = task.result()
        except asyncio.CancelledError:
            raise ClientConnectionError("the connection was closed") from None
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
        """The next message (pings are answered by themselves); CLOSED once
        there are no more."""
        msg = None if self.closed else await self._conn.read_message()
        if msg is None:
            self.closed = True
            return _Msg(WSMsgType.CLOSED)
        if isinstance(msg, bytes):
            return _Msg(WSMsgType.ERROR if not msg else WSMsgType.TEXT,
                        msg.decode("utf-8", "replace"))
        return _Msg(WSMsgType.TEXT, msg)

    async def send_str(self, text: str) -> None:
        if self.closed:
            raise ClientConnectionError("websocket closed")
        try:
            await self._conn.write_message(text)
        except (websocket.WebSocketClosedError,
                iostream.StreamClosedError) as e:
            self.closed = True
            raise ClientConnectionError("websocket closed") from e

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
                 **kw: Any) -> None:
        super().__init__(httpclient._RequestProxy(      # type: ignore
            httpclient.HTTPRequest(
                url, headers=httputil.HTTPHeaders(headers),
                connect_timeout=limit, request_timeout=limit),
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
        return super()._create_connection(stream)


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

    def request(self, method: str, url: str, **kw: Any) -> _Request:
        if self.closed:
            raise ClientError("the session is closed")
        if self._places is None:
            # (here, not above: before Python 3.10 it belongs to the loop
            # that runs when it is made)
            self._places = asyncio.Semaphore(PLACES)
        return _Request(method, url, places=self._places, unix=self.unix,
                        **kw)

    def get(self, url: str, **kw: Any) -> _Request:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> _Request:
        return self.request("POST", url, **kw)

    async def ws_connect(self, url: str, heartbeat: Optional[float] = None,
                         max_msg_size: int = 4 * 1024 * 1024,
                         timeout: float = CONNECT_TIMEOUT,
                         **_kw: Any) -> ClientWebSocketResponse:
        """timeout: for the connection and the answer to it."""
        headers: Dict[str, str] = {}
        url = _address(url, headers)
        conn = _Socket(url, headers, timeout, ping_interval=heartbeat,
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
