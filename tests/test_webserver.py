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
import types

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


class Kept(logging.Handler):
    """What is logged meanwhile."""

    def __enter__(self):
        self.lines = []
        self.setFormatter(logging.Formatter("%(name)s %(message)s"))
        logging.getLogger().addHandler(self)
        self.was = logging.getLogger().level
        logging.getLogger().setLevel(logging.DEBUG)
        logging.getLogger("tornado").setLevel(logging.DEBUG)
        return self

    def emit(self, record):
        self.lines.append(self.format(record))

    def __exit__(self, *a):
        logging.getLogger().removeHandler(self)
        logging.getLogger().setLevel(self.was)

    @property
    def text(self):
        return "\n".join(self.lines)


FORM = "Content-Type: application/x-www-form-urlencoded\r\n"
GZIP = "Content-Encoding: gzip\r\n"


async def test_open_paths():
    print("What anybody may send without the password")
    from pushraker.standalone import host as hm
    with tempfile.TemporaryDirectory() as d:
        host = hm.Host(d)
        host.conf["password"] = hm.hash_password("pw")
        host._printer = lambda request: P
        seen = []

        async def acted(request):
            seen.append(request.get_args())
            return {}

        async def early():
            pass
        P = types.SimpleNamespace(
            keep_name=lambda: None, component=types.SimpleNamespace(
                _settings_early=early, _hook_for=lambda k: None,
                _hook_large=lambda k: None),
            shim=types.SimpleNamespace(endpoints={
                "/server/pushraker/" + n: (["POST"], acted, {})
                for n in ("hook", "mute_press")}))
        srv = TestServer(host.app())
        await srv.start_server()

        async def post(path, body, more="", close=True):
            t = time.monotonic()
            got = await raw(srv.port, ask("POST", path, more, body, close),
                            wait=20)
            return (got or b"")[:12], time.monotonic() - t, got
        try:
            for what, body in (("empty fields", b"a&" * 8_000_000),
                               ("fields", b"a=1&" * 4_000_000)):
                got, took, _ = await post("/login", gzip.compress(body, 9),
                                          FORM + GZIP)
                check(f"/login: 16 MB of {what} packed into 16 KB: 413, at "
                      "once", got == b"HTTP/1.1 413" and took < 1,
                      (got, took))
            got, _, all_ = await post("/login", b"a&" * 1500, FORM)
            check("...3 KB with 1500 fields: 413", got == b"HTTP/1.1 413",
                  all_)
            size = "Content-Length: 4\r\n"
            got = await raw(srv.port, ask("POST", "/login", FORM + size
                                          + size) + b"a=1&")
            check("its size said twice: 400", got.startswith(
                b"HTTP/1.1 400 "), got)
            got, _, all_ = await post(
                "/login", b"password=x",
                FORM.replace("\r\n", "; charset=zzz\r\n"))
            check("a charset nobody has: a wrong password, no error",
                  got == b"HTTP/1.1 401", all_)
            got, _, all_ = await post(
                "/login", b"--x\r\nContent-Disposition: form-data; "
                b'name="a"\r\n\r\n1\r\n' * 240 + b"--x--\r\n",
                "Content-Type: multipart/form-data; boundary=x\r\n")
            check("a form of too many parts: refused", got in (
                b"HTTP/1.1 400", b"HTTP/1.1 413"), all_)
            J = "Content-Type: application/json\r\n"
            big = gzip.compress(b'{"a": "' + b"x" * (8 << 20) + b'"}', 9)
            for path in ("/p/x/server/pushraker/hook",
                         "/p/x/server/pushraker/mute_press"):
                got, took, all_ = await post(path, big, J + GZIP)
                check(f"{path[-10:]}: 8 MB packed into 8 KB: 413, not done",
                      got == b"HTTP/1.1 413" and not seen and took < 1,
                      (got, seen, took))
                r = await post(path, b'{"a": 1}', J)
                check("...a small one is", seen == [{"a": 1}], (seen, r))
                seen.clear()
        finally:
            await srv.close()


