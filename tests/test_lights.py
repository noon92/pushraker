#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Turn on light for pictures (pushraker/lights.py), against a stand-in
Klipper whose SET_LED can be slow, fail, or run long after it was asked.

  python3 tests/test_lights.py
"""

import asyncio
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
os.environ.pop("PUSHRAKER_PARITY", None)
import test_pushraker as tp  # noqa: E402
os.environ.pop("PUSHRAKER_PARITY", None)
from pushraker import extensions, lights, printers  # noqa: E402
from pushraker import settings as st  # noqa: E402

pn = tp.pn
JobEvent = tp.JobEvent
_passes = _failures = 0
OFF, WHITE, FULL = (0., 0., 0., 0.), (0., 0., 0., 1.), (.01, 0., 0., 1.)
WORK = tempfile.mkdtemp(prefix="lights_")


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:500]}")


# Everything ten times as fast
FAST = dict(ON_WAIT=.3, RUSH_WAIT=.05, EXPOSURE=.15, LINGER=.2, ASK_WAIT=.2,
            CLOSE_WAIT=.2, LATE_EVERY=.1, LATE_MAX=3.)
for k, v in FAST.items():
    setattr(lights, k, v)


class Klipper:
    """One light. Commands run one after the other, each when the queue is
    free (`gate`), as Klipper's G-code does."""

    def __init__(self, was=OFF, leds=1):
        self.now = [was] * leds
        self.log = []           # every state it was set to
        self.gate = asyncio.Event()
        self.gate.set()
        self.turn = asyncio.Lock()
        self.up = True
        self.fails = None
        self.asked = 0

    def run(self, text):
        for line in text.split("\n"):
            m = re.fullmatch(
                r"SET_LED LED=(\S+) RED=(\S+) GREEN=(\S+) BLUE=(\S+) "
                r"WHITE=(\S+)(?: INDEX=(\d+))? SYNC=0 TRANSMIT=([01])", line)
            assert m, line
            c = tuple(float(x) for x in m.groups()[1:5])
            if m.group(6):
                self.now[int(m.group(6)) - 1] = c
            else:
                self.now = [c] * len(self.now)
        self.log.append(list(self.now))

    async def queue(self, text):
        async def later():
            async with self.turn:
                await self.gate.wait()
                if self.fails:
                    raise self.fails
                self.run(text)
        # (Klipper runs it whether or not anybody still waits)
        await asyncio.shield(asyncio.ensure_future(later()))

    async def free(self):
        async def later():
            async with self.turn:
                await self.gate.wait()
        await asyncio.shield(asyncio.ensure_future(later()))


class Kept:
    rec = None


def light(k, direct=False, kept=None, name="led chamber_led",
          section={"white_pin": "PA10"}):
    kept = kept or Kept()

    async def ask(name):
        k.asked += 1
        return [list(c) for c in k.now] if k.up else None

    async def send(name, want):
        if direct:
            if k.fails:
                raise k.fails
            k.now = list(want)
            k.log.append(list(want))
            return
        await k.queue(lights.script(name, want))

    async def config(name):
        if isinstance(section, Exception):
            raise section
        return section

    async def store(rec):
        kept.rec = json.loads(json.dumps(rec))
    x = lights.PictureLight(
        lambda: name, ask, send, lambda: direct, k.free,
        lambda: k.up,
        lambda co: asyncio.ensure_future(co), store, lambda: kept.rec,
        config)
    x.kept = kept
    return x


async def picture(x, took=.02, **kw):
    """One picture: (the light was on, how long it was waited for)."""
    began = time.monotonic()
    async with x.on(**kw) as lit:
        waited = time.monotonic() - began
        await asyncio.sleep(took)
    return lit, waited


def objects(name):
    with open(os.path.join(HERE, "fixtures", f"objects-{name}.json")) as fh:
        objs = json.load(fh)
    objs = objs.get("result", objs) if isinstance(objs, dict) else objs
    return objs.get("objects", objs) if isinstance(objs, dict) else objs


def harness(key, objs):
    return extensions.REGISTRY.module(key).PRINTER(objs)


async def test_names():
    print("Which light: the one the harness names, and no other")
    for key, name, want in (
            ("flashforge", "flashforge-ad5x-zmod", "led chamber_led"),
            ("flashforge", "flashforge-ad5x-kiln", "led chamber_led"),
            ("flashforge", "flashforge-creator5-zmod", "led chamber_led"),
            ("qidi", "qidi-q2-happy-hare", "output_pin caselight"),
            ("flsun_t1", "flsun-t1-pro", "t1_box_light"),
            # (it has an output pin LED, which isn't its light)
            ("creality", "creality-hi", "creality_light")):
        objs = objects(name)
        got = harness(key, objs).light()
        check(f"{name}: {want}", got == want, got)
    for objs in (["led chamber_led"], ["neopixel caselight"],
                 ["output_pin LED"], ["output_pin caselight"],
                 objects("generic")):
        got = printers.Printer(objs).light()
        check(f"no harness, {objs[0]}...: none", got == "", got)
    for key, objs in (("flashforge", ["extruder", "led other_light"]),
                      ("qidi", ["output_pin LED"]),
                      ("elegoo_neptune4", ["output_pin Part_Light"]),
                      ("snapmaker_u1", ["led chamber_led"])):
        got = harness(key, objs).light()
        check(f"{key}, without the light its harness names: none",
              got == "", got)
    n4 = harness("elegoo_neptune4",
                 ["output_pin Part_Light", "output_pin Frame_Light"])
    check("the Neptune 4: the one on its frame", n4.light()
          == "output_pin Frame_Light", n4.light())
    u1 = extensions.REGISTRY.module("snapmaker_u1").PRINTER(
        ["print_task_config", "led cavity_led"])
    check("the Snapmaker U1: its own, by its own request", u1.light()
          == "led cavity_led" and u1.light_direct and u1.light_requests(
              "led cavity_led", [(1.,) * 4]) == [("/printer/control/led", {
                  "led": "cavity_led", "red": 1., "green": 1., "blue": 1.,
                  "white": 1., "index": 1, "transmit": 1, "SYNC": 0})])
    p = harness("flashforge", ["led chamber_led"])
    p.klipper = False
    check("not a Klipper printer: none", p.light() == "")
    c = [(1., 0., 0., 0.), (.25, 0., 0., 0.), (1., 0., 0., 0.)]
    check("several LEDs, each as it was", lights.script("neopixel light", c)
          == "SET_LED LED=light RED=1 GREEN=0 BLUE=0 WHITE=0 SYNC=0 "
          "TRANSMIT=0\nSET_LED LED=light RED=0.25 GREEN=0 BLUE=0 WHITE=0 "
          "INDEX=2 SYNC=0 TRANSMIT=1", lights.script("neopixel light", c))


