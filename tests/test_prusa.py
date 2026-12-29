#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Prusa connector (harnesses/prusa/) and its harnesses, standalone as
they run (host, connector, component), against a stand-in PrusaLink
(prusa_printer.py) made from Prusa's source. Nothing here was seen on a
printer yet.

test_recording replays a recording of the test kit for Prusa owners
(recording.jsonl, rev4). The one in fixtures/ is made up, in the kit's own
format, with every step of the kit's list. A real one:

  python3 tests/test_prusa.py path/to/recording.jsonl [printer's number]

prints what the printer did and what Pushraker would have sent.

  python3 tests/test_prusa.py [test_name ...]     (needs tornado)
"""

import asyncio
import importlib
import io
import json
import logging
import os
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import prusa_printer as pp  # noqa: E402
import test_standalone as ts  # noqa: E402
import test_restarts as tr  # noqa: E402

check, wait_for, SENT, told, rids = \
    ts.check, ts.wait_for, tr.SENT, tr.told, tr.rids
FIXTURE = os.path.join(HERE, "fixtures", "prusa-kit-rev4.jsonl")
SPEED = pp.Replay.SPEED


def part(name):
    """A module of the connector."""
    from pushraker import extensions
    return importlib.import_module(
        extensions.REGISTRY.module("prusa").__name__ + "." + name)


def faster():
    """The client's waits, SPEED times shorter; undone by what it returns."""
    from pushraker import extensions
    extensions.REGISTRY.install_dir = None
    c = part("client")
    was = {}
    for k in ("GAP", "PERIOD_BUSY", "PERIOD_IDLE", "LOST_AFTER",
              "RECONNECT_MIN", "RECONNECT_MAX", "REFUSED_WAIT", "IDLE_SURE",
              "IDLE_RESTARTED", "ATTENTION_WAIT", "ATTENTION_AGAIN"):
        was[k] = getattr(c, k)
        setattr(c, k, was[k] / SPEED)
    from pushraker import component
    poll, component.BED_COOL_POLL = component.BED_COOL_POLL, .3
    c.GAP, c.PERIOD_BUSY, c.PERIOD_IDLE = .002, .05, .1

    def back():
        component.BED_COOL_POLL = poll
        for k, v in was.items():
            setattr(c, k, v)
    return back


class World:
    """Pushraker standalone on a folder of its own, with one printer."""

    def __init__(self, data, body):
        del SENT[:]
        self.data, self.body = data, body
        self.host = self.client = self.c = None

    async def start(self):
        from pushraker.standalone import host as hostmod
        from pushraker import extensions as exmod
        exmod.REGISTRY.install_dir = None
        self.host = hostmod.Host(self.data)
        new = not self.host.conf["printers"]
        self.client = ts.TestClient(ts.TestServer(self.host.app()))
        await self.client.start_server()
        out = None
        if new:
            out = await ts.add_printer(self.client, kind="prusa",
                                       name="Steve", **self.body)
        await wait_for(lambda: self.host.printers, 10)
        if self.host.printers:
            self.c = next(iter(self.host.printers.values())).component
            await wait_for(lambda: self.c._ready_once, 15)
            await parts.pause(.6)
        return out

    async def stop(self):
        await self.client.close()
        self.client = None

    async def restart(self, meanwhile=None):
        await self.stop()
        if meanwhile is not None:
            await meanwhile()
        del SENT[:]
        await self.start()

    @property
    def mr(self):
        return next(iter(self.host.printers.values())).client


async def with_printer(fn, prepare=None, **k):
    link = pp.PrusaLink(ts.web, ts.TestServer, **k)
    if prepare:
        prepare(link)
    await link.start()
    with tempfile.TemporaryDirectory() as data:
        w = World(data, {"address": f"127.0.0.1:{link.port}",
                         "prusa_password": pp.PASSWORD})
        await w.start()
        try:
            await fn(link, w)
        finally:
            if w.client is not None:
                await w.stop()
            await link.off()
    return link


def said(i=-1):
    return SENT[i][1] if SENT else ""


async def test_prints():
    """A whole print, a cancelled one, one refused before it began."""
    print("Prints")

    async def run(link, w):
        check("nothing is told about a printer just added", await told(),
              SENT)
        link.number += 1
        link.print("ATTENTION")
        await parts.pause(.2)
        link.print(left=1500)
        ok = await told("started")
        check("started, after a question that was answered at once", ok, SENT)
        check("...by its name, without the G-code extension",
              "Box 0.2mm PLA" in said() and "bgcode" not in said(), said())
        st = w.mr._status()
        check("...with its picture", w.mr.jobs[-1].thumb == pp.PNG)
        check("the model", "prusa_model core_one" in st and
              w.c.printer.key == "prusa_coreone" and
              w.c.printer.model() == "Prusa CORE One", w.c.printer.key)
        link.print(progress=40., left=900, printed=600)
        await parts.pause(.3)
        st = w.mr._status()
        check("progress, times, temperatures",
              st["virtual_sdcard"]["progress"] == .4
              and st["print_stats"]["print_duration"] == 600.
              and st["prusa"]["time_left"] == 900.
              and st["extruder"]["temperature"] == 215.2
              and st["heater_bed"]["target"] == 60., st)
        check("the time left is the printer's", w.c.printer.left_seconds(
            "prusa", {}) == 900., w.c.printer._left)
        del SENT[:]
        link.print("PAUSED", 41., 880, 620)
        check("paused", await told("paused"), SENT)
        link.print(progress=41., left=880, printed=620)
        check("resumed", await told("paused", "resumed"), SENT)
        del SENT[:]
        link.print(progress=99., left=0, printed=1500)
        await parts.pause(.2)
        link.over("FINISHED")
        check("complete", await told("complete"), SENT)
        link.over("ATTENTION")
        await parts.pause(.2)
        link.over("FINISHED")
        await parts.pause(.2)
        link.over("IDLE")
        link.more = {"temp_bed": 25., "target_bed": 0.}
        await wait_for(lambda: "bed_cooled" in rids(), 8)
        await parts.pause(.5)
        check("...once, and the bed has cooled",
              sorted(rids()) == ["bed_cooled", "complete"], SENT)
        del SENT[:]
        link.more = {}
        link.number += 1
        link.print(left=1500)
        check("the next one, of the same name", await told("started"), SENT)
        link.over("STOPPED")
        await wait_for(lambda: "cancelled" in rids(), 8)
        check("cancelled", rids()[:2] == ["started", "cancelled"], SENT)
        link.over("IDLE")
        await parts.pause(.8)
        del SENT[:]
        link.number += 1
        link.print(left=900, printed=300)
        await told("started")
        link.print("PAUSED", 30., 900, 300)
        await wait_for(lambda: "paused" in rids(), 8)
        # (being stopped it is "PRINTING"; only /api/job says "Cancelling")
        link.cancelling = True
        link.print("PRINTING", 30., 900, 300)
        await parts.pause(.4)
        link.over("STOPPED")
        link.cancelling = False
        await wait_for(lambda: "cancelled" in rids(), 8)
        check("cancelled while paused: not told as resumed first",
              rids() == ["started", "paused", "cancelled"], SENT)
        link.over("IDLE")
        await parts.pause(.8)
        del SENT[:]
        link.number += 1
        link.print("ATTENTION")
        await parts.pause(.2)
        link.cancelling = True
        link.print()
        await parts.pause(.3)
        link.cancelling = False
        link.over("IDLE")
        check("one refused at the question before it: nothing",
              await told(), SENT)
        check("only GETs, only what is listed", {m for m, _p, _o in
              link.asked} == {"GET"} and {p for _m, p, ok in link.asked
                                          if ok} <= {
            pp.STATUS, pp.JOB, pp.OLD, pp.VERSION, pp.INFO,
            "/thumb/l/usb/BOX~1.BGC"}, {p for _m, p, _o in link.asked})
        check("the picture is asked for once a print", sum(
            p.startswith("/thumb/") for _m, p, _o in link.asked) == 3)
    await with_printer(run)


async def test_ends_unseen():
    """An end that nobody saw is never told as complete."""
    print("Ends")

    async def dismissed(link, w):
        link.print(progress=50., left=600, printed=600)
        await told("started")
        del SENT[:]
        link.over("IDLE")
        await parts.pause(.1)
        link.print(progress=50., left=600, printed=600)
        check("IDLE for a moment isn't an end", await told(), SENT)
        link.over("IDLE")
        await wait_for(lambda: SENT, 8)
        check("over, and neither FINISHED nor STOPPED was seen: said so",
              rids()[:1] == ["error"] and "isn't known" in said(0), SENT)
        del SENT[:]
        link.number += 1
        link.print(progress=100., left=0, printed=1200)
        await told("started")
        link.over("IDLE")
        await wait_for(lambda: len(SENT) > 1, 8)
        check("...at 100 % it is complete", rids()[1:2] == ["complete"],
              SENT)
    await with_printer(dismissed)

    async def never_began(link, w):
        link.print()
        await told("started")
        link.print("ATTENTION")
        await told("started", "warning")
        del SENT[:]
        link.over("IDLE")
        await wait_for(lambda: SENT, 8)
        await parts.pause(.5)
        check("given up at a question before it began (no time printed, "
              "0 %), then IDLE: cancelled", rids() == ["cancelled"], SENT)
    await with_printer(never_began)

    async def begun_unseen(link, w):
        link.print()
        await told("started")
        del SENT[:]
        await link.off()
        await wait_for(lambda: not w.mr.connected.is_set(), 10)
        link.over("IDLE")           # (printed for hours, and dismissed)
        await link.start()
        await wait_for(lambda: "error" in rids() or "cancelled" in rids(), 8)
        check("lost just after it began, over once it is back: its end "
              "isn't known, not cancelled", "cancelled" not in rids()
              and any("isn't known" in t for _r, t in SENT), SENT)
        link.number += 1
        link.print()
        await wait_for(lambda: "started" in rids(), 8)

        async def over():
            link.over("IDLE")
        await w.restart(over)
        await wait_for(lambda: SENT, 8)
        check("...the same over a restart of Pushraker",
              rids()[:1] == ["error"] and "isn't known" in said(0), SENT)
    await with_printer(begun_unseen)

    async def error(link, w):
        link.print(progress=50., left=600, printed=600)
        await told("started")
        del SENT[:]
        link.over("ERROR")
        await wait_for(lambda: SENT, 8)
        await parts.pause(1.)
        check("ERROR ends the print, once", rids().count("error") == 1
              and "Its screen says which" in said(0), SENT)
    await with_printer(error)


async def test_attention():
    """ATTENTION is no error, no pause, and no reason is made up."""
    print("Attention")

    async def run(link, w):
        link.print(progress=10., left=900, printed=100, change_in=400)
        await told("started")
        del SENT[:]
        link.state = "ATTENTION"
        ok = await told("warning")
        check("during a print: a warning, at once", ok and
              "needs attention. Its screen says why" in said(), SENT)
        check("...the print isn't said to be paused",
              w.mr._status()["print_stats"]["state"] == "printing")
        link.state = "PRINTING"
        await parts.pause(.3)
        link.state = "ATTENTION"
        check("...the next question of the same dialogue isn't news",
              await told("warning"), SENT)
        check("...but one that stays is told: a runout just after a "
              "filament change looks the same",
              await told("warning", "warning"), SENT)
        link.state = "PRINTING"
        await parts.pause(1.7)
        del SENT[:]
        link.print(progress=30., left=600, printed=300, change_in=280)
        check("a planned change ahead: told 5 minutes before",
              await told("upcoming_pause") and "in about 5 minutes" in
              said(), SENT)
        link.print(progress=40., left=500, printed=500, change_in=40)
        await parts.pause(.3)
        link.state = "ATTENTION"
        check("...once, then at the change that it was planned",
              await told("upcoming_pause", "warning") and
              "was planned for about now" in said(), SENT)
        link.print(progress=41., left=480, printed=510, change_in=200)
        check("...and the next one", await told(
            "upcoming_pause", "warning", "upcoming_pause"), SENT)
        link.over("FINISHED")
        await parts.pause(.3)
        link.over("IDLE")
        await parts.pause(1.5)
        del SENT[:]
        link.over("ATTENTION")
        await parts.pause(.25)
        check("no print: not while somebody is likely there", rids() == [],
              SENT)
        check("...told when it stays", await told("warning"), SENT)
        await w.restart()
        check("...not again after a restart of Pushraker", await told(),
              SENT)
    await with_printer(run)


async def test_power():
    """The power gone during a print, and a network that only went away."""
    print("Power cuts")

    async def paused(link, w):
        link.print(progress=50., left=600, printed=600)
        await told("started")
        del SENT[:]
        await link.off()
        await wait_for(lambda: not w.mr.connected.is_set(), 10)
        check("offline", not w.mr.connected.is_set())
        job, link.job, link.state = link.job, None, "BUSY"
        await link.restart(1.)
        await wait_for(w.mr.connected.is_set, 10)
        link.job, link.state = job, "PAUSED"
        await wait_for(lambda: "paused" in rids(), 8)
        text = next((t for r, t in SENT if r == "paused"), "")
        check("back, waiting: paused, and that it was restarted",
              "was restarted during the print" in text, SENT)
        check("...the same print", "started" not in rids(), SENT)
        link.print(progress=51., left=590, printed=610)
        await wait_for(lambda: "resumed" in rids(), 8)
        link.over("FINISHED")
        await wait_for(lambda: "complete" in rids(), 8)
        check("...goes on to its end", [r for r in rids() if r in (
            "paused", "resumed", "complete", "error", "warning")] == [
                "paused", "resumed", "complete"], SENT)
    await with_printer(paused)

    async def goes_on(link, w):
        link.print(progress=50., left=600, printed=600)
        await told("started")
        del SENT[:]
        await link.restart(2.)
        await wait_for(lambda: "warning" in rids(), 10)
        check("printing on by itself: said, as a warning",
              "is printing on" in said() and "error" not in rids(), SENT)
        del SENT[:]
        link.over("IDLE")
        await link.restart(2.)
        await wait_for(lambda: "error" in rids(), 12)
        check("the print lost with the power: an error that says it",
              "didn't go on" in said(), SENT)
    await with_printer(goes_on)

    async def network(link, w):
        link.print(progress=50., left=600, printed=600)
        await told("started")
        del SENT[:]
        await link.off()
        await wait_for(lambda: not w.mr.connected.is_set(), 10)
        link.print("PAUSED", 60., 500, 700)
        await link.start()
        await wait_for(lambda: "paused" in rids(), 10)
        text = next((t for r, t in SENT if r == "paused"), "")
        check("only the network was gone: paused, no power cut",
              text and "restarted" not in text, SENT)
        await link.off()
        await wait_for(lambda: not w.mr.connected.is_set(), 10)
        link.number += 1
        link.print(progress=5., left=500, printed=60, name="Other.bgcode")
        await link.start()
        await wait_for(lambda: "started" in rids(), 10)
        check("another print meanwhile: it is told",
              any("Other" in t for r, t in SENT if r == "started"), SENT)
    await with_printer(network)


async def test_restarts():
    """Pushraker restarted during a print."""
    print("Restarts of Pushraker")

    async def run(link, w):
        link.print(progress=50., left=600, printed=600)
        await told("started")
        await w.restart()
        check("nothing told twice", await told(), SENT)
        link.over("FINISHED")
        await wait_for(lambda: SENT, 8)
        check("...and the end, once", rids()[:1] == ["complete"], SENT)
        link.number += 1
        link.print(progress=50., left=600, printed=600)
        await wait_for(lambda: "started" in rids(), 8)

        async def over():
            link.over("STOPPED")
        await w.restart(over)
        await wait_for(lambda: "cancelled" in rids(), 8)
        check("cancelled meanwhile: told", rids()[:1] == ["cancelled"],
              SENT)
        link.number += 1
        link.print(progress=50., left=600, printed=600)
        await wait_for(lambda: "started" in rids(), 8)

        async def power():
            link.over("IDLE")
            await link.restart(0)
        await w.restart(power)
        await wait_for(lambda: "error" in rids(), 12)
        check("the printer restarted meanwhile: known by its login",
              "was restarted" in said(), SENT)
    await with_printer(run)


async def test_login():
    """The password: refused when wrong, never where it can be read or on
    its way to somebody else."""
    print("The password")
    link = pp.PrusaLink(ts.web, ts.TestServer)
    await link.start()
    seen = io.StringIO()
    h = logging.StreamHandler(seen)
    logging.disable(logging.NOTSET)
    root = logging.getLogger()
    level = root.level
    root.addHandler(h)
    root.setLevel(logging.DEBUG)
    try:
        with tempfile.TemporaryDirectory() as data:
            at = f"127.0.0.1:{link.port}"
            w = World(data, {"address": at, "prusa_password": "wrong"})
            _st, j = await w.start()
            check("a wrong one isn't added", not w.host.printers and
                  "password" in j.get("error", ""), j)
            r = await w.client.post("/api/printers", json={
                "kind": "prusa", "name": "Steve", "address": at})
            check("none: said", r.status == 400)
            r = await (await w.client.post("/api/probe", json={
                "address": at})).json()
            check("Test finds it without one", r.get("kind") == "prusa"
                  and r["found"] and "key_ok" not in r, r)
            r = await (await w.client.post("/api/probe", json={
                "address": at, "kind": "prusa",
                "prusa_password": pp.PASSWORD})).json()
            check("...with it: right, and the model", r.get("key_ok") and
                  r["model"] == "Prusa CORE One" and
                  r["harness"] == "prusa_coreone", r)
            _st, j = await ts.add_printer(
                w.client, kind="prusa", name="Steve", address=at,
                prusa_password=pp.PASSWORD)
            check("the right one is added", j.get("error") == "", j)
            w.c = next(iter(w.host.printers.values())).component
            await wait_for(lambda: w.c._ready_once, 15)
            # A nonce that is too old, in the middle of it
            link.oldest = link.clock + 1
            n = len(link.asked)
            await parts.pause(.5)
            check("an old nonce is replaced by a new one",
                  w.mr.connected.is_set() and [
                      ok for _m, _p, ok in link.asked[n:]].count(False) == 1
                  and w.mr.restarts == 0, link.asked[n:][:6])
            pid = next(iter(w.host.printers))
            page = await (await w.client.get(f"/p/{pid}/")).text()
            ps = await (await w.client.get("/api/printers")).text()
            b = await w.client.post(f"/p/{pid}/server/pushraker/backup",
                                    json={"how": "download"})
            backup = await b.text()
            check("not on the pages", pp.PASSWORD not in page + ps)
            check("not in a backup, which is one",
                  b.status == 200 and pp.PASSWORD not in backup, b.status)
            # Somebody else at this address
            other = pp.PrusaLink(ts.web, ts.TestServer)
            await other.start()
            link.redirect = f"http://127.0.0.1:{other.port}"
            await wait_for(lambda: not w.mr.connected.is_set(), 10)
            check("a redirect isn't followed", other.asked == [])
            await other.off()
            link.redirect, link.realm = "", "Router"
            link.oldest = link.clock + 1000
            await parts.pause(1.)
            n = w.mr._nonce
            check("another login gets no answer, and is named", w.mr._nonce
                  == n and "isn't PrusaLink" in w.mr.last_error,
                  w.mr.last_error)
            link.realm, link.oldest = "Printer API", 0
            link.serial = "CZPX0000X000XC00001"
            await parts.pause(2.)
            check("another printer at this address isn't taken for it",
                  not w.mr.connected.is_set() and "Another printer" in
                  w.mr.last_error, w.mr.last_error)
            link.serial = pp.SERIAL
            await wait_for(w.mr.connected.is_set, 10)
            check("...and it is there again", w.mr.connected.is_set())
            link.password = "changed-on-its-screen"
            link.oldest = link.clock + 1
            await wait_for(lambda: "password" in w.mr.last_error, 10)
            n = len(link.asked)
            await parts.pause(1.5)
            check("a password changed at the printer: said, and not tried "
                  "all the time", "password" in w.mr.last_error and
                  len(link.asked) - n <= 4, len(link.asked) - n)
            check("not in the log", pp.PASSWORD not in seen.getvalue()
                  and pp.SERIAL not in seen.getvalue())
            path = os.path.join(data, "standalone.json")
            check("its file is this user's alone",
                  os.name == "nt" or os.stat(path).st_mode & 0o077 == 0)
            await w.stop()
    finally:
        root.removeHandler(h)
        root.setLevel(level)
        logging.disable(logging.CRITICAL)
        await link.off()


async def test_hostile():
    """Broken and hostile answers: never a wrong notification, and the
    print is still followed afterwards."""
    print("Broken answers")
    inf = float("inf")

    async def run(link, w):
        link.print(progress=50., left=600, printed=600)
        await told("started")
        del SENT[:]
        for body in (None, [], {}, {"printer": []}, {"printer": {
                "state": 5}}, {"printer": {"state": "x" * 5000}},
                {"printer": {"state": "PRINTING"}, "job": {
                    "id": 7, "progress": inf, "time_remaining": -5,
                    "time_printing": "soon", "filament_change_in": [1]}},
                b"[" * 60000, b"\xff\xfe\x00", b"x" * 3000000,
                b'{"printer": {"state": "PRINTING", "temp_bed": 1' +
                b"0" * 4000 + b"}}"):
            link.raw[pp.STATUS] = (200, body)
            await parts.pause(.12)
        for status in (204, 404, 500, 503):
            link.raw[pp.STATUS] = (status, None)
            await parts.pause(.12)
        link.raw.clear()
        await parts.pause(.8)
        check("nothing is told, and it goes on", await told() and
              w.mr.connected.is_set(), SENT)
        st = w.mr._status()
        check("...nothing of it is kept", st["virtual_sdcard"]["progress"]
              == .5 and st["print_stats"]["print_duration"] == 600., st)
        link.over("FINISHED")
        await wait_for(lambda: "complete" in rids(), 8)
        link.number += 1
        link.name = "../../etc/pass\nwd\x07<b>" + "é" * 400
        link.print()
        await wait_for(lambda: "started" in rids(), 8)
        name = w.mr.jobs[-1].filename
        check("a hostile name is a name", "/" not in name and "\n" not in
              name and len(name.encode()) <= 255, name)
        link.over("STOPPED")
        await parts.pause(.3)
        link.number += 1
        link.raw[pp.JOB] = (500, None)
        del SENT[:]
        link.print()
        await wait_for(lambda: SENT, 8)
        check("a print that nobody names is told", "started" in rids()
              and "Unnamed file" in said(), SENT)
    await with_printer(run)
    p = part("protocol")
    for uri in ("/thumb/l/../../api/v1/x", "http://10.0.0.1/x", "/usb/a",
                "/thumb/l/a\r\nX: y", 5, None):
        check(f"no picture from {uri!r}", p.file_of(
            {"file": {"refs": {"thumbnail": uri}}})[1] == "")
    check("a name for the picture is quoted", p.file_of({"file": {"refs": {
        "thumbnail": "/thumb/l/usb/A B?.BGC"}}})[1] ==
        "/thumb/l/usb/A%20B%3F.BGC")


async def test_models():
    """Every model has its harness; firmware before 6.5 says none."""
    print("Models")
    from pushraker import extensions
    from pushraker.standalone import scan
    p = part("protocol")
    check("the scan's list of models is the connector's",
          scan.PRUSA_MODELS == p.MODELS)
    for key, name in p.MODELS.values():
        hid = extensions.REGISTRY.matching_harness(
            ["prusa", "prusa_model " + key], on_printer=False)
        cls = extensions.REGISTRY.harness_class(hid) if hid else None
        man = extensions.REGISTRY.manifest(hid) or {}
        check(f"{name}: {hid}", cls is not None and cls(
            ["prusa", "prusa_model " + key]).model() == name and
            name in man.get("experimental", []), hid)

    async def old(link, w):
        check("not said: the connector alone", w.c.printer.key == "generic"
              or "prusa" in type(w.c.printer).__module__, w.c.printer.key)
        link.print(progress=1.)
        check("...and it works", await told("started"), SENT)
    await with_printer(old, model="")

    link = pp.PrusaLink(ts.web, ts.TestServer, model="")
    await link.start()
    with tempfile.TemporaryDirectory() as data:
        w = World(data, {"address": f"127.0.0.1:{link.port}",
                         "harness": "prusa_mk4",
                         "prusa_password": pp.PASSWORD})
        await w.start()
        check("chosen by hand: that one", w.c.printer.key == "prusa_mk4",
              w.c.printer.key)
        gone = set(w.c.env.rows_unavailable) | set(w.c.env.rows_missing)
        check("what it can't send isn't offered", {
            "first_layer", "layer_started", "calibration", "shutdown",
            "power_loss"} <= gone and not gone & {
                "warning", "upcoming_pause", "error"}, gone)
        await w.stop()
    await link.off()


async def test_scan():
    """Found by one question without a login; nothing else is."""
    print("Finding")
    from pushraker import webclient
    from pushraker.standalone import scan
    link = pp.PrusaLink(ts.web, ts.TestServer)
    await link.start()
    async with webclient.ClientSession() as s:
        at = f"127.0.0.1:{link.port}"
        r = await scan.probe(s, at)
        check("found", r.get("kind") == "prusa" and r["url"] ==
              "prusa://" + at, r)
        check("...only GETs", {m for m, _p, _o in link.asked} == {"GET"})
        r = await scan.probe_prusa(s, at, password="wrong")
        check("a wrong password", r.get("key_ok") is False, r)
        link.realm = "Somebody"
        n = len(link.asked)
        r = await scan.probe_prusa(s, at, password=pp.PASSWORD)
        check("another device's login gets no answer", not r["found"] and
              len(link.asked) == n + 1, r)
    await link.off()


async def test_diagnostics():
    print("Diagnostics")
    diag = part("diagnostics")
    was, diag.RECORD = diag.RECORD, 1.

    async def run(link, w):
        link.name = "for steve@example.com 192.168.7.77.bgcode"
        link.print(progress=5.)
        await told("started")

        async def thread(fn, *a):
            return await asyncio.get_event_loop().run_in_executor(
                None, fn, *a)
        _name, data = await diag.collect(
            w.mr, {"harness": "prusa_coreone"}, "0", "Steve", thread)
        z = zipfile.ZipFile(io.BytesIO(data))
        files = {n: z.read(n).decode() for n in z.namelist()}
        text = "\n".join(files.values())
        for what, word in (("the password", pp.PASSWORD),
                           ("the serial number", pp.SERIAL),
                           ("its name on the network", pp.HOSTNAME),
                           ("an e-mail address", "steve@example.com"),
                           ("an address", "192.168.7.77")):
            check(f"{what} isn't in it", word.lower() not in text.lower())
        st = json.loads(files["state.json"])
        check("the model, the firmware, the print are", st["model"] ==
              "core_one" and st["firmware"] == "6.5.3" and st["jobs"], st)
        check("so are the changes and the recording",
              '"PRINTING"' in files["recent.jsonl"] and
              pp.STATUS in files["recording.jsonl"])
    try:
        await with_printer(run)
    finally:
        diag.RECORD = was


async def replayed(path, printer=1, show=False):
    """[(when, "step 5" | a state | "-> notification", text)]"""
    replay = pp.Replay(path, printer)
    out, seen = [], [0]

    def on(when, what):
        while seen[0] < len(SENT):
            out.append((when, "-> " + SENT[seen[0]][0], SENT[seen[0]][1]))
            seen[0] += 1
        out.append((when, what, ""))

    async def run(link, w):
        await replay.play(link, on)
        await parts.pause(1.5)
        on(replay.lines[-1][0], "end")
        link.raw.clear()
    await with_printer(run, prepare=replay.begin)
    if show:
        for when, what, text in out:
            print(f"{when:8.0f} s  {what}"
                  + "".join("\n" + " " * 15 + x for x in text.split("\n")
                            if x))
    return out


async def test_replay_quick_cancel():
    """A print cancelled seconds after it began: as it begins the replay
    answers what the kit got then, not what it got ten seconds later."""
    print("Replay: a print cancelled at once")
    head = {"http": 200, "ms": 50, "content": "application/json"}
    lines = [
        [0., "printer-1", "answer", dict(head, path=pp.STATUS, body={
            "printer": {"state": "IDLE"}})],
        [2., "printer-1", "answer", dict(head, path=pp.OLD, body={
            "state": "Operational"})],
        [100., "printer-1", "change", {"path": pp.STATUS, "body": {
            "job": {"id": "<id-1>", "progress": 0, "time_printing": 0},
            "printer": {"state": "PRINTING"}}}],
        [102., "printer-1", "change", {"path": pp.OLD, "body": {
            "state": "Printing"}}],
        [112., "printer-1", "change", {"path": pp.OLD, "body": {
            "state": "Cancelling"}}],
        [114., "printer-1", "change", {"path": pp.STATUS, "body": {
            "job": pp.GONE, "printer": {"state": "STOPPED"}}}]]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "recording.jsonl")
        with open(path, "w", encoding="ascii") as f:
            f.write("".join(json.dumps(x) + "\n" for x in lines))
        replay = pp.Replay(path)
        packed = os.path.join(d, "kit.zip")
        with zipfile.ZipFile(packed, "w") as z:
            z.write(path, "prusa-kit/recording.jsonl")
            z.writestr("prusa-kit/notes.txt", "made up")
        check("the kit's .zip is replayed as its recording.jsonl is",
              pp.Replay(packed).lines == replay.lines)

    class Link:
        raw = {}
    replay.begin(Link)
    replay.now = {}
    for i, (when, _source, kind, data) in enumerate(replay.lines[:3]):
        if data["path"] == pp.STATUS:
            await replay.ahead(Link, i, when, set())
        replay.take(Link, kind, data)
    check("as it begins it is Printing, not yet Cancelling",
          Link.raw[pp.OLD][1] == {"state": "Printing"}, Link.raw[pp.OLD])