async def test_letters():
    print("Letters beyond Latin-1 in a request")
    seen = []
    app = an_app()

    async def tell(request):
        seen.append((request.headers["X-Name"], request.cookies))
        return web.Response(text=request.headers["X-Name"])
    app.router.add_get("/tell", tell)
    srv = TestServer(app)
    await srv.start_server()
    try:
        with Kept() as log:
            name = "\u043f\u043e\u043a\u0430 \u20ac"
            r = await ClientSession().get(srv.make_url("/tell"), headers={
                "X-Name": name, "Cookie": f"other={name}; s=SECRET"})
            check("in a header and another program's cookie: as they are",
                  r.status == 200 and seen == [(name, {
                      "other": name, "s": "SECRET"})]
                  and await r.text() == name, (r.status, seen))
            got = await raw(srv.port, b"GET /tell HTTP/1.1\r\nHost: x\r\n"
                            b"Connection: close\r\nX-Name: a\xff\r\n\r\n")
            check("one that is no letter at all: answered too",
                  got.startswith(b"HTTP/1.1 200 "), got)
            got = await raw(srv.port, ask("GET", "/%ED%A0%80\xff?a=%ff"))
            check("...in an address: 404, and its line is in the log",
                  got.startswith(b"HTTP/1.1 404 ") and any(
                      "pushraker.access" in x and " 404 " in x
                      for x in log.lines), log.lines)
            for bad in (b"Cookie: s=SECRET\0\r\n", b"SECRET\r\n",
                        b"Content-Length: SECRET\r\n",
                        b"Content-Length: 1\r\nTransfer-Encoding: SECRET"
                        b"\r\n", b"SEC RET: SECRET\r\n"):
                got = await raw(srv.port, b"GET /hi HTTP/1.1\r\nHost: x\r\n"
                                + bad + b"\r\n")
                check(f"malformed ({bad[:14]!r}): refused",
                      (got or b"").startswith(b"HTTP/1.1 400 "), got)
        check("none of it is logged", "SECRET" not in log.text
              and "Malformed" in log.text, log.text)
    finally:
        await srv.close()


async def test_half_a_request():
    print("A request that is refused is never acted on")
    done = []
    app = an_app(client_max_size=1000)

    async def careless(request):
        try:
            body = await request.json()
        except Exception:
            body = None
        done.append(body)
        return web.Response(text="done")

    async def strict(request):
        return web.json_response(await request.json())
    app.router.add_post("/careless", careless)
    app.router.add_delete("/careless", careless)
    app.router.add_post("/strict", strict)
    srv = TestServer(app)
    await srv.start_server()
    chunked = "Transfer-Encoding: chunked\r\n"
    whole = gzip.compress(b'{"a": 1}')
    try:
        with limits(BODY_QUIET=.3), Kept() as log:
            for what, data, status in (
                    ("two sizes", ask("POST", "/careless", chunked
                                      + "Content-Length: 2\r\n")
                     + b"2\r\n{}\r\n0\r\n\r\n", b"400"),
                    ("another kind", ask("DELETE", "/careless",
                                         "Transfer-Encoding: gzip, chunked"
                                         "\r\n") + b"0\r\n\r\n", b"400"),
                    ("two hosts", ask("POST", "/careless", "Host: y\r\n",
                                      b"{}"), b"400"),
                    ("no size in a piece", ask("POST", "/careless", chunked)
                     + b"zz\r\n{}\r\n", b"400"),
                    ("too large", ask("POST", "/careless",
                                      body=b"x" * 2000), b"413"),
                    ("too large in pieces", ask("POST", "/careless", chunked)
                     + b"800\r\n" + b"x" * 2048 + b"\r\n0\r\n\r\n", b"413"),
                    ("too slow", ask("POST", "/careless",
                                     "Content-Length: 9\r\n") + b"{}",
                     b"408"),
                    ("not gzip", ask("POST", "/careless", GZIP, b"abcde"),
                     b""),
                    *([("a gzip without its end", ask(
                        "POST", "/careless", GZIP, whole[:-9]), b"")]
                      # (older ones don't notice: whole to them)
                      if tornado.version_info >= (6, 6) else [])):
                got = await raw(srv.port, data)
                check(f"{what}: {status.decode() or 'closed'}, not acted on",
                      got is not None and not done
                      and (got[9:12] == status or not status
                           and b"200" not in got), (got, done))
                done.clear()
            r, w = await asyncio.open_connection("127.0.0.1", srv.port)
            w.write(ask("POST", "/careless", "Content-Length: 9\r\n") + b"{")
            await w.drain()
            w.close()
            await asyncio.sleep(.1)
            check("cut off: not acted on", not done, done)
            got = await raw(srv.port, ask("POST", "/careless", body=b"{no"))
            check("whole, but no JSON: the handler decides", done == [None],
                  (got, done))
            got = await raw(srv.port, ask("POST", "/strict", body=b"{no"))
            check("...and where it doesn't: 400, in JSON",
                  got.startswith(b"HTTP/1.1 400 ") and json.loads(
                      got.split(b"\r\n\r\n")[1])["error"]["message"], got)
        check("no error of ours in the log", "Traceback" not in log.text,
              log.text[-1500:])
    finally:
        await srv.close()


