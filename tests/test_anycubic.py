#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Anycubic connector (harnesses/anycubic/) and its harnesses, against
a stand-in Kobra (anycubic_printer.py) that speaks the protocol as its
public descriptions have it: whole prints through the real host and
component, each notification counted where it arrives, at an ntfy server on
this computer. No real printer has been tried.

  python3 tests/test_anycubic.py [test_name ...]
      (needs aiohttp, paho-mqtt, the openssl program)
"""

import asyncio
import base64
import importlib
import io
import json
import logging
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from email.header import decode_header, make_header

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "src"), HERE]
import anycubic_printer as fake  # noqa: E402
import parts  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


async def until(cond, wait=8.):
    end = time.monotonic() + wait
    while not cond() and time.monotonic() < end:
        await asyncio.sleep(.03)
    return bool(cond())


def png(color):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(
            ">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
        ">IIBBBBB", 64, 48, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(
            (b"\0" + bytes(color) * 64) * 48)) + chunk(b"IEND", b"")


def load():
    from pushraker import extensions as ex
    ex.REGISTRY.install_dir = None
    mod = ex.REGISTRY.module("anycubic")
    assert mod, ex.REGISTRY._failed
    return [importlib.import_module(f"{mod.__name__}.{n}") for n in (
        "protocol", "client", "aes", "diagnostics", "camera")]


ap, cm, aes, diag, camera = load()
from pushraker import printers  # noqa: E402
from pushraker.standalone import host as hostmod, scan  # noqa: E402

# Everything it may ever ask a printer
ALLOWED = {("GET", "/info"), ("POST", "/ctrl"), ("info", "query"),
           ("multiColorBox", "getInfo"), ("peripherie", "query"),
           ("file", "fileDetails"), ("light", "query"),
           ("light", "control"), ("GET", "/live/tok3n")}
ROWS = ("started", "layer_started", "paused", "resumed", "complete",
        "cancelled", "error", "mmu_humid", "lost", "reconnected")


class World:
    """A stand-in printer, Pushraker standalone on a folder of its own,
    and an ntfy server that writes down what arrives."""

    def __init__(self, tmp, address="127.0.0.1", **kobra):
        self.tmp, self.address = tmp, address
        fake.HOST = address
        self.k = fake.Kobra(tmp, **kobra)
        self.data = os.path.join(tmp, "data")
        self.got = []
        self.host = self.http = self.ntfy = None

    async def __aenter__(self):
        from aiohttp import web
        from pushraker import component as comp
        self.was = {(m, k): getattr(m, k) for m, k in (
            (ap, "HTTP_PORT"), (scan, "ANYCUBIC_PORT"), (cm, "INFO_EVERY"),
            (cm, "INFO_PRINTING"), (cm, "UNITS_EVERY"), (cm, "GONE"),
            (cm, "LEAVE"), (cm, "SILENT"), (cm, "LEAVE_MAX"),
            (cm, "TAKEN_MAX"), (cm, "STEADY"), (cm, "NEVER_MAX"),
            (scan, "MOONRAKER_PORTS"), (scan, "OCTOPRINT_PORTS"),
            (comp, "PAUSE_SNAPSHOT_DELAY"))}
        # (not another printer's stand-in on this computer: nothing is at 9)
        scan.MOONRAKER_PORTS = scan.OCTOPRINT_PORTS = (9,)
        cm.INFO_EVERY = cm.INFO_PRINTING = .4
        cm.UNITS_EVERY, cm.GONE, cm.LEAVE, cm.SILENT = 1., 1.2, .8, 6.
        cm.LEAVE_MAX = cm.TAKEN_MAX = cm.NEVER_MAX = 3.
        cm.STEADY = 20.
        comp.PAUSE_SNAPSHOT_DELAY = .2
        await self.k.on()
        ap.HTTP_PORT = scan.ANYCUBIC_PORT = self.k.port

        async def arrived(r):
            body = await r.read()
            if r.headers.get("X-Message") or body[:4] == b"\x89PNG":
                body = make_header(decode_header(
                    r.headers.get("X-Message", ""))).__str__().encode()
            title = r.headers.get("X-Title") or r.headers.get("Title") or \
                r.query.get("title", "")
            try:
                d = json.loads(body)
                title, body = d.get("title", ""), d.get("message", "")
            except ValueError:
                body = body[:3000].decode("utf-8", "replace")
            self.got.append((str(make_header(decode_header(title))), body))
            return web.json_response({"id": "x"})
        app = web.Application(client_max_size=30 * 2 ** 20)
        app.router.add_route("*", "/{p:.*}", arrived)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.ntfy = "http://127.0.0.1:%d" % \
            site._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *a):
        await self.stop()
        await self.k.off()
        await self.runner.cleanup()
        for (m, k), v in self.was.items():
            setattr(m, k, v)

    async def start(self, add=True):
        from aiohttp.test_utils import TestClient, TestServer
        self.host = hostmod.Host(self.data)
        self.http = TestClient(TestServer(self.host.app()))
        await self.http.start_server()
        if not add and not self.host.conf["printers"]:
            return {}
        if self.host.conf["printers"]:
            await until(lambda: self.host.printers)
            await until(lambda: self.c.connected.is_set() and
                        self.comp._ready_once, 10)
            await parts.pause(.5)
            return {}
        r = await self.http.post("/api/printers", json={
            "kind": "anycubic", "name": "Kobra", "address": self.address})
        j = await self.job(await r.json())
        if self.host.printers:
            await until(lambda: self.comp._ready_once, 10)
            url = f"/p/{self.pid}/server/pushraker/config"
            rows = (await self.ask("GET", url))["rows"]
            for rid, v in rows.items():
                v.update(enabled=rid in ROWS,
                         to=["n1"] if rid in ROWS else [])
            await self.ask("POST", url, {
                "enabled": True, "timezone": "UTC", "rows": rows,
                "destinations": [{"id": "n1", "type": "ntfy",
                                  "name": "Phone", "server": self.ntfy}],
                "dest_channels": {"n1": "kobra"}})
            self.comp.settle_time = .3
        return j

    async def job(self, d):
        j = {}
        for _ in range(300):
            j = await (await self.http.get("/api/jobs/" + d["job"])).json()
            if j.get("done"):
                break
            await parts.pause(.1)
        return j

    async def ask(self, method, url, body=None):
        r = await self.http.request(method, url, json=body)
        d = await r.json()
        assert r.status == 200, d
        return d.get("result") or d

    @property
    def pid(self):
        return next(iter(self.host.printers))

    @property
    def c(self):
        return self.host.printers[self.pid].client

    @property
    def comp(self):
        return self.host.printers[self.pid].component

    async def stop(self):
        if self.http is not None:
            await self.http.close()
            self.host = self.http = None

    async def told(self, *want, wait=10., after=1.):
        """Exactly these arrived (by the start of their titles), and
        nothing after them. They are taken."""
        await until(lambda: len(self.got) >= len(want), wait if want else 0)
        await parts.pause(after)
        got, self.got = self.got, []
        ok = len(got) == len(want) and all(
            w.lower() in t.lower() for w, (t, _b) in zip(want, got))
        self.last = got
        return ok

    async def print_on(self, name="cube.gcode.3mf", **k):
        """A print, begun and well on its way."""
        self.k.step("preheating", filename=name, **k)
        await parts.pause(.2)
        self.k.step("printing", progress=1, curr_layer=1)
        await parts.pause(.4)
        self.k.step("printing", progress=20, curr_layer=20, print_time=1,
                    remain_time=48, supplies_usage=900)


async def test_login(tmp):
    print("the login")
    key, iv = bytes(range(16)), bytes(range(16, 32))
    ok = True
    for n in (1, 15, 16, 17, 400):
        data = subprocess.run(
            ["openssl", "enc", "-aes-128-cbc", "-K", key.hex(), "-iv",
             iv.hex()], input=b"x" * n, capture_output=True).stdout
        ok = ok and aes.decrypt_cbc(data, key, iv) == b"x" * n
    check("AES as openssl writes it", ok)
    try:
        aes.decrypt_cbc(data, iv, iv)
        ok = False
    except ValueError:
        pass
    check("another key: refused", ok)
    async with World(tmp) as w:
        loop = asyncio.get_event_loop()
        d = await loop.run_in_executor(None, ap.info, "127.0.0.1")
        got = await loop.run_in_executor(None, ap.login, "127.0.0.1", d)
        check("signed, unsealed; the address the printer names isn't "
              "followed", got["username"] == fake.USER
              and got["password"] == fake.PASSWORD
              and got["device"] == fake.DEVICE and got["port"] == w.k.mqtt)
        await loop.run_in_executor(None, ap.login, "127.0.0.1", d)
        check("the same client to the printer each time",
              len(set(w.k.logins)) == 1, w.k.logins)
        bad = []
        for change in ({"token": 5}, {"token": "short"},
                       {"ctrlInfoUrl": None}, {"ctrlInfoUrl": "http://[x"},
                       {"ctrlType": "cloud"}, {"token": "\u05d0" * 40}):
            try:
                ap.login("127.0.0.1", dict(d, **change), 1.)
                bad.append(change)
            except ap.Refused:
                pass
        check("nonsense from the printer: a reason, no crash", not bad, bad)


async def test_find(tmp):
    print("finding and adding one")
    async with World(tmp, model_id="20030", name="Anycubic Kobra X") as w:
        await w.start(add=False)
        look = {"address": "127.0.0.1"}
        w.k.lan = False
        r = await w.ask("POST", "/api/probe", look)
        check("LAN mode off: the printer is found, and that is said",
              r["found"] and r["kind"] == "anycubic" and not r["lan"]
              and "LAN mode is off" in r["error"]
              and r["model"] == "Anycubic Kobra X", r)
        j = await w.job(await (await w.http.post("/api/printers", json={
            "kind": "anycubic", "name": "K", "address": "127.0.0.1"})
            ).json())
        check("...and it isn't added", j.get("error") and
              not w.host.printers, j)
        check("only what it is was asked, nothing to turn it on",
              set(w.k.asked) == {("GET", "/info")}, set(w.k.asked))
        w.k.lan = True
        r = await w.ask("POST", "/api/probe", look)
        check("LAN mode on: its model, harness and serial number, nothing "
              "secret", r["lan"] and r["harness"] == "anycubic_kobra4"
              and r["serial"] == fake.SERIAL and "error" not in r
              and fake.TOKEN not in json.dumps(r), r)
        w.k.name = "<b>Anycubic</b>"
        w.k.model_id = "29999"
        r = await w.ask("POST", "/api/probe", look)
        check("a model that isn't known: found, without a harness",
              r["found"] and not r["harness"] and "<" not in r["model"], r)
        w.k.name, w.k.model_id = "Anycubic Kobra X", "20030"
        w.k.pieces = 3
        r = await w.ask("POST", "/api/probe", look)
        check("an answer that comes in pieces: found", r["found"], r)
        j = await w.start(add=False) or await w.job(await (
            await w.http.post("/api/printers", json={
                "kind": "anycubic", "name": "Kobra",
                "address": "127.0.0.1"})).json())
        check("added by its address alone, and connected",
              "Connected" in j.get("lines", []), j)
        p = w.host.printers[w.pid]
        check("kept with its serial number", p.conf["connector"] ==
              "anycubic" and p.conf["url"] == "anycubic://127.0.0.1"
              and p.conf["username"] == fake.SERIAL, p.conf)
        kept = ""
        for at, _d, names in os.walk(w.data):
            for n in names:
                with open(os.path.join(at, n), "rb") as f:
                    kept += f.read().decode("latin-1")
        check("no login on disk", not any(x in kept for x in (
            fake.PASSWORD, fake.TOKEN, "UPLOADSECRET", "BEGIN PRIVATE")))


async def test_prints(tmp):
    print("whole prints")
    async with World(tmp) as w:
        pic = base64.b64encode(png((200, 30, 30))).decode()
        w.k.files["cube.gcode.3mf"] = {"file_details": {
            "thumbnail": pic, "paint_infos": [{"filament_used": 12.5}]}}
        j = await w.start()
        check("added", "Connected" in j.get("lines", []), j)
        c = w.comp
        await until(lambda: c.printer.key == "anycubic_kobra_s1")
        check("the Kobra S1 harness", c.printer.key == "anycubic_kobra_s1"
              and c.printer.model() == "Anycubic Kobra S1", c.printer.key)
        u = c.printer.mmu_units(c._status)
        check("its ACE: four slots, colours, two of them empty",
              len(u) == 1 and u[0]["name"] == "ACE Pro" and [
                  (s["status"], s["material"], s["color"])
                  for s in u[0]["slots"]] == [
                      ("ready", "PLA", "ff0000"),
                      ("ready", "PETG", "0000ff"), ("empty", "", "000000"),
                      ("empty", "", "000000")], u)
        await parts.pause(1.)
        w.got.clear()

        k = w.k
        k.step("auto_leveling", quiet=True)
        ok = await w.told("started")
        await w.print_on()
        ok = ok and await w.told("first layer started")
        check("a print the slicer begins: Print started once, then its "
              "first layer", ok, w.last)
        meta = await c.server.lookup_component(
            "file_manager").get_file_metadata("cube.gcode.3mf") \
            if hasattr(c.server.lookup_component("file_manager"),
                       "get_file_metadata") else {}
        check("its picture was asked for once",
              k.asked.count(("file", "fileDetails")) == 1
              and w.c.file.get("thumbnail") == png((200, 30, 30))
              and w.c.file["meta"]["filament_weight_total"] == 12.5, meta)
        # The slicer looks at the print's settings and changes one, which
        # comes back as a "print" report too
        k.send("print", {"slice_param": {"remain_time": 70}},
               "getSliceParam", "done")
        k.send("print", {"taskid": "-1", "settings": {}}, "update",
               "updated")
        k.send("print", {"taskid": "-1"}, "start", "failed", 10101, "busy")
        check("answers to somebody else's requests: nothing", await w.told(),
              w.last)
        st = c._status
        check("layer, percentage, time left, filament",
              st["print_stats"]["info"]["current_layer"] == 20
              and st["virtual_sdcard"]["progress"] == .2
              and c.printer.left_seconds("anycubic", {}) == 48 * 60.
              and st["print_stats"]["filament_used"] == 900,
              st["print_stats"])
        k.step("printing", progress=99, curr_layer=100, remain_time=0)
        k.step("finished")
        check("Print complete, once", await w.told("complete"), w.last)
        k.info()
        k.info()
        check("...and nothing more from an idle printer", await w.told(),
              w.last)

        # Paused by a person, resumed, cancelled
        await w.print_on()
        await w.told("started", "first layer started")
        k.step("pausing", "pause", 10401, "用户发起")
        k.step("paused", "pause", 10401, "用户发起")
        check("Print paused once, by a person", await w.told("paused")
              and "Paused on the printer" in w.last[0][1], w.last)
        k.step("resuming", "resume")
        k.step("resumed", "resume")
        k.step("printing")
        check("Print resumed once", await w.told("resumed"), w.last)
        k.step("stopping", "stop", 10601, "用户发起")
        k.step("stoped", "stop", 10601, "用户发起")
        check("Print cancelled, once", await w.told("cancel"), w.last)

        # Out of filament
        await w.print_on()
        await w.told("started", "first layer started")
        k.step("pausing", "pause", 10402, "断料")
        k.step("paused", "pause", 10402, "断料")
        ok = await w.told("")
        check("out of filament: one notification, which says so",
              ok and "ilament ran out" in " ".join(w.last[0]), w.last)
        k.step("resumed", "resume")
        await w.told("resumed")

        # A fault pauses it, and then the printer gives up
        k.step("pausing", "pause", 11518, "Filament is stuck")
        k.step("paused", "pause", 11518, "Filament is stuck")
        ok = await w.told("")
        check("stuck filament: one notification, with the code",
              ok and "Filament is stuck" in w.last[0][1]
              and "11518" in " ".join(w.last[0]), w.last)
        k.step("stoped", "stop", 11518, "Filament is stuck")
        check("the printer ends the print for it: told as well, and not "
              "as cancelled", await w.told("")
              and "cancel" not in w.last[0][0].lower(), w.last)

        # Ended by the printer itself
        await w.print_on()
        await w.told("started", "first layer started")
        k.step("stoped", "start", 10111, "任务异常结束")
        check("ended by the printer: an error, in words",
              await w.told("") and "ended the print by itself" in
              w.last[0][1], w.last)
        # A code nobody knows, said in the printer's own words
        await w.print_on()
        await w.told("started", "first layer started")
        k.step("paused", "pause", 11999, "Strange thing\x07 happened")
        check("a code that isn't known: the printer's words and the code",
              await w.told("") and "Strange thing happened" in w.last[0][1]
              and "11999" in " ".join(w.last[0]), w.last)
        k.step("stoped", "stop", 10601)
        await w.told("cancel")

        check("nothing was ever asked but what is listed",
              set(k.asked) <= ALLOWED, set(k.asked) - ALLOWED)


async def test_missed(tmp):
    print("what happens while the connection, or Pushraker, is away")
    async with World(tmp) as w:
        await w.start()
        await parts.pause(1.)
        k = w.k

        async def begin(name="cube.gcode.3mf", **more):
            await w.print_on(name, **more)
            await w.told("started", "first layer started", wait=6.)
            await parts.pause(.6)
            w.got.clear()

        async def drop(what):
            """The network is gone; `what` happens; it's back."""
            await k.off()
            await parts.pause(.4)
            what()
            await parts.pause(.2)
            await k.on()
            await until(lambda: w.c.connected.is_set(), 15)

        async def restart(what):
            await w.stop()
            what()
            await w.start()

        for name, away in (("network", drop), ("Pushraker", restart)):
            await begin()
            await away(lambda: None)
            check(f"{name}: the print goes on: nothing", await w.told(),
                  w.last)
            await away(lambda: k.step("paused", "pause", 10401))
            check(f"{name}: paused meanwhile: Print paused once",
                  await w.told("paused"), w.last)
            await away(lambda: k.step("printing"))
            check(f"{name}: resumed meanwhile: Print resumed once",
                  await w.told("resumed"), w.last)
            await away(lambda: k.step("finished", progress=100,
                                      print_time=2))
            check(f"{name}: over meanwhile: Print complete once",
                  await w.told("complete"), w.last)
            await away(lambda: None)
            check(f"{name}: away again: not told twice", await w.told(),
                  w.last)
            await begin()
            await away(lambda: k.step("stoped", "stop", 10601))
            check(f"{name}: cancelled meanwhile: Print cancelled once",
                  await w.told("cancel"), w.last)
            await begin()

            def another():
                k.step("stoped", "stop", 10601)
                k.step("printing", filename="other.gcode", progress=5,
                       curr_layer=3)
            await away(another)
            await w.told("x", "x", after=2.)
            got = sorted(((t.lower(), b) for t, b in w.last),
                         key=lambda x: "started" in x[0])
            check(f"{name}: another print by now: that one is told of; and "
                  "of the first that how it ended isn't known", len(got) == 2
                  and "error" in got[0][0] and "cube" in got[0][1]
                  and "isn't known" in got[0][1] and "started" in got[1][0]
                  and "other" in got[1][1], got)
            k.step("stoped", "stop", 10601)
            await w.told("cancel")

            # The power goes: how it ended nobody says
            await begin()
            await k.power_cut()
            await parts.pause(.5)
            if away is restart:
                await w.stop()
                await k.on()
                await w.start()
            else:
                await k.on()
                await until(lambda: w.c.connected.is_set(), 15)
            await parts.pause(2.)
            check(f"{name}: a power cut: told once, as an end that isn't "
                  "known", await w.told("error", after=2.)
                  and "isn't known" in w.last[0][1], w.last)
            check("...and it isn't printing any more",
                  await until(lambda: w.comp._status["print_stats"][
                      "state"] not in ("printing", "paused")
                      and not w.comp._job_active),
                  w.comp._status["print_stats"])
            w.got.clear()


