#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker never keeps a printer from starting or running
(bootguard.py): starts that didn't get to running steadily are counted;
past the limit Pushraker loads paused, with a page to turn it back on.

  python3 tests/test_bootguard.py
"""

import asyncio
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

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


class FakeServer:
    def __init__(self, data):
        self.data = data
        self.endpoints = {}

    def get_app_args(self):
        return {"data_path": self.data}

    def register_endpoint(self, path, methods, cb, transports=None,
                          wrap_result=True, content_type=None,
                          auth_required=True):
        self.endpoints[path] = cb


class FakeConfig:
    def __init__(self, server):
        self.server = server

    def get_server(self):
        return self.server

    def error(self, msg):
        return Exception(msg)


def run():
    from pushraker import bootguard as bg
    from pushraker import component as comp
    boot = ["boot-1"]       # names each start, for reading only
    with tempfile.TemporaryDirectory() as data:
        g = bg.BootGuard(data)
        check("a fresh printer: not paused", not g.paused())
        # Starts that never got to running steadily (each a power cut)
        for n in range(bg.TRIPS):
            boot[0] = f"cut-{n}"
            g.starting()
            check(f"start {n + 1}, the ones before it unfinished: not "
                  "paused yet", not g.paused(), g.info())
        boot[0] = "cut-x"
        g.starting()
        check(f"{bg.TRIPS} starts in a row that didn't get to running "
              "steadily, then another: paused", g.paused()
              and "times in a row" in g.why(), g.info())
        g.resume()
        check("turned back on: not paused, the record cleared",
              not g.paused() and not g.info())
        # Starts that ran steadily, then crashes later: never counted
        for n in range(bg.TRIPS + 2):
            g.starting()
            g.good()
        check("starts that ran steadily, however many and however they "
              "ended: not paused", not g.paused(), g.info())
        # An old record's crash count doesn't pause
        g._write({"running": True, "crashes": [1, 2, 3]})
        check("an old record's Moonraker crashes: not paused",
              not g.paused(), g.info())
        g.starting()
        check("...and dropped at the next start", "crashes" not in g.info())
        g.resume()
        # Moonraker loading it: paused, a page and a way back, nothing else
        for n in range(bg.TRIPS):
            boot[0] = f"z{n}"
            g.starting()
        boot[0] = "z-last"
        srv = FakeServer(data)
        c = comp.load_component(FakeConfig(srv))
        check("paused: Moonraker gets an inert component, not Pushraker",
              isinstance(c, comp.Paused), type(c).__name__)
        check("...with its page and the way to turn it back on, nothing "
              "else", set(srv.endpoints) == {
                  comp.PAGE_ENDPOINT, comp.PAGE_SHORT,
                  "/server/pushraker/resume"}, list(srv.endpoints))
        page = asyncio.run(c._ep_page(None))
        check("...the page says why and offers to turn it back on",
              "paused itself" in page and "Turn Pushraker back on" in page
              and "times in a row" in page)
        asyncio.run(c.close())
        check("...paused stays paused (stopping doesn't clear it)",
              bg.BootGuard(data).paused())
        # (as Moonraker calls it: the request's headers are its handler's)
        class Handler:
            def __init__(self, headers):
                self.request = type("R", (), {"method": "POST",
                                              "headers": headers})()

            async def post(self):
                req = type("W", (), {
                    "get_action": lambda s: "POST",
                    "get_args": lambda s: {},
                    "get_client_connection": lambda s: None})()
                return await c._ep_resume(req)
        srv.error = lambda msg, code=400: Exception(f"{code} {msg}")
        try:
            asyncio.run(Handler({"Host": "printer", "Origin":
                                 "http://evil.example"}).post())
            said = ""
        except Exception as e:
            said = str(e)
        check("another site's page can't turn it back on",
              said.startswith("428") and bg.BootGuard(data).paused(), said)
        asyncio.run(Handler({"Host": "printer",
                             "Origin": "http://printer"}).post())
        check("turned back on from the page: the next start runs",
              not bg.BootGuard(data).paused())
        # Pushraker failing to load isn't Moonraker failing to start
        g.resume()
        boot[0] = "same-boot"
        loaded = []
        for n in range(bg.TRIPS + 2):
            try:
                loaded.append(comp.load_component(FakeConfig(FakeServer(data))))
            except Exception:
                loaded.append(None)     # FakeServer can't host it
        check("Pushraker failing to load, Moonraker restarted each time: "
              "never paused",
              not any(isinstance(c, comp.Paused) for c in loaded)
              and not bg.BootGuard(data).paused(),
              bg.BootGuard(data).info())
        # A garbled record never stops a start
        with open(g.path, "w") as f:
            f.write("{nonsense")
        check("a garbled record: not paused, no error",
              not bg.BootGuard(data).paused())
    # A data folder that can't be written to (a full disk, read-only)
    with tempfile.TemporaryDirectory() as data:
        with open(os.path.join(data, "pushraker"), "w") as f:
            f.write("")         # (a file where the folder goes)
        g = bg.BootGuard(data)
        for _ in range(bg.TRIPS + 1):
            bg.BootGuard(data).starting()
        check("starts are counted all the same: paused", g.paused(),
              g.info())
        check("...turned back on: kept", g.resume() and not g.paused())
        for _ in range(bg.TRIPS + 1):
            g.starting()
        os.remove(os.path.join(data, "pushraker"))
        check("...the folder writable again: its record takes over",
              g.resume() and not g.paused()
              and os.path.isfile(g.path) and not os.path.exists(g.spare))
        real, spare = g._put, g.spare

        def full(*_a):
            raise OSError(28, "No space left on device")
        g._put = full
        check("...nowhere to write: turning back on says so, a start goes "
              "on", g.resume() is False and g.starting() is None)
        g._put = real
        for n in (spare,):
            if os.path.exists(n):
                os.remove(n)
    # Heavy work's memory budget
    b = bg.Budget()
    b.check()
    hog = bytearray((bg.GROWTH_MB + 40) * 1024 * 1024)
    for i in range(0, len(hog), 4096):
        hog[i] = 1          # touched: really in memory
    try:
        b.check()
        stopped = ""
    except bg.TooHeavy as e:
        stopped = str(e)
    del hog
    check("heavy work stopped once this process grows past its budget",
          bg.rss_mb() < 0 or "too much" in stopped, stopped)
    check("free memory is read (Linux)", bg.free_mb() > 0, bg.free_mb())


AGAIN = """
import collections, gc, logging, os, sys, threading, time, weakref
top, tests = sys.argv[1:]
sys.path.insert(0, tests)
from test_bootguard import FakeConfig, FakeServer
sys.path.insert(0, top)
import pushraker.start as start
sent = []
tornado = logging.getLogger("tornado.application")
begun = threading.Event()

