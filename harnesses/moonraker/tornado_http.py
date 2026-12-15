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

import enum
import json as jsonlib
import secrets
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from tornado import httpclient, websocket


class WSMsgType(enum.Enum):
    TEXT = 1
    CLOSED = 8
    ERROR = 258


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
    def __init__(self, body: bytes) -> None:
        self._body = body

    async def iter_chunked(self, n: int) -> AsyncIterator[bytes]:
        for i in range(0, len(self._body), n):
            yield self._body[i:i + n]


class ClientResponse:
    def __init__(self, r: httpclient.HTTPResponse) -> None:
        self.status = r.code
        self.headers = r.headers
        self._body = r.body or b""
        self.content = _Content(self._body)

    async def read(self) -> bytes:
        return self._body

    async def text(self) -> str:
        return self._body.decode("utf-8", "replace")

    async def json(self, content_type: Any = None) -> Any:
        text = self._body.decode("utf-8", "replace").strip()
        return jsonlib.loads(text) if text else None


class _Request:
    """`async with session.get(...) as r`: the request runs on entering."""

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

    async def __aenter__(self) -> ClientResponse:
        body = self.body
        if body is None and self.method in ("POST", "PUT", "PATCH"):
            body = b""
        req = httpclient.HTTPRequest(
            self.url, method=self.method, headers=self.headers, body=body,
            request_timeout=self.timeout, connect_timeout=20.,
            allow_nonstandard_methods=True)
        r = await httpclient.AsyncHTTPClient(
            max_body_size=1024 * 1024 * 1024).fetch(req, raise_error=False)
        if r.code == 599:
            # No answer at all (refused, timed out): raised, as aiohttp does
            raise ClientConnectionError(str(r.error or "no answer"))
        return ClientResponse(r)

    async def __aexit__(self, *_a: Any) -> None:
        return None


class ClientConnectionError(Exception):
    pass


def why(e: BaseException) -> str:
    """A failed connection in words a user can act on (the same words
    standalone's scan uses)."""
    import asyncio
    import socket
    text = str(e)
    low = text.lower()
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)) or \
            "timeout" in low or "timed out" in low:
        return "No answer: timed out"
    if isinstance(e, socket.gaierror) or "name or service not known" in low \
            or "nodename nor servname" in low:
        return "Unknown name: use the IP address"
    if isinstance(e, ConnectionRefusedError) or "refused" in low:
        return "Connection refused"
    code = getattr(e, "code", None)
    if code in (401, 403):
        return "Moonraker wants a login (API key, or user name and password)"
    if isinstance(e, (ConnectionError, OSError)) or \
            type(e).__name__ == "StreamClosedError":
        return "Connection lost"
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


class _Msg:
    def __init__(self, type_: WSMsgType, data: Any = None) -> None:
        self.type = type_
        self.data = data

    def json(self) -> Any:
        return jsonlib.loads(self.data)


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
            self._conn.close()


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
        conn = await websocket.websocket_connect(
            httpclient.HTTPRequest(url, connect_timeout=20.),
            ping_interval=heartbeat, ping_timeout=heartbeat and heartbeat * 2,
            max_message_size=max_msg_size)
        return ClientWebSocketResponse(conn)

    async def close(self) -> None:
        self.closed = True
