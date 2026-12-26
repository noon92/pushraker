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
import parts  # noqa: E402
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


async def test_slow_spoolman_after_end():
    print("Spoolman answers only after the print was cancelled")
    tp.reset_world()
    server, c, log = printer(["filament_short"], **SPOOLMAN)
    one_filament(600., 10, 100.)
    gate = asyncio.Event()
    was = tp.Http.get

    async def slow(self, url, enable_cache=False):
        await gate.wait()
        return await was(self, url, enable_cache)
    tp.Http.get = slow
    try:
        await tp.start_job(server)
        await parts.pause(.2)
        await ended(server, JobEvent.CANCELLED, "cancelled")
        gate.set()
        got = await quiet(log, .5)
    finally:
        tp.Http.get = was
    check("no \"not enough filament\" for a print that is over",
          not [t for t in got if "filament" in t], got)
    await close(c)
    # (answered in time: said as ever)
    tp.reset_world()
    server, c, log = printer(["filament_short"], **SPOOLMAN)
    one_filament(600., 10, 100.)
    await tp.start_job(server)
    got = await quiet(log, .5)
    check("...and for one that goes on it is said",
          [t for t in got if "not enough filament" in t], got)
    await close(c)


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


async def chamber(rows=CHAMBER):
    tp.reset_world()
    tp.STATE.update({HEATER: {"temperature": 25, "target": 0},
                     "dragonbreath": {"connected": True, "fault": False}})
    server, c, log = printer(rows)
    pn.CHAMBER_WAIT_MIN = .15
    await tp.start_job(server)
    c._status["print_stats"].update(total_duration=30., print_duration=0.)
    await layer(c, 0, **{HEATER: {"temperature": 30, "target": 45}})
    return server, c, log


async def test_chamber_wait_over():
    print("A chamber wait that ended while the printer couldn't be reached")
    server, c, log = await chamber()
    check("the wait is told",
          await quiet(log) == ["🌡️ U1 waiting for chamber temperature"])
    tp.STATE[HEATER] = {"temperature": 38, "target": 45}
    await back(server, 60, 7000)
    await layer(c, 61)
    got = await quiet(log)
    check("nothing about it at layer 60", not got, got)
    await layer(c, 62, dragonbreath={"fault": True, "fault_reason": "hot"},
                **{HEATER: {"temperature": 38, "target": 45}})
    got = await quiet(log)
    check("a fault after it is", got == ["⚠️ U1 chamber heater fault"], got)
    await close(c)
    server, c, log = await chamber()
    await quiet(log)
    tp.STATE[HEATER] = {"temperature": 36, "target": 45}
    tp.STATE["print_stats"].update(total_duration=200., print_duration=0.)
    await server.handlers["server:klippy_ready"]()
    await layer(c, 0, **{HEATER: {"temperature": 46}})
    got = await quiet(log)
    check("still waiting when it is back: its end is told",
          got == ["🌡️ U1 chamber temperature reached"], got)
    await close(c)


async def calibrating(rows, filename):
    tp.reset_world()
    server, c, log = printer(rows)
    tp.STATE["print_task_config"] = dict(
        auto_bed_leveling=True, flow_calibrate=False, shaper_calibrate=False,
        flow_calib_extruders=[True] * 4,
        extruders_used=[True, False, False, False])
    await tp.start_job(server, filename)
    c._status["print_stats"].update(total_duration=30., print_duration=0.)
    await quiet(log, .3)
    return server, c, log


async def test_calibrations_over():
    print("Pre-print calibrations, and a time the printer couldn't be "
          "reached")
    rows = ("started", "preprint_done", "cancelled")
    server, c, log = await calibrating(rows, "A.gcode")
    await back(server, 40, 3300)
    await layer(c, 41)
    got = await quiet(log)
    check("not told at layer 40", not got, got)
    await close(c)
    server, c, log = await calibrating(rows, "A.gcode")
    await ended(server, JobEvent.CANCELLED, "cancelled", "A.gcode")
    await quiet(log)
    tp.STATE["print_task_config"].update(auto_bed_leveling=False)
    tp.STATE["print_stats"] = tp.ps("printing", "B.gcode")
    await back(server, 5, 900)
    await tp.came(lambda: log)
    await layer(c, 6)
    await parts.pause(.4)
    check("another print found running: not the last one's",
          titles(log) == ["▶️ U1 print started"]
          and "calibrations" not in log[0]["body"],
          [(e["title"], e["body"]) for e in log])
    await close(c)