async def test_old_last_print(tmp):
    print("a Kobra X whose last_project is an earlier print")
    async with World(tmp, model_id="20030", name="Anycubic Kobra X") as w:
        k = w.k
        k.boxes[0:0] = [dict(k.box(-1, 40002), loaded_slot=1)]
        k.pushed_last = False
        k.last = {"filename": "cube.gcode.3mf", "state": "finished",
                  "print_time": 30, "progress": 100, "task_id": -1}
        await w.start()
        await parts.pause(1.)
        check("an earlier print there when Pushraker starts: nothing",
              await w.told(), w.last)
        names = [u["name"] for u in w.comp.printer.mmu_units(w.comp._status)]
        check("its own changer beside the ACE, the slot in use",
              names == ["Kobra X", "ACE Pro"] and [
                  s["active"] for s in w.comp.printer.mmu_units(
                      w.comp._status)[0]["slots"]]
              == [False, True, False, False], names)
        for how in ("network", "Pushraker"):
            await w.print_on()
            await w.told("started", "first layer started")
            await parts.pause(1.)
            if how == "Pushraker":
                await w.stop()
            else:
                await k.off()
            k.step("stoped", "stop", 10601)
            if how == "Pushraker":
                await w.start()
            else:
                await k.on()
                await until(lambda: w.c.connected.is_set(), 15)
            await parts.pause(2.)
            check(f"{how} away, the same file cancelled: the earlier "
                  "print's \"finished\" isn't taken for this one; how it "
                  "ended isn't known, and that is told, once",
                  await w.told("error", after=2.)
                  and "isn't known" in w.last[0][1], w.last)
            if how == "Pushraker":
                await w.stop()
                await w.start()
                check("...nor again after a restart", await w.told(), w.last)
        await w.print_on()
        await w.told("started", "first layer started")
        k.step("finished", progress=100)
        check("...and a print seen to its end: Print complete",
              await w.told("complete"), w.last)


