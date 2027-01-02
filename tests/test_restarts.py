#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What happened to a print, or to Klipper, while Pushraker was away (it
restarted, or lost the connection) is told when it is back: once, and
never what was told before or what Pushraker never followed. Standalone
as it runs (its host, the Moonraker connector, the component) against
test_standalone.py's stand-in Moonraker; a restart is the host closed and
a new one on the same folder. Only the last step of a send is replaced
(SENT), with a gate to stop Pushraker while a notification is on its way.

  python3 tests/test_restarts.py [test_name ...]     (needs tornado)
"""

import asyncio
import glob
import json
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_standalone as ts  # noqa: E402
import test_review_standalone as rs  # noqa: E402

check, wait_for, job = ts.check, ts.wait_for, rs.job

SENSOR = "filament_switch_sensor filament_sensor"
ROWS = ("started", "paused", "resumed", "complete", "cancelled", "error",
        "shutdown", "klipper_restart", "bed_cooled")
# Every notification "sent": (which, its text); and what a send waits for
# before it is out (None: nothing)
SENT = []
GATE = [None]
# Notifications on beside ROWS, custom ones, and options, for one test
MORE, CUSTOM, OPTIONS, DUE = [], [], {}, []
# Seconds between the repeats of Repeat until dealt with, here
REPEAT = 1.5


class Printer(rs.Printer):
    """...with Klipper's own state (`klippy`, `message`), a runout sensor
    and a bed."""

    def __init__(self):
        super().__init__()
        self.klippy, self.message = "ready", "Printer is ready"
        self.detected = True
        self.bed = 60.
        self.objects = self.objects + [SENSOR]

    async def answer(self, method, params):
        r = await super().answer(method, params)
        self.methods = getattr(self, "methods", [])[-200:] + [method]
        if method in ("printer.objects.query", "printer.objects.subscribe"):
            for obj, value in (
                    ("webhooks", {"state": self.klippy,
                                  "state_message": self.message}),
                    (SENSOR, {"filament_detected": self.detected,
                              "enabled": True}),
                    ("heater_bed", {"temperature": self.bed, "target": 0.})):
                if obj in params.get("objects", {}):
                    r["status"][obj] = value
        return r

    async def update(self, **ps):
        """print_stats changes, heard at once by whoever listens."""
        self.ps = dict(self.ps, **ps)
        await self.push("notify_status_update", [{"print_stats": ps}, 1.0])

    async def begin(self, i, **ps):
        self.jobs = [job(i, "in_progress")] + [
            j for j in self.jobs if j["status"] != "in_progress"]
        self.jobs[0]["start_time"] = time.time()
        await self.update(**dict({
            "state": "printing", "filename": "benchy.gcode",
            "print_duration": 10, "total_duration": 10,
            "info": {"current_layer": 1, "total_layer": 50}}, **ps))

    def ended(self, status, ago=0):
        """The job history's record of the running print's end."""
        self.jobs[0] = dict(self.jobs[0], status=status,
                            end_time=time.time() - ago)

    async def shut_down(self, message, heard=True):
        self.klippy, self.message = "shutdown", message
        if heard:
            await self.push("notify_klippy_shutdown", [])

    async def klipper_restarts(self):
        self.klippy, self.message = "ready", "Printer is ready"
        self.ps = dict(self.ps, state="standby", filename="")
        self.ept = 1.
        await self.push("notify_klippy_disconnected", [])
        await self.push("notify_klippy_ready", [])


class World:
    """A printer, and Pushraker standalone on a folder of its own."""

    def __init__(self, data):
        del SENT[:]
        self.data, self.fake = data, Printer()
        self.srv = self.host = self.client = self.c = None

    async def start(self):
        """Pushraker starts (the first time: the printer is added), and
        has had its first look at the printer."""
        from pushraker.standalone import host as hostmod
        from pushraker import extensions as exmod, compat
        if self.srv is None:
            self.srv = ts.TestServer(self.fake.app())
            await self.srv.start_server()
        exmod.REGISTRY.install_dir = None
        self.host = hostmod.Host(self.data)
        new = not self.host.conf["printers"]
        self.client = ts.TestClient(ts.TestServer(self.host.app()))
        await self.client.start_server()
        if new:
            await ts.add_printer(
                self.client, address=f"127.0.0.1:{self.srv.port}",
                name="Alpha")
        await wait_for(lambda: self.host.printers, 10)
        self.c = c = next(iter(self.host.printers.values())).component
        await wait_for(lambda: c._ready_once or
                       compat.klippy_state(c.server) == "shutdown", 15)
        # (and what it tells at once is on its way)
        await parts.pause(.6)

    async def stop(self):
        await self.client.close()
        self.host = self.client = self.c = None

    async def restart(self, meanwhile=None):
        await self.stop()
        if meanwhile is not None:
            await meanwhile()
        del SENT[:]
        await self.start()

    async def drop(self, meanwhile=None):
        """The connection is lost, and back."""
        seen = []
        self.c.server.register_event_handler(
            "pushraker:reconnected", lambda *a: seen.append(1))
        if meanwhile is not None:
            await meanwhile()
        del SENT[:]
        await self.fake.drop()
        await wait_for(lambda: seen, 15)
        await parts.pause(.6)

    async def close(self):
        if self.client is not None:
            await self.stop()
        if self.srv is not None:
            await self.srv.close()

    def kept(self, name="print.json"):
        """A file Pushraker keeps for the printer, as it is on disk."""
        found = glob.glob(os.path.join(self.data, "**", name),
                          recursive=True)
        with open(found[0]) as f:
            return found[0], json.load(f)


def rids():
    return [r for r, _ in SENT]


async def told(*want, wait=8.):
    """Exactly these, in this order, and nothing after them."""
    await wait_for(lambda: len(SENT) >= len(want), wait if want else 0)
    await parts.pause(.8)
    return rids() == list(want)


def stand_in():
    """The component with the last step of a send replaced, every
    notification on, and its waits shortened."""
    from pushraker import component as comp
    cls = comp.PushNotifications
    was = {k: getattr(comp, k) for k in (
        "PAUSE_SNAPSHOT_DELAY", "REMIND_POLL", "REMIND_RESTART")}
    comp.PAUSE_SNAPSHOT_DELAY, comp.REMIND_POLL = .2, .2
    comp.REMIND_RESTART = REPEAT
    real = (cls._send, cls._apply_options, cls._remind_every)

    async def send(self, rid, title, body, *a, **k):
        if rid not in self.rows:
            return False
        key = k.get("key") or rid
        if not k.get("again"):
            self._remind_begin(key, title, body, k.get("filename", ""),
                               k.get("event"))
        if k.get("delay"):
            await asyncio.sleep(k["delay"])
        if GATE[0] is not None:
            await GATE[0].wait()
        text = body() if callable(body) else body
        SENT.append((rid, "\n".join(x for x in (text, k.get("append"))
                                    if x)))
        return True

    def applied(self, *a, **k):
        r = real[1](self, *a, **k)
        self.rows = {r: ("none", []) for r in ROWS + tuple(MORE)}
        self.settle_time = .1
        if DUE:
            self.settings = dict(self.settings, reminders=list(DUE))
        if CUSTOM:
            self.settings = dict(self.settings, custom=[
                dict(c) for c in CUSTOM])
        for k, v in OPTIONS.items():
            setattr(self, k, v)
        return r

    def every(self, key):
        return REPEAT if key in self.rows and \
            key in ("paused", "error", "shutdown") else 0.
    cls._send, cls._apply_options, cls._remind_every = send, applied, every

    def back():
        cls._send, cls._apply_options, cls._remind_every = real
        for k, v in was.items():
            setattr(comp, k, v)
    return back


async def test_print_while_restarting():
    print("a print pauses, resumes, fails or ends while Pushraker restarts")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            await w.start()
            await f.begin("0001")
            check("a print begins", await told("started"), SENT)
            check("...kept as told", w.kept()[1].get("told") == "printing",
                  w.kept()[1])

            async def nothing():
                pass

            async def pauses():
                f.ps = dict(f.ps, state="paused", total_duration=40)
            await w.restart(nothing)
            check("restarted with the print going on: nothing told",
                  await told(), SENT)
            await w.restart(pauses)
            check("paused while Pushraker restarted: Print paused, once",
                  await told("paused"), SENT)
            ok = await wait_for(lambda: rids().count("paused") >= 2, 6)
            check("...and repeated until dealt with",
                  ok and "Paused for" in SENT[-1][1], SENT)
            await w.restart(nothing)
            check("restarted in the pause already told: not told again",
                  not [t for r, t in SENT if "Paused for" not in t], SENT)
            ok = await wait_for(lambda: rids().count("paused") >= 1, 6)
            check("...its repeats go on", ok and "Paused for" in SENT[0][1],
                  SENT)

            async def resumes():
                f.ps = dict(f.ps, state="printing", total_duration=90)
            await w.restart(resumes)
            check("resumed while Pushraker restarted: Print resumed",
                  await told("resumed"), SENT)

            async def fails():
                f.ps = dict(f.ps, state="error",
                            message="Move out of range")
                f.ended("error", ago=300)
                f.methods = []
            await w.restart(fails)
            check("...its file's details are read (its filament, its cost)",
                  "server.files.metadata" in f.methods, f.methods)
            check("failed while Pushraker restarted: Error, with why and "
                  "how long ago", rids()[:1] == ["error"]
                  and "Move out of range" in SENT[0][1]
                  and "Ended 5m ago" in SENT[0][1], SENT)
            await wait_for(lambda: w.kept()[1].get("told") == "error", 3)
            del SENT[:]
            w.c._remind["since"] -= 3600.
            ok = await wait_for(lambda: SENT, 6)
            check("...repeated an hour later: ended that long ago too",
                  ok and "Ended 1h 05m ago" in SENT[0][1]
                  and "Not dealt with for 1h 05m" in SENT[0][1], SENT)
            await w.restart(nothing)
            check("...restarted again: not told again",
                  not [t for r, t in SENT if "Not dealt with" not in t],
                  SENT)

            # The next print completes in a restart of ten seconds
            del SENT[:]
            await f.begin("0002")
            check("the next print begins", await told("started"), SENT)

            async def completes():
                f.ps = dict(f.ps, state="complete", print_duration=3600,
                            total_duration=3700)
                f.ended("completed", ago=10)
            await w.restart(completes)
            check("completed while Pushraker restarted: Print complete, "
                  "once", await told("complete") and "ago" not in SENT[0][1]
                  and "Ended while" in SENT[0][1], SENT)
            await w.restart(nothing)
            check("...restarted again: not told again", await told(), SENT)

            # Hours later: that print is over, the same file prints again
            # and waits
            await f.begin("0003")
            check("another print begins", await told("started"), SENT)

            async def next_print_waits():
                f.ended("cancelled", ago=7200)
                f.jobs.insert(0, dict(job("0004", "in_progress"),
                                      start_time=time.time() - 600))
                f.ps = dict(f.ps, state="paused", print_duration=5,
                            total_duration=5,
                            info={"current_layer": 0, "total_layer": 50})
            await w.restart(next_print_waits)
            ok = await wait_for(lambda: len(SENT) >= 2, 8)
            check("another print by the time Pushraker is back: the "
                  "followed one's end, with how long ago; and that the "
                  "new one waits", ok and sorted(rids()[:2]) ==
                  ["cancelled", "paused"] and "Ended 2h 00m ago" in
                  dict(SENT)["cancelled"], SENT)
        finally:
            await w.close()


async def test_never_followed():
    print("what Pushraker never followed isn't told")
    for state, what in (("error", "a print that failed days ago"),
                        ("paused", "a print that has waited for days"),
                        ("complete", "a print that ended days ago")):
        with tempfile.TemporaryDirectory() as data:
            w = World(data)
            f = w.fake
            f.jobs = [dict(job("0001", "error" if state == "error" else
                               "completed" if state == "complete"
                               else "in_progress", ago=259200))]
            f.ps = dict(f.ps, state=state, filename="benchy.gcode",
                        print_duration=900, total_duration=1000)
            try:
                await w.start()
                check(f"added to a printer with {what}: nothing told",
                      await told(wait=1.5), SENT)
                await w.restart()
                check("...nor at the next start", await told(wait=1.5),
                      SENT)
            finally:
                del SENT[:]
                await w.close()
    # A record of a version that didn't keep what was told
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            await w.start()
            await f.begin("0001")
            await told("started")

            async def upgraded():
                path, rec = w.kept()
                rec.pop("told")
                with open(path, "w") as fh:
                    json.dump(rec, fh)
                f.ps = dict(f.ps, state="paused", total_duration=40)
            await w.restart(upgraded)
            check("upgraded from a version that kept nothing of it, the "
                  "print paused meanwhile: nothing told, as before",
                  await told(wait=1.5), SENT)
            check("...and from here on it is kept",
                  w.kept()[1].get("told") == "paused", w.kept()[1])
            await f.update(state="printing")
            check("...what happens next is told", await told("resumed"),
                  SENT)
        finally:
            del SENT[:]
            await w.close()


async def test_stopped_while_telling():
    print("Pushraker stops while a notification is on its way")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            await w.start()
            await f.begin("0001")
            await told("started")
            GATE[0] = asyncio.Event()
            del SENT[:]
            await f.update(state="paused", total_duration=40)
            await parts.pause(1.)
            check("a pause, its notification not out yet: not kept as "
                  "told", not SENT and w.kept()[1].get("told") ==
                  "printing", (SENT, w.kept()[1]))
            GATE[0] = None
            await w.restart()
            check("...Pushraker stopped then: told when it is back",
                  await told("paused"), SENT)
            check("...and then kept", w.kept()[1].get("told") == "paused",
                  w.kept()[1])
            GATE[0] = asyncio.Event()
            del SENT[:]
            await f.update(state="printing", total_duration=60)
            await parts.pause(1.)
            GATE[0] = None
            await w.restart()
            check("the same for a print that was resumed",
                  await told("resumed"), SENT)
            await w.restart()
            check("...once", await told(wait=1.), SENT)
            GATE[0] = asyncio.Event()
            del SENT[:]
            f.ended("error")
            await f.update(state="error", message="Move out of range")
            await parts.pause(1.)
            GATE[0] = None
            await w.restart()
            check("the same for a print that failed",
                  rids()[:1] == ["error"], SENT)
        finally:
            GATE[0] = None
            del SENT[:]
            await w.close()


TIMER = "MCU 'mcu' shutdown: Timer too close"


async def test_klipper_shutdown():
    print("Klipper shuts down while nobody listens")
    from pushraker import compat
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            await w.start()
            await f.shut_down("MCU 'mcu' shutdown: Timer too close")
            check("Klipper shuts down: told", await told("shutdown"), SENT)
            ok = await wait_for(lambda: rids().count("shutdown") >= 2, 6)
            check("...and repeated", ok and "Shut down for" in SENT[-1][1],
                  SENT)
            await w.drop()
            check("the connection lost and back in the shutdown: Klipper "
                  "is still known to be shut down",
                  compat.klippy_state(w.c.server) == "shutdown",
                  compat.klippy_state(w.c.server))
            check("...not told again",
                  not [t for r, t in SENT if "Shut down for" not in t],
                  SENT)
            ok = await wait_for(lambda: rids().count("shutdown") >= 1, 6)
            check("...its repeats go on", ok, SENT)
            await w.restart()
            check("Pushraker restarted in the shutdown: not told again",
                  not [t for r, t in SENT if "Shut down for" not in t],
                  SENT)
            ok = await wait_for(lambda: rids().count("shutdown") >= 1, 6)
            check("...its repeats go on", ok and "Shut down for" in
                  SENT[0][1], SENT)

            # Restarted and shut down again, for another reason, with
            # the connection away: nothing of it was heard
            async def again():
                f.klippy, f.message = "shutdown", "ADC out of range"
            await w.drop(again)
            new = [t for r, t in SENT if "ADC out of range" in t]
            check("another shutdown while the connection was away, in a "
                  "shutdown that was told: told when it is back",
                  rids()[:1] == ["shutdown"] and new
                  and "Shut down for" not in new[0], SENT)
            await w.drop()
            check("...once", not [t for r, t in SENT
                                  if "Shut down for" not in t], SENT)

            await f.klipper_restarts()
            await wait_for(lambda: "klipper_restart" in rids() or
                           compat.klippy_state(w.c.server) == "ready", 5)
            await parts.pause(.5)

            async def heater():
                await f.shut_down("Heater extruder not heating at expected "
                                  "rate", heard=False)
            await w.drop(heater)
            check("shut down while the connection was away: told when it "
                  "is back", await told("shutdown") and "Heater extruder"
                  in SENT[0][1], SENT)
            await w.drop()
            check("...once", not [t for r, t in SENT
                                  if "Shut down for" not in t], SENT)

            await f.klipper_restarts()
            await wait_for(lambda: compat.klippy_state(w.c.server)
                           == "ready", 5)
            await asyncio.sleep(.5)
            await f.begin("0000")
            await wait_for(lambda: "started" in rids(), 5)
            del SENT[:]
            # (as Moonraker passes it on: the print's state first)
            f.klippy, f.message = "shutdown", TIMER
            await f.update(state="error", message=TIMER)
            await f.push("notify_klippy_shutdown", [])
            await wait_for(lambda: SENT, 5)
            await asyncio.sleep(2.5)        # (when the shutdown is looked at)
            check("a shutdown that fails the print: told once, as the "
                  "shutdown, with the print", "error" not in rids() and
                  [TIMER in t and "benchy" in t for r, t in SENT
                   if "Shut down for" not in t] == [True], SENT)

            await f.klipper_restarts()
            await wait_for(lambda: compat.klippy_state(w.c.server)
                           == "ready", 5)
            await parts.pause(.5)
            await f.begin("0001")
            await wait_for(lambda: "started" in rids(), 5)
            costs = []
            note = type(w.c)._cost_note
            type(w.c)._cost_note = lambda self, *a: costs.append(a)
            await w.restart(heater)
            type(w.c)._cost_note = note
            check("shut down while Pushraker restarted: told when it is "
                  "back, with the print it stopped (and its cost kept)",
                  len(costs) == 1 and
                  rids()[:1] == ["shutdown"] and "Heater extruder" in
                  SENT[0][1] and "benchy" in SENT[0][1], SENT)
            ok = await wait_for(lambda: rids().count("shutdown") >= 2, 6)
            check("...and repeated", ok, SENT)
            f.uptime = 5000.    # (not just switched on)
            await w.restart()
            del SENT[:]
            await f.klipper_restarts()
            await wait_for(lambda: "klipper_restart" in rids(), 6)
            await parts.pause(.5)
            check("Klipper restarted after a shutdown that Pushraker had "
                  "told of before it restarted itself: told once",
                  rids().count("klipper_restart") == 1, SENT)
            await w.restart()
            check("...and not at the next start of Pushraker",
                  "klipper_restart" not in rids(), SENT)
        finally:
            del SENT[:]
            await w.close()
    for how in ("added", "upgraded"):
        with tempfile.TemporaryDirectory() as data:
            w = World(data)
            f = w.fake
            try:
                if how == "upgraded":
                    await w.start()
                    await w.stop()
                    path, low = w.kept(".pushraker.json")
                    low.pop("klipper")
                    with open(path, "w") as fh:
                        json.dump(low, fh)
                await f.shut_down("Lost communication with MCU 'mcu'",
                                  heard=False)
                del SENT[:]
                await w.start()
                check("a printer whose Klipper is shut down is added: "
                      "nothing told" if how == "added" else
                      "upgraded from a version that kept nothing of it, "
                      "Klipper shut down: nothing told",
                      await told(wait=1.5), SENT)
                await w.restart()
                check("...nor at the next start", await told(wait=1.5),
                      SENT)
            finally:
                del SENT[:]
                await w.close()


async def test_first_runout():
    print("the first runout after a start")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            await w.start()
            await f.begin("0001")
            await told("started")
            del SENT[:]
            # (Moonraker sends what changes: the first thing heard of a
            # sensor with filament in it is that it's gone)
            f.detected = False
            await f.push("notify_status_update",
                         [{SENSOR: {"filament_detected": False}}, 1.0])
            await f.update(state="paused")
            check("Print paused says that the filament ran out",
                  await told("paused") and "Filament ran out" in SENT[0][1],
                  SENT)
        finally:
            del SENT[:]
            await w.close()


async def test_only_what_is_there():
    """Anycubic's own Klipper (GoKlipper) can stop working when it is asked
    for an object it hasn't (Rinkhals' account of it)."""
    print("a printer is only asked for what it lists")
    with tempfile.TemporaryDirectory() as tmp:
        w = World(os.path.join(tmp, "data"))
        asked, answer = set(), w.fake.answer

        async def listen(method, params):
            if method.startswith("printer.objects."):
                asked.update((params or {}).get("objects") or {})
            return await answer(method, params)
        w.fake.answer = listen
        await w.start()
        await w.fake.begin(1)
        await told("started")
        await parts.pause(1.)
        other = asked - set(w.fake.objects)
        check("through a print's start, nothing else is asked for",
              asked and not other, other)
        await w.close()


def used(f, pct):
    """The running print's record has used this much of its filament."""
    f.jobs[0].update(filament_used=10. * pct,
                     metadata={"filament_total": 1000.})


