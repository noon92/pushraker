#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Maintenance reminders (pushraker/maintenance.py): the count of print
hours against a made-up printer whose true print time is known, and the
component's part (when it tells, Done, Undo, backups, the button).

  python3 tests/test_maintenance.py
"""

import asyncio
import json
import os
import random
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
os.environ["PUSHRAKER_PARITY"] = "1"
import test_pushraker as tp  # noqa: E402
from pushraker import maintenance as mt  # noqa: E402
from pushraker import settings as st  # noqa: E402

pn = tp.pn
JobEvent = tp.JobEvent
_passes = _failures = 0
WORK = tempfile.mkdtemp(prefix="maint_")


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


class Clock:
    """Stands in for the time module in maintenance.py."""

    def __init__(self):
        self.now, self.mono = 1.8e9, 1000.

    def time(self):
        return self.now

    def monotonic(self):
        return self.mono

    def go(self, s):
        self.now += s
        self.mono += s


class Printer:
    """A Klipper printer: what it really printed, its print_stats and its
    job history as Moonraker keeps it."""

    def __init__(self, clock):
        self.clock, self.true = clock, 0.
        self.history, self.job, self.n = [], None, 0
        self.stats = {"state": "standby", "filename": "", "pd": 0.}

    def go(self, s, paused=False):
        self.clock.go(s)
        if self.job and not paused:
            self.true += s
            self.stats["pd"] += s

    def start(self, file="a.gcode", pd=0.):
        self.stats = {"state": "printing", "filename": file, "pd": pd}
        self.n += 1
        self.job = {"job_id": "%06X" % self.n, "filename": file,
                    "status": "in_progress", "print_duration": 0.,
                    "start_time": self.clock.now, "end_time": None}
        self.history.append(self.job)

    def end(self, status="completed"):
        self.job.update(status=status, end_time=self.clock.now,
                        print_duration=self.stats["pd"])
        self.stats["state"] = "complete"
        self.job = None

    def since(self, floor):
        return [dict(j) for j in self.history
                if floor is None or j["start_time"] > floor]

    def now(self):
        return (self.stats["filename"], self.stats["pd"],
                self.stats["state"] in ("printing", "paused"))


GREASE = {"id": "grease01", "name": "Grease", "every": 300, "used": 0}
FANS = {"id": "fans0001", "name": "Fans", "every": 900, "used": 0}


def world(name="c.json"):
    clock = Clock()
    mt.time = clock
    path = os.path.join(WORK, name)
    for x in ("", ".last", ".unread"):
        if os.path.exists(path + x):
            os.remove(path + x)
    return clock, Printer(clock), path


def look(c, p):
    c.past(p.since(c.floor), *p.now())
    c.live(*p.now())


def hours(c):
    return round(c.total / 3600., 2)


def run_count_tests():
    print("The count of print hours")
    clock, p, path = world()
    p.start("old.gcode")
    p.go(50 * 3600)
    p.end()
    c = mt.Counter(path)
    c.follow([GREASE], *p.now())
    look(c, p)
    check("what was printed before the first reminder isn't counted",
          c.total == 0 and c.count(GREASE) == 0, c.total)
    p.go(60)
    p.start()
    c.begin(*p.now()[:2])
    for _ in range(120):
        p.go(60)
        c.live(*p.now())
    check("a print is counted while it runs", hours(c) == 2., hours(c))
    for _ in range(60):
        p.go(60, paused=True)
        c.live(*p.now())
    check("...not while it's paused", hours(c) == 2., hours(c))
    p.go(30)
    p.end("cancelled")
    look(c, p)
    look(c, p)
    check("a cancelled print's time counts, once",
          abs(c.total - 7230) < 1, c.total)

    # Pushraker off while two prints run, one of them the same file
    c.save()
    for t in (3, 5):
        p.go(600)
        p.start()
        p.go(t * 3600)
        p.end()
    p.go(9999)
    c = mt.Counter(path)
    look(c, p)
    check("prints made while Pushraker wasn't running: from the job history",
          abs(c.total - 7230 - 8 * 3600) < 1, hours(c))
    was = c.total
    p.history.clear()
    look(c, p)
    check("the history cleared: nothing changes", c.total == was)
    p.start("b.gcode")
    c.begin(*p.now()[:2])
    p.go(3600)
    c.live(*p.now())
    p.end()
    look(c, p)
    check("...and counting goes on", abs(c.total - was - 3600) < 1,
          c.total - was)

    # Restarted in the middle of a print, away for a part of it
    was = c.total
    p.start("c.gcode")
    c.begin(*p.now()[:2])
    look(c, p)
    p.go(3600)
    c.live(*p.now())
    c.save()
    p.go(7200)
    c = mt.Counter(path)
    look(c, p)
    check("restarted during a print: the part in between is counted",
          abs(c.total - was - 3 * 3600) < 1, (c.total - was) / 3600)
    # Moonraker restarted under it: its history says interrupted
    p.job.update(status="server_exit", print_duration=5000.,
                 end_time=clock.now)
    p.go(600)
    c.save()
    c = mt.Counter(path)
    look(c, p)
    p.go(3000)
    c.live(*p.now())
    p.stats["state"], p.job = "complete", None
    look(c, p)
    check("...Moonraker restarted under it: once, though its history calls "
          "it interrupted", abs(c.total - was - 4 * 3600) < 1,
          (c.total - was) / 3600)

    # A print resumed after a power cut says the hours from before it
    was = c.total
    p.go(60)
    p.start("d.gcode")
    c.begin(*p.now()[:2])
    p.go(5 * 3600)
    c.live(*p.now())
    c.save()
    p.history[-1].update(status="interrupted", end_time=clock.now)
    p.job = None
    p.stats = {"state": "standby", "filename": "", "pd": 0.}
    p.go(8 * 3600)
    c = mt.Counter(path)
    look(c, p)
    p.start("d.gcode", pd=5 * 3600 - 300)
    c.begin(*p.now()[:2])
    look(c, p)
    p.go(3600)
    c.live(*p.now())
    p.end()
    look(c, p)
    check("a print resumed after a power cut: its first hours aren't "
          "counted twice", abs(c.total - was - 6 * 3600) < 1,
          (c.total - was) / 3600)

    was = c.total
    c.live("d.gcode", 9e9, True)
    check("a wrong value from the printer can't make it jump",
          c.total - was <= 10, c.total - was)
    c.live("d.gcode", None, True)
    c.live("d.gcode", "x", True)
    c.live("d.gcode", float("nan"), True)
    c.live("d.gcode", -5, True)
    check("...nor bring it down", c.total >= was)
    check("a job from years ahead doesn't hold up the ones after it",
          (p.history.append({"status": "completed", "filename": "z",
                             "start_time": clock.now + 9e8,
                             "end_time": clock.now + 9e8,
                             "print_duration": 9e8}),
           look(c, p), c.floor < clock.now)[-1], c.floor)

    # A printer without a history or a print time of its own: no more than
    # was left when it was last seen
    clock, p, path = world()
    c = mt.Counter(path)
    c.follow([GREASE])
    c.begin("x", 0)
    clock.go(3600)
    c.live("x", 3600, True)
    clock.go(36000)
    c.live("x", 39600, False, 600)
    check("away for a print's end: no more than it had left",
          c.total <= 4200 + 5, c.total)


def run_clock_tests():
    print("A printer that starts with its clock behind")
    for days in (400, 5):
        clock, p, path = world()
        for _ in range(200):
            p.go(20 * 3600)
            p.start()
            p.go(4 * 3600)
            p.end()
        p.go(3600)
        c = mt.Counter(path)
        c.follow([GREASE], *p.now())
        look(c, p)
        c.save()
        clock.now -= days * 86400
        c = mt.Counter(path)
        c.follow([GREASE])
        look(c, p)
        clock.go(60)
        check(f"{days} days behind: nothing is taken for new, to be asked "
              "again", c.total == 0 and c.clock_behind()
              and not c.past(p.since(c.floor), *p.now()), c.total)
        # ...a print made meanwhile, then the network sets the clock
        p.start("b.gcode")
        c.begin(*p.now()[:2])
        p.go(3600)
        c.live(*p.now())
        p.end()
        look(c, p)
        clock.now += days * 86400
        look(c, p)
        look(c, p)
        check("...the clock right again: only what was printed since",
              abs(c.total - 3600) < 1, hours(c))
        p.go(60)
        p.start("c.gcode")
        p.go(7200)
        p.end()
        look(c, p)
        check("...and the history counts on", abs(c.total - 3 * 3600) < 1,
              hours(c))
    # The first reminder added while the clock is behind
    clock, p, path = world()
    for _ in range(3):
        p.start()
        p.go(4 * 3600)
        p.end()
    clock.now -= 30 * 86400
    c = mt.Counter(path)
    c.follow([GREASE])
    look(c, p)
    clock.now += 30 * 86400
    look(c, p)
    look(c, p)
    check("the first reminder added then: from 0", c.total == 0, hours(c))
    # One job from when the clock was ahead, the clock right since
    p.go(3600)
    c.floor = clock.now + 9e8
    p.go(3 * 86400)
    p.start()
    p.go(3600)
    p.end()
    look(c, p)
    look(c, p)
    check("a job from years ahead: what came after the last look counts, "
          "nothing older", abs(c.total - 3600) < 1, hours(c))


def run_file_tests():
    print("The file of the counts")
    import builtins
    import errno
    clock, p, path = world()
    c = mt.Counter(path)
    c.follow([GREASE])
    c.total = 290 * 3600.
    c.save()
    real = builtins.open

    def full(f, *a, **k):
        if f == path and not (a and "w" in a[0]):
            raise OSError(errno.EMFILE, "Too many open files")
        return real(f, *a, **k)
    builtins.open = full
    try:
        c = mt.Counter(path)
        c.follow([GREASE])
        c.save()
        check("can't be read at a start: nothing is counted, told or "
              "written", not c.on and not c.to_tell([GREASE])
              and not c.done("grease01") and not c.again())
    finally:
        builtins.open = real
    with open(path) as f:
        check("...the file is as it was", json.load(f)["total"]
              == 290 * 3600.)
    check("...read again as soon as it can be", c.again()
          and c.count(GREASE) == 290 and c.on and not c.again())
    for how in ("", "cut"):
        clock, p, path = world()
        c = mt.Counter(path)
        c.follow([GREASE])
        look(c, p)
        c.total = 290 * 3600.
        c.save()
        for _ in range(3):
            p.go(1800)
            p.start()
            c.begin(*p.now()[:2])
            p.go(3600)
            c.live(*p.now())
            c.save()
            p.end()
            look(c, p)
            c.save()
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(how and text[:len(text) // 2])
        c = mt.Counter(path)
        c.follow([GREASE])
        look(c, p)
        check(f"{'cut short' if how else 'empty'} after a power cut: the "
              "counts from before, and the prints since from the history",
              c.count(GREASE) == 293 and abs(c.total - 293 * 3600) < 1,
              hours(c))
        check("...the damaged one is kept beside it",
              os.path.exists(path + ".unread"))
        clock.go(5)
        c.save()
        clock.go(5)
        c.total += 60
        c.save()
        with open(path + ".last") as f:
            check("...and the copy it came from isn't replaced by one "
                  "written just now", json.load(f)["total"] < 293 * 3600)


def run_random_tests():
    print("Made-up weeks: the count against what was really printed")
    worst, down, over = 0., [], []
    for seed in range(400):
        rnd = random.Random(seed)
        clock, p, path = world("r.json")
        c = mt.Counter(path)
        c.follow([GREASE], *p.now())
        look(c, p)
        c.save()
        up, last = True, 0.
        for _ in range(60):
            what = rnd.random()
            if p.job is None and what < .5:
                p.go(rnd.randint(1, 4000))
                p.start(rnd.choice("ab"))
                if up:
                    c.begin(*p.now()[:2])
                    c.save()
                    if rnd.random() < .8:
                        look(c, p)
            elif p.job is not None and what < .3:
                p.go(rnd.randint(0, 60))
                p.end(rnd.choice(("completed", "cancelled", "error")))
                if up:
                    c.live(*p.now())
                    c.save()
                    if rnd.random() < .7:
                        look(c, p)
            elif what < .4:
                if up:
                    if rnd.random() < .5:
                        c.save()
                    up = False
                else:
                    up = True
                    c = mt.Counter(path)
                    look(c, p)
                    c.save()
            else:
                s, stop = rnd.randint(60, 9000), rnd.random() < .2
                if up:
                    for _ in range(s // 60):
                        p.go(60, stop)
                        c.live(*p.now())
                        if c.save_due():
                            c.save()
                else:
                    p.go(s, stop)
            if c.total < last - 601:        # (what wasn't saved yet)
                down.append((seed, last, c.total))
            last = c.total
        if not up:
            c = mt.Counter(path)
        look(c, p)
        if p.job is not None:
            p.go(5)
            p.end()
        look(c, p)
        if c.total > p.true + 60:
            over.append((seed, c.total, p.true))
        worst = max(worst, p.true - c.total)
    check("never more than was printed", not over, over[:3])
    check("never less than before", not down, down[:3])
    check("no print lost", worst < 60, worst)


def run_reminder_tests():
    print("The reminders")
    clock, p, path = world()
    c = mt.Counter(path)
    late = dict(GREASE, id="late0001", used=120)
    both = [GREASE, late]
    c.follow(both)
    check("a count restored from a backup goes on from there",
          (c.count(GREASE), c.count(late)) == (0, 120))
    clock.go(400 * 86400)
    check("only prints count, not the time that passes",
          (c.count(GREASE), c.count(late)) == (0, 120))
    c.total += 180 * 3600
    check("due: told once", c.to_tell(both) == [late]
          and (c.told([late]), c.to_tell(both))[1] == [])
    clock.go(60 * 86400)
    c.total += 3600
    c.save()
    c = mt.Counter(path)
    c.follow(both)
    check("...not again after a restart, however late",
          c.to_tell(both) == [] and c.due(late))
    more = dict(late, every=320)
    c.follow([GREASE, more])
    c.total += 19 * 3600
    check("told, then given more hours: told again once those are printed",
          c.to_tell([more]) == [more], c.marks)
    c.told([more])
    c.done("late0001")
    check("Done: its count starts over, the others' go on",
          (c.count(late), c.count(GREASE)) == (0, 200))
    c.total += 3600
    c.save()
    c = mt.Counter(path)
    c.undo("late0001")
    check("Undo, after a restart too: the count from before, with what was "
          "printed since", c.count(late) == 321, c.count(late))
    check("...once", not c.undo("late0001") and c.count(late) == 321)
    check("...and it was told already", c.to_tell([late]) == [])
    c.done("late0001")
    c.done("late0001")
    c.undo("late0001")
    check("Done pressed twice: Undo still brings back the count",
          c.count(late) == 321, c.count(late))
    c.done("late0001")
    c.total += 300 * 3600
    check("due again after Done: told again", c.to_tell([late]) == [late])
    n = c.count(GREASE)
    c.follow([])
    c.follow([GREASE])
    check("a list that was gone for a moment (a mistake in the file): the "
          "count is still there", c.count(GREASE) == n)
    c.save()
    os.remove(path + ".last")
    with open(path, "w") as f:
        f.write("{broken")
    check("a damaged file: starts, with the count it was added with",
          mt.Counter(path).count(late) == 120)


def run_repeat_tests():
    print("Told again: every so many days")
    import datetime
    tz = datetime.timezone.utc

    def world_due(*items, at=14, minute=0):
        clock, _p, path = world()
        clock.now = datetime.datetime(2026, 5, 4, at, minute,
                                      tzinfo=tz).timestamp()
        c = mt.Counter(path)
        c.follow(list(items))
        c.total = 1000 * 3600.
        return clock, c, path

    def told(clock, c, items, days, times, hours, step=.25):
        """When each goes out (day, hour), looking all the time."""
        out, start = [], clock.now
        while clock.now < start + hours * 3600:
            got = c.to_tell(items)
            if got or c.to_repeat(items, days, times, tz):
                ids = {i["id"] for i in got + c.to_repeat(
                    items, days, times, tz, True)}
                got = [i for i in items if i["id"] in ids]
                c.told(got)
                at = datetime.datetime.fromtimestamp(clock.now, tz)
                out.append((at.day, at.hour + at.minute / 60,
                            "+".join(i["name"] for i in got)))
            clock.go(step * 3600)
        return out
    clock, c, path = world_due(GREASE)
    check("never: once", told(clock, c, [GREASE], 0, 0, 24 * 30)
          == [(4, 14, "Grease")])
    clock, c, path = world_due(GREASE)
    check("every 2 days, 3 times: at the same time of day, then no more",
          told(clock, c, [GREASE], 2, 3, 24 * 30)
          == [(4 + 2 * n, 14, "Grease") for n in range(4)])
    clock, c, path = world_due(GREASE)
    check("every day until done", told(clock, c, [GREASE], 1, 0, 24 * 10)
          == [(4 + n, 14, "Grease") for n in range(10)])
    # Started again in between: the count and the day go on
    clock, c, path = world_due(GREASE)
    told(clock, c, [GREASE], 2, 3, 24 * 3)
    c.save()
    c = mt.Counter(path)
    c.follow([GREASE])
    check("...Pushraker started again: goes on where it was", told(
        clock, c, [GREASE], 2, 3, 24 * 30)
        == [(8, 14, "Grease"), (10, 14, "Grease")])
    c.done("grease01")
    check("Done: no more, and its count starts over", told(
        clock, c, [GREASE], 1, 0, 24 * 5) == [] and
        c.marks["grease01"]["times"] == 0)
    c.total += 300 * 3600
    check("...due again: told, and repeated from the start", len(told(
        clock, c, [GREASE], 1, 2, 24 * 9)) == 3)
    # Off for 9 days: once when it is back, then at its time again
    clock, c, path = world_due(GREASE)
    told(clock, c, [GREASE], 1, 0, 1)
    clock.go(9 * 86400 + 5 * 3600)
    got = told(clock, c, [GREASE], 1, 0, 24 * 2)
    check("off for days: once when it is back, then at the usual time",
          got == [(13, 20, "Grease"), (14, 14, "Grease"),
                  (15, 14, "Grease")], got)
    # Late in the night, its time of day just after midnight
    clock, c, path = world_due(GREASE, at=0, minute=15)
    told(clock, c, [GREASE], 1, 0, 1)
    clock.go(86400 + 22.5 * 3600)
    got = told(clock, c, [GREASE], 1, 0, 24)
    check("one that came late: not again minutes later", got ==
          [(5, 23.75, "Grease")], got)
    # An interval that makes it no longer due, a job removed
    clock, c, path = world_due(GREASE)
    told(clock, c, [GREASE], 1, 0, 24)
    more = dict(GREASE, every=2000)
    c.follow([more])
    check("given more hours: no more repeats", told(
        clock, c, [more], 1, 0, 24 * 5) == []
        and not c.marks["grease01"]["times"])
    # Two jobs
    two = [GREASE, dict(FANS, every=1005)]
    clock, c, path = world_due(*two, at=10)
    first = told(clock, c, two, 1, 2, 5)
    c.total += 5 * 3600
    got = first + told(clock, c, two, 1, 2, 24 * 5)
    check("two jobs: one notification a day names both, each has its own "
          "count of repeats", got == [
              (4, 10, "Grease"), (4, 15, "Fans"), (5, 10, "Grease+Fans"),
              (6, 10, "Grease+Fans")], got)
    clock, c, path = world_due(*two, at=10)
    told(clock, c, two, 1, 0, 5)
    c.total += 5 * 3600
    told(clock, c, two, 1, 0, 24)
    c.done("grease01")
    got = told(clock, c, two, 1, 0, 24 * 2 + 1)
    check("...one of them done: the other goes on, at its own time",
          got == [(6, 15, "Fans"), (7, 15, "Fans")], got)
    # The clock
    for days in (400, -400):
        clock, c, path = world_due(GREASE)
        told(clock, c, [GREASE], 1, 0, 1)
        clock.now += days * 86400
        got = told(clock, c, [GREASE], 1, 0, 24 * 5)
        check(f"the clock jumps {days} days: at most one a day",
              4 <= len(got) <= 6, got)
    clock, c, path = world_due(GREASE)
    c.floor = c.looked = clock.now
    clock.now -= 30 * 86400         # (a printer without a battery clock)
    told(clock, c, [GREASE], 1, 0, .25)
    clock.now += 30 * 86400
    got = told(clock, c, [GREASE], 1, 0, 23)
    check("first told before the clock was set: not again as soon as it is",
          got == [], got)
    check("...the next day", len(told(clock, c, [GREASE], 1, 0, 3)) == 1)
    # The file: from before the repeats, and read by a version from then
    clock, c, path = world_due(GREASE)
    c.told([GREASE])
    c.save()
    with open(path) as f:
        d = json.load(f)
    old = d["marks"]["grease01"]
    check("the file has what an older version reads, as it was",
          old["told"] == clock.now and old["done"] == 0
          and old["undo"] is None and "from" in old, old)
    del old["first"], old["times"]
    with open(path, "w") as f:
        json.dump(d, f)
    c = mt.Counter(path)
    c.follow([GREASE])
    check("a file from an older version: told once, then",
          c.to_tell([GREASE]) == [] and told(
              clock, c, [GREASE], 2, 1, 24 * 9) == [(6, 14, "Grease")])


async def run_repeat_component_tests():
    print("Told again: the notification")
    import datetime
    import time as real

    class Both(Clock):
        """The clock for component.py: only what it reads."""

        def __getattr__(self, name):
            return getattr(real, name)
    clock = Both()
    clock.now = datetime.datetime(2026, 5, 4, 14,
                                  tzinfo=datetime.timezone.utc).timestamp()
    tp.reset_world()
    log, log2 = [], []
    server, c = tp.make({}, {"maintenance": [
        ("ntfy", tp.FakeService(log, "ntfy"), False),
        ("mail", tp.FakeService(log2, "mail"), False)]})
    server.client = Client()
    c.rows["maintenance"] = ("none", [d._replace(name=n) for d, n in zip(
        c.rows["maintenance"][1], ("phone", "desk"))])
    tp.STATE["print_stats"] = tp.ps("standby", "")
    await server.handlers["server:klippy_ready"]()
    task = [t for t in asyncio.all_tasks()
            if "_maint_watch" in repr(t.get_coro())]
    for t in task:
        t.cancel()          # (looked at by hand)
    for x in ("", ".last"):
        if os.path.exists(c._maint.path + x):
            os.remove(c._maint.path + x)
    mt.time = pn.time = clock
    pn.MAINT_GAP = 600.
    try:
        c._maint = mt.Counter(c._maint.path)
        c._end_look, c._job_ended = False, -1e9
        c.tz = datetime.timezone.utc
        late = dict(FANS, used=900)
        c.settings = dict(
            c.settings or st.defaults("U1"),
            reminders=[dict(GREASE, used=300), late],
            maintenance_repeat_days=2, maintenance_repeat_times=2,
            templates={"maintenance": {"contents":
                "{% if event.repeat %}{{ event.repeat.number }} "
                "{{ event.repeat.waiting }} {{ event.repeat.last }}"
                "{% else %}new{% endif %}"
                "{% for t in event.tasks %} {{ t.name }} {{ t.repeats }}"
                "{% endfor %}"}})
        c._maint_follow()
        c._print_end_keep(clock.now - 7200)
        quiet = set()
        c._dnd = lambda rid, d, prio, event: (
            "off" if d.name in quiet else "", "")

        def state(s):
            tp.STATE["print_stats"] = tp.ps(s, "x.gcode")
            c._status["print_stats"].update(tp.STATE["print_stats"])

        async def hours(n, step=60):
            """What is sent in the next hours: (hour, text) at each."""
            was, was2, out = len(log), len(log2), []
            for _ in range(int(n * 3600 / step)):
                await c._maint_check()
                at = datetime.datetime.fromtimestamp(
                    clock.now, datetime.timezone.utc)
                for box, seen, who in ((log, was, "phone"),
                                       (log2, was2, "desk")):
                    out += [(at.day, at.hour, at.minute, who, m["body"])
                            for m in box[seen:]]
                was, was2 = len(log), len(log2)
                clock.go(step)
            return out
        got = await hours(1)
        check("the first time: to both, not a repeat", [x[3:] for x in got]
              == [("phone", "new Grease 0 Fans 0"),
                  ("desk", "new Grease 0 Fans 0")], got)
        got = await hours(46, 600)
        check("nothing until two days have passed", got == [], got)
        # The time comes during a print: 10 minutes after it
        state("printing")
        c._print_end_keep(0.)
        got = await hours(3)
        state("complete")
        c._print_end_keep(clock.now)
        got += await hours(1)
        check("its time comes during a print: 10 minutes after the print",
              [x[:4] for x in got] == [(6, 16, 10, "phone"),
                                       (6, 16, 10, "desk")], got)
        check("...event.repeat says which, since when, and each job's",
              got and got[0][4].startswith("1 50h 10m ")
              and got[0][4].endswith(" Grease 1 Fans 1"), got)
        c._maint.done("fans0001")
        # Do not disturb: one destination, then every one
        quiet.add("desk")
        await hours(44, 600)
        got = await hours(3)
        check("Do not disturb at one: the other gets it, on time",
              [x[:4] for x in got] == [(8, 14, 0, "phone")]
              and got[0][4].endswith(" Grease 2"), got)
        quiet.clear()
        got = await hours(1)
        check("...that one once its Do not disturb is over, the same one",
              [x[3] for x in got] == ["desk"]
              and got[0][4].startswith("2 ") and got[0][4].endswith(
                  " Grease 2"), got)
        got = await hours(24 * 6, 1200)
        check("2 times: no more", got == [], got)
        c.settings["maintenance_repeat_times"] = 0
        quiet.update(("phone", "desk"))
        n = c._maint.marks["grease01"]["times"]
        got = await hours(24 * 5, 1200)
        check("until done, Do not disturb at both: waits, not counted",
              got == [] and c._maint.marks["grease01"]["times"] == n, got)
        quiet.clear()
        got = await hours(5)
        check("...then once to each, however long it was", sorted(
            x[3] for x in got) == ["desk", "phone"], got)
        # Held back at both the first time, and long enough for a repeat
        quiet.update(("phone", "desk"))
        c._maint.done("grease01")
        c._maint.total += 300 * 3600
        got = await hours(24 * 5, 1200)
        quiet.clear()
        got += await hours(5)
        check("the first one held back past the day of its repeat: once to "
              "each", sorted(x[3] for x in got) == ["desk", "phone"], got)
        # Stop reminding
        sent = []
        pages = c._own_pages
        c._own_pages = lambda e: sent.append(e.get("_stop")) or pages(e)

        async def press(key, on=True):
            try:
                return await c._ep_mute_press(tp.WebRequest(
                    "POST", {"key": key, "stop": on}))
            except Exception as e:
                return getattr(e, "status_code", repr(e))
        c._maint.done("grease01")
        c._maint.total += 300 * 3600
        await hours(24 * 3, 1200)
        key = sent[0] if sent else ""
        check("the first one and its repeat have one key", len(key) == 32
              and set(sent) == {key} and len(sent) >= 2, sent)
        html = await c._ep_mute_page(tp.WebRequest("GET", {"k": key}),
                                     kind="stop")
        check("its page names the job", 'id="go"' in html and "Grease" in html
              and not c._maint.marks["grease01"]["stopped"], html[-300:])
        check("the button stops the repeats", await press(key)
              == {"on": True} and await press("0" * 32) == 410)
        c._maint = mt.Counter(c._maint.path)
        c._maint_follow()
        got = await hours(24 * 5, 1200)
        check("...no more, after a restart too", got == [], got)
        c._maint.total += 700 * 3600        # (Fans, never told of it)
        c._maint.done("fans0001")
        c._maint.total += late["every"] * 3600
        got = await hours(24 * 3, 1200)
        check("another job that comes due is told, and repeated alone",
              len(got) >= 4 and all("Fans" in x[4] and "Grease" not in x[4]
                                    for x in got), got)
        c._maint.done("fans0001")
        await press(key, False)
        got = await hours(24 * 3, 1200)
        check("Remind me again: repeated again", got and all(
            "Grease" in x[4] for x in got), got)
        await press(key)
        c._maint.done("grease01")
        check("done: the link is over", await press(key) == 410)
        c._maint.total += 300 * 3600
        got = await hours(24 * 3, 1200)
        check("due again: told and repeated, the old link over",
              len(got) >= 4 and await press(key) == 410, got)
        c._own_pages = pages
        c.settings["maintenance_repeat_days"] = 0
        got = await hours(24 * 5, 1200)
        check("never again: no more", got == [], got)
    finally:
        mt.time = pn.time = real
        await c.close()


def run_repeat_settings_tests():
    print("Repeat in the settings")
    s = st.defaults("U1")
    check("never, unless chosen", (s["maintenance_repeat_days"],
                                   s["maintenance_repeat_times"]) == (0, 0))
    env = st.Env()
    for key, bad in (("maintenance_repeat_days", (-1, 366, "often", None)),
                     ("maintenance_repeat_times", (-1, 101, "x", None))):
        wrong = []
        for v in bad:
            try:
                st.validate({key: v}, s, env)
                wrong.append(v)
            except st.ConfigError as e:
                if e.field != key:
                    wrong.append((v, e.field))
        check(f"{key}: a wrong one is refused", not wrong, wrong)


def run_settings_tests():
    print("In the settings")
    good = st.clean_reminders([GREASE, FANS], True)
    check("kept as they are", good == [GREASE, FANS], good)

    def refused(**kw):
        try:
            st.clean_reminders([dict(GREASE, **kw)], True)
            return False
        except st.ConfigError as e:
            return e.field == "reminders"
    check("no name, a name too long, no number, 0, text: refused",
          all(refused(**k) for k in (
              {"name": " "}, {"name": "x" * 61}, {"every": None},
              {"every": 0}, {"every": "often"}, {"every": 1e999},
              {"used": -1}, {"every": 100001}, {"every": 2.5e6})))
    by_hand = [{"name": "Belts", "every": 500}, {"name": "", "every": 1}]
    one = st.clean_reminders(by_hand)
    check("typed into the file: the same id each time, a wrong one left out",
          one == st.clean_reminders(by_hand) and len(one) == 1
          and mt.RX_ID.fullmatch(one[0]["id"]), one)
    s = st.defaults("U1")
    s["reminders"] = good
    text = "".join(st.section_lines(s))
    import configparser
    cfg = configparser.RawConfigParser(strict=False)
    cfg.read_string(text)
    back = st.parse_section(cfg["pushraker"], st.defaults("U1"))
    check("in pushraker.conf and back", back["reminders"] == good,
          back["reminders"])
    check("none: no line in it", "reminders" not in "".join(
        st.section_lines(st.defaults("U1"))))
    check("Reset of the General settings empties the list",
          st.reset(s, st.defaults("U1"), ["general"])[0]["reminders"] == []
          and st.reset(s, st.defaults("U1"), ["stock"])[0]["reminders"]
          == good)


class Client:
    """The connection to Moonraker: its job history."""

    def __init__(self):
        self.jobs, self.asked, self.fail = [], [], None

    async def call(self, method, params=None):
        self.asked.append((method, params))
        if self.fail:
            raise self.fail
        jobs = [j for j in self.jobs
                if j["start_time"] > (params.get("since") or 0)]
        jobs.sort(key=lambda j: j["start_time"],
                  reverse=params.get("order") == "desc")
        return {"count": len(jobs), "jobs": jobs[:params["limit"]]}


async def run_gap_tests(c, log, gap):
    """Between prints: 10 minutes after one ended."""
    print("Between prints")
    check("10 minutes", gap == 600., gap)
    pn.MAINT_GAP = gap
    import time
    client = c.server.client

    async def look(due=True):
        """How many go out at this look."""
        if due:
            c._maint.marks["late0001"]["told"] = 0
        c._maint_not_before, n = 0., len(log)
        await c._maint_check()
        return len(log) - n

    def state(s, file="x.gcode"):
        tp.STATE["print_stats"] = tp.ps(s, file)
        c._status["print_stats"].update(tp.STATE["print_stats"])

    def ended(ago):
        c._print_end_keep(time.time() - ago, c._status["print_stats"])
        c._job_ended = -1e9
    for how in (JobEvent.COMPLETE, JobEvent.CANCELLED, JobEvent.ERROR):
        state("printing")
        await c._on_job_event(JobEvent.STARTED, {}, dict(
            tp.STATE["print_stats"]))
        got = [await look()]
        state("paused")
        got.append(await look())
        state({JobEvent.COMPLETE: "complete", JobEvent.ERROR: "error"}.get(
            how, "cancelled"))
        await c._on_job_event(how, tp.ps("printing", "x.gcode"), dict(
            tp.STATE["print_stats"]))
        got.append(await look())
        check(f"due during a print, or just after it ({how}): waits",
              got == [0, 0, 0] and 590 < await c._maint_wait_left() <= 600,
              got)
    await parts.pause(.3)
    ended(599)
    check("...9 minutes and 59 seconds after it, too, and looks again then",
          await look() == 0 and c._maint_in <= 1., c._maint_in)
    c._maint_in = pn.MAINT_EVERY
    ended(601)
    check("...sent after 10 minutes, once",
          (await look(), await look(False)) == (1, 0))
    check("due with no print for 10 minutes: at once", await look() == 1)
    c._job_ended = time.monotonic() - 60
    check("the clock set forward a minute after a print: still waits",
          await look() == 0)
    ended(-9000)
    check("the clock set back: 10 minutes from now, not hours",
          await look() == 0 and await c._maint_wait_left() <= 600)

    print("...when its end wasn't seen")
    now = time.time()

    async def left(jobs, kept, klipper=True):
        """Seconds left at the first look after a restart."""
        client.jobs, c._print_end = jobs, kept
        c._end_look, c._job_ended = True, -1e9
        c.printer.klipper = klipper
        try:
            return round(await c._maint_wait_left(), -1)
        finally:
            del c.printer.klipper

    def rec(i="0A", end=None, start=now - 4000, status="completed"):
        return {"job_id": i, "filename": "x.gcode", "status": status,
                "start_time": start, "end_time": end}

    def kept(at, i="0A", file="x.gcode"):
        return {"at": at, "file": file, "ids": {"job": i} if i else {}}
    state("complete")
    for name, want, got in (
            ("it ended 4 minutes ago by the job history", 360,
             await left([rec(end=now - 240)], kept(0.))),
            ("another one began and ended meanwhile", 360,
             await left([rec("0B", now - 240)], kept(now - 5000))),
            ("the one that was seen, the printer's clock ahead", 300,
             await left([rec(end=now + 3600)], kept(now - 300))),
            ("nobody knows when: from now", 600,
             await left([], kept(0.))),
            ("another was cut off, no end in the history: from now", 600,
             await left([rec("0B", start=now - 500, status="in_progress")],
                        kept(now - 5000))),
            ("Bambu Lab, the print that was seen", 300,
             await left([rec("000001", start=now)], {
                 "at": now - 300, "file": "x.gcode", "ids": {}}, False)),
            ("Bambu Lab, another print", 600,
             await left([rec("000001", start=now)], {
                 "at": now - 5000, "file": "y.gcode", "ids": {}}, False))):
        check(name, got == want, got)
    state("standby", "")
    got = await left([], None)
    check("a printer that never had a print: nothing to wait for",
          got <= 0, got)
    client.fail = RuntimeError("timed out")
    c._print_end, c._end_look = kept(now - 5000), True
    check("the job history doesn't answer: waits, and asks again",
          await look() == 0 and c._end_look is True)
    client.fail = None
    check("...then sent", await look() == 1)
    client.jobs = []
    state("complete")


async def run_component_tests():
    print("The notification")
    import time
    mt.time = time
    pn.MAINT_SETTLE = .05
    gap, pn.MAINT_GAP = pn.MAINT_GAP, 0.    # (that one: further on)
    tp.reset_world()
    log = []
    server, c = tp.make({}, {"maintenance": [
        ("ntfy", tp.FakeService(log, "ntfy"), False)]})
    server.client = Client()
    c.rows["maintenance"] = ("none", c.rows["maintenance"][1])
    tp.STATE["print_stats"] = tp.ps("standby", "")
    await server.handlers["server:klippy_ready"]()
    if os.path.exists(c._maint.path):
        os.remove(c._maint.path)
    c._maint = mt.Counter(c._maint.path)

    async def ep(method="GET", **args):
        return (await c._ep_maintenance(
            tp.WebRequest(method, args)))["maintenance"]
    c.settings = dict(c.settings or st.defaults("U1"), reminders=[])
    c._maint_follow()
    await c._maint_check()
    check("an empty list: nothing counted, asked, written or sent",
          not log and not server.client.asked
          and not os.path.exists(c._maint.path))
    late = dict(GREASE, id="late0001", name="Belts", used=299)
    c.settings["reminders"] = [dict(GREASE, used=300), late, FANS]
    ps = tp.ps("printing", "x.gcode", print_duration=100.)
    c._status["print_stats"].update(ps)
    c._maint_follow()
    await c._maint_check()
    check("due during a print: not told yet", not log)
    server.client.jobs = [{"start_time": time.time() - 5000,
                           "status": "in_progress", "filename": "x.gcode",
                           "print_duration": 0.}]
    c._maint.seen -= 4000
    done = tp.ps("complete", "x.gcode", print_duration=3750.)
    c._maint_job(JobEvent.COMPLETE, ps, done)
    c._status["print_stats"].update(done)
    await c._maint_check()
    check("...after it, in one notification, with the count",
          len(log) == 1 and log[0]["title"] == "🔧 U1 maintenance due"
          and log[0]["body"] == "Grease: 301 of 300 hours\n"
                                "Belts: 300 of 300 hours", log)
    bad = [x for x in pn.PARITY_LOG if x[0] == "maintenance"
           and x[1] != "ok"]
    check("...the default text says the same, in pieces too", not bad, bad)
    await c._maint_check()
    check("...once", len(log) == 1)
    # Pushraker started again: the same settings, the file as it was left
    c._maint = mt.Counter(c._maint.path)
    c._maint_look = True
    c._maint_follow()
    await c._maint_check()
    check("...not again when Pushraker starts again", len(log) == 1, log)
    c._ready_once = False
    seen = c._maint.seen
    await ep("POST", action="done", id="fans0001")
    check("Done before the printer was read: what it printed meanwhile is "
          "still to be counted", c._maint.seen == seen)
    c._ready_once = True

    before = await ep()
    for how in ("done", "undo"):
        try:
            await ep("GET", action=how, id="late0001")
        except Exception:
            pass
    check("a link that is only fetched counts as nothing",
          await ep() == before)
    r = await ep("POST", action="done", id="late0001")
    check("Done: at once, saved", r["late0001"]["count"] == 0
          and r["late0001"]["undo"] and not r["late0001"]["due"]
          and mt.Counter(c._maint.path).count(late) == 0, r)
    r = await ep("POST", action="undo", id="late0001")
    check("Undo", r["late0001"]["count"] == 300 and r["late0001"]["due"], r)
    for args in ({"action": "done", "id": "gone"}, {"action": "x"},
                 {"action": "undo", "id": "late0001"}):
        try:
            await ep("POST", **args)
            check(f"refused: {args}", False)
        except Exception as e:
            check(f"refused: {args}", getattr(e, "status_code", 0)
                  in (400, 404), e)

    # Not delivered: tried again later, not every minute
    c._maint.marks["late0001"]["told"] = 0
    n, dests = len(log), c.rows["maintenance"]
    c.rows["maintenance"] = ("none", [])
    ok = c._send

    async def nothing(*_a, **_k):
        n_sent.append(1)
        return False
    n_sent = []
    c._send = nothing
    await c._maint_check()
    await c._maint_check()
    check("not delivered: not tried again at once, and still to be told",
          len(n_sent) == 1 and not c._maint.marks["late0001"]["told"])
    c._send, c.rows["maintenance"] = ok, dests
    c._maint_not_before = 0
    await c._maint_check()
    check("...then sent", len(log) == n + 1, len(log) - n)

    # No job history on this printer: only what's seen, no errors
    server.client.fail = RuntimeError("Method not found")
    c._maint_look = True
    await c._maint_check()
    check("a printer without a job history: not asked for ever",
          c._maint_look is False)
    server.client.fail = RuntimeError("timed out")
    c._maint_look = True
    await c._maint_check()
    check("...one that didn't answer: asked again", c._maint_look is True)
    server.client.fail = None

    print("Pushraker started during a print")
    server.client.jobs = []
    known = dict(c._status["print_stats"])
    c._status["print_stats"].clear()        # (not read yet)
    c._maint.marks["late0001"]["told"], c._maint_look = 0, True
    c._maint_not_before = 0.
    asked, n = len(server.client.asked), len(log)
    real = tp.Klippy.query_objects

    async def nobody(*_a, **_k):
        return {}
    for what, state, query in (("printing", "printing", real),
                               ("paused", "paused", real),
                               ("no answer", "standby", nobody)):
        tp.STATE["print_stats"] = tp.ps(state, "x.gcode")
        tp.Klippy.query_objects = query
        try:
            await c._maint_check()
        finally:
            tp.Klippy.query_objects = real
        check(f"the print isn't read yet ({what}): not told, nothing "
              "counted", len(log) == n
              and len(server.client.asked) == asked, log[n:])
    # Known from before a lost connection, and a print began meanwhile
    c._status["print_stats"].update(known)
    tp.STATE["print_stats"] = tp.ps("printing", "x.gcode")
    await c._maint_check()
    check("a print began while the connection was lost: not told",
          len(log) == n, log[n:])
    tp.STATE["print_stats"] = tp.ps("complete", "x.gcode")
    await c._maint_check()
    check("...told after the print", len(log) == n + 1, log[n:])

    await run_gap_tests(c, log, gap)
    pn.MAINT_GAP = 0.

    print("Its button, backups")
    c.printer.maintenance_url = ""      # (the U1's: further on)
    ids = {"_ids": ["late0001"]}
    c.settings = dict(c.settings, printer_url="http://u1.home/x")
    items = c._maint_button(ids, {}, None)
    want = "http://u1.home/server/pushraker/page#maintenance=late0001"
    check("the third button opens the list, on the printer's own page",
          items and items[-1][0] == "maintenance" and items[-1][2] == want,
          items)
    check("...in the text's links too", ("Maintenance", want)
          in c._links("maintenance"), c._links("maintenance"))
    check("...not when the template chose the third",
          c._maint_button(ids, {"button3": "none"}, None) is None)
    c.settings = dict(c.settings, templates={
        "maintenance": {"buttons": ",,ui"}})
    check("...or its editor", c._maint_button(ids, {}, None) is None)
    c.settings = dict(c.settings, printer_url="", templates={})
    check("...nor without an address", c._maint_button(ids, {}, None)
          is None)

    print("The maker's page about maintenance")
    guide = ("guide", "Maintenance guide", "https://maker.example/care")
    camera = {"kind": "camera"}
    c.printer.maintenance_url = guide[2]
    c.settings = dict(c.settings, printer_url="http://u1.home",
                      live_camera="http://u1.home/cam", templates={},
                      buttons={"slots": [{"kind": "ui"}, camera,
                                         {"kind": "auto"}],
                               "fault": {"kind": "error"}})
    items = c._maint_button(ids, {}, None)
    check("the second button opens it, the third still the list",
          [x[0] for x in items] == ["ui", "guide", "maintenance"]
          and items[1] == guide, items)
    check("...in the text's links too", guide[1:] in c._links("maintenance"))
    c.printer.maintenance_url = ""
    items = c._maint_button(ids, {}, None)
    check("a harness without one: the buttons as they were",
          [x[0] for x in items] == ["ui", "camera", "maintenance"], items)
    c.printer.maintenance_url = "javascript:alert(1)"
    check("...nor for what isn't a web address", c.maintenance_url == "")
    c.printer.maintenance_url = guide[2]
    items = c._maint_button(ids, {"button2": "camera"}, None)
    check("the template chose the second: that one, and the list",
          [x[0] for x in items] == ["ui", "camera", "maintenance"], items)
    for own, want in ((",camera,", ["ui", "camera", "maintenance"]),
                      (",none,", ["ui", "maintenance"]),
                      (",,ui", ["ui", "guide", "ui"])):
        c.settings["templates"] = {"maintenance": {"buttons": own}}
        items = c._maint_button(ids, {}, None)
        check(f"its editor chose {own!r}: kept",
              [x[0] for x in items] == want, items)
    c.settings["templates"] = {"maintenance": {"buttons": ",camera,ui"}}
    check("...both chosen: nothing changed",
          c._maint_button(ids, {}, None) is None)
    c.settings["templates"] = {}
    for other in ({"kind": "none"}, {"kind": "ui"}):
        c.settings["buttons"]["slots"][1] = other
        items = c._maint_button(ids, {}, None)
        check(f"another second button on Buttons/links ({other['kind']}): "
              "kept", "guide" not in [x[0] for x in items]
              and items[-1][0] == "maintenance", items)
    c.settings["buttons"]["slots"][1] = camera
    c.settings["live_camera"] = ""
    c.settings["printer_url"] = ""
    items = c._maint_button(ids, {}, None)
    check("no camera, and no address for the list: the guide by itself",
          items == [guide], items)
    c.printer.maintenance_url = ""
    c.settings = dict(c.settings, printer_url="", templates={})
    from pushraker.standalone import host
    check("a login in between keeps where the link leads (the # part)",
          "this.action=location.href" in host.LOGIN_HTML)
    s = c._maint_counted(c.settings)
    check("a backup has today's counts",
          [i["used"] for i in s["reminders"]] == [301, 300, 0]
          and c.settings["reminders"][1]["used"] == 299,
          s["reminders"])
    file = {"name": c.settings["name"], "model": "", "parts": ["general"],
            "settings": json.loads(json.dumps(s))}

    def back(**kw):
        return [i["used"] for i in c._restored(
            c.settings, dict(file, **kw), ["general"], None, None, None,
            None, [], [])["reminders"]]
    check("restored on the same printer: with them", back() == [301, 300, 0])
    check("...on another printer: from 0", back(name="Other") == [0, 0, 0])
    said = []

    def onto(**kw):
        """On a printer that never had a reminder."""
        said.clear()
        kept, c._maint = c._maint, mt.Counter(
            os.path.join(WORK, "none.json"))
        try:
            return [i["used"] for i in c._restored(
                dict(c.settings, name="Printer", reminders=[]),
                dict(file, **kw), ["general"], None, None, None, None,
                said, [])["reminders"]]
        finally:
            c._maint = kept
    check("...installed again, under a new install's name: with them, and "
          "said", onto() == [301, 300, 0] and len(said) == 1
          and "kept" in said[0], said)
    c.printer.model = lambda *a: "Snapmaker U1"
    check("...another model: from 0, and said",
          onto(model="Creality Hi") == [0, 0, 0] and len(said) == 1
          and "0" in said[0], said)
    del c.printer.model
    old = json.loads(json.dumps(file))
    del old["settings"]["reminders"]
    check("a backup from before there were reminders: the list here stays",
          [i["name"] for i in c._restored(
              c.settings, old, ["general"], None, None, None, None, [],
              [])["reminders"]] == ["Grease", "Belts", "Fans"])
    await c.close()


async def run_guide_tests():
    """Each harness's address, by model."""
    print("The maintenance page of each model")
    ext = tp._ext
    server, c = tp.make({}, {})

    def at(printer, hostname=""):
        c.printer, c._hostname = printer, hostname
        return c.maintenance_url
    bambu = {"bambu_a1": ("a1", "a1_mini", "a2l"),
             "bambu_p1": ("p1p", "p1s"), "bambu_p2s": ("p2s",),
             "bambu_x1": ("x1", "x1c", "x1e"), "bambu_x2d": ("x2d",),
             "bambu_h2": ("h2d", "h2d_pro", "h2s", "h2c")}
    folder = {"a1_mini": "a1-mini", "p1p": "p1", "p1s": "p1", "x1c": "x1",
              "x1e": "x1", "h2d": "h2", "h2d_pro": "h2"}
    got = {m: at(ext(h).PRINTER(["bambu", "bambu_model " + m]))
           for h, models in bambu.items() for m in models}
    wrong = {m: u for m, u in got.items() if not u.startswith(
        f"https://wiki.bambulab.com/en/{folder.get(m, m)}/maintenance")}
    check("every Bambu Lab model with a harness: its own series' page",
          not wrong, wrong)
    check("...one without a harness: none",
          at(ext("bambu_p1").BambuPrinter(["bambu"])) == "")
    hi = ext("creality").Creality([])
    hi.model_code = lambda: None
    check("the Creality Hi's: only for a Hi",
          at(hi, "Creality Hi-78E7").endswith("/creality-hi/transmission-kit")
          and at(hi, "Creality K2 Plus-12AB") == "" and at(hi, "x") == "")
    t1 = ext("flsun_t1").FlsunT1([])
    check("FLSUN: the T1's, the T1 Pro's",
          at(t1).endswith("/FlsunT1") and at(t1, "FLSunT1Pro").endswith(
              "/FLsunT1ProRegularMaintenanceRecommendations"))
    ff = ext("flashforge")
    check("Flashforge: each model's", [
        at(ff.Flashforge(o)).split("/en/")[1]
        for o in (["zmod_ifs"], [ff.CREATOR_5], [])] == [
        "ad5x/maintenance", "creator-series/creator-5-series/maintenance",
        "adventurer-series/maintenance"])
    n4 = ext("elegoo_neptune4").Neptune4([])
    first = at(n4)
    n4.model_name = "Elegoo Neptune 4 Pro"      # (find_model, at connect)
    check("Neptune 4: the series', and the Pro's once the model is read",
          "neptune-4-series" in first and "neptune-4-pro" in at(n4),
          (first, at(n4)))
    check("Snapmaker U1, Qidi Q2",
          "/snapmaker_u1/" in at(ext("snapmaker_u1").SnapmakerU1([]))
          and "/Q2/" in at(ext("qidi").QidiQ2([])))
    check("a printer without a harness: none",
          at(pn.printers.Printer([])) == "")
    await c.close()


