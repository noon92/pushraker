#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Turn on light for pictures on a Bambu Lab printer: the connector's client
(harnesses/bambu/client.py) and pushraker/lights.py, against a stand-in
printer that answers the light's commands, refuses them, or says nothing.

  python3 tests/test_bambu_light.py
"""

import asyncio
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import component as pn  # noqa: E402
from pushraker import extensions, lights, printers  # noqa: E402
from pushraker.standalone import host as hostmod  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
SERIAL, CODE = "03000A000000001", "12345678"
H2D = "09400A000000001"
JPG = b"\xff\xd8 a picture \xff\xd9"
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


extensions.REGISTRY.install_dir = None
bambu = extensions.REGISTRY.module("bambu")
cm = sys.modules[bambu.__name__ + ".client"]
bp = sys.modules[bambu.__name__ + ".protocol"]
# Ten times as fast
for k, v in dict(ON_WAIT=.3, RUSH_WAIT=.1, EXPOSURE=.1, LINGER=.2,
                 ASK_WAIT=.2, CLOSE_WAIT=.3, LATE_EVERY=.1,
                 LATE_MAX=2.).items():
    setattr(lights, k, v)
for k, v in dict(LIGHT_ANSWER=.2, LIGHT_STALE=.3, LIGHT_NEW=.5,
                 LIGHT_SETTLED=.1, LIGHT_FRAME_WAIT=.25).items():
    setattr(cm, k, v)
with open(os.path.join(FIX, "bambu-a1mini-cube.jsonl")) as f:
    FULL = json.loads(f.readline())["msg"]["print"]


class Printer:
    """The printer's end: its lights, and what it does with a command."""

    def __init__(self, **now):
        self.now = now or {"chamber_light": "off"}
        self.does = {}          # node -> "refuse", "silent", "late"
        self.reports = True     # says in its status how the light is
        self.sent = []          # commands for the light
        self.all = []
        self.client = None

    def lights_report(self):
        return [{"node": n, "mode": m} for n, m in self.now.items()]

    def request(self, body):
        self.all.append(body)
        s = body.get("system")
        if s is None:
            return
        self.sent.append((s["led_node"], s["led_mode"]))
        does = self.does.get(s["led_node"], "")
        loop = asyncio.get_event_loop()
        if does == "silent":
            return
        if does == "refuse":
            loop.call_later(.01, self.say, {"system": dict(
                s, result="failed", reason="mqtt message verify failed")})
            return
        loop.call_later(.5 if does == "late" else .01, self.do, s)

    def do(self, s):
        self.now[s["led_node"]] = s["led_mode"]
        self.say({"system": dict(s, result="success", reason="success")})
        if self.reports:
            asyncio.get_event_loop().call_later(.05, self.report)

    def report(self):
        self.say({"print": {"command": "push_status", "msg": 1,
                            "lights_report": self.lights_report()}})

    def say(self, body):
        self.client._report(json.loads(json.dumps(body)))

    def somebody(self, mode, node="chamber_light"):
        self.do({"sequence_id": "20010", "command": "ledctrl",
                 "led_node": node, "led_mode": mode})


def is_on(p, node="chamber_light"):
    return p.now[node] == "on"


