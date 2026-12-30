#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The web client (pushraker.webclient) where the other side misbehaves:
redirects that lead nowhere, answers that aren't quite HTTP, connections that
are never made; and what older harnesses find in aiohttp's place
(standalone/earlier.py). With every Tornado a printer may have, from 6.1 on.

  python3 tests/test_webclient.py [test_name ...]     (needs tornado)"""

import asyncio
import concurrent.futures
import contextlib
import gc
import logging
import os
import socket
import ssl
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "harnesses"))
sys.path.insert(0, HERE)
try:
    import tornado  # noqa: F401
except ImportError:
    print("tornado isn't installed: skipped")
    sys.exit(0)
import mqtt_broker  # noqa: E402
from pushraker import webclient as wc  # noqa: E402

LIMIT = wc.ClientTimeout
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


@contextlib.asynccontextmanager
async def server(answer):
    """answer(request's bytes, reader, writer): what it does with each. The
    requests, as they came."""
    asked, open_ = [], set()

    async def one(r, w):
        open_.add(w)
        try:
            asked.append(await r.readuntil(b"\r\n\r\n"))
            await answer(asked[-1], r, w)
        except (asyncio.IncompleteReadError, OSError):
            pass
        finally:
            w.close()
            open_.discard(w)
    s = await asyncio.start_server(one, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{s.sockets[0].getsockname()[1]}", asked
    finally:
        s.close()
        for w in list(open_):
            w.close()


def says(text, more=b""):
    async def answer(_asked, _r, w):
        w.write(text.replace("\n", "\r\n").encode() + more)
        await w.drain()
    return answer


async def tried(session, url, wait=6., **kw):
    """(what came of it, how long it took); "hangs" past `wait`."""
    began = time.monotonic()

    async def go():
        async with session.get(url, **kw) as r:
            return r.status, await r.read()
    try:
        got = await asyncio.wait_for(go(), wait)
    except wc.ClientError as e:
        got = e
    except asyncio.TimeoutError:
        got = "hangs"
    return got, time.monotonic() - began


def free(session):
    return session._places is None or session._places.free == wc.PLACES


def closed_port():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


async def silent_port():
    """A port that takes connections and says nothing: (socket, port, the
    connections it has)."""
    here = []

    async def one(r, w):
        here.append(w)
        try:
            await r.read()
            here.remove(w)
        except OSError:
            here.remove(w)
        w.close()
    s = await asyncio.start_server(one, "127.0.0.1", 0)
    return s, s.sockets[0].getsockname()[1], here


async def test_redirects():
    print("Sent on to an address that can't be had")
    s = wc.ClientSession()
    silent, port, _here = await silent_port()
    was = socket.getaddrinfo

    def names(host, *a, **k):
        if host == "no-such-printer":
            raise socket.gaierror(-2, "Name or service not known")
        return was(host, *a, **k)
    socket.getaddrinfo = names
    try:
        for what, to in (
                ("a closed port", f"http://127.0.0.1:{closed_port()}/"),
                ("a name nobody has", "http://no-such-printer/"),
                ("something else than a web page", "ftp://127.0.0.1/x"),
                ("nothing", "http:///x"),
                ("https that never answers", f"https://127.0.0.1:{port}/")):
            async with server(says(f"HTTP/1.1 302 Found\nLocation: {to}\n"
                                   "Content-Length: 0\n\n")) as (url, _a):
                got, took = await tried(s, url, timeout=wc.ClientTimeout(
                    total=1.))
                check(f"{what}: an error, in time", isinstance(
                    got, wc.ClientError) and took < 2.5, (got, took))
        check("their places are free again", free(s), s._places)
        async with server(says("HTTP/1.1 302 Found\nLocation: /again\n"
                               "Content-Length: 0\n\n")) as (url, asked):
            got, took = await tried(s, url, timeout=LIMIT(total=5.))
            check("round and round: an error, after five",
                  isinstance(got, wc.ClientError) and len(asked) == 6,
                  (got, len(asked)))

        async def slowly(_asked, _r, w):
            await asyncio.sleep(.4)
            await says("HTTP/1.1 302 Found\nLocation: /again\n"
                       "Content-Length: 0\n\n")(_asked, _r, w)
        async with server(slowly) as (url, asked):
            got, took = await tried(s, url, timeout=wc.ClientTimeout(
                total=1.))
            check("each a little late: one time limit for all of them",
                  isinstance(got, asyncio.TimeoutError) and took < 1.7,
                  (got, took, len(asked)))
        async with server(says("HTTP/1.1 200 OK\nContent-Length: 2\n\nhi"
                               )) as (there, last), \
                server(says(f"HTTP/1.1 302 Found\nLocation: {there}/x\n"
                            "Content-Length: 0\n\n")) as (url, _a):
            got, _t = await tried(s, url, timeout=LIMIT(total=5.))
            check("one that leads somewhere is followed", got == (200, b"hi"),
                  got)
            host = f"Host: {there.split('//')[1]}".encode()
            check("...asked as the address it is", host in last[0], last)
            for h in ("X-Api-Key", "authorization", "Cookie"):
                got, _t = await tried(s, url, timeout=LIMIT(total=5.), headers={h: "K"})
                check(f"...not with a login ({h})", got[0] == 302
                      and len(last) == 1, got)
        await asyncio.sleep(.1)
        check("every place is free", free(s), s._places)
    finally:
        socket.getaddrinfo = was
        silent.close()


async def test_moonraker():
    print("The Moonraker connector")
    from moonraker import client as cl
    async with server(says(f"HTTP/1.1 302 Found\nLocation: http://127.0.0.1:"
                           f"{closed_port()}/\nContent-Length: 0\n\n")
                      ) as (url, _a):
        c = cl.MoonrakerClient(url)
        try:
            e = await asyncio.wait_for(c.http_json("GET", "/server/info"), 5)
        except asyncio.TimeoutError:
            e = "hangs"
        except Exception as x:
            e = x
        check("sent on to a closed port: an error", isinstance(
            e, wc.ClientConnectorError), e)
        await c.close()
    for text in ("Name or service not known", "getaddrinfo failed"):
        e = wc.ClientConnectorError("printer", socket.gaierror(11001, text))
        check(f"why: {text}", "name" in cl.why(e).lower(), cl.why(e))


async def test_addresses_at_once():
    print("Every one of the loop's threads busy")
    loop = asyncio.get_running_loop()
    pool = concurrent.futures.ThreadPoolExecutor(2)
    loop.set_default_executor(pool)
    busy = [loop.run_in_executor(None, time.sleep, 2) for _ in range(6)]
    async with server(says("HTTP/1.1 200 OK\nContent-Length: 2\n\nhi")
                      ) as (url, _a):
        s = wc.ClientSession()
        for where in (url, url.replace("127.0.0.1", "localhost")):
            got, took = await tried(s, where, timeout=LIMIT(total=5.))
            check(f"{where[:16]}: answered at once", got == (200, b"hi")
                  and took < 1, (got, took))
    r = wc._Names()
    found = await r.resolve("fe80::1%25lo", 80)
    check("an IPv6 address with its interface", found[0][1][0].startswith(
        "fe80::1") and found[0][1][3] == socket.if_nametoindex("lo"), found)
    await asyncio.gather(*busy)


async def test_no_size():
    print("Answers that don't say their size")
    s = wc.ClientSession()
    sent = [0]

    async def much(_asked, _r, w):
        w.write(b"HTTP/1.1 200 OK\r\n\r\n")
        for _ in range(900):            # (90 MB)
            w.write(b"x" * 100_000)
            await w.drain()
            sent[0] += 100_000
    async with server(much) as (url, _a):
        got, took = await tried(s, url, timeout=LIMIT(total=30.), wait=30)
        check("a huge one: over the limit, stopped there", isinstance(
            got, wc.AnswerTooBig) and sent[0] < 40_000_000, (got, sent))

    async def slow(_asked, _r, w):
        w.write(b"HTTP/1.1 200 OK\r\n\r\n")
        for _ in range(8):
            w.write(b"abc")
            await w.drain()
            await asyncio.sleep(.2)
    async with server(slow) as (url, _a):
        got, took = await tried(s, url, timeout=wc.ClientTimeout(
            sock_read=.8))
        check("one that keeps moving isn't stalled", got == (
            200, b"abc" * 8), (got, took))
        t = time.monotonic()
        async with s.get(url, timeout=LIMIT(total=5.)) as r:
            first = await r.content.read(3)
        check("its first bytes at once", first == b"abc"
              and time.monotonic() - t < .7, (first, time.monotonic() - t))


async def test_odd_answers():
    print("Answers that aren't quite HTTP")
    s = wc.ClientSession()
    async with server(says("HTTP/1.1 200\nContent-Length: 2\n\nhi")
                      ) as (url, _a):
        got, _t = await tried(s, url, timeout=LIMIT(total=5.))
        check("no reason in the first line: fine", got == (200, b"hi"), got)
    for what, text in (("no web server at all", "SSH-2.0-x\n\n"),
                       ("a bad header", "HTTP/1.1 200 OK\nabc\n\n"),
                       ("two sizes", "HTTP/1.1 200 OK\nContent-Length: 1\n"
                        "Content-Length: 2\n\nab")):
        async def stays(asked, r, w, text=text):
            await says(text)(asked, r, w)
            await asyncio.sleep(8)
        async with server(stays) as (url, _a):
            got, took = await tried(s, url, timeout=LIMIT(total=6.), wait=7)
            check(f"{what}: an error at once", isinstance(
                got, wc.ClientError) and took < 2, (got, took))
    async with server(says("HTTP/1.1 200 OK\nContent-Length: 99\n\nhi")
                      ) as (url, _a):
        got, _t = await tried(s, url, timeout=LIMIT(total=5.))
        check("cut off: a ClientPayloadError", isinstance(
            got, wc.ClientPayloadError), got)
    await asyncio.sleep(.1)
    check("every place is free", free(s), s._places)


async def test_tls_let_go():
    print("https to one that never answers")
    silent, port, here = await silent_port()
    s = wc.ClientSession()
    said = []
    log = logging.Handler()
    log.emit = lambda r: said.append(r.getMessage())
    logging.getLogger().addHandler(log)
    got, took = await tried(s, f"https://127.0.0.1:{port}/",
                            timeout=wc.ClientTimeout(total=.6))
    check("an error in time", isinstance(got, asyncio.TimeoutError)
          and took < 2, (got, took))
    try:
        await s.ws_connect(f"wss://127.0.0.1:{port}/", timeout=.6)
    except wc.ClientError:
        pass
    await asyncio.sleep(1.)
    check("no connection is left open", not here, here)
    check("...and nothing is logged of it", not said, said)
    logging.getLogger().removeHandler(log)
    silent.close()


async def test_binary():
    print("Binary websocket messages")
    from fakeweb import TestServer, web
    app = web.Application()

    async def ws(request):
        w = web.WebSocketResponse()
        await w.prepare(request)
        await w._frame(2, b"\xff\0")
        await w._frame(2, b"")
        await w.send_str("t")
        await w.receive()
        return w
    app.router.add_get("/", ws)
    srv = TestServer(app)
    await srv.start_server()
    c = await wc.ClientSession().ws_connect(srv.make_url("/").replace(
        "http", "ws"), headers={"X-A": "b"})
    got = [await c.receive() for _ in range(3)]
    check("as bytes, an empty one too", [(m.type, m.data) for m in got] == [
        (wc.WSMsgType.BINARY, b"\xff\0"), (wc.WSMsgType.BINARY, b""),
        (wc.WSMsgType.TEXT, "t")], [(m.type, m.data) for m in got])
    await c.close()
    await srv.close()


async def test_earlier():
    print("In aiohttp's place, for older harnesses")
    from pushraker.standalone import earlier
    a = types.SimpleNamespace(**earlier.NAMES["aiohttp"])
    async with server(says("HTTP/1.1 404 No\nContent-Length: 2\n\nno")
                      ) as (url, asked):
        async with a.ClientSession(
                headers={"X-Api-Key": "K", "X-B": "1"},
                auth=a.BasicAuth("me", "pw"),
                connector=a.TCPConnector(ssl=False, limit=5)) as s:
            r = await s.get(url, headers={"x-b": "2"}, timeout=5,
                            ssl=False)
            check("await session.get(), the session's headers and login",
                  r.status == 404 and await r.text() == "no" and all(
                      x in asked[0].lower() for x in (
                          b"x-api-key: k", b"x-b: 2",
                          b"authorization: basic bwu6chc="))
                  and b"x-b: 1" not in asked[0].lower(), asked)
            try:
                r.raise_for_status()
                e = None
            except a.ClientResponseError as x:
                e = x
            check("raise_for_status", e is not None and e.status == 404, e)
            for m in ("put", "patch", "delete"):
                async with getattr(s, m)(url, data={"a": "b c"}) as r:
                    pass
                check(m, asked[-1].startswith(m.upper().encode())
                      and b"x-www-form-urlencoded" in asked[-1], asked[-1])
            try:
                await s.ws_connect(url.replace("http", "ws"))
            except a.WSServerHandshakeError as x:
                e = x
            check("a websocket with them too", e.status == 404
                  and b"x-api-key: k" in asked[-1].lower()
                  and b"authorization: basic" in asked[-1].lower(),
                  asked[-1])
            for what, kw in (("proxy", {"proxy": "http://x"}),
                             ("cookies", {"cookies": {}})):
                try:
                    s.get(url, **kw)
                    e = None
                except TypeError as x:
                    e = x
                check(f"{what}: an error that names it", what in str(e), e)

    async def never(_asked, _r, _w):
        await asyncio.sleep(9)
    async with server(never) as (url, _asked):
        async with a.ClientSession(timeout=a.ClientTimeout(total=.3)) as s:
            got, took = await tried(s, url)
            check("the session's time limit", isinstance(
                got, asyncio.TimeoutError) and took < 1.5, (got, took))
            t = time.monotonic()
            try:
                await s.ws_connect(url.replace("http", "ws"))
            except asyncio.TimeoutError:
                pass
            check("...for a websocket", time.monotonic() - t < 1.5)
    for kw in ({"trust_env": True}, {"cookie_jar": object()},
               {"connector": object()}):
        try:
            a.ClientSession(**kw)
            e = None
        except TypeError as x:
            e = x
        check(f"ClientSession({next(iter(kw))}=): an error", e is not None)


@contextlib.contextmanager
def names(look):
    """look(host, port) in place of the system's lookup of names."""
    real = socket.getaddrinfo

    def getaddrinfo(host, port, *a, **k):
        flags = a[3] if len(a) > 3 else k.get("flags", 0)
        if flags & socket.AI_NUMERICHOST or not str(host).endswith(".test"):
            return real(host, port, *a, **k)
        return look(host, port)
    socket.getaddrinfo = getaddrinfo
    try:
        yield
    finally:
        socket.getaddrinfo = real
        getattr(wc, "_found", {}).clear()


V4 = (socket.AF_INET, socket.SOCK_STREAM, 6, "")
V6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "")


