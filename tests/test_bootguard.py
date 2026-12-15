#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker never keeps a printer from starting (bootguard.py): starts
that didn't get to running steadily are counted; after TRIPS in a row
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
    with tempfile.TemporaryDirectory() as data:
        g = bg.BootGuard(data)
        check("a fresh printer: not paused", not g.paused())
        g.starting()
        check("one start that didn't finish: not paused yet",
              not g.paused())
        g.good()
        g.starting()
        g.starting()
        check(f"{bg.TRIPS} starts in a row that didn't get to running "
              "steadily: paused", g.paused(), g.info())
        g.resume()
        check("turned back on: not paused, the count cleared",
              not g.paused() and not g.info())
        g.starting()
        g.good()
        g.starting()
        check("a good start in between: the count starts again",
              not g.paused(), g.info())
        # Moonraker loading it: paused, a page and a way back, nothing else
        g.starting()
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
        check("...paused stays paused (another start doesn't clear it)",
              bg.BootGuard(data).paused())
        asyncio.run(c._ep_resume(None))
        check("turned back on from the page: the next start runs",
              not bg.BootGuard(data).paused())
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
