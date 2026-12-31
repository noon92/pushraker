#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the reviews of 25 Dec 2026 found in how a notification gets lost,
late, doubled or wrong, each with the case that went wrong. On
test_pushraker.py's stand-in Moonraker.

  python3 tests/test_review_core.py
"""

import asyncio
import errno
import logging
import os
import shutil
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402

pn = tp.pn
JobEvent = tp.JobEvent
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


# (tried on for minutes: test_destination_down_for_minutes)
pn.SEND_LATER_FOR = 0.


def mk(rids, values=None, **fake):
    """A component sending these notifications to one stand-in ntfy; its
    log."""
    tp.reset_world()
    log = []
    svc = tp.FakeService(log, "ntfy", **fake)
    server, c = tp.make(values or {}, {r: [("ntfy", svc, False)]
                                       for r in rids})
    return server, c, log


def titles(log):
    return [e["title"] for e in log if e["ok"]]


async def status(c, **objs):
    for k, v in objs.items():
        tp.STATE.setdefault(k, {}).update(v)
    await c._on_status_update(objs, 0.)
    await asyncio.sleep(.05)


async def job(server, event, state, **kw):
    tp.STATE["print_stats"] = tp.ps(state, **kw)
    await server.handlers["job_state:state_changed"](
        event, {}, tp.STATE["print_stats"])


async def test_full_temp_folder():
    print("A full temp folder: the notification without its picture")
    server, c, log = mk(["complete"])
    c._fetch_snapshot = types.MethodType(
        pn.PushNotifications._fetch_snapshot, c)
    c.snapshot_url = "http://127.0.0.1:9/snap"
    c._picture = lambda url, *_: (b"\xff\xd8\xff\xd9", "")

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")
    real = tempfile.mkdtemp
    tempfile.mkdtemp = full
    try:
        ok = await c._send("complete", "Print complete", "Benchy")
    finally:
        tempfile.mkdtemp = real
    check("the text is sent", ok and len(titles(log)) == 1,
          (ok, log))
    check("and says why there's no picture",
          log and "No space left" in log[0]["body"] and
          not log[0]["attach"], log)

    # Anything else a picture fails with
    log.clear()

    async def broken(*a, **k):
        raise RuntimeError("camera code broke")
    c._fetch_snapshot = broken
    ok = await c._send("complete", "Print complete", "Benchy")
    check("a picture that raises: the text still sent",
          ok and len(titles(log)) == 1, (ok, log))

GAP_ROWS = ["started", "layer_started", "first_layer", "progress_25",
            "progress_50", "progress_75", "complete", "cancelled", "paused",
            "resumed", "error"]


class Hist:
    """The printer's job history: jobs = [(id, file, status, seconds of
    printing, ended this long ago)], oldest first."""

    def __init__(self, jobs):
        self.jobs = jobs
        self.cached_job_ids = [j[0] for j in jobs]
        cur = [j[0] for j in jobs if j[2] == "in_progress"]
        self.current_job_id = cur[-1] if cur else None

    async def get_job(self, job_id):
        for i, fn, status, pd, ago in self.jobs:
            if i == job_id:
                return dict(job_id=i, filename=fn, status=status,
                            print_duration=pd, total_duration=pd,
                            end_time=time.time() - ago if ago else None)
        return None


async def at(c, pct, layer, td):
    await status(c, virtual_sdcard={"file_position": 1000 + int(100 * pct),
                                    "progress": pct / 100.},
                 print_stats={"print_duration": td, "total_duration": td,
                              "info": {"current_layer": layer,
                                       "total_layer": 100}})
    await parts.pause(.15)


async def gone(server, state, pct, layer, td, filename="Benchy.gcode",
               jobs=None):
    """The printer can't be reached; when it can again, its print is
    like this."""
    if jobs is not None:
        server.extra_components = {"history": Hist(jobs)}
    tp.STATE["print_stats"] = tp.ps(
        state, filename, print_duration=td, total_duration=td,
        info={"current_layer": layer, "total_layer": 100})
    tp.STATE["virtual_sdcard"] = {"file_position": 1000 + int(100 * pct),
                                  "progress": pct / 100.}
    server.same_klipper = True
    try:
        await server.handlers["server:klippy_ready"]()
    finally:
        server.same_klipper = False


async def begin(jobs=None, layer=0, td=5):
    server, c, log = mk(GAP_ROWS)
    if jobs is not None:
        server.extra_components = {"history": Hist(jobs)}
    tp.STATE["print_stats"] = tp.ps(
        "printing", print_duration=td, total_duration=td,
        info={"current_layer": layer, "total_layer": 100})
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["server:klippy_ready"]()
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, tp.STATE["print_stats"])
    await parts.pause(.2)
    return server, c, log


async def test_paused_while_unreachable():
    print("The print paused, or resumed, while the printer couldn't be "
          "reached")
    server, c, log = await begin()
    await at(c, 30, 30, 1000)
    log.clear()
    await gone(server, "paused", 30, 31, 1010)
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 1)
    check("Print paused is sent", [t for t in titles(log) if "paused" in t]
          and len(log) == 1, titles(log))
    check("job.pause is set", c._pause_now is not None, c._pause_now)
    log.clear()
    await gone(server, "paused", 30, 31, 1020)
    await parts.pause(.3)
    check("still paused at the next reconnect: not again", not log,
          titles(log))
    await gone(server, "printing", 31, 32, 1100)
    await parts.pause(.3)
    check("resumed meanwhile: Print resumed, once",
          len(log) == 1 and "resumed" in log[0]["title"], titles(log))
    log.clear()
    await gone(server, "printing", 32, 33, 1110)
    await parts.pause(.3)
    check("printing as before: nothing", not log, titles(log))


async def test_passed_while_unreachable():
    print("Layers and progress marks passed while the printer couldn't be "
          "reached")
    server, c, log = await begin()
    await at(c, 1, 0, 60)
    log.clear()
    await gone(server, "printing", 70, 60, 3000)
    await at(c, 71, 61, 3010)
    await parts.pause(.3)
    check("nothing for layers and marks long over", not log, titles(log))
    check("time left doesn't start over at the reconnect",
          c._layer1_pd == 0., c._layer1_pd)
    await at(c, 76, 66, 3200)
    await parts.pause(.3)
    check("the next mark is sent", len(log) == 1 and "75" in log[0]["title"],
          titles(log))

    # A short drop: what the print reaches right then is still told
    server, c, log = await begin()
    await at(c, 1, 0, 60)
    log.clear()
    await gone(server, "printing", 2, 1, 70)
    await at(c, 2, 1, 71)
    await parts.pause(.3)
    check("a drop of seconds: First layer started still sent",
          len(log) == 1, titles(log))


async def test_next_print_while_unreachable():
    print("The print ended and the next one began while the printer "
          "couldn't be reached")
    # The same file again (a job queue), the print time back at the start
    done = [("000001", "Benchy.gcode", "in_progress", 0, 0)]
    server, c, log = await begin(done)
    await at(c, 80, 80, 3000)
    log.clear()
    n = c._job_number
    await gone(server, "printing", 0, 0, 30, jobs=[
        ("000001", "Benchy.gcode", "completed", 3600, 600),
        ("000002", "Benchy.gcode", "in_progress", 0, 0)])
    await parts.pause(.4)
    check("the first print's end is told, with how long ago",
          len(log) == 2 and "complete" in log[0]["title"]
          and "10m ago" in log[0]["body"] and "1h" in log[0]["body"]
          and not log[0]["attach"], log)
    check("...and the next one's start, though it is the same file",
          "started" in log[1]["title"], titles(log))
    check("the next print is a new job", c._job_number == n + 1
          and c._job_active and not c._milestones_sent
          and not c._first_layer_sent, (c._job_number, c._milestones_sent))
    log.clear()
    await at(c, 5, 1, 200)
    await at(c, 26, 26, 900)
    await parts.pause(.3)
    got = " ".join(titles(log))
    check("and gets its first layer and progress notifications",
          len(log) == 3 and "25" in got, titles(log))
    await gone(server, "printing", 27, 27, 1000)
    await parts.pause(.3)
    check("a later reconnect in the same print: nothing again",
          len(log) == 3, titles(log))

    # No job history: the print time gone back says it
    server, c, log = await begin()
    await at(c, 80, 80, 3000)
    log.clear()
    n = c._job_number
    await gone(server, "printing", 0, 0, 30)
    await parts.pause(.3)
    check("without a job history: a new job, nothing invented about the "
          "old one's end", c._job_number == n + 1 and not log
          and not c._milestones_sent, titles(log))

    # Another file, cancelled, and the next one paused by now
    server, c, log = await begin([("000001", "Benchy.gcode", "in_progress",
                                   0, 0)])
    await at(c, 80, 80, 3000)
    log.clear()
    await gone(server, "paused", 10, 10, 500, filename="Cube.gcode", jobs=[
        ("000001", "Benchy.gcode", "cancelled", 3100, 400),
        ("000002", "Cube.gcode", "in_progress", 0, 0)])
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 1)
    got = titles(log)
    check("cancelled is told, then that the next print is paused",
          len(got) == 2 and "cancelled" in got[0] and "paused" in got[1]
          and "Benchy" in log[0]["body"], log)

    # Both over by now: each end once
    server, c, log = await begin([("000001", "Benchy.gcode", "in_progress",
                                   0, 0)])
    await at(c, 80, 80, 3000)
    log.clear()
    await gone(server, "complete", 100, 100, 900, filename="Cube.gcode",
               jobs=[("000001", "Benchy.gcode", "completed", 3600, 4000),
                     ("000002", "Cube.gcode", "completed", 900, 60)])
    await parts.pause(.5)
    got = [(e["title"], e["body"].split("\n")[0]) for e in log]
    check("two prints over: both ends, each once",
          len(got) == 2 and "Benchy" in got[0][1] and "Cube" in got[1][1],
          got)

    # Klipper shut down and restarted meanwhile: that print failed
    server, c, log = await begin([("000001", "Benchy.gcode", "in_progress",
                                   0, 0)])
    await at(c, 80, 80, 3000)
    log.clear()
    await gone(server, "standby", 0, 0, 0, filename="", jobs=[
        ("000001", "Benchy.gcode", "klippy_shutdown", 3000, 30)])
    await parts.pause(.3)
    check("no print there any more, shut down by its history: Error, once",
          len(log) == 1 and "error" in log[0]["title"]
          and "Klipper shut down during the print job." in log[0]["body"]
          and not c._job_active, log)

    # The same print, by its id, though another reader would doubt
    server, c, log = await begin([("000001", "Benchy.gcode", "in_progress",
                                   0, 0)])
    await at(c, 80, 80, 3000)
    log.clear()
    n = c._job_number
    await gone(server, "printing", 81, 81, 3050)
    await parts.pause(.3)
    check("the same print: still tracked, nothing sent",
          c._job_number == n and not log, titles(log))


async def test_restart_mid_print_time_left():
    print("Pushraker restarted in mid-print: the time left")
    tp.reset_world()
    tp.STATE["print_stats"] = tp.ps(
        "printing", print_duration=1020,
        info={"current_layer": 28, "total_layer": 100})
    tp.STATE["virtual_sdcard"] = {"file_position": 3800, "progress": .28}
    server, c = tp.make({}, {"progress_50": [
        ("ntfy", tp.FakeService([], "ntfy"), False)]})
    await server.handlers["server:klippy_ready"]()
    await status(c, print_stats={"print_duration": 1030})
    left = c._time_left("blend")
    check("about 43 minutes of the hour, not the hour again",
          "1h" not in left and "4" in left, left)


class NoPictures(tp.FakeService):
    """A destination that refuses attachments (ntfy as it is installed)."""

    async def async_notify(self, body, title, attach=None, notify_type=None):
        self.fail = 1 if attach is not None else 0
        return await super().async_notify(body, title, attach, notify_type)


async def test_picture_refused():
    print("A destination that refuses pictures")
    tp.reset_world()
    log = []
    svc = NoPictures(log, "ntfy", why="Failed to send: error=413.")
    server, c = tp.make({}, {r: [("ntfy", svc, False)]
                             for r in ("first_layer", "paused")})
    waits = []
    real = asyncio.sleep

    async def sleep(d, *a):
        waits.append(d)
        await real(min(d, .01))
    asyncio.sleep = sleep
    try:
        t0 = time.monotonic()
        one = asyncio.ensure_future(c._send("first_layer", "First", "x"))
        await real(.05)
        two = asyncio.ensure_future(c._send("paused", "Paused", "x"))
        got = await asyncio.gather(one, two)
    finally:
        asyncio.sleep = real
    sent = [e for e in log if e["ok"]]
    check("both arrive, as text, in order", got == [True, True]
          and len(sent) == 2 and "layer" in sent[0]["title"]
          and "paused" in sent[1]["title"]
          and all(e["attach"] is None for e in sent), log)
    check("with no wait between the refusal and the text",
          # (other waits: what else Pushraker does meanwhile)
          not set(waits) & set(pn.SEND_RETRY_DELAYS), waits)
    check("each tried with its picture once", len(log) == 4, len(log))

    # A server that is only busy keeps its picture and its retries
    log.clear()
    busy = tp.FakeService(log, "ntfy", fail=1, why="error=503.")
    c.rows["first_layer"] = ("snapshot", [pn.Destination("ntfy", busy,
                                                         False)])
    with_delays = pn.SEND_RETRY_DELAYS
    pn.SEND_RETRY_DELAYS = (.05, .05, .05, .05)
    try:
        ok = await c._send("first_layer", "First", "x")
    finally:
        pn.SEND_RETRY_DELAYS = with_delays
    check("a 503: tried again with the picture", ok and len(log) == 2
          and log[1]["attach"] is not None, log)


async def pause(server, c, state, **kw):
    tp.STATE["print_stats"] = tp.ps(state, **kw)
    c._status["print_stats"].update(state=state)
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED if state == "paused" else JobEvent.RESUMED, {},
        tp.STATE["print_stats"])


async def test_timelapse_pause():
    print("A pause that nothing explains and that is over within moments "
          "(a timelapse parking the head)")
    was = pn.PAUSE_SNAPSHOT_DELAY
    pn.PAUSE_SNAPSHOT_DELAY = 1.
    try:
        await timelapse_pause()
    finally:
        pn.PAUSE_SNAPSHOT_DELAY = was


async def timelapse_pause():
    server, c, log = mk(["paused", "resumed", "error"])
    await tp.start_job(server)
    for _ in range(3):
        await pause(server, c, "paused")
        await parts.pause(.2)
        await pause(server, c, "printing")
        await parts.pause(.3)
    await parts.pause(1.2)
    check("neither Print paused nor Print resumed, layer after layer",
          not log, titles(log))
    check("job.pause isn't left set", c._pause_now is None, c._pause_now)

    # One that lasts is told, and its resume after it
    await pause(server, c, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .3)
    told = titles(log)
    await pause(server, c, "printing")
    await parts.pause(.4)
    got = titles(log)
    check("a pause that lasts: Print paused, on time", len(told) == 1
          and "paused" in told[0], told)
    check("...and Print resumed after it", len(got) == 2
          and "resumed" in got[1], got)

    # One with a reason is told, however short
    log.clear()
    c._pause_said = (time.monotonic(), "Filament sensor says no")
    await pause(server, c, "paused")
    await pause(server, c, "printing")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .5)
    got = titles(log)
    check("a pause with a reason, over at once: still told, then resumed",
          len(got) == 2 and "paused" in got[0] and "resumed" in got[1]
          and "Filament sensor says no" in log[0]["body"], log)

    # Paused off, resumed on: the same
    server, c, log = mk(["resumed"])
    await tp.start_job(server)
    await pause(server, c, "paused")
    await pause(server, c, "printing")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .4)
    check("with Print paused off: no Print resumed at every layer either",
          not log, titles(log))
    await pause(server, c, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .3)
    await pause(server, c, "printing")
    await parts.pause(.4)
    check("...a pause that lasted: Print resumed", len(log) == 1,
          titles(log))


async def test_runout_resumed_by_hand():
    print("A runout with a backup spool expected, resumed by hand "
          "meanwhile")
    wait = pn.REFILL_WAIT
    pn.REFILL_WAIT = 1.5
    try:
        server, c, log = mk(["error", "paused", "resumed", "cancelled"])
        await tp.start_job(server)
        ex = {"level": 2, "id": 523, "index": 0, "code": 0,
              "message": "filament runout"}
        c._refill_expected = lambda *a: True
        await pause(server, c, "paused", exception=ex)
        await parts.pause(.6)
        await pause(server, c, "printing", exception=ex)
        await parts.pause(2.5)
        got = titles(log)
        check("Print paused, Print resumed, and no Error: paused after it",
              len(got) == 2 and "paused" in got[0] and "resumed" in got[1]
              and "refilling" in log[0]["body"], got)
        # No refill and nobody there: the error, as before
        log.clear()
        ex = dict(ex, index=1)
        await pause(server, c, "paused", exception=ex)
        await parts.pause(2.6)
        got = titles(log)
        check("still paused when the wait is over: the error",
              len(got) == 2 and "Error" in got[1], got)
    finally:
        pn.REFILL_WAIT = wait


async def test_job_pause_after_resume():
    print("job.pause after a quick resume")
    server, c, log = mk(["paused", "resumed"])
    await tp.start_job(server)
    real = c._query

    async def slow(objs, *a, **k):
        await parts.pause(.3)
        return await real(objs, *a, **k)
    c._query = slow
    await pause(server, c, "paused")
    await pause(server, c, "printing")
    await parts.pause(.8)
    check("not set again once the print has resumed", c._pause_now is None,
          c._pause_now)


async def test_mark_changed_mid_print():
    print("A progress mark's percentage changed during the print")
    server, c, log = mk(GAP_ROWS)
    await tp.start_job(server)
    await parts.pause(.2)
    await at(c, 60, 50, 1000)
    log.clear()
    c.settings = dict(c.settings or {}, progress_values="25,50,55")
    await at(c, 61, 51, 1010)
    check("lowered under where the print is: not sent for a moment past",
          not log, titles(log))
    c.settings = dict(c.settings, progress_values="25,90,95")
    await at(c, 62, 52, 1020)
    await at(c, 91, 80, 2000)
    await parts.pause(.2)
    check("one already sent, raised: sent when the print gets there",
          len(log) == 1 and "90" in log[0]["title"], titles(log))


async def test_prints_over():
    """Progress: Prints over ... minutes."""
    print("Progress only for prints over so many minutes")

    async def sent(over, estimate, *marks, change=None, method="file",
                   whole=True):
        """The titles sent. marks: percent, seconds printed. change: the
        setting's new value after the first mark."""
        server, c, log = mk(GAP_ROWS)
        c.progress_over = float(over)
        c._estimated_time = lambda f: float(estimate)
        c._time_method = lambda: method
        await tp.start_job(server)
        await parts.pause(.2)
        # (the job's start looks the printer up anew)
        c.printer.print_time_known = lambda status: whole
        log.clear()
        for i, (pct, pd) in enumerate(marks):
            await at(c, pct, pct, pd)
            await parts.pause(.1)
            if not i and change is not None:
                c.progress_over = float(change)
        return [t for t in titles(log) if "%" in t]
    for name, args, n in (
            ("20 minutes, over 30: none", (30, 1200, (30, 400), (60, 800)),
             0),
            ("exactly 30 minutes isn't over 30", (30, 1800, (30, 500)), 0),
            ("31 minutes: sent", (30, 1860, (30, 500), (60, 900)), 2),
            ("0: every print", (0, 60, (30, 20), (60, 40)), 2),
            ("printed for longer than the slicer said: sent once it is over",
             (30, 1200, (30, 900), (60, 1900)), 1),
            ("no estimate in the file, short by what is left: none",
             (30, 0, (30, 300)), 0),
            ("no estimate, long by what is left: sent",
             (30, 0, (30, 900)), 1)):
        got = await sent(*args)
        check(name, len(got) == n, got)
    got = await sent(30, 0, (30, 300), method="slicer")
    check("no estimate, and a time left that needs one: by the file, none",
          not got, got)
    got = await sent(30, 0, (30, 300), whole=False)
    check("joined part-way, no estimate: not known, so sent", len(got) == 1,
          got)
    got = await sent(30, 1200, (30, 400), (60, 800), change=0)
    check("changed to 0 during a short print: the marks still to come only",
          len(got) == 1 and "50%" in got[0], got)
    server, c, log = mk(GAP_ROWS)
    c.progress_over = 30.
    c._estimated_time = lambda f: 0.
    c._left_seconds = lambda method: None
    check("a length nobody knows: sent", not c._short_print("part.gcode"))


