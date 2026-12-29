#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker's web client (pushraker.webclient, on Tornado), which every
connection to a printer goes through, on printers and standalone: here with
the Moonraker client against the standalone tests' fake Moonraker.

  python3 tests/test_tornado_client.py
"""

import asyncio
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "harnesses"))
sys.path.insert(0, HERE)
import parts  # noqa: E402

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


async def moonraker_gone_at_once():
    """Moonraker restarts just after Pushraker connected: what a connection
    starts with ends with it, and the next one is there within seconds"""
    from fakeweb import TestServer
    from test_standalone import FakeMoonraker
    from moonraker import client as cl
    srv = TestServer(FakeMoonraker().app())
    await srv.start_server()
    c = cl.MoonrakerClient(f"http://127.0.0.1:{srv.port}")
    begun, ended, lost = [], [], []

    async def first():
        begun.append(time.monotonic())
        try:
            if len(begun) == 1:
                await c._ws.close()
                await asyncio.sleep(60)     # (tries again, as an uptime does)
        except asyncio.CancelledError:
            ended.append("stopped")
            raise

    async def gone():
        lost.append(c.connected.is_set())
    c.on_connect, c.on_disconnect = first, gone
    try:
        c.start()
        t0 = time.monotonic()
        while len(begun) < 2 and time.monotonic() - t0 < 15:
            await asyncio.sleep(0.05)
        check("a connection that ends while Pushraker starts with it: the "
              "next one within seconds", len(begun) == 2
              and begun[1] - begun[0] < 10, begun)
        check("...what the first one started with is stopped",
              ended == ["stopped"], ended)
        check("...and it was said to be gone, once", lost == [False], lost)

        async def fails():
            raise ValueError("no")
        await asyncio.wait_for(c.connected.wait(), 5)
        c.on_connect = fails
        await c._ws.close()
        t0 = time.monotonic()
        while "ValueError: no" != c.last_error and time.monotonic() - t0 < 10:
            await asyncio.sleep(0.02)
        check("an error in it is still said", "ValueError: no" == c.last_error,
              c.last_error)
    finally:
        await c.close()
        await srv.close()


async def run():
    try:
        import tornado  # noqa: F401
    except ImportError:
        print("  skip  Tornado isn't installed")
        return
    from fakeweb import TestServer
    from test_standalone import FakeMoonraker
    from moonraker import client as cl
    from pushraker import webclient as th
    fake = FakeMoonraker()
    srv = TestServer(fake.app())
    await srv.start_server()
    c = cl.MoonrakerClient(f"http://127.0.0.1:{srv.port}")
    try:
        check("the session is Pushraker's own",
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
                                username="steve", password="pw")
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
        await parts.pause(2.2)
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
        await given_up(th)
        await let_go(th)
        await old_queue(cl)
        dead = cl.MoonrakerClient("http://127.0.0.1:9")
        dead.start()
        await parts.pause(1.5)
        check("nothing answering: an error in words, no crash",
              not dead.connected.is_set() and dead.last_error, dead.last_error)
        await dead.close()
    finally:
        await srv.close()


async def older(cl):
    """A Moonraker from before server.connection.identify (March 2022), in
    memory."""
    import json
    web = cl.web_client
    for what, error, want in (
            ("a Moonraker from before connections had names",
             {"code": -32601, "message": "Method not found"}, True),
            ("...but one that refuses the connection isn't one",
             {"code": 401, "message": "Unauthorized"}, False)):
        asked = []

        class WS:
            closed = False

            def __init__(self):
                self.q = asyncio.Queue()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                self.closed = True

            def __aiter__(self):
                return self

            async def __anext__(self):
                return web._Msg(web.WSMsgType.TEXT, await self.q.get())

            async def close(self):
                self.closed = True

            async def send_json(self, d):
                asked.append(d["method"])
                self.q.put_nowait(json.dumps(dict(
                    {"jsonrpc": "2.0", "id": d["id"]}, **(
                        {"error": error} if d["method"] ==
                        "server.connection.identify" else {"result": {}}))))

        async def ws_connect(self, url, **kw):
            return WS()
        was = web.ClientSession.ws_connect
        web.ClientSession.ws_connect = ws_connect
        c = cl.MoonrakerClient("http://old:7125")
        try:
            c.start()
            await parts.pause(.3)
            got = c.connected.is_set()
            check(f"{what}: " + ("connected" if want else "said"),
                  got == want and (await c.call("server.info") == {}
                                   if want else c.last_error
                                   == error["message"]),
                  (got, c.last_error, asked))
        finally:
            await c.close()
            web.ClientSession.ws_connect = was


async def given_up(th):
    """A connection given up on while it is being made (a time limit, a
    printer removed just then) doesn't stay open."""
    from fakeweb import web
    from fakeweb import TestServer
    came, answer, ended = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def ws(request):
        came.set()
        await answer.wait()
        r = web.WebSocketResponse()
        await r.prepare(request)
        async for _m in r:
            pass
        ended.set()
        return r
    app = web.Application()
    app.router.add_get("/websocket", ws)
    srv = TestServer(app)
    await srv.start_server()
    s = th.ClientSession()
    try:
        t = asyncio.ensure_future(s.ws_connect(
            f"ws://127.0.0.1:{srv.port}/websocket", heartbeat=30))
        await asyncio.wait_for(came.wait(), 10)
        t.cancel()
        await asyncio.wait({t}, timeout=5)
        answer.set()
        try:
            await asyncio.wait_for(ended.wait(), 5)
        except asyncio.TimeoutError:
            pass
        check("a connection given up on while it was being made: closed",
              t.cancelled() and ended.is_set(), (t, ended.is_set()))
    finally:
        await s.close()
        await srv.close()