def run_upgrade_tests():
    print("Settings from before there were reminders")
    import configparser
    s = st.defaults("U1")
    s["enabled"] = True
    s["destinations"] = [dict(st.new_destination("ntfy", "push"), id="d1",
                              enabled=True)]
    lines = "".join(st.section_lines(s))
    cfg = configparser.RawConfigParser(strict=False)
    cfg.read_string(lines)
    sec = cfg["pushraker"]
    for k in ("maintenance", "reminders"):
        sec.pop(k, None)
    got = st.parse_section(sec, st.defaults("U1"))
    check("no reminders, and the other settings as they were",
          got["reminders"] == [] and got["rows"]["error"]
          == s["rows"]["error"], got["reminders"])
    check("Maintenance due is on, to every destination",
          st.row_to(dict(got, destinations=s["destinations"]),
                    got["rows"]["maintenance"], "maintenance") == ["d1"],
          got["rows"]["maintenance"])


async def run_printers_tests():
    """Standalone, two printers: each its own list and count."""
    print("Several printers")
    import time
    import test_standalone as ts
    from aiohttp.test_utils import TestClient, TestServer
    from pushraker.standalone import host
    mt.time = time
    data = tempfile.mkdtemp(dir=WORK)
    servers = []

    async def up():
        h = host.Host(data)
        client = TestClient(TestServer(h.app()))
        await client.start_server()
        return h, client
    h, client = await up()
    for name in ("Alpha", "Beta"):
        m = TestServer(ts.FakeMoonraker().app())
        await m.start_server()
        servers.append(m)
        await ts.add_printer(client, address=f"127.0.0.1:{m.port}",
                             name=name)

    def comps(h):
        return {(p.component.settings or {}).get("name"): p.component
                for p in h.printers.values()}
    a, b = (comps(h)[n] for n in ("Alpha", "Beta"))
    for c in (a, b):
        s = c.store.load()
        s["reminders"] = [dict(GREASE)]       # (the same id on both)
        c.store.save(s)
        await c._reload("test")
    a._maint.total += 7 * 3600
    b._maint.total += 9 * 3600
    for c in (a, b):
        c._maint_save()
    check("each has its own count, for the same job too",
          [c._maint_view()["grease01"]["count"] for c in (a, b)] == [7, 9]
          and a._maint.path != b._maint.path)
    a._maint.done("grease01")
    a._maint_save()
    check("Done on one: the other's goes on",
          [c._maint_view()["grease01"]["count"] for c in (a, b)] == [0, 9])
    path, gone = b._maint.path, next(
        p.id for p in h.printers.values() if p.component is a)
    folder = os.path.dirname(a._maint.path)
    await client.close()
    h, client = await up()
    for _ in range(100):
        if len(comps(h)) == 2 and None not in comps(h) and all(
                c._maint.on for c in comps(h).values()):
            break
        await parts.pause(.1)
    check("Pushraker started again: the lists and the counts are there",
          {n: c._maint_view()["grease01"]["count"]
           for n, c in comps(h).items()} == {"Alpha": 0, "Beta": 9})
    await h.remove_printer(gone)
    check("a printer removed: its count goes with it, the other's stays",
          not os.path.exists(os.path.join(folder, "maintenance.json"))
          and os.path.exists(path))
    await client.close()
    for m in servers:
        await m.close()


def main():
    run_count_tests()
    run_clock_tests()
    run_file_tests()
    run_random_tests()
    run_reminder_tests()
    run_repeat_tests()
    run_repeat_settings_tests()
    run_settings_tests()
    run_upgrade_tests()
    asyncio.run(run_component_tests())
    asyncio.run(run_repeat_component_tests())
    asyncio.run(run_guide_tests())
    asyncio.run(run_printers_tests())
    shutil.rmtree(WORK, ignore_errors=True)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