async def test_plain():
    print("On, the picture, as it was")
    for direct in (False, True):
        way = "its own request" if direct else "SET_LED"
        was = (.1, .2, .333333, 0.)
        k = Klipper(was)
        x = light(k, direct)
        lit, waited = await picture(x)
        check(f"{way}: on, the exposure waited for", lit and
              lights.EXPOSURE <= waited < lights.ON_WAIT, waited)
        check("...the state before is kept meanwhile",
              x.kept.rec and x.kept.rec["before"] == [list(was)], x.kept.rec)
        await parts.pause(.5)
        check("...then exactly as before", len(k.log) == 2 and
              lights.same(k.now, [was]) and x.kept.rec is None, k.log)
    k = Klipper(WHITE)
    lit, waited = await picture(light(k))
    await parts.pause(.4)
    check("at full already: nothing is sent, nothing waited for",
          lit and k.log == [] and waited < .1, (k.log, waited))
    k = Klipper(OFF, leds=3)
    k.now = [OFF, (.5, .5, .5, 0.), OFF]
    x = light(k)
    await picture(x)
    await parts.pause(.5)
    check("several LEDs: each as it was", k.log == [
        [FULL] * 3, [OFF, (.5, .5, .5, 0.), OFF]], k.log)
    k = Klipper()
    x = light(k)
    with contextlib.suppress(ValueError):
        async with x.on():
            raise ValueError("the camera")
    await parts.pause(.5)
    check("a picture that fails: as it was", k.now == [OFF]
          and len(k.log) == 2, k.log)
    k = Klipper()
    x = light(k)
    t = asyncio.ensure_future(picture(x, took=5))
    await parts.pause(.3)
    t.cancel()
    await parts.pause(.5)
    check("...or is given up", k.now == [OFF] and len(k.log) == 2, k.log)


async def test_colours():
    print("Never all four colours")
    rgb, both = (1., 1., 1., .01), (0., 0., 0., .99)
    for name, section, want in (
            ("led x_light", {"white_pin": "PA1"}, FULL),
            ("led x_light", {"red_pin": "PA1", "green_pin": "PA2",
                             "blue_pin": "PA3"}, rgb),
            ("led x_light", {"red_pin": "PA1", "white_pin": "PA2"},
             (0., .01, 0., 1.)),
            ("led x_light", {"red_pin": "PA1", "green_pin": "PA2",
                             "blue_pin": "PA3", "white_pin": "PA4"}, both),
            ("neopixel light", {}, rgb),
            ("neopixel light", {"color_order": ["GRB"]}, rgb),
            ("neopixel light", {"color_order": "GRBW"}, both),
            ("neopixel light", {"color_order": ["GRBW"]}, both),
            ("dotstar light", {}, rgb),
            ("pca9533 light", {}, both),
            ("pca9632 light", {"color_order": "RGBW"}, both),
            ("neopixel light", None, rgb),
            ("neopixel light", OSError("no answer"), rgb)):
        k = Klipper(OFF, leds=1 if name[:3] in ("led", "pca") else 2)
        x = light(k, name=name, section=section)
        x._send = lambda n, w, real=x._send: real("led chamber_led", w)
        lit, _ = await picture(x)
        await parts.pause(.4)
        n = len(k.now)
        check(f"{name} {section!r}", lit and k.log == [[want] * n, [OFF] * n],
              k.log)
    got = lights.on_from([OFF, OFF], lights.channels(
        "neopixel light", {"color_order": ["GRB", "GRBW"]}, 2))
    check("a chain of two kinds: each its own", got == [rgb, both], got)
    k = Klipper(WHITE, 2)
    await picture(light(k, name="neopixel light", section=None))
    check("not known, white shining: left as bright as it is", k.log == [])
    k = Klipper((0., 0., 0., .5), 2)
    x = light(k, name="neopixel light", section=None)
    await picture(x)
    check("...or white turned up", k.log == [[both] * 2], k.log)
    await parts.pause(.4)
    # Somebody sets the same light to full meanwhile
    for section, by in (({"color_order": "GRBW"}, WHITE),
                        ({}, (1., 1., 1., 0.))):
        k = Klipper()
        x = light(k, name="neopixel light", section=section)
        async with x.on():
            k.now = [by]
        await parts.pause(.5)
        check(f"set to full by another, {by}: left", k.now == [by], k.log)
    kept = Kept()
    kept.rec = {"light": "led chamber_led", "before": [list(OFF)],
                "sure": True}
    k = Klipper((1., 1., 1., 1.))
    await light(k, kept=kept).recover()
    check("left on by a build that set all four: put back", k.now == [OFF])


async def test_long_soak():
    print("Klipper busy for longer than anything waits")
    k = Klipper()
    x = light(k)

    async def free():
        await asyncio.wait_for(k.free(), .1)
    x._free = free
    old = lights.LATE_MAX, getattr(lights, "LATE_SURE", 0)
    lights.LATE_MAX, lights.LATE_SURE = .3, .1
    try:
        async with x.on():
            k.gate.clear()
        await parts.pause(1.2)
        on = k.now == [FULL]
        k.gate.set()
        await parts.pause(.4)
        check("put back all the same", on and k.now == [OFF]
              and x.kept.rec is None, k.log)
    finally:
        lights.LATE_MAX, lights.LATE_SURE = old


async def test_between():
    print("The printer sets it just before Pushraker does")
    for by, last in ((WHITE, WHITE), ((0., 0., 0., .4), (0., 0., 0., .4))):
        k = Klipper()
        x = light(k)
        real, n = x._store, [0]

        async def store(rec):
            await real(rec)
            n[0] += 1
            if n[0] == 1:
                k.now = [by]
        x._store = store
        lit, _ = await picture(x)
        await parts.pause(.5)
        check(f"to {by[3]:g}: so again after the picture", lit
              and k.now == [last] and x.kept.rec is None, (k.now, k.log))


async def test_several():
    print("Several pictures")
    k = Klipper()
    x = light(k)
    got = await asyncio.gather(*(picture(x, .05 * n) for n in range(1, 5)))
    await picture(x)
    await parts.pause(.1)
    got.append(await picture(x))
    await parts.pause(.5)
    check("at once and one after another: on once, off once",
          all(l for l, _ in got) and k.log == [[FULL], [OFF]], k.log)
    lit, _ = await picture(x)
    await parts.pause(.5)
    check("one later: again", lit and len(k.log) == 4 and k.now == [OFF])
    # One that comes just as the light goes off
    k = Klipper()
    x = light(k)
    await picture(x)
    real = x._send

    async def slow(*a):
        await parts.pause(.1)
        await real(*a)
    x._send = slow
    while not x._leaving:
        await asyncio.sleep(.005)
    lit, _ = await picture(x)
    await parts.pause(.6)
    check("one as the light is being put back: on again, then off",
          lit and k.log == [[FULL], [OFF], [FULL], [OFF]], (lit, k.log))


async def test_changed():
    print("Somebody else sets it")
    for name, by in (("off", OFF), ("another brightness", (0., 0., 0., .4)),
                     ("full, by another program", WHITE)):
        k = Klipper((0., 0., 0., .1))
        x = light(k, True)
        async with x.on():
            k.now = [by]
        await parts.pause(.5)
        check(f"{name}: left as they set it", k.now == [by]
              and k.log == [[FULL]] and x.kept.rec is None, (k.now, k.log))