async def test_status_rows_expire():
    print("Status report and Upcoming pause don't arrive minutes late")
    check("both expire", {"status_report", "upcoming_pause"}
          <= set(pn.EXPIRING_ROWS) and all(
              r in pn.ROW_IDS for r in ("status_report", "upcoming_pause")),
          pn.EXPIRING_ROWS)
    server, c, log = mk(["status_report"], fail=1)
    was = pn.STATUS_EXPIRY, pn.SEND_RETRY_DELAYS
    pn.STATUS_EXPIRY, pn.SEND_RETRY_DELAYS = .2, (.4, .4, .4, .4)
    try:
        ok = await c._send("status_report", "Status", "40%, layer 20")
    finally:
        pn.STATUS_EXPIRY, pn.SEND_RETRY_DELAYS = was
    check("one that couldn't be sent in time isn't sent late",
          not ok and not titles(log), log)


async def test_limit_counts_what_arrived():
    print("At most one every N minutes, after a send that reached nobody")
    server, c, log = mk(["error"], fail=99)
    c.settings = dict(c.settings or pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"error": {"limit": 5}}
    was = pn.SEND_RETRY_DELAYS, getattr(pn, "SEND_LATER_FOR", None)
    pn.SEND_RETRY_DELAYS = (.01, .01, .01, .01)
    pn.SEND_LATER_FOR = 0.
    try:
        first = await c._send("error", "Error", "one")
        c.rows["error"][1][0].ap.fail = 0
        second = await c._send("error", "Error", "two")
        third = await c._send("error", "Error", "three")
    finally:
        pn.SEND_RETRY_DELAYS = was[0]
        if was[1] is None:
            del pn.SEND_LATER_FOR
        else:
            pn.SEND_LATER_FOR = was[1]
    sent = [e["body"] for e in log if e["ok"]]
    check("the next one is sent; the limit counts from the one that arrived",
          (first, second, third) == (False, True, False)
          and len(sent) == 1, (first, second, third, sent))