async def test_filament_unseen():
    print("Filament used while the printer couldn't be reached")
    import test_filament_used as fu
    server, c, log = fu.rc.mk(["complete"])
    tp.META.update(filament_weight=[30., 12.], filament_total=14000.)
    tp.STATE["toolhead"] = {"extruder": "extruder"}
    tp.STATE["print_stats"] = tp.ps("printing", filament_used=0.,
                                    total_duration=10.)
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["server:klippy_ready"]()
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, tp.STATE["print_stats"])
    await tp.came(lambda: c._job_active)
    c._job_slicer = {"filament used [mm]": "10000,4000",
                     "filament used [g]": "30,12",
                     "filament_settings_id": "Acme PLA @U1;Acme PETG @U1"}
    c._job_ptc = {"extruder_map_table": [0, 1, 2, 3]}
    tp.STATE["toolhead"] = {"extruder": "extruder1"}
    await back(server, 90, 7000, filament_used=13000.)
    await fu.rc.status(c, print_stats={"filament_used": 14000.})
    await fu.rc.job(server, JobEvent.COMPLETE, "complete",
                    filament_used=14000.)
    await tp.came(lambda: any("complete" in x for x in titles(log)))
    body = log[-1]["body"]
    check("the slicer's shares, not all by one toolhead",
          "Toolhead 1 (Acme PLA): 30 g\nToolhead 2 (Acme PETG): 12 g"
          in body, body)
    await close(c)


async def test_paused_again():
    print("Resumed and paused again while the printer couldn't be reached")
    for further, want in ((0, []), (900, ["⏸️ U1 print paused"])):
        tp.reset_world()
        server, c, log = printer(["paused", "resumed"])
        await tp.start_job(server)
        c._status["print_stats"].update(total_duration=700.)
        await ended(server, JobEvent.PAUSED, "paused", total_duration=700.)
        await c._on_status_update({"print_stats": {"state": "paused"}}, 0)
        await tp.came(lambda: log)
        await quiet(log)
        tp.STATE["print_stats"].update(print_duration=600. + further,
                                       total_duration=5000.)
        await server.handlers["server:klippy_ready"]()
        if want:
            await tp.came(lambda: log)
        got = await quiet(log, 1.)
        check("told" if want else "the same pause: not told again",
              got == want, got)
        await close(c)


async def test_calibrations_dropped():
    print("A print cancelled before its first layer")
    server, c, log = await calibrating(("cancelled",), "A.gcode")
    c._pp_sent, c._ppw = False, object()
    await ended(server, JobEvent.CANCELLED, "cancelled", "A.gcode")
    check("its calibrations are watched no more",
          c._pp_sent and c._ppw is None)
    await close(c)


async def test_heater_fault_once():
    print("A heater fault that outlasts the print")
    server, c, log = await chamber()
    await layer(c, 1, **{HEATER: {"temperature": 45}})
    await quiet(log)
    await layer(c, 5, dragonbreath={"fault": True, "fault_reason": "hot"})
    check("told during the print",
          await quiet(log) == ["⚠️ U1 chamber heater fault"])
    await ended(server, JobEvent.COMPLETE, "complete")
    await c._on_status_update({HEATER: {"temperature": 44.}}, 0)
    got = await quiet(log)
    check("not again after it", not got, got)
    await c._on_status_update({"dragonbreath": {"fault": False}}, 0)
    await c._on_status_update({"dragonbreath": {"fault": True}}, 0)
    got = await quiet(log)
    check("one that comes back is", got == ["⚠️ U1 chamber heater fault"],
          got)
    await close(c)


async def test_chamber_wait_told_once():
    print("Pushraker restarts during the chamber wait")
    server, c, log = await chamber()
    await quiet(log)
    await close(c)
    kept = pn.whichprint.load(c._print_path)
    check("kept with the print", kept and kept["chamber"], kept)
    server, c, log = printer(CHAMBER)
    await server.handlers["server:klippy_ready"]()
    await layer(c, 0, **{HEATER: {"temperature": 33, "target": 45}})
    got = await quiet(log)
    check("the wait isn't told again", not got, got)
    await layer(c, 0, **{HEATER: {"temperature": 46}})
    got = await quiet(log)
    check("its end is", got == ["🌡️ U1 chamber temperature reached"], got)
    await close(c)


