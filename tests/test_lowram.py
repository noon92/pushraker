#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Low RAM mode (pushraker.lowram), on test_pushraker.py's stand-ins.

  python3 tests/test_lowram.py
"""

import asyncio
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
lr = pn.lowram
DATA = os.path.join(tp.WORK, "data")
_failures = 0


def check(name, ok, detail=""):
    global _failures
    _failures += not ok
    print(f"  {'ok   ' if ok else 'FAIL '} {name}"
          + ("" if ok else f"  {str(detail)[:600]}"))


def free(part):
    """So much of the memory free from now on."""
    lr.read = lambda: lr.Memory(1000 * part, 1000)
    lr._at = -1e9


def test_thermostat():
    m = lambda part, pretended=False: lr.Memory(part, 1., pretended)
    got, on = [], False
    for part in (.2, .11, .09, .11, .149, .16, .11, .09):
        on = lr.next_state(on, m(part), True)
        got.append(on)
    check("in under 10 %, out over 15 %", got == [
        False, False, True, True, True, False, False, True], got)
    check("in only during a print", not lr.next_state(False, m(.01), False))
    check("stays on after the print", lr.next_state(True, m(.12), False))
    check("unknown memory: off", not lr.next_state(True, None, True))


def test_pretend():
    folder = os.path.join(DATA, "pushraker")
    os.makedirs(folder, exist_ok=True)
    lr.home(folder)
    path = os.path.join(folder, lr.PRETEND_FILE)
    check("no file: nothing pretended", lr.pretend() is None)
    for text, want in (("pretend 8% free\n", .08), ("8", None),
                       ("pretend 8% free, please", None), ("", None)):
        with open(path, "w") as f:
            f.write(text)
        check(repr(text), lr.pretend() == want, lr.pretend())
    with open(path, "w") as f:
        f.write("pretend 8% free")
    os.utime(path, (time.time() - 3700,) * 2)
    check("an hour later: no longer", lr.pretend() is None)
    os.remove(path)


async def test_sending():
    tp.reset_world()
    log = []
    svc = [("ntfy", tp.FakeService(log, "ntfy"), False)]
    c = tp.make({}, {r: svc for r in (
        "progress", "complete", "error", "cancelled", "pushraker_error")})[1]

    real = pn.PushNotifications._fetch_snapshot.__get__(c)
    asked = []
    c.eventloop.take_picture = lambda *a: asked.append(a) or real_none()

    async def real_none():
        return None
    c._status["print_stats"]["state"] = "printing"
    free(.5)
    lr._on = False
    c._ram_look()
    check("with room: Progress is sent",
          await c._send("progress", "42%", "x") and len(log) == 1, log)
    free(.09)
    log.clear()
    check("low: Progress is not", not await c._send("progress", "43%", "x"))
    await asyncio.sleep(.3)
    check("told once, as a Pushraker error", len(log) == 1
          and "Low RAM mode is on: less than 10%" in log[0]["body"]
          and log[0]["body"].endswith("is free."), log)
    log.clear()
    for rid, ev, want in (("error", None, True), ("complete", None, True),
                          ("cancelled", None, False),
                          ("cancelled", {"fault": {"code": "1"}}, True)):
        log.clear()
        await c._send(rid, rid, "x", event=ev)
        await asyncio.sleep(.05)
        check(f"low: {rid} {ev or ''} {'sent' if want else 'not sent'}",
              bool(log) == want, log)
    asked.clear()
    c.snapshot_url = "http://127.0.0.1:1/x"
    await real(key="error")
    check("no picture for a fault", not asked, asked)
    await real(key="complete")
    check("Print complete's is taken", len(asked) == 1, asked)
    c._status["print_stats"]["state"] = "standby"
    try:
        said = c._diag_ready_check()
    except Exception as e:
        said = str(e)
    check("diagnostics refused", "low on memory" in said, said)
    c._status["print_stats"]["state"] = "printing"
    free(.12)
    c._ram_look()
    check("12 %: still on", c._ram_low)
    free(.2)
    c._ram_look()
    log.clear()
    check("20 %: over, Progress is sent again", not c._ram_low
          and await c._send("progress", "44%", "x") and len(log) == 1, log)


if __name__ == "__main__":
    test_thermostat()
    test_pretend()
    asyncio.run(test_sending())
    print("FAILED" if _failures else "all passed")
    sys.exit(1 if _failures else 0)
