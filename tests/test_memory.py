#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What sending notifications used of the memory is handed back to the system
soon after, without holding a print up (resources.trim_soon).

  python3 tests/test_memory.py"""

import asyncio
import os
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


async def main():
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
