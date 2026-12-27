#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How long the printer really takes to prepare a print: measured, kept,
and used for the ETA before printing begins (pushraker.preptimes).

  python3 tests/test_preptimes.py
"""

import asyncio
import json
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402
from pushraker import preptimes as pt  # noqa: E402

pn = tp.pn
os.environ.pop("PUSHRAKER_PARITY", None)
JobEvent = tp.JobEvent
PATH = os.path.join(tp.WORK, "data", "pushraker", "prep.json")
_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail != "" else ""))


def like(what="u1", bed=25., target=60.):
    return {"what": what, "bed": bed, "target": target}


def times(*secs, path="", **kw):
    p = pt.PrepTimes(path or os.path.join(tp.WORK, "none.json"))
    for s in secs:
        p.add(like(**kw), s)
    return p


def secs(p, usual=300., **kw):
    e = p.expect(like(**kw), usual)
    return e and e.secs


# ---- the sums --------------------------------------------------------------

def test_expect():
    print("What the next one is expected to take")
    check("none yet: the harness's own", secs(times()) is None)
    check("one: as it was", secs(times(400)) == 400)
    check("...the printer waited for hours: the harness's own",
          secs(times(10200)) is None)
    check("...and the next one after it goes by itself, not by their average",
          secs(times(10200, 400)) == 400 and secs(times(400, 10200)) == 400)
    check("...three such: that is what it takes",
          secs(times(10200, 10100, 10300)) == 10200)
    check("...a harness with no time of its own: as it was",
          secs(times(10200), usual=0.) == 10200)
    check("two: their average", secs(times(400, 460)) == 430)
    check("...neither is enough to tell the first layer's time",
          not times(400).expect(like(), 0.).sure
          and not times(400, 401).expect(like(), 0.).sure)
    check("four: the average of the middle two",
          secs(times(400, 410, 420, 3000)) == 415)
    check("three: the middle one", secs(times(400, 410, 420)) == 410)
    check("the last five", secs(times(900, 900, 900, 400, 410, 420, 405,
                                      415)) == 410)
    check("one odd one out changes nothing",
          secs(times(400, 410, 3000, 420, 405)) == 410
          and secs(times(400, 410, 20, 420, 405)) == 405)
    check("other calibrations aren't alike",
          secs(times(400, 410, 420), what="u1|bed") is None)
    check("a warm bed isn't like a cold one",
          secs(times(400, 410, 420), bed=58.) is None)
    check("...nor a bed for ABS like one for PLA",
          secs(times(400, 410, 420), bed=65., target=100.) is None)
    check("about as far off as the harness's: that is kept",
          secs(times(290, 310, 300, 320)) is None)
    check("a few degrees are", secs(times(400, 410, 420), bed=31.) == 410)
    check("a bed already hotter than needed: nothing to heat",
          secs(times(400, 410, 420, bed=60.), bed=95.) == 410)
    check("no bed temperatures known: like one another only",
          secs(times(400, 410, 420, bed=None, target=None),
               bed=None, target=None) == 410
          and secs(times(400, 410, 420, bed=None)) is None)
    check("they differ more from one another than from the harness's: "
          "that is kept", secs(times(100, 300, 700, 180, 420), usual=300.)
          is None)
    check("a printer without one: any measure is better",
          secs(times(100, 300, 700, 180, 420), usual=0.) == 300)
    e = times(100, 300, 700, 180, 420).expect(like(), 0.)
    check("...but not sure enough to tell the first layer's time",
          not e.sure and times(400, 410, 420).expect(like(), 0.).sure)
    p = times()
    check("nothing that can't be a preparation is kept",
          not p.add(like(), 1.) and not p.add(like(), 5 * 3600.)
          and p.took == [])
    for _ in range(200):
        p.add(like(), 400.)
    check("the newest are kept, the file stays small", len(p.took)
          == pt.KEEP and len(p.text()) < 10000, len(p.text()))
    for t in (380., 390., 400.):
        p.add(like("u1|bed"), t + 400., rest=t / 4)
    check("the time from the calibrations' end to the first layer",
          p.expect(like("u1|bed"), 0.).rest == 97.5)


def test_never_worse():
    print("Over many printers, from the fourth print on never further off "
          "than the harness's own (one or two prints are used as they are)")
    rnd = random.Random(16)
    worst = []
    for name, usual, real in (
            ("as the harness says", 300., lambda: rnd.gauss(305, 20)),
            ("always slower", 300., lambda: rnd.gauss(560, 25)),
            ("always faster", 480., lambda: rnd.gauss(200, 15)),
            ("one in six takes very long", 300.,
             lambda: rnd.gauss(305, 20) + (2000 if rnd.random() < 1 / 6
                                           else 0)),
            ("two kinds that can't be told apart", 300.,
             lambda: rnd.choice((200., 400.)) + rnd.gauss(0, 8)),
            ("anything", 300., lambda: rnd.uniform(120, 480))):
        was = now = 0.
        for _ in range(60):
            p = times()
            for _n in range(30):
                t = max(20., real())
                if len(p.took) < pt.ENOUGH:
                    p.add(like(), t)
                    continue
                e = p.expect(like(), usual)
                was += abs(t - usual)
                now += abs(t - (e.secs if e else usual))
                p.add(like(), t)
        n = 60 * (30 - pt.ENOUGH)
        off = (now - was) / n
        print(f"        {name}: {was / n:.0f} s off, now "
              f"{now / n:.0f} s")
        worst.append((off, name))
    check("nowhere worse by more than a few seconds a print",
          max(worst)[0] < 4., sorted(worst)[-2:])


def test_file():
    print("The file")
    path = os.path.join(tp.WORK, "prep-file.json")
    p = times(400, 410, 420)
    p.path = path
    p.save(p.text())
    check("read again", secs(pt.PrepTimes(path)) == 410)
    for text in ("", "[]", "{", '{"took": 3}', '{"took": [3]}',
                 '{"took": [{"what": "u1"}]}', '{"took": null}'):
        with open(path, "w") as f:
            f.write(text)
        q = pt.PrepTimes(path)
        check(f"damaged ({text or 'empty'}): starts over",
              q.took == [] and secs(q) is None)
    with open(path, "w") as f:
        f.write('{"took": [{"what": "u1", "secs": 400, "bed": "hot", '
                '"new": 1}, {"what": "u1", "secs": -4}]}')
    check("a value that is none: taken as not known",
          [t["bed"] for t in pt.PrepTimes(path).took] == [None])


# ---- the prints ------------------------------------------------------------

class World:
    def __init__(self, printer=None, values=None, keep=False,
                 rows=("started", "preprint_done")):
        if not keep:
            tp.reset_world()
            if os.path.exists(PATH):
                os.remove(PATH)
        tp.META.update(first_layer_bed_temp=60, estimated_time=3600)
        self.log = []
        ntfy = tp.FakeService(self.log, "ntfy")
        self.server, self.c = tp.make(
            dict({"timezone": "UTC"}, **(values or {})),
            {r: [("ntfy", ntfy, False)] for r in rows})
        self.printer = printer or tp._ext("snapmaker_u1").SnapmakerU1([])

    async def ready(self):
        await self.server.handlers["server:klippy_ready"]()
        self.c.printer = self.printer
        self.c._status["print_task_config"] = dict(
            tp.STATE.get("print_task_config") or {})
        for obj in self.printer.status_fields:
            self.c._status.setdefault(obj, {})

    async def begin(self, bed=25., name="Prep.gcode", connect=True):
        tp.STATE["print_stats"] = tp.ps(
            "printing", name, print_duration=0., total_duration=0.,
            info={"current_layer": 0})
        tp.STATE["virtual_sdcard"] = {"file_position": 0, "progress": 0}
        tp.STATE["heater_bed"] = {"temperature": bed}
        if connect:
            tp.STATE["print_stats"]["state"] = "standby"
            await self.ready()
            tp.STATE["print_stats"]["state"] = "printing"
        self.log.clear()
        self.c._status["print_stats"].update(tp.STATE["print_stats"])
        await self.server.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, dict(tp.STATE["print_stats"]))
        await tp.came(lambda: self.log or "started" not in self.c.rows, 3.)
        await asyncio.sleep(.02)

    async def at(self, total, layer=0, printed=0., state="printing",
                 clock=True, **more):
        """The print job so many seconds in."""
        job = self.c._prep_job
        if clock and job is not None:
            job["at"] = time.monotonic() - total
        tp.STATE["print_stats"].update(
            total_duration=total, print_duration=printed, state=state,
            info={"current_layer": layer})
        await self.c._on_status_update(dict(
            {"print_stats": {k: tp.STATE["print_stats"][k] for k in (
                "total_duration", "print_duration", "state", "info")}},
            **more), 0.)
        await asyncio.sleep(0)

    async def end(self, how=JobEvent.COMPLETE):
        tp.STATE["print_stats"]["state"] = "complete"
        await self.server.handlers["job_state:state_changed"](
            how, {}, dict(tp.STATE["print_stats"]))
        await asyncio.sleep(.05)

    async def whole(self, took, **kw):
        await self.begin(**kw)
        await self.at(took - 5)
        await self.at(took, layer=1, printed=20.)
        await self.end()

    def prep(self):
        v = self.c._job_live()["time"]["prep"]
        return None if v is None else float(v)

    def kept(self):
        return [t["secs"] for t in self.c._prep_times.took]


async def test_used():
    print("Measured, and used from the second print on")
    w = World()
    for took, told in ((440., 300.), (450., 420.), (460., 420.)):
        await w.begin()
        check("the first print: the harness's 5 minutes; then what was "
              "measured", w.prep() == told, w.prep())
        await w.at(took - 4)
        await w.at(took, layer=1, printed=20.)
        await w.end()
    check("each one kept", w.kept() == [440., 450., 460.], w.kept())
    await w.begin()
    body = w.log[0]["body"] if w.log else ""
    m = re.search(r"ETA ~(?:\+\dd )?(\d+):(\d+)", body)
    now = time.gmtime()
    ahead = m and (int(m.group(1)) * 60 + int(m.group(2))
                   - now.tm_hour * 60 - now.tm_min) % 1440
    check("Print started: the ETA with 8 minutes (7 min 30 s)",
          ahead in (67, 68, 69), (ahead, body))
    check("...and the first layer's", "ETA to start of first layer ~8" in
          body, body)
    await w.at(180.)
    check("less what has passed", w.prep() == 300., w.prep())
    await w.at(448., layer=1)
    check("none once the first layer began", w.prep() is None, w.prep())
    await w.end()
    v = w.c._job_live()["time"]
    check("templates, also once it is over: how long it took, and what is "
          "usual", (float(v["prep_took"]), float(v["prep_usual"]))
          == (448., 450.), (v["prep_took"], v["prep_usual"]))
    await w.begin(bed=57.)
    v = w.c._job_live()["time"]
    check("the next print: neither yet", v["prep_took"] is None
          and v["prep_usual"] is None, v)
    check("a bed still warm from the last print: not like those",
          w.prep() == 300., w.prep())
    await w.at(200.)
    await w.at(210., layer=1, printed=5.)
    await w.end()
    check("...and kept on its own", w.c._prep_times.took[-1]["bed"] == 57.)
    check("no file name in the file", "Prep" not in open(PATH).read()
          and json.load(open(PATH))["took"])
    first = w.c._job_live()["time"]["prep_took"]
    await w.c.close()
    # Pushraker started again: nothing forgotten
    again = World(keep=True)
    check("a restart: this print's is still known", float(first) == 210.
          and float(again.c._job_live()["time"]["prep_took"]) == 210.,
          again.c._prep_times.last)
    await again.begin()
    check("after a restart of Pushraker, still known",
          again.prep() == 420., again.prep())   # (of 440 to 460 s)
    await again.c.close()


async def test_not_measured():
    print("What says nothing about the next print isn't kept")
    w = World(rows=())

    async def one(name, steps, end=JobEvent.COMPLETE, **kw):
        had = len(w.kept())
        await w.begin()
        for s in steps:
            await s()
        await w.end(end)
        check(name, len(w.kept()) == had, w.kept()[had:])
    first = lambda t, **kw: lambda: w.at(t, layer=1, printed=9., **kw)

    async def paused():
        await w.server.handlers["job_state:state_changed"](
            JobEvent.PAUSED, {}, dict(tp.STATE["print_stats"],
                                      state="paused"))
    await one("a pause while preparing", (
        lambda: w.at(100.), lambda: w.at(110., state="paused"), paused,
        lambda: w.at(900.), first(905.)))
    took = w.c._job_live()["time"]["prep_took"]
    check("...though it is told how long it took", took is not None
          and float(took) == 905., took)
    await one("cancelled before the first layer", (lambda: w.at(200.),),
              JobEvent.CANCELLED)
    await one("the printer away for a while", (
        lambda: w.at(100.), w.ready, lambda: w.at(290.), first(300.)))
    await one("a wait for someone to clean a nozzle", (
        lambda: w.at(100., machine_state_manager={"action_code": 193}),
        lambda: w.at(290., machine_state_manager={"action_code": 0}),
        first(300.)))
    w.c._status.setdefault("machine_state_manager", {})
    await one("a clock set meanwhile", (
        lambda: w.at(100.), first(5000., clock=False)))

    async def chamber():
        w.c._ch["wait_start"] = 5.
    await one("a wait for a warm chamber", (chamber, first(1500.)))
    await w.begin()
    await w.at(290.)
    await w.at(300., layer=1, printed=9.)
    await w.at(4000., layer=2, printed=3700.)
    await w.end()
    check("an ordinary one is, once", w.kept() == [300.], w.kept())
    # One found running: from its start on isn't known
    tp.STATE["print_stats"] = tp.ps("printing", "Prep.gcode",
                                    print_duration=0., total_duration=120.,
                                    info={"current_layer": 0})
    await w.ready()
    await w.at(200.)
    check("found running: as before", w.prep() == 100., w.prep())
    await w.at(300., layer=1, printed=5.)
    check("...and not kept", w.kept() == [300.], w.kept())
    await w.c.close()


BED, FLOW = "auto_bed_leveling", "flow_calibrate"


async def test_calibrations():
    print("The U1's calibrations, and the time after them")
    w = World(rows=("started", "preprint_done"))
    codes = w.printer.preprint_codes
    code = {v: k for k, v in codes.items()}
    tp.STATE["print_task_config"] = {
        BED: True, FLOW: True, "flow_calib_extruders": [True] * 4,
        "extruders_used": [True, False, False, False]}

    async def calibrate(end=800.):
        for t, step in ((60., (BED, None)), (500., (FLOW, 0))):
            await w.at(t, machine_state_manager={"action_code": code[step]})
            await w.at(t + 5, machine_state_manager={"action_code": 0}) \
                if step[0] == BED else None
        await w.at(end, printed=250.,
                   machine_state_manager={"action_code": 0})
    first = None
    for took in (900., 910., 920.):
        await w.begin()
        first = first or w.prep()
        await calibrate(took - 100.)
        if took == 900.:
            check("before enough are measured, as it always was: nothing "
                  "added once filament has moved", w.prep() is None,
                  w.prep())
        await w.at(took, layer=1, printed=350.)
        await w.end()
    check("the harness's own at first (5 + 1.1 x (6.5 + 3.9))",
          first == 960., first)
    check("what was chosen is kept with it", {
        t["what"] for t in w.c._prep_times.took} == {
            f"snapmaker_u1|{BED}|{FLOW}:1"}
          and [t["rest"] for t in w.c._prep_times.took] == [100.] * 3,
          w.c._prep_times.took)
    await w.begin()
    check("measured: 15 minutes", w.prep() == 900., w.prep())
    await w.at(700., printed=200.)
    live = w.c._job_live()["time"]
    want = time.time() + 3600 + 200
    check("during a flow calibration, filament moving: the ETA still has "
          "what is to come, the calibration not taken off",
          w.prep() == 200. and abs(float(w.c._left_seconds("blend"))
                                   - 3600) < 1
          and abs(live["eta"].at.timestamp() - want) < 90,
          (w.prep(), live["eta"]))
    w.log.clear()
    await calibrate(850.)
    await tp.came(lambda: w.log, 3.)
    check("calibrations over later than usual: the rest counts from "
          "there", w.prep() == 100., w.prep())
    await w.at(3000., printed=2500.)
    check("a first layer that never seems to come: back to the usual sums",
          w.prep() is None
          and w.c._left_seconds("slicer_first_layer") == 1100.,
          (w.prep(), w.c._left_seconds("slicer_first_layer")))
    await w.end()
    tp.STATE["print_task_config"] = {}
    await w.begin()
    check("none chosen: the harness's own again", w.prep() == 300.,
          w.prep())
    await w.c.close()


async def test_any_printer():
    print("A printer whose harness knows no time")
    w = World(tp.pn.printers.Printer([]))
    for took in (300., 310., 320.):
        await w.begin()
        if took == 300.:
            check("at first: no allowance, as before", w.prep() is None
                  and "~" not in (w.log[0]["body"] if w.log else "~"), w.log)
            check("...nor in the list of values", not re.search(
                r"job\.time\.prep\b", json.dumps(w.c._job_tree())))
        await w.at(took - 5)
        await w.at(took, layer=1, printed=20.)
        await w.end()
    await w.begin()
    check("then it has one", w.prep() == 300. and "ETA ~" in
          w.log[0]["body"], (w.prep(), w.log))
    check("...and the list of values has them from then on", all(
        f"job.time.{k}" in json.dumps(w.c._job_tree())
        for k in ("prep", "first_layer")))
    # Its maker's own time left may have the preparation in it already
    w.printer.time_methods = {"own": ("Own", "Own")}
    w.printer.time_default = "own"
    check("not on top of the printer's own time left",
          w.prep() is None, w.prep())
    w.printer.time_methods, w.printer.time_default = {}, "blend"
    await w.end()
    await w.c.close()
    # The first layer isn't told by the printer nor by the file
    w = World(tp.pn.printers.Printer([]), keep=True)
    await w.begin()
    tp.STATE["print_stats"]["info"] = {}
    w.c._status["print_stats"]["info"] = {}
    await w.c._on_status_update({"print_stats": {
        "total_duration": 100., "print_duration": 10.}}, 0.)
    check("no layers told: nothing added once filament moves, as before",
          w.prep() is None and w.c._left_seconds("blend") == 3590.,
          (w.prep(), w.c._left_seconds("blend")))
    await w.end()
    check("...and nothing kept", len(w.kept()) == 3, w.kept())
    await w.c.close()


async def test_trouble():
    print("Something wrong with the measuring")
    w = World()

    def broken(*_a):
        raise RuntimeError("no")
    for where in ("expect", "add"):
        was = getattr(w.c._prep_times, where)
        setattr(w.c._prep_times, where, broken)
        await w.begin()
        check(f"{where}: Print started is sent all the same, with the "
              "harness's time", len(w.log) == 1 and w.prep() == 300., w.log)
        await w.at(300.)
        await w.at(310., layer=1, printed=5.)
        check("...and the print goes on being followed",
              w.c._layer1_pd == 5., w.c._layer1_pd)
        await w.end()
        setattr(w.c._prep_times, where, was)
    await w.c.close()


async def test_hi():
    print("Creality Hi: by what its start macro is going to do")
    hi = tp._ext("creality").Creality(["bed_mesh"])
    hi.key = "creality"
    # (its start macro isn't read here: what reading it says)
    hi.preprint_ahead = lambda status: [] if tp.STATE[
        "gcode_macro START_PRINT"]["prepare"] else ["Bed mesh"]
    w = World(hi)
    tp.STATE["gcode_macro START_PRINT"] = {"prepare": 0}
    await w.whole(600.)
    tp.STATE["gcode_macro START_PRINT"] = {"prepare": 1}
    await w.whole(300.)
    hi.preprint_before = lambda: [("Bed mesh", 200.)]
    await w.begin()
    check("prepared by Creality's program: its own minute", w.prep() == 60.,
          w.prep())
    await w.at(80.)
    await w.at(90., layer=1, printed=4.)
    await w.end()
    got = [t["what"] for t in w.c._prep_times.took]
    check("three kinds of start", got == [
        "creality|Bed mesh", "creality", "creality|prepared|Bed mesh"], got)
    await w.c.close()


async def test_without_klipper():
    print("Bambu Lab: its time left has the preparation in it already")
    a1 = tp._ext("bambu_a1").PRINTER(["bambu", "bambu_model a1_mini"])
    a1.key = "bambu_a1"
    w = World(a1)
    for took in (480., 485., 490.):
        await w.whole(took)
    await w.begin()
    # (10 min left, of them 6 to prepare)
    await w.at(60., printed=50., bambu={"mc_remaining_time": 10})
    check("measured, and nothing added to the printer's own time left",
          len(w.kept()) == 3 and w.prep() is None
          and w.c._left_seconds("bambu") == 600., w.prep())
    check("...nor offered in the list of values", "job.time.first_layer"
          not in json.dumps(w.c._job_tree()))
    await w.at(480., layer=1, printed=470.)
    v = w.c._job_live()["time"]
    check("...but how long it took is told", float(v["prep_took"]) == 480.
          and float(v["prep_usual"]) == 485., v)
    await w.end()
    await w.c.close()


async def main():
    test_expect()
    test_never_worse()
    test_file()
    await test_used()
    await test_not_measured()
    await test_calibrations()
    await test_any_printer()
    await test_trouble()
    await test_hi()
    await test_without_klipper()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