class World:
    """One printer in a real host, its MQTT connection stood in for."""

    def __init__(self, serial=SERIAL, key="bambu_a1"):
        self.serial, self.key = serial, key

    async def start(self, p, on=True, data=None):
        self.p = p
        self.dir = data or tempfile.mkdtemp(prefix="bambulight_")

        async def connect(c):
            p.client, c.at_printer = c, p.request
            c._dropped = asyncio.Event()
            c.version = {"ota": "1"}
            c._report({"print": dict(FULL, command="push_status",
                                     lights_report=p.lights_report())})
            c.connected.set()
            c._subscribed = False
            if c.on_connect:
                await c.on_connect()
        cm.BambuClient._connect = connect
        cm.BambuClient._request = lambda c, body: c.at_printer(body) \
            if hasattr(c, "at_printer") else None
        self.seen = []

        def shot(*a, **k):
            self.seen.append((dict(p.now), k))
            return JPG
        bp.snapshot = shot
        self.host = hostmod.Host(self.dir)
        await self.host.ensure_connector(name="bambu")
        await self.host.ensure_connector()
        if data is None:
            self.pr = await self.host.add_printer(
                "A1", "127.0.0.1", "", self.serial, CODE, kind="bambu")
        else:
            await self.host._startup(None)
            await self.until(lambda: self.host.printers)
            self.pr = next(iter(self.host.printers.values()))
        self.c, self.comp = self.pr.client, self.pr.component
        self.sends = []

        async def send(rid, *a, **k):
            self.sends.append(rid)
        self.comp._send = send
        await self.until(lambda: self.comp.printer.key == self.key
                         and self.comp._ready_once)
        self.set(on)
        await asyncio.sleep(.1)
        return self

    def set(self, on):
        self.comp.settings = dict(self.comp.settings or {},
                                  picture_light=on)

    async def until(self, cond, wait=10.):
        end = time.monotonic() + wait
        while not cond() and time.monotonic() < end:
            await asyncio.sleep(.02)
        return cond()

    async def picture(self, **kw):
        began = time.monotonic()
        path = await self.comp._fetch_snapshot(url="printer:camera", **kw)
        return path, time.monotonic() - began

    async def close(self):
        for pr in list(self.host.printers.values()):
            await pr.close()


async def test_plain():
    print("A picture in the dark")
    p = Printer()
    w = await World().start(p, on=False)
    check("the page: the setting is there, at No, without the line about an "
          "MMU", (await w.comp._env()).picture_light
          and not (await w.comp._env()).mmu
          and pn.cfgmod.defaults("A1")["picture_light"] is False)
    path, _t = await w.picture()
    await asyncio.sleep(.4)
    check("at No: a picture, and no command for the light", path
          and not p.sent and not any("system" in b for b in p.all), p.all)
    w.set(True)
    path, took = await w.picture()
    check("at Yes: the light on for it", path and is_on(p)
          and w.seen[-1][0] == {"chamber_light": "on"}
          and p.sent == [("chamber_light", "on")], (w.seen, p.sent))
    check("...asked for a picture from after the light went on",
          "after" in w.seen[-1][1], w.seen[-1])
    await asyncio.sleep(.6)
    check("...then off, once each", p.sent == [
        ("chamber_light", "on"), ("chamber_light", "off")]
        and not is_on(p), p.sent)
    cmd = next(b["system"] for b in p.all if "system" in b)
    check("the command as Bambu Studio sends it",
          {k: v for k, v in cmd.items() if k != "sequence_id"} == {
              "command": "ledctrl", "led_node": "chamber_light",
              "led_mode": "on", "led_on_time": 500, "led_off_time": 500,
              "loop_times": 1, "interval_time": 1000}, cmd)
    p.now["chamber_light"] = "on"
    p.report()
    p.sent.clear()
    await w.picture()
    await asyncio.sleep(.5)
    check("on already: left as it is, nothing sent", not p.sent and is_on(p))
    p.now["chamber_light"] = "flashing"
    p.report()
    await w.picture()
    await asyncio.sleep(.5)
    check("flashing: left alone too", not p.sent, p.sent)
    p.now["chamber_light"] = "off"
    p.report()
    check("an older Pushraker, which can't set it: no setting",
          w.comp.printer.light() == "bambu_lights chamber_light")
    had = printers.Printer.light_by_client
    del printers.Printer.light_by_client
    try:
        check("...", w.comp.printer.light() == "")
    finally:
        printers.Printer.light_by_client = had
    p.sent.clear()
    _path, took = await w.picture(rush=True)
    check("the printer about to park: at once, and lit", is_on(p)
          and w.seen[-1][0] == {"chamber_light": "on"} and took < .2, took)
    await w.close()
    check("Pushraker closing: off", not is_on(p), p.sent)
    p = Printer(work_light="on")
    w = await World().start(p)
    await w.picture()
    check("a printer with none of these lights: no setting, nothing sent",
          w.comp.printer.light() == "" and not p.sent)
    await w.close()


