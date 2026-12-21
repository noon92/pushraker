#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Moonraker client on Tornado (harnesses/moonraker/tornado_http.py):
what a printer whose Moonraker has no aiohttp (the Creality Hi) runs.
The client always uses it (on printers and standalone); here against the
standalone tests' fake Moonraker.

  python3 tests/test_tornado_client.py
"""

import asyncio
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "harnesses"))
sys.path.insert(0, HERE)

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


async def run():
    try:
        import tornado  # noqa: F401
    except ImportError:
        print("  skip  Tornado isn't installed")
        return
    from aiohttp.test_utils import TestServer
    from test_standalone import FakeMoonraker
    from moonraker import client as cl
    from moonraker import tornado_http as th
    fake = FakeMoonraker()
    srv = TestServer(fake.app())
    await srv.start_server()
    c = cl.MoonrakerClient(f"http://127.0.0.1:{srv.port}")
    try:
        check("the session is Tornado's stand-in",
              isinstance(c.session, th.ClientSession))
        c.start()
        await asyncio.wait_for(c.connected.wait(), 10)
        check("connects over the websocket and identifies",
              c.connected.is_set() and not c.last_error, c.last_error)
        r = await c.call("printer.objects.list")
        check("a JSON-RPC call", "print_stats" in (r or {}).get("objects", []),
              r)
        info = await c.http_json("GET", "/server/info")
        check("HTTP JSON", info.get("klippy_state") == "ready", info)
        with tempfile.TemporaryDirectory() as d:
            dest = os.path.join(d, "p.cfg")
            ok = await c.download("/server/files/config/printer.cfg", dest,
                                  1 << 20)
            with open(dest, "rb") as f:
                got = f.read()
            check("a download", ok and got == fake.files["config/printer.cfg"])
            check("a download over the limit is refused", not await
                  c.download("/server/files/config/printer.cfg",
                             os.path.join(d, "x"), 3))
            fake.files["logs/klippy.log"] = b"old\n" * 1000 + b"newest\n"
            ok = await c.download("/server/files/logs/klippy.log",
                                  os.path.join(d, "t"), 11, tail=True)
            with open(os.path.join(d, "t"), "rb") as f:
                got = f.read()
            check("a long log's newest part (tail)", ok
                  and got == b"old\nnewest\n", got)
        st, text = await c.fetch("/server/files/config/missing.cfg")
        check("a missing file: 404, told apart", st == 404 and text == "",
              (st, text))
        check("fetch_text", (await c.fetch_text(
            "/server/files/config/printer.cfg") or "").startswith(
                fake.files["config/printer.cfg"].decode()[:10]))
        await c.upload("config", "pushraker.cfg", b"[gcode_macro X]\n")
        check("an upload (multipart form)",
              fake.files.get("config/pushraker.cfg") == b"[gcode_macro X]\n",
              list(fake.files))
        fake.login = True
        c2 = cl.MoonrakerClient(f"http://127.0.0.1:{srv.port}",
                                username="naomi", password="pw")
        c2.start()
        await asyncio.wait_for(c2.connected.wait(), 10)
        check("a user login, then the websocket with a one-shot token",
              c2.connected.is_set(), c2.last_error)
        await c2.close()
        fake.login = False
        await c.close()
        # The keep-alive ping never closes a healthy connection (it did,
        # every 30 seconds, when the answer's timeout equalled the
        # interval on Tornado before 6.5: 21 Dec)
        import tornado
        s2 = th.ClientSession()
        ws = await s2.ws_connect(
            f"ws://127.0.0.1:{srv.port}/websocket", heartbeat=0.4)
        ended = []

        async def watch():
            async for msg in ws:
                if msg.type != th.WSMsgType.TEXT:
                    ended.append(msg.type)
                    return
            ended.append("ended")
        w = asyncio.ensure_future(watch())
        await asyncio.sleep(2.2)
        check("a healthy connection stays open through its keep-alive "
              "pings (five of them)", not ended and not ws.closed, ended)
        w.cancel()
        await ws.close()
        await s2.close()
        check("the ping's timeout suits this Tornado (twice the interval "
              "before 6.5, the interval from 6.5)",
              th.ping_timeout(30) == (30 if tornado.version_info >= (6, 5)
                                      else 60)
              and th.ping_timeout(None) is None, th.ping_timeout(30))
        await streams(th)
        dead = cl.MoonrakerClient("http://127.0.0.1:9")
        dead.start()
        await asyncio.sleep(1.5)
        check("nothing answering: an error in words, no crash",
              not dead.connected.is_set() and dead.last_error, dead.last_error)
        await dead.close()
    finally:
        await srv.close()


async def streams(th):
    """A download arrives in pieces and is never held whole: the first
    piece is read while the server still holds back the rest (on a
    printer that memory is Moonraker's; a whole log or G-code file at once
    took the Creality Hi's Moonraker down)."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    rest = asyncio.Event()
    piece = b"x" * 65536

    async def big(request):
        r = web.StreamResponse()
        r.content_length = len(piece) * 41
        await r.prepare(request)
        await r.write(piece)
        await rest.wait()
        for _ in range(40):
            await r.write(piece)
        return r
    app = web.Application()
    app.router.add_get("/big", big)
    srv = TestServer(app)
    await srv.start_server()
    s = th.ClientSession()
    try:
        got = 0
        first_early = False

        async def read():
            nonlocal got, first_early
            async with s.get(f"http://127.0.0.1:{srv.port}/big") as r:
                async for chunk in r.content.iter_chunked(65536):
                    if not got:
                        first_early = not rest.is_set()
                        rest.set()
                    got += len(chunk)
        try:
            # Held whole, the first piece never comes: the server waits
            await asyncio.wait_for(read(), 15)
        except asyncio.TimeoutError:
            rest.set()
        check("a download streams: its first piece read before the rest is "
              "sent, all of it arriving", first_early
              and got == len(piece) * 41, (first_early, got))
        # A download given up on (over the size limit) stops: the rest
        # is never sent (on a printer, Moonraker sending itself the file)
        sent = [0]

        async def huge(request):
            r = web.StreamResponse()
            await r.prepare(request)
            try:
                for _ in range(3000):       # ~200 MB if nobody stops it
                    await r.write(piece)
                    sent[0] += len(piece)
                    await asyncio.sleep(0)
            except (ConnectionError, asyncio.CancelledError):
                pass
            return r
        app.router._frozen = False
        app.router.add_get("/huge", huge)
        async with s.get(f"http://127.0.0.1:{srv.port}/huge") as r:
            async for chunk in r.content.iter_chunked(65536):
                break                       # too big: left
        for _ in range(100):
            before = sent[0]
            await asyncio.sleep(0.05)
            if sent[0] == before:
                break
        check("a download given up on stops: the rest is never sent",
              sent[0] < 20 * 1024 * 1024, f"{sent[0] // (1024 * 1024)} MB")
        async with s.get(f"http://127.0.0.1:{srv.port}/nothing") as r:
            st = r.status
        check("a 404's status, its body never read", st == 404, st)
    finally:
        await s.close()
        await srv.close()


def run_tornado_client_tests():
    asyncio.run(run())
    return _failures


if __name__ == "__main__":
    run_tornado_client_tests()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