async def test_gone_without_an_end():
    print("a print that goes straight to standby: told as the job history "
          "has it")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        n = [0]

        async def begins(state="printing"):
            """The next print, followed."""
            del SENT[:]
            n[0] += 1
            await f.begin(f"{n[0]:04d}")
            assert await told("started"), SENT
            if state == "paused":
                await f.update(state="paused", total_duration=20)
                assert await told("started", "paused"), SENT
            del SENT[:]

        async def cleared(status, **more):
            if status:
                f.ended(status)
            await f.update(state="standby", filename="", print_duration=0,
                           total_duration=0, **more)

        async def at(pct):
            await f.push("notify_status_update", [{"virtual_sdcard": {
                "progress": pct / 100., "file_position": pct}}, 1.0])

        async def nothing():
            pass
        try:
            await w.start()
            for state in ("printing", "paused"):
                await begins(state)
                await at(40)
                await cleared("cancelled")
                check(f"{state}, then standby, cancelled by the history "
                      "(Rinkhals): Print cancelled, once, with the file",
                      await told("cancelled") and "benchy" in SENT[0][1]
                      and "couldn't" not in SENT[0][1], SENT)
            await wait_for(lambda: w.kept()[1].get("told") == "cancelled", 3)
            await w.drop()
            check("...the connection lost after it: not told again",
                  await told(), SENT)
            await w.restart(nothing)
            check("...Pushraker restarted: not told again", await told(),
                  SENT)

            await begins()
            f.ended("cancelled")
            await f.update(state="cancelled")
            await f.update(state="standby", filename="")
            check("an ordinary cancel, then the file cleared: Print "
                  "cancelled, once", await told("cancelled"), SENT)

            for first in ("the macro", "the printer"):
                await begins()
                await at(40)
                if first == "the macro":
                    await w.c._on_remote(event="cancelled")
                await cleared("cancelled")
                if first == "the printer":
                    await parts.pause(.3)
                    await w.c._on_remote(event="cancelled")
                check(f"a CANCEL_PRINT that only clears the file, {first} "
                      "reports it first: Print cancelled, once",
                      await told("cancelled"), SENT)
                await wait_for(
                    lambda: w.kept()[1].get("told") == "cancelled", 3)
                await w.restart(nothing)
                check("...Pushraker restarted: not told again",
                      await told(), SENT)

            await begins()
            await at(100)
            f.ended("completed")
            await f.update(state="complete")
            await f.update(state="standby", filename="")
            check("complete, then the file cleared: only Print complete",
                  await told("complete"), SENT)
            await w.restart(nothing)
            check("...Pushraker restarted: nothing more", await told(), SENT)

            await begins()
            await at(100)
            await cleared("cancelled")
            check("the file cleared by the print's own end G-code (the "
                  "history calls that cancelled): nothing told",
                  await told(), SENT)
            await w.drop()
            check("...nor after a lost connection", await told(), SENT)
            await w.restart(nothing)
            check("...nor after a restart", await told(), SENT)

            for status, want in (("completed", "complete"),
                                 ("error", "error")):
                await begins()
                await cleared(status)
                check(f"straight to standby, {status} by the history: "
                      f"{want}", await told(want), SENT)
            ends, end = [], w.c._onemsg_end
            w.c._onemsg_end = lambda s, *a: (ends.append(s), end(s, *a))
            for status, want in (("klippy_shutdown", "error"),
                                 ("klippy_disconnect", "error"),
                                 (None, None)):
                await begins()
                await cleared(status)
                if want is None:
                    await parts.pause(5.)
                check(f"...the history says {status}: "
                      f"{want or 'nothing told'}",
                      await told(*([want] if want else [])), SENT)
                await wait_for(lambda: w.c._print["told"] != "printing", 3)
                check("...and what goes on during a print is over",
                      not w.c._job_active
                      and w.c._print["told"] == (want or "gone")
                      and ends[-1:] == [want or "ended"], (
                          w.c._job_active, w.c._print, ends))

            await begins()
            await at(40)
            used(f, 110)
            await cleared("cancelled")
            check("cancelled at 40 %, with more filament purged than the "
                  "slicer planned: Print cancelled", await told("cancelled"),
                  SENT)

            await begins()
            await at(100)
            f.ended("completed")
            await f.update(state="complete")
            assert await told("complete"), SENT
            await begins()      # (progress still 100 %, nothing new said)
            await f.push("notify_status_update", [{"heater_bed": {
                "temperature": 50.}}, 1.0])
            await cleared("cancelled")
            check("cancelled before the printer said a new progress after a "
                  "complete print: Print cancelled", await told("cancelled"),
                  SENT)

            await begins()
            await cleared(None)
            await parts.pause(.3)
            f.ended("cancelled")
            check("the history says so a moment later: Print cancelled",
                  await told("cancelled"), SENT)
        finally:
            await w.close()