async def test_late():
    print("Klipper is busy (heating, homing)")
    k = Klipper()
    k.gate.clear()
    x = light(k)
    lit, waited = await picture(x)
    check("the picture goes without the light, after ON_WAIT",
          not lit and .25 < waited < .45, (lit, waited))
    lit, waited = await picture(x)
    check("...the next doesn't wait again", not lit and waited < .1, waited)
    await parts.pause(.6)
    check("...nothing yet", k.log == [])
    k.gate.set()
    await parts.pause(.8)
    check("...nor once Klipper is free: no picture waits for it any more",
          k.log == [] and x.kept.rec is None, k.log)
    # On, then a macro that sets the light itself (PRINT_END)
    k = Klipper((0., 0., 0., .5))
    x = light(k)
    async with x.on():
        k.gate.clear()
    await parts.pause(.5)
    check("a macro runs: still on", k.now == [FULL] and len(k.log) == 1)
    k.now = [OFF]
    k.gate.set()
    await parts.pause(.5)
    check("...which switched it off: left off, not back at half",
          k.now == [OFF] and k.log == [[FULL]], k.log)
    # ...and a picture while it waits to be put back
    k = Klipper()
    x = light(k)
    async with x.on():
        k.gate.clear()
    await parts.pause(.4)
    async with x.on() as lit:
        k.gate.set()
        await parts.pause(.3)
        still = k.now == [FULL]
    await parts.pause(.6)
    check("a picture meanwhile: with the light, off after it", lit and still
          and k.log == [[FULL], [OFF]], (lit, still, k.log))
    # Printing: the file's lines one after the other, ours in between
    k = Klipper()
    x = light(k)
    done = False

    async def lines():
        while not done:
            async with k.turn:
                await asyncio.sleep(.02)
    t = asyncio.ensure_future(lines())
    await asyncio.sleep(.03)
    lit, waited = await picture(x)
    await parts.pause(.6)
    done = True
    await t
    check("busy with a print's moves: on within a moment, then off", lit
          and waited < lights.ON_WAIT and k.log == [[FULL], [OFF]],
          (lit, waited, k.log))
    # Still busy when the next picture's light could be on
    k = Klipper()
    k.gate.clear()
    x = light(k)
    t = asyncio.ensure_future(picture(x))
    await parts.pause(.1)
    k.gate.set()
    lit, waited = await t
    await parts.pause(.5)
    check("in time: with the light", lit and k.log == [[FULL], [OFF]], waited)


async def test_fails():
    print("It can't be set")
    k = Klipper()
    k.fails = RuntimeError("Unknown LED")
    x = light(k)
    lit, waited = await picture(x)
    await parts.pause(.4)
    check("refused: the picture without it, nothing left to undo",
          not lit and waited < .2 and x.kept.rec is None and k.log == [],
          (lit, waited, x.kept.rec))
    k = Klipper()
    k.up = False
    lit, waited = await picture(light(k))
    check("Klipper not ready: nothing asked, nothing sent",
          not lit and k.asked == 0 and k.log == [] and waited < .1)
    # The answer never comes, but the command ran later
    k = Klipper()
    k.fails = asyncio.TimeoutError()
    x = light(k)
    await picture(x)
    check("no answer: kept in mind", x.kept.rec
          and not x.kept.rec["sure"], x.kept.rec)
    k.fails = None
    k.now = [FULL]
    await parts.pause(.5)
    check("...and put back when it has run", k.now == [OFF]
          and x.kept.rec is None, (k.now, x.kept.rec))
    # Klipper stops while it is on, and answers again
    k = Klipper()
    x = light(k)
    async with x.on():
        k.up = False
    await parts.pause(.5)
    check("Klipper gone while it is on: no command", k.log == [[FULL]]
          and x.kept.rec, k.log)
    k.up = True
    await x.recover()
    check("...put back when it is ready", k.now == [OFF]
          and x.kept.rec is None, k.log)


async def test_rush():
    print("Before the printer parks: nothing waits")
    k = Klipper()
    lit, waited = await picture(light(k, True), rush=True)
    check("set at once: on, no wait for the exposure", lit and waited < .1,
          (lit, waited))
    k = Klipper()
    k.gate.clear()
    lit, waited = await picture(light(k), rush=True)
    await parts.pause(.3)
    check("by G-code: the macro is running, so not even asked for",
          not lit and waited < .05 and k.asked == 0, (lit, waited))
    k = Klipper()
    x = light(k)
    async with x.on():
        k.gate.clear()
        lit, waited = await picture(x, rush=True)
    k.gate.set()
    await parts.pause(.5)
    check("on ahead: with the light, at once", lit and waited < .05
          and k.log == [[FULL], [OFF]], (lit, waited))


async def test_restart():
    print("A restart while it is on")
    path = os.path.join(WORK, "d", "light.json")
    lights.save(path, {"light": "led x", "before": [list(OFF)],
                       "sure": True})
    check("the file: written, read, removed", lights.load(path)["light"]
          == "led x" and (lights.save(path, None),
                          lights.load(path))[1] is None)
    for name, now, sure, want in (
            ("as Pushraker set it: put back", FULL, True, OFF),
            ("set by somebody since: left", (0., 0., 0., .5), True,
             (0., 0., 0., .5)),
            ("the printer's own state after its restart: left", OFF, True,
             OFF)):
        kept = Kept()
        kept.rec = {"light": "led chamber_led", "before": [list(OFF)],
                    "set": [list(FULL)], "sure": sure}
        k = Klipper(now)
        await light(k, kept=kept).recover()
        check(name, k.now == [want] and kept.rec is None, (k.now, kept.rec))
    kept = Kept()
    kept.rec = {"light": "led chamber_led", "before": [list(OFF)],
                "set": [list(FULL)], "sure": False}
    k = Klipper(OFF)
    await light(k, kept=kept).recover()
    await parts.pause(.2)
    k.run("SET_LED LED=chamber_led RED=0.01 GREEN=0 BLUE=0 WHITE=1 SYNC=0 "
          "TRANSMIT=1")
    await parts.pause(.4)
    check("a command from before the restart that runs only now: put back",
          k.now == [OFF] and kept.rec is None, (k.log, kept.rec))
    k = Klipper()
    x = light(k)
    t = asyncio.ensure_future(picture(x, took=5))
    await parts.pause(.3)
    await x.close()
    t.cancel()
    check("Moonraker closing: put back first", k.now == [OFF]
          and x.kept.rec is None, k.log)
    k = Klipper()
    x = light(k)
    t = asyncio.ensure_future(picture(x, took=5))
    await parts.pause(.3)
    k.gate.clear()
    began = time.monotonic()
    await x.close()
    t.cancel()
    check("...closing isn't held up by a busy Klipper; the file stays",
          time.monotonic() - began < .4 and x.kept.rec, x.kept.rec)
    k.gate.set()


# ---- in the component -----------------------------------------------------

class Client:
    """Moonraker's connection, its HTTP side: the U1's light."""

    def __init__(self, has):
        self.sent, self.has, self.looked = [], has, 0
        self.connected = asyncio.Event()
        self.connected.set()

    async def call(self, *a, **k):
        return {}

    async def close(self):
        pass

    async def http_json(self, method, path, json=None):
        if method == "PUT" or not self.has:
            self.looked += method == "PUT"
            e = RuntimeError("refused")
            e.code = 405 if self.has else 404
            raise e
        self.sent.append((method, path, json))
        tp.STATE["led cavity_led"] = {"color_data": [[
            json[k] for k in ("red", "green", "blue", "white")]]}
        return {"state": "success"}