async def test_unsaid_ends(tmp):
    print("a Kobra X that doesn't keep last_project up to date")
    async with World(tmp, model_id="20030", name="Anycubic Kobra X") as w:
        k = w.k
        k.pushed_last = False
        await w.start()
        check("Upcoming pause isn't offered: its file can't be read",
              "upcoming_pause" in w.comp.printer.rows_unavailable)

        async def begin(name="cube.gcode.3mf"):
            await w.print_on(name)
            await w.told("started", "first layer started")
        await begin()
        k.step("failed", "start", 10122, "Nozzle heating")
        check("a print that failed: Print error, once, with why",
              await w.told("error", after=2.5)
              and "Nozzle heating fault" in w.last[0][1], w.last)
        await begin()
        k.send("print", {"filename": "cube.gcode.3mf"}, "start", "failed",
               10115, "a request")
        await parts.pause(.3)
        k.step("printing", progress=40, curr_layer=40)
        await parts.pause(.3)
        k.project = None
        check("a request that failed as it went on isn't why it ended",
              await w.told("error", after=2.5)
              and "isn't known" in w.last[0][1], w.last)
        await begin()
        k.step("paused", "pause", 11518, "Filament is stuck")
        await w.told("error")
        k.project = None
        check("gone while it was paused by a fault: an end that isn't known, "
              "not the fault again", await w.told("error", after=2.5)
              and "isn't known" in w.last[0][1], w.last)
        await begin()
        k.step("finished", progress=100, code=777)
        check("finished with a code nobody has seen: told, not as complete",
              await w.told("error", after=2.)
              and "isn't known" in w.last[0][1], w.last)
        await begin()
        k.project = None
        k.step("printing", filename="next.gcode", progress=1, curr_layer=1)
        await w.told("error", "started", after=2.)
        check("another file at once: the end of the one before it, then the "
              "next one's start", ["error" in t.lower() or "started" in
                                   t.lower() for t, _ in w.last[:2]]
              == [True, True] and "cube" in w.last[0][1]
              and "next" in w.last[1][1], w.last)