async def test_gone_while_away():
    print("a print gone from the printer while Pushraker was away")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake

        def gone(status, pct=None):
            async def meanwhile():
                f.ended(status, ago=300)
                if pct is not None:
                    used(f, pct)
                f.ps = dict(f.ps, state="standby", filename="",
                            print_duration=0, total_duration=0)
            return meanwhile

        async def nothing():
            pass
        try:
            await w.start()
            n = 0
            for name, away in (("Pushraker restarted", w.restart),
                               ("the connection was lost", w.drop)):
                for status, pct, want in (
                        ("cancelled", 40, "cancelled"),
                        ("completed", 100, "complete"),
                        ("cancelled", 100, None),
                        ("cancelled", None, None),
                        ("klippy_disconnect", 40, "error"),
                        ("server_exit", 40, "error")):
                    n += 1
                    await f.begin(f"{n:04d}")
                    assert await told("started"), SENT
                    await away(gone(status, pct))
                    ok = await told(*([want] if want else []))
                    check(f"{name}, the history says {status} at {pct} %: "
                          f"{want or 'nothing told'}", ok and (
                              not want or "Ended 5m ago" in SENT[0][1]),
                          SENT)
                    if want:
                        await wait_for(
                            lambda: w.kept()[1].get("told") == want, 3)
                    await w.restart(nothing)
                    await parts.pause(.8)
                    check("...and nothing after another restart", not [
                        t for _r, t in SENT if "Not dealt with" not in t],
                        SENT)
                    del SENT[:]

            # An end from before the upgrade: the version before this one
            # left it as "printing"
            await f.begin("0098")
            assert await told("started"), SENT
            await w.stop()
            await gone("cancelled", 40)()
            path, rec = w.kept()
            rec.pop("standby")
            with open(path, "w") as out:
                json.dump(rec, out)
            del SENT[:]
            await w.start()
            check("cancelled before the upgrade: not told", await told(),
                  SENT)
            await w.restart(nothing)
            check("...nor at the next start", await told(), SENT)

            # Stopped while it was being told
            await f.begin("0099")
            assert await told("started"), SENT
            GATE[0] = asyncio.Event()
            f.ended("cancelled", ago=300)
            used(f, 40)
            await f.update(state="standby", filename="")
            await parts.pause(1.)
            await w.stop()
            GATE[0] = None
            del SENT[:]
            await w.start()
            check("Pushraker stopped before Print cancelled was out: told "
                  "when it is back, once", await told("cancelled"), SENT)
            await wait_for(lambda: w.kept()[1].get("told") == "cancelled", 3)
            await w.restart(nothing)
            check("...and never again", await told(), SENT)
        finally:
            GATE[0] = None
            await w.close()


