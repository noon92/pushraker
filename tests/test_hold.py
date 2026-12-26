#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

""""for 3 minutes" in a custom notification's When: how it is read
(engine._Parser), how the time is kept (engine.Holds), and what the
component sends, on a clock of the test's own.

  python3 tests/test_hold.py
"""

import asyncio
import json
import os
import sys
import time as real_time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as T  # noqa: E402  (sets up the stand-in Moonraker)

pn, jj, cfg = T.pn, T.pn.jj, T.pn.cfgmod
from pushraker import values  # noqa: E402

check = T.check
BED = "printer.heater_bed.temperature"


class Clock:
    """component.time, with a monotonic() that only moves when told."""

    def __init__(self):
        self.at = 1000.

    def monotonic(self):
        return self.at

    def __getattr__(self, name):
        return getattr(real_time, name)


CLOCK = Clock()


def when(text):
    return cfg.when_template(text)


def said(text, evaluate="poll"):
    return jj.check(when(text), evaluate) or ""


def test_reading():
    print('Reading "for 3 minutes"')
    for text, want in (
            ("a > 60 for 3 minutes", [180.]),
            ("a > 60 for 1 minute", [60.]),
            ("a for 90 seconds or b for 1.5 hours", [90., 5400.]),
            ("(a and b) for 3min", [180.]),
            ("a and (b for 3 minutes)", [180.]),
            ("not a for 3 minutes", [180.]),
            ("a is defined for 3 minutes", [180.]),
            ("a|int is even for 3 minutes", [180.]),
            ('"x" in a for 3 minutes', [180.]),
            ("((a for 5 seconds) and b) for 3 minutes", [5., 180.])):
        got = [s for s, _ in jj.holds(when(text))]
        check(text, not said(text) and got == want, (said(text), got))
    for text, key in (
            ("a for 3", "hold_how"), ("a for three minutes", "hold_how"),
            ("a for 2 days", "hold_how"), ("a for x minutes", "hold_how"),
            ("a and b for 3 minutes", "hold_brackets"),
            ("a or b for 3 minutes and c", "hold_brackets"),
            ("a for 0 seconds", "hold_range"),
            ("a for 25 hours", "hold_range"),
            ("a > for 3 minutes", "hold_empty"),
            ("for 3 minutes", "hold_empty")):
        want = pn.i18n.t("srv.tmpl." + key)
        got = cfg.when_error(said(text), text)
        check(f"a mistake is explained: {text}", want in got, got)
    check("an event's When: a clear message", said(
        "a for 3 minutes", "layer") == pn.i18n.t("srv.tmpl.hold_poll"))
    only = pn.i18n.t("srv.tmpl.hold_only_when")
    text = "{% if a > 1 for 3 minutes %}x{% endif %}"
    check("contents: a clear message", jj.check(text) == only, jj.check(text))
    try:
        jj.render(text, {})
        got = "rendered"
    except jj.TemplateError as e:
        got = str(e)
    check("...also in the preview", got == only, got)
    loop = "{% for x in [1, 2] %}{{ x }} for 3 minutes {% endfor %}"
    check("loops and plain text are what they were",
          jj.check(loop) is None and
          jj.render(loop, {}) == "1 for 3 minutes 2 for 3 minutes ")
    text = f"({BED} > 60 for 3 minutes) and job.layer > 2"
    check("the values it reads are found", jj.printer_needs(when(text))
          == {"heater_bed": ["temperature"]} and values.referenced(
              [when(text)]) == ["job.layer", BED],
          values.referenced([when(text)]))
    for evaluate, field in (("layer", "when"), ("poll", "contents")):
        c = {"name": "x", "evaluate": evaluate, "when": "a"}
        c[field] = "a for 3 minutes" if field == "when" else \
            "{% if a for 3 minutes %}x{% endif %}"
        try:
            cfg.clean_custom([c], strict=True)
            ok = False
        except cfg.ConfigError as e:
            ok = "for 3 minutes" in str(e)
        check(f"saving one with it in {field}, {evaluate}: refused", ok)