async def test_troubles():
    print("Refused, silent, late")
    p = Printer()
    w = await World().start(p)
    p.does["chamber_light"] = "refuse"
    path, took = await w.picture()
    await asyncio.sleep(.4)
    check("refused: the picture without it, at once", path and took < .15
          and w.seen[-1][0] == {"chamber_light": "off"}
          and len(p.sent) == 1 and w.comp._light._rec is None,
          (took, p.sent))
    check("...why is known", "verify failed" in w.comp._light._said,
          w.comp._light._said)
    p.does.clear()
    await w.picture()
    check("...and asked again for the next", w.seen[-1][0]
          == {"chamber_light": "on"})
    await asyncio.sleep(.6)
    p.does["chamber_light"] = "silent"
    p.sent.clear()
    path, took = await w.picture()
    check("no answer: the picture without it, in time", path and took < .4
          and len(p.sent) == 1, (took, p.sent))
    w.comp._light._rec = None
    path, took = await w.picture()
    check("...the next isn't held up again", path and took < .1
          and len(p.sent) == 1, (took, p.sent))
    w.c._light_deaf = w.comp._light_deaf = 0.
    await asyncio.sleep(.3)
    p.does["chamber_light"] = "late"
    p.sent.clear()
    await w.picture()
    await w.until(lambda: len(p.sent) == 2, 3.)
    p.does.clear()
    await asyncio.sleep(.8)
    check("on long after it was asked for: seen, and put back",
          p.sent[0] == ("chamber_light", "on") and not is_on(p), p.sent)
    p.does.clear()
    w.c._light_deaf = w.comp._light_deaf = 0.
    await w.close()
    # Off isn't answered at first
    p = Printer()
    w = await World().start(p)
    await w.picture()
    p.does["chamber_light"] = "silent"
    await asyncio.sleep(.7)
    check("off not answered: still on", is_on(p))
    p.does.clear()
    check("...tried again until it is off",
          await w.until(lambda: not is_on(p), 3.), p.sent)
    await w.close()


async def test_others():
    print("Somebody else at the light")
    p = Printer()
    w = await World().start(p)

    async def during(what, quiet=False):
        p.sent.clear()
        async with w.comp._light.on():
            await asyncio.sleep(.35)
            what()
            await asyncio.sleep(.1)
        await asyncio.sleep(.6)
    await during(lambda: p.somebody("on"))
    check("turned on by somebody meanwhile (a command): stays on",
          is_on(p) and p.sent == [("chamber_light", "on")], p.sent)
    p.somebody("off")
    await asyncio.sleep(.1)
    await during(lambda: p.somebody("off"))
    check("turned off by somebody: nothing more sent", not is_on(p)
          and p.sent == [("chamber_light", "on")], p.sent)

    def screen():
        p.now["chamber_light"] = "off"
        p.report()
    await during(screen)
    check("...on the printer's screen: the same", not is_on(p)
          and p.sent == [("chamber_light", "on")], p.sent)
    # (an X1: its whole status all the time, one of them from before)
    p.sent.clear()
    async with w.comp._light.on() as lit:
        p.say({"print": {"command": "push_status", "msg": 1, "lights_report":
                         [{"node": "chamber_light", "mode": "off"}]}})
        check("a status from before the command: not believed", lit
              and w.c._light_colors(["chamber_light"]) == [cm.LIT])
        p.report()
    await asyncio.sleep(.6)
    check("...put back all the same", not is_on(p) and len(p.sent) == 2,
          p.sent)
    async with w.comp._light.on():
        p.now["chamber_light"] = "off"
        p.report()
        await asyncio.sleep(.75)
        check("...but it is when no other came", w.c._light_colors(["chamber_light"])
              == [cm.DARK])
    await asyncio.sleep(.5)
    # A printer that doesn't say so by itself
    p.reports = False
    p.sent.clear()
    await w.picture()
    await asyncio.sleep(.8)
    check("no report after the answers: by the answers", p.sent == [
        ("chamber_light", "on"), ("chamber_light", "off")], p.sent)
    await w.close()


