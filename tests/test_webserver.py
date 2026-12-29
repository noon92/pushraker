#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone's web server (pushraker.standalone.webserver): its limits, and
what it answers to requests that are cut off, too large, too slow or odd; and
what the web client (pushraker.webclient) does with the same.

  python3 tests/test_webserver.py [test_name ...]     (needs tornado)"""

import asyncio
import gzip
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)
try:
    import tornado  # noqa: F401
except ImportError:
    print("tornado isn't installed: skipped")
    sys.exit(0)
from fakeweb import ClientSession, TestServer, web  # noqa: E402
from pushraker import webclient  # noqa: E402
from pushraker.standalone import webserver  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


class limits:
    """Shorter ones, for a test."""

    def __init__(self, **k):
        self.k = k

    def __enter__(self):
        self.was = {n: getattr(webserver, n) for n in self.k}
        vars(webserver).update(self.k)

    def __exit__(self, *a):
        vars(webserver).update(self.was)


async def raw(port, data, wait=5., more=None):
    """What comes back until the connection is closed; None: it wasn't."""
    r, w = await asyncio.open_connection("127.0.0.1", port)
    try:
        w.write(data)
        if more is not None:
            await more(w)
        return await asyncio.wait_for(r.read(), wait)
    except asyncio.TimeoutError:
        return None
    except ConnectionError as e:
        return repr(e).encode()
    finally:
        w.close()


def ask(method, path, more="", body=b"", close=True):
    return (f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            + "Connection: close\r\n" * close + more
            + (f"Content-Length: {len(body)}\r\n" if body else "")
            + "\r\n").encode() + body


def an_app(**k):
    app = web.Application(**k)

    async def echo(request):
        return web.json_response({"got": len(await request.read())})

    async def refuse(_request):
        return web.json_response({"error": "no"}, status=401)
    app.router.add_post("/echo", echo)
    app.router.add_post("/refuse", refuse)
    app.router.add_get("/hi", lambda r: web.Response(text="hi"))
    return app


async def test_bodies():
    print("Bodies: too large, unasked for, slow")
    srv = TestServer(an_app(client_max_size=100_000))
    await srv.start_server()
    try:
        got = await raw(srv.port, ask("POST", "/echo", body=b"x" * 90_000))
        check("one under the limit is read", b'{"got": 90000}' in got, got)
        got = await raw(srv.port, ask("POST", "/echo", body=b"x" * 3_000_000))
        check("one over it: 413, and the sender sees it",
              got.startswith(b"HTTP/1.1 413 "), got[:200])

        async def chunks(w):
            for _ in range(30):
                w.write(b"2000\r\n" + b"x" * 0x2000 + b"\r\n")
                await w.drain()
            w.write(b"0\r\n\r\n")
        got = await raw(srv.port, ask(
            "POST", "/echo", "Transfer-Encoding: chunked\r\n"), more=chunks)
        check("one that doesn't say its size: 413 as well",
              got.startswith(b"HTTP/1.1 413 "), got[:200])
        got = await raw(srv.port, ask(
            "POST", "/echo", "Content-Encoding: gzip\r\n",
            gzip.compress(b"0" * (80 << 20))), wait=20)
        check("a small one that unpacks into a huge one: 413",
              got.startswith(b"HTTP/1.1 413 "), got[:200])
        got = await raw(srv.port, ask("POST", "/refuse",
                                      body=b"x" * 5_000_000))
        check("refused unread: the sender sees why",
              b"401" in got[:20] and b'"no"' in got, got[:200])
        with limits(LINGER=.3):
            t = time.monotonic()
            got = await raw(srv.port, ask(
                "POST", "/refuse", "Content-Length: 99999\r\n") + b"x")
            check("...and one that never sends the rest is closed",
                  got is not None and b'"no"' in got
                  and time.monotonic() - t < 3, got)
        with limits(BODY_QUIET=.3):
            got = await raw(srv.port, ask(
                "POST", "/echo", "Content-Length: 99\r\n") + b"x")
            check("a body that stops coming: 408, closed",
                  (got or b"").startswith(b"HTTP/1.1 408 "), got)
    finally:
        await srv.close()


