#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the review of 26 Dec 2026 found around many printers, starts and
stops, clocks and files left behind, each with the case that went wrong.

  python3 tests/test_host_fixes.py [test_name ...]     (needs tornado)
"""

import asyncio
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
sys.path.insert(0, os.path.dirname(HERE))
import test_pushraker as tp  # noqa: E402
import test_core_fixes as cf  # noqa: E402

pn, check, patched = tp.pn, cf.check, cf.patched


async def test_lost_for_good():
    print("A printer that drops again within the hour, and stays off")
    tp.reset_world()
    log = []
    server, c = tp.make({}, {"reconnected": [
        ("ntfy", tp.FakeService(log, "ntfy"), False)]})
    c.reconnect_minutes = .1 / 60
    texts = []
    real = c._send

    async def send(rid, title, body, **k):
        texts.append((k["event"]["kind"], float(k["event"]["down"])))
        return await real(rid, title, body, **k)
    c._send = send
    with patched(pn, LOST_EVERY_MINUTES=4. / 60):
        await c._on_connection_lost()
        await parts.pause(.4)
        await c._on_reconnected(.4)
        await c._on_connection_lost()
        await parts.pause(.4)
        check("the second time: not sent while the limit lasts",
              [k for k, _ in texts] == ["lost", "restored"], texts)
        await parts.pause(3.9)
        check("...sent once it is over, with the whole time without an "
              "answer", [k for k, _ in texts] == [
                  "lost", "restored", "lost"] and texts[-1][1] > .9, texts)
        await c._on_reconnected(2.)
        await parts.pause(.2)
        check("...and then its Connection restored",
              [k for k, _ in texts][3:] == ["restored"], texts)
        del texts[:]
        await c._on_connection_lost()
        await parts.pause(.4)
        await c._on_reconnected(.4)
        await parts.pause(4.)
        check("back before the limit is over: nothing", not texts, texts)


def test_comments_over_lines():
    print("A template's comment over several lines, with tags in it")
    for text, want in (
            ("{# off for now:\n{% if job.x %}\n#}\nHello", "Hello"),
            ("Hi\n{#\n{% if job.x %}\nLayer 3\n{% endif %}\n#}\nBye",
             "Hi\n\nBye"),
            ("{#\n{% raw %}\n#}\n{% if 1 %}\nHello\n{% endif %}\nBye",
             "Hello\nBye"),
            # (not a comment: in a text, or kept as written)
            ("{{ '{#' }}\n{% if 1 %}\nHello\n{% endif %}\nBye",
             "{#\nHello\nBye"),
            ("{% set x =\n '{#' %}\n{% if 1 %}\nHello\n{% endif %}\nBye",
             "\nHello\nBye"),
            ("a\n{% raw %}\n{#\n{% endraw %}\n{% if 1 %}\nb\n{% endif %}\nc",
             "a\n{#\nb\nc")):
        try:
            got = pn.jj.render(text, {})
        except Exception as e:
            got = repr(e)
        check(f"{text!r}", got.strip() == want.strip(), got)


def test_eta_clock_change():
    print("An ETA over the night the clock changes")
    for zone, utc in (("Europe/Warsaw", "2027-03-27 21:00"),
                      ("Europe/Warsaw", "2027-10-30 20:00"),
                      ("America/New_York", "2027-03-14 02:00")):
        tz = ZoneInfo(zone)
        now = datetime.datetime.fromisoformat(utc + ":00+00:00").timestamp()
        me = types.SimpleNamespace(_zone=lambda: tz, _wall=lambda: now)
        got = pn.PushNotifications._eta(me, 36000)
        want = datetime.datetime.fromtimestamp(now + 36000, tz)
        check(f"{zone}, {utc}: ten hours later",
              pn.tp.fmt_value(got, "") == f"+1d {want:%H:%M}",
              (pn.tp.fmt_value(got, ""), str(want)))


async def test_thumbnails_go():
    print("Standalone: the thumbnails of old prints")
    from harnesses.moonraker import shim as ms
    asked = []

    async def call(method, p):
        n = p["filename"][:-6]
        return {"modified": 1, "size": 5, "thumbnails": [
            {"relative_path": f".thumbs/{n}-{x}.png"} for x in (32, 400)]}

    async def download(path, dest, most):
        asked.append(path)
        with open(dest, "wb") as f:
            f.write(b"x")
        return True
    d = tempfile.mkdtemp(dir=tp.WORK)
    fm = ms.FileManager(types.SimpleNamespace(
        client=types.SimpleNamespace(call=call, download=download),
        send_event=lambda *a: None), d)
    there = os.path.join(d, ".thumbs")
    for i in range(80):
        await fm.fetch_metadata(f"part{i}.gcode")
        # (a second apart, long ago, as their files say)
        for n in os.listdir(there):
            if n.startswith(f"part{i}-"):
                os.utime(os.path.join(there, n), (1e9 + i, 1e9 + i))
        if i == 60:
            await fm.fetch_metadata("part45.gcode")     # printed again
    left = os.listdir(there)
    check("80 files printed: the newest pictures and details are kept",
          len(left) <= ms.THUMBS_KEEP and "part79-400.png" in left
          and "part0-400.png" not in left
          and len(fm.meta) <= ms.META_KEEP, (len(left), len(fm.meta)))
    check("...and those of one printed again meanwhile",
          "part45-400.png" in left, left)
    os.remove(os.path.join(there, "part79-400.png"))
    del asked[:]
    await fm.fetch_metadata("part79.gcode")
    check("one that is gone is copied again, only that one",
          len(asked) == 1 and "part79-400.png" in os.listdir(there), asked)
    del asked[:]
    await fm.fetch_metadata("part0.gcode")
    check("an old file printed again has its picture",
          "part0-400.png" in os.listdir(there), asked)
    own = ms.FileManager(fm.shim, d, local=True)
    had = len(os.listdir(there))
    with patched(ms, THUMBS_KEEP=1):
        await own.fetch_metadata("new.gcode")
    check("on the printer, whose own they are: none removed",
          len(os.listdir(there)) == had)


async def test_port_of_links():
    print("The port in notifications' links")
    from fakeweb import TestClient, TestServer
    from pushraker.standalone import host as hm

    async def opened(docker, *at, conf=None, bind=None):
        """The links' port after the page was opened at each of these."""
        with tempfile.TemporaryDirectory() as d, \
                patched(hm, in_docker=lambda: docker):
            host = hm.Host(d)
            host.conf.update(conf or {})
            c = TestClient(TestServer(host.app()))
            await c.start_server()
            ports = []
            for one in at:
                one, _, proto = one.partition(" ")
                await c.get("/api/printers", headers=dict(
                    {"Host": one},
                    **({"X-Forwarded-Proto": proto} if proto else {})))
                ports.append(int(host.page_url("a").split(":")[2]
                                 .split("/")[0]))
            await c.close()
            return ports
    here = {"address": "192.168.7.5"}
    got = await opened(False, "192.168.7.5:4665", "localhost:9000",
                       "192.168.7.5")
    check("opened once through an SSH tunnel: the links stay",
          got == [4665] * 3, got)
    got = await opened(False, "192.168.7.5:8443 https", conf=here)
    check("...or behind an https proxy", got == [4665], got)
    got = await opened(False, "pi.local:4665",
                       conf=dict(here, public_port=9000))
    check("a tunnel's port saved by an earlier version: put right",
          got == [4665], got)
    got = await opened(False, "192.168.7.5:8080", conf=here)
    check("another port at the Pushraker address: that one", got == [8080],
          got)
    got = await opened(True, "192.168.7.5:8080", "localhost:9000",
                       "192.168.7.5:8090")
    check("Docker's -p 8080:4665: 8080, a tunnel changes nothing, another "
          "-p does", got == [8080, 8080, 8090], got)
    got = await opened(True, "localhost:8080", "nas.local:8090", conf=here)
    check("Docker, never opened at the Pushraker address: the port it was "
          "opened at", got == [8080, 8090], got)