async def let_go(th):
    """One that we close while messages are still coming: nothing of it is
    left (Tornado waited for ever behind two that nobody reads)."""
    from fakeweb import web
    from fakeweb import TestServer

    async def ws(request):
        r = web.WebSocketResponse()
        await r.prepare(request)
        try:
            for i in range(5):
                await r.send_str('{"n":%d}' % i)
                await asyncio.sleep(0)
            async for _m in r:
                pass
        except Exception:
            pass
        return r
    app = web.Application()
    app.router.add_get("/websocket", ws)
    srv = TestServer(app)
    await srv.start_server()
    s = th.ClientSession()

    def left():
        return len([t for t in asyncio.all_tasks()
                    if "receive_frame" in t.get_coro().__qualname__])
    before = left()
    try:
        for _ in range(10):
            c = await s.ws_connect(f"ws://127.0.0.1:{srv.port}/websocket",
                                   heartbeat=30)
            await asyncio.sleep(.02)
            await c.close()
        for _ in range(40):
            await asyncio.sleep(.1)
            if left() <= before:
                break
        check("closed while messages come: nothing left of it",
              left() <= before, (before, left()))
    finally:
        await s.close()
        await srv.close()


async def old_queue(cl):
    """Before Python 3.12 a dropped connection's worker outlived it."""
    c = cl.MoonrakerClient("http://127.0.0.1:9")
    done, q = [], asyncio.Queue()
    c._queue, c._waiting = q, 0

    async def one(n):
        done.append(n)
        c._queue = None         # (dropped meanwhile, the cancel lost)
    for n in (1, 2):
        q.put_nowait((one, [n], 1))
    await asyncio.wait_for(c._work(q), 5)
    check("a dropped connection's messages: none handled after it",
          done == [1], done)


async def streams(th):
    """A download arrives in pieces and is never held whole: the first
    piece is read while the server still holds back the rest (on a
    printer that memory is Moonraker's; a whole log or G-code file at once
    took the Creality Hi's Moonraker down)."""
    from fakeweb import web
    from fakeweb import TestServer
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
        app.router.add_get("/huge", huge)
        logged = []

        class Keep(logging.Handler):
            def emit(self, record):
                logged.append(record.getMessage())
        keep = Keep()
        app_log = logging.getLogger("tornado.application")
        app_log.addHandler(keep)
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
        app_log.removeHandler(keep)
        check("...without an error in the log", not logged, logged)
        # The connection drops at that moment: nobody waits for the request
        # any more, and Tornado logs the error it raised in its place
        from tornado.http1connection import _ExceptionLoggingContext
        app_log.addHandler(keep)
        for what, error in (("a transfer that was left", th._Left()),
                            ("any other error", ValueError("another"))):
            logged.clear()
            try:
                with _ExceptionLoggingContext(app_log):
                    raise error
            except Exception:
                app_log.error("Exception in callback", exc_info=True)
            want = 2 if isinstance(error, ValueError) else 0
            check(f"...{what}: {'logged' if want else 'not in the log'}",
                  len(logged) == want, logged)
        app_log.removeHandler(keep)
        async with s.get(f"http://127.0.0.1:{srv.port}/nothing") as r:
            st = r.status
        check("a 404's status, its body never read", st == 404, st)
        await stalls(th, app, srv, s, piece)
    finally:
        await s.close()
        await srv.close()