async def test_interrupted_older_record():
    print("A firmware's recovery record of an older print")
    server, c, log = mk(["power_loss"])
    c._boot_id = lambda: "boot-1"

    async def record(query):
        return {"file": "older.gcode", "resume": "Resume on the screen."}
    c.printer.interrupted_print = record
    c._print_id = lambda: "p1"
    c._job_active = False
    lost = {"status": "error", "lost": True, "filename": "now.gcode"}
    c._lost_maybe = ["p1", "now.gcode", lost]
    told = []
    c._tell = lambda kind, *a, **k: told.append(kind)
    c._onemsg_end = c._print_over = c._print_gone = lambda *a, **k: None
    c._report_gone = lambda *a, **k: {}
    await c._check_interrupted()
    check("the print lost now is an Error", told == ["error"], told)
    check("...and Power loss recovery tells of the record",
          len(titles(log)) == 1, titles(log))
    c._lost_maybe = ["p1", "older.gcode", lost]
    del told[:]
    await c._check_interrupted()
    check("the record is the lost print's: no Error", told == [], told)


async def test_power_loss_once_a_boot():
    print("Power loss recovery, with Pushraker restarted soon after the boot")
    server, c, log = mk(["power_loss"])
    tp.STATE["virtual_sdcard"] = {"pl_env_valid": True}
    c.printer.power_loss_env_paths = ["/nonexistent"]
    c._boot_id = lambda: "boot-1"
    await c._check_power_loss()
    await c._check_power_loss()
    check("sent once for a boot", len(titles(log)) == 1, titles(log))
    c._low_sent = None          # Pushraker restarted: read from its file
    c._pl_boot = ""
    await c._check_power_loss()
    check("...also after a restart of Pushraker", len(titles(log)) == 1,
          titles(log))
    c._boot_id = lambda: "boot-2"
    await c._check_power_loss()
    check("the next boot's is sent", len(titles(log)) == 2, titles(log))