def test_times():
    print("How long it has been true")

    def run(text, looks, holds=None):
        """looks: (seconds, a, b) -> what the When said at each"""
        holds = holds or jj.Holds(text)
        out = []
        for at, a, b in looks:
            look = holds.look(at)
            out.append(jj.render(when(text), {"job": {
                "a": a, "b": b}, jj.HOLDS: look}) == "1")
            holds.take(look)
        return out, holds
    text = "(job.b) and (job.a for 20 seconds)"
    out, _ = run(text, [(0, 1, 0), (10, 1, 0), (20, 1, 0), (21, 1, 1)])
    check("counts while another part is false (Jinja skips it then)",
          out == [False, False, False, True], out)
    out, _ = run("job.a for 20 seconds or job.b for 10 seconds",
                 [(0, 1, 0), (10, 1, 1), (20, 1, 0), (25, 0, 1), (35, 0, 1)])
    check("two of them, each its own time",
          out == [False, False, True, False, True], out)
    out, _ = run("not (job.a for 20 seconds)",
                 [(0, 1, 0), (10, 1, 0), (20, 1, 0), (25, 0, 0)])
    check("not (... for ...)", out == [True, True, False, True], out)
    out, _ = run("not job.a for 20 seconds",
                 [(0, 0, 0), (10, 0, 0), (20, 0, 0), (25, 1, 0)])
    check("not ... for ...: false for that long",
          out == [False, False, True, False], out)
    out, _ = run("((job.a for 10 seconds) and job.b) for 10 seconds",
                 [(0, 1, 1), (10, 1, 1), (15, 1, 1), (20, 1, 1)])
    check("one inside another", out == [False, False, False, True], out)
    out, _ = run("job.a for 20 seconds",
                 [(0, 1, 0), (10, 1, 0), (15, 0, 0), (20, 1, 0), (35, 1, 0),
                  (40, 1, 0)])
    check("a flicker starts the time again",
          out == [False] * 5 + [True], out)
    out, h = run("job.a for 20 seconds", [(0, 1, 0), (5, 1, 0), (300, 1, 0)])
    check("nobody looked for minutes: the time starts again",
          out == [False] * 3 and h.due() == 320, (out, h.due()))
    out, h = run("job.a for 20 seconds", [(0, 1, 0), (10, 1, 0), (20, 1, 0),
                                          (900, 1, 0)])
    check("...but what was true long enough stays so", out[-1] is True, out)
    h2 = jj.Holds("job.a for 20 seconds")
    run("job.a for 20 seconds", [(0, 1, 0)], h2)
    h2.look(10)
    check("a look that failed changes nothing", h2.due() == 20)


def custom(c, **kw):
    c.settings = dict(c.settings or cfg.defaults("U1"),
                      custom=cfg.clean_custom(
                          [dict({"name": "hot", "title": "hot"}, **kw)],
                          strict=True))
    return c.settings["custom"][0]


async def new(log):
    server, c = T.make({}, {"custom_hot": [
        ("ntfy", T.FakeService(log, "ntfy"), False)]})
    await server.handlers["server:klippy_ready"]()
    return server, c


async def looks(c, seconds, step=5.):
    """The watch's looks for this long."""
    end = CLOCK.at + seconds
    while CLOCK.at < end:
        CLOCK.at = min(end, CLOCK.at + min(step, c._custom_sleep()))
        await c._custom_check()
    await parts.pause(.1)


