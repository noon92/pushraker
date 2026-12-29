#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What sending notifications used of the memory is handed back to the system
soon after, without holding a print up (resources.trim_soon).

  python3 tests/test_memory.py"""

import asyncio
import os
import statistics
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn, check = tp.pn, tp.check
res = pn.resources
RAN = []


async def until(done, most=10.):
    for _ in range(int(most / .02)):
        if done():
            return
        await asyncio.sleep(.02)


def trim(collect=True):
    RAN.append((collect, threading.current_thread(),
                pn.lowprio.thread_nice()))


async def test_once():
    print("Once after several were sent")
    RAN.clear()
    for _ in range(6):
        res.trim_soon()
        await asyncio.sleep(.05)
    check("not while more are being sent", not RAN, RAN)
    await until(lambda: RAN)
    await asyncio.sleep(.5)
    check("once when it has been quiet for a while", len(RAN) == 1, RAN)
    check("without stopping every thread to look for garbage",
          RAN[0][0] is False)
    check("not on the event loop, and in no thread that a busy processor "
          "holds up while the event loop waits for it",
          RAN[0][1] is not threading.current_thread()
          and RAN[0][2] == pn.lowprio.thread_nice(), RAN)
    printing = [True]
    RAN.clear()
    res.trim_soon(lambda: printing[0])
    await asyncio.sleep(.8)
    check("not while printing", not RAN, RAN)
    printing.clear()
    printing.append(False)
    await until(lambda: RAN)
    check("...but after it, with nothing else sent", len(RAN) == 1, RAN)
    RAN.clear()
    res.trim_soon()
    res.trim_off()
    await asyncio.sleep(.5)
    check("closed meanwhile: not at all", not RAN, RAN)


async def test_sent():
    print("A notification")
    tp.reset_world()
    log = []
    _server, c = tp.make({}, {"complete": [
        (ch, tp.FakeService(log, ch), False) for ch in ("ntfy", "telegram")]})
    RAN.clear()
    tp.STATE["print_stats"] = tp.ps("standby")
    await c._send_unchecked("complete", "Done", "Benchy.gcode")
    await until(lambda: RAN)
    await asyncio.sleep(.5)
    check("sent to several destinations: handed back once",
          len(log) == 2 and len(RAN) == 1, (log, RAN))
    RAN.clear()
    c._on_printer = True
    c._status["print_stats"]["state"] = "printing"
    await c._send_unchecked("complete", "Done", "Benchy.gcode")
    await asyncio.sleep(.8)
    check("Pushraker on the printer, which prints: later", not RAN, RAN)
    c._status["print_stats"]["state"] = "complete"
    await until(lambda: RAN)
    check("...once the print is over", len(RAN) == 1, RAN)
    RAN.clear()
    c._status["print_stats"]["state"] = "printing"
    await c._send_unchecked("complete", "Done", "Benchy.gcode")
    c._closed = True
    await asyncio.sleep(1.)
    check("Moonraker restarted meanwhile: nothing waits for that print",
          res._soon is None, res._soon)
    c._on_printer = False


UNUSED = """
import sys
sys.path.insert(0, sys.argv[1])
import importlib.metadata, tornado.web, jinja2, requests
had = set(sys.modules)
import pushraker.component
print(" ".join(sorted(set(sys.modules) - had)))
"""


def test_start():
    print("What is only needed now and then isn't loaded at a start")
    r = subprocess.run([sys.executable, "-c", UNUSED,
                        os.path.join(HERE, "..", "src")],
                       capture_output=True, text=True)
    got = set(r.stdout.split())
    check("the program itself is", "pushraker.component" in got, r.stderr)
    rare = {"tarfile", "statistics", "fractions", "pushraker.value_texts",
            "pushraker.scrub", "pushraker.drawing", "pushraker.mailsend",
            "PIL"}
    check("not these", not got & rare, got & rare)
    mid = pn.preptimes._median, pn.preptimes._middle
    lists = [[3.], [4., 1.], [5., 1., 3.], [1., 9., 2., 4.]]
    check("the middle of some times, as Python's statistics has it",
          [(mid[0](x), mid[1](x)) for x in lists] == [
              (statistics.median(x), statistics.median_low(x))
              for x in lists])


async def test_page_let_go():
    print("The settings page is let go of a while after it was opened")
    tp.reset_world()
    _server, c = tp.make({}, {})
    kept, pn.PAGE_KEPT = pn.PAGE_KEPT, .6
    try:
        for _ in range(3):
            await c._ep_page(tp.WebRequest("GET", {}))
            await asyncio.sleep(.3)
        check("opened again and again: kept", bool(pn._PAGES))
        await until(lambda: not pn._PAGES, 5.)
        check("...then gone", not pn._PAGES, list(pn._PAGES))
        check("...and made again when it is opened",
              len(await c._ep_page(tp.WebRequest("GET", {}))) > 100000)
    finally:
        pn.PAGE_KEPT = kept


async def main():
    test_start()
    await test_page_let_go()
    res.QUIET, res.AGAIN, real, res.trim = .3, .2, res.trim, trim
    try:
        await test_once()
        await test_sent()
    finally:
        res.trim = real


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{tp._passes} passed, {tp._failures} failed")
    sys.exit(1 if tp._failures else 0)
