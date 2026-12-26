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


def one_filament(grams, spool, left):
    tp.META["filament_weight"] = [grams]
    tp.STATE["print_task_config"] = {
        "extruder_map_table": [0], "filament_spool_id": [spool],
        "extruders_used": [True], "auto_replenish_filament": False,
        "replenish_ignore_color": False, "filament_exist": [True],
        "filament_vendor": ["X"], "filament_type": ["PLA"],
        "filament_sub_type": [""], "filament_color_rgba": ["FF0000FF"]}
    weigh(spool, left)


def weigh(spool, left):
    tp.SPOOLS[spool] = {
        "id": spool, "remaining_weight": left, "initial_weight": 1000,
        "filament": {"name": "PLA", "vendor": {"name": "X"},
                     "color_hex": "FF0000", "weight": 1000}}


SPOOLMAN = dict(spoolman_url="http://spoolman:7912",
                filament_low_percent="0", filament_low_grams="0")


async def test_spool_replaced():
    print("Another spool on the toolhead during the print")
    tp.reset_world()
    server, c, log = printer(["filament_short"], **SPOOLMAN)
    one_filament(600., 10, 1000.)
    await tp.start_job(server)
    await quiet(log, .3)
    c._filament_job += 1        # (its own looks: made by hand here)
    track = {0: dict(sid=10, reported=0)}

    async def look(at, spool, left):
        for w in (tp.STATE, c._status):
            w["virtual_sdcard"]["file_position"] = at
            w["print_task_config"]["filament_spool_id"] = [spool]
        weigh(spool, left)
        await c._poll_spools("Benchy.gcode", track)
        return c._need_now(0)
    await look(4000, 10, 820.)
    weigh(10, 800.)         # (its last grams, after the last look)
    need = await look(4333, 11, 700.)
    check("the first spool counted to its end", need == 400., need)
    need = await look(9333, 11, 400.)
    check("what the new one gives counts too", need == 100., need)
    got = await quiet(log)
    check("no false alarm", not got, got)
    await look(9333, 12, 50.)
    got = await quiet(log)
    check("a third one that is too short is told",
          got == ["🧵 U1 not enough filament"], got)
    await close(c)


async def test_first_look_fails():
    print("The first look at the spools fails")
    tp.reset_world()
    server, c, log = printer(["filament_short"], **SPOOLMAN)
    one_filament(600., 10, 100.)
    real, n = c._issue, []

    async def once(*a, **k):
        n.append(1)
        if len(n) <= 2:     # (found printing, then started)
            raise ValueError("odd answer")
        return await real(*a, **k)
    c._issue = once
    was, pn.FILAMENT_POLL = pn.FILAMENT_POLL, .3
    try:
        await tp.start_job(server)
        await tp.came(lambda: log, 5.)
        check("the next look tells it",
              await quiet(log) == ["🧵 U1 not enough filament"], n)
    finally:
        pn.FILAMENT_POLL = was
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