async def test_shutdown_then_gone():
    print("Klipper shuts down, and the connection goes a moment later")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        try:
            await w.start()
            await w.fake.shut_down("MCU 'mcu' shutdown: Timer too close")
            await parts.pause(.4)
            at = len(SENT)
            await w.fake.drop()
            await asyncio.sleep(8.)
            new = [t for r, t in SENT if r == "shutdown"
                   and "Shut down for" not in t]
            check("told once", len(new) == 1, (at, SENT))
        finally:
            await w.close()


async def test_week_cost_while_away():
    print("a print that ended while Pushraker was away is among the week's")
    from pushraker import component as comp
    cls = comp.PushNotifications
    was = cls._cost_wanted
    cls._cost_wanted = lambda self: True
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake

        def ended():
            return [round((time.time() - r[0]) / 60) for r in
                    w.c._costs.rows()]
        try:
            await w.start()
            await f.begin("0001")
            assert await told("started"), SENT

            async def next_one():
                f.ended("completed", ago=600)
                f.jobs.insert(0, dict(job("0002", "in_progress"),
                                      start_time=time.time() - 300))
                f.ps = dict(f.ps, print_duration=5, total_duration=5)
            await w.drop(next_one)
            await wait_for(lambda: "complete" in rids(), 8)
            check("the connection lost, another print by then: counted, at "
                  "its own time", ended() == [10], (ended(), SENT))

            async def gone():
                f.ended("klippy_disconnect", ago=300)
                f.ps = dict(f.ps, state="standby", filename="",
                            print_duration=0, total_duration=0)
            await w.restart(gone)
            await wait_for(lambda: "error" in rids(), 8)
            check("gone from the printer after a restart: counted too",
                  ended() == [10, 5], (ended(), SENT))

            async def nothing():
                pass
            await w.restart(nothing)
            check("...once", ended() == [10, 5], ended())
        finally:
            cls._cost_wanted = was
            await w.close()