def names():
    return dict(collections.Counter(
        t.name.rstrip("0123456789").rstrip("-_") for t in
        threading.enumerate() if t is not threading.main_thread()
        and "bootguard" not in t.name.lower()))
filters = []
for n in range(4):
    now = sys.modules["pushraker.start"]
    # (a start of its own each time: too many in a row are paused)
    now.load_component(FakeConfig(FakeServer(os.path.join(top, str(n)))))
    webclient = sys.modules["pushraker.webclient"]
    webclient._known(("127.0.0.1", 1, 0))
    m = sys.modules
    for pool in (m["pushraker.sending"]._pool, m["pushraker.lowprio"].POOL):
        pool.submit(int)
    def slow(n=n):
        begun.set()
        time.sleep(.5)
        sent.append(n)
    begun.clear()
    m["pushraker.sending"]._pool.submit(slow)
    begun.wait(5)
    filters.append(len(tornado.filters))
    if not n:
        first = names()
    del m, webclient, now
    path = os.path.join(top, "pushraker", "lowprio.py")
    later = time.time_ns() + (n + 1) * 10 ** 10
    os.utime(path, ns=(later, later))
time.sleep(1.2)
print(repr((sent, first, names(), filters)))
"""


def updated():
    print("Updated again and again inside a running Moonraker")
    import shutil
    import subprocess
    with tempfile.TemporaryDirectory() as top:
        shutil.copytree(os.path.join(HERE, "..", "src", "pushraker"),
                        os.path.join(top, "pushraker"))
        # (the threads and filters are those modules' own)
        with open(os.path.join(top, "pushraker", "component.py"), "w") as f:
            f.write("from . import lowprio, sending, webclient\n"
                    "def _load(*_a):\n    return object()\n")
        r = subprocess.run([sys.executable, "-c", AGAIN, top, HERE],
                           capture_output=True, text=True, timeout=60)
        try:
            sent, first, last, filters = eval(r.stdout.strip())
        except SyntaxError:
            check("runs", False, r.stderr[-600:])
            return
    check("what is being sent isn't cut off", sent == [0, 1, 2, 3], sent)
    check("no threads of the versions before stay", sum(last.values())
          <= sum(first.values()), (first, last))
    check("...nor their filters on Tornado's log", len(set(filters)) == 1,
          filters)


def notifier():
    print("Moonraker's own [notifier] has its lines back")
    import logging
    from pushraker.component import SendLog
    log = logging.getLogger("apprise")
    was = log.propagate, log.handlers[:], log.level
    try:
        for handlers, back in (([], True), ([logging.NullHandler()], True),
                               ([logging.StreamHandler()], False)):
            log.propagate, log.handlers[:] = False, handlers
            SendLog.give_back()
            check(f"with {[type(h).__name__ for h in handlers]}: "
                  + ("given back" if back else "somebody else's, left"),
                  log.propagate is back)
    finally:
        log.propagate, log.handlers[:] = was[0], was[1]
        log.setLevel(was[2])


if __name__ == "__main__":
    run()
    updated()
    notifier()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