async def test_two():
    print("Two lights (H2)")
    p = Printer(chamber_light="off", chamber_light2="off", work_light="on")
    w = await World(H2D, "bambu_h2").start(p)
    await w.picture()
    check("both on", is_on(p) and is_on(p, "chamber_light2"), p.now)
    await asyncio.sleep(.7)
    check("both off, the others untouched", p.now == {
        "chamber_light": "off", "chamber_light2": "off",
        "work_light": "on"} and len(p.sent) == 4, p.sent)
    p.somebody("on", "chamber_light2")
    await asyncio.sleep(.1)
    p.sent.clear()
    await w.picture()
    await asyncio.sleep(.7)
    check("one on already: stays on, only the other switched", p.sent == [
        ("chamber_light", "on"), ("chamber_light", "off")]
        and is_on(p, "chamber_light2"), (p.sent, p.now))
    p.somebody("off", "chamber_light2")
    await asyncio.sleep(.1)
    p.does["chamber_light2"] = "refuse"
    p.sent.clear()
    for _ in range(2):
        await w.picture()
        seen = w.seen[-1][0]["chamber_light"]
        await asyncio.sleep(.7)
        check("one refused: the other goes on and off", seen == "on"
              and not is_on(p), (p.sent, p.now))
    check("...the refused one asked once", [
        x for x in p.sent if x[0] == "chamber_light2"]
        == [("chamber_light2", "on")], p.sent)
    await w.close()
    # One goes on, but too late to say so in time
    p = Printer(chamber_light="off", chamber_light2="off")
    w = await World(H2D, "bambu_h2").start(p)
    p.does["chamber_light2"] = "late"
    await w.picture()
    p.does.clear()
    await asyncio.sleep(1.)
    async with w.comp._light.on():
        await asyncio.sleep(.2)
    await asyncio.sleep(.7)
    check("one on only after its time: off with the other", not is_on(p)
          and not is_on(p, "chamber_light2"), (p.sent, p.now))
    await w.close()


async def test_restart():
    print("Pushraker stopped while the light was on")
    p = Printer()
    w = await World(H2D, "bambu_h2").start(p)
    held = w.comp._light.on()
    await held.__aenter__()
    check("on", is_on(p))
    p.does["chamber_light"] = "silent"      # (gone without a goodbye)
    await w.close()
    p.does.clear()
    p.sent.clear()
    check("left on", is_on(p))
    w2 = await World().start(p, data=w.dir)
    check("started again: put back", await w2.until(
        lambda: not is_on(p), 5.), (p.sent, p.now))
    await w2.close()


