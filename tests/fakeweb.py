# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Web servers and browsers for the tests.

The stand-in printers and servers run on Pushraker's own web server
(pushraker.standalone.webserver), with websockets added here:

    from fakeweb import web, TestClient, TestServer

What asks it things (TestClient, ClientSession) is written on plain sockets,
and shares nothing with Pushraker's client or Tornado: a mistake in one of
them doesn't hide the same mistake in the other."""

import asyncio
import base64
import gzip
import hashlib
import http.cookies
import json
import os
import struct
import sys
import types
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "src"))
from tornado import netutil  # noqa: E402
from pushraker.standalone import webserver  # noqa: E402
from pushraker.webclient import WSMsgType  # noqa: E402

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _Msg:
    def __init__(self, type_, data=None):
        self.type, self.data = type_, data

    def json(self):
        return json.loads(self.data)


class WebSocketResponse(webserver.StreamResponse):
    """A websocket's server side: text messages, pings answered."""

    def __init__(self, heartbeat=None):
        super().__init__(101)
        self.closed = False
        self._stream = None
        self.pings = 0

    async def prepare(self, request, body=b""):
        key = request.headers["Sec-WebSocket-Key"].encode()
        self.prepared = True
        self._conn = request.conn
        self._stream = request.conn.detach()
        await self._stream.write(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Accept: "
            + base64.b64encode(hashlib.sha1(key + GUID).digest())
            + b"\r\n\r\n")

    async def send(self, request):
        """(Its handler has returned.)"""
        await self.close()

    async def _frame(self, op, data):
        n = len(data)
        head = bytes([0x80 | op]) + (
            bytes([n]) if n < 126 else b"\x7e" + struct.pack("!H", n)
            if n < 65536 else b"\x7f" + struct.pack("!Q", n))
        try:
            await self._stream.write(head + data)
        except OSError:
            self.closed = True
            raise ConnectionResetError("websocket closed") from None

    async def send_str(self, text):
        if self.closed:
            raise ConnectionResetError("websocket closed")
        await self._frame(1, text.encode())

    async def send_json(self, data):
        await self.send_str(json.dumps(data))

    async def receive(self):
        got = b""
        try:
            while not self.closed:
                a, b = await self._stream.read_bytes(2)
                n = b & 127
                if n == 126:
                    n, = struct.unpack("!H", await self._stream.read_bytes(2))
                elif n == 127:
                    n, = struct.unpack("!Q", await self._stream.read_bytes(8))
                assert b & 128, "a client's messages are masked"
                mask = await self._stream.read_bytes(4)
                data = await self._stream.read_bytes(n) if n else b""
                data = bytes(x ^ mask[i & 3] for i, x in enumerate(data))
                op = a & 15
                if op == 8:
                    await self.close()
                elif op == 9:
                    self.pings += 1
                    await self._frame(10, data)
                elif op in (0, 1, 2):
                    got += data
                    if a & 128:
                        return _Msg(WSMsgType.TEXT, got.decode())
        except OSError:
            pass
        self.closed = True
        return _Msg(WSMsgType.CLOSED)

    async def receive_json(self):
        return (await self.receive()).json()

    def __aiter__(self):
        return self

    async def __anext__(self):
        m = await self.receive()
        if m.type == WSMsgType.CLOSED:
            raise StopAsyncIteration
        return m

    async def close(self):
        if self._stream is None or self._stream.closed():
            self.closed = True
            return
        if not self.closed:
            self.closed = True
            try:
                await self._frame(8, struct.pack("!H", 1000))
            except OSError:
                pass
        self._stream.close()


class UnixSite(webserver._Site):
    """A program's socket on this computer (Tailscale's)."""

    def __init__(self, runner, path):
        super().__init__(runner)
        self.path = path

    def _sockets(self):
        return [netutil.bind_unix_socket(self.path)]


class HTTPForbidden(webserver.HTTPException):
    code = 403


class HTTPServiceUnavailable(webserver.HTTPException):
    code = 503


# The server's names, with websockets and what only the stand-ins need
web = types.SimpleNamespace(**{k: v for k, v in vars(webserver).items()
                               if not k.startswith("_")},
                            WebSocketResponse=WebSocketResponse,
                            UnixSite=UnixSite, HTTPForbidden=HTTPForbidden,
                            HTTPServiceUnavailable=HTTPServiceUnavailable,
                            WSMsgType=WSMsgType)