async def test_shutdown_off_error_on():
    print("Klipper shut down in mid-print, Klipper shutdown off, Error on")
    server, c, log = mk(["error"])
    await tp.start_job(server)
    c._klippy_shutdown = lambda: True
    await job(server, JobEvent.ERROR, "error")
    await parts.pause(.3)
    check("the print's Error is sent", len(log) == 1
          and "error" in log[0]["title"], titles(log))


class Hangs(tp.FakeService):
    """A destination whose first send never ends."""
    hung = False

    async def async_notify(self, body, title, attach=None, notify_type=None):
        if not self.hung:
            self.hung = True
            await parts.pause(3600)
        return await super().async_notify(body, title, attach, notify_type)


async def test_send_never_ends():
    print("A send that never ends")
    tp.reset_world()
    log = []
    svc = Hangs(log, "ntfy")
    server, c = tp.make({}, {r: [("ntfy", svc, False)]
                             for r in ("complete", "error")})
    was = pn.SEND_LIMIT, pn.SEND_RETRY_DELAYS
    pn.SEND_LIMIT, pn.SEND_RETRY_DELAYS = .3, (.05, .05, .05, .05)
    try:
        one = asyncio.ensure_future(c._send("complete", "Complete", "x"))
        await asyncio.sleep(.05)
        two = asyncio.ensure_future(c._send("error", "Error", "x"))
        got = await asyncio.wait_for(asyncio.gather(one, two), 10)
    finally:
        pn.SEND_LIMIT, pn.SEND_RETRY_DELAYS = was
    check("given up as timed out and tried again; the fault after it "
          "arrives too", got == [True, True] and len(titles(log)) == 2,
          (got, log))
    check("the destination isn't left busy",
          all(g._busy is None for g in c._gates.values()),
          [g._busy for g in c._gates.values()])


