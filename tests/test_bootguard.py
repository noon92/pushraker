#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker never keeps a printer from starting or running
(bootguard.py): starts that didn't get to running steadily, and Moonraker
crashes while the computer stayed up, are counted; past the limit
Pushraker loads paused, with a page to turn it back on.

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
    boot = ["boot-1"]
    bg.boot_id = lambda: boot[0]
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
        # A good start, then power cuts and deliberate stops: no crash
        boot[0] = "a"
        g.starting()
        g.good()
        boot[0] = "b"           # power cut: a new boot
        g.starting()
        g.good()
        g.stopped()             # Moonraker restarted on purpose
        g.starting()
        g.good()
        check("power cuts and deliberate restarts: never a crash",
              not g.paused() and not g.info().get("crashes"), g.info())
        # Moonraker killed while the computer stayed up (same boot)
        g.starting()            # previous run never stopped: a crash
        g.good()
        check("one crash: noted, not paused", not g.paused()
              and len(g.info().get("crashes") or []) == 1, g.info())
        g.starting()
        check(f"{bg.CRASHES} crashes in a day: paused, saying why",
              g.paused() and "crashed" in g.why(), g.why())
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
        asyncio.run(c._ep_resume(None))
        check("turned back on from the page: the next start runs",
              not bg.BootGuard(data).paused())
        # Pushraker failing to load isn't Moonraker failing to start, and
        # Moonraker restarted after it isn't Moonraker crashing
        g.resume()
        boot[0] = "same-boot"
        loaded = []
        for n in range(bg.TRIPS + 2):
            try:
                loaded.append(comp.load_component(FakeConfig(FakeServer(data))))
            except Exception:
                loaded.append(None)     # FakeServer can't host it
        check("Pushraker failing to load, Moonraker restarted each time: "
              "never paused, no crash noted",
              not any(isinstance(c, comp.Paused) for c in loaded)
              and not bg.BootGuard(data).paused()
              and not bg.BootGuard(data).info().get("crashes"),
              bg.BootGuard(data).info())
        # A crash noted when the clock was right, the next before the
        # clock is set (no clock until online): not "twice in a day"
        g.resume()
        g.starting()
        g.good()
        g.starting()            # a crash, today
        g.good()
        real = bg.time.time
        bg.time.time = lambda: real() - 200 * bg.DAY
        try:
            g.starting()        # a crash, the clock months behind
            check("a crash long before or after another by the clock: "
                  "not twice in a day", not g.paused(), g.info())
        finally:
            bg.time.time = real
        g.resume()
        # A garbled record never stops a start
        with open(g.path, "w") as f:
            f.write("{nonsense")
        check("a garbled record: not paused, no error",
              not bg.BootGuard(data).paused())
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


if __name__ == "__main__":
    run()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