async def test_names():
    print("Printers by name, many of them switched off")
    asked = []

    def look(host, port):
        asked.append(host)
        if host.startswith("off"):
            time.sleep(1.5)
            raise socket.gaierror(-2, "Name or service not known")
        time.sleep(.05)
        return [V4 + (("127.0.0.1", port),)]
    said = []

    class Take(logging.Handler):
        def emit(self, r):
            said.append(r.getMessage())
    take = Take()
    logging.getLogger("tornado.application").addHandler(take)
    try:
        async with server(says("HTTP/1.1 200 OK\nContent-Length: 2\n\n",
                               b"ok")) as (base, _):
            url = base.replace("127.0.0.1", "good.test")
            with names(look):
                s = wc.ClientSession()
                off = [asyncio.ensure_future(tried(
                    s, f"http://off{i % 10}.test:1/",
                    timeout=LIMIT(total=.5))) for i in range(30)]
                await asyncio.sleep(.1)
                t = time.monotonic()
                got = await asyncio.gather(*(tried(
                    s, url, timeout=LIMIT(total=5)) for _ in range(5)))
                took = time.monotonic() - t
                check("one that is on answers at once all the same",
                      took < 1 and "200" in str(got), (took, got))
                check("...looked up once for all who ask at once",
                      asked.count("good.test") == 1, asked)
                await tried(s, url, timeout=LIMIT(total=5))
                check("...and not again just after",
                      asked.count("good.test") == 1, asked)
                with contextlib.suppress(AttributeError):
                    wc._found = {k: (0., v[1]) for k, v in wc._found.items()}
                await tried(s, url, timeout=LIMIT(total=5))
                check("...but later", asked.count("good.test") == 2, asked)
                await asyncio.gather(*off)
                await asyncio.sleep(1.8)
                check("each one that is off: once at a time",
                      all(asked.count(f"off{i}.test") == 1
                          for i in range(10)), asked)
                await tried(s, "http://off1.test:1/", timeout=LIMIT(total=5))
                check("...and asked again the next time",
                      asked.count("off1.test") == 2, asked)
                await s.close()
        check("no error in the log for one that ends after its time",
              not said, said[:2])
    finally:
        logging.getLogger("tornado.application").removeHandler(take)