async def test_recording():
    """The kit's recording, step by step."""
    print("A recording of the kit (made up)")
    out = await replayed(FIXTURE)
    steps, step = {}, "0"
    for _t, what, text in out:
        if what.isdigit() and int(what) > 1:
            step = what
        elif what.startswith("-> "):
            steps.setdefault(step, []).append((what[3:], text))
    got = {s: [r for r, _t in x if r != "progress"]
           for s, x in steps.items()}
    # (what is told is written down at the next line of the recording)
    for s, want in (("2", None), ("3", None), ("5", ["warning", "started"]),
                    ("6", ["paused", "resumed"]),
                    ("7", ["paused", "resumed", "warning"]),
                    ("8", ["reconnected", "paused", "resumed"]),
                    ("9", ["warning"]), ("10", ["complete"]),
                    ("11", ["started", "cancelled"])):
        have = [r for r in got.get(s, []) if r not in (
            "reconnected", "klipper_restart", "printer_on", "status_report")]
        check(f"step {s}", have == [r for r in want or [] if r !=
                                    "reconnected"], got.get(s))
    check("step 8: the pause says that it was restarted", any(
        r == "paused" and "restarted" in t for r, t in steps.get("8", [])),
        steps.get("8"))


async def main():
    only = sys.argv[1:]
    tr.REPEAT = 600.        # (Repeat until dealt with isn't what is tested)
    tr.MORE[:] = ["warning", "upcoming_pause", "bed_cooled"]
    stand, fast = tr.stand_in(), faster()
    try:
        if only and only[0].endswith((".jsonl", ".zip")):
            await replayed(only[0], int(only[1]) if only[1:] else 1, True)
            return
        for name, t in list(globals().items()):
            if name.startswith("test_") and parts.wanted(name):
                try:
                    await asyncio.wait_for(t(), 240)
                except BaseException as e:
                    if os.environ.get("TRACE"):
                        import traceback
                        traceback.print_exc()
                    check(name, False, repr(e))
    finally:
        fast()
        stand()


if __name__ == "__main__":
    if ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    t0 = time.monotonic()
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed "
          f"({time.monotonic() - t0:.0f} s)")
    sys.exit(1 if ts._failures else 0)