async def test_unread_waits():
    print("A body nobody reads yet isn't taken into memory")
    go = asyncio.Event()
    app = web.Application(client_max_size=1 << 30)

    async def slow(request):
        await go.wait()
        return web.json_response({"got": len(await request.read())})
    app.router.add_post("/slow", slow)
    srv = TestServer(app)
    await srv.start_server()
    size = 64 << 20
    sent = 0
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(ask("POST", "/slow", f"Content-Length: {size}\r\n"))

        async def send():
            nonlocal sent
            piece = b"x" * (1 << 20)
            while sent < size:
                w.write(piece)
                await w.drain()
                sent += len(piece)
        task = asyncio.ensure_future(send())
        await asyncio.sleep(.5)
        held = sent
        check("the sender is held up", held < size / 2, held)
        go.set()
        got = await asyncio.wait_for(r.read(), 20)
        await task
        check("...and all of it arrives then",
              json.loads(got.split(b"\r\n\r\n")[1]) == {"got": size}, got)
    finally:
        w.close()
        await srv.close()


async def test_headers():
    print("Headers: slow, huge, odd")
    with limits(IDLE=.4):
        srv = TestServer(an_app())
        await srv.start_server()
    logging.getLogger("tornado").setLevel(logging.ERROR)
    try:
        async def drip(w):
            for _ in range(8):
                w.write(b"X-A: b\r\n")
                await asyncio.sleep(.1)
        got = await raw(srv.port, b"GET /hi HTTP/1.1\r\nHost: x\r\n",
                        more=drip)
        check("headers that come drop by drop: closed", got is not None
              and b"200" not in got, got)
        got = await raw(srv.port, b"")
        check("a connection that asks for nothing: closed", got == b"", got)
        got = await raw(srv.port, ask("GET", "/hi", close=False))
        check("...and one kept open after an answer",
              (got or b"").endswith(b"hi"), got)
        got = await raw(srv.port, ask("GET", "/hi", "X-A: " + "a" * 70_000
                                      + "\r\n"))
        check("headers of over 64 KB: not answered", got is not None
              and b"200" not in got, got)
        got = await raw(srv.port, b"GET /hi HTTP/1.1\r\n\r\n")
        check("no Host header: 400", got.startswith(b"HTTP/1.1 400 "), got)
        got = await raw(srv.port, ask(
            "POST", "/echo", "Content-Length: 3\r\nTransfer-Encoding: "
            "chunked\r\n") + b"0\r\n\r\n")
        check("two sizes for one body: 400", got.startswith(
            b"HTTP/1.1 400 "), got)
        # Two requests at once on one connection: both, in order
        got = await raw(srv.port, ask("GET", "/hi", close=False)
                        + ask("GET", "/no"))
        check("two requests on a connection", got.index(b" 200 ")
              < got.index(b" 404 "), got)
    finally:
        await srv.close()


