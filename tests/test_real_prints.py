#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How a print that fails, is cancelled or is lost is told, by what the real
Klipper and Moonraker send: fixtures/moonraker-prints.json, recorded from
Klipper and Moonraker of 2022 and of December 2026 with only the hardware
simulated. Each recording is played to Pushraker standalone (test_restarts
.py's World) and on the printer (test_pushraker.py's stand-in Moonraker),
its pauses shortened. Only the fields of print_stats that were subscribed
are sent, as Moonraker does.

  python3 tests/test_real_prints.py [test_name ...]     (needs aiohttp)
"""

import asyncio
import json
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
import test_restarts as tr  # noqa: E402
import test_standalone as ts  # noqa: E402

check, told, SENT, rids = ts.check, tr.told, tr.SENT, tr.rids
pn = tp.pn
with open(os.path.join(HERE, "fixtures", "moonraker-prints.json"),
          encoding="utf-8") as fh:
    PRINTS = json.load(fh)
RANGE = "Move out of range: 900.000 80.000 0.400"
STOPPED = "Klipper stopped during the print job."
RESTARTED = "The printer restarted during the print job."
# What each recording is told as: (notification, words in it)
WANT = {
    "error-mainsail-now-now": ("error", RANGE),
    "cancel-mainsail-now-now": ("cancelled", ""),
    "error-plain-now-now": ("error", RANGE),
    "error-plain-2022-2022": ("error", RANGE),
    "shutdown-plain-now-now": ("shutdown", "ADC out of range"),
    "shutdown-plain-2022-2022": ("shutdown", "ADC out of range"),
    "restart-plain-now-now": ("error", STOPPED),
    "restart-plain-2022-2022": ("error", STOPPED),
    "crash-plain-now-now": ("error", STOPPED),
    "crash-plain-2022-2022": ("error", STOPPED),
    "powercut-plain-now-now": ("error", RESTARTED),
    "powercut-plain-2022-2022": ("error", RESTARTED)}
STEP = .04      # seconds between two events here


def now(j):
    """A record of the job history, as if it was printed just now."""
    end = j.get("end_time")
    return dict(j, start_time=time.time() - (
        (end - j["start_time"]) * .05 if end else 0.),
        end_time=time.time() if end else None)


def only(ps, fields):
    return {k: v for k, v in ps.items() if fields is None or k in fields}


class Moonraker(tr.Printer):
    """...that sends only the fields that were subscribed."""
    fields = None

    async def answer(self, method, params):
        r = await super().answer(method, params)
        if method == "printer.objects.subscribe":
            self.fields = params["objects"].get("print_stats")
            r["status"]["print_stats"] = only(
                r["status"].get("print_stats") or {}, self.fields)
        return r


async def play(w, name, upto=None, skip=(), slow=0.):
    """The recording, as this Moonraker sends it (`upto`: not from this
    event on; `skip`: without these console lines; `slow`: this long
    before Klipper is ready again)."""
    f, events = w.fake, PRINTS[name]
    record = events[-1][2][0]
    for _t, method, p in events:
        if method == upto:
            break
        await asyncio.sleep(STEP)
        if method == "notify_status_update":
            new = p[0].get("print_stats") or {}
            f.ps = dict(f.ps, **new)
            hook = p[0].get("webhooks")
            if hook:
                f.klippy = hook.get("state", f.klippy)
                f.message = hook.get("state_message", f.message)
            sent = dict(p[0], print_stats=only(new, f.fields))
            sent.pop("webhooks", None)
            await f.push(method, [sent, 0.])
        elif method == "notify_history_changed":
            j = now(p[0]["job"])
            f.jobs = [j] + [x for x in f.jobs if x["job_id"] != j["job_id"]]
            await f.push(method, p)
        elif method == "notify_gcode_response":
            if not p[0].startswith(tuple(skip) or ("-none-",)):
                await f.push(method, p)
        elif method == "(connection closed)":
            # The power is gone: what is there once it is back
            f.jobs = [dict(record, start_time=f.jobs[0]["start_time"])] \
                + f.jobs[1:]
            f.ps = dict(f.ps, state="standby", filename="",
                        print_duration=0., total_duration=0., message="")
            f.ept, f.uptime = 1., 20.
            await f.drop()
            await parts.pause(1.5)
        elif method == "notify_klippy_ready":
            await asyncio.sleep(slow)
            f.klippy, f.message, f.ept = "ready", "Printer is ready", 1.
            f.ps = dict(f.ps, state="standby", filename="",
                        print_duration=0., total_duration=0., message="")
            await f.push(method, [])
        elif method.startswith("notify_"):
            await f.push(method, p)


def right(sent, want, words):
    """Started, then the end, once: nothing beside them."""
    got = [(r, t) for r, t in sent if r not in ("klipper_restart",
                                                "bed_cooled")
           and "Not dealt with" not in t and "Shut down for" not in t]
    file = got[0][1].split("\n")[0] if got else "-"
    return [r for r, _ in got] == ["started", want] and words in got[1][1] \
        and got[1][1].split("\n")[0] == file


def news():
    """What was sent, without repeats of what waits for somebody."""
    return [x for x in SENT if "Not dealt with" not in x[1]
            and "Shut down for" not in x[1]]


async def nothing():
    pass


async def world(w, test):
    w.fake = Moonraker()
    try:
        await w.start()
        await test(w)
    finally:
        tr.GATE[0] = None
        await w.close()
        del SENT[:]


async def test_standalone():
    print("the recordings, standalone: told once, as what they were")
    for name, (want, words) in WANT.items():
        async def one(w):
            await play(w, name)
            await tr.wait_for(lambda: want in rids(), 8)
            await parts.pause(.9)
            check(f"{name}: {want}", right(SENT, want, words), SENT)
            end = [t for r, t in SENT if r == want]
            check("...and not that Pushraker was away",
                  end and "couldn't reach" not in end[0], end)
            await tr.wait_for(lambda: w.kept()[1].get("told") in (
                "error", "cancelled"), 3)
            await w.restart(nothing)
            await parts.pause(1.)
            check("...Pushraker restarted: not again", not news(), SENT)
            await w.drop()
            await parts.pause(1.)
            check("...the connection lost: not again", not news(), SENT)
        with tempfile.TemporaryDirectory() as data:
            await world(tr.World(data), one)


async def test_standalone_variants():
    print("the same without the print hook, and with a Klipper that stays "
          "away")

    async def no_hook(w):
        await play(w, "error-mainsail-now-now", skip=("pushraker_hook",))
        await tr.wait_for(lambda: len(SENT) > 1, 5)
        await parts.pause(.8)
        check("a print that failed, no hook: Error",
              right(SENT, "error", RANGE), SENT)

    async def no_hook_cancel(w):
        await play(w, "cancel-mainsail-now-now", skip=("pushraker_hook",))
        await tr.wait_for(lambda: len(SENT) > 1, 5)
        await parts.pause(.8)
        check("a cancel, no hook: Print cancelled",
              right(SENT, "cancelled", ""), SENT)

    async def stays_down(w):
        await play(w, "crash-plain-now-now", upto="notify_klippy_ready")
        check("Klipper crashed and doesn't come back: Error all the same",
              await told("started", "error") and STOPPED in SENT[1][1],
              SENT)
        await w.fake.klipper_restarts()
        await parts.pause(1.)
        check("...and nothing more when it is back",
              rids() == ["started", "error", "klipper_restart"], SENT)

    async def shut_off(w):
        tr.ROWS, was = tuple(r for r in tr.ROWS if r != "shutdown"), tr.ROWS
        try:
            w.c.rows = {r: ("none", []) for r in tr.ROWS}
            await play(w, "shutdown-plain-now-now",
                       upto="notify_klippy_disconnected")
            check("Klipper shutdown turned off, the print it ended: Error, "
                  "with why, while Klipper is still shut down",
                  await told("started", "error")
                  and "ADC out of range" in SENT[1][1], SENT)
            await w.fake.klipper_restarts()
            await parts.pause(1.)
            check("...once", rids().count("error") == 1, SENT)
        finally:
            tr.ROWS = was

    async def moonraker_stops(w):
        """Moonraker of 2022 stops: it says that Klipper is gone, then it
        is gone itself. The print goes on."""
        await play(w, "restart-plain-2022-2022",
                   upto="notify_klippy_disconnected")
        f = w.fake
        f.jobs[0] = dict(f.jobs[0], status="server_exit",
                         end_time=time.time())
        await f.push("notify_klippy_disconnected", [])
        await parts.pause(.8)
        await f.drop()
        await parts.pause(3.)
        lost = [t for r, t in SENT if r == "error"]
        check("Moonraker restarts in a print: no Error", not lost, SENT)
        await f.update(state="complete", total_duration=900.)
        await tr.wait_for(lambda: "complete" in rids(), 5)
        check("...and its end is told", rids().count("complete") == 1
              and "error" not in rids(), SENT)

    async def paused_heard_first(w):
        """An emergency stop: "paused" comes a moment before the shutdown."""
        name = "shutdown-plain-now-now"
        real = PRINTS[name]
        late = next(e for e in real if e[1] == "notify_status_update"
                    and e[2][0].get("print_stats", {}).get("state")
                    == "paused")
        events = [e for e in real if e is not late]
        at = next(i for i, e in enumerate(events) if e[2] == [
            "// Klipper state: Shutdown"])
        PRINTS[name] = events[:at] + [late] + events[at:]
        try:
            await play(w, name, upto="notify_klippy_disconnected")
            check("an emergency stop: Klipper shutdown, no Print paused",
                  await told("started", "shutdown"), SENT)
        finally:
            PRINTS[name] = real

    async def no_history(w):
        w.fake.jobs = []
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        w.fake.jobs = []
        await w.fake.push("notify_klippy_disconnected", [])
        check("Klipper stopped, and no job history says so: Error",
              await told("started", "error") and STOPPED in SENT[1][1],
              SENT)

    async def no_history_soon_back(w):
        w.fake.jobs = []
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        w.fake.jobs = []
        was, pn.GONE_LOOKS = pn.GONE_LOOKS, (0., .1, .2)
        await w.fake.klipper_restarts()
        ok = await told("started", "error", "klipper_restart")
        pn.GONE_LOOKS = was
        check("Klipper restarted in a print and is back at once, and no "
              "job history says so: Error",
              ok and STOPPED in SENT[1][1], SENT)

    async def ended_well(w):
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        f = w.fake
        f.ended("completed")
        await f.update(state="complete")
        assert await told("started", "complete"), SENT
        await f.push("notify_klippy_disconnected", [])
        await parts.pause(.5)
        await f.klipper_restarts()
        await parts.pause(1.)
        check("Klipper restarted with a finished print on the plate: no "
              "Error", rids() == ["started", "complete",
                                  "klipper_restart"], SENT)

    async def typed(w):
        f = w.fake
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")

        async def at(pos):
            await f.push("notify_status_update", [{"virtual_sdcard": {
                "file_position": pos, "progress": .5}}, 0.])
        await f.push("notify_gcode_response", ["!! Move out of range: 999"])
        for pos in (800, 860, 900):
            await at(pos)
        await f.push("notify_gcode_response", ["pushraker_hook cancelled"])
        await parts.pause(.2)
        f.ended("cancelled")
        await f.update(state="cancelled")
        check("a wrong command typed in the console, later a cancel: Print "
              "cancelled", await told("started", "cancelled"), SENT)

    async def typed_long_line(w):
        f = w.fake
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        await f.push("notify_status_update", [{"virtual_sdcard": {
            "file_position": 700}}, 100.])
        await f.push("notify_gcode_response",
                     ["!! Extrude below minimum temp"])
        # (the file stands on M109, and is one line further only when
        # that has heated up)
        was, pn.FAILED_STALE = pn.FAILED_STALE, .05
        await parts.pause(.2)
        await f.push("notify_status_update", [{"virtual_sdcard": {
            "file_position": 800}}, 160.])
        await parts.pause(.1)
        pn.FAILED_STALE = was
        await f.push("notify_gcode_response", ["pushraker_hook cancelled"])
        await parts.pause(.2)
        f.ended("cancelled")
        await f.update(state="cancelled")
        check("a wrong command typed while the file waits on one long "
              "line, the file one line further, a cancel: Print cancelled",
              await told("started", "cancelled"), SENT)

    async def failed_late(w):
        f = w.fake
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        await f.push("notify_status_update", [{"virtual_sdcard": {
            "file_position": 700}}, 100.])
        await f.push("notify_gcode_response", ["!! " + RANGE])
        # (the connection stalls: where the file failed, which Klipper
        # sent a quarter of a second after the error, comes late)
        was, pn.FAILED_STALE = pn.FAILED_STALE, .05
        await parts.pause(.2)
        await f.push("notify_status_update", [{"virtual_sdcard": {
            "file_position": 800}}, 100.01])
        await parts.pause(.1)
        pn.FAILED_STALE = was
        await f.push("notify_gcode_response", ["pushraker_hook cancelled"])
        await parts.pause(.2)
        f.ended("cancelled")
        await f.update(state="cancelled")
        check("a print that failed, where it failed heard late (a slow "
              "network): Error, not Print cancelled",
              await told("started", "error") and RANGE in SENT[1][1], SENT)

    async def paused_first(w):
        f = w.fake
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        await f.push("notify_gcode_response", ["!! Filament sensor"])
        await f.update(state="paused")
        assert await told("started", "paused"), SENT
        f.ended("cancelled")
        await f.update(state="cancelled")
        check("an error that paused the print, and somebody cancels it: "
              "Print cancelled", await told("started", "paused",
                                            "cancelled"), SENT)

    async def cancel_fails(w):
        f = w.fake
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        await f.push("notify_gcode_response", ["pushraker_hook cancelled"])
        await f.push("notify_gcode_response",
                     ["!! Extrude below minimum temp"])
        await parts.pause(.1)
        f.ended("cancelled")
        await f.update(state="cancelled")
        check("a cancel whose own macro fails: Print cancelled",
              await told("started", "cancelled"), SENT)

    async def end_fails(w):
        f = w.fake
        await play(w, "restart-plain-now-now",
                   upto="notify_klippy_disconnected")
        await f.push("notify_gcode_response", ["pushraker_hook complete"])
        assert await told("started", "complete"), SENT
        for line in ("!! Move out of range: 0 0 260",
                     "pushraker_hook cancelled"):
            await f.push("notify_gcode_response", [line])
        await parts.pause(.1)
        f.ended("cancelled")
        await f.update(state="cancelled")
        check("an END_PRINT that fails after Print complete was sent, with "
              "Mainsail's macros: Error too, as with others",
              await told("started", "complete", "error")
              and "Move out of range" in SENT[-1][1], SENT)

    for one in (no_hook, no_hook_cancel, stays_down, shut_off,
                moonraker_stops, paused_heard_first, no_history,
                no_history_soon_back,
                ended_well, typed, typed_long_line, failed_late, paused_first,
                cancel_fails,
                end_fails):
        with tempfile.TemporaryDirectory() as data:
            await world(tr.World(data), one)


# ---- on the printer ------------------------------------------------------

class AsksLater(pn.printers.Printer):
    """The Creality Hi: whether it can go on with the print is known only
    once its own program has asked (`asks`), `wait` s at most."""
    asks, wait = False, 1.2
    looks = [0, 0]      # begun, ended with nothing

    async def recovery_kind(self, _query):
        return "creality"

    async def interrupted_print(self, _query):
        end = time.monotonic() + self.wait
        self.looks[0] += 1
        while not AsksLater.asks:
            if time.monotonic() >= end:
                self.looks[1] += 1
                return None
            await asyncio.sleep(.05)
        return {"file": "powercut.gcode", "resume": "Screen."}


async def test_power_loss_twice_standalone():
    print("the power goes again before the printer has asked")
    detect, more = pn.printers.detect, list(tr.MORE)
    pn.printers.detect = lambda objs, *_a, **_k: AsksLater(objs)
    tr.MORE[:] = ["power_loss"]

    def twice(asks, want):
        async def one(w):
            # (the look at Pushraker's own start is over)
            await tr.wait_for(lambda: AsksLater.looks[0] ==
                              AsksLater.looks[1], 5)
            AsksLater.wait, n = 4., AsksLater.looks[0]
            await play(w, "powercut-plain-now-now")
            await tr.wait_for(lambda: AsksLater.looks[0] > n, 10)
            # (as if it had been on for a while)
            w.c.server._uptime = 80.
            w.fake.uptime, w.fake.ept, w.fake.klippy = 10., .5, "startup"
            await w.fake.drop()
            await tr.wait_for(lambda: AsksLater.looks[1] > n, 10)
            await asyncio.sleep(.5)
            check("...nothing said while it is off", rids() == ["started"],
                  SENT)
            w.fake.klippy, AsksLater.asks = "ready", asks
            await w.fake.push("notify_klippy_ready", [])
            check(f"then it {'asks' if asks else 'does not ask'}: {want}, "
                  "once", await tr.told("started", want), SENT)
        return one
    try:
        for asks, want in ((True, "power_loss"), (False, "error")):
            AsksLater.asks, AsksLater.wait = False, 1.2
            with tempfile.TemporaryDirectory() as data:
                await world(tr.World(data), twice(asks, want))
    finally:
        pn.printers.detect, tr.MORE[:] = detect, more
        AsksLater.asks, AsksLater.wait = False, 1.2


class Hist:
    """Moonraker's history component (`numbers`: since 2024 the current
    job's id is a number, and get_job reads a text as hexadecimal)."""

    def __init__(self, numbers):
        self.jobs, self.numbers = {}, numbers
        self.current_job_id = None
        if not numbers:
            self.cached_job_ids = []

    def put(self, j):
        n = int(j["job_id"], 16)
        self.jobs[n] = dict(j)
        if not self.numbers and j["job_id"] not in self.cached_job_ids:
            self.cached_job_ids.append(j["job_id"])
        self.current_job_id = None if j["status"] != "in_progress" \
            else n if self.numbers else j["job_id"]

    async def get_job(self, job_id):
        return self.jobs.get(int(job_id, 16) if isinstance(job_id, str)
                             else job_id)