async def test_destination_down_for_minutes():
    print("A destination that is down for longer than the first minute's "
          "attempts")
    tp.reset_world()
    log, elog = [], []
    svc = tp.FakeService(log, "ntfy", fail=7)
    other = tp.FakeService(elog, "telegram")
    server, c = tp.make({}, {
        "complete": [("ntfy", svc, False)],
        "first_layer": [("ntfy", svc, False)],
        "pushraker_error": [("telegram", other, False)]})
    was = (pn.SEND_RETRY_DELAYS, pn.SEND_LATER_FOR, pn.SEND_LATER_EVERY,
           pn.STATUS_EXPIRY)
    pn.SEND_RETRY_DELAYS = (.02, .02, .02, .02)
    pn.SEND_LATER_FOR, pn.SEND_LATER_EVERY, pn.STATUS_EXPIRY = 3., .2, 300.
    try:
        ok = await asyncio.wait_for(c._send("complete", "Complete", "x"), 20)
        said = len(elog)
        check("Print complete arrives once the destination is back",
              ok and len(titles(log)) == 1 and len(log) == 8, (ok, len(log)))
        check("meanwhile Pushraker errors said so through the others",
              said == 1, elog)
        check("...as one that Pushraker is still trying, and until when, "
              "not as failed", elog and
              "print complete' hasn't reached ntfy yet: "
              in elog[0]["body"] and "Still trying " in elog[0]["body"]
              and "Couldn't" not in elog[0]["body"], elog)
        log.clear()
        svc.fail = 99
        ok = await asyncio.wait_for(c._send("first_layer", "Layer", "x"), 20)
        check("a notification that expires isn't tried for minutes",
              not ok and len(log) == 5, (ok, len(log)))
        await parts.pause(.2)       # (its own Pushraker error)
        log.clear()
        elog.clear()
        pn._ERRORS_SEEN.clear()
        t0 = time.monotonic()
        ok = await asyncio.wait_for(c._send("complete", "Complete", "x"), 20)
        took = time.monotonic() - t0
        await parts.pause(.2)
        check("...and then said to have failed", len(elog) == 2 and
              "print complete' to ntfy" in elog[1]["body"], elog)
        check("given up when the time is over", not ok and 2. < took < 6.,
              (ok, took))
    finally:
        (pn.SEND_RETRY_DELAYS, pn.SEND_LATER_FOR, pn.SEND_LATER_EVERY,
         pn.STATUS_EXPIRY) = was