async def test_answers():
    print("Routes and answers")
    app = an_app()
    seen = []

    async def named(request):
        seen.append((request.match_info, request.path, dict(request.query)))
        return web.Response(text="x")

    async def boom(_request):
        raise ValueError("a secret /home/steve")

    async def to(request):
        raise web.HTTPFound("/login?next=" + request.path)

    async def cookie(_request):
        r = web.HTTPFound("/")
        r.set_cookie("a", "b.c", max_age=60, httponly=True, samesite="Lax")
        raise r
    app.router.add_get("/n/{pid}/x", named)
    app.router.add_get("/r/{name:.+}", named)
    app.router.add_get("/boom", boom)
    app.router.add_get("/to/{x}", to)
    app.router.add_get("/cookie", cookie)
    srv = TestServer(app)
    await srv.start_server()
    s = ClientSession()
    url = srv.make_url
    try:
        await s.get(url("/n/a%2Fb%20c/x?q=1&q=2&e="))
        check("an address's parts and arguments", seen[-1] == (
            {"pid": "a/b c"}, "/n/a/b c/x", {"q": "1", "e": ""}), seen[-1:])
        await s.get(url("/r/a/%D1%89"))
        check("the rest of an address", seen[-1][0] == {"name": "a/\u0449"},
              seen[-1])
        r = await s.request("PUT", url("/hi"))
        check("another method: 405, and which ones there are",
              r.status == 405 and r.headers["Allow"] == "GET,HEAD",
              (r.status, r.headers.lines))
        r = await s.head(url("/hi"))
        check("HEAD: the headers of a GET", r.status == 200
              and r.headers["Content-Length"] == "2"
              and await r.read() == b"", r.headers.lines)
        logging.disable(logging.CRITICAL)
        r = await s.get(url("/boom"))
        logging.disable(logging.NOTSET)
        check("an error of ours: 500, not a word of it", r.status == 500
              and "secret" not in await r.text())
        got = await raw(srv.port, ask("GET", "/to/a%0d%0aX-Bad:%201%25"))
        check("a line's end in an address never ends a header's",
              b"\r\nX-Bad" not in got
              and b"next=/to/a%0D%0AX-Bad:%201%25\r\n" in got, got)
        r = await s.get(url("/cookie"), allow_redirects=False)
        line = r.headers["Set-Cookie"].lower()
        check("a cookie", line.startswith("a=b.c;") and all(
            x in line for x in ("httponly", "max-age=60", "path=/",
                                "samesite=lax")), line)
    finally:
        logging.disable(logging.NOTSET)
        await srv.close()


async def test_file():
    print("A file, and a download that goes on where it was broken off")
    data = os.urandom(700_000)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.zip")
        with open(path, "wb") as f:
            f.write(data)
        app = web.Application()
        app.router.add_get("/f", lambda r: web.FileResponse(path, headers={
            "Content-Type": "application/zip"}))
        srv = TestServer(app)
        await srv.start_server()
        s = ClientSession()
        try:
            url = srv.make_url("/f")
            r = await s.get(url)
            tag = r.headers["ETag"]
            check("whole", await r.read() == data
                  and r.headers["Content-Type"] == "application/zip")
            r = await s.get(url, headers={"Range": "bytes=699990-"})
            check("its end", r.status == 206 and await r.read() == data[-10:]
                  and r.headers["Content-Range"]
                  == "bytes 699990-699999/700000", r.headers.lines)
            r = await s.get(url, headers={"Range": "bytes=-4"})
            check("its last bytes", await r.read() == data[-4:])
            r = await s.get(url, headers={"Range": "bytes=5-9",
                                          "If-Range": '"other"'})
            check("another file since: whole", r.status == 200
                  and await r.read() == data)
            r = await s.get(url, headers={"Range": "bytes=700000-"})
            check("past its end: 416", r.status == 416
                  and r.headers["Content-Range"] == "bytes */700000",
                  (r.status, r.headers.lines))
            r = await s.get(url, headers={"If-None-Match": tag})
            check("the same as the one there: 304", r.status == 304)
            r = await s.head(url)
            check("only asked about", r.headers["Content-Length"]
                  == "700000")
            os.remove(path)
            r = await s.get(url)
            check("gone: 404", r.status == 404)
        finally:
            await srv.close()