async def test_connection(tmp):
    print("the connection")
    async with World(tmp) as w:
        await w.start()
        await parts.pause(.5)
        k, c = w.k, w.c
        check("one connection, never two", len(k.clients) == 1)
        # Another program has the only place
        k.limit = 0
        k.drop()
        await until(lambda: "no more connections" in c.last_error)
        n = len(k.logins)
        await parts.pause(1.)
        check("no place left: said, and left alone for a while",
              "no more connections" in c.last_error
              and len(k.logins) - n <= 2, (c.last_error, len(k.logins) - n))
        k.limit = 1
        check("a place again: connected", await until(
            c.connected.is_set, 10), c.last_error)
        # Something ends it again and again
        k.kick = True
        n = len(k.logins)
        k.drop()
        await parts.pause(3.)
        check("ended again and again: fewer and fewer tries",
              len(k.logins) - n <= 6, len(k.logins) - n)
        k.kick = False
        await until(c.connected.is_set, 15)
        k.quiet = True
        check("a printer that goes quiet: let go of", await until(
            lambda: not c.connected.is_set(), 12))
        k.quiet = False
        await until(c.connected.is_set, 15)
        k.lan = False
        k.drop()
        check("LAN mode turned off: said, with what it means", await until(
            lambda: "LAN mode is off" in c.last_error), c.last_error)
        k.lan = True
        await until(c.connected.is_set, 15)
        k.serial = "TESTCN00000002"
        k.drop()
        check("another printer at its address: refused", await until(
            lambda: k.serial in c.last_error
            and not c.connected.is_set()), c.last_error)
        k.serial = fake.SERIAL
        await until(c.connected.is_set, 15)
        # One that wants the certificate it gives out
        await k.off()
        await until(lambda: not c.connected.is_set(), 5)
        k.needs_cert = True
        await k.on()
        check("a printer that wants the certificate it gives out",
              await until(c.connected.is_set, 20) and c.cert_used,
              c.last_error)
        left = [f for f in os.listdir(tempfile.gettempdir())
                # (certifi's own list of authorities, on Python 3.9)
                if f.endswith(".pem") and not f.endswith("cacert.pem")]
        check("...which isn't left on disk", not left, left)