class YieldingLoop(tp.Loop):
    """As the real one: work in a thread is really waited for."""

    async def run_in_thread(self, fn, *a):
        await asyncio.sleep(.005)
        return fn(*a)


class SlowWebcams(tp.Webcams):
    def get_webcams(self):
        async def cams():
            await asyncio.sleep(.005)
            return {c.name: c for c in self.cams}
        return cams()


async def camera_after_restart(cams, found, choose):
    """(in use after Save & Apply, after Klipper restarted, after Pushraker
    restarted): each the camera address in use and Print paused's image."""
    tp.reset_world()
    tp.STATE.pop("print_task_config", None)
    for n in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(tp.WORK, "data", n))
        except OSError:
            pass
    tp.DISCOVERED.clear()
    tp.DISCOVERED.update(found)
    tp.STATE["print_stats"] = tp.ps("standby")

    def start():
        s = tp.Server()
        s.get_event_loop = lambda: YieldingLoop()
        s.extra_components = {"webcam": SlowWebcams(cams)}
        return s, pn.PushNotifications(tp.Config(s, dict(name="P")))

    def used(c):
        return c.snapshot_url, (c.rows.get("paused") or [None])[0]
    out = []
    try:
        s, c = start()
        await s.handlers["server:klippy_ready"]()
        await parts.pause(.4)
        config = s.endpoints["/server/pushraker/config"]
        body = dict(await config(tp.WebRequest("GET")))
        body.pop("meta", None)
        body.update(enabled=True, destinations=[dict(
            id="a", name="A", type="ntfy", enabled=True,
            server="https://ntfy.example.com")], dest_channels={"a": "u1"},
            printer_url="http://p", rows={"paused": {
                "enabled": True, "priority": "high", "to": ["a"]}})
        if choose:
            body["camera"] = choose
        await config(tp.WebRequest("POST", body))
        out.append(used(c))
        await s.handlers["server:klippy_ready"]()
        await parts.pause(.6)
        out.append(used(c))
        for t in list(c._tasks):
            t.cancel()
        s, c = start()
        await s.handlers["server:klippy_ready"]()
        await parts.pause(.6)
        out.append(used(c))
        for t in list(c._tasks):
            t.cancel()
    finally:
        tp.DISCOVERED.clear()
    return out


async def test_camera_kept_over_a_restart():
    print("The camera in use after Klipper or Pushraker restarts")
    port = {"Camera (port 8080)": {
        "snapshot": "http://127.0.0.1:8080/?action=snapshot",
        "stream": ":8080/?action=stream"}}
    got = await camera_after_restart([], port, "Camera (port 8080)")
    check("a camera Pushraker found itself, chosen: still used",
          all(u and "8080" in u and image == "snapshot" for u, image in got),
          got)
    case = [tp.Webcam("case", "/webcam/snapshot.jpg", "/webcam/stream")]
    got = await camera_after_restart(case, {}, None)
    check("the default camera, nobody chose one: still used",
          all(u and "webcam" in u and image == "snapshot"
              for u, image in got), got)


async def test_camera_later():
    print("A camera that is there only after Klipper (its service starts "
          "later)")
    url = "http://127.0.0.1:8081/snap.jpg"
    cams = [tp.Webcam("case", url, "/webcam/stream")]
    port = {"Camera (port 8080)": {
        "snapshot": "http://127.0.0.1:8080/?action=snapshot",
        "stream": ":8080/?action=stream"}}
    was = pn.CAMERA_AGAIN
    try:
        for how in ("a while later", "as a print starts",
                    "a chosen one Pushraker finds itself"):
            pn.CAMERA_AGAIN = (.3,) if how != "as a print starts" else (99,)
            found = how.startswith("a chosen")
            tp.reset_world()
            tp.STATE.pop("print_task_config", None)
            tp.STATE["print_stats"] = tp.ps("standby")
            tp.DISCOVERED.clear()
            tp.BAD_SNAPSHOTS.clear()
            tp.BAD_SNAPSHOTS.add(url)
            d = tempfile.mkdtemp(prefix="late_", dir=tp.WORK)
            s = tp.Server()
            s.get_event_loop = lambda: YieldingLoop()
            s.extra_components = {"webcam": SlowWebcams(
                [] if found else cams)}
            c = pn.PushNotifications(tp.Config(s, dict(
                name="P", config_dir=d, data_dir=d)))
            if found:
                c._chosen_cameras = lambda: set(port)
            await s.handlers["server:klippy_ready"]()
            await parts.pause(.2)
            check("(not there at Klipper's ready: no camera)",
                  not c.settings.get("camera"), c.settings.get("camera"))
            asked = []
            probe = pn.PROBE_IMAGE
            pn.PROBE_IMAGE = lambda u, *a, **k: (
                asked.append(u), probe(u))[1]
            try:
                tp.BAD_SNAPSHOTS.clear()
                if found:
                    tp.DISCOVERED.update(port)
                if how == "as a print starts":
                    new = tp.ps("printing", filename="a.gcode")
                    tp.STATE["print_stats"] = new
                    await c._on_job_event(pn.JobEvent.STARTED,
                                          tp.ps("standby"), new)
                await parts.pause(.6)
                check(f"it is there {how}: used from then on",
                      set(c.env.cameras) == set(port) if found else
                      c.settings.get("camera") == "case",
                      (c.settings.get("camera"), c.env.cameras))
                n = len(asked)
                tp.BAD_SNAPSHOTS.add(url)
                await c._cameras_again()
                check("...and not asked again, busy or not",
                      len(asked) == n and c.env.cameras, asked)
            finally:
                pn.PROBE_IMAGE = probe
            for t in list(c._tasks):
                t.cancel()
    finally:
        pn.CAMERA_AGAIN = was
        tp.BAD_SNAPSHOTS.clear()
        tp.DISCOVERED.clear()