async def test_component():
    print("What is sent")
    path = None
    T.reset_world()
    log = []
    _server, c = await new(log)
    path = c._holds_path
    if os.path.exists(path):
        os.remove(path)
    custom(c, when=f"{BED} > 60 for 3 minutes")
    T.STATE["heater_bed"] = {"temperature": 50.}
    await looks(c, 20)
    T.STATE["heater_bed"]["temperature"] = 70.
    CLOCK.at += 2
    await c._custom_check()
    began = CLOCK.at
    await looks(c, 178)
    check("not before 3 minutes", not log, log)
    check("a timer: the next look is when they are up",
          abs(CLOCK.at + c._custom_sleep() - began - 180) < .3,
          c._custom_sleep())
    await looks(c, 2.5)
    check("sent at 3 minutes, although no value changed", len(log) == 1, log)
    await looks(c, 600)
    check("once, while it stays true", len(log) == 1, log)
    check("a look every 5 seconds again", c._custom_sleep() == 5.)
    kept = json.load(open(path)) if os.path.exists(path) else {}
    check("kept for a restart", kept.get("hot", {}).get("held") == [0], kept)

    # Pushraker restarts
    log2 = []
    _s, d = await new(log2)
    custom(d, when=f"{BED} > 60 for 3 minutes")
    await looks(d, 400)
    check("after a restart: not sent again", not log2, log2)
    T.STATE["heater_bed"]["temperature"] = 50.
    await looks(d, 10)
    T.STATE["heater_bed"]["temperature"] = 70.
    await looks(d, 200)
    check("...until it was false and true for 3 minutes again",
          len(log2) == 1, log2)
    T.STATE["heater_bed"]["temperature"] = 50.
    await looks(d, 70)
    T.STATE["heater_bed"]["temperature"] = 70.
    await looks(d, 100)
    log3 = []
    _s, e = await new(log3)
    custom(e, when=f"{BED} > 60 for 3 minutes")
    await looks(e, 170)
    early = len(log3)
    await looks(e, 20)
    check("a restart while it counts: the time starts again, and it's sent",
          not early and len(log3) == 1, (early, log3))

    # The printer goes offline
    T.STATE["heater_bed"]["temperature"] = 50.
    log4 = []
    _s, f = await new(log4)
    custom(f, when=f"not {BED} > 60 for 3 minutes")
    await looks(f, 60)
    real = T.Klippy.query_objects

    async def away(self, objs, default=None):
        return {}
    T.Klippy.query_objects = away
    try:
        await looks(f, 600)
    finally:
        T.Klippy.query_objects = real
    check("offline: nothing is true because nobody answers", not log4, log4)
    await looks(f, 170)
    early = len(log4)
    await looks(f, 20)
    check("...back: the time starts again", not early and len(log4) == 1,
          (early, log4))
    T.Klippy.query_objects = away
    try:
        await looks(f, 600)
    finally:
        T.Klippy.query_objects = real
    await looks(f, 400)
    check("...and what was sent isn't sent again", len(log4) == 1, log4)

    # ...with a condition Pushraker answers itself (job.*), whose value
    # stays what it last was
    log5 = []
    _s, k = await new(log5)
    custom(k, when="not job.layer for 3 minutes")
    await looks(k, 10)
    ready, pn.compat.klippy_ready = pn.compat.klippy_ready, lambda _s: False
    try:
        await looks(k, 600)
    finally:
        pn.compat.klippy_ready = ready
    away_sent = len(log5)
    await looks(k, 200)
    check("Klipper gone: not counted, whatever the condition reads",
          not away_sent and len(log5) == 1, (away_sent, log5))

    # Edited meanwhile
    log.clear()
    _s, g = await new(log)
    T.STATE["heater_bed"]["temperature"] = 70.
    custom(g, when=f"{BED} > 60 for 3 minutes")
    await looks(g, 100)
    custom(g, when=f"{BED} > 60 for 3 minutes", title="warm")
    await looks(g, 85)
    check("another title: the time goes on",
          [x["title"] for x in log] == ["warm"], log)
    custom(g, when=f"{BED} > 65 for 2 minutes")
    await looks(g, 115)
    early = len(log)
    await looks(g, 10)
    check("another When: from the start", early == 1 and len(log) == 2,
          (early, log))

    # Once per print job, every N minutes
    async def again(warm):
        T.STATE["heater_bed"]["temperature"] = 50.
        await looks(h, 10)
        T.STATE["heater_bed"]["temperature"] = 70.
        await looks(h, warm)
    log.clear()
    _s, h = await new(log)
    custom(h, when=f"{BED} > 60 for 3 minutes", repeat="job")
    await again(190)
    await again(190)
    check("once per print job", len(log) == 1, log)
    h._job_number += 1
    await again(190)
    check("...again in the next", len(log) == 2, log)
    log.clear()
    custom(h, when=f"{BED} > 60 for 3 minutes", repeat="minutes",
           repeat_minutes=30)
    await again(190)
    check("at most every 30 minutes: not yet", not log, log)
    await looks(h, 1800)
    await again(190)
    check("...after them, again", len(log) == 1, log)

    print("The preview")

    async def preview(comp, text, key="custom_hot"):
        return await comp._ep_preview(T.WebRequest("POST", {
            "key": key, "title": "x", "contents": "", "when": text}))
    r = await preview(h, f"{BED} > 65 for 3 minutes")
    check("true now, not saved: would count from the save",
          r["when_now"] is False and r["holds"] == [{
              "time": "3 minutes", "now": True, "done": False,
              "so_far": ""}], r)
    await again(75)
    r = await preview(h, f"{BED} > 60 for 3 minutes")
    check("saved: how long it has been true",
          r["holds"] and r["holds"][0]["so_far"] == "1m", r)
    r = await preview(h, f"{BED} > 60 for 3 minutes", "custom_hot@layer")
    check("at an event: the message", r["error"] and r["error"]["message"]
          == pn.i18n.t("srv.tmpl.hold_poll"), r)
    r = await preview(h, f"{BED} > 60")
    check("without one: as before",
          r["when_now"] is True and r["holds"] == [], r)