async def test_slicer_first(tmp):
    print("another program takes the printer's one place")
    async with World(tmp) as w:
        await w.start()
        await parts.pause(.5)
        k, c = w.k, w.c
        await w.print_on()
        await w.told("started", "first layer started")
        # The printer gives its place to whoever comes last. The slicer
        # comes back each time it loses its place
        cm.TAKEN_MAX = 60.
        k.newest = True
        at, n = [], len(k.logins)
        began = time.monotonic()

        async def slicer():
            while time.monotonic() - began < 12:
                if k.clients:
                    if len(k.logins) > n + len(at):
                        at.append(time.monotonic() - began)
                    k.drop()
                await parts.pause(.1)
        fight = asyncio.ensure_future(slicer())
        await until(lambda: "seems to have the printer" in c.last_error, 6)
        check("its page says that another program has the printer",
              "seems to have the printer" in c.last_error, c.last_error)
        k.step("printing", progress=60, curr_layer=60)
        k.step("finished", progress=100, print_time=2)
        await fight
        gaps = [b - a for a, b in zip([0.] + at, at)]
        # (.8, 1.6, 3.2, 6.4 s here: 1, 2, 4, 8 minutes)
        check("longer and longer waits, however long each connection "
              "lasted", 2 <= len(at) <= 4 and all(
                  b > a * 1.4 for a, b in zip(gaps, gaps[1:])), gaps)
        await until(c.connected.is_set, 20)
        check("the print that ended meanwhile: Print complete, once",
              await w.told("complete"), w.last)
        check("counted for the diagnostics", c.trouble.get("taken", 0) >= 3
              and not c.last_error, (c.trouble, c.last_error))
        await w.print_on("two.gcode")
        await w.told("started", "first layer started")
        k.drop()
        await until(lambda: not c.connected.is_set(), 3)
        k.step("stoped", "stop", 10601)
        k.last = None
        await until(c.connected.is_set, 40)
        check("...and one of which the printer says nothing: told, as an "
              "end that isn't known", await w.told("error", after=2.5)
              and "isn't known" in w.last[0][1], w.last)
        # The network is gone, not taken: back at once
        cm.LEAVE = 30.
        await until(c.connected.is_set, 5)
        await k.off()
        await parts.pause(1.5)
        await k.on()
        check("a network that was gone: connected again without a wait",
              await until(c.connected.is_set, 10), c.last_error)


async def test_certificate(tmp):
    print("a printer that wants a certificate it doesn't give out")
    diag.RECORD = .1

    async def tries(c):
        from pushraker import lowprio
        _n, data = await diag.collect(c, {}, "0", "Kobra", lowprio.run,
                                      lambda *a: None)
        return json.loads(zipfile.ZipFile(io.BytesIO(data)).read(
            "state.json"))
    async with World(tmp, model_id="20030", name="Anycubic Kobra X") as w:
        k = w.k
        await w.start()
        c = w.c
        await k.off()
        k.needs_cert = "maker"
        await k.on()
        await until(lambda: "asks for a certificate" in c.last_error, 15)
        check("said in plain words, only what is known", "only Anycubic's own programs" in
              c.last_error and "Slicer" not in c.last_error, c.last_error)
        n = len(k.logins)
        await parts.pause(4.)
        check("tried less and less often", len(k.logins) - n <= 3,
              len(k.logins) - n)
        s = await tries(c)
        check("the diagnostics say so", s["last_try"][-1]["result"] ==
              "certificate" and [t["with_certificate"] for t in
                                 s["last_try"]][:2] == [False, True]
              and s["trouble"].get("certificate"), (s["last_try"],
                                                    s["trouble"]))
        await k.off()
        k.needs_cert, k.hang_up = False, True
        await k.on()
        await until(lambda: "before the login" in c.last_error, 15)
        check("one that hangs up without a word: both reasons it can have",
              "Slicer Next" in c.last_error and "only Anycubic's own" in
              c.last_error, c.last_error)
        s = await tries(c)
        check("...told apart in the diagnostics", [
            t["result"] for t in s["last_try"]] == [
                "dropped", "dropped", "open"], s["last_try"])
        k.hang_up = False
        k.limit = 0
        await until(lambda: "no more connections" in c.last_error, 15)
        check("one that is full: close the slicer", "close Anycubic Slicer "
              "Next" in c.last_error and c.trouble.get("limit"),
              (c.last_error, c.trouble))
        k.limit = None
        check("a place again: connected", await until(
            c.connected.is_set, 15), c.last_error)


async def test_weak_certificate(tmp):
    print("a certificate that OpenSSL finds too weak (a short key here, or "
          "SHA-1)")
    import ssl
    key, cert = (os.path.join(tmp, n) for n in ("weak.key", "weak.pem"))
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:1024",
                    "-nodes", "-keyout", key, "-out", cert, "-days", "2",
                    "-subj", "/CN=printer"], check=True, capture_output=True)
    got = {}
    with open(cert) as c, open(key) as k:
        got = {"cert": c.read(), "key": k.read()}
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_cert_chain(cert, key)
        refused = False
    except ssl.SSLError:
        refused = True
    loaded = []
    real = ssl.SSLContext.load_cert_chain

    def load(self, *a, **k):
        real(self, *a, **k)
        loaded.append(a)
    ssl.SSLContext.load_cert_chain = load
    try:
        note = {"with_certificate": True}
        cm.tls(got, note)
        check("used all the same", refused and len(loaded) == 1
              and note == {"with_certificate": True}, (refused, note))
        cm.tls({"cert": "nonsense", "key": "nonsense"}, note)
        check("one that can't be used: the diagnostics say so",
              note["with_certificate"] is False and note["not_loaded"]
              and len(loaded) == 1, note)
    finally:
        ssl.SSLContext.load_cert_chain = real


