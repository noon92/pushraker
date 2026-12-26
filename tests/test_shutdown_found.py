#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""On a printer, inside Moonraker: what Pushraker missed while Moonraker
restarted. Moonraker sends no shutdown event for a Klipper that was shut
down already when it started, only "server:klippy_started" with the state
it found (its klippy_connection.py, the same from October 2021 on: a text
then, its KlippyState since 2023). And what is kept as told is only what
was sent: nothing that happens while Pushraker stops, and an update that
was taken back is said by a printer whose settings are read only later.
On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_shutdown_found.py [test_name ...]
"""

import asyncio
import enum
import logging
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402

pn = tp.pn
_passes = _failures = 0
TIMER = "MCU 'mcu' shutdown: Timer too close"
HEATER = "Heater extruder not heating at expected rate"


class KlippyState(enum.Enum):       # (Moonraker's, since 2023)
    READY = 2
    SHUTDOWN = 4


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:700]}")


def printer(log, state="shutdown", rows=("shutdown",)):
    """Moonraker just started on a printer whose Klipper is in `state`."""
    server, c = tp.make({}, {r: [("ntfy", tp.FakeService(log, "ntfy"),
                                  False)] for r in rows})
    server.get_klippy_state = lambda: state
    return server, c


def shut_down(message):
    tp.STATE["webhooks"] = {
        "state": "shutdown", "state_message": message
        + "\nOnce the underlying issue is corrected, use the\n"
        "\"FIRMWARE_RESTART\" command to reset the firmware."}


async def started(server, state):
    await server.handlers["server:klippy_started"](state)
    await parts.pause(.5)


def texts(log):
    return [e["body"] for e in log if e["ok"]]


async def test_found_at_start():
    print("Moonraker starts, and Klipper is shut down already")
    for how, state in (("a Moonraker up to 2023", "shutdown"),
                       ("today's Moonraker", KlippyState.SHUTDOWN)):
        tp.reset_world()
        log = []
        server, c = printer(log)
        # (the Pushraker before the restart saw Klipper running)
        c._klipper_keep("ready")
        shut_down(TIMER)
        await started(server, state)
        check(f"{how}: Klipper shut down while Moonraker restarted is told",
              len(log) == 1 and TIMER in texts(log)[0]
              and "FIRMWARE_RESTART" not in texts(log)[0], log)
        await started(server, state)
        check("...once", len(log) == 1, log)
        # Moonraker restarts again in the same shutdown
        log2 = []
        server, c = printer(log2)
        c._low_load()
        await started(server, state)
        check("...and not again after the next restart of Moonraker",
              not log2, log2)
        shut_down(HEATER)
        await started(server, state)
        check("...but another shutdown is", len(log2) == 1
              and HEATER in texts(log2)[0], log2)
    tp.reset_world()
    log = []
    server, c = printer(log)
    shut_down(TIMER)
    await started(server, "shutdown")
    check("a printer whose Klipper Pushraker never saw running: nothing "
          "told", not log, log)
    tp.reset_world()
    log = []
    server, c = printer(log, "error")
    c._klipper_keep("ready")
    tp.STATE["webhooks"] = {"state": "error", "state_message": "Config"}
    await started(server, "error")
    await started(server, KlippyState.READY)
    check("Klipper found in another state: nothing told", not log, log)
    tp.reset_world()
    log = []
    server, c = printer(log, "ready")
    c._klipper_keep("ready")
    await started(server, "shutdown")
    check("found shut down, and running again by the time it is looked "
          "at: nothing told", not log, log)


async def test_end_while_stopping():
    print("A print ends while Pushraker is stopping")
    tp.reset_world()
    log = []
    server, c = printer(log, "ready", ("complete",))
    await tp.start_job(server)
    await tp.came(lambda: c._job_active)
    rec = dict(c._print or {})
    check("a print is followed", rec.get("told") == "printing", rec)
    # (close() has said that nothing more is sent, and still waits for the
    # picture light to be put back: up to 2 s)
    c._closed = True
    tp.STATE["print_stats"] = tp.ps("complete")
    await server.handlers["job_state:state_changed"](
        tp.JobEvent.COMPLETE, {}, tp.STATE["print_stats"])
    await tp.came(lambda: not c._tellings, 5)
    await parts.pause(.3)
    kept = pn.whichprint.load(c._print_path) or {}
    check("its end isn't sent, and isn't kept as told: the next start "
          "tells it", not log and kept.get("told") == "printing",
          (log, kept))
    c._klipper_keep("shutdown", TIMER)
    c._low_load()
    check("...nor a shutdown", (c._klipper_told or {}).get("state")
          != "shutdown", c._klipper_told)


async def test_taken_back_late():
    print("An update was taken back; no printer's settings are read yet")
    su = pn.selfupdate
    was = (su.failed, su.back_due, su._back_said, su._installer)
    try:
        tp.reset_world()
        log = []
        server, c = printer(log, "ready", (pn.ERROR_ROW,))
        rows, c.rows = c.rows, {}
        su.failed, su._installer = ("9.9.0", "it didn't start"), None
        su.back_due, su._back_said = False, False
        check("before it is time: nothing", c.update_taken_back() is False
              and su.taken_back()[0])
        su.back_due = True
        check("a printer whose settings aren't read yet can't say it, and "
              "it isn't forgotten", c.update_taken_back() is None
              and su.taken_back()[0] and not log, (su.taken_back(), log))
        c.rows = rows
        c._ready_once = True
        c._taken_back_late()
        await tp.came(lambda: log, 5)
        check("...it is said at that printer's first ready",
              len(log) == 1 and "9.9.0" in texts(log)[0]
              and "it didn't start" in texts(log)[0], log)
        c._taken_back_late()
        await parts.pause(.3)
        check("...once", len(log) == 1 and not su.taken_back()[0], log)
        # Pushraker errors turned off on the printer: not said, done with
        su._back_said, log2 = False, []
        server, c = printer(log2, "ready", ("complete",))
        c._ready_once = True
        c._taken_back_late()
        await parts.pause(.3)
        check("a printer with Pushraker errors off: not said, and done "
              "with", not log2 and not su.taken_back()[0], log2)
    finally:
        su.failed, su.back_due, su._back_said, su._installer = was


async def main():
    only = sys.argv[1:]
    for t in [v for name, v in globals().items() if name.startswith("test_")
              and callable(v) and (not only or name in only)]:
        try:
            await asyncio.wait_for(t(), 120)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(t.__name__, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