ON = ("started", "paused", "complete", "cancelled", "error", "shutdown",
      "power_loss")
UP = [5000.]


class OnPrinter:
    """Pushraker inside Moonraker."""

    def __init__(self, name, printer=None, off=()):
        tp.reset_world()
        self.log, self.name, self.printer = [], name, printer
        self.on = [r for r in ON if r not in off]
        self.hist = Hist("now-now" in name)
        self.state, self.ps = "ready", {"state": "standby", "filename": ""}
        self.c = None
        self.begin(new=True)

    def begin(self, new=False):
        """Moonraker, and Pushraker in it, start."""
        low = None
        if not new:
            with open(self.c._low_path, encoding="utf-8") as fh:
                low = fh.read()
            self.c._closed = True
        self.server, self.c = tp.make({}, {
            r: [("ntfy", tp.FakeService(self.log, "ntfy"), False)]
            for r in self.on})
        if new and os.path.exists(self.c._print_path):
            os.remove(self.c._print_path)
            self.c._print = None
        if low is not None:
            with open(self.c._low_path, "w", encoding="utf-8") as fh:
                fh.write(low)
        self.server.extra_components = {"history": self.hist}
        self.server.get_klippy_state = lambda: self.state
        self.c._uptime = lambda: UP[0]
        self.c._boot_id = lambda: "boot"
        # (the stand-in is a U1, which goes on after a power cut)
        printer = self.printer or pn.printers.Printer
        pn.printers.detect = lambda objs, *_a, **_k: printer(objs)

    async def fire(self, event, *args):
        await self.server.handlers[event](*args)

    async def ready(self):
        self.state = "ready"
        self.ps = {"state": "standby", "filename": "", "message": "",
                   "print_duration": 0., "total_duration": 0.}
        tp.STATE.update(print_stats=dict(self.ps),
                        virtual_sdcard={"file_position": 0, "progress": 0.},
                        webhooks={"state": "ready", "state_message": ""})
        await self.fire("server:klippy_ready")

    async def play(self, upto=None):
        events = PRINTS[self.name]
        await self.ready()
        for _t, method, p in events:
            if method == upto:
                return
            await asyncio.sleep(STEP)
            if method == "notify_status_update":
                await self.status(p[0])
            elif method == "notify_history_changed":
                self.hist.put(now(p[0]["job"]))
            elif method == "notify_gcode_response":
                self.c._on_gcode_response(p[0])
            elif method == "notify_klippy_shutdown":
                self.state = "shutdown"
                await self.fire("server:klippy_shutdown")
            elif method == "notify_klippy_disconnected":
                self.state = "disconnected"
                tp.STATE["webhooks"] = {}
                await self.fire("server:klippy_disconnect")
            elif method == "(connection closed)":
                j = events[-1][2][0]
                self.hist.put(dict(j, start_time=self.hist.jobs[
                    int(j["job_id"], 16)]["start_time"]))
                self.hist.current_job_id = None
                UP[0] = 20.
                self.begin()
            elif method == "notify_klippy_ready":
                await self.ready()

    async def status(self, data):
        new, was = data.get("print_stats") or {}, dict(self.ps)
        self.ps.update(new)
        tp.STATE["print_stats"] = dict(self.ps)
        for k in ("virtual_sdcard", "webhooks"):
            tp.STATE.setdefault(k, {}).update(data.get(k) or {})
        await self.c._on_status_update(
            {k: v for k, v in data.items() if k != "webhooks"}, 0.)
        a, b = was["state"], self.ps["state"]
        if a != b:
            E = tp.JobEvent
            event = {"printing": E.RESUMED if a == "paused" else E.STARTED,
                     "paused": E.PAUSED, "complete": E.COMPLETE,
                     "cancelled": E.CANCELLED, "error": E.ERROR}[b]
            await self.fire("job_state:state_changed", event, was,
                            dict(self.ps))

    def got(self):
        out = []
        for e in self.log:
            if e["ok"]:
                t = e["title"].lower()
                out.append((next((r for r, x in (
                    ("started", "started"), ("cancelled", "cancelled"),
                    ("paused", "paused"), ("complete", "complete"),
                    ("shutdown", "shut"), ("power_loss", "power loss"),
                    ("error", "error")) if x in t), t), e["body"]))
        return out

    async def told(self, *want, wait=6.):
        await tp.came(lambda: len(self.got()) >= len(want), wait)
        await parts.pause(.8)
        return [r for r, _ in self.got()] == list(want)