async def test_left_alone(tmp):
    print("nothing else on the printer is tried")
    from pushraker import discover
    here, came = "127.0.8.9", []
    ports = {int(p) for _n, u, _s in discover.CANDIDATES
             for p in [u.split("/")[2].partition(":")[2] or 80]} | set(
                 discover.WEB_PORTS) | {7125, 9883, 18088}
    doors = []
    for port in sorted(ports):
        async def visit(r, w, port=port):
            came.append(port)
            w.close()
        try:
            doors.append(await asyncio.start_server(visit, here, port))
        except OSError:
            print(f"  (something here has port {port}: not watched)")
    async with World(tmp, address=here, model_id="20028",
                     name="Anycubic Kobra 4") as w:
        await w.start()
        ok = await until(lambda: w.comp._cams_checked, 10)
        w.k.drop()              # (each connection looks again)
        await until(lambda: not w.c.connected.is_set(), 5)
        await until(w.c.connected.is_set, 15)
        await parts.pause(2.)
        check("no search for camera servers and web pages",
              ok and not came, came)
        check("only the requests in NOTICE.md", set(w.k.asked) <= ALLOWED,
              set(w.k.asked) - ALLOWED)
        diag.RECORD = .1
        from pushraker import lowprio
        await diag.collect(w.c, {}, "0", "Kobra", lowprio.run,
                           lambda *a: None)
        check("the diagnostics leave its camera and its one connection "
              "alone", not {9883, 18088} & set(came), came)
    for d in doors:
        d.close()


async def test_untrusted(tmp):
    print("nonsense from the printer")
    async with World(tmp) as w:
        await w.start()
        await parts.pause(.5)
        k, c = w.k, w.c
        errors = []

        class Seen(logging.Handler):
            def emit(self, r):
                if r.levelno >= logging.ERROR:
                    errors.append(r.getMessage())
        seen = Seen()
        logging.getLogger().addHandler(seen)
        odd = (None, True, -5, 1e400, float("nan"), "x" * 5000, [], [1],
               {}, {"a": {}}, "\x00\u202e")
        for v in odd:
            for kind, keys in (
                    ("info", ("state", "project", "last_project", "temp",
                              "urls", "version", "fan_speed_pct")),
                    ("print", ("filename", "progress", "taskid",
                               "total_layers", "remain_time")),
                    ("multiColorBox", ("multi_color_box",)),
                    ("tempature", ("curr_nozzle_temp",)),
                    ("extfilbox", ("type", "color", "loaded")),
                    ("file", ("file_details", "filename")),
                    ("peripherie", ("camera",))):
                for key in keys:
                    d = {"state": "busy", key: v}
                    k.send(kind, d, "start", "printing")
                    k.send(kind, {key: [v, {"id": 0, "slots": [
                        {"index": v, "color": v}], "drying_status": v}]},
                        v, v, v, v)
        k.send("info", {"state": "free"})
        await parts.pause(1.5)
        logging.getLogger().removeHandler(seen)
        check("nothing breaks, and it goes on listening",
              not errors and c.connected.is_set(), errors[:3])
        await until(lambda: c.job is None, 8)
        await parts.pause(1.)
        check("no print is told as complete for it", not any(
            "complete" in t.lower() for t, _ in w.got), w.got)
        w.got.clear()
        await w.print_on("../../etc/passwd")
        await until(lambda: c.job is not None)
        check("a file's name is only a name",
              c.job is not None and c.job.filename == "passwd")


async def test_humidity(tmp):
    print("a damp ACE")
    async with World(tmp, model_id="20029", name="Anycubic Kobra S1 Max",
                     ace=2) as w:
        for b in w.k.boxes:
            b.update(model_id=40002, humidity=25)
        w.k.temp["curr_chamber_temp"] = 41
        await w.start()
        await parts.pause(1.2)
        p, st = w.comp.printer, w.comp._status
        h = p.mmu_humidity(st)
        check("each ACE's humidity, by name", [(x["name"], x["humidity"])
              for x in h] == [("ACE 2 Pro 1", 25), ("ACE 2 Pro 2", 25)], h)
        check("MMU humidity high is offered; and not for an ACE that says "
              "0", "mmu_humid" not in p.rows_unavailable and "mmu_humid" in
              printers.detect(["anycubic", "anycubic_model kobra_s1"],
                              False).rows_unavailable)
        check("the S1 Max's chamber", p.chamber_sensor == "anycubic_chamber")


