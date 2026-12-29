#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A print that began while Pushraker restarted or couldn't reach the
printer: Print started when it is back, with how long ago; never for one
that was told, nor on a printer Pushraker meets for the first time. On
test_restarts.py's stand-ins.

  python3 tests/test_started_late.py     (needs tornado)
"""

import asyncio
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_restarts as tr  # noqa: E402

check, told, SENT = tr.check, tr.told, tr.SENT
LATE = "Started 12m ago, while Pushraker couldn't reach the printer."


def begins(f, i, ago=720, **ps):
    """A print begins that nobody hears of."""
    async def run():
        f.jobs = [dict(tr.job(i, "in_progress"),
                       start_time=time.time() - ago)] + f.jobs
        f.ps = dict(f.ps, **dict({
            "state": "printing", "filename": "benchy.gcode",
            "print_duration": max(0, ago - 60), "total_duration": ago,
            "info": {"current_layer": 3, "total_layer": 50}}, **ps))
    return run


async def nothing():
    pass


async def test_started_late():
    print("a print begins while Pushraker is away")
    with tempfile.TemporaryDirectory() as data:
        w = tr.World(data)
        f = w.fake
        try:
            await w.start()
            check("a printer added, idle: nothing told", await told(), SENT)
            # The first print ever, in a restart
            await w.restart(begins(f, "0001"))
            check("begun while Pushraker restarted: Print started, with "
                  "how long ago", await told("started") and
                  SENT[0][1].endswith(LATE), SENT)
            await w.restart(nothing)
            check("...restarted again: not told again", await told(), SENT)
            await w.drop(nothing)
            check("...the connection lost and back: not told again",
                  await told(), SENT)

            async def ends():
                f.ended("completed")
                await f.update(state="complete")
            await ends()
            check("...its end is told", await told("complete"), SENT)
            await w.drop(begins(f, "0002"))
            check("begun while the printer couldn't be reached: the same",
                  await told("started") and SENT[0][1].endswith(LATE), SENT)

            async def next_one():
                f.ended("completed", ago=900)
                await begins(f, "0003")()
            await w.drop(next_one)
            await told("complete", "started")
            check("one ended and the next began: both",
                  sorted(tr.rids()) == ["complete", "started"], SENT)

            await ends()
            await told("complete")
            await w.restart(begins(f, "0004", ago=20))
            check("under a minute ago: not how long", await told("started")
                  and SENT[0][1].endswith("\nStarted while Pushraker "
                                          "couldn't reach the printer."),
                  SENT)
            # One that is only just begun: its own start tells it, once
            await ends()
            await told("complete")
            await w.drop(begins(f, "0005", ago=1, print_duration=0))
            await parts.pause(5.)
            check("begun as the connection came back: told once",
                  tr.rids() == ["started"], SENT)
        finally:
            del SENT[:]
            await w.close()


async def test_first_meeting():
    print("a printer added in the middle of a print")
    with tempfile.TemporaryDirectory() as data:
        w = tr.World(data)
        await begins(w.fake, "0001")()
        try:
            await w.start()
            check("nothing told", await told(wait=1.5), SENT)
            await w.restart(nothing)
            check("...nor at the next start", await told(wait=1.5), SENT)
        finally:
            del SENT[:]
            await w.close()


async def test_start_overtaken():
    print("a print's own start and Klipper's ready, at once")
    import test_pushraker as tp
    pn = tp.pn
    for order in ("the start first", "ready first"):
        tp.reset_world()
        log = []
        server, c = tp.make({}, {"started": [
            ("ntfy", tp.FakeService(log, "ntfy"), False)]})
        c._job_filename = "job10.gcode"
        c.settings = {"name": "U1"}
        c._status["print_stats"].update(
            state="printing", filename="job11.gcode", total_duration=1.)

        def slow(_file):
            time.sleep(.1)
        c._read_meta = slow

        async def in_thread(fn, *a):
            return await asyncio.get_running_loop().run_in_executor(
                None, fn, *a)
        c.eventloop.run_in_thread = in_thread
        seen = []
        c._send = lambda rid, title, body, **k: later(rid, c, seen)
        ps = dict(c._status["print_stats"])
        runs = [lambda: c._on_job_event(pn.JobEvent.STARTED, {}, ps),
                lambda: c._start_job("job11.gcode", query=False)]
        going = []
        for run in runs if order == "the start first" else runs[::-1]:
            going.append(asyncio.ensure_future(run()))
            await asyncio.sleep(.03)
        await asyncio.gather(*going)
        await asyncio.sleep(.05)
        check(f"{order}: Print started has the new print's values",
              seen == [("started", "job11")], seen)


async def later(rid, c, seen):
    seen.append((rid, c._job_live()["file"]))
    return True


async def main():
    only = sys.argv[1:]
    back = tr.stand_in()
    try:
        for t in [v for k, v in globals().items() if k.startswith("test_")
                  and callable(v) and (not only or k in only)]:
            await t()
    finally:
        back()


if __name__ == "__main__":
    if tr.ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{tr.ts._passes} passed, {tr.ts._failures} failed")
    sys.exit(1 if tr.ts._failures else 0)