async def test_on_printer():
    print("the recordings, on the printer: told once, as what they were")
    for name, (want, words) in WANT.items():
        UP[0] = 5000.
        p = OnPrinter(name)
        await p.play()
        ok = await p.told("started", want)
        check(f"{name}: {want}", ok and words in p.got()[1][1]
              and p.got()[1][1].startswith(name.split("-")[0])
              and "couldn't reach" not in p.got()[1][1], p.got())
        p.begin()
        await p.ready()
        check("...Moonraker restarted: not again",
              await p.told("started", want, wait=.1), p.got())


async def test_later_jobs():
    print("today's Moonraker, on the printer, past its ninth print")
    UP[0] = 5000.
    name = "restart-plain-now-now"
    for method, p in ((m, p) for _t, m, p in PRINTS[name]):
        if method == "notify_history_changed":
            p[0]["job"]["job_id"] = "000010"
    p = OnPrinter(name)
    await p.play(upto="notify_klippy_disconnected")
    check("the print's id is the one the job history finds it by",
          p.c._print["ids"].get("job") == "000010", p.c._print)
    p.hist.put(dict(p.hist.jobs[16], status="completed",
                    end_time=time.time()))
    p.begin()
    await p.ready()
    check("completed while Moonraker restarted, and Klipper with it: Print "
          "complete", await p.told("started", "complete"), p.got())


