#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Power cuts and the same file printed again, standalone, with the real
Creality harness and a printer that sends only what was subscribed to, as
Moonraker does (as recorded on a Creality Hi on 26 December 2026).

    python3 tests/test_power_cuts.py [test_name]
"""
import asyncio
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import parts  # noqa: E402
import test_real_prints as rp  # noqa: E402
import test_restarts as tr  # noqa: E402
import test_standalone as ts  # noqa: E402
from harnesses.creality import Creality  # noqa: E402

pn, check, SENT = rp.pn, ts.check, tr.SENT


class Hi(Creality):
    plr_wait = 4.


class Printer(rp.Moonraker):
    async def say(self, **ps):
        self.ps = dict(self.ps, **ps)
        await self.push("notify_status_update", [
            {"print_stats": rp.only(ps, self.fields)}, 0.])

    async def go(self, job, at=0., **more):
        self.jobs.insert(0, dict(tr.job(job, "in_progress"),
                                 start_time=time.time()))
        await self.say(state="printing", filename="benchy.gcode",
                       print_duration=at, total_duration=at,
                       info={"current_layer": 0, "total_layer": 50},
                       message="", **more)

    async def end(self, how):
        self.jobs[0] = dict(self.jobs[0], end_time=time.time(), status={
            "complete": "completed"}.get(how, how))
        await self.say(state=how, print_duration=100., total_duration=100.)

    async def cut(self, asks=1):
        """The power goes and is back; asks: the screen offers to go on."""
        self.klippy, self.ept, self.uptime = "ready", 1., 20.
        self.ps = dict(self.ps, state="standby", filename="", message="",
                       print_duration=0., total_duration=0.,
                       power_loss=asks)
        await self.drop()
        # (Pushraker is back too)
        await parts.pause(2.)


def told():
    return [("resumed" if "resumed after power loss" in t.lower() else r)
            for r, t in SENT if r not in ("klipper_restart", "bed_cooled")]


async def news(*want, wait=6.):
    await tr.wait_for(lambda: len(told()) >= len(want), wait)
    await parts.pause(.8)
    got = told()
    del SENT[:]
    return got == list(want), got


async def test_goes_on(w, f):
    print("a Hi goes on with the print after a power cut")
    await f.go("000001")
    await f.say(print_duration=74., total_duration=74.)
    assert (await news("started"))[0]
    await f.cut()
    check("Power loss", *await news("power_loss"))
    await f.go("000002", at=74.18, power_loss=1)
    check("it says resumed after power loss, not started",
          *await news("resumed"))
    await f.say(power_loss=0)
    await f.end("cancelled")
    check("...and its end, once", *await news("cancelled"))
    await w.restart()
    check("...not again after a restart", *await news(wait=1.))
    await f.go("000003")
    check("the same file anew: started", *await news("started"))


async def test_anew(w, f):
    print("the lost print's file is started anew at once")
    await f.go("000001")
    await f.say(print_duration=74., total_duration=74.)
    assert (await news("started"))[0]
    await f.cut(asks=0)
    await f.go("000002")
    check("the lost one is an Error, and the new one started",
          *await news("error", "started"))


async def test_again_unseen(w, f):
    print("complete, and the same file again, while Pushraker restarts")
    await f.go("000001")
    assert (await news("started"))[0]

    async def meanwhile():
        f.jobs[0] = dict(f.jobs[0], status="completed",
                         end_time=time.time() - 200)
        f.jobs.insert(0, dict(tr.job("000002", "in_progress"),
                              start_time=time.time() - 100))
        f.ps = dict(f.ps, print_duration=90., total_duration=100.)
    await w.restart(meanwhile)
    ok, got = await news("complete", "started")
    check("both are told", ok or sorted(got) == ["complete", "started"], got)


async def test_history_fails(w, f):
    print("the job history doesn't answer as one print follows another")
    await f.go("000001")
    assert (await news("started"))[0]
    client = next(iter(w.host.printers.values())).shim.client
    real = client.call

    async def busy(method, *a, **kw):
        if method == "server.history.list":
            raise TimeoutError()
        return await real(method, *a, **kw)
    client.call = busy
    await f.end("complete")
    await f.go("000002")
    assert (await news("complete", "started"))[0]
    client.call = real
    await w.restart()
    check("nothing is told a second time", *await news(wait=1.5))


async def main():
    back, detect, more = tr.stand_in(), pn.printers.detect, list(tr.MORE)
    was = pn.STOPPED_LOOKS, pn.PRINT_LOOK
    pn.STOPPED_LOOKS, pn.PRINT_LOOK = (.1, .2, 1.5), 0.
    pn.printers.detect = lambda objs, *_a, **_k: Hi(objs)
    tr.MORE[:] = ["power_loss", "resumed"]
    try:
        for name, t in list(globals().items()):
            if not name.startswith("test_") or not parts.wanted(name):
                continue
            with tempfile.TemporaryDirectory() as data:
                w = tr.World(data)
                w.fake = Printer()
                w.fake.ps["power_loss"], w.fake.uptime = 0, 5000.
                try:
                    await w.start()
                    del SENT[:]
                    await asyncio.wait_for(t(w, w.fake), 120)
                except BaseException as e:
                    check(name, False, repr(e))
                finally:
                    await w.close()
    finally:
        tr.MORE[:] = more
        pn.STOPPED_LOOKS, pn.PRINT_LOOK = was
        pn.printers.detect = detect
        back()


if __name__ == "__main__":
    if ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