class TestServer:
    __test__ = False

    def __init__(self, app, host="127.0.0.1", port=0):
        self.app, self.host, self.port = app, host, port
        self.runner = None

    async def start_server(self):
        if self.runner is not None:
            return
        # (a stand-in's handler that waits for ever is ended at once)
        self.runner = web.AppRunner(self.app, stopping=.1)
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.host, self.port)
        await site.start()
        self.port = site.port

    def make_url(self, path):
        return f"http://{self.host}:{self.port}{path}"

    async def close(self):
        runner, self.runner = self.runner, None
        if runner is not None:
            await runner.cleanup()


class Headers(dict):
    """By name in any case; getall: every line of one."""

    def __init__(self, lines):
        super().__init__()
        self.lines = lines
        for k, v in lines:
            self.setdefault(k.lower(), v)

    def __getitem__(self, k):
        return super().__getitem__(k.lower())

    def get(self, k, default=None):
        return super().get(k.lower(), default)

    def __contains__(self, k):
        return super().__contains__(k.lower())

    def getall(self, k, default=()):
        return [v for n, v in self.lines if n.lower() == k.lower()] \
            or list(default)


class Answer:
    unpack = True

    def __init__(self, url, status, headers, reader, writer, method):
        self.url, self.status, self.headers = url, status, headers
        self._r, self._w, self._method = reader, writer, method
        self.content = self
        self.content_type = headers.get("Content-Type", "").split(";")[0]
        self._body = self._left = None
        self._over = False
        self.cookies = http.cookies.SimpleCookie()
        for line in headers.getall("Set-Cookie"):
            self.cookies.load(line)

    async def _piece(self):
        """The next piece of the body, b"" at its end. ConnectionError: it
        was cut off."""
        if self._over or self._method == "HEAD" or self.status in (204, 304):
            return b""
        try:
            if "chunked" in self.headers.get("Transfer-Encoding", ""):
                n = int(await self._r.readuntil(b"\r\n"), 16)
                data = await self._r.readexactly(n)
                assert await self._r.readexactly(2) == b"\r\n"
            elif "Content-Length" in self.headers:
                if self._left is None:
                    self._left = int(self.headers["Content-Length"])
                data = await self._r.read(min(65536, self._left)) \
                    if self._left else b""
                self._left -= len(data)
                if not data and self._left:
                    raise ConnectionResetError("cut off")
            else:
                data = await self._r.read(65536)
        except asyncio.IncompleteReadError:
            raise ConnectionResetError("cut off") from None
        self._over = not data
        return data

    async def _whole(self):
        if self._body is None:
            got = [await self._piece()]
            while got[-1]:
                got.append(await self._piece())
            self._body = b"".join(got)
            self.close()
            if self.unpack and self.headers.get(
                    "Content-Encoding") == "gzip":
                self._body = gzip.decompress(self._body)
        return self._body

    def __await__(self):
        async def me():
            return self
        return me().__await__()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        self.close()

    async def read(self, n=None):
        """All of it; with n (r.content.read(n)): some, at most n bytes."""
        if n is None:
            return await self._whole()
        held = self.__dict__.setdefault("_held", bytearray())
        if not held:
            held += await self._piece()
        out = bytes(held[:n])
        del held[:n]
        return out

    async def iter_chunked(self, n):
        while True:
            data = await self.read(n)
            if not data:
                return
            yield data

    async def text(self):
        return (await self._whole()).decode("utf-8", "replace")

    async def json(self, content_type=None):
        return json.loads(await self._whole())

    def close(self):
        self._w.close()

    release = close


class _Asked:
    """`await s.get(...)` and `async with s.get(...)`, both."""

    def __init__(self, coro):
        self._coro = coro

    def __await__(self):
        return self._coro.__await__()

    async def __aenter__(self):
        self._r = await self._coro
        return self._r

    async def __aexit__(self, *a):
        self._r.close()