async def test_power_loss_recovery():
    print("a power cut on a printer that can go on with the print")
    saved = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    with saved:
        json.dump({"file_path": "/x/powercut.gcode"}, saved)

    class U1(pn.printers.Printer):
        power_loss_env_paths = (saved.name,)

    class Zmod(pn.printers.Printer):
        async def recovery_kind(self, _query):
            return "zmod"

        async def interrupted_print(self, _query):
            return dict(info) if info else None
    was = pn.PL_WAIT_TIME
    pn.PL_WAIT_TIME = .5
    name = "powercut-plain-now-now"
    try:
        for kind, printer in (("the U1", U1), ("Zmod", Zmod)):
            for can in (True, False):
                info = {"file": "powercut.gcode", "resume": "ZRESTORE."} \
                    if can else None
                for off in ((), ("power_loss",)):
                    UP[0] = 5000.
                    p = OnPrinter(name, printer, off)
                    real = p.ready

                    async def ready():
                        await real()
                        tp.STATE["virtual_sdcard"]["pl_env_valid"] = can
                    p.ready = ready
                    await p.play()
                    want = "power_loss" if can and not off else "error"
                    check(f"{kind}, {'saved' if can else 'nothing saved'}"
                          f"{', Power loss recovery off' if off else ''}: "
                          f"{want}, once", await p.told("started", want),
                          p.got())
                    p.begin()
                    await p.ready()
                    check("...Moonraker restarted: not again",
                          await p.told("started", want, wait=.1), p.got())
        # The U1's record is still valid, but of an older print: the
        # print lost now can't be gone on with, and is an Error
        with open(saved.name, "w") as f:
            json.dump({"file_path": "/x/older.gcode"}, f)
        UP[0] = 5000.
        p = OnPrinter(name, U1, ())
        real = p.ready

        async def ready():
            await real()
            tp.STATE["virtual_sdcard"]["pl_env_valid"] = True
        p.ready = ready
        await p.play()
        check("the U1, an older print's record: the lost print is an "
              "Error too", await p.told("started", "error", "power_loss")
              or await p.told("started", "power_loss", "error"), p.got())
    finally:
        pn.PL_WAIT_TIME = was
        os.unlink(saved.name)