async def test_no_ipv6():
    print("A computer without IPv6, a name that has such an address too")
    real = socket.socket

    class V4only(real):
        def __init__(self, family=-1, *a, **k):
            if family == socket.AF_INET6:
                raise OSError(97, "Address family not supported by protocol")
            super().__init__(family, *a, **k)

    def look(host, port):
        return [V6 + (("::1", port, 0, 0),), V4 + (("127.0.0.1", port),)] \
            if host == "two.test" else [V6 + (("::1", port, 0, 0),)]
    async with server(says("HTTP/1.1 200 OK\nContent-Length: 2\n\n",
                           b"ok")) as (base, _):
        with names(look):
            socket.socket = V4only
            try:
                s = wc.ClientSession()
                got = await tried(s, base.replace("127.0.0.1", "two.test"))
                check("its other address is used", "200" in str(got), got)
                got = await tried(s, "http://six.test:1/")
                check("only an IPv6 one: an error that says so",
                      "family" in str(got), got)
                await s.close()
            finally:
                socket.socket = real


def test_both():
    """Where the real one is installed: here one with the same names."""
    print("An error that is aiohttp's as well")
    from pushraker.standalone import earlier
    fake = types.ModuleType("aiohttp")

    class ClientError(Exception):
        pass

    class WSServerHandshakeError(ClientError):
        def __init__(self, info, history):
            pass

    class ClientOSError(ClientError, OSError):
        pass

    class ClientConnectorError(ClientOSError):
        def __init__(self, key, error):
            pass
        os_error = property(lambda self: self._gone)
    vars(fake).update({k: v for k, v in locals().items() if k[:1].isupper()})
    was = sys.modules.get("aiohttp")
    sys.modules["aiohttp"] = fake
    earlier._both.clear()
    try:
        for e, theirs, what in (
                (wc.WSServerHandshakeError(500), WSServerHandshakeError,
                 "status"),
                (wc.ClientConnectorError("x", OSError(1, "no")),
                 ClientConnectorError, "os_error"),
                (wc.AnswerTooBig("big"), ClientError, "args")):
            b = earlier._theirs(e)
            check(type(e).__name__, isinstance(b, theirs) and isinstance(
                b, type(e)) and str(b) == str(e)
                and getattr(b, what) == getattr(e, what), repr(b))
    finally:
        earlier._both.clear()
        sys.modules.pop("aiohttp")
        if was is not None:
            sys.modules["aiohttp"] = was


