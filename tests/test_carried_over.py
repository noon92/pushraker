#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What belongs to one print, one spool or one moment stays with it: not
told in the next print, and not hours later once a printer that couldn't be
reached answers again. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_carried_over.py [test_name ...]
"""

import asyncio
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn, JobEvent = tp.pn, tp.JobEvent
_passes = _failures = 0
HEATER = "heater_generic dragonbreath"
CHAMBER = ("chamber_waiting", "chamber_reached", "chamber_fault")


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def printer(rows, **values):
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make(values, {r: [("ntfy", ntfy, False)] for r in rows})
    return server, c, log


def titles(log):
    return [e["title"] for e in log if e["ok"]]


async def quiet(log, secs=.5):
    """What was sent once nothing more comes."""
    await asyncio.sleep(secs)
    got = titles(log)
    log.clear()
    return got


async def back(server, layer, secs, **ps):
    """The printer answers again, the print `secs` further."""
    tp.STATE["print_stats"].update(dict(
        total_duration=secs + 100., print_duration=float(secs),
        info={"current_layer": layer, "total_layer": 100}), **ps)
    tp.STATE["virtual_sdcard"] = {"file_position": 1000 + layer * 100,
                                  "progress": layer / 100.}
    await server.handlers["server:klippy_ready"]()


async def ended(server, event, state, filename="Benchy.gcode", **kw):
    was = dict(tp.STATE["print_stats"])
    tp.STATE["print_stats"] = tp.ps(state, filename, **kw)
    await server.handlers["job_state:state_changed"](
        event, was, tp.STATE["print_stats"])


async def layer(c, n, **objs):
    await c._on_status_update(dict(
        objs, print_stats={"info": {"current_layer": n}}), 0)


async def close(c):
    for t in list(c._tasks):
        t.cancel()
    await asyncio.sleep(0)


async def test_same_file_queued():
    print("The same file queued several times")
    tp.reset_world()

    class Queue:
        queue_state = "ready"
        queued_jobs = {str(i): "Part.gcode" for i in (2, 3, 4)}
    q = Queue()
    server, c, log = printer(["started", "complete"])
    server.extra_components = {"job_queue": q}
    await tp.start_job(server, "Part.gcode")
    await tp.came(lambda: c._job_active and log)
    check("during a print: all that wait",
          c._queue_values("Part.gcode", None)["remaining"] == 3)
    q.queue_state = "starting"
    check("...not the one the queue is starting",
          c._queue_values("Part.gcode", None)["remaining"] == 2)
    log.clear()
    q.queue_state = "loading"       # (the next one is to be started)
    await ended(server, JobEvent.COMPLETE, "complete", "Part.gcode")
    await tp.came(lambda: log)
    body = log[0]["body"] if log else ""
    check("Print complete: the same", "3 prints remaining in queue" in body,
          body)
    q.queued_jobs = {"4": "Part.gcode"}
    check("...and the last one is said",
          c._queue_line("Part.gcode", starting=False)
          == "1 print remaining in queue\nNext job: Part")
    await close(c)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 120)
    shutil.rmtree(tp.WORK, ignore_errors=True)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