async def test_no_host_header():
    print("A request that doesn't say what address it was sent to")
    from fakeweb import TestServer
    from pushraker.standalone import host as hm, webserver

    async def opened(at, docker=False):
        """The address saved after one request that came in by `at` (None:
        by the real one, a loopback)."""
        class Same:
            """The connection, but for the address it came in by."""
            def __init__(self, thing):
                self.thing = thing

            def __getattr__(self, name):
                got = getattr(self.thing, name)
                return Same(got) if name in ("stream", "socket") else got

            def getsockname(self):
                return at, 4665
        real = webserver.Request.__init__

        def init(self, app, conn, *a):
            real(self, app, conn if at is None else Same(conn), *a)
        with tempfile.TemporaryDirectory() as d, \
                patched(hm, in_docker=lambda: docker), \
                patched(webserver.Request, __init__=init):
            host = hm.Host(d)
            srv = TestServer(host.app())
            await srv.start_server()
            try:
                r, w = await asyncio.open_connection("127.0.0.1", srv.port)
                w.write(b"GET /api/printers HTTP/1.0\r\n\r\n")
                got = await asyncio.wait_for(r.read(), 10)
                w.close()
            finally:
                await srv.close()
            check("answered", b" 200 " in got[:20], got[:200])
            return host.conf.get("address") or ""
    for at, want in ((None, ""), ("192.168.7.5", "192.168.7.5"),
                     ("::ffff:192.168.7.5", "192.168.7.5"),
                     ("fd00::5", "fd00::5"), ("fe80::1%eth0", ""),
                     ("", "")):
        got = await opened(at)
        check(f"by {at}: the address saved is {want or 'none'}, never this "
              "computer's name", got == want, got)
    got = await opened("172.17.0.2", True)
    check("in Docker: not the container's", got == "", got)