async def test_camera_none_not_chosen():
    print("A save from a page that had no camera to offer")
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="nocam_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", config_dir=d, data_dir=d)))
    Request = tp.WebRequest
    view = dict(await c._ep_config(Request("GET")))
    view.pop("meta", None)
    check("(no camera answers yet: the list stands at None)",
          view["camera"] == "", view["camera"])
    sent = dict(view, name="Renamed")
    await c._ep_config(Request("POST", dict(
        sent, page={"was": dict(view), "loaded": {}, "added": []})))
    s = c.store.load()
    check("saving something else doesn't write camera: none",
          s["name"] == "Renamed" and not s["camera_none"],
          (s["name"], s["camera_none"]))
    c.printer.cameras = lambda: ["case"]
    c.env.cameras = {"case": {"snapshot": "http://127.0.0.1/snap"}}

    async def as_it_is():
        pass
    c._refresh = as_it_is
    check("...so the camera is used once it answers",
          c._in_use(c.store.load())["camera"] == "case")
    c._put(c._now())
    # None chosen on purpose, on a page that offered a camera
    view = dict(await c._ep_config(Request("GET")))
    view.pop("meta", None)
    await c._ep_config(Request("POST", dict(
        view, camera="", page={"was": dict(view), "loaded": {},
                               "added": []})))
    check("None chosen from a list that had a camera: none",
          view["camera"] == "case" and c.store.load()["camera_none"],
          (view["camera"], c.store.load()["camera"]))
    view = dict(await c._ep_config(Request("GET")))
    view.pop("meta", None)
    await c._ep_config(Request("POST", dict(
        view, name="Again", page={"was": dict(view), "loaded": {},
                                  "added": []})))
    check("...and it stays none at the next save",
          c.store.load()["camera_none"])


async def test_custom_repeat_not_used_up():
    print("A custom notification whose template says not to send")
    tp.reset_world()
    log = []
    server, c = tp.make({}, {})
    await tp.start_job(server)
    c.settings = dict(
        c.settings or pn.cfgmod.defaults("U1"),
        custom=pn.cfgmod.clean_custom([{
            "name": "door", "title": "door", "when": "true",
            "repeat": "job", "contents":
            "{% if event.message != 'go' %}{% set send = false %}"
            "{% endif %}hi"}]))
    c.rows["custom_door"] = ("none", [pn.Destination(
        "ntfy", tp.FakeService(log, "ntfy"), False)])
    cu = c.settings["custom"][0]
    await c._send_custom(cu, "console", values={"message": "not yet"})
    check("nothing sent, and once per print job isn't used up",
          not log and c._custom_due(cu), (len(log), c._custom_due(cu)))
    await c._send_custom(cu, "console", values={"message": "go"})
    check("the one it does send counts", len(log) == 1
          and not c._custom_due(cu), (len(log), c._custom_due(cu)))


async def test_update_pressed_twice():
    print("Update pressed twice on a printer")
    from pushraker import selfupdate
    server, c, log = mk([])
    runs = []
    was = (selfupdate.pip_install, selfupdate.method, selfupdate.check,
           selfupdate.newer, c._on_printer)

    async def pip(version):
        runs.append(version)
        await parts.pause(.3)

    async def newest():
        return {"latest": "99.0.0"}
    selfupdate.pip_install, selfupdate.method = pip, lambda: "pip"
    selfupdate.check, selfupdate.newer = newest, lambda v: True
    c._on_printer = True
    try:
        async def press():
            try:
                await c._ep_selfupdate(tp.WebRequest(
                    "POST", {"action": "update"}))
                return 200
            except Exception as e:
                return getattr(e, "status_code", 0)
        got = await asyncio.gather(press(), press())
    finally:
        (selfupdate.pip_install, selfupdate.method, selfupdate.check,
         selfupdate.newer, c._on_printer) = was
        pn.PushNotifications._updating = False
    check("one update runs, the other is told so", len(runs) == 1
          and sorted(got) == [200, 409], (runs, got))


async def test_filament_colour_after_the_print():
    print("A filament loaded after a print")
    if pn.images is None:
        return
    server, c, log = mk([])
    red = {"filament_color_rgba": ["FF0000FF"], "filament_color_multi": [
        {"colors": ["FF0000"]}]}
    blue = {"filament_color_rgba": ["0000FFFF"], "filament_color_multi": [
        {"colors": ["0000FF"]}]}
    c._job_ptc = dict(red)
    c._job_active = True
    c._status["print_task_config"] = dict(blue)
    during = c._spool_colour(None, 0)
    c._job_active = False
    after = c._spool_colour(None, 0)
    check("drawn in its own colour, not the last print's",
          during == (255, 0, 0) and after == (0, 0, 255), (during, after))


async def test_harness_chosen_quietly():
    print("A harness chosen on Pushraker > Printer")
    server, c, log = mk(["klipper_restart"])
    await server.handlers["server:klippy_ready"]()
    await parts.pause(.2)
    log.clear()
    job = {"lines": []}
    await c._pf_apply("", job)
    await parts.pause(.3)
    check("no Firmware restarted for it", not log and job.get("done"),
          (titles(log), job.get("error")))