async def test_given_up_together():
    print("Many requests given up at the same moment")
    s = wc.ClientSession()
    silent, port, _here = await silent_port()
    try:
        async with server(says("HTTP/1.1 200 OK\nContent-Length: 2\n\nok")) \
                as (good, _asked):
            for n in (wc.PLACES + 1, wc.PLACES + 30, 2 * wc.PLACES + 50):
                await asyncio.gather(*(tried(
                    s, f"http://127.0.0.1:{port}/", timeout=LIMIT(total=.4))
                    for _ in range(n)))
                got, _took = await tried(s, good, timeout=LIMIT(total=3))
                check(f"{n}: the next one still gets its turn",
                      got == (200, b"ok") and free(s), (got, s._places.free))
    finally:
        silent.close()
        await s.close()


async def test_refused_is_gone():
    print("What a refused request leaves behind")
    s = wc.ClientSession()
    port = closed_port()
    gc.collect()
    gc.disable()
    try:
        await asyncio.gather(*(tried(s, f"http://127.0.0.1:{port}/", 20.,
                                     timeout=LIMIT(total=15))
                               for _ in range(300)))
        await asyncio.sleep(.2)
        gc.collect()        # (without waiting for the time limit)
        left = sum(isinstance(o, (wc._Client, wc._Paced))
                   for o in gc.get_objects())
        check("nothing: it doesn't wait for its time limit", left < 5, left)
    finally:
        gc.enable()
        await s.close()