async def test_stop_within():
    print("Told to stop while a name is being looked up (nothing ends that)")
    import signal
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.Popen([sys.executable, "-c", """
import socket, sys, threading, time
sys.path.insert(0, sys.argv[1])
from pushraker import sending, webclient
from pushraker.standalone import host
real = socket.getaddrinfo
def look(name, *a, **k):
    if name == "gone.test":
        time.sleep(40)
    return real(name, *a, **k)
socket.getaddrinfo = look
threading.Timer(1, lambda: (webclient._known(("gone.test", 1, 0)),
                sending._pool.submit(look, "gone.test", 1),
                print("asked", flush=True))).start()
host.run(sys.argv[2], int(sys.argv[3]), "127.0.0.1")
""", os.path.join(os.path.dirname(HERE), "src"), d,
                              str(parts.free_port())],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True)
        try:
            line = said = ""
            while line != "asked\n":
                line = r.stdout.readline()
                said += line
                if not line:
                    break
            t = time.monotonic()
            r.send_signal(signal.SIGTERM)
            try:
                code = r.wait(20)
            except subprocess.TimeoutExpired:
                code = "still running"
            took = time.monotonic() - t
        finally:
            r.kill()
            r.stdout.close()
        check("ended before Docker would kill it", code == 0 and took < 9,
              (code, took, said[-300:]))


async def test_stop_with_camera():
    print("Pushraker stopped with a camera page open")
    from fakeweb import ClientSession, web
    from pushraker.standalone import host as hm
    ended = []

    class Cam:
        async def live(self):
            try:
                while True:
                    yield b"\xff\xd8\xff" + b"x" * 2000
                    await parts.pause(.1)
            finally:
                ended.append("pictures")

        async def live_video(self):
            try:
                yield "video/mp4", b"head"
                while True:
                    yield b"part"
                    await parts.pause(.1)
            finally:
                ended.append("video")
    with tempfile.TemporaryDirectory() as d:
        host = hm.Host(d)
        host._printer = lambda request: None
        host._bridge = lambda p: Cam()
        runner = web.AppRunner(host.app())
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site.port
        async with ClientSession() as s:
            open_ = [await s.get(f"http://127.0.0.1:{port}/p/a/{x}")
                     for x in ("live.mjpeg", "live.mp4")]
            for r in open_:
                await r.content.read(4)
            t = time.monotonic()
            stop = asyncio.ensure_future(runner.cleanup())
            await asyncio.wait([stop], timeout=8)
            took = time.monotonic() - t
            check("it stops at once (Docker kills it after 10 seconds)",
                  stop.done() and took < 5, took)
            check("...and the cameras are let go",
                  sorted(ended) == ["pictures", "video"]
                  and not host._streams, ended)
            for r in open_:
                r.close()
        stop.cancel()