async def test_restart_soon():
    print("A restart soon after it was sent")
    T.reset_world()
    log = []
    _server, c = await new(log)
    path = c._holds_path
    if os.path.exists(path):
        os.remove(path)
    text = f"{BED} > 60 for 20 seconds"
    custom(c, when=text)
    T.STATE["heater_bed"] = {"temperature": 50.}
    await looks(c, 10)
    T.STATE["heater_bed"]["temperature"] = 70.
    await looks(c, 25)
    check("sent", len(log) == 1, log)
    T.STATE["heater_bed"]["temperature"] = 50.
    await looks(c, 5)
    wrote = os.stat(path).st_mtime_ns
    await looks(c, 40)
    check("turned false: no write within the minute",
          os.stat(path).st_mtime_ns == wrote)
    await looks(c, 20)          # (false is written here)
    check("...but after it", json.load(open(path)) == {}, open(path).read())
    T.STATE["heater_bed"]["temperature"] = 70.
    await looks(c, 25)
    check("sent again, seconds after the last write", len(log) == 2, log)
    kept = json.load(open(path))
    check("written at once", kept.get("hot", {}).get("held") == [0], kept)
    log2 = []
    _s, d = await new(log2)
    custom(d, when=text)
    await looks(d, 120)
    check("after the restart: not sent again", not log2, log2)
    wrote = os.stat(path).st_mtime_ns
    await looks(d, 300)
    check("and not written again while nothing changes",
          os.stat(path).st_mtime_ns == wrote)

    # A disk that can't be written: not tried at every look
    tries = []
    real = pn.os.replace

    def full(*a):
        if a[1] != path:
            return real(*a)
        tries.append(a)
        raise OSError("full")
    T.STATE["heater_bed"]["temperature"] = 50.
    await looks(d, 70)
    T.STATE["heater_bed"]["temperature"] = 70.
    pn.os.replace = full
    try:
        await looks(d, 50)
    finally:
        pn.os.replace = real
    check("a write that fails: once, then a minute's wait",
          len(tries) == 1, len(tries))


def main():
    pn.time = CLOCK
    test_reading()
    test_times()
    asyncio.run(test_component())
    asyncio.run(test_restart_soon())
    print(f"{T._passes} passed, {T._failures} failed"
          if hasattr(T, "_passes") else "done")
    return 1 if getattr(T, "_failures", 0) else 0


if __name__ == "__main__":
    sys.exit(main())