async def world(on=True, has=False, rows=("complete",)):
    """A U1; `has`: its firmware has the light's own request (the one
    measured hasn't)."""
    tp.reset_world()
    k = Klipper()

    real = k.run

    def run(text):
        real(text)
        tp.STATE["led cavity_led"] = {"color_data": [list(k.now[0])]}
    k.run = run

    async def run_gcode(self, script, default=None):
        tp.GCODE.append(script)
        if script == "":
            await k.free()
        elif script.startswith("SET_LED"):
            await k.queue(script)
    tp.Klippy.run_gcode = run_gcode
    log = []
    tp.STATE["led cavity_led"] = {"color_data": [list(OFF)]}
    tp.STATE["configfile"] = {"settings": {"led cavity_led": {
        "white_pin": "PA10", "cycle_time": .003333}}}
    server, c = tp.make({}, {r: [("ntfy", tp.FakeService(log, "ntfy"),
                                  False)] for r in rows})
    del c._fetch_snapshot               # the real one
    server.client = Client(has)
    c.k = k
    c.settings = dict(c.settings or {}, picture_light=on)
    c.snapshot_url = "http://127.0.0.1/cam.jpg"
    c.seen = []

    def shot(quiet=False, url=None, *_):
        c.seen.append(tuple(tp.STATE["led cavity_led"]["color_data"][0]))
        return tp.snapshot_file()
    c._fetch_snapshot_sync = shot
    tp.STATE["print_stats"] = tp.ps("standby")
    await server.handlers["server:klippy_ready"]()
    await asyncio.sleep(.05)
    c._light_look()
    await asyncio.sleep(.02)
    server.client.sent.clear()
    tp.GCODE.clear()
    return server, c, log


async def test_pin():
    print("A light that is an output pin")
    want = lights.pin_script
    check("its command", want("output_pin LED", [(0., 0., 0., 1.)], {})
          == "SET_PIN PIN=LED VALUE=1"
          and want("output_pin caselight", [(0., 0., 0., .99)],
                   {"pwm": True, "scale": 255.})
          == "SET_PIN PIN=caselight VALUE=252.45")
    pn.LIGHT_PIN_WAIT, pn.LIGHT_PIN_LOOK = .3, .01
    for section, was, lit in (
            ({"pwm": False, "value": 0.}, 0., 1.),
            ({"pwm": True, "scale": 1.}, .25, .99)):
        server, c, _ = await world()
        name = "output_pin LED"
        c.printer = printers.Printer(["extruder", name])
        c.printer.picture_light = name
        c._light_section = {}
        tp.STATE["configfile"] = {"settings": {name.lower(): section}}
        tp.STATE[name] = {"value": was}
        tp.STATE["toolhead"] = {"print_time": 5.2,
                                "estimated_print_time": 5.}
        mode = {"late": .05, "never": False}

        async def run_gcode(self, text, default=None):
            tp.GCODE.append(text)
            if text.startswith("SET_PIN") and not mode["never"]:
                # Klipper answers at once; the pin follows the planned moves
                asyncio.get_event_loop().call_later(
                    mode["late"], tp.STATE[name].update,
                    {"value": float(text.rsplit("=", 1)[1])})
        tp.Klippy.run_gcode = run_gcode
        c._fetch_snapshot_sync = lambda quiet=False, url=None, *_: (
            c.seen.append(tp.STATE[name]["value"]), tp.snapshot_file())[1]
        t = time.monotonic()
        await c._fetch_snapshot()
        took = time.monotonic() - t
        kind = "dims" if section["pwm"] else "on or off"
        check(f"{kind}: on for the picture, once it is really on",
              c.seen == [lit] and took >= .2 + lights.EXPOSURE,
              (c.seen, took))
        await parts.pause(.8)
        check("...then as it was", tp.STATE[name]["value"] == was
              and [x for x in tp.GCODE if x] == [
                  f"SET_PIN PIN=LED VALUE={lit:g}",
                  f"SET_PIN PIN=LED VALUE={was:g}"], tp.GCODE)
        tp.GCODE.clear()
        tp.STATE[name]["value"] = 1.
        await c._fetch_snapshot()
        await parts.pause(.5)
        check("...on already: left alone", not [
            x for x in tp.GCODE if x] and tp.STATE[name]["value"] == 1.,
            tp.GCODE)
        # It changes only after the picture was given up on
        tp.STATE[name]["value"], mode["late"] = was, .5
        await c._fetch_snapshot()
        await parts.pause(1.5)
        check("...one that changes too late: put back all the same",
              tp.STATE[name]["value"] == was, tp.STATE[name])
        tp.GCODE.clear()
        c.settings["picture_light"] = False
        await c._fetch_snapshot()
        check("...at No: nothing sent", not tp.GCODE, tp.GCODE)
        c.settings["picture_light"] = True
        for bad in ({"static_value": 1.}, None):
            c._light_section = {}
            tp.STATE["configfile"] = {"settings": {name.lower(): bad}
                                      if bad else {}}
            await c._fetch_snapshot()
        check("...fixed, or its configuration not read: nothing sent",
              not [x for x in tp.GCODE if x], tp.GCODE)
        await c.close()


async def with_printer(printer, name, was):
    """The component with another printer's harness; `name`: its light's
    object, if it has one."""
    server, c, _ = await world()
    c.printer = printer
    c._light_section = {}
    if name:
        tp.STATE[name] = {"value": was}
    tp.STATE["toolhead"] = {"print_time": 5., "estimated_print_time": 5.}
    return server, c


async def test_own_gcode():
    print("A light with a G-code command of its own (FLSUN T1, T1 Pro)")
    real = pn.LIGHT_PIN_WAIT, pn.LIGHT_PIN_LOOK
    pn.LIGHT_PIN_WAIT, pn.LIGHT_PIN_LOOK = .3, .01
    name = "t1_box_light"
    _, c = await with_printer(harness("flsun_t1", objects("flsun-t1-pro")),
                              name, 0)
    does = {"it": True}

    async def run_gcode(self, text, default=None):
        tp.GCODE.append(text)
        if text.startswith("F106"):
            if does["it"] == "refuse":
                raise RuntimeError("Unknown command")
            if does["it"]:
                tp.STATE[name] = {"value": int(text[-1])}
    tp.Klippy.run_gcode = run_gcode
    c._fetch_snapshot_sync = lambda quiet=False, url=None, *_: (
        c.seen.append(tp.STATE[name]["value"]), tp.snapshot_file())[1]
    sent = lambda: [x for x in tp.GCODE if x]
    await c._fetch_snapshot()
    await parts.pause(.6)
    check("on, the picture, off", c.seen == [1]
          and sent() == ["F106 S1", "F106 S0"]
          and tp.STATE[name]["value"] == 0, (c.seen, sent()))
    tp.GCODE.clear()
    tp.STATE[name] = {"value": 1}
    await c._fetch_snapshot()
    await parts.pause(.5)
    check("on already: left alone", not sent(), sent())
    tp.STATE[name] = {"value": 0}
    does["it"] = "refuse"
    began = time.monotonic()
    path = await c._fetch_snapshot()
    check("refused: the picture without it", path and c.seen[-1] == 0
          and time.monotonic() - began < .3)
    await parts.pause(.5)
    does["it"] = False
    began = time.monotonic()
    path = await c._fetch_snapshot()
    check("nothing happens: the picture without it, in time", path
          and time.monotonic() - began < 1., time.monotonic() - began)
    does["it"] = True
    await parts.pause(1.)
    tp.GCODE.clear()
    c.settings["picture_light"] = False
    await c._fetch_snapshot()
    check("at No: nothing sent", not tp.GCODE, tp.GCODE)
    await c.close()
    # (the command that never took hold is still written down, for the next
    # start: not for the next test's printer)
    if os.path.exists(c._light_path):
        os.remove(c._light_path)
    pn.LIGHT_PIN_WAIT, pn.LIGHT_PIN_LOOK = real


