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


    # On a printer a server of Pushraker's own stands in for Moonraker's
    # (harnesses/moonraker/shim.py), and takes anything
    told = {}

    class Real:
        def register_endpoint(self, path, methods, callback, transports=None,
                              wrap_result=True, content_type=None,
                              auth_required=True):
            told[path] = (auth_required, content_type)

    class StandIn:
        host = Real()

        def register_endpoint(self, path, methods, handler, **kw):
            self.host.register_endpoint(path, methods, handler, **kw)
    compat.register_open(StandIn(), "/hook", None)
    compat.register_page(StandIn(), "/why", None, "text/plain")
    check("through it too: no login asked for a webhook or a page, and a "
          "page's kind is told", told == {"/hook": (False, None),
                                          "/why": (False, "text/plain")},
          told)


async def webhook():
    """The incoming webhook on a printer: looked at before it is read
    (compat.limit_body), in a web server put together as Moonraker's."""
    import json
    import tornado.httpserver
    import tornado.routing
    import tornado.web
    from pushraker import compat
    seen, told = [], []

    class DynamicRequestHandler(tornado.web.RequestHandler):
        def initialize(self, callback=None):
            self.callback = callback

        async def prepare(self):
            if self.request.headers.get("X-Refuse"):
                raise tornado.web.HTTPError(403, reason="its own login")

        def write_error(self, status_code, **kwargs):
            self.finish(json.dumps({"error": {"message": self._reason}}))

        async def post(self):
            args = {k: self.get_argument(k) for k in self.request.arguments}
            if self.request.body[:1] == b"{":
                args.update(json.loads(self.request.body))
            seen.append(args)
            self.finish(json.dumps({"result": self.callback}))

        async def get(self):
            raise tornado.web.HTTPError(405)

    class Router(tornado.routing.RuleRouter):
        def __init__(self):
            self.app, self.pattern_to_rule = tornado.web.Application(), {}
            super().__init__()

        def get_target_delegate(self, target, request, **kw):
            return self.app.get_handler_delegate(request, target, **kw)

        def add_handler(self, pattern, target, params):
            old = self.pattern_to_rule.pop(pattern, None)
            if old is not None:
                self.rules.remove(old)
            rule = tornado.routing.Rule(
                tornado.routing.PathMatches(pattern), target, params)
            self.pattern_to_rule[pattern] = rule
            self.rules.append(rule)

    class App:
        mutable_router = Router()

    class Server:
        def lookup_component(self, name, default=None):
            return App() if name == "application" else default
    path, most, keyless = "/server/pushraker/hook", 300000, 1000
    App.mutable_router.add_handler("/moon" + path, DynamicRequestHandler,
                                   {"callback": "queued"})

    async def known(key):
        await asyncio.sleep(0)
        return key == "right"
    compat.limit_body(Server(), path, most, keyless, known, told.append)
    srv = tornado.httpserver.HTTPServer(App.mutable_router)
    socks = tornado.netutil.bind_sockets(0, "127.0.0.1")
    srv.add_sockets(socks)

    async def ask(query, head, parts=(), method="POST"):
        """The answer, and how much was sent before it came."""
        r, w = await asyncio.open_connection(*socks[0].getsockname())
        w.write(f"{method} /moon{path}{query} HTTP/1.1\r\nHost: x\r\n"
                f"{head}\r\n\r\n".encode())
        answer, sent = asyncio.ensure_future(r.read(3000)), 0
        for part in parts:
            if answer.done():
                break
            w.write(part)
            sent += len(part)
            await asyncio.sleep(.002)
        try:
            got = (await asyncio.wait_for(answer, 5)).decode()
        except (asyncio.TimeoutError, OSError) as e:
            got = repr(e)
        w.close()
        return got, sent
    piece = b" " * 20000
    chunk = b"%x\r\n" % len(piece) + piece + b"\r\n"
    big = "Content-Length: %d" % (most + 1)
    small = b'{"title": "x", "n": 1}'
    try:
        got, _ = await ask("?key=wrong", big)
        check("a wrong key: refused with nothing of it sent",
              " 401 " in got and "unknown key" in got, got)
        got, _ = await ask("?key=right", big)
        check("the right key, too large: refused with nothing of it sent",
              " 413 " in got and "over 292 KB" in got, got)
        got, sent = await ask("?key=right", "Transfer-Encoding: chunked",
                              [chunk] * 200)
        check("...one that doesn't say its size: once that much has come",
              " 413 " in got and most < sent < 2 * most, (got, sent))
        got, _ = await ask("", "Content-Length: %d" % (keyless + 1))
        check("no key in the address: only a small one is read",
              " 413 " in got, got)
        got, _ = await ask("?key=right", big + "\r\nX-Refuse: 1")
        check("Moonraker's own refusal comes first", " 403 " in got
              and "its own login" in got, got)
        check("...and none of them reached Pushraker, which is told of the "
              "two too large with a right key", not seen
              and told == ["right"] * 2, (seen, told))
        body = b'{"key": "right", "title": "z"}'
        got, _ = await ask("?key=", "Content-Length: %d" % len(body), [body])
        check("an empty key in the address: the one in the data counts",
              " 200 " in got and seen.pop()["key"] == "right", got)
        got, _ = await ask("?key=right", "Content-Length: %d" % len(small),
                           [small[:5], small[5:]])
        check("a good one: as Moonraker passes it on", " 200 " in got
              and "queued" in got and seen == [
                  {"key": "right", "title": "x", "n": 1}], (got, seen))
        seen.clear()
        got, _ = await ask("?key=right", "Transfer-Encoding: chunked",
                           [b"%x\r\n" % len(small) + small + b"\r\n",
                            b"0\r\n\r\n"])
        check("...in chunks", " 200 " in got and len(seen) == 1, got)
        seen.clear()
        form = b"key=right&title=y"
        got, _ = await ask("", "Content-Type: application/x-www-form-"
                           "urlencoded\r\nContent-Length: %d" % len(form),
                           [form])
        check("...as a form, its key in it", " 200 " in got
              and seen == [{"key": "right", "title": "y"}], (got, seen))
        got, _ = await ask("?key=right", "X: y", method="GET")
        check("...a GET: Moonraker's answer", " 405 " in got, got)
        got, _ = await ask("?key=right", "Content-Length: \u00b2",
                           [small])
        check("an odd Content-Length (not a plain number): no crash from "
              "our code", " 500 " not in got, got)
    finally:
        srv.stop()

    class Other:
        def lookup_component(self, name, default=None):
            return default
    try:
        compat.limit_body(Other(), path, most, keyless, known,
                          told.append)
        said = ""
    except RuntimeError as e:
        said = str(e)
    check("a Moonraker made another way: said, not broken",
          "before anything" in said, said)


def main():
    try:
        import tornado  # noqa: F401
    except ImportError:
        print("skipped: needs tornado (Moonraker's web server)")
        return
    asyncio.run(run())
    asyncio.run(webhook())


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