async def test_power_loss_goes_on():
    global ON
    print("the Creality Hi goes on with the print after a power cut "
          "(recorded on 26 Dec 2026)")
    AsksLater.went_on = lambda _s, ps: bool(ps.get("power_loss")) and \
        ps["print_duration"] > 5
    was, ON = ON, ON + ("resumed",)
    try:
        for new in (False, True):
            UP[0], AsksLater.asks = 5000., True
            p = OnPrinter("powercut-plain-now-now", AsksLater)
            await p.play()
            await p.told("started", "power_loss")
            took = 0. if new else 74.18
            await p.status({"print_stats": {"filename": "powercut.gcode"}})
            await p.status({"print_stats": {
                "state": "printing", "total_duration": took,
                "print_duration": took, "power_loss": 1}})
            await tp.came(lambda: len(p.log) >= 3, 6.)
            await parts.pause(.8)
            titles = [e["title"] for e in p.log if e["ok"]]
            if new:
                check("the same file started anew is a new print",
                      len(titles) == 3 and "print started" in titles[2],
                      titles)
            else:
                check("it says resumed after power loss, not started",
                      len(titles) == 3 and "resumed after power loss" in
                      titles[2], titles)
    finally:
        ON = was
        AsksLater.asks = False
        del AsksLater.went_on