async def test_left_while_connecting():
    print("Given up while its server's name is looked up")
    s = wc.ClientSession()
    was = socket.getaddrinfo

    def slow(host, *a, **k):
        if host == "slow.example":
            if socket.AI_NUMERICHOST in a:
                raise socket.gaierror(socket.EAI_NONAME, "a name")
            time.sleep(.6)
            host = "127.0.0.1"
        return was(host, *a, **k)
    socket.getaddrinfo = slow
    try:
        async with server(says("HTTP/1.1 200 OK\nContent-Length: 0\n\n")) \
                as (url, asked):
            url = url.replace("127.0.0.1", "slow.example")

            async def ask():
                async with s.post(url, timeout=LIMIT(total=5)):
                    pass
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(ask(), .2)
            await asyncio.sleep(1.)
            check("it isn't sent afterwards", asked == [], asked)
            await ask()
            check("...and the next one is", len(asked) == 1, asked)
    finally:
        socket.getaddrinfo = was
        await s.close()


async def test_first_address_dead():
    print("A name with two addresses, the first of them dead")
    s = wc.ClientSession()
    was = socket.getaddrinfo
    # (takes no more connections and says nothing: as an unplugged cable's)
    dead = socket.socket()
    dead.bind(("127.0.0.1", 0))
    dead.listen(0)
    full = []
    for _ in range(4):
        x = socket.socket()
        x.setblocking(False)
        x.connect_ex(dead.getsockname())
        full.append(x)
    others = []

    def two(host, port, *a, **k):
        if host == "printer.example":
            if socket.AI_NUMERICHOST in a:
                raise socket.gaierror(socket.EAI_NONAME, "a name")
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", x)
                    for x in others]
        return was(host, port, *a, **k)
    socket.getaddrinfo = two
    try:
        async with server(says("HTTP/1.1 200 OK\nContent-Length: 2\n\nok")) \
                as (url, asked):
            live = ("127.0.0.1", int(url.rsplit(":", 1)[1]))
            for others[:], name, most in (
                    ([dead.getsockname(), live], "silent", 1.5),
                    ([("127.0.0.1", closed_port()), live], "refused", .5),
                    ([live, dead.getsockname()], "the second one", .5)):
                wc._found.clear()
                del asked[:]
                got, took = await tried(s, "http://printer.example/",
                                        timeout=LIMIT(total=5))
                check(f"{name}: reached at once, and asked once",
                      got == (200, b"ok") and took < most
                      and len(asked) == 1, (got, took, asked))
            with tempfile.TemporaryDirectory() as tmp:
                cert, key = mqtt_broker.certificate(tmp)
                tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                tls.load_cert_chain(cert, key)
            t = await asyncio.start_server(
                lambda r, w: w.close(), "127.0.0.1", 0, ssl=tls)
            for others[:], name, said in (
                    ([dead.getsockname(), t.sockets[0].getsockname()],
                     "its certificate refused", "CERTIFICATE"),
                    ([("255.255.255.255", 443)], "no way there", "")):
                wc._found.clear()
                got, took = await tried(s, "https://printer.example/",
                                        timeout=LIMIT(total=5))
                check(f"https, {name}: said at once, not a time limit",
                      isinstance(got, wc.ClientError) and not isinstance(
                          got, wc.ServerTimeoutError) and took < 1.5
                      and said in str(got), (got, took))
            t.close()
            others[:] = [dead.getsockname()] * 2
            wc._found.clear()
            got, took = await tried(s, "http://printer.example/",
                                    timeout=LIMIT(total=1.5))
            check("none of them: when the time is over",
                  isinstance(got, wc.ServerTimeoutError) and 1 < took < 2.5,
                  (got, took))
    finally:
        socket.getaddrinfo = was
        wc._found.clear()
        for x in full + [dead]:
            x.close()
        await s.close()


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