async def test_broken_answers():
    print("Handlers that fail")
    app = web.Application()

    async def midway(request):
        r = web.StreamResponse(headers={"Content-Type": "video/mp4"})
        await r.prepare(request)
        await r.write(b"part")
        raise RuntimeError("the camera")

    async def lost(_request):
        raise ConnectionRefusedError("the printer")

    async def late(_request):
        raise asyncio.TimeoutError

    async def pieces(request):
        r = web.StreamResponse(headers={"Content-Type": "x/y"})
        await r.prepare(request)
        for _ in range(3):
            await r.write(b"abc")
        return r
    for h in (midway, lost, late, pieces):
        app.router.add_get("/" + h.__name__, h)
    srv = TestServer(app)
    await srv.start_server()
    try:
        with Kept() as log:
            got = await raw(srv.port, ask("GET", "/midway", close=False))
            check("partway through an answer: cut off, no second one in it",
                  got is not None and got.count(b"HTTP/1.1") == 1
                  and got.endswith(b"part\r\n"), got)
            check("...and logged", "the camera" in log.text)
            got = await raw(srv.port, ask("GET", "/lost"))
            check("the printer's connection refused: 500, not nothing",
                  got.startswith(b"HTTP/1.1 500 "), got)
            got = await raw(srv.port, ask("GET", "/late"))
            check("no answer in time: 504", got.startswith(
                b"HTTP/1.1 504 "), got)
            log.lines.clear()
            got = await raw(srv.port, ask("HEAD", "/pieces", close=False)
                            + ask("GET", "/pieces"))
            check("HEAD on a stream: its headers, then the next request",
                  got.count(b"HTTP/1.1 200 ") == 2 and got.count(b"abc") == 3
                  and "Traceback" not in log.text, (got, log.text))
    finally:
        await srv.close()


