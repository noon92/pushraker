# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The few parts of aiohttp the Moonraker client uses (a session's GET,
POST and websocket, timeouts, form data, message types), on Tornado.

On a printer pushraker runs inside Moonraker, whose Python always has
Tornado (Moonraker is built on it) but often not aiohttp (the Creality Hi's
hasn't): client.py and shim.py then import this in aiohttp's place, and
their code stays the same. Standalone uses aiohttp itself.
"""

from __future__ import annotations

import asyncio
import logging
import enum
import json as jsonlib
import secrets
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from tornado import httpclient, httputil, simple_httpclient, websocket

from .words import T


# Pieces of an answer (up to 64 KB each) that may wait for their reader:
# with more, the sender is held up. A download otherwise piled up in
# memory as fast as the network gave it (a 200 MB file: 100 MB and more)
AHEAD = 16
# The most of an answer read whole into memory (JSON, a configuration
# file), counted as it is unpacked: 1 MB on the wire can be 1 GB of zeros.
# Downloads have their own limits
WHOLE_MAX = 16 * 1024 * 1024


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


class WSMsgType(enum.Enum):
    TEXT = 1
    CLOSED = 8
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
    import tornado
    return heartbeat if tornado.version_info >= (6, 5) else heartbeat * 2


class ClientTimeout:
    def __init__(self, total: Optional[float] = None,
                 sock_read: Optional[float] = None, **_kw: Any) -> None:
        self.total = total
        self.sock_read = sock_read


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


class ClientResponse:
    def __init__(self, code: int, headers: Any,
                 queue: "asyncio.Queue[Optional[bytes]]",
                 task: "asyncio.Future[Any]", client: "_Client") -> None:
        self._room = client.room
        self.status = code
        self.headers = headers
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
                self._client.check()
                r = self._task.result()
                if r.code == 599:
                    # Cut off partway
                    raise ClientConnectionError(str(r.error or "no answer"))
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


class _Request:
    """`async with session.get(...) as r`: the request runs on entering,
    which returns once the headers are in; the body streams after."""

    def __init__(self, method: str, url: str, headers: Optional[Dict] = None,
                 json: Any = None, data: Any = None,
                 timeout: Optional[ClientTimeout] = None,
                 params: Optional[Dict] = None) -> None:
        self.method = method.upper()
        self.url = url
        if params:
            from urllib.parse import urlencode
            self.url += ("&" if "?" in url else "?") + urlencode(params)
        self.headers = dict(headers or {})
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

    async def __aenter__(self) -> ClientResponse:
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
                                 "headers": httputil.HTTPHeaders()}

        def on_header(line: str) -> None:
            self._heard = True
            if line.startswith("HTTP/"):
                state["code"] = httputil.parse_response_start_line(
                    line.strip()).code
                state["headers"] = httputil.HTTPHeaders()
            elif line.strip() == "":
                if not got_headers.done():
                    got_headers.set_result(True)
            else:
                state["headers"].parse_line(line)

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
            follow_redirects=self.method == "GET" and not secret,
            request_timeout=self.timeout, connect_timeout=20.,
            allow_nonstandard_methods=True,
            header_callback=on_header, streaming_callback=on_chunk)
        # A client of its own: the shared one is Moonraker's too, with 10
        # places, and gives no way to end one transfer
        client = self._client = _Client(force_instance=True,
                                        max_body_size=1024 * 1024 * 1024)
        client.room = room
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
            client.check()
            r = task.result()
            if r.code == 599:
                # No answer at all (refused, timed out): raised, as aiohttp
                # does
                raise ClientConnectionError(str(r.error or "no answer"))
            return ClientResponse(r.code, r.headers, q, task, client)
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


class _Client(simple_httpclient.SimpleAsyncHTTPClient):
    """Tornado's client for one request, whose connection can be closed."""

    _conn: Any = None
    ended_by = ""       # why abort() ended it
    room: Any = None    # (an asyncio.Event; _Request sets it)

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

        def connect(*a: Any, **kw: Any) -> Any:
            self._conn = Paced(*a, **kw)
            return self._conn
        return connect

    def check(self) -> None:
        """Raises why abort() ended the request, if it did."""
        if self.ended_by:
            raise ClientConnectionError(self.ended_by)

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


class ClientConnectionError(Exception):
    pass


class AnswerTooBig(ClientConnectionError):
    pass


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


def why(e: BaseException) -> str:
    """A failed connection in words a user can act on (the same words
    standalone's scan uses)."""
    import asyncio
    import socket
    text = str(e)
    low = text.lower()
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)) or \
            "timeout" in low or "timed out" in low:
        return T("moonraker.why.timeout", "No answer: timed out")
    if isinstance(e, socket.gaierror) or "name or service not known" in low \
            or "nodename nor servname" in low:
        return T("moonraker.why.name",
                 "Unknown name: use the IP address")
    if isinstance(e, ConnectionRefusedError) or "refused" in low:
        return T("moonraker.why.refused",
                 "No printer answered at this address.")
    code = getattr(e, "code", None)
    if code in (401, 403):
        return T("moonraker.why.login", "Moonraker wants a login (API key, "
                 "or user name and password)")
    if isinstance(e, (ConnectionError, OSError)) or \
            type(e).__name__ == "StreamClosedError":
        return T("moonraker.why.lost", "Connection lost")
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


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
        msg = await self._conn.read_message()
        if msg is None:
            self.closed = True
            return _Msg(WSMsgType.CLOSED)
        if isinstance(msg, bytes):
            return _Msg(WSMsgType.ERROR if not msg else WSMsgType.TEXT,
                        msg.decode("utf-8", "replace"))
        return _Msg(WSMsgType.TEXT, msg)

    async def send_json(self, data: Any) -> None:
        if self.closed:
            raise ClientConnectionError("websocket closed")
        try:
            await self._conn.write_message(jsonlib.dumps(data))
        except websocket.WebSocketClosedError as e:
            self.closed = True
            raise ClientConnectionError("websocket closed") from e

    async def close(self) -> None:
        if not self.closed:
            self.closed = True
            let_go(self._conn)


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
    def __init__(self) -> None:
        self.closed = False

    def request(self, method: str, url: str, **kw: Any) -> _Request:
        return _Request(method, url, **kw)

    def get(self, url: str, **kw: Any) -> _Request:
        return _Request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> _Request:
        return _Request("POST", url, **kw)

    async def ws_connect(self, url: str, heartbeat: Optional[float] = None,
                         max_msg_size: int = 4 * 1024 * 1024,
                         **_kw: Any) -> ClientWebSocketResponse:
        coming = asyncio.ensure_future(websocket.websocket_connect(
            httpclient.HTTPRequest(url, connect_timeout=20.),
            ping_interval=heartbeat, ping_timeout=ping_timeout(heartbeat),
            max_message_size=max_msg_size))
        try:
            conn = await asyncio.shield(coming)
        except asyncio.CancelledError:
            # Given up on: Tornado goes on connecting, and that connection
            # would stay open with nobody to close it
            coming.add_done_callback(_close_unwanted)
            raise
        return ClientWebSocketResponse(conn)

    async def close(self) -> None:
        self.closed = True