async def test_mark_passed_late():
    print("Two progress marks passed at once, the higher one off")
    tp.reset_world()
    server, c, log = printer(["progress_25"])
    await tp.start_job(server)
    await tp.came(lambda: c._job_active)
    await c._on_status_update({"virtual_sdcard": {
        "file_position": 6500, "progress": .55}}, 0)
    await tp.came(lambda: log)
    got = await quiet(log)
    check("told with how far the print is", len(got) == 1
          and "55%" in got[0], got)
    await close(c)


async def test_webhook_names():
    print("A webhook's values with names of Pushraker's own")
    tp.reset_world()
    server, c, log = printer(["custom_door"])
    c.settings = {"hooks": [{"name": "Door", "key": "k" * 40}],
                  "custom": [{"name": "door"}]}
    got = []

    async def custom(_c, _why, values=None):
        got.append(values)
    c._send_custom = custom

    class Request:
        def get_args(self):
            return {"key": "k" * 40, "notification": "door",
                    "values": {"_held": "x", "_nobody": 1, "open": "yes"}}
    r = await c._ep_hook(Request())
    await tp.came(lambda: got)
    check("left out", r["queued"] and got == [
        {"open": "yes", "source": "Door", "webhook": True}], got)
    await close(c)


def test_bypass_gate():
    print("Happy Hare: no tool, or the bypass")
    hh = tp._ext("happy_hare")
    st = {"mmu": {"ttg_map": [3, 2, 1, 0]}}
    check("has no gate", [hh.tool_gate(st, t) for t in (-2, -1, 0, 3)]
          == [None, None, 3, 0])


async def test_end_fails_after_hook():
    print("PRINT_END fails after the print hook said complete")
    rows = ("complete", "error", "cancelled")
    for hook, want in (("complete", ["✅ U1 print complete", "⚠️ U1 error"]),
                       ("cancelled", ["🚫 U1 print cancelled"])):
        tp.reset_world()
        server, c, log = printer(rows)
        await tp.start_job(server)
        await tp.came(lambda: c._job_active)
        await server.remote["pushraker"](event=hook)
        await tp.came(lambda: log)
        await ended(server, JobEvent.ERROR, "error",
                    message="Move out of range")
        await tp.came(lambda: len(log) >= len(want), 5.)
        body = log[-1]["body"] if log else ""
        got = await quiet(log, 1.)
        check(f"after {hook}: {len(want)} notification(s)", got == want
              and (hook == "cancelled" or "Move out of range" in body),
              (got, body))
        await close(c)
    server, c, log = printer(rows)
    tp.reset_world()
    await tp.start_job(server)
    await tp.came(lambda: c._job_active)
    await server.remote["pushraker"](event="complete")
    await tp.came(lambda: log)
    await quiet(log)
    tp.STATE["print_stats"] = tp.ps("error", message="Move out of range")
    await server.handlers["server:klippy_ready"]()
    await tp.came(lambda: log, 5.)
    got = await quiet(log)
    check("failed while the printer couldn't be reached: told, once",
          got == ["⚠️ U1 error"], got)
    await close(c)


async def test_restart_during_print_end():
    print("Pushraker restarts while PRINT_END runs, after the print hook")
    was, pn.HOOK_RECHECK = pn.HOOK_RECHECK, (.2, .2, .2)
    try:
        for reads_on in (False, True):
            tp.reset_world()
            server, c, log = printer(["complete"])
            await tp.start_job(server)
            await tp.came(lambda: c._job_active)
            await server.remote["pushraker"](event="complete")
            await tp.came(lambda: c._print["told"] == "complete")
            await quiet(log)
            await close(c)
            server, c, log = printer(["complete"])
            await server.handlers["server:klippy_ready"]()
            await tp.came(lambda: c._job_active)
            for i in range(12 if reads_on else 0):
                await c._on_status_update({"virtual_sdcard": {
                    "file_position": 2000 + i * 5000}}, 0)
                await parts.pause(.1)
            await ended(server, JobEvent.COMPLETE, "complete")
            got = await quiet(log, 1.)
            check("the hook was a line in the middle of the file: its real "
                  "end is told" if reads_on else "Print complete isn't told "
                  "a second time", got == (
                      ["✅ U1 print complete"] if reads_on else []), got)
            await close(c)
    finally:
        pn.HOOK_RECHECK = was


