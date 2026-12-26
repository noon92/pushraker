#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Load example (examples.py): each one sent by a print that should, as
often as it should, and not by one that shouldn't, on a clock of the
test's own.

  python3 tests/test_examples.py
"""

import asyncio
import datetime
import os
import sys
import textwrap
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "harnesses"))
import parts  # noqa: E402
import test_hold as H  # noqa: E402

T, pn, cfg, CLOCK, check = H.T, H.pn, H.cfg, H.CLOCK, H.check
from pushraker import examples, i18n, printers  # noqa: E402

CAVITY = "temperature_sensor cavity"
MINUTE = 60.
UTC = datetime.timezone.utc
NOON = datetime.datetime(2026, 12, 25, 12, 0, tzinfo=UTC).timestamp()
NIGHT = datetime.datetime(2026, 12, 26, 2, 30, tzinfo=UTC).timestamp()
MORNING = datetime.datetime(2026, 12, 26, 7, 0, tzinfo=UTC).timestamp()


def example(ident, chamber=CAVITY):
    return next(e for e in examples.examples(chamber or CAVITY, True) if e["id"] == ident)


class Print:
    """A printer with one example as its custom notification, as the page
    saves it."""

    async def new(self, ident, minutes=120., material="PLA;PETG",
                  grams="10.00, 12.00",
                  chamber=CAVITY, clock=NOON):
        T.reset_world()
        # (ident: an example's, or a notification as the page saves it)
        e = ident if isinstance(ident, dict) else example(
            ident, chamber)["set"]
        self.log, self.at = [], clock
        T.META.update(estimated_time=minutes * 60., filament_type=material,
                      layer_count=400)
        # The slicer's settings, at the end of the file
        with open(os.path.join(T.GCODES, "Benchy.gcode"), "w") as f:
            f.write("; HEADER_BLOCK_START\n; HEADER_BLOCK_END\n"
                    + "G1 X1\n" * 2000
                    + f"; filament used [g] = {grams}\n"
                    "; CONFIG_BLOCK_START\n"
                    f"; filament_type = {material}\n"
                    "; CONFIG_BLOCK_END\n")
        T.STATE[chamber] = {"temperature": 30.}
        T.STATE["heater_bed"] = {"temperature": 60., "target": 60.}
        T.STATE["extruder"] = {"temperature": 220., "target": 220.}
        T.STATE["toolhead"] = {"extruder": "extruder"}
        T.STATE["print_stats"] = T.ps("standby", "")
        rid = cfg.custom_rid(e["name"])
        self.server, self.c = T.make({}, {rid: [
            ("ntfy", T.FakeService(self.log, "ntfy"), False)]})
        if os.path.exists(self.c._holds_path):
            os.remove(self.c._holds_path)
        self.c.settings = dict(
            cfg.defaults("U1"), timezone="UTC", custom=cfg.clean_custom([e], strict=True))
        self.c.tz = datetime.timezone.utc
        await self.server.handlers["server:klippy_ready"]()
        self.of, self.gone = minutes * 60., 0.
        self.lasting = set()
        await self.go(20)
        return self

    async def event(self, kind, state, **kw):
        T.STATE["print_stats"] = dict(T.STATE["print_stats"], state=state,
                                      **kw)
        await self.c._on_status_update(
            {"print_stats": dict(T.STATE["print_stats"])}, None)
        await self.server.handlers["job_state:state_changed"](
            kind, {}, dict(T.STATE["print_stats"]))

    async def start(self):
        self.gone = 0.
        T.STATE["print_stats"] = T.ps("printing", print_duration=0)
        T.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0.}
        await self.event(T.JobEvent.STARTED, "printing")
        await self.go(20)

    async def end(self, kind=T.JobEvent.COMPLETE, state="complete"):
        await self.event(kind, state)
        await self.go(20)

    async def set(self, **objs):
        for name, values in objs.items():
            T.STATE.setdefault(name, {}).update(values)
        await self.go(5)

    async def layer(self, n):
        T.STATE["print_stats"]["info"] = {"current_layer": n,
                                          "total_layer": 400}
        await self.go(15)

    async def go(self, seconds, step=None):
        """Time passes; a print that runs gets on. Looked at as often as
        Pushraker looks (CUSTOM_INTERVAL, sooner when a "for 3 minutes" is
        up before then), and in a long wait less often while nothing is
        about to be up: three times less by itself, or every `step`."""
        end = CLOCK.at + seconds
        often = pn.CUSTOM_INTERVAL
        if step is None:
            step = often * 3 if seconds >= 10 * MINUTE else often
        while CLOCK.at < end:
            was = CLOCK.at
            nap = self.c._custom_sleep()
            CLOCK.at = min(end, was + (step if nap >= often else nap))
            self.at += CLOCK.at - was
            ps = T.STATE["print_stats"]
            if ps.get("state") == "printing":
                self.gone += CLOCK.at - was
                done = min(.999, self.gone / self.of)
                ps["print_duration"] = self.gone
                T.STATE["virtual_sdcard"] = {
                    "progress": done, "is_active": True,
                    "file_position": 1000 + int(10000 * done)}
            # event.time by the test's clock (custom notifications' only)
            CLOCK.time = lambda: self.at
            await self.c._on_status_update(
                {k: dict(v) for k, v in T.STATE.items()
                 if k in ("print_stats", "virtual_sdcard", "toolhead")},
                None)
            await self.c._custom_check()
            await asyncio.sleep(0)
        # What it began by itself (a send) is over; what goes on for good
        # is waited for only once
        since = time.monotonic()
        while time.monotonic() < since + 2. and any(
                not t.done() for t in self.c._tasks - self.lasting):
            await asyncio.sleep(.005)
        self.lasting = set(self.c._tasks)

    def sent(self):
        return [e["title"] for e in self.log]


async def once(what, p, title, body=()):
    last = p.log[-1]["body"] if p.log else ""
    check(f"{what}: sent once", len(p.log) == 1
          and title in p.log[0]["title"] and all(b in last for b in body)
          and "n/a" not in last + p.log[0]["title"]
          and "{" not in last and "error" not in last,
          p.log)


async def test_layers():
    print("Layers")
    p = await Print().new("layer_done")
    await p.start()
    for n in (1, 2, 119, 120):
        await p.layer(n)
    check("layer 120 has only begun: nothing yet", not p.log, p.log)
    for n in (121, 122, 240, 241):
        await p.layer(n)
    await once("Layer 120 is done", p, "U1 layer 120 done",
               ("Benchy", "left, ETA"))
    await p.end()
    await p.start()
    for n in (1, 118, 122, 123):
        await p.layer(n)
    check("...the next print, an update that skips a few layers: again",
          len(p.log) == 2, p.sent())
    p = await Print().new("layer_done")
    await p.start()
    for n in (1, 60, 120):
        await p.layer(n)
    await p.end()
    check("...a print of 120 layers or fewer: not sent", not p.log, p.log)
    p = await Print().new("layer_done")
    T.STATE["print_stats"] = T.ps("printing", info={"current_layer": 200})
    await p.layer(200)
    await p.layer(201)
    check("...Pushraker started later in the print: not sent", not p.log,
          p.log)

    p = await Print().new("every_50")
    await p.start()
    for n in range(1, 161):
        await p.layer(n)
    check("Every 50 layers: at each of them, once", p.sent() == [
        f"🔔 U1 layer {n} of 400" for n in (50, 100, 150)], p.sent())
    p = await Print().new("every_50")
    await p.start()
    for n in range(1, 50):
        await p.layer(n)
    await p.end()
    check("...a print of 49 layers: none", not p.log, p.log)


async def test_times():
    print("Times")
    p = await Print().new("time_left", minutes=120)
    await p.start()
    await p.go(80 * MINUTE)
    check("40 minutes left: nothing yet", not p.log, p.log)
    await p.go(20 * MINUTE, 5.)
    await once("30 minutes left", p, "U1 30m left", ("ETA",))
    await p.go(19 * MINUTE)
    await p.end()
    check("...and not again", len(p.log) == 1, p.sent())
    p = await Print().new("time_left", minutes=25)
    await p.start()
    await p.go(24 * MINUTE)
    await p.end()
    check("...a print of 25 minutes: not sent", not p.log, p.log)

    p = await Print().new("time_left", minutes=0)
    p.of, p.c.time_left_method = 120 * MINUTE, "blend"
    await p.start()
    await p.go(110 * MINUTE)
    check("...a file without an estimate: sent by the time left there is",
          len(p.log) == 1, p.log)

    p = await Print().new("long", minutes=11 * 60)
    await p.start()
    await p.go(5 * MINUTE)
    await once("A print longer than 10 hours started", p,
               "U1 long print started", ("Estimated 11h", "ETA"))
    await p.event(T.JobEvent.PAUSED, "paused")
    await p.go(5 * MINUTE)
    await p.event(T.JobEvent.RESUMED, "printing")
    await p.go(5 * MINUTE)
    check("...not again after a pause", len(p.log) == 1, p.sent())
    p = await Print().new("long", minutes=9 * 60)
    await p.start()
    await p.go(5 * MINUTE)
    check("...a print of 9 hours: not sent", not p.log, p.log)

    p = await Print().new("morning", clock=NIGHT)
    await p.start()
    await p.end()
    await p.go(60 * MINUTE)
    check("finished at night: nothing yet", not p.log, p.log)
    p.at = MORNING - 2 * MINUTE
    await p.go(MINUTE)
    check("...nor just before 7", not p.log, p.log)
    await p.go(5 * MINUTE)
    await once("In the morning: a print is done", p, "U1 print is done",
               ("Benchy",))
    await p.go(70 * MINUTE)
    p.at = MORNING + 24 * 60 * MINUTE
    await p.go(5 * MINUTE)
    check("...not again the next morning", len(p.log) == 1, p.sent())
    p = await Print().new("morning", clock=NIGHT)
    await p.start()
    await p.end(T.JobEvent.CANCELLED, "cancelled")
    p.at = MORNING
    await p.go(5 * MINUTE)
    check("...a print canceled at night: not sent", not p.log, p.log)
    p = await Print().new("morning", clock=NIGHT)
    await p.start()
    p.at = MORNING
    await p.go(5 * MINUTE)
    check("...one still printing at 7: not sent", not p.log, p.log)


def docs_example(page, after, n=0):
    """The n-th Jinja block below a line of a page, its indent off."""
    with open(os.path.join(os.path.dirname(HERE), "docs", page),
              encoding="utf-8") as f:
        text = f.read().split(after)[1]
    block = text.split("```jinja\n")[n + 1].split("```")[0]
    return textwrap.dedent(block).strip()


async def test_petg_example():
    print("The docs' example: PETG and longer than three hours")
    at = "\n### For example: PETG and longer than three hours\n"
    when, title, contents = (
        docs_example("custom-notifications.md", at, n) for n in range(3))
    note = {"name": "Long_petg", "when": when, "title": title,
            "contents": contents, "repeat": "job"}
    hour = 60
    for what, material, grams, minutes, sent in (
            ("PETG, 4 hours", "PETG", "50.00", 4 * hour, 1),
            ("PLA and PETG, 4 hours", "PLA;PETG", "10.00, 12.00",
             4 * hour, 1),
            ("PETG, 2 hours", "PETG", "50.00", 2 * hour, 0),
            ("PETG, 3 hours to the second", "PETG", "50.00", 3 * hour, 0),
            ("PLA, 4 hours", "PLA", "50.00", 4 * hour, 0),
            ("PETG-CF, 4 hours", "PETG-CF", "50.00", 4 * hour, 0),
            ("no estimate", "PETG", "50.00", 0, 0)):
        p = await Print().new(note, minutes=minutes, material=material,
                              grams=grams)
        p.of = p.of or 4. * hour * MINUTE
        await p.start()
        await p.go(5 * MINUTE)
        await p.event(T.JobEvent.PAUSED, "paused")
        await p.go(5 * MINUTE)
        await p.event(T.JobEvent.RESUMED, "printing")
        await p.go(5 * MINUTE)
        if sent:
            await once(what, p, "U1: a long PETG print started",
                       ("Benchy, about 4h", "ETA"))
        else:
            check(f"{what}: not sent", not p.log, p.log)
    only = dict(note, when=when + " and job.filaments.count == 1")
    for material, grams, sent in (("PETG", "50.00", 1),
                                  ("PLA;PETG", "10.00, 12.00", 0)):
        p = await Print().new(only, minutes=240, material=material,
                              grams=grams)
        await p.start()
        await p.go(MINUTE)
        check(f"...with one filament only, {material}: {sent}",
              len(p.log) == sent, p.log)
    # At its end; and a text that keeps itself from being sent
    ends = dict(note, when=when.replace('"printing"', '"complete"'))
    text = docs_example("templates.md", "**Only for some prints.**")
    keeps = dict(note, when='job.state == "complete"',
                 contents=text + "\nDone")
    for what, n in (("at the end", ends), ("its own text decides", keeps)):
        for material, minutes, sent in (("PETG", 240, 1), ("PETG", 120, 0),
                                        ("PLA", 240, 0)):
            p = await Print().new(n, minutes=minutes, material=material,
                                  grams="50.00")
            await p.start()
            await p.go(MINUTE)
            check(f"{what}: nothing while it prints", not p.log, p.log)
            await p.end()
            await p.go(MINUTE)
            check(f"...{material}, {minutes // 60} hours, complete: {sent}",
                  len(p.log) == sent, p.log)


async def test_week_cost():
    print("What the week's prints cost")
    from pushraker import costlog
    # Friday noon; a print of 22 g at 100 a kilogram is 2.20
    p = Print()
    path = None
    await p.new("week_cost")
    path = p.c._costs.path
    if os.path.exists(path):
        os.remove(path)
    p.c._costs = costlog.CostLog(path)
    was, costlog.time = costlog.time, CLOCK
    try:
        p.c.settings.update(cost_per_kg="PLA=100, PETG=100",
                            cost_currency="€")
        for kind, state in ((T.JobEvent.COMPLETE, "complete"),
                            (T.JobEvent.COMPLETE, "complete")):
            await p.start()
            await p.go(20 * MINUTE)
            await p.end(kind, state)
        rows = p.c._costs.rows()
        check("two prints that ended: two costs kept, on disk too",
              [r[2] for r in rows] == [2.2, 2.2] and
              costlog.CostLog(path).rows() == rows, rows)
        p.c.settings["cost_per_kg"] = "PLA=100"
        T.META.pop("filament_price", None)
        await p.start()
        await p.go(5 * MINUTE)
        await p.end(T.JobEvent.ERROR, "error")
        check("a failed one with a price missing: counted, cost not known",
              [r[2] for r in p.c._costs.rows()] == [2.2, 2.2, None],
              p.c._costs.rows())
        await p.go(20 * 60 * MINUTE, 600.)
        check("Saturday: nothing yet", not [t for t in p.sent()
              if "spent" in t], p.log)
        await p.go(26 * 60 * MINUTE, 600.)
        said = [e for e in p.log if "spent" in e["title"]]
        check("Sunday, 9:00: sent once, with the sum, the prints and the one "
              "left out", len(said) == 1 and "4.40 €" in said[0]["title"]
              and "last 7 days: 3" in said[0]["body"]
              and "not known: 1" in said[0]["body"], said)
        await p.go(7 * 24 * 60 * MINUTE, 600.)
        said = [e for e in p.log if "spent" in e["title"]]
        check("the Sunday after, no prints: once more, 0",
              len(said) == 2 and "0.00 €" in said[1]["title"]
              and "not known" not in said[1]["body"], said)
    finally:
        costlog.time = was
    log = costlog.CostLog(path + ".none")
    late = costlog.CostLog(path + ".none")
    late.add("a", 1., now=1e9)
    late.add("b", 2., now=1e9 + 60, ago=3600.)
    check("one that ended an hour ago, told only now: those since stay",
          late.values(now=1e9 + 60)["week"] == 3., late.rows())
    check("an end told twice is one print", log.add("a", 1., now=1e9)
          and not log.add("a", 1., now=1e9 + 60) and len(log.rows()) == 1)
    with open(path, "w") as f:
        f.write('{"prints": [[1, 2]]}')
    check("a damaged file: counting starts again",
          costlog.CostLog(path).values(now=1e9)["week_prints"] == 0)
    await p.new("week_cost")
    p.c._costs = costlog.CostLog(path + ".none")
    await p.start()
    T.STATE["print_stats"].update(print_duration=0., filament_used=0.)
    await p.event(T.JobEvent.CANCELLED, "cancelled")
    check("cancelled before any filament was used: it cost nothing, which "
          "is known", [r[2] for r in p.c._costs.rows()] == [0.],
          p.c._costs.rows())
    if os.path.exists(path + ".none"):
        os.remove(path + ".none")
    await p.new("layer_done")
    p.c._costs = costlog.CostLog(path + ".none")
    await p.start()
    await p.end()
    check("no notification uses a cost: nothing is kept",
          not p.c._costs.rows() and not os.path.exists(path + ".none"))


async def test_lasting():
    print("Something that lasts")
    p = await Print().new("paused")
    await p.start()
    await p.event(T.JobEvent.PAUSED, "paused")
    await p.go(19 * MINUTE)
    check("paused for 19 minutes: nothing yet", not p.log, p.log)
    await p.go(60 * MINUTE)
    await once("Paused for 20 minutes", p, "U1 print still paused",
               ("Benchy",))
    await p.event(T.JobEvent.RESUMED, "printing")
    await p.go(5 * MINUTE)
    await p.event(T.JobEvent.PAUSED, "paused")
    await p.go(21 * MINUTE)
    check("...another pause of 20 minutes: again", len(p.log) == 2,
          p.sent())
    p = await Print().new("paused")
    await p.start()
    for _ in range(3):
        await p.event(T.JobEvent.PAUSED, "paused")
        await p.go(15 * MINUTE)
        await p.event(T.JobEvent.RESUMED, "printing")
        await p.go(MINUTE)
    check("...three pauses of 15 minutes: not sent", not p.log, p.log)

    for sensor in (CAVITY, "heater_generic chamber",
                   "temperature_sensor chamber"):
        p = await Print().new("chamber", chamber=sensor)
        await p.set(**{sensor: {"temperature": 63.4}})
        await p.go(2 * MINUTE)
        check(f"{sensor}, 2 minutes: nothing yet", not p.log, p.log)
        await p.go(30 * MINUTE)
        await once("Chamber above 60° for 3 minutes", p,
                   "U1 chamber 63°C")
    p = await Print().new("chamber")
    for _ in range(3):
        await p.set(**{CAVITY: {"temperature": 63.}})
        await p.go(2 * MINUTE)
        await p.set(**{CAVITY: {"temperature": 59.}})
        await p.go(MINUTE)
    check("...a peak of 2 minutes, three times: not sent", not p.log, p.log)

    # The Obico plugin's score (tests/test_obico.py: where it comes from)
    p = await Print().new("obico")
    now = {"score": .8}
    p.c._obico.values = lambda: now
    await p.start()
    await p.go(2 * MINUTE)
    now = {}                    # (Obico away: not known, so not over)
    await p.go(MINUTE)
    now = {"score": .8}
    await p.go(2 * MINUTE)
    now = {"score": .3}
    await p.go(5 * MINUTE)
    check("Obico's score: two peaks of 2 minutes, unknown between them, "
          "then low: not sent", not p.log, p.log)
    now = {"score": .72}
    await p.go(30 * MINUTE)
    await once("...over 0.6 for 3 minutes", p, "U1 looks like a failing "
               "print", ("Benchy", "Obico's score: 0.72"))

    p = await Print().new("bed_hot")
    await p.start()
    await p.go(60 * MINUTE)
    check("a hot bed while it prints: nothing", not p.log, p.log)
    await p.end()
    await p.go(29 * MINUTE)
    check("29 minutes after it: nothing yet", not p.log, p.log)
    await p.go(60 * MINUTE)
    await once("The bed still hot 30 minutes after the print", p,
               "U1 bed still 60°C", ("heater is still set to 60°C",))
    p = await Print().new("bed_hot")
    await p.start()
    await p.end()
    await p.set(heater_bed={"temperature": 55., "target": 0.})
    await p.go(31 * MINUTE)
    check("...its heater off: sent without the line about it",
          len(p.log) == 1 and "heater" not in p.log[0]["body"], p.log)
    p = await Print().new("bed_hot")
    await p.start()
    await p.end()
    await p.go(10 * MINUTE)
    await p.set(heater_bed={"temperature": 45., "target": 0.})
    await p.go(60 * MINUTE)
    check("...a bed that cooled in 10 minutes: not sent", not p.log, p.log)

    p = await Print().new("nozzle")
    await p.set(extruder={"temperature": 25., "target": 220.})
    await p.start()
    await p.go(8 * MINUTE)
    check("heating up before the first layer: nothing", not p.log, p.log)
    await p.set(extruder={"temperature": 220.})
    await p.layer(1)
    await p.go(10 * MINUTE)
    await p.set(extruder={"temperature": 205.})
    await p.go(45)
    await p.set(extruder={"temperature": 220.})
    await p.go(10 * MINUTE)
    check("...15° below for 45 seconds: nothing", not p.log, p.log)
    await p.set(extruder={"temperature": 205.})
    await p.go(10 * MINUTE)
    await once("The nozzle 10° below its target", p, "U1 nozzle too cold",
               ("205°C, target 220°C",))
    # A Bambu Lab printer's status names no toolhead in use
    p = await Print().new("nozzle")
    T.STATE["toolhead"] = {"homed_axes": "xyz"}
    await p.start()
    await p.layer(5)
    await p.set(extruder={"temperature": 205.})
    await p.go(5 * MINUTE)
    check("...on a printer that names no toolhead", len(p.log) == 1, p.log)
    p = await Print().new("nozzle")
    await p.start()
    await p.layer(5)
    await p.set(extruder={"temperature": 212.})
    await p.go(10 * MINUTE)
    await p.set(extruder={"temperature": 150., "target": 0.})
    await p.go(10 * MINUTE)
    check("...8° below, then its heater off: not sent", not p.log, p.log)


async def test_asa():
    print("A material")
    p = await Print().new("asa", material="PLA;ASA")
    await p.start()
    await p.go(10 * MINUTE)
    await once("A print with ASA started", p, "U1 print with ASA started",
               ("Benchy", "Is the room ventilated?"))
    await p.end()
    await p.start()
    check("...the next print: again", len(p.log) == 2, p.sent())
    p = await Print().new("asa", material="PLA;ABS")
    await p.start()
    await p.go(10 * MINUTE)
    check("...PLA and ABS: not sent", not p.log, p.log)
    p = await Print().new("asa", material="PLA;ASA", grams="10.00, 0.00")
    await p.start()
    await p.go(10 * MINUTE)
    check("...ASA in the project, but not in this print: not sent",
          not p.log, p.log)


def test_list():
    print("The list")
    got = examples.examples(CAVITY, True)
    check("twelve, in the order decided", [e["label"] for e in got] == [
        "Layer 120 is done", "Every 50 layers", "30 minutes left",
        "The print has been paused for 20 minutes",
        "The chamber has been above 60° for 3 minutes",
        "The bed is still hot 30 minutes after the print",
        "A print with ASA started", "A print longer than 10 hours started",
        "In the morning: a print is done",
        "Every Sunday: what the week's prints cost",
        "The nozzle is 10° below its target during a print",
        "Obico's failure score stays high"],
        [e["label"] for e in got])
    for lang in (i18n.ENGLISH, "tlh"):
        with i18n.asked(lang):
            made = examples.examples(CAVITY, True)
        for e in made:
            c = dict(e["set"])
            saved = cfg.clean_custom([c], strict=True)[0]
            check(f"{lang} {c['name']}: can be saved as it is, with a "
                  "comment", all(saved[k] == v for k, v in c.items())
                  and "{# " in c["contents"])
    was = examples.T
    examples.T = lambda key, _lang=None, **v: was(key, _lang, **v) \
        if _lang else "{% if %} {printer"
    try:
        check("a translation with Jinja in it: English instead",
              examples._say("srv.example.paused.title", printer="X")
              == "🔔 X print still paused")
    finally:
        examples.T = was
    ids = [e["id"] for e in got]
    for has, gone in (((CAVITY, False), {"obico"}), (("", True), {"chamber"}),
                      (("", False), {"chamber", "obico"})):
        check(f"without {' and '.join(sorted(gone))}: not in the list, the "
              "others in the same order", [e["id"] for e in
              examples.examples(*has)] == [x for x in ids if x not in gone])
    for objects, want in (
            (["extruder", "heater_bed", CAVITY], CAVITY),
            (["extruder", "heater_generic chamber",
              "temperature_sensor mcu"], "heater_generic chamber"),
            (["extruder", "temperature_sensor Chamber_Temp"],
             "temperature_sensor Chamber_Temp"),
            (["bambu", "bambu_model x1c", "extruder",
              "temperature_sensor chamber"], "temperature_sensor chamber"),
            (["bambu", "bambu_model h2d", "extruder", "extruder1",
              "temperature_sensor chamber"], "temperature_sensor chamber"),
            # (the P1S reports a fixed 5)
            (["bambu", "bambu_model p1s", "extruder",
              "temperature_sensor chamber"], ""),
            (["bambu", "bambu_model a1", "extruder"], ""),
            (["extruder", "heater_bed", "temperature_sensor mcu"], "")):
        p = printers.detect(objects, False)
        check(f"{' '.join(objects[:2])}: {want or 'no sensor'}",
              p.chamber_object() == want, (p.key, p.chamber_object()))


async def run():
    for t in (test_layers, test_times, test_petg_example, test_week_cost,
              test_lasting, test_asa):
        if parts.wanted(t.__name__):
            await t()


def main():
    if parts.wanted("test_list"):
        test_list()
    pn.time = CLOCK
    asyncio.run(run())
    print(f"{T._passes} passed, {T._failures} failed")
    return 1 if T._failures else 0


if __name__ == "__main__":
    sys.exit(main())