async def test_power_loss_next_print():
    print("another print is started before it is known whether the printer "
          "can go on with the lost one")
    UP[0], AsksLater.asks = 5000., False
    p = OnPrinter("powercut-plain-now-now", AsksLater)
    await p.play()
    await asyncio.sleep(.2)
    await p.status({"print_stats": {"state": "printing",
                                    "filename": "next.gcode"}})
    ok = await p.told("started", "error", "started")
    await asyncio.sleep(1.)
    check("the lost print is an Error, once, and the next one started",
          ok and len(p.got()) == 3 and "powercut" in p.got()[1][1]
          and "next" in p.got()[2][1], p.got())


async def main():
    back = tr.stand_in()
    detect = pn.printers.detect
    was = pn.STOPPED_LOOKS, pn.PRINT_LOOK
    pn.STOPPED_LOOKS, pn.PRINT_LOOK = (.1, .2, 1.5), 0.
    try:
        for name, t in list(globals().items()):
            if name.startswith("test_") and parts.wanted(name):
                standalone = "standalone" in name
                if not standalone and back is not None:
                    back()
                    back = None
                try:
                    await asyncio.wait_for(t(), 240)
                except BaseException as e:
                    if os.environ.get("TRACE"):
                        import traceback
                        traceback.print_exc()
                    check(name, False, repr(e))
    finally:
        pn.STOPPED_LOOKS, pn.PRINT_LOOK = was
        pn.printers.detect = detect
        if back is not None:
            back()


if __name__ == "__main__":
    if ts.web is None:
        print("aiohttp isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