class Hi:
    """The Creality Hi's own program: its WebSocket with lightSw."""

    def __init__(self):
        self.on, self.sets, self.opened = 0, [], 0
        self.does = ""          # "silent", "refuse" (closes), "deaf" (says
        #                         how it is, does nothing)
        self.slow = 0.          # seconds before it answers the greeting

    async def start(self):
        from fakeweb import web
        app = web.Application()
        app.router.add_get("/", self._ws)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        return site.port

    async def _ws(self, request):
        from fakeweb import web
        self.opened += 1
        if self.does == "refuse":
            raise web.HTTPForbidden()
        if self.slow:
            await asyncio.sleep(self.slow)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if self.does != "silent":
            await ws.send_str("not json")
            await ws.send_json({"nozzleTemp": "25.0"})
            await ws.send_json({"lightSw": self.on, "model": "F018"})
        async for m in ws:
            d = json.loads(m.data)
            assert d["method"] == "set" and list(d["params"]) == ["lightSw"]
            self.sets.append(d["params"]["lightSw"])
            if not self.does:
                await asyncio.sleep(.03)
                self.on = d["params"]["lightSw"]
                await ws.send_json({"lightSw": self.on})
        return ws


async def test_hi():
    print("A light another program on the printer has (Creality Hi)")
    hi = Hi()
    port = await hi.start()
    mod = extensions.REGISTRY.module("creality")
    was = {k: getattr(mod, k) for k in (
        "LIGHT_PORT", "LIGHT_WAIT", "LIGHT_SET_WAIT")}
    mod.LIGHT_PORT, mod.LIGHT_WAIT, mod.LIGHT_SET_WAIT = port, .6, .8
    # (a real connection: twice as fast only, or a busy computer is too slow)
    lights.ASK_WAIT, lights.ON_WAIT, lights.CLOSE_WAIT = 1., 1.5, 1.
    try:
        _, c = await with_printer(mod.PRINTER(objects("creality-hi")), "", 0)
        c._fetch_snapshot_sync = lambda quiet=False, url=None, *_: (
            c.seen.append(hi.on), tp.snapshot_file())[1]
        c.settings["picture_light"] = False
        await c._fetch_snapshot()
        check("at No: not even connected to", hi.opened == 0
              and not tp.GCODE)
        c.settings["picture_light"] = True
        env = await c._env()
        check("the page: the setting, without the line about an MMU",
              env.picture_light and not env.mmu)
        await c._fetch_snapshot()
        await parts.pause(.7)
        check("on, the picture, off; nothing goes to Klipper",
              c.seen[-1] == 1 and hi.sets == [1, 0] and hi.on == 0
              and not any(tp.GCODE), (c.seen, hi.sets, tp.GCODE))
        hi.sets.clear()
        hi.on = 1
        await c._fetch_snapshot()
        await parts.pause(.6)
        check("on already: left alone", hi.sets == [] and hi.on == 1)
        hi.on = 0
        for does in ("refuse", "silent"):
            hi.does, hi.opened, c._light_deaf = does, 0, 0.
            began = time.monotonic()
            path = await c._fetch_snapshot()
            took = time.monotonic() - began
            n = hi.opened
            for _ in range(3):
                await c._fetch_snapshot()
            check(f"{does}: the picture without it, and the next ones "
                  "don't ask again", path and took < 2. and n == 1
                  and hi.opened == 1 and hi.sets == []
                  and c.seen[-1] == 0, (took, n, hi.opened))
        # (a printer too busy to answer the greeting in time)
        def left():
            return len([t for t in asyncio.all_tasks()
                        if "receive_frame" in t.get_coro().__qualname__])
        hi.does, hi.slow, c._light_deaf = "", mod.LIGHT_WAIT + .3, 0.
        for _ in range(4):
            try:
                await c.printer.light_read()
            except asyncio.TimeoutError:
                pass
        hi.slow = 0.
        for _ in range(40):
            await asyncio.sleep(.1)
            if not left():
                break
        check("an answer that comes too late: no connection stays open",
              left() == 0, left())
        hi.does, c._light_deaf = "deaf", 0.
        began = time.monotonic()
        await c._fetch_snapshot()
        took = time.monotonic() - began
        n = len(hi.sets)
        await c._fetch_snapshot()
        check("told, and nothing changes: in time, and not told to again",
              took < 2.5 and hi.sets.count(1) == 1 == n, (took, hi.sets))
        hi.does = ""
        await parts.pause(1.)
        # On long after: a restart in between
        hi.on, hi.sets, c._light_deaf = 0, [], 0.
        async with c._light.on():
            on = hi.on
            kept = lights.load(c._light_path)
        check("on, and written down meanwhile", on == 1 and kept
              and kept["light"] == "creality_light", (on, kept))
        await c.close()
        check("Pushraker closing: off", hi.on == 0, hi.sets)
        _, c = await with_printer(mod.PRINTER(objects("creality-hi")), "", 0)
        hi.on = 1
        lights.save(c._light_path, kept)
        await c._light.recover()
        await parts.pause(.2)
        check("left on by a crash: off at the next start", hi.on == 0
              and not os.path.exists(c._light_path), hi.sets)
        await c.close()
    finally:
        for k, v in was.items():
            setattr(mod, k, v)
        for k in ("ASK_WAIT", "ON_WAIT", "CLOSE_WAIT"):
            setattr(lights, k, FAST[k])
        await hi.runner.cleanup()


async def test_no_harness():
    print("A printer without a harness, whose settings say Yes")
    _, c = await with_printer(
        printers.Printer(["extruder", "led chamber_led", "output_pin LED"]),
        "led chamber_led", 0)
    asked = []
    real = c._query

    async def query(o):
        asked.append(o)
        return await real(o)
    c._query = query
    path = await c._fetch_snapshot()
    await parts.pause(.4)
    check("a picture; nothing asked, nothing sent", path and not asked
          and not any(tp.GCODE), (asked, tp.GCODE))
    env = await c._env()
    check("the setting isn't shown", not env.picture_light)
    s = dict(st.defaults("X"), picture_light=True)
    view = st.public_view(s, env, False, "1")
    # As the page sends it back: without it, or as it got it
    for sent in (view, {k: v for k, v in view.items()
                        if k != "picture_light"}):
        kept = st.validate(sent, s, env)["picture_light"]
        check("...a saved Yes stays", kept is True, kept)
    await c.close()



