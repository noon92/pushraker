#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker never competes with Klipper for the CPU (lowprio.py): its
work runs in its own threads at nice 19, the programs it starts at nice
19, Moonraker's own threads untouched.

  python3 tests/test_lowprio.py
"""

import asyncio
import os
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import lowprio  # noqa: E402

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


class FakeLoop:
    def __init__(self):
        self.made = []

    def create_task(self, coro):
        self.made.append(coro)
        return asyncio.ensure_future(coro)


async def main():
    print("Low priority (lowprio.py)")
    linux = sys.platform.startswith("linux")
    loop = lowprio.Loop(FakeLoop())
    nice = await loop.run_in_thread(lowprio.thread_nice)
    check("work handed to a thread runs at nice 19",
          nice == 19 or not linux, nice)
    name = await loop.run_in_thread(lambda: threading.current_thread().name)
    check("...in pushraker's own threads", name.startswith("pushraker"),
          name)
    mine = lowprio.thread_nice()
    other = await asyncio.get_event_loop().run_in_executor(
        None, lowprio.thread_nice)
    check("the event loop's thread and other threads untouched",
          mine == other and mine != 19, (mine, other))

    async def job():
        return 1
    t = loop.create_task(job())
    check("everything else is the event loop's own",
          await t == 1 and loop._loop.made)
    out = subprocess.run(
        [sys.executable, "-c",
         "import os; print(os.getpriority(os.PRIO_PROCESS, 0))"],
        preexec_fn=lowprio.preexec, capture_output=True, text=True)
    check("a started program runs at nice 19",
          out.stdout.strip() == "19" or not linux, out.stdout)

    # The component uses it, so the harnesses' code (in run_in_thread)
    # does too
    sys.path.insert(0, HERE)
    import test_pushraker as t
    lowprio.USE_POOL = True          # test_pushraker switches it off
    t.reset_world()
    server, c = t.make({}, {})
    check("the component's event loop is the low-priority one",
          isinstance(c.eventloop, lowprio.Loop))
    nice = await c.eventloop.run_in_thread(lowprio.thread_nice)
    check("...its work at nice 19", nice == 19 or not linux, nice)
    import inspect
    from pushraker import extensions as ex
    src = inspect.getsource(ex.REGISTRY.module("creality"))
    check("the Hi's capture and ffmpeg start at nice 19",
          src.count("preexec_fn=lowprio.preexec") == 2
          and "os.nice(" not in src)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
