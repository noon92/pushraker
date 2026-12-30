#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The web client, standalone's web server, the pictures and the memory: what
a user relies on and no other test asks for (each was found by breaking it on
purpose).

  python3 tests/test_unnoticed_rest.py [test_name ...]
                                            (needs tornado and Pillow)"""

import asyncio
import base64
import contextlib
import io
import json
import logging
import os
import re
import socket
import sys
import tempfile
import threading
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)
try:
    __import__("tornado")
    from PIL import Image
except ImportError as e:
    print(f"{e}: skipped")
    sys.exit(0)
from fakeweb import TestServer, web  # noqa: E402
from pushraker import drawing, images, resources  # noqa: E402
from pushraker import webclient as wc  # noqa: E402
from pushraker.standalone import webserver  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok else f": {detail!r}"))


@contextlib.asynccontextmanager
async def server(answer):
    """answer(request's bytes, reader, writer) for each; its address, and
    the requests."""
    asked = []

    async def one(r, w):
        with contextlib.suppress(asyncio.IncompleteReadError, OSError):
            asked.append(await r.readuntil(b"\r\n\r\n"))
            await answer(asked[-1], r, w)
        w.close()
    s = await asyncio.start_server(one, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{s.sockets[0].getsockname()[1]}", asked
    finally:
        s.close()


async def test_client():
    print("The web client")
    size = 12 << 20

    async def big(_asked, _r, w):
        w.write(f"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\n\r\n".encode())
        for _ in range(size >> 16):
            w.write(bytes(1 << 16))
            await w.drain()
    s = wc.ClientSession()
    async with server(big) as (url, asked):
        got = 0
        try:
            async with s.get(url, timeout=wc.ClientTimeout(
                    sock_read=.4)) as r:
                async for piece in r.content.iter_chunked(1 << 16):
                    if not got:
                        await asyncio.sleep(1.5)    # (a slow disk)
                    got += len(piece)
        except wc.ClientError as e:
            got = repr(e)
        check("a download whose reader is slow is no stalled one",
              got == size, got)
        async with s.get(url.replace("//", "//me:p%40ss%3A@")) as r:
            pass
        login = re.search(rb"(?i)authorization: basic (\S+)", asked[-1])
        check("a login in a camera's address: unquoted", login and
              base64.b64decode(login[1]) == b"me:p@ss:", asked[-1])
    limits = []

    class Tcp(wc._TCP):
        def __init__(self, limit, *a, **k):
            limits.append(limit)
            super().__init__(limit, *a, **k)

    async def ok(_asked, _r, w):
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        await w.drain()
    async with server(ok) as (url, _):
        with mock.patch.object(wc, "_TCP", Tcp):
            for t in (wc.ClientTimeout(sock_read=9),
                      wc.ClientTimeout(total=60, connect=3),
                      wc.ClientTimeout(total=5)):
                async with s.get(url, timeout=t):
                    pass
    check("a printer that is off: given up after 20 s at most, though a "
          "download may take an hour", [
              round(x) for x in limits] == [wc.CONNECT_TIMEOUT, 3, 5], limits)


async def test_websocket():
    print("Websockets")
    app = web.Application()

    async def ws(request):
        w = web.WebSocketResponse()
        await w.prepare(request)
        await w.send_str("x" * 5000)
        await w.receive()
        return w
    app.router.add_get("/", ws)
    srv = TestServer(app)
    await srv.start_server()
    url = srv.make_url("/").replace("http", "ws")
    s = wc.ClientSession()
    try:
        c = await s.ws_connect(url, max_msg_size=1000)
        m = await asyncio.wait_for(c.receive(), 5)
        check("a message over the limit ends it, and it knows it is over",
              m.type == wc.WSMsgType.CLOSED and c.closed, (m.type, c.closed))
        try:
            await c.send_str("x")
            e = None
        except wc.ClientError as x:
            e = x
        check("...sending is an error then", e is not None)
        got = {}
        real = wc._Socket

        def make(*a, **k):
            got.update(k)
            return real(*a, **k)
        with mock.patch.object(wc, "_Socket", make):
            c = await s.ws_connect(url, heartbeat=30.)
            await c.close()
        check("a printer that was switched off is found out by pings",
              got.get("ping_interval") == 30. and got.get("ping_timeout"),
              got)
    finally:
        await srv.close()


async def raw(port, data):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    try:
        w.write(data)
        return await asyncio.wait_for(r.read(), 8)
    except asyncio.TimeoutError:
        return None
    except ConnectionError as e:
        return repr(e).encode()
    finally:
        w.close()


async def test_server():
    print("Standalone's web server")
    app = web.Application()
    seen = []

    async def take(request):
        seen.append(await request.read())
        return web.Response(text="ok")
    app.router.add_post("/x", take)
    path = os.path.join(tempfile.mkdtemp(), "f")
    with open(path, "wb") as f:
        f.truncate(3 << 20)
    app.router.add_get("/f", lambda r: webserver.FileResponse(path))
    srv = TestServer(app)
    await srv.start_server()
    head = "HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"
    try:
        got = await raw(srv.port, (
            f"POST /x {head}Content-Length: 3\r\nTransfer-Encoding: chunked"
            "\r\n\r\n0\r\n\r\n").encode())
        check("two sizes: refused, no handler sees it", not seen
              and b" 200 " not in (got or b"")[:15], (got, seen))
        got = await raw(srv.port, f"GET /f {head}\r\n".encode())
        tag = re.search(rb'(?i)etag: (".*?")', got)[1].decode()
        got = await raw(srv.port, (
            f"GET /f {head}If-None-Match: W/{tag}\r\n\r\n").encode())
        check("a proxy's weak tag: 304, not all of it again",
              got.startswith(b"HTTP/1.1 304 "), got[:200])
        for wanted, first, last in (("0-99", 0, 99), ("5-5", 5, 5),
                                    ("-10", (3 << 20) - 10, (3 << 20) - 1),
                                    ("0-99999999", 0, (3 << 20) - 1)):
            got = await raw(srv.port, (
                f"GET /f {head}Range: bytes={wanted}\r\n\r\n").encode())
            size = len(got.partition(b"\r\n\r\n")[2])
            check(f"a part of a file ({wanted}): all of that part, and said "
                  "as that", got.startswith(b"HTTP/1.1 206 ")
                  and size == last - first + 1
                  and f"bytes {first}-{last}/{3 << 20}".encode() in got,
                  (size, got[:300]))
        real = webserver.lowprio.run

        async def shorter(fn, *a):
            piece = await real(fn, *a)
            if getattr(fn, "__name__", "") == "read":
                os.truncate(path, 1)
            return piece
        with mock.patch.object(webserver.lowprio, "run", shorter):
            got = await raw(srv.port, f"GET /f {head}\r\n".encode())
        said = int(re.search(rb"(?i)content-length: (\d+)", got)[1]) \
            if got and b"\r\n\r\n" in got else 0
        check("a file that gets shorter: cut off, not left hanging",
              got is not None and len(got.partition(b"\r\n\r\n")[2]) < said,
              (got and len(got), said))
        site = webserver.TCPSite(srv.runner if hasattr(srv, "runner")
                                 else webserver.AppRunner(app),
                                 "127.0.0.1", 0)
        socks = site._sockets()
        check("a reader that was switched off isn't kept for ever", all(
            x.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
            for x in socks))
        for x in socks:
            x.close()
    finally:
        await srv.close()


async def test_stopping():
    print("Stopping")
    app = web.Application()
    over, order = asyncio.Event(), []

    async def live(_request):
        await over.wait()           # (a page that stays open)
        order.append("page")
        return web.Response(text="bye")

    async def stop(_app):
        order.append("told")
        over.set()

    async def cleaned(_app):
        order.append("cleaned")
    app.router.add_get("/live", live)
    app.on_shutdown.append(stop)
    app.on_cleanup.append(cleaned)
    srv = TestServer(app)
    await srv.start_server()
    page = asyncio.ensure_future(raw(
        srv.port, b"GET /live HTTP/1.1\r\nHost: a\r\n\r\n"))
    await asyncio.sleep(.3)
    await srv.close()
    got = await page
    check("open pages are told first, and end by themselves",
          order == ["told", "page", "cleaned"] and b"bye" in (got or b""),
          (order, got))


def colours(jpeg):
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    return img, img.load()


def spools(**k):
    return dict(dict(toolhead="T1", status="green", remaining=500.,
                     full=1000., colour=(128, 128, 128), name="PLA",
                     needs="", refills=[]), **k)


def drawn(row):
    return images.work([images.rows_job([row])])[0]


def test_pictures():
    print("Pictures")
    for left, full, want in ((0., 1000., 0.), (80., 1000., .06),
                             (1., 1000., .06), (100., 1000., .1),
                             (960., 1000., 1.), (5., None, 1.)):
        check(f"{left:.0f} g of {full}: drawn {want}",
              drawing.level(left, full) == want, drawing.level(left, full))
    two = drawn(spools(refills=[
        dict(toolhead="T2", remaining=900., full=1000., colour=(220, 0, 0),
             name="red"),
        dict(toolhead="T3", remaining=900., full=1000., colour=(0, 0, 220),
             name="blue")]))
    img, px = colours(two)

    def where(i):
        xs = [x for x in range(0, img.width, 3) for y in range(
            0, img.height, 3) if px[x, y][i] > 120 and sum(px[x, y])
            - px[x, y][i] < 90]
        return sum(xs) / len(xs) if xs else None
    red, blue = where(0), where(2)
    check("the refills in the order the printer uses them, left to right",
          red and blue and red < blue, (red, blue))
    plain = drawn(spools())
    check("what a toolhead needs is in the picture",
          drawn(spools(needs="Needs 40 g")) != plain)
    a, b = (drawn(spools(note=x)) for x in (["No refill"], [""]))
    check("a note is in the picture", a != b)
    gif, cmyk = io.BytesIO(), io.BytesIO()
    red_ = Image.new("RGB", (40, 20), (200, 0, 0))
    red_.save(gif, "GIF")
    red_.convert("CMYK").save(cmyk, "JPEG")
    try:
        images.convert(gif.getvalue(), ["PNG"], 1e9, 1e9)
        got = "read"
    except images.Unreadable:
        got = "unreadable"
    check("only the kinds that were asked for are read", got == "unreadable")
    try:
        img = Image.open(io.BytesIO(images.work([
            {"what": "turn", "by": 2, "most": 1e9}], cmyk.getvalue())[0]))
        got = img.size, img.mode, img.convert("RGB").getpixel((9, 9))
    except images.Failed as e:
        got = repr(e)
    check("a camera's CMYK picture is turned, in colours a phone shows",
          got[0] == (20, 40) and got[1] == "RGB" and got[2][0] > 150
          and got[2][1] < 60, got)


def test_program():
    print("The program that makes them")
    said = []
    real = images.subprocess.Popen

    class Popen(real):
        def communicate(self, data=None, timeout=None):
            said.append(json.loads(data.partition(b"\n")[0]))
            return super().communicate(data, timeout)
    with mock.patch.object(images.subprocess, "Popen", Popen):
        images.problem("a", "b", os.devnull)
    check("it knows its time, for when nobody is left to end it",
          0 < said[0]["seconds"] <= images.WAIT + 1, said)
    short = ("import sys; sys.stdout.buffer.write("
             "b'{\"sizes\": [100]}\\nonly this')")
    with mock.patch.object(images, "_CODE", short):
        try:
            got = images.work([{"what": "problem"}])
        except images.Failed as e:
            got = str(e)
    check("half a picture is none", got == "the picture was cut short", got)
    out = []

    def third():
        try:
            out.append(images.work([{"what": "problem"}]))
        except images.Failed as e:
            out.append(str(e))
    with mock.patch.object(images, "WAIT", .3), images._ONE:
        t = threading.Thread(target=third, daemon=True)
        t.start()
        t.join(5)
    check("others that take too long: no picture, and the notification goes",
          out == ["other pictures took too long"], out)


def test_memory():
    print("Memory")
    if resources.rss() is not None:
        a, b = resources.rss(), resources.status()["VmRSS"] * 1024
        check("in bytes", .5 < a / b < 2, (a, b))
    folder = tempfile.mkdtemp()
    with open(os.path.join(folder, "a"), "wb") as f:
        f.write(bytes(1000))
    os.symlink("/nowhere/at/all", os.path.join(folder, "gone"))
    try:
        n = resources.folder_size(folder)
    except OSError as e:
        n = repr(e)
    check("a file that has just gone is left out", n == 1000, n)
    for env, want in (({}, {-8, -3, -1}), ({"MALLOC_ARENA_MAX": "2"},
                                           {-3, -1}),
                      ({"MALLOC_MMAP_THRESHOLD_": "1"}, {-8})):
        libc = mock.Mock()
        libc.mallopt.return_value = 1
        clean = {k: v for k, v in os.environ.items()
                 if not k.startswith("MALLOC_")}
        with mock.patch.object(resources, "_c", lambda: libc), \
                mock.patch.dict(os.environ, dict(clean, **env), clear=True):
            done = resources.lean_malloc()
        got = {c[0][0] for c in libc.mallopt.call_args_list}
        check(f"standalone keeps less, but for what is set ({env})",
              done and got == want, got)


def main():
    logging.getLogger().addHandler(logging.NullHandler())
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")
             and (not sys.argv[1:] or k in sys.argv[1:])]
    for t in tests:
        r = t()
        if asyncio.iscoroutine(r):
            asyncio.run(r)
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