async def test_component():
    print("In Pushraker")
    server, c, log = await world(has=True)
    check("the light's own request: found without running it",
          c._light.direct() and server.client.looked == 1
          and tp.STATE["led cavity_led"]["color_data"] == [list(OFF)])
    check("the page is told the printer has one", c.printer.light()
          == "led cavity_led" and (
              c.store is None or (await c._env()).picture_light))
    path = await c._fetch_snapshot(key="complete")
    await parts.pause(.5)
    check("a picture: light on for it, then off", path
          and c.seen == [FULL] and len(server.client.sent) == 2
          and tp.STATE["led cavity_led"]["color_data"] == [list(OFF)],
          (c.seen, server.client.sent))
    n = len(server.client.sent)
    await c._fetch_snapshot(url="http://192.0.2.7/other.jpg")
    check("a camera elsewhere: not", c.seen[-1] == OFF
          and len(server.client.sent) == n, c.seen)
    c.settings["picture_light"] = False
    asked = []
    real = c._query

    async def query(o):
        asked.append(o)
        return await real(o)
    c._query = query
    await c._fetch_snapshot()
    check("at No: nothing asked, nothing sent", not asked
          and len(server.client.sent) == n and c.seen[-1] == OFF, asked)
    # The editor, with the page's setting not saved yet
    c.settings["picture_light"] = False
    c._snapshot_why = lambda url, *_: (c._fetch_snapshot_sync(url=url), "")
    ask = dict(key="complete", image="camera")
    got = await c._ep_preview_image(tp.WebRequest(
        "POST", dict(ask, light="true")))
    check("the editor's camera picture: with the setting on the page",
          got["image"] and c.seen[-1] == FULL, c.seen)
    await parts.pause(.5)
    await c.close()
    check("nothing left on", tp.STATE["led cavity_led"]["color_data"]
          == [list(OFF)])
    # A firmware without the request
    server, c, log = await world()
    check("a U1 without it: known before the first picture",
          not c._light.direct() and server.client.looked == 1)
    await c._fetch_snapshot()
    await parts.pause(.5)
    check("...SET_LED, on and off", c.seen == [FULL]
          and [x.split(" SYNC")[0] for x in tp.GCODE if x] == [
              "SET_LED LED=cavity_led RED=0.01 GREEN=0 BLUE=0 WHITE=1",
              "SET_LED LED=cavity_led RED=0 GREEN=0 BLUE=0 WHITE=0"]
          and not server.client.sent, tp.GCODE)
    await c.close()
    server, c, log = await world(on=False)
    check("at No: not even looked for", server.client.looked == 0)
    await c.close()


async def test_print_end():
    print("A print's end")

    async def at(c, pos, pd=3600., **info):
        await c._on_status_update({
            "virtual_sdcard": {"file_position": pos},
            "print_stats": {"state": "printing", "print_duration": pd,
                            "info": info}}, 0)
        await asyncio.sleep(.03)
    led = lambda: tuple(tp.STATE["led cavity_led"]["color_data"][0])
    # (the file: G-code from byte 1000 to 11000, an hour)
    server, c, log = await world()
    await tp.start_job(server)
    await parts.pause(.1)
    await at(c, 6000)
    await at(c, 10800)
    check("a minute before the end: off", led() == OFF)
    await at(c, 10950)
    await parts.pause(.1)
    check("seconds before it: on", led() == FULL, server.client.sent)
    c.seen.clear()
    began = time.monotonic()
    c.k.gate.clear()                    # PRINT_END runs from here on
    tp.GCODE.clear()
    await server.remote["pushraker"](event="complete")
    while not c.seen and time.monotonic() - began < 2:
        await asyncio.sleep(.005)
    took = time.monotonic() - began
    check("the picture before parking: with the light, at once",
          c.seen == [FULL] and took < .1, (c.seen, took))
    await parts.pause(.6)
    check("...sent, the light still on while PRINT_END runs", log
          and led() == FULL and not any(tp.GCODE), tp.GCODE)
    c.k.gate.set()
    await parts.pause(.5)
    check("...then off", led() == OFF, led())
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, tp.ps("complete"))
    await c.close()
    for name, event in (("paused", JobEvent.PAUSED),
                        ("an error", JobEvent.ERROR)):
        server, c, log = await world()
        await tp.start_job(server)
        await parts.pause(.1)
        await at(c, 10950)
        await parts.pause(.1)
        was = led()
        await server.handlers["job_state:state_changed"](
            event, {}, tp.ps("paused"))
        await parts.pause(.6)
        check(f"{name} just before the end: off again",
              was == FULL and led() == OFF, (was, led()))
        await c.close()
    real, pn.LIGHT_AHEAD_MAX = pn.LIGHT_AHEAD_MAX, .3
    try:
        server, c, log = await world()
        await tp.start_job(server)
        await parts.pause(.1)
        await at(c, 10950)
        await parts.pause(.1)
        was = led()
        await parts.pause(.8)
        await at(c, 10960)
        check("a print that goes on: off after a while, and stays off",
              was == FULL and led() == OFF, (was, led()))
        await c.close()
    finally:
        pn.LIGHT_AHEAD_MAX = real
    # The light not on ahead (a print shorter than its estimate): PRINT_END
    # holds Klipper, so nothing may go into its queue
    server, c, log = await world()
    await tp.start_job(server)
    await parts.pause(.1)
    tp.GCODE.clear()
    c.k.gate.clear()
    await server.remote["pushraker"](event="complete")
    await parts.pause(.3)
    c.k.gate.set()
    await parts.pause(.5)
    check("not on ahead: the picture as it is, nothing sent to Klipper",
          c.seen == [OFF] and not any("SET_LED" in x for x in tp.GCODE)
          and led() == OFF, (c.seen, tp.GCODE))
    await c.close()
    server, c, log = await world(rows=("cancelled",), has=True)
    await tp.start_job(server)
    await parts.pause(.1)
    await at(c, 10950)
    check("no Print complete with a picture: not on ahead", led() == OFF)
    await server.remote["pushraker"](event="cancelled")
    await asyncio.sleep(.05)
    check("a cancel, with the light's own request: set at once", c.seen == [FULL], c.seen)
    await parts.pause(.5)
    check("...and off", led() == OFF)
    await c.close()


async def test_closing():
    print("Pushraker closing with the light on")
    led = lambda: tuple(tp.STATE["led cavity_led"]["color_data"][0])
    for has in (False, True):
        server, c, log = await world(has=has)
        await c._fetch_snapshot()
        was = led()
        began = time.monotonic()
        await c.close()
        check("put back, " + ("by its own request" if has else "by SET_LED"),
              was == FULL and led() == OFF and not os.path.exists(
                  c._light_path) and time.monotonic() - began < .4,
              (was, led()))
    server, c, log = await world()
    await c._fetch_snapshot()
    c.k.gate.clear()
    began = time.monotonic()
    await c.close()
    took = time.monotonic() - began
    check("Klipper busy: not held up, kept for the next start",
          took < .5 and os.path.exists(c._light_path), took)
    os.remove(c._light_path)
    c.k.gate.set()
    server, c, log = await world()
    await c._fetch_snapshot()
    tp.GCODE.clear()
    server.client.connected.clear()
    await c.close()
    check("Klipper not ready: nothing sent", not tp.GCODE and led() == FULL
          and os.path.exists(c._light_path), tp.GCODE)
    os.remove(c._light_path)