async def test_queue_starts_next():
    print("The queue starts its next print while the camera takes the "
          "last one's picture")
    tp.reset_world()
    log = []
    push, mail = tp.FakeService(log, "ntfy"), tp.FakeService(log, "email")
    server, c = tp.make({}, {r: [("ntfy", push, False), ("email", mail, True)]
                             for r in ("started", "complete")})
    real = c._fetch_snapshot

    async def slow(*a, **k):
        await parts.pause(1.)
        return await real(*a, **k)
    c._fetch_snapshot = slow
    await tp.start_job(server, "PartA.gcode")
    await tp.came(lambda: len(log) >= 2)
    first = [e for e in log if e["channel"] == "email"][0]["headers"]
    log.clear()
    await ended(server, JobEvent.COMPLETE, "complete", "PartA.gcode",
                print_duration=7200)
    await asyncio.sleep(.02)
    await ended(server, JobEvent.STARTED, "printing", "PartB.gcode",
                print_duration=0)
    await tp.came(lambda: len(log) >= 4)
    pushed = [e for e in log if e["channel"] == "ntfy"]
    check("Print complete first", [e["title"] for e in pushed] == [
        "✅ U1 print complete", "▶️ U1 print started"], titles(log))
    check("...of its own print, with its picture",
          pushed[0]["body"].startswith("PartA\nPrint time: 2h 00m")
          and pushed[0]["attach"], pushed[0])
    sent = [e for e in log if e["channel"] == "email"]
    check("...in its own email thread", sent[0]["title"] == "U1: PartA"
          and sent[0]["headers"]["References"] == first["References"]
          and "PartB" not in sent[0]["body"]
          and sent[1]["title"] == "U1: PartB", [e["title"] for e in sent])
    await close(c)


async def test_next_began_before_text():
    print("The next print has begun before the text is made")
    tp.reset_world()
    server, c, log = printer(["complete"])
    await tp.start_job(server, "PartB.gcode")
    await tp.came(lambda: c._job_active)
    await c._send("complete", "Done", "PartA\nPrint time: 2h 00m",
                  filename="PartA.gcode", of_job=c._job_number - 1)
    check("as it was given", log and log[0]["body"].startswith(
        "PartA\nPrint time: 2h 00m"), log)
    await close(c)


async def test_render_chosen():
    print("Render chosen as the image")
    rows = ("paused", "resumed", "layer_started", "first_layer",
            "progress_50", "complete")
    for failing in (False, True):
        tp.reset_world()
        server, c, log = printer(rows)
        if failing:
            async def none(*_a, **_k):
                return pn.SnapshotProblem("", "the camera is off")
            c._fetch_snapshot = none
        else:
            c.rows = {r: ("render", d) for r, (_i, d) in c.rows.items()}
        c._thumbnail = lambda *_a: tp.snapshot_file()
        await tp.start_job(server)
        await tp.came(lambda: c._job_active)
        await ended(server, JobEvent.PAUSED, "paused")
        await tp.came(lambda: len(log) > 0)
        await ended(server, JobEvent.RESUMED, "printing")
        await tp.came(lambda: len(log) > 1)
        await c._on_status_update({
            "virtual_sdcard": {"file_position": 6100, "progress": .51},
            "print_stats": {"state": "printing", "info": {
                "current_layer": 5, "total_layer": 10}}}, 0)
        await tp.came(lambda: len(log) > 4)
        await ended(server, JobEvent.COMPLETE, "complete")
        await c._on_status_update({"print_stats": {"state": "complete"}}, 0)
        await tp.came(lambda: len(log) > 5)
        check("the camera fails: the render instead, everywhere" if failing
              else "every notification has it", len(log) == len(rows)
              and all(e["attach"] for e in log),
              [(e["title"], bool(e["attach"])) for e in log])
        log.clear()
        await c._send("printer_on", "On", "text")
        c.rows["calibration"] = ("render", c.rows["paused"][1])
        await c._send("calibration", "Calibrated", "text")
        check("one that isn't about the print hasn't",
              len(log) == 1 and not log[0]["attach"], log)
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