async def test_lost_job_in_the_history():
    print("a job lost in a power cut stays in the job history as in "
          "progress (the Creality Hi, 26 Dec 2026)")
    for end, moonraker in (("cancelled", "cancelled"),
                           ("complete", "completed")):
        with tempfile.TemporaryDirectory() as data:
            w = World(data)
            f = w.fake
            try:
                await w.start()
                await f.begin("0002")
                f.jobs.append(job("0001", "in_progress"))
                assert await told("started"), SENT
                f.ended(moonraker)
                await f.update(state=end, total_duration=279.)
                assert await told("started", end), SENT
                await w.restart()
                check(f"Pushraker restarted after the next print ({end}): "
                      "not told a second time", await told(wait=0), SENT)
                await f.begin("0003")
                check("...and the print after it is",
                      await told("started"), SENT)
            finally:
                await w.close()


async def test_job_listed_late():
    print("the job history's running job, when Moonraker lists it late")
    from types import SimpleNamespace as NS
    sys.path.insert(0, os.path.join(HERE, ".."))
    from harnesses.moonraker import shim as mod
    listed = []

    now = [""]

    async def call(method, _args):
        if method == "printer.objects.query":
            return {"status": {"print_stats": {"state": now[0]}}}
        return {"jobs": list(listed)}
    h = mod.History(NS(client=NS(call=call)))

    async def seen(state, *jobs, really=""):
        listed[:] = [{"job_id": i, "status": s, "start_time": 1.}
                     for i, s in jobs]
        now[0] = really or state
        await h.refresh(state)
        return h.current_job_id
    lost, old = ("0001", "in_progress"), ("0000", "completed")
    got = [await seen("standby", lost, old), await seen("printing", lost, old),
           await seen("printing", ("0002", "in_progress"), lost, old),
           await seen("paused", ("0002", "in_progress"), lost, old),
           await seen("cancelled", ("0002", "cancelled"), lost, old),
           await seen("", ("0003", "in_progress"), lost, old),
           await seen("printing", ("0003", "in_progress"), lost, old)]
    check("a job lost in a power cut is never the print that begins; none "
          "until its own is listed", got == [
              "0001", None, "0002", "0002", None, "0003", "0003"], got)
    new = ("0004", "in_progress")
    got = [await seen("standby", new, really="printing"),
           await seen("printing", new)]
    check("...an old message, with the next print listed already: its id is "
          "kept", got == ["0004", "0004"], got)