async def test_print_end():
    print("A print's end")
    p = Printer()
    w = await World(H2D, "bambu_h2").start(p)
    w.comp.rows = dict(w.comp.rows or {}, complete=("snapshot", []))
    w.comp.snapshot_url = "printer:camera"

    async def feed(**kw):
        w.c._report({"print": dict(kw, command="push_status", msg=1)})
        await asyncio.sleep(.1)
    job = dict(print_type="local", print_error=0, gcode_file="a.gcode",
               subtask_name="a", total_layer_num=75)
    await feed(gcode_state="PREPARE", mc_percent=0, layer_num=0,
               mc_remaining_time=600, stg_cur=2, **job)
    await feed(gcode_state="RUNNING", mc_percent=1, layer_num=1, stg_cur=0)
    w.c.jobs[-1].started = None
    real = cm.Job.print_duration
    cm.Job.print_duration = lambda self, now: 36000.
    try:
        await feed(mc_percent=98, layer_num=74, mc_remaining_time=8)
        check("ten hours, 8 minutes left: off", not p.sent, p.sent)
        await feed(mc_percent=99, layer_num=75, mc_remaining_time=2)
        check("the last layer, 2 minutes left: off", not p.sent, p.sent)
        await feed(mc_percent=99, mc_remaining_time=0)
        await asyncio.sleep(.2)
        check("less than a minute: on ahead", is_on(p), p.sent)
        w.seen.clear()
        await feed(stg_cur=199)
        await w.until(lambda: "complete" in w.sends, 3.)
        await feed(gcode_state="FINISH", mc_percent=100, stg_cur=255)
        await asyncio.sleep(1.)
        check("over: told, and off again", "complete" in w.sends
              and not is_on(p) and len(p.sent) == 2, (w.sends, p.sent))
    finally:
        cm.Job.print_duration = real
    await w.close()


def test_frames():
    print("The camera's picture just after the light went on (port 6000)")
    a, b, c = (b"\xff\xd8" + x + b"\xff\xd9" for x in (b"a", b"b", b"c"))
    srv = socket.create_server(("127.0.0.1", 0))
    real = bp.CAMERA_PORT, bp.tls
    plan = []

    class Plain:
        def wrap_socket(self, raw, server_hostname=None):
            return raw
    bp.CAMERA_PORT, bp.tls = srv.getsockname()[1], Plain

    def one(s):
        with s:
            s.recv(80)
            try:
                for wait, jpg in plan:
                    time.sleep(wait)
                    s.sendall(struct.pack("<IIII", len(jpg), 0, 0, 0) + jpg)
                time.sleep(1.)
            except OSError:
                pass

    def serve():
        while True:
            try:
                s, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=one, args=(s,), daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    try:
        plan[:] = [(0., a), (.1, b), (.1, c)]
        now = time.monotonic
        check("as before: the first", REAL_SNAPSHOT("127.0.0.1", "x") == a)
        check("light on a while ago: not the first, the next",
              REAL_SNAPSHOT("127.0.0.1", "x", after=now() - 1, wait=1.) == b)
        check("light just on: the first from after it",
              REAL_SNAPSHOT("127.0.0.1", "x", after=now() + .15, wait=1.)
              == c)
        plan[:] = [(0., a)]
        t = now()
        check("no other comes: the one there is, in time",
              REAL_SNAPSHOT("127.0.0.1", "x", after=now(), wait=.3) == a
              and now() - t < .6, now() - t)
    finally:
        bp.CAMERA_PORT, bp.tls = real
        srv.close()


async def test_live():
    print("With the live view open")
    c = cm.BambuClient("bambu://127.0.0.1", username=SERIAL, password=CODE)
    c._live_task = asyncio.ensure_future(asyncio.sleep(5))
    old, new = b"old", b"new"
    c._frame, c._frame_at = old, time.monotonic()
    loop = asyncio.get_running_loop()
    check("its newest picture", await loop.run_in_executor(
        None, c.snapshot) == old)
    c._lit_at = time.monotonic()

    def later():
        c._frame, c._frame_at = new, time.monotonic()
    loop.call_later(.15, later)
    check("the light just on: the next from after it",
          await loop.run_in_executor(None, c.snapshot) == new)
    c._live_task.cancel()


REAL_SNAPSHOT = bp.snapshot


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if not name.startswith("test_") or only and name not in only:
            continue
        try:
            if asyncio.iscoroutinefunction(t):
                await asyncio.wait_for(t(), 90)
            else:
                await asyncio.get_running_loop().run_in_executor(None, t)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(name, False, repr(e))


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