async def stalls(th, app, srv, s, piece):
    """A transfer that stops sending ends once nothing has come for
    sock_read seconds, its connection closed; one that is slow but keeps
    moving is read to its end, however long it takes."""
    from fakeweb import web
    hung_up = {}

    async def stall(request):
        """One piece, then nothing, until the other side hangs up."""
        r = web.StreamResponse()
        r.content_length = len(piece) * 10
        await r.prepare(request)
        await r.write(piece)
        gone = hung_up.setdefault(request.query["n"], asyncio.Event())
        try:
            for _ in range(400):
                await asyncio.sleep(.05)
                if request.conn.stream.closed():
                    gone.set()
                    break
        except asyncio.CancelledError:
            gone.set()
            raise
        return r

    async def silent(request):
        await parts.pause(8)
        return web.Response(text="late")

    async def slow(request):
        r = web.StreamResponse()
        await r.prepare(request)
        for _ in range(12):
            await r.write(b"y" * 100)
            await parts.pause(.25)
        return r
    app.router.add_get("/stall", stall)
    app.router.add_get("/silent", silent)
    app.router.add_get("/slow", slow)
    base = f"http://127.0.0.1:{srv.port}"
    loop = asyncio.get_event_loop()

    async def ended(n):
        try:
            await asyncio.wait_for(
                hung_up.setdefault(n, asyncio.Event()).wait(), 3)
            return True
        except asyncio.TimeoutError:
            return False

    async def read(path, idle):
        got, t = 0, loop.time()
        try:
            async with s.get(base + path, timeout=th.ClientTimeout(
                    total=None, sock_read=idle)) as r:
                async for chunk in r.content.iter_chunked(65536):
                    got += len(chunk)
            return got, "", loop.time() - t
        except Exception as e:
            return got, f"{type(e).__name__}: {e}", loop.time() - t

    async def limited(path, idle):
        try:
            return await asyncio.wait_for(read(path, idle), 6)
        except asyncio.TimeoutError:
            return 0, "still waiting", 6.
    got, err, took = await limited("/stall?n=1", 1.)
    check("a download that stalls ends in an error soon after its limit",
          got == len(piece) and err.startswith("ServerTimeoutError")
          and "timed out" in err and .7 < took < 3, (got, err, took))
    check("...and its connection is closed", await ended("1"))
    got, err, took = await limited("/silent", 1.)
    check("one that never answers ends the same way",
          err.startswith("ServerTimeoutError") and took < 3,
          (got, err, took))
    got, err, took = await limited("/slow", 1.)
    check("a slow one that keeps moving is read whole, past the limit "
          "between two pieces", got == 1200 and not err and took > 2,
          (got, err, took))
    # Left early while it stalls: the connection isn't kept for the next
    # piece, which never comes
    async with s.get(base + "/stall?n=2", timeout=th.ClientTimeout(
            total=None, sock_read=60)) as r:
        async for chunk in r.content.iter_chunked(65536):
            break
    check("a stalled download given up on: its connection closed at once",
          await ended("2"))

    async def forever():
        async with s.get(base + "/stall?n=3", timeout=th.ClientTimeout(
                total=None, sock_read=60)) as r:
            await r.read()
    t = asyncio.ensure_future(forever())
    await parts.pause(.5)
    t.cancel()
    check("...the same when whoever reads it is cancelled",
          await ended("3"))
    # The event loop itself busy past the limit isn't a stall
    async def busy():
        import time
        await parts.pause(.3)
        time.sleep(1.3)
    b = asyncio.ensure_future(busy())
    got, err, took = await limited("/slow", 1.)
    await b
    check("a busy event loop isn't taken for a stall",
          got == 1200 and not err, (got, err, took))


def run_tornado_client_tests():
    asyncio.run(run())
    try:
        from moonraker import client as cl
    except ImportError:         # (no Tornado)
        return _failures
    asyncio.run(older(cl))
    asyncio.run(moonraker_gone_at_once())
    return _failures


if __name__ == "__main__":
    run_tornado_client_tests()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