async def test_stream_and_stop():
    print("Whoever watches goes; the server stops")
    ended = asyncio.Event()
    app = an_app()

    async def stream(request):
        r = web.StreamResponse(headers={"Content-Type": "video/mp4"})
        await r.prepare(request)
        try:
            while True:
                await r.write(b"x" * 1000)
                await asyncio.sleep(.02)
        except ConnectionResetError:
            ended.set()
        return r
    app.router.add_get("/stream", stream)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    s = ClientSession()
    r = await s.get(f"http://127.0.0.1:{site.port}/stream")
    await r.content.read(10)
    r.close()
    await asyncio.wait_for(ended.wait(), 5)
    check("a page closed: its stream ends", ended.is_set())
    idle_r, idle = await asyncio.open_connection("127.0.0.1", site.port)
    idle.write(ask("GET", "/hi", close=False))
    await idle_r.readuntil(b"hi")
    t = time.monotonic()
    await asyncio.wait_for(runner.cleanup(), 10)
    check("stopped at once, with a connection still open",
          time.monotonic() - t < 2 and await idle_r.read() == b"")
    idle.close()
    with socket.socket() as so:
        check("...and the port is free",
              so.connect_ex(("127.0.0.1", site.port)) != 0)


async def test_client():
    print("The web client")
    app = web.Application()
    seen, at_once = [], [0, 0]

    async def any_(request):
        seen.append(request)
        if request.path == "/to":
            raise web.HTTPFound("/there")
        if request.path == "/500":
            return web.Response(status=500)
        if request.path == "/slow":
            at_once[0] += 1
            at_once[1] = max(at_once)
            await asyncio.sleep(.1)
            at_once[0] -= 1
        if request.path == "/reset":
            r = web.StreamResponse()
            r.content_length = 1000
            await r.prepare(request)
            await r.write(b"x")
            request.conn.stream.socket.setsockopt(
                socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
            request.conn.stream.close()
            return r
        r = web.Response(text="ok")
        r.headers.add("X-Two", "1")
        r.headers.add("X-Two", "2")
        return r
    app.router.add_route("*", "/{x:.*}", any_)
    srv = TestServer(app)
    await srv.start_server()
    url = srv.make_url
    to = webclient.ClientTimeout(total=5)
    try:
        async with webclient.ClientSession() as s:
            async with s.get(url("/a b\u0449?x=y z"), timeout=to) as r:
                check("a space and a letter in an address",
                      seen[-1].path == "/a b\u0449" and
                      seen[-1].query == {"x": "y z"}, seen[-1].raw_path)
                check("a header that comes twice",
                      r.headers.getall("x-two") == ["1", "2"],
                      r.headers.getall("x-two"))
            login = url("/x").replace("//", "//me:p%40ss@")
            async with s.get(login, timeout=to):
                pass
            check("a login in an address: as a header",
                  seen[-1].headers.get("Authorization")
                  == "Basic bWU6cEBzcw==" and "@" not in seen[-1].host,
                  seen[-1].headers.get("Authorization"))
            async with s.get(url("/to"), timeout=to) as r:
                check("a redirect is followed", r.status == 200)
            for what, kw in (("not when it shouldn't",
                              {"allow_redirects": False}),
                             ("nor with a key",
                              {"headers": {"X-Api-Key": "K"}})):
                async with s.get(url("/to"), timeout=to, **kw) as r:
                    check(f"...{what}", r.status == 302, r.status)
            for path, status in (("/to", 302), ("/500", 500), ("/x", 200)):
                try:
                    await s.ws_connect(url(path).replace("http", "ws"))
                    got = None
                except webclient.WSServerHandshakeError as e:
                    got = e.status
                check(f"no websocket there: {status}", got == status, got)
            line = seen[-1].conn is not None and seen[-1].headers
            check("...asked with the usual headers",
                  line.get("Sec-WebSocket-Version") == "13")
            t = time.monotonic()
            try:
                async with s.get(url("/reset"),
                                 timeout=webclient.ClientTimeout(total=8)
                                 ) as r:
                    await r.read()
                e = None
            except webclient.ClientError as x:
                e = x
            check("cut off partway: an error at once", e is not None
                  and time.monotonic() - t < 4, (e, time.monotonic() - t))
            with socket.socket() as so:
                so.bind(("127.0.0.1", 0))
                dead = so.getsockname()[1]
            try:
                async with s.get(f"http://127.0.0.1:{dead}/", timeout=to):
                    e = None
            except webclient.ClientConnectorError as x:
                e = x
            check("nobody there: said so, as a system's error too",
                  isinstance(e, OSError) and "Cannot connect" in str(e), e)
            try:
                async with s.get(url("/slow"), timeout=webclient
                                 .ClientTimeout(total=.03)):
                    e = None
            except asyncio.TimeoutError as x:
                e = x
            check("no answer in time: a timeout", e is not None)
        was, webclient.PLACES = webclient.PLACES, 3
        try:
            await asyncio.sleep(.2)
            at_once[:] = [0, 0]
            async with webclient.ClientSession() as s:
                async def one():
                    async with s.get(url("/slow"), timeout=to) as r:
                        return await r.text()
                got = await asyncio.gather(*(one() for _ in range(9)))
            check("many at once: only so many, and all are answered",
                  got == ["ok"] * 9 and at_once[1] == 3, at_once)
        finally:
            webclient.PLACES = was
    finally:
        await srv.close()


async def test_socket_letters():
    print("What a websocket is asked with, letter for letter")
    got = asyncio.get_running_loop().create_future()

    async def serve(r, w):
        got.set_result(await r.readuntil(b"\r\n\r\n"))
        w.close()
    srv = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    try:
        await webclient.ClientSession().ws_connect(
            f"ws://127.0.0.1:{port}/websocket", timeout=5)
    except webclient.ClientError as e:
        check("closed without an answer: an error", True, e)
    head = await asyncio.wait_for(got, 5)
    check("Sec-WebSocket-Key, as the standard writes it (a printer's own web "
          "server may look for exactly that)",
          b"\r\nSec-WebSocket-Key: " in head
          and b"\r\nSec-WebSocket-Version: 13\r\n" in head, head)
    srv.close()


def test_earlier():
    print("Harnesses that still import aiohttp")
    code = r'''
import asyncio, sys
class Gone:                     # (as in a new Docker image)
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("aiohttp", "yarl") and not any(
                f is self for f in sys.meta_path[1:]):
            for f in sys.meta_path:
                if getattr(f, "stand_in", False):
                    return f.find_spec(name)
            raise ModuleNotFoundError(name, name=name)
sys.meta_path.insert(0, Gone())
sys.path.insert(0, sys.argv[1])
try:
    import aiohttp
    print("there already")
except ImportError:
    pass
from pushraker.standalone import earlier
earlier.ready(); earlier.ready()
from pushraker import webclient
async def main():
    import aiohttp, yarl
    shared = webclient.ClientSession()
    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(print)
    async with aiohttp.ClientSession(
            connector=shared.connector, connector_owner=False,
            cookie_jar=shared.cookie_jar, trace_configs=[trace]) as s:
        try:
            async with s.get(yarl.URL("http://127.0.0.1:9/a", encoded=True),
                    timeout=aiohttp.ClientTimeout(total=5)) as r:
                pass
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
            print("caught")
    print(aiohttp.WSMsgType.TEXT == 1, aiohttp.WSServerHandshakeError(500).status)
asyncio.run(main())
'''
    r = subprocess.run([sys.executable, "-c", code,
                        os.path.join(HERE, "..", "src")],
                       capture_output=True, text=True, timeout=60)
    check("they get Pushraker's client, by the names they use",
          r.stdout.split() == ["caught", "True", "500"],
          r.stdout + r.stderr[-600:])


def main():
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")
             and (not sys.argv[1:] or k in sys.argv[1:])]
    for t in tests:
        r = t()
        if asyncio.iscoroutine(r):
            asyncio.run(r)
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)


if __name__ == "__main__":
    main()