async def test_exit():
    print("Moonraker closing, on the printer: its API goes first")
    led = lambda: tuple(tp.STATE["led cavity_led"]["color_data"][0])
    server, c, log = await world()
    await c._fetch_snapshot()
    was = led()
    # As Moonraker does: on_exit, its connections, then close
    exits = getattr(c, "on_exit", None)
    began = time.monotonic()
    if exits is not None:
        await exits()
    server.client.connected.clear()
    await c.close()
    check("put back before it is gone", c._on_printer and was == FULL
          and led() == OFF and not os.path.exists(c._light_path)
          and time.monotonic() - began < .5, (was, led()))
    server, c, log = await world()
    await c._fetch_snapshot()
    c.k.gate.clear()
    began = time.monotonic()
    await c.on_exit()
    check("Klipper busy: Moonraker isn't held up", os.path.exists(
        c._light_path) and time.monotonic() - began < .4)
    c.k.gate.set()
    await c.close()
    with contextlib.suppress(OSError):
        os.remove(c._light_path)


async def test_camera_wait():
    print("A camera that isn't up yet")
    real, pn.PL_CAMERA_POLL = pn.PL_CAMERA_POLL, .4
    try:
        server, c, log = await world()
        n = [0]

        def shot(quiet=False, url=None, *_):
            n[0] += 1
            return tp.snapshot_file() if n[0] == 4 else                 pn.SnapshotProblem("", "not up")
        c._fetch_snapshot_sync = shot
        path = await c._wait_for_snapshot(5.)
        await parts.pause(.5)
        sent = [x for x in tp.GCODE if x]
        check("the light on once for all the tries, then off", path
              and n[0] == 4 and len(sent) == 2 and "WHITE=1" in sent[0]
              and "WHITE=0" in sent[1], (n, sent))
        await c.close()
    finally:
        pn.PL_CAMERA_POLL = real


async def test_print_start():
    print("A print's start is not its end")
    led = lambda: tuple(tp.STATE["led cavity_led"]["color_data"][0])
    real, pn.LIGHT_AHEAD_MAX = pn.LIGHT_AHEAD_MAX, .3

    async def at(c, pos, pd, **info):
        await c._on_status_update({
            "virtual_sdcard": {"file_position": pos},
            "print_stats": {"state": "printing", "print_duration": pd,
                            "info": info}}, 0)
        await parts.pause(.1)
    try:
        server, c, log = await world()
        await tp.start_job(server)
        await parts.pause(.1)
        seen = []
        for method in c._time_methods():
            c.time_left_method = method
            for pos, pd in ((1060, .15), (7000, .15), (1500, 40.)):
                await at(c, pos, pd, current_layer=1, total_layer=1)
                seen.append((method, pos, pd, led()))
        check("file read ahead, whatever the estimate, one layer: off",
              all(x[3] == OFF for x in seen) and c._ahead is None, seen)
        c.time_left_method = ""
        await at(c, 10950, 3600.)
        on = led()
        await parts.pause(.9)
        off = led()
        await at(c, 10951, 3600.)
        still = led()
        check("the limit: off, and not on again at once",
              (on, off, still) == (FULL, OFF, OFF), (on, off, still))
        await at(c, 10980, 3600.)
        c.seen.clear()
        c.k.gate.clear()
        await server.remote["pushraker"](event="complete")
        await parts.pause(.1)
        check("...on again for the real end", c.seen == [FULL], c.seen)
        c.k.gate.set()
        await parts.pause(.5)
        check("...and off", led() == OFF)
        await c.close()
        # Print complete is sent before the light was asked for
        pn.LIGHT_AHEAD_MAX = 30.
        server, c, log = await world()
        await tp.start_job(server)
        await parts.pause(.1)
        await at(c, 6000, 3600.)
        await server.remote["pushraker"](event="complete")
        await parts.pause(.5)
        await at(c, 10980, 3600.)
        check("Print complete already sent: the light isn't switched on",
              c._ahead is None and led() == OFF, (c._ahead, led()))
        # ...and one that is on all the same goes off with the print
        c._job_done_sent = False
        await at(c, 10981, 3600.)
        on = led()
        c._job_done_sent = True
        await server.handlers["job_state:state_changed"](
            JobEvent.COMPLETE, {}, tp.ps("complete"))
        await parts.pause(.6)
        check("the print over: a light still on goes off",
              (on, led()) == (FULL, OFF), (on, led()))
        await c.close()
    finally:
        pn.LIGHT_AHEAD_MAX = real


async def test_restart_picture():
    print("A restart with the light on, a picture before Klipper's ready "
          "is through")
    led = lambda: tuple(tp.STATE["led cavity_led"]["color_data"][0])
    for has in (False, True):
        server, c, log = await world(has=has)
        tp.STATE["led cavity_led"] = {"color_data": [list(FULL)]}
        c.k.now = [FULL]
        lights.save(c._light_path, {"light": "led cavity_led",
                                    "before": [list(OFF)],
                                    "set": [list(FULL)], "sure": True})

        def shot(quiet=False, url=None, *_):
            time.sleep(.2)
            c.seen.append(led())
            return tp.snapshot_file()
        c._fetch_snapshot_sync = shot

        async def run(fn, *a):
            return await asyncio.get_running_loop().run_in_executor(
                None, fn, *a)
        c.eventloop = type("L", (), {
            "run_in_thread": staticmethod(run),
            "take_picture": staticmethod(run), "create_task": staticmethod(
                lambda co: asyncio.get_running_loop().create_task(co))})()
        t = asyncio.ensure_future(c._fetch_snapshot())
        await parts.pause(.1)
        await c._light.recover()
        await t
        await parts.pause(.6)
        check("the picture with the light, then put back", c.seen == [FULL]
              and led() == OFF and not os.path.exists(c._light_path),
              (c.seen, led()))
        await c.close()


async def test_camera_name():
    print("A camera given by name")
    server, c, log = await world()
    c._on_printer, c._host = False, "192.0.2.5"
    c.snapshot_url = "http://u1.local/cam.jpg"
    asked, real = [], pn.discover.same_host
    was, pn.HOST_WAIT = pn.HOST_WAIT, .2

    async def run(fn, *a):
        return await asyncio.get_running_loop().run_in_executor(
            None, fn, *a)
    c.eventloop = type("L", (), {
        "run_in_thread": staticmethod(run),
        "take_picture": staticmethod(run), "create_task": staticmethod(
            lambda co: asyncio.get_running_loop().create_task(co))})()

    def slow(a, b):
        asked.append(a)
        time.sleep(.8)
        return True
    pn.discover.same_host = slow
    try:
        began = time.monotonic()
        await c._fetch_snapshot(rush=True)
        rush = time.monotonic() - began
        await c._fetch_snapshot()
        both = time.monotonic() - began
        check("a slow DNS: before parking not waited for, else a moment",
              rush < .15 and both < .5 and c.seen == [OFF, OFF],
              (rush, both, c.seen))
        await parts.pause(.8)
        await c._fetch_snapshot()
        check("...once it is known: with the light, asked once",
              c.seen[-1] == FULL and asked == ["u1.local"], asked)
        await parts.pause(.5)
        # DNS without an answer: asked again for the next picture
        c._same_host = {}
        pn.discover.same_host = lambda a, b: None
        await c._fetch_snapshot()
        none = c.seen[-1]
        pn.discover.same_host = lambda a, b: True
        await c._fetch_snapshot()
        check("no answer: without the light, and asked again", none == OFF
              and c.seen[-1] == FULL, c.seen)
        await parts.pause(.5)
        real_ips = pn.discover.socket.getaddrinfo

        def dns(host, *_a):
            if host == "u1.local":
                raise OSError("no DNS")
            return [(0, 0, 0, "", (host, 0))]
        pn.discover.socket.getaddrinfo = dns
        try:
            check("a failed lookup is no answer, another address is one",
                  real("u1.local", "192.0.2.5") is None
                  and real("192.0.2.7", "192.0.2.5") is False
                  and real("192.0.2.5", "192.0.2.5") is True)
        finally:
            pn.discover.socket.getaddrinfo = real_ips
        pn.discover.same_host = slow
        c._same_host = {}
        c._light_look()
        await asyncio.sleep(.02)
        check("looked up ahead of any picture", len(asked) == 2, asked)
        await parts.pause(.8)
    finally:
        pn.discover.same_host, pn.HOST_WAIT = real, was
        await c.close()


