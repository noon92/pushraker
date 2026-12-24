#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The camera bridge on a printer's own Pushraker: Moonraker answers its
video as a stream (compat.register_stream), through a handler of
Moonraker's own web server (tornado), checked here against a real one.
Skipped, and said so, without tornado (Moonraker brings it)."""

import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


async def run():
    import tornado.web
    import tornado.httpserver
    import tornado.httpclient
    from pushraker import compat

    class AuthorizedRequestHandler(tornado.web.RequestHandler):
        """As Moonraker's: its login is asked before anything is sent."""
        asked = []

        async def prepare(self):
            self.asked.append(self.request.path)
            if self.request.headers.get("X-Refuse"):
                raise tornado.web.HTTPError(401, "Unauthorized")
    mod = sys.modules[__name__]
    mod.AuthorizedRequestHandler = AuthorizedRequestHandler
    routes = {}

    class Router:
        def add_handler(self, pattern, target, params):
            routes[pattern] = target

    class App:
        mutable_router = Router()
    App.__module__ = __name__

    class Server:
        def lookup_component(self, name, default=None):
            return App() if name == "application" else default
    state = {"why": "", "closed": 0, "made": 0}

    async def opener():
        if state["why"]:
            raise LookupError(state["why"])

        async def parts():
            try:
                yield b"HEAD"
                if state.get("stalled"):
                    await asyncio.sleep(60)     # (no more comes)
                while True:
                    state["made"] += 1
                    yield b"x" * 1000
                    await asyncio.sleep(.01)
            finally:
                state["closed"] += 1
        return "video/mp4; codecs=\"avc1.640028\"", parts()
    compat.register_stream(Server(), "/server/pushraker/live.mp4", opener)
    check("the stream's address is given to Moonraker's own web server",
          list(routes) == ["/server/pushraker/live.mp4"], list(routes))
    app = tornado.web.Application(list(routes.items()))
    srv = tornado.httpserver.HTTPServer(app)
    socks = tornado.netutil.bind_sockets(0, "127.0.0.1")
    srv.add_sockets(socks)
    port = socks[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}/server/pushraker/live.mp4"
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /server/pushraker/live.mp4 HTTP/1.1\r\n"
                     b"Host: x\r\n\r\n")
        got = b""
        while len(got) < 6000:
            got += await asyncio.wait_for(reader.read(4096), 5)
        head = got.split(b"\r\n\r\n")[0].decode()
        check("answered as a stream: its type, never kept, passed on by "
              "nginx as it comes, its first piece first",
              " 200 " in head and "video/mp4" in head
              and "no-store" in head and "X-Accel-Buffering: no" in head
              and b"HEAD" in got and b"xxxx" in got, head)
        writer.close()
        await asyncio.sleep(.5)
        made = state["made"]
        await asyncio.sleep(.3)
        check("whoever watched leaves: its source is let go, nothing "
              "more is made", state["closed"] == 1
              and state["made"] == made, state)
        check("...behind Moonraker's login, as its own endpoints are",
              AuthorizedRequestHandler.asked
              == ["/server/pushraker/live.mp4"],
              AuthorizedRequestHandler.asked)
        # A camera that stalled: whoever leaves is let go at once, not
        # when the next piece comes
        state.update(stalled=True, closed=0)
        errors = []
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, ctx: errors.append(ctx))
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /server/pushraker/live.mp4 HTTP/1.1\r\n"
                     b"Host: x\r\n\r\n")
        got = b""
        while b"HEAD" not in got:
            got += await asyncio.wait_for(reader.read(4096), 5)
        before = state["closed"]
        writer.close()
        await asyncio.sleep(.5)
        check("a camera that stalled: whoever leaves is let go at once",
              before == 0 and state["closed"] == 1, (before, state))
        check("...and nothing is logged as an error", not errors, errors)
        asyncio.get_running_loop().set_exception_handler(None)
        state.update(stalled=False, closed=1)
        AuthorizedRequestHandler.asked.pop()
        cl = tornado.httpclient.AsyncHTTPClient()
        r = await cl.fetch(url, headers={"X-Refuse": "1"},
                           raise_error=False)
        check("...refused there: nothing of the camera is sent",
              r.code == 401 and state["closed"] == 1, r.code)
        state["why"] = "this camera needs the FFmpeg plugin"
        r = await cl.fetch(url, raise_error=False)
        check("no video: 404 with the reason, as text",
              r.code == 404 and r.body.decode() == state["why"]
              and "text/plain" in r.headers.get("Content-Type", ""),
              (r.code, r.body))
    finally:
        srv.stop()

    # A Moonraker that keeps no name for its web application (a
    # Snapmaker U1's): found through the methods it hands the server
    class Nameless:
        def __init__(self):
            self.app_args = {}
            self.register_endpoint = App().register_endpoint

        def lookup_component(self, name, default=None):
            return default
    App.register_endpoint = lambda self, *a, **k: None
    routes.clear()
    compat.register_stream(Nameless(), "/server/pushraker/live.mp4", opener)
    check("a Moonraker with no name for its web application: found by "
          "the methods it hands out", list(routes)
          == ["/server/pushraker/live.mp4"], list(routes))

    class Bare:
        def lookup_component(self, name, default=None):
            return default
    try:
        compat.register_stream(Bare(), "/x", opener)
        said = ""
    except RuntimeError as e:
        said = str(e)
    check("a Moonraker with no place for a stream: said, not broken",
          "stream" in said, said)

    # Why there's no video: text, where Moonraker takes a content type
    kinds = {}

    class Pages:
        def register_endpoint(self, path, methods, callback, transports=None,
                              wrap_result=True, content_type=None,
                              auth_required=True):
            kinds[path] = content_type
    compat.register_page(Pages(), "/page", None)
    compat.register_page(Pages(), "/why", None, "text/plain; charset=UTF-8")
    check("a page is a page, a reason is text",
          kinds["/page"].startswith("text/html")
          and kinds["/why"].startswith("text/plain"), kinds)

    # The page for a printer: no pictures to fall back on
    from pushraker import livepage
    page = livepage.page("U1 <x>", pictures=False)
    check("the printer's page: video only, the printer's name safe in it",
          "PICTURES = false" in page and "U1 &lt;x&gt;" in page
          and "PICTURES = true" in livepage.page("x"))


def main():
    try:
        import tornado  # noqa: F401
    except ImportError:
        print("skipped: needs tornado (Moonraker's web server)")
        return
    asyncio.run(run())


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