async def test_many_connections():
    print("More connections than there is room for")
    srv = TestServer(an_app())
    await srv.start_server()
    srv.runner.most = 5
    opened = []
    try:
        for _ in range(12):
            opened.append(await asyncio.open_connection("127.0.0.1",
                                                        srv.port))
            await asyncio.sleep(.02)
        check("no more than there may be", len(srv.runner._at) <= 6,
              len(srv.runner._at))
        got = await raw(srv.port, ask("GET", "/hi"))
        check("...and a new one is still answered",
              (got or b"").endswith(b"hi"), got)
        check("the ones waiting longest went", await asyncio.wait_for(
            opened[0][0].read(), 2) == b"")
    finally:
        for _r, w in opened:
            w.close()
        await srv.close()
    # No descriptor at all: a site whose accept() always fails
    srv = TestServer(an_app())
    await srv.start_server()
    site = srv.runner.sites[0]
    tries = [0]

    class Full:
        def fileno(self):
            return real.fileno()

        def accept(self):
            tries[0] += 1
            raise OSError(24, "Too many open files")

        def close(self):
            real.close()
    real = site._listening[0]
    from tornado.ioloop import IOLoop
    IOLoop.current().remove_handler(real)
    full = Full()
    site._listening = [full]
    IOLoop.current().add_handler(full, site._accept, IOLoop.READ)
    with Kept() as log, limits(NO_ROOM_WAIT=.2):
        w = (await asyncio.open_connection("127.0.0.1", srv.port))[1]
        await asyncio.sleep(1.)
        said = [x for x in log.lines if "No new connections" in x]
        check("no descriptor left: tried again now and then, said once",
              2 <= tries[0] <= 7 and len(said) == 1, (tries, log.lines))
        site._listening = [real]
        site._paused.clear()
        # (it can be in one of its tries just then)
        IOLoop.current().remove_handler(real)
        IOLoop.current().add_handler(real, site._accept, IOLoop.READ)
        await asyncio.sleep(.3)
        got = await raw(srv.port, ask("GET", "/hi"))
        check("...and taken again once there is one",
              (got or b"").endswith(b"hi"), got)
        w.close()
    await srv.close()
    check("half of the descriptors at most", 16 <= webserver.connections_max()
          <= 512, webserver.connections_max())


async def test_nowhere_to_listen():
    print("An address that can't be had")
    runner = web.AppRunner(an_app())
    was, webserver.netutil.bind_sockets = webserver.netutil.bind_sockets, \
        lambda *a: []
    try:
        await web.TCPSite(runner, "::1", 0).start()
        e = None
    except OSError as x:
        e = x
    finally:
        webserver.netutil.bind_sockets = was
    check("none of them: an error that says so", e and e.strerror, e)


async def test_stuck_reader():
    print("Stopped while somebody doesn't read")
    app = web.Application()

    async def big(_request):
        return web.Response(body=b"x" * (30 << 20))
    app.router.add_get("/big", big)
    runner = web.AppRunner(app, stopping=.5)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    w = (await asyncio.open_connection("127.0.0.1", site.port, limit=1))[1]
    w.write(ask("GET", "/big"))
    await asyncio.sleep(.3)
    t = time.monotonic()
    await asyncio.wait_for(runner.cleanup(), 10)
    check("it ends after its time", time.monotonic() - t < 3)
    w.close()
    check("...which is less than the 10 seconds Docker gives",
          webserver.STOPPING < 9)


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


def test_requirement():
    """pyproject.toml and what the start says of an older one."""
    print("The oldest Tornado")
    import re
    from pushraker.standalone import host as hm
    with open(os.path.join(HERE, "..", "pyproject.toml"),
              encoding="utf-8") as f:
        asked = re.findall(r'"tornado>=([\d.]+); python_version '
                           r"(>=|<) '3\.11'\"", f.read())
    check("the same in both places, with no upper limit", dict(
        (b, a) for a, b in asked)[">=" if sys.version_info >= (3, 11)
                                  else "<"] == ".".join(
        map(str, hm.TORNADO)) and len(asked) == 2, (asked, hm.TORNADO))
    was = tornado.version_info, tornado.version
    try:
        tornado.version_info, tornado.version = (6, 4, 2, 0), "6.4.2"
        said = hm.old_tornado()
        check("an older one: one line that says which, and what to do",
              "6.4.2" in said and "pip install" in said
              and "\n" not in said, said)
        tornado.version_info = hm.TORNADO + (0,)
        check("one that is new enough: nothing", hm.old_tornado() == "")
    finally:
        tornado.version_info, tornado.version = was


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