async def test_cold_bed():
    print("Print complete on a bed that is cool already")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            await w.start()
            # (Bed cooled on, to the phone)
            real = w.c._pushraker_values

            def values():
                v = real()
                v["push"] = dict(v.get("push") or {}, enabled=True)
                v["bed_cooled"] = dict(v.get("bed_cooled") or {}, push=True)
                return v
            w.c._pushraker_values = values
            for bed, cold in ((60., False), (25., True)):
                f.bed = bed
                await f.begin("0001" if cold else "0002")
                await told("started")
                del SENT[:]
                f.ended("completed")
                await f.update(state="complete", print_duration=3600)
                await wait_for(lambda: "complete" in rids(), 5)
                text = dict(SENT).get("complete", "")
                check("Bed cooled isn't announced: it won't come" if cold
                      else "a hot bed: Bed cooled is announced",
                      text and ("when bed has cooled" in text) != cold, SENT)
                _t, body, _s = await w.c._compose(
                    "complete", "", "", {"bed_cold": True} if cold else {})
                check("...nor by the notification's own text" if cold
                      else "...by the notification's own text too",
                      ("when bed has cooled" in body) != cold, body)
        finally:
            del SENT[:]
            await w.close()


async def test_lost_over_a_restart():
    print("Connection lost for a printer that was away before a restart")
    MORE[:] = ["reconnected"]
    OPTIONS["reconnect_minutes"] = .05
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        try:
            await w.start()
            for site in list(w.srv.runner.sites):
                await site.stop()
            await w.fake.drop()
            await parts.pause(.8)
            # (restart() waits for the printer, which doesn't answer)
            await w.client.close()
            del SENT[:]
            w.host = type(w.host)(data)
            w.client = ts.TestClient(ts.TestServer(w.host.app()))
            await w.client.start_server()
            check("the printer still doesn't answer: Connection lost, though "
                  "this Pushraker never saw it",
                  await told("reconnected", wait=9.), SENT)
            c = next(iter(w.host.printers.values())).component
            c._lost_kept -= 600.
            await c._on_reconnected(0.)
            check("...and restored, with the whole time", await told(
                "reconnected", "reconnected", wait=5.)
                and SENT[-1][1] == "Unreachable for 10m.", SENT)
        finally:
            del MORE[:], SENT[:]
            OPTIONS.clear()
            await asyncio.wait({asyncio.ensure_future(w.client.close())},
                               timeout=5)


async def test_connection_restored():
    print("Connection restored for a Connection lost from before a restart")
    MORE[:] = ["reconnected"]
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        try:
            await w.start()
            await w.restart()
            check("Pushraker starts and the printer answers: nothing",
                  await told(wait=1.), SENT)
            OPTIONS["reconnect_minutes"] = w.c.reconnect_minutes = .005
            await w.c._on_connection_lost()
            check("the printer doesn't answer: Connection lost",
                  await told("reconnected"), SENT)
            await w.c._connection_lost()
            check("...once in an outage", rids() == ["reconnected"], SENT)
            path, rec = w.kept(".pushraker.json")

            async def ten_minutes_ago():
                with open(path, "w") as fh:
                    json.dump(dict(rec, lost=time.time() - 600), fh)
            await w.restart(ten_minutes_ago)
            check("Pushraker restarted, then the printer answers: "
                  "Connection restored, with the whole time",
                  await told("reconnected") and
                  SENT[0][1] == "Unreachable for 10m.", SENT)
            await w.restart()
            check("...once", await told(wait=1.), SENT)

            async def lost_again():
                await w.c._on_connection_lost()
                return await told("reconnected", wait=1.5)
            await w.restart()
            check("unreachable again within the hour, Pushraker restarted "
                  "in between: not sent", not await lost_again()
                  and not SENT, SENT)
            await w.c._on_reconnected(700.)
            check("...nor its Connection restored", await told(wait=1.), SENT)
            path, rec = w.kept(".pushraker.json")

            async def an_hour_ago():
                with open(path, "w") as fh:
                    json.dump(dict(rec, lost_sent=time.time() - 3601), fh)
            await w.restart(an_hour_ago)
            check("...after an hour, sent", await lost_again(), SENT)
        finally:
            del MORE[:], SENT[:]
            OPTIONS.clear()
            await w.close()


class ReadyTwice(Printer):
    """Moonraker has just started: it says that Klipper is ready while the
    first look at the printer, which takes a while, is still going on."""
    twice = 0

    async def answer(self, method, params):
        if self.twice:
            await asyncio.sleep(.02)
            if method == "printer.info" and self.twice > 1:
                self.twice = 1      # (once for each connection)
                asyncio.get_running_loop().call_soon(
                    lambda: asyncio.ensure_future(
                        self.push("notify_klippy_ready", [])))
        return await super().answer(method, params)


async def test_ready_twice():
    print("connected again, and Moonraker's \"Klipper is ready\" with it")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake = ReadyTwice()
        try:
            await w.start()
            await f.begin("0001")
            check("(a print begins)", await told("started"), SENT)

            async def over():
                f.twice = 2
                f.ended("completed", ago=20)
                f.ps = dict(f.ps, state="complete", total_duration=300)
            await w.drop(over)
            check("it completed meanwhile: told once, and no restart of the "
                  "firmware that never was", await told("complete"), SENT)
            f.twice = 0
            del SENT[:]
            await f.begin("0002")
            await told("started")
            await w.restart(over)
            check("...the same after a restart of Pushraker",
                  await told("complete"), SENT)
            f.twice = 0
            del SENT[:]
            await f.klipper_restarts()
            check("Klipper really restarted: told",
                  await told("klipper_restart"), SENT)
        finally:
            await w.close()


async def test_restored_not_waited_for():
    print("Connection restored can't be sent yet: the printer is followed "
          "all the same")
    MORE[:] = ["reconnected"]
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        try:
            await w.start()
            OPTIONS["reconnect_minutes"] = w.c.reconnect_minutes = .005
            GATE[0] = asyncio.Event()
            asked, answer = [], w.fake.answer

            async def noted(method, params):
                asked.append(method)
                return await answer(method, params)
            w.fake.answer = noted
            await w.fake.drop()
            ok = await wait_for(lambda: w.c._lost_announced, 5)
            check("(Connection lost is on its way)", ok)
            # (Moonraker tells a new connection nothing before that)
            check("connected again: what the printer does is subscribed to",
                  await wait_for(lambda: "printer.objects.subscribe" in asked,
                                 15), asked)
            await w.fake.begin("0001")
            await wait_for(lambda: w.c._job_active, 4)
            GATE[0].set()
            check("...and everything is told once the internet is back",
                  await wait_for(lambda: sorted(rids()) == [
                      "reconnected", "reconnected", "started"], 4), SENT)
        finally:
            GATE[0] = None
            del MORE[:], SENT[:]
            OPTIONS.clear()
            await w.close()