def flv(folder):
    """A short H.264 video, as the camera sends it; None without ffmpeg."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return None
    path = os.path.join(folder, "c.flv")
    r = subprocess.run(
        [ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         "testsrc2=size=640x360:rate=10", "-t", "2", "-c:v", "libx264",
         "-g", "10", "-pix_fmt", "yuv420p", "-f", "flv", path])
    if r.returncode:
        return None
    with open(path, "rb") as f:
        return f.read()


async def test_camera(tmp):
    print("the camera")
    from pushraker import extensions as ex
    ff = ex.REGISTRY.module("ffmpeg")
    was, video = ff.PROGRAM, flv(tmp)
    async with World(tmp, model_id="20028", name="Anycubic Kobra 4") as w:
        await w.start()
        await parts.pause(1.)
        p, loop = w.comp.printer, asyncio.get_event_loop()
        try:
            def shot():
                return p.snapshot("Camera", {})
            ff.PROGRAM = "/nowhere"
            pic, why = await loop.run_in_executor(None, shot)
            check("without the FFmpeg plugin: names it",
                  pic is None and "FFmpeg plugin" in why, why)
            if not video:
                print("  (skipped: no ffmpeg here)")
                return
            ff.PROGRAM = shutil.which("ffmpeg")
            pic, why = await loop.run_in_executor(None, shot)
            check("no picture from a camera that sends to one program: "
                  "said", pic is None and "another program" in why, why)
            w.k.camera = video
            pic, why = await loop.run_in_executor(None, shot)
            from PIL import Image
            size = Image.open(io.BytesIO(pic)).size if pic else None
            check("a picture out of its FLV video", size == (640, 360),
                  why)
            check("only by opening the stream",
                  set(w.k.asked) <= ALLOWED, set(w.k.asked) - ALLOWED)
            for bad in (b"FLV", b"FLV\1\1\0\0\0\x09\0\0\0\0" + b"\xff" * 99,
                        b"<html>" * 50):
                w.k.camera = bad
                pic, why = await loop.run_in_executor(None, shot)
                if pic or not why:
                    check("nonsense: a reason", False, why)
        finally:
            ff.PROGRAM = was
    s1 = printers.detect(["anycubic", "anycubic_model kobra_s1"], False)
    check("a Kobra S1's camera, which has to be started first: not offered",
          not s1.cameras())


async def test_endless_camera(tmp):
    print("a camera that never ends, or lies about its size")
    import socket
    import threading
    from pushraker import extensions as ex
    ff, video = ex.REGISTRY.module("ffmpeg"), flv(tmp)
    was = ff.PROGRAM, ff.program, camera.TIMEOUT
    head = b"FLV\1\1\0\0\0\x09\0\0\0\0"
    script = b"\x12\0\0\5" + b"\0" * 7 + b"hello" + b"\0\0\0\x10"
    sent = [0]

    def serve(first, again, pause):
        """(port, stop): sends `first`, then `again` for ever."""
        door = socket.create_server(("127.0.0.1", 0))
        over = threading.Event()

        def run():
            s, _ = door.accept()
            with s:
                s.recv(4000)
                try:
                    s.sendall(b"HTTP/1.1 200 OK\r\n\r\n" + first)
                    while not over.is_set():
                        s.sendall(again)
                        sent[0] += len(again)
                        time.sleep(pause)
                except OSError:
                    pass
        threading.Thread(target=run, daemon=True).start()
        return door.getsockname()[1], lambda: (over.set(), door.close())
    names = "pushraker-anycubic-camera"
    try:
        camera.TIMEOUT = 1.5
        ff.program = lambda: "/bin/true"
        cases = [("a first part of 1 GB", b"FLV\1\1" + (2 ** 30).to_bytes(
                      4, "big"), b"x" * 65536, 0.),
                 ("no video among what it sends", head, script, .01),
                 ("a byte now and then", b"", b"F", .3)]
        for name, first, again, pause in cases:
            port, stop = serve(first, again, pause)
            sent[0], began = 0, time.monotonic()
            why = ""
            loop = asyncio.get_event_loop()
            try:
                await asyncio.wait_for(loop.run_in_executor(
                    None, camera.snapshot, "127.0.0.1",
                    f"http://x:{port}/flv"), 6)
            except asyncio.TimeoutError:
                why = ""
            except RuntimeError as e:
                why = str(e)
            took = time.monotonic() - began
            stop()
            check(f"{name}: given up in time, with a reason",
                  why and took < 3 and sent[0] < 30e6, (why, took, sent))
        if video:
            # Its settings come, and then nothing but script
            ff.program, ff.PROGRAM = was[1], shutil.which("ffmpeg")
            size = int.from_bytes(video[14:17], "big")
            at = 13 + 11 + size + 4         # (past the first script tag)
            size = int.from_bytes(video[at + 1:at + 4], "big")
            port, stop = serve(video[:at + 11 + size + 4], script, .01)
            loop = asyncio.get_event_loop()
            try:
                await loop.run_in_executor(
                    None, camera.snapshot, "127.0.0.1",
                    f"http://x:{port}/flv")
                why = ""
            except RuntimeError as e:
                why = str(e)
            gone = await until(lambda: not any(
                t.name == names for t in threading.enumerate()), 4)
            stop()
            check("no picture after its settings: a reason, and nothing "
                  "goes on reading", why and gone, (why, gone))
    finally:
        ff.PROGRAM, ff.program, camera.TIMEOUT = was


async def test_clock_set(tmp):
    print("the computer's clock is set during a print")
    real, at = (time.time, cm._steady), [1.79e9, 500.]

    def go(s):
        at[0] += s
        at[1] += s
    try:
        time.time, cm._steady = lambda: at[0], lambda: at[1]
        for name, by in (("isn't touched", 0.), ("is set 10 hours forward",
                         36000.), ("is set 2 hours back", -7200.)):
            c = cm.AnycubicClient("127.0.0.1")
            c._rejoin = False

            def say(state, **data):
                c._message("a/b/v1/printer/public/20025/x/print/report", {
                    "type": "print", "action": "start", "state": state,
                    "code": 200, "data": dict(
                        {"filename": "cube.gcode.3mf"}, **data)})
            say("printing", progress=1)
            go(1800)
            at[0] += by
            say("printing", progress=50)
            mid = c._status()["print_stats"]
            go(1800)
            say("finished", progress=100)
            go(900)
            end, rec = c._status()["print_stats"], c.jobs[-1].record(at[0])
            check(f"it {name}: an hour of printing is an hour",
                  [round(x[k]) for x in (mid, end, rec) for k in (
                      "print_duration", "total_duration")]
                  == [1800] * 2 + [3600] * 4, (mid, end, rec))
    finally:
        time.time, cm._steady = real


async def test_memory(tmp):
    print("a flood from the printer's address")
    import tracemalloc
    c = cm.AnycubicClient("127.0.0.1")
    topic = "a/b/v1/printer/public/20025/x/info/report"

    def one(i, n):
        d = {"type": "info", "action": "report", "state": "done", "data": {
            "state": "free", "version": "1", "more": list(range(n)),
            "temp": {f"curr_a{i}x{j}_temp": 1 for j in range(200)}}}
        c._message(topic, d, len(json.dumps(d)))
    tracemalloc.start()
    # (what would be held if each was: 50 MB of the long ones, 80 MB of
    # the others)
    for i in range(12):
        one(i, 130000)          # (0.9 MB each)
    for i in range(320):
        one(i, 7000)            # (just short enough to be kept)
    held = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    check("330 long messages: little of them is held", held < 30e6, held)
    check("...no more temperatures than a printer can have",
          len(c.temps) <= 40, len(c.temps))
    c._message(topic, {"type": "print", "state": "x", "data": {}}, 60)
    check("...and the last message is there",
          list(c.recent)[-1]["msg"]["type"] == "print")


async def test_download(tmp):
    print("a print the slicer sends: the file's download isn't the print")
    c = cm.AnycubicClient("127.0.0.1")
    c._rejoin = False
    at = "a/b/v1/printer/public/20025/x/"

    def step(word, **d):
        c._message(at + "print/report", {
            "type": "print", "action": "start", "state": word, "code": 200,
            "data": dict(d, filename="cube.gcode", taskid="-1")})

    def far():
        return c._status()["virtual_sdcard"]["progress"]
    for pct in (0, 40, 100):
        step("downloading", progress=pct)
    check("the file all there: a print that began, at 0%",
          c.job is not None and far() == 0., far())
    c._message(at + "info/report", {"type": "info", "data": {
        "state": "busy", "project": {
            "filename": "cube.gcode", "state": "downloading",
            "progress": 100}}})
    check("...as \"info\" has it too", far() == 0., far())
    step("checking", progress=0)
    step("preheating", progress=0)
    step("printing", progress=3, curr_layer=2, total_layers=100)
    check("printing: as far as the print is", far() == .03, far())


async def test_diagnostics(tmp):
    print("diagnostics")
    diag.RECORD = 1.5
    async with World(tmp) as w:
        await w.start()
        w.k.files["cube.gcode.3mf"] = {"file_details": {
            "thumbnail": base64.b64encode(png((1, 2, 3)) * 30).decode()}}
        await w.print_on()
        await w.told("started", "first layer started")
        w.k.step("paused", "pause", 11518, "Filament is stuck")
        await w.told("")
        part = os.path.join(tmp, "d.zip")
        name = await w.comp.collect_diagnostics(part) if hasattr(
            w.comp, "collect_diagnostics") else None
        if name is None:
            from pushraker import lowprio
            name, data = await diag.collect(
                w.c, {}, "0", "Kobra", lowprio.run, lambda *a: None)
            with open(part, "wb") as f:
                f.write(data)
        z = zipfile.ZipFile(part)
        text = {n: z.read(n).decode("utf-8", "replace")
                for n in z.namelist()}
        every = "\n".join(text.values())
        found = [x for x in (
            fake.TOKEN, fake.PASSWORD, fake.USER, fake.DEVICE, fake.SERIAL,
            "UPLOADSECRET", "192.0.2.9", "AA-BB-CC-DD-EE-FF", "Robin",
            "BEGIN CERT", "tok3n") if x in every]
        check("nothing private in it", not found, found)
        state = json.loads(text["state.json"])
        check("the model, its number, the firmware, the print",
              state["model_id"] == "20025" and state["firmware"] ==
              "2.7.2.7" and state["jobs"][-1]["ended_by_code"] == 11518
              and state["units"], state)
        check("the messages from before it, and the live ones",
              '"code": 11518' in text["recent.jsonl"]
              and "multiColorBox/report" in text["mqtt.jsonl"]
              and "info/report" in text["mqtt.jsonl"],
              text["mqtt.jsonl"][:600] + text["recent.jsonl"][:300])
        check("which ports answer", "18910" in text["ports.txt"])


async def test_light(tmp):
    print("the light for pictures")
    from pushraker import lights
    was = lights.EXPOSURE, lights.LINGER, lights.LATE_EVERY, cm.LIGHT_TIMEOUT
    lights.EXPOSURE, lights.LINGER, lights.LATE_EVERY = .2, .3, .2
    cm.LIGHT_TIMEOUT = .5
    for model, name, kind in (("20025", "Anycubic Kobra S1", 2),
                              ("20024", "Anycubic Kobra 3", 3)):
        print(" ", name)
        sub = tempfile.mkdtemp(dir=tmp)
        async with World(sub, model_id=model, name=name) as w:
            w.k.lights = {1: 0, kind: 0}
            await w.start()
            c, k = w.comp, w.k
            seen = []
            c.printer.snapshot = lambda *_a: (
                seen.append(k.lights[kind]), (None, "none"))[1]
            sent = lambda: [a for a in k.asked if a[0] == "light"]

            async def picture(on=True):
                c.settings = dict(c.settings, picture_light=on)
                t = time.monotonic()
                await c._fetch_snapshot(url="printer:camera")
                return time.monotonic() - t
            check("the setting is there", c.printer.light()
                  == f"anycubic_light {kind}"
                  and (await c._env()).picture_light, c.printer.light())
            await picture(False)
            await parts.pause(.3)
            check("at No: nothing asked, nothing sent", not sent(), sent())
            await picture()
            await until(lambda: k.lights[kind] == 0, 4)
            await parts.pause(.5)
            check("on, the picture, off; no other light", seen[-1] == 1
                  and k.lights == {1: 0, kind: 0} and [
                      a for a in sent() if a[1] == "control"]
                  == [("light", "control")] * 2, (seen, sent()))
            k.lights[kind] = 1
            k.asked.clear()
            await picture()
            await parts.pause(1.)
            check("on already: left alone", k.lights[kind] == 1 and
                  ("light", "control") not in sent(), sent())
            k.lights[kind] = 0
            for code, what in ((10301, "refused"), (None, "no answer")):
                k.light_code = code
                c._light_deaf = 0.
                k.asked.clear()
                took = await picture()
                n = len(sent())
                again = await picture()
                check(f"{what}: the picture without it, and the next "
                      "doesn't ask again", took < 1. and again < .3
                      and n == len(sent()) == 1 and seen[-1] == 0,
                      (took, again, sent()))
            k.light_code = 200
            c._light_deaf = 0.
            k.lights = {1: 0}
            c.printer.snapshot = lambda *_a: (None, "none")
            await picture()
            check("a printer without that light: nothing switched",
                  k.lights == {1: 0}, k.lights)
    for model, name in (("20027", "Kobra 3 V2"), ("20026", "Kobra 3 Max")):
        key = ap.MODELS[model][0]
        p = printers.detect(["anycubic", f"anycubic_model {key}"])
        check(f"{name}: no light that anybody has written down",
              p.key == "anycubic_kobra3" and p.light() == "",
              (p.key, p.light()))
    lights.EXPOSURE, lights.LINGER, lights.LATE_EVERY, cm.LIGHT_TIMEOUT = was


TESTS = [v for k, v in list(globals().items()) if k.startswith("test_")]


def main():
    for t in TESTS:
        if not parts.wanted(t.__name__):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            # (another program's files in /tmp aren't counted)
            tempfile.tempdir = os.path.join(tmp, "tmp")
            os.mkdir(tempfile.tempdir)
            try:
                asyncio.run(t(tmp))
            finally:
                tempfile.tempdir = None


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