def test_registry_lock():
    print("A harness download that can't get through")
    import threading
    from pushraker import extensions as ex
    folder = tempfile.mkdtemp(prefix="reg_", dir=tp.WORK)
    calls = []

    def opener(url, timeout=0):
        calls.append(url)
        time.sleep(.6)
        raise OSError("timed out")
    reg = ex.Registry(folder, dev=False, opener=opener)
    some = next(i for i, e in reg.catalog.items()
                if e.get("kind") == "harness" and e.get("files")
                and not ex.is_connector(i))
    threads = [threading.Thread(target=reg.ensure, args=([], True, None,
                                                         [some]))
               for _ in range(4)]
    t0 = time.monotonic()
    for t in threads:
        t.start()
    time.sleep(.15)
    t1 = time.monotonic()
    reg.hardware_new("printer-1", ["afc"])
    reg.configure(folder)
    waited = time.monotonic() - t1
    check("meanwhile nothing else of the registry waits for it",
          waited < .3, waited)
    for t in threads:
        t.join(20)
    took = time.monotonic() - t0
    one = len(calls)
    check("four printers wanting it: asked for once, not one after another",
          not any(t.is_alive() for t in threads) and took < one * .6 + 1.,
          (took, one))
    # ...and a download that works is used by all of them
    good = {}

    class Body:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            return self.data

    src = os.path.join(os.path.dirname(HERE), "harnesses", some)

    def serve(url, timeout=0):
        calls.append(url)
        time.sleep(.05)
        with open(os.path.join(src, url.split(f"/{some}/", 1)[1]),
                  "rb") as f:
            return Body(f.read())
    reg.opener = serve
    reg._dl_failed.clear()
    del calls[:]
    threads = [threading.Thread(target=lambda: good.setdefault(
        threading.get_ident(), reg.ensure([], True, None, [some])))
        for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    files = len(reg.catalog[some]["files"])
    # (each of the three is told that it is here now, and is picked again)
    check("downloaded once for three printers, and installed",
          reg.installed(some) and len(calls) == files
          and sorted(map(len, good.values())) == [1, 1, 1],
          (len(calls), files, list(good.values())))


async def test_save_doesnt_wait_for_klipper():
    print("Save & Apply while Klipper is in a long command")
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="hooks_", dir=tp.WORK)
    server = tp.Server()
    c = pn.PushNotifications(tp.Config(server, dict(
        name="A", config_dir=d, data_dir=d)))
    await server.handlers["server:klippy_ready"]()
    await parts.pause(.2)
    held = asyncio.Event()
    started = []

    async def hooks():
        started.append(1)
        await held.wait()
    c._push_hooks = hooks
    view = dict(await c._ep_config(tp.WebRequest("GET")))
    view.pop("meta", None)
    try:
        await asyncio.wait_for(c._ep_config(tp.WebRequest(
            "POST", dict(view, name="Renamed"))), 5)
        ok = True
    except asyncio.TimeoutError:
        ok = False
    await asyncio.sleep(.05)
    check("the save answers; the print hooks are told behind it",
          ok and started and c.settings["name"] == "Renamed",
          (ok, started))
    held.set()


async def harness_raising(method):
    """A print's notifications with one of the harness's methods raising:
    (titles sent, Pushraker errors sent)."""
    tp.reset_world()
    log, errors = [], []
    svc = tp.FakeService(log, "ntfy")
    rows = {r: [("ntfy", svc, False)] for r in (
        "started", "paused", "resumed", "progress_50", "complete")}
    rows["pushraker_error"] = [("telegram", tp.FakeService(
        errors, "telegram"), False)]
    server, c = tp.make({}, rows)
    c.rows = {r: ("none", d) for r, (_i, d) in c.rows.items()}
    cls = type(c.printer)

    class Harness(cls):
        pass

    def boom(*a, **k):
        raise KeyError("layer_info")
    setattr(Harness, method, boom)
    real = pn.printers.detect
    pn.printers.detect = lambda *a, **k: Harness(a[0])
    pn._HARNESS_FAILED.clear()
    # (Pushraker errors come from what is logged)
    quiet = logging.root.manager.disable
    logging.disable(logging.WARNING)
    try:
        await server.handlers["server:klippy_ready"]()
        await parts.pause(.2)
        log.clear()
        await tp.start_job(server)
        await parts.pause(.4)
        await c._on_status_update({
            "virtual_sdcard": {"file_position": 6500, "progress": .55},
            "print_stats": {"print_duration": 1200}}, 0.)
        await parts.pause(.3)
        await pause(server, c, "paused")
        await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .4)
        await pause(server, c, "printing")
        await parts.pause(.3)
        await job(server, JobEvent.COMPLETE, "complete")
        await parts.pause(1.)
    finally:
        pn.printers.detect = real
        logging.disable(quiet)
    return titles(log), errors


async def test_harness_method_raises():
    print("A harness method that raises")
    for method in ("adjust_status", "runout_sensors", "chamber_heaters",
                   "model", "left_seconds", "pause_reason"):
        got, errors = await harness_raising(method)
        check(f"{method}: started, 50 %, paused, resumed and complete all "
              "arrive", len(got) == 5, got)
        if method != "left_seconds":    # (its caller says so itself)
            check("...and Pushraker errors says so, once", len(errors) == 1
                  and method in errors[0]["body"],
                  [e["body"] for e in errors])


async def main():
    for t in [v for k, v in globals().items() if k.startswith("test_")
              and callable(v)]:
        if not parts.wanted(t.__name__):
            continue
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 60)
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