async def test_maintenance_between_prints():
    print("Maintenance due comes between prints, over a restart too")
    from pushraker import component as comp
    was = comp.MAINT_GAP, comp.MAINT_SETTLE, comp.MAINT_EVERY
    comp.MAINT_GAP, comp.MAINT_SETTLE, comp.MAINT_EVERY = 4., .05, .3
    MORE[:] = ["maintenance"]

    def count():
        return rids().count("maintenance")

    def due(n):
        DUE[:] = [{"id": f"grease{n:02}", "name": "Grease", "every": 10,
                   "used": 10}]
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            due(1)
            f.jobs = [job("0001", "completed", ago=7200)]
            await w.start()
            check("due while the printer has long been without a print: at "
                  "once", await wait_for(lambda: count() == 1, 3), SENT)
            await f.begin("0002")
            await wait_for(lambda: "started" in rids(), 8)
            due(2)
            await w.restart()
            await parts.pause(1.5)
            check("due during a print, Pushraker restarted in it: not told",
                  not count(), SENT)
            f.ended("cancelled")
            await f.update(state="cancelled")
            await parts.pause(2.)
            await f.begin("0003")
            await parts.pause(3.5)
            check("the next print began before the gap was over: not told",
                  not count(), SENT)
            f.ended("completed")
            await f.update(state="complete")
            end = time.time()
            await parts.pause(1.)
            at = w.kept(".pushraker.json")[1]["print_end"]["at"]
            comp.MAINT_GAP = 8.
            await w.restart()
            check("restarted within the gap: not told yet, and the end of "
                  "the print is still the same", not count() and
                  w.kept(".pushraker.json")[1]["print_end"]["at"] == at,
                  (SENT, at))
            ok = await wait_for(lambda: count(), 12)
            took = time.time() - end
            check("...told when the gap is over, counted from the print's "
                  "end", ok and 8. <= took + .1 and took < 10.5, took)
            await w.restart()
            await parts.pause(1.)
            check("...once", not count(), SENT)
        finally:
            comp.MAINT_GAP, comp.MAINT_SETTLE, comp.MAINT_EVERY = was
            del MORE[:], DUE[:], SENT[:]
            await w.close()


async def test_custom_once_per_print():
    print("custom notifications once per print job, over a restart")
    base = {"when": "printer.heater_bed.temperature > 50", "title": "x",
            "contents": "x", "evaluate": "poll", "repeat_minutes": 0}
    CUSTOM[:] = [dict(base, name="once", repeat="job"),
                 dict(base, name="pauses", repeat="job_pause")]
    both = ["custom_once", "custom_pauses"]
    MORE[:] = both
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake

        async def turns_true():
            """What it reads isn't known at the first look, then is."""
            del SENT[:]
            w.c._custom_was.clear()
            for bed in (20., 60.):
                f.bed = bed
                await w.c._custom_check()
            await parts.pause(.5)
            return sorted(rids())
        try:
            f.bed = 20.
            await w.start()
            await f.begin("0001")
            await told("started")
            got = await turns_true()
            check("sent in the print", got == both, SENT)
            await w.restart()
            got = await turns_true()
            check("Pushraker restarted in the same print: not again",
                  not got, SENT)
            # Not known yet which print the printer has
            w.c._custom_job.clear()
            w.c._marks_due = True
            got = await turns_true()
            check("...nor before that print is read", not got and
                  not w.c._custom_was, (SENT, w.c._custom_was))
            w.c._marks_back()
            await f.update(state="paused", total_duration=40)
            await told("paused")
            await f.update(state="printing", total_duration=90)
            await wait_for(lambda: "resumed" in rids(), 8)
            await parts.pause(.3)
            await w.restart()
            got = await turns_true()
            check("a pause, then a restart: only the one that may come "
                  "again after a pause", got == ["custom_pauses"], SENT)
            await w.restart()
            got = await turns_true()
            check("...once", not got, SENT)
            f.ended("completed")
            await f.update(state="complete")
            await wait_for(lambda: "complete" in rids(), 8)
            await wait_for(lambda: w.kept()[1]["told"] == "complete", 3)
            await w.restart()
            got = await turns_true()
            check("restarted after the print: still that print job",
                  not got, SENT)

            async def next_print():
                f.jobs.insert(0, dict(job("0002", "in_progress"),
                                      start_time=time.time()))
                f.ps = dict(f.ps, state="printing", print_duration=5,
                            total_duration=5)
            await w.restart(next_print)
            got = await turns_true()
            check("another print began while Pushraker restarted: sent",
                  got == both, SENT)
            # A record of an earlier version, and a damaged one
            for new in ({}, {"sent": 5, "report": "x"}):
                async def older():
                    path, rec = w.kept()
                    rec.pop("sent"), rec.pop("report")
                    with open(path, "w") as fh:
                        json.dump(dict(rec, **new), fh)
                before = w.kept()[1]["id"]
                await w.restart(older)
                kind = f"with {new}" if new else "of an earlier version"
                check(f"print.json {kind}: the print is still followed",
                      w.kept()[1]["id"] == before and w.c._job_active,
                      w.kept()[1])
        finally:
            del MORE[:], CUSTOM[:], SENT[:]
            await w.close()


