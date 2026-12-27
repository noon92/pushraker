#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Low RAM mode (pushraker.lowram), on test_pushraker.py's stand-ins.

  python3 tests/test_low_ram.py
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
    """So much of the memory free from now on (None: can't be read)."""
    lr.read = lambda: None if part is None else lr.Memory(1000 * part, 1000)
    lr._at = -1e9


def printer(on_printer=True, state="printing"):
    """(the component, what its destination got, the pictures taken)."""
    tp.reset_world()
    log, taken = [], []
    svc = [("ntfy", tp.FakeService(log, "ntfy"), False)]
    c = tp.make({}, {r: svc for r in (
        "started", "progress", "paused", "complete", "error", "cancelled",
        "macro_low", "macro_max", "pushraker_error")})[1]
    c._on_printer = on_printer

    async def camera(*a):
        taken.append(a)
        return None
    c.eventloop.take_picture = camera
    c._fetch_snapshot = pn.PushNotifications._fetch_snapshot.__get__(c)
    c.snapshot_url = "http://127.0.0.1:1/x"
    c._status["print_stats"]["state"] = state
    lr.home(DATA if on_printer else "")
    pn._ERRORS_SEEN.clear()
    return c, log, taken


async def sends(c, log, rid, event=None):
    log.clear()
    await c._send(rid, rid, "x", event=event)
    await asyncio.sleep(.05)
    return any("Low RAM" not in m["body"] for m in log)


def test_thermostat():
    lr.home(DATA)
    got = []
    for part in (.2, .11, .09, .11, .149, .101, .16, .11, .101, .09, None):
        free(part)
        got.append(lr.low())
    check("in under 10 %, out over 15 %, between them as it was; unknown: "
          "never", got == [False, False, True, True, True, True, False,
                           False, False, True, False], got)
    lr.home("")
    free(.01)
    check("not on a printer: never", not lr.low())

    def broken():
        raise ValueError("odd")
    lr.home(DATA)
    lr.read, lr._at = broken, -1e9
    check("reading fails in an odd way: never", not lr.low())


def test_real_memory():
    m = lr.read()
    check("this computer's memory is read (Linux)",
          m is None if sys.platform != "linux" else
          m is not None and 0 < m.free <= m.total and not m.pretended, m)


def test_pretend():
    folder = os.path.join(DATA, "pushraker")
    os.makedirs(folder, exist_ok=True)
    lr.home(folder)
    path = os.path.join(folder, lr.PRETEND_FILE)
    check("no file: nothing pretended", lr._pretend() is None)
    for text, want in (("pretend 8% free\n", .08), ("8", None),
                       ("pretend 8% free, please", None), ("", None),
                       ("\u0430", None)):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        check(ascii(text), lr._pretend() == want, lr._pretend())
    with open(path, "w") as f:
        f.write("pretend 8% free")
    os.utime(path, (time.time() - 3700,) * 2)
    check("an hour later: no longer", lr._pretend() is None)
    os.remove(path)


async def test_sending():
    c, log, taken = printer()
    free(.5)
    check("with room: Progress is sent, with a picture taken",
          await sends(c, log, "progress") and len(taken) == 1, (log, taken))
    free(.09)
    log.clear()
    c._ram_look()
    await asyncio.sleep(.3)
    check("in: told, as a Pushraker error", len(log) == 1
          and "Low RAM mode is on: less than 10%" in log[0]["body"]
          and log[0]["body"].endswith("is free."), log)
    for part in (.12, .09, .16, .09):
        free(part)
        log.clear()
        c._ram_look()
        await asyncio.sleep(.05)
        check(f"{part:.0%}: not told again", not log, log)
    taken.clear()
    for rid, ev, want in (
            ("started", None, False), ("progress", None, False),
            ("paused", None, False), ("cancelled", None, False),
            ("macro_low", None, False), ("macro_max", None, True),
            ("error", None, True), ("paused", {"fault": {"code": "1"}}, True),
            ("cancelled", {"fault": {"code": "1"}}, True)):
        check(f"low: {rid} {ev or ''} {'sent' if want else 'not sent'}",
              await sends(c, log, rid, ev) == want, log)
    check("no picture taken for any of them", not taken, taken)
    check("Print complete is sent, its picture taken",
          await sends(c, log, "complete") and len(taken) == 1, (log, taken))
    free(.2)
    check("20 %: over, Progress is sent again",
          await sends(c, log, "progress") and not c._ram_low, log)


async def test_after_a_print():
    c, log, _ = printer(state="cancelled")
    free(.05)
    c._job_ended = time.monotonic()
    check("just ended: Print cancelled isn't sent",
          not await sends(c, log, "cancelled"), log)
    c._job_ended = time.monotonic() - 61
    check("a minute later: everything is sent",
          await sends(c, log, "progress"), log)


async def test_no_print():
    c, log, taken = printer(state="standby")
    free(.05)
    check("nothing prints: everything is sent, with its picture",
          await sends(c, log, "progress") and len(taken) == 1
          and not c._ram_low, (log, taken))
    said = ""
    try:
        c._diag_ready_check()
    except Exception as e:
        said = str(e)
    check("diagnostics wait", "low on memory" in said, said)
    got = await c._ep_preview_image(tp.WebRequest(
        "POST", {"key": "complete", "image": "camera"}))
    check("the editor's picture waits", got["image"] is None
          and "low on memory" in str(got.get("error")), got)
    said = ""
    try:
        lr.need()
    except RuntimeError as e:
        said = str(e)
    check("updates and downloads wait", "low on memory" in said, said)


async def test_standalone():
    c, log, taken = printer(on_printer=False)
    free(.01)
    check("standalone: everything is sent", await sends(c, log, "progress")
          and len(taken) == 1, (log, taken))


async def test_never_in_the_way():
    """Whatever breaks in the guard: notifications go on as usual"""
    for owner, name in ((lr, "low"), (pn.PushNotifications, "_ram_told"),
                        (pn.PushNotifications, "_ram_stops_"),
                        (pn.resources, "trim")):
        c, log, _ = printer()
        free(.05)

        def broken(*a, **kw):
            raise KeyError("odd")
        if name == "_ram_stops_":
            owner, name = pn.cfgmod, "dnd_fault"
            c._ram_low = True
        was = getattr(owner, name)
        setattr(owner, name, broken)
        try:
            if name != "dnd_fault":
                check(f"{name} raises: a fault is sent",
                      await sends(c, log, "error"), log)
            if name == "low":
                check("low raises: Progress is sent too",
                      await sends(c, log, "progress"), log)
            if name == "dnd_fault":
                check("what is a fault can't be told: not held back",
                      not c._ram_stops("progress", None))
            if name == "trim":
                c._ram_free()
                check("freeing raises: nothing comes of it", True)
        finally:
            setattr(owner, name, was)


if __name__ == "__main__":
    test_real_memory()
    test_thermostat()
    test_pretend()
    for t in (test_sending, test_after_a_print, test_no_print,
              test_standalone, test_never_in_the_way):
        asyncio.run(t())
    print("FAILED" if _failures else "all passed")
    sys.exit(1 if _failures else 0)