class ClientSession:
    def __init__(self):
        self.cookie_jar = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def close(self):
        pass

    def request(self, method, url, **kw):
        return _Asked(self._request(method, str(url), **kw))

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def delete(self, url, **kw):
        return self.request("DELETE", url, **kw)

    def head(self, url, **kw):
        return self.request("HEAD", url, allow_redirects=False, **kw)

    async def _request(self, method, url, headers=None, json=None, data=None,
                       allow_redirects=True, params=None,
                       auto_decompress=True):
        for _n in range(10):
            r = await self._ask(method, url, headers, json, data, params)
            r.unpack = auto_decompress
            to = r.headers.get("Location")
            if not allow_redirects or r.status not in (
                    301, 302, 303, 307, 308) or not to:
                return r
            r.close()
            url, params = urllib.parse.urljoin(url, to), None
            if r.status < 307 and method != "HEAD":
                method, json, data = "GET", None, None
        raise RuntimeError("too many redirects")

    async def _ask(self, method, url, headers, js, data, params):
        u = urllib.parse.urlsplit(url)
        path = urllib.parse.quote(u.path or "/", safe="/%:@!$&'()*+,;=~")
        query = urllib.parse.quote(u.query, safe="/%:@!$&'()*+,;=~?")
        if params:
            query += "&" * bool(query) + urllib.parse.urlencode(params)
        head = {"Host": u.netloc, "Accept": "*/*",
                "Accept-Encoding": "gzip, deflate",
                "User-Agent": "tests/1.0", "Connection": "close"}
        if self.cookie_jar:
            head["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in self.cookie_jar.items())
        body = None
        if js is not None:
            body = json.dumps(js).encode()
            head["Content-Type"] = "application/json"
        elif isinstance(data, dict):
            body = urllib.parse.urlencode(data).encode()
            head["Content-Type"] = "application/x-www-form-urlencoded"
        elif isinstance(data, (str, bytes)):
            body = data.encode() if isinstance(data, str) else data
            head["Content-Type"] = "application/octet-stream"
        elif data is not None:
            head["Transfer-Encoding"] = "chunked"
        if body is not None or data is None and method in (
                "POST", "PUT", "PATCH"):
            head["Content-Length"] = str(len(body or b""))
        for k, v in dict(headers or {}).items():
            for had in [h for h in head if h.lower() == str(k).lower()]:
                del head[had]
            head[str(k)] = str(v)
        r, w = await asyncio.open_connection(u.hostname, u.port or 80,
                                             limit=1 << 20)
        w.write("".join([f"{method} {path}{'?' * bool(query)}{query} "
                         "HTTP/1.1\r\n"]
                        + [f"{k}: {v}\r\n" for k, v in head.items()]
                        + ["\r\n"]).encode("utf-8") + (body or b""))

        async def sending():
            try:
                async for piece in data:
                    w.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                    await w.drain()
                w.write(b"0\r\n\r\n")
                await w.drain()
            except OSError:
                pass
        sends = asyncio.ensure_future(sending()) \
            if head.get("Transfer-Encoding") else None
        try:
            while True:
                top = (await r.readuntil(b"\r\n\r\n")).decode("utf-8")
                first, *lines = top.strip().split("\r\n")
                status = int(first.split()[1])
                if status != 100:
                    break
        except asyncio.IncompleteReadError:
            w.close()
            raise ConnectionResetError("no answer") from None
        except BaseException:
            w.close()
            raise
        finally:
            if sends is not None:
                sends.cancel()
        answer = Answer(url, status, Headers(
            [(k.strip(), v.strip()) for k, _, v in (
                x.partition(":") for x in lines)]), r, w, method)
        for k, m in answer.cookies.items():
            if m["max-age"] == "0" or m["expires"].startswith("Thu, 01 Jan "
                                                              "1970"):
                self.cookie_jar.pop(k, None)
            else:
                self.cookie_jar[k] = m.value
        return answer


class TestClient(ClientSession):
    """A browser at a TestServer: it asks by path."""

    __test__ = False

    def __init__(self, server):
        super().__init__()
        self.server = server
        self.session = self

    host = property(lambda self: self.server.host)
    port = property(lambda self: self.server.port)

    async def start_server(self):
        await self.server.start_server()

    async def close(self):
        await self.server.close()

    def make_url(self, path):
        return self.server.make_url(path)

    def request(self, method, url, **kw):
        url = str(url)
        return super().request(method, url if "://" in url
                               else self.make_url(url), **kw)