async def test_custom_each_time():
    print("custom notifications sent each time, over a restart")
    base = {"title": "x", "contents": "x", "evaluate": "poll",
            "repeat_minutes": 30}
    CUSTOM[:] = [dict(base, name="long", repeat="change",
                      when="job.time.estimated > 3600"),
                 dict(base, name="layer", repeat="change",
                      when="job.layer > 2"),
                 dict(base, name="bed", repeat="minutes",
                      when="printer.heater_bed.temperature > 50")]
    MORE[:] = ["custom_long", "custom_layer", "custom_bed"]
    name = "benchy.gcode"

    def knows(what):
        files = w.c.server.lookup_component("file_manager")
        files.meta[name] = {"estimated_time": 7200} if what else {}

    async def look():
        del SENT[:]
        await w.c._custom_check()
        await parts.pause(.4)
        return sorted(r for r in rids() if r.startswith("custom"))

    def coming(on):
        w.c.server.lookup_component("file_manager").coming = \
            lambda f: on and f == name
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake
        try:
            f.bed = 20.
            await w.start()
            await f.begin("0001")
            await told("started")
            knows(False)
            await look()
            knows(True)
            f.bed = 60.
            check("sent when they turn true", await look() ==
                  ["custom_bed", "custom_long"], SENT)
            await f.update(info={"current_layer": 3, "total_layer": 50})
            check("...the layer too", await look() == ["custom_layer"], SENT)
            w.c._custom_save(True)
            path, rec = w.kept("custom.json")

            await w.restart()
            w.c._custom_was.clear()
            knows(False)
            coming(True)
            f.bed = 20.
            await f.update(info={"current_layer": 1, "total_layer": 50})
            # (as it was read at the start: a look may have been already)
            with open(path, "w") as fh:
                json.dump(rec, fh)
            w.c._custom_disk = None
            w.c._custom_load()
            got = [await look(), await look()]
            knows(True)
            coming(False)
            f.bed = 60.
            await f.update(info={"current_layer": 3, "total_layer": 50})
            got.append(await look())
            check("Pushraker restarted, the file's values come later: not "
                  "sent again; nor the one with its minutes; what doesn't "
                  "need the file is", got == [[], [], ["custom_layer"]], got)
            knows(False)
            await look()
            knows(True)
            w.c._custom_sent.clear()
            check("...false and true again after that: sent",
                  await look() == ["custom_long"], SENT)

            # On disk, by itself, and through the start
            w.c._custom_save(True)
            path, rec = w.kept("custom.json")
            check("what was true, and when each was sent, is kept",
                  rec["long"]["print"] == w.kept()[1]["id"]
                  and "when" not in rec["bed"]
                  and all("at" in x for x in rec.values()), rec)

            async def half_an_hour_ago():
                f.bed = 20.
                with open(path, "w") as fh:
                    json.dump({k: dict(v, at=v["at"] - 1801)
                               for k, v in rec.items()}, fh)
            await w.restart(half_an_hour_ago)
            await look()
            f.bed = 60.
            check("...its minutes are over: sent", await look() ==
                  ["custom_bed"], SENT)

            async def next_print():
                f.jobs.insert(0, dict(job("0002", "in_progress"),
                                      start_time=time.time()))
                f.ps = dict(f.ps, state="printing", print_duration=5,
                            total_duration=5)
            await w.restart(next_print)
            w.c._custom_was.clear()
            w.c._custom_before["long"] = tuple(
                rec["long"][k] for k in ("when", "print"))
            knows(False)
            coming(True)
            await look()
            knows(True)
            check("another print began while Pushraker restarted: sent",
                  "custom_long" in await look(), SENT)
            for text in ("[]", "{", '{"long": 5}', '{"long": {"at": "x"}}'):
                async def damaged():
                    with open(path, "w") as fh:
                        fh.write(text)
                await w.restart(damaged)
                try:
                    await look()
                    ok = w.c._custom_was
                except Exception as e:
                    ok = repr(e)
                check(f"custom.json damaged ({text}): the looks go on",
                      isinstance(ok, dict) and len(ok) == 3, ok)
        finally:
            del MORE[:], CUSTOM[:], SENT[:]
            await w.close()


async def test_status_report():
    print("the status report's interval, over a restart")
    MORE[:] = ["status_report"]
    OPTIONS["report_interval"] = 120.
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake

        async def at(minutes, **ps):
            await f.update(print_duration=minutes * 60.,
                           total_duration=minutes * 60. + 60, **ps)
            await parts.pause(.4)
            return rids().count("status_report")

        def due():
            return w.kept()[1]["report"]
        try:
            await w.start()
            await f.begin("0001")
            await told("started")
            check("before the interval: nothing", not await at(100), SENT)
            await w.restart()
            check("restarted 20 minutes before a report is due: nothing yet",
                  not await at(119), SENT)
            check("...sent when it is due", await at(120.5) == 1, SENT)
            await wait_for(lambda: due() == 240.5 * 60, 3)
            await w.restart()
            check("restarted right after it: not again",
                  not await at(121) and not await at(240), SENT)

            async def past_it():
                f.ps = dict(f.ps, print_duration=250 * 60.,
                            total_duration=251 * 60.)
            await w.restart(past_it)
            check("due while Pushraker restarted: sent when it is back, "
                  "once", await at(250.2) == 1 and await at(251) == 1, SENT)
            GATE[0] = asyncio.Event()
            del SENT[:]
            await at(371)
            check("...stopped while the next one is on its way: not kept "
                  "as sent", not SENT and due() == 370.2 * 60, due())
            GATE[0] = None
            await w.restart()
            check("...sent when it is back", await at(372) == 1, SENT)

            async def earlier_version():
                path, rec = w.kept()
                rec.pop("report")
                with open(path, "w") as fh:
                    json.dump(rec, fh)
            await w.restart(earlier_version)
            check("a print an earlier version followed: at the next "
                  "multiple of the interval", not await at(479)
                  and await at(480) == 1, SENT)
        finally:
            GATE[0] = None
            del MORE[:], SENT[:]
            OPTIONS.clear()
            await w.close()


class BusyPrinter(Printer):
    """...with Pushraker's macros, whose Klipper runs no G-code before
    `free` is set (it is in its start macro, heating)."""

    def __init__(self):
        super().__init__()
        self.objects = self.objects + ["gcode_macro _PUSHRAKER_HOOKS",
                                       "gcode_macro _PUSHRAKER_HOOKS_SET"]
        self.free, self.asked = asyncio.Event(), 0
        self.free.set()

    async def answer(self, method, params):
        r = await super().answer(method, params)
        if "gcode_macro _PUSHRAKER_HOOKS" in params.get("objects", {}):
            # (at the file's defaults: Klipper was restarted)
            r["status"]["gcode_macro _PUSHRAKER_HOOKS"] = {
                "complete": 0, "cancelled": 0, "fault": 0, "lift_mm": 0,
                "lift_ceiling": 0, "via_console": 0, "version": 4}
        return r

    async def h_ws(self, request):
        ws = ts.web.WebSocketResponse()
        await ws.prepare(request)
        self.ws.append(ws)

        async def one(d):
            if d["method"] == "printer.gcode.script":
                self.asked += 1
                await self.free.wait()
                r = "ok"
            else:
                r = await self.answer(d["method"], d.get("params") or {})
            if not ws.closed:
                await ws.send_json({"jsonrpc": "2.0", "id": d["id"],
                                    "result": r})
        async for msg in ws:
            d = json.loads(msg.data)
            if "method" in d:
                asyncio.ensure_future(one(d))
        return ws


async def test_started_in_a_long_command():
    print("Pushraker starts while the printer is in its start macro")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        f = w.fake = BusyPrinter()
        try:
            await w.start()

            async def begins():
                f.free.clear()
                f.asked = 0
                await f.begin("0001", print_duration=0, total_duration=5)
            await w.restart(begins)
            check("the print is told while Klipper is still in it",
                  await told("started") and not f.free.is_set(), SENT)
            await wait_for(lambda: f.asked, 5)
            check("(the macros' values were asked for)", f.asked > 0)
            await f.update(state="paused")
            check("...and a pause in it", await told("started", "paused"),
                  SENT)
        finally:
            f.free.set()
            await w.close()


async def main():
    back = stand_in()
    try:
        for name, t in list(globals().items()):
            if name.startswith("test_") and parts.wanted(name):
                try:
                    await asyncio.wait_for(t(), 120)
                except BaseException as e:
                    if os.environ.get("TRACE"):
                        import traceback
                        traceback.print_exc()
                    check(name, False, repr(e))
    finally:
        back()


if __name__ == "__main__":
    if ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