async def test_dark():
    print("Do not disturb's Dark mode")
    for direct in (True, False):
        server, c, log = await world(has=direct)
        c.settings[st.DND_KEY] = ["now stay dark to=* on=* until=on"]
        await c._fetch_snapshot(key="complete")
        await parts.pause(.3)
        check("a picture is taken, and nothing sent to the light", c.seen
              == [OFF] and not server.client.sent
              and not [x for x in tp.GCODE if x], (c.seen, tp.GCODE))
        async with c._lit(c.snapshot_url, wanted=True):
            pass
        check("...nor for a test or a preview", not server.client.sent
              and not [x for x in tp.GCODE if x], tp.GCODE)
        c.settings[st.DND_KEY] = ["now stay dark to=* on=*"]
        await c._fetch_snapshot(key="complete")
        await parts.pause(.5)
        check("turned off: the light is on for the picture",
              c.seen[-1] == FULL, c.seen)
        await c.close()
    server, c, log = await world()
    c.settings["destinations"] = [
        {"id": x, "name": x.upper()} for x in ("d1", "d2", "unused")]
    c.rows["complete"] = (c.rows["complete"][0], [
        d._replace(name=n) for d in c.rows["complete"][1][:1]
        for n in ("D1", "D2")])
    lit = []
    for to in ("*", "d1", "d1+d2"):
        c.settings[st.DND_KEY] = [f"now stay off to={to} on=* until=on"]
        lit.append(c._light_wanted())
    check("Send nothing: the light stays off too, unless some destination "
          "still gets the picture", lit == [False, True, False], lit)
    await c.close()
    # Klipper started at night: what the light needs is looked up all the
    # same, or the first picture of the day would go without it
    server, c, log = await world(has=True)
    c.settings[st.DND_KEY] = ["now stay dark to=* on=* until=on"]
    c._light_looked = c._light_request = False
    c._light_look()
    await asyncio.sleep(.05)
    check("looked up while Dark mode is on", c._light.direct())
    await c.close()
    # Ahead of a print's end
    for dark in (True, False):
        server, c, log = await world()
        c.settings[st.DND_KEY] = ["now stay dark to=* on=*"
                                  + " until=on" * dark]
        asked, real = [], c._dark
        c._dark = lambda *a: asked.append(1) or real(*a)
        await tp.start_job(server)
        await parts.pause(.1)
        asked.clear()
        for pos in (6000, 7000, 8000, 10950):
            await c._on_status_update({
                "virtual_sdcard": {"file_position": pos}, "print_stats": {
                    "state": "printing", "print_duration": 3600.,
                    "info": {}}}, 0)
            if pos == 8000:
                check("not asked while the print is far from its end",
                      not asked, asked)
        await parts.pause(.1)
        on = tuple(tp.STATE["led cavity_led"]["color_data"][0]) == FULL
        check(f"the light ahead of a print's end, Dark mode "
              f"{'on: stays off' if dark else 'off: on'}", on != dark)
        await c.close()
    # A printer that wasn't reached yet
    server, c, log = await world()
    objects, c.printer.objects = c.printer.objects, set()
    unknown = c.lights_pictures()
    c.printer.objects = {"extruder"}
    none, c.printer.objects = c.lights_pictures(), objects
    check("Turn on light for pictures at Yes counts before the printer was "
          "reached, not once it turns out to have no light",
          unknown and not none, (unknown, none))
    # Send Test: by the settings on the page, not saved yet
    now, had = {"destinations": [], st.DND_KEY: [
        "now stay dark to=* on=* until=on"]}, c.settings
    c.settings = dict(had, **{st.DND_KEY: []})
    got = [c._light_wanted(True, s=now), c._light_wanted(True)]
    async with c._lit(c.snapshot_url, wanted=True, s=now):
        got.append(tuple(tp.STATE["led cavity_led"]["color_data"][0])
                   == FULL)
    check("a test goes by the page's Dark mode", got == [False, True, False],
          got)
    c.settings = dict(had)
    # The clock not set yet, after a power cut at night
    c._boot_clock = types.SimpleNamespace(known=lambda: is_set[0])
    is_set = [False]
    got = []
    for line in ("none 22:00-07:00 dark", "mon 03:00-03:01 dark paused",
                 "now 8h dark", "mon 03:00-03:01 lower",
                 "mon 03:00-03:01 dark", "now 8h dark to=* on=* until=5"):
        c.settings[st.DND_KEY] = [line]
        got.append(c._dark())
    is_set[0] = True
    check("the clock isn't right yet: any times with Dark mode count, not "
          "one that is off", got == [False] * 4 + [True] * 2
          and not c._dark(), got)
    await c.close()
    server, c, log = await world()
    c.settings[st.DND_KEY] = ["now stay dark to=* on=another until=on"]
    await c._fetch_snapshot(key="complete")
    check("another printer's: not for this one", c.seen == [FULL], c.seen)
    await parts.pause(.3)
    c.settings[st.DND_KEY] = ["now stay dark to=* on=* until=on"]
    tp.STATE["led cavity_led"]["color_data"] = [list(WHITE)]
    c.k.now = [WHITE]
    tp.GCODE.clear()
    await c._fetch_snapshot(key="complete")
    await parts.pause(.3)
    check("a light that is on stays on", c.seen[-1] == WHITE and not [
        x for x in tp.GCODE if x] and c.k.now == [WHITE], c.seen)
    await c.close()


async def test_setting():
    print("The setting")
    s = st.defaults("U1")
    check("No, unless chosen", s["picture_light"] is False
          and any(x.startswith("# picture_light: false")
                  for x in st.section_lines(s)))
    view = st.public_view(s, st.Env(picture_light=True), False, "1")
    check("the page: shown where there is a light",
          view["picture_light"] is False and view["meta"]["picture_light"]
          and not view["meta"]["mmu"]
          and st.public_view(s, st.Env(mmu=True), False, "1")["meta"]["mmu"]
          and not st.public_view(s, st.Env(), False, "1")[
              "meta"]["picture_light"])


async def main():
    for name, t in list(globals().items()):
        if not name.startswith("test_") or not callable(t) or \
                not parts.wanted(name):
            continue
        try:
            await asyncio.wait_for(t(), 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(name, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)
    shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