def test_starts_without_pwd():
    print("Standalone on a computer without Unix users (Windows)")
    r = subprocess.run([sys.executable, "-c", (
        "import sys; sys.modules['pwd'] = None\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from pushraker.standalone import owner, host\n"
        "print(owner.become('.'))"), os.path.join(HERE, "..", "src")],
        capture_output=True, text=True, timeout=60,
        env={k: v for k, v in os.environ.items()
             if k != "PUSHRAKER_DOCKER"})
    check("it is loaded, and stays the user it is",
          r.stdout.strip() == "None", r.stderr[-300:])


async def test_update_behind_answer():
    print("A status update just behind the subscription's answer")
    from harnesses.moonraker.shim import Shim

    class Client:
        notify, remote, requests = {}, {}, {}
        remote_missing = set()
        tap = on_connect = on_disconnect = None
        connected = asyncio.Event()

        async def call(self, method, params=None, timeout=30.):
            if method == "printer.objects.subscribe":
                return {"status": {"print_stats": {
                    "state": "printing", "filename": "a.gcode"}}}
            if method == "server.files.metadata":
                await parts.pause(.2)
                return {"size": 1, "modified": 1}
            return {}

    folder = tempfile.mkdtemp(dir=tp.WORK)
    shim = Shim("p", Client(), folder, host=object())
    seen = []

    async def update(status, _t):
        seen.append(status["print_stats"]["state"])

    async def ready():
        st = await shim.components["klippy_apis"].subscribe_objects(
            {"print_stats": None}, update)
        seen.append(st["print_stats"]["state"])
    asking = asyncio.ensure_future(ready())
    await asyncio.sleep(.05)        # (answered; the file's details awaited)
    await asyncio.wait_for(shim._on_status(
        {"print_stats": {"state": "paused"}}, 1.), 5)
    await asking
    check("the answer first, then what came behind it",
          seen == ["printing", "paused"], seen)
    # One that was stopped while it waited (the connection gone) doesn't
    # stop the answer; a subscription that fails lets the updates through
    asking = asyncio.ensure_future(ready())
    await asyncio.sleep(.05)
    waiting = asyncio.ensure_future(shim._on_status(
        {"print_stats": {"state": "complete"}}, 2.))
    await asyncio.sleep(.01)
    waiting.cancel()
    await asking
    check("an update stopped while waiting leaves the answer",
          seen[-1] == "printing" and shim._answering is None, seen)

    async def no(*_a, **_k):
        raise RuntimeError("gone")
    shim.client.call = no
    st = await shim.components["klippy_apis"].subscribe_objects(
        {"print_stats": None}, update, default={})
    await asyncio.wait_for(shim._on_status(
        {"print_stats": {"state": "paused"}}, 3.), 5)
    check("after a subscription that failed, updates flow",
          st == {} and seen[-1] == "paused", seen)


async def test_two_subscriptions_at_once():
    print("Two subscriptions asked at once, the first one's answer last")
    from harnesses.moonraker.shim import Shim
    slow = asyncio.Event()
    asked = []

    class Client:
        notify, remote, requests = {}, {}, {}
        remote_missing = set()
        tap = on_connect = on_disconnect = None
        connected = asyncio.Event()

        async def call(self, method, params=None, timeout=30.):
            if method == "printer.objects.subscribe":
                asked.append(1)
                if len(asked) == 1:
                    await slow.wait()
                return {"status": {"print_stats": {
                    "state": "standby", "filename": ""}}}
            return {}

    shim = Shim("p", Client(), tempfile.mkdtemp(dir=tp.WORK), host=object())
    seen = []

    async def update(status, _t):
        seen.append(status["print_stats"]["state"])

    async def ready():
        st = await shim.components["klippy_apis"].subscribe_objects(
            {"print_stats": None}, update)
        seen.append(st["print_stats"]["state"])
    first = asyncio.ensure_future(ready())
    await asyncio.sleep(.01)
    await ready()               # (a plugin installed just then: _repick)
    behind = asyncio.ensure_future(shim._on_status(
        {"print_stats": {"state": "printing"}}, 1.))
    await asyncio.sleep(.05)
    slow.set()
    await first
    await asyncio.wait_for(behind, 5)
    check("the update waits for the first one's answer too",
          seen == ["standby", "standby", "printing"]
          and shim._answering is None, seen)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if not name.startswith("test_") or not callable(t) or \
                (only and name not in only):
            continue
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(name, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{cf._passes} passed, {cf._failures} failed")
    sys.exit(1 if cf._failures else 0)
