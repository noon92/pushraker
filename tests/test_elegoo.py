#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Elegoo connector (harnesses/elegoo/) and its two harnesses, against
stand-in printers (fake_elegoo.py: by public sources, no printer was here):
Pushraker standalone as it runs, whole prints, checked at a notification
service on localhost (a webhook). A restart is the host closed and a new
one on the same folder.

  python3 tests/test_elegoo.py [test_name ...]     (needs aiohttp, paho)
"""

import asyncio
import io
import json
import logging
import os
import re
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import parts  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "src"))
import fake_elegoo as fe  # noqa: E402

_passes = _failures = 0
ROWS = ("started", "paused", "resumed", "complete", "cancelled", "error",
        "warning", "bed_cooled", "started_layer", "first_layer")
TOLD = []           # (event, title, message, picture?)


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


async def wait_for(what, seconds=8.):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        await asyncio.sleep(.05)
    return bool(what())


def events():
    return [t[0] for t in TOLD]


async def told(*want, wait=10.):
    """Exactly these, in this order, and nothing after them."""
    await wait_for(lambda: len(TOLD) >= len(want), wait if want else 0)
    await parts.pause(1.2)
    return events() == list(want)


def connector():
    """The connector's modules."""
    from pushraker import extensions
    extensions.REGISTRY.install_dir = None
    mod = extensions.REGISTRY.module("elegoo")
    return {n: sys.modules[f"{mod.__name__}.{n}"] for n in (
        "base", "sdcp", "cc2", "codes", "camera", "printer")}


def quicker(m):
    """The waits shortened."""
    from pushraker import component as comp
    m["base"].ASK_AGAIN = (0., .3, .6)
    m["base"].RECONNECT_MAX = 1.
    m["base"].LATE = 1.
    m["sdcp"].POLL = m["sdcp"].POLL_IDLE = .6
    m["sdcp"].WHO_WAIT = m["sdcp"].WHO_ANSWER = .5
    m["cc2"].SPACING = .1
    m["cc2"].RUNOUT_ALONE = 1.
    m["cc2"].WHOLE_EVERY = 5.
    m["cc2"].REFUSED_WAIT = m["sdcp"].TOO_MANY_WAIT = 1.
    comp.PAUSE_SNAPSHOT_DELAY = .2
    comp.BED_COOL_POLL = .5


class World:
    """A printer, a notification service, and Pushraker on a folder."""

    def __init__(self, data, fake):
        self.data, self.fake = data, fake
        self.m = connector()
        quicker(self.m)
        self.host = self.client = self.c = None
        self.cc2 = isinstance(fake, fe.Centauri2)

    async def open(self):
        from aiohttp import web
        await self.fake.start()
        app = web.Application(client_max_size=1 << 26)
        app.router.add_post("/hook", self._hook)
        self.hook = web.AppRunner(app)
        await self.hook.setup()
        site = web.TCPSite(self.hook, "127.0.0.1", 0)
        await site.start()
        self.hook_port = site._server.sockets[0].getsockname()[1]
        way = self.m["cc2" if self.cc2 else "sdcp"]
        way.PORT = self.fake.port
        cls = way.Cc2Client if self.cc2 else way.SdcpClient
        cls.CAMERA_PORT = self.fake.camera_port
        self.m["cc2"].FIND_PORT = self.fake.udp_port if self.cc2 else 9
        self.m["sdcp"].FIND_PORT = 9 if self.cc2 else \
            self.fake.udp_port or 9
        from pushraker.standalone import scan
        # (not another printer's stand-in on this computer: nothing is at 9)
        scan.MOONRAKER_PORTS = scan.OCTOPRINT_PORTS = (9,)
        scan.ELEGOO_PORT = 9 if self.cc2 else self.fake.port
        scan.ELEGOO_ASK = tuple((self.m[n].FIND_PORT, self.m[n].FIND)
                                for n in ("sdcp", "cc2"))
        await self.start()

    async def _hook(self, request):
        from aiohttp import web
        d = await request.json()
        if re.match("progress|status_report|first_layer",
                    str(d.get("event"))):
            return web.json_response({"ok": True})
        TOLD.append((d.get("event"), d.get("title"), d.get("message"),
                     bool(d.get("image") or d.get("attachments"))))
        if os.environ.get("ELEGOO_TOLD"):
            print("   ", TOLD[-1])
        return web.json_response({"ok": True})

    async def start(self):
        from aiohttp.test_utils import TestClient, TestServer
        from pushraker import extensions as exmod
        from pushraker.standalone import host as hostmod
        exmod.REGISTRY.install_dir = None
        self.host = hostmod.Host(self.data)
        self.client = TestClient(TestServer(self.host.app()))
        await self.client.start_server()
        if not self.host.conf["printers"]:
            self.job = await self.add()
            await self.set_up()
        self.p = next(iter(self.host.printers.values()))
        self.c = self.p.component
        await wait_for(lambda: self.c._ready_once or self.fake_off(), 20)
        await parts.pause(.5)

    def fake_off(self):
        return getattr(self.fake, "off", False)

    async def add(self, **more):
        r = await self.client.post("/api/printers", json=dict({
            "kind": "elegoo", "name": "Centauri", "address": "127.0.0.1",
            "access_code": self.fake.code if self.cc2 else ""}, **more))
        d = await r.json()
        if r.status != 200:
            return d
        for _ in range(500):
            j = await (await self.client.get("/api/jobs/" + d["job"])).json()
            if j.get("done"):
                return j
            await parts.pause(.1)
        return {}

    async def set_up(self):
        base = "/p/" + next(iter(self.host.printers)) + \
            "/server/pushraker/config"
        c = await (await self.client.get(base)).json()
        rows = (c.get("result") or c)["rows"]
        for r, x in rows.items():
            x.update(enabled=r in ROWS, to=["hook"], email=False)
        self.config = {"enabled": True, "timezone": "UTC",
                       "destinations": [{
                           "id": "hook", "type": "webhook", "name": "Hook",
                           "webhook_url":
                           f"http://127.0.0.1:{self.hook_port}/hook"}],
                       "rows": rows, "bed_cool_temp": 40}
        r = await self.client.post(base, json=self.config)
        if r.status != 200:
            print(await r.text())

    async def stop(self):
        await self.client.close()
        self.host = self.client = self.c = None

    async def restart(self, meanwhile=None):
        await self.stop()
        if meanwhile is not None:
            await meanwhile()
        del TOLD[:]
        await self.start()

    async def drop(self, meanwhile=None):
        """The connection lost, and back."""
        cl = self.p.client
        if meanwhile is not None:
            self.fake.off = True
            if self.cc2:
                await self.fake.broker.stop()
                self.fake.registered.clear()
            else:
                await self.fake.drop()
            await wait_for(lambda: not cl.connected.is_set(), 10)
            await meanwhile()
            del TOLD[:]
            self.fake.off = False
            if self.cc2:
                await self.fake.broker.start()
        else:
            await self.fake.drop()
            await wait_for(lambda: not cl.connected.is_set(), 10)
        await wait_for(cl.connected.is_set, 20)
        await parts.pause(.6)

    async def close(self):
        if self.client is not None:
            await self.stop()
        await self.hook.cleanup()
        await self.fake.close()


def world(make):
    """A test on a World of its own."""
    def deco(fn):
        async def run():
            print((fn.__doc__ or fn.__name__).strip())
            del TOLD[:]
            with tempfile.TemporaryDirectory() as data:
                w = World(data, make())
                try:
                    await w.open()
                    await fn(w)
                    check("nothing sent that the printer doesn't know",
                          not w.fake.crashed and set(w.fake.asked) <=
                          set(w.fake.KNOWN) | {"ping"}, w.fake.asked)
                finally:
                    await w.close()
        run.__name__ = fn.__name__
        run.test = True
        return run
    return deco


def test_codes():
    """States and codes in words"""
    print("states and codes in words")
    m = connector()
    codes, sdcp, cc2, base = (m[k] for k in ("codes", "sdcp", "cc2", "base"))
    check("a reason, one that isn't known, none",
          codes.reason_text(45) == "Filament ran out"
          and "reason 99" in codes.reason_text(99)
          and codes.reason_text(0) == "")
    check("every code of the Centauri Carbon 2 marked as from one source "
          "has words", all(codes.error_text(n) for n in codes.ONE_SOURCE))
    huge = json.loads("1" + "0" * 400)
    check("a number too big to be one stops nothing",
          sdcp.look({"PrintInfo": {"CurrentTicks": huge}}).printed == 0.
          and cc2.look({"print_status": {"print_duration": huge}}
                       ).printed == 0.)
    check("a code that isn't known", codes.error_text(4242) == ""
          and codes.error_fault(4242)["message"] == "No description known")
    check("Elegoo's page only where one is known",
          codes.error_page("1231").endswith("errorcode-1231")
          and codes.error_page("101") == codes.error_page("x") == "")
    st = {"CurrentStatus": [1], "PrintInfo": {
        "Status": 13, "Filename": "/local/a b.gcode", "TaskId": "t1",
        "CurrentLayer": 5, "TotalLayer": 10, "CurrentTicks": 100.5,
        "TotalTicks": 400, "Progress": 50}}

    def info(machine, **k):
        return sdcp.look({"CurrentStatus": machine,
                          "PrintInfo": dict(st["PrintInfo"], **k)})
    s = sdcp.look(st)
    check("a status: running, its name without the folder, layer, time left",
          s.running and s.file == "a b.gcode" and s.layer == 5
          and s.left == 299.5 and s.pct == .5, s)
    check("no state but 9 is complete, no state but 8 is cancelled",
          [n for n in range(40) if info([0], Status=n).end == "completed"]
          == [9] and [n for n in range(40)
                      if info([0], Status=n).end == "cancelled"] == [8])
    check("14 while the machine is busy: stopped, not over; idle: an error",
          info([1], Status=14).failed and not info([1], Status=14).end
          and info([0], Status=14).end == "error")
    check("a machine busy with something else is neither printing nor idle",
          not info([10], Status=0).running and not info([10],
                                                        Status=0).idle)
    check("nonsense is no status", not sdcp.look({}).running
          and not sdcp.look({"PrintInfo": [1], "CurrentStatus": "x"}).idle
          and not sdcp.look({"PrintInfo": {"Status": "nan"}}).running
          and not cc2.look({"machine_status": 3}).running)
    check("a message with its length in front, one that isn't JSON",
          sdcp.parse('12{"a": 1}') == {"a": 1} and sdcp.parse("pong") is None
          and sdcp.parse("[1]") is None)

    def two(status, sub, **p):
        return cc2.look({"machine_status": {"status": status,
                                            "sub_status": sub},
                         "print_status": p})
    check("Centauri Carbon 2: only 2077 is complete, only 2504 stopped",
          [n for n in range(1000, 6000) if two(2, n).end] == [2077, 2504]
          and two(2, 2077).end == "completed")
    check("...2075 in another state (a failed update) isn't a print",
          not two(9, 2075).running)
    check("...paused", two(2, 2502).paused and two(2, 2505).paused
          and not two(2, 2501).paused)
    check("a name with a path, one that is too long, control characters",
          base.file_name("/usb/x/cube.gcode") == "cube.gcode"
          and len(base.file_name("a" * 400 + ".gcode")) == 255
          and base.file_name("a\nb") == "" and base.file_name("..") == "")
    check("models: with and without the maker's name, unknown ones",
          base.model_of("ELEGOO Centauri Carbon 2")[0]
          == "centauri_carbon_2"
          and base.model_of("Centauri Carbon")[0] == "centauri_carbon"
          and base.model_of("Centauri")[0] == "centauri"
          and base.model_of("Saturn 4 Ultra") == ("", "Saturn 4 Ultra"))
    from pushraker.standalone import scan
    check("the scan's table is the connector's",
          scan.ELEGOO_MODELS == base.MODELS)
    e = scan.elegoo_entry("10.0.0.5", {"Id": "x", "Data": {
        "Name": "X", "MachineName": "Centauri Carbon",
        "MainboardID": fe.BOARD, "FirmwareVersion": "V1.1.46"}})
    check("what a Centauri Carbon answers to a scan",
          e["kind"] == "elegoo" and e["way"] == "sdcp"
          and e["harness"] == "elegoo_centauri"
          and e["url"] == "elegoo://10.0.0.5" and e["serial"] == fe.BOARD, e)
    e = scan.elegoo_entry("10.0.0.6", {"id": 0, "result": {
        "host_name": "X", "machine_model": "Centauri Carbon 2",
        "sn": "F01", "lan_status": 0}})
    check("...a Centauri Carbon 2 with LAN Only mode off",
          e["way"] == "cc2" and e["harness"] == "elegoo_centauri2"
          and e["lan_off"] is True and e["serial"] == "", e)
    check("...and a resin printer isn't offered",
          scan.elegoo_entry("10.0.0.7", {"Data": {
              "MachineName": "Saturn 4 Ultra"}}) == {}
          and scan.elegoo_entry("10.0.0.7", [1]) == {})


@world(fe.CentauriCarbon)
async def test_cc_whole(w):
    """Centauri Carbon: added, a whole print, its picture, the next one"""
    f, c = w.fake, w.c
    check("added by its address alone", w.job.get("done") and not
          w.job.get("error") and "Connected" in w.job["lines"], w.job)
    check("its harness, model and board id",
          c.printer.key == "elegoo_centauri"
          and c.printer.model() == "Elegoo Centauri Carbon"
          and w.p.conf["url"] == "elegoo://127.0.0.1"
          and w.p.conf["username"] == fe.BOARD, w.p.conf)
    check("the way it is reached, for the page and a backup",
          w.p.way() == "sdcp" and w.p.summary()["kind"] == "elegoo")
    check("a chamber sensor on the Carbon",
          c.printer.chamber_sensor == "temperature_sensor chamber")
    await f.begin()
    await f.printing(1)
    check("started, with the picture of the model", await told("started")
          and "benchy" in TOLD[0][2] and TOLD[0][3], TOLD)
    await f.printing(25)
    await parts.pause(.8)
    ps = c._status["print_stats"]
    check("layer, progress, the printer's time left",
          ps["info"] == {"total_layer": 50, "current_layer": 25}
          and abs(c.printer._left - 1800) < 2, (ps, c.printer._left))
    del TOLD[:]
    await f.printing(49)
    await parts.pause(.8)
    await f.complete()
    check("complete, once, with a camera picture",
          await told("complete") and TOLD[0][3], TOLD)
    check("...and the print time the printer gave",
          "1h 00m" in TOLD[0][2], TOLD)
    del TOLD[:]
    await f.push(0, {"Status": 0}, TempOfHotbed=30.)
    check("bed cooled", await told("bed_cooled"), TOLD)
    del TOLD[:]
    await parts.pause(1.2)
    await f.begin("/local/benchy.gcode")
    await f.printing(1)
    check("the same file again is another print, not told as past its "
          "first layer", await told("started"), TOLD)
    check("...with its number of layers", c._status["print_stats"]["info"]
          == {"total_layer": 50, "current_layer": 1},
          c._status["print_stats"])
    check("no camera server or web page looked for where its own programs "
          "are", c.printer.finds_cameras is False
          and c.printer.web_ports == () and c._cams_checked)
    check("one connection to the printer, the camera's let go",
          len(f.sockets) == 1 and f.camera_open == 0,
          (len(f.sockets), f.camera_open))


@world(lambda: fe.CentauriCarbon(parks=20, keeps_end=False, pushes=False))
async def test_cc_1_4_46(w):
    """Centauri Carbon that stays on one state, says nothing of the end and
    pushes nothing"""
    f = w.fake
    await f.begin()
    await f.printing(1)
    check("started", await told("started"), TOLD)
    await f.printing(30)
    await parts.pause(1.)
    del TOLD[:]
    await f.complete()
    check("complete, by the printer's record of the print",
          await told("complete"), TOLD)
    await parts.pause(.5)
    del TOLD[:]
    await f.begin("two.gcode")
    await f.printing(3)
    await told("started")
    del TOLD[:]
    await f._over(0, 3)
    check("cancelled, by its record", await told("cancelled"), TOLD)
    await parts.pause(.5)
    del TOLD[:]
    await f.begin("three.gcode")
    await f.printing(3)
    await told("started")
    del TOLD[:]
    await f._over(0, 0)
    check("a record that doesn't say how: nothing told, never complete",
          await told(), TOLD)


@world(fe.CentauriCarbon)
async def test_cc_pauses(w):
    """Centauri Carbon: pauses and why, errors, a cancel"""
    f = w.fake
    await f.begin()
    await f.printing(5)
    await told("started")
    del TOLD[:]
    await f.pause()
    check("paused by a person: no reason made up",
          await told("paused") and "Why" not in TOLD[0][2], TOLD)
    await f.resume()
    check("resumed once, through its warming up",
          await told("paused", "resumed"), TOLD)
    del TOLD[:]
    await f.printing(6)
    await f.pause(45)
    check("a runout: paused, filament ran out",
          await told("paused") and "Filament ran out" in TOLD[0][2], TOLD)
    await f.resume()
    await told("paused", "resumed")
    del TOLD[:]
    await f.printing(7)
    await f.pause(6)
    check("a clog: told once, with why", await told("error")
          and "Filament jam or clog" in TOLD[0][2], TOLD)
    await f.resume()
    await wait_for(lambda: "resumed" in events())
    del TOLD[:]
    await f.printing(8)
    await f.error(1)
    check("stopped by an error, not over: told with why",
          await told("error") and "too hot" in TOLD[0][2], TOLD)
    del TOLD[:]
    await f.give_up(1)
    check("...and that it failed, when it is over", await told("error"),
          TOLD)
    del TOLD[:]
    await parts.pause(1.2)
    await f.begin("two.gcode")
    await f.printing(2)
    await told("started")
    del TOLD[:]
    await f.cancel()
    check("cancelled, once", await told("cancelled"), TOLD)
    del TOLD[:]
    await parts.pause(1.2)
    await f.begin("three.gcode")
    await f.printing(2)
    await told("started")
    del TOLD[:]
    await f.pause()
    await told("paused")
    del TOLD[:]
    await f.cancel()
    check("cancelled while paused: not told as resumed first",
          await told("cancelled"), TOLD)


@world(fe.CentauriCarbon)
async def test_cc_away(w):
    """Centauri Carbon: Pushraker restarts, the connection drops, the power
    goes"""
    f = w.fake

    async def nothing():
        pass
    await f.begin()
    await f.printing(10)
    await told("started")
    del TOLD[:]
    clients = w.m["base"].CLIENTS
    (mine, client), = clients.items()
    clients[mine] = object()
    await w.drop()
    check("another printer stored with its address: the one that is "
          "connected stands for it", clients[mine] is client, clients)
    check("a short drop: nothing told", await told(), TOLD)
    await w.restart(nothing)
    check("Pushraker restarted in a print: nothing told", await told(), TOLD)
    await w.restart(lambda: f.pause(45))
    check("paused meanwhile: told once, with why",
          await told("paused") and "ran out" in TOLD[0][2], TOLD)
    await w.restart(nothing)
    check("...not again after another restart", await told(), TOLD)
    await w.restart(f.resume)
    check("resumed meanwhile", await told("resumed"), TOLD)
    f.keeps_end = False
    await w.restart(f.complete)
    check("complete while Pushraker was off, and the printer shows nothing "
          "of it: told by the printer's record", await told("complete"),
          TOLD)
    await w.restart(nothing)
    check("...not again", await told(), TOLD)
    del TOLD[:]
    await f.begin("two.gcode")
    await f.printing(4)
    await told("started")

    async def another():
        await f.cancel()
        await f.begin("three.gcode")
        await f.printing(2)
    await w.drop(another)
    ok = await wait_for(lambda: len(TOLD) >= 2)
    check("cancelled and another begun while the connection was lost: both "
          "told", ok and sorted(events()) == ["cancelled", "started"]
          and "two" in dict((t[0], t[2]) for t in TOLD)["cancelled"], TOLD)
    await f.printing(9)
    await parts.pause(.8)
    del TOLD[:]
    task = f.info["TaskId"]
    await f.power_cut()
    await parts.pause(1.)
    f.off = False
    await wait_for(w.p.client.connected.is_set, 20)
    check("power cut: how the print ended isn't known, so nothing is said "
          "to be complete or cancelled", await told(), TOLD)
    f.records[task]["TaskStatus"] = 0
    await f.push(1, {"Status": 13, "Filename": "three.gcode", "TaskId": task,
                     "CurrentLayer": 10, "TotalLayer": 50,
                     "CurrentTicks": 720, "TotalTicks": 3600,
                     "Progress": 20})
    await parts.pause(1.5)
    check("resumed after it, the same print goes on",
          w.p.client.job is not None and w.p.client.job.task == task
          and not {"complete", "cancelled", "error"} & set(events()), TOLD)
    del TOLD[:]
    f.keeps_end = True
    await f.complete()
    check("...and its end is told", await told("complete"), TOLD)


@world(fe.CentauriCarbon)
async def test_cc_connection(w):
    """Centauri Carbon: another printer at its address, too many programs,
    the camera, diagnostics"""
    f, cl = w.fake, w.p.client
    await f.begin("/local/anna@example.com vase.gcode")
    await f.printing(2)
    await told("started")
    ctx = {}
    loop = asyncio.get_running_loop()
    jpg, why = await loop.run_in_executor(
        None, w.c.printer.snapshot, "camera", ctx)
    check("a camera picture", jpg == fe.JPG and not why, why)
    r = await w.client.get(f"/p/{w.p.id}/live.mjpeg")
    if r.status == 404:
        w.c.settings["live_camera"] = "bridge"
        r = await w.client.get(f"/p/{w.p.id}/live.mjpeg")
    got = b""
    while got.count(b"--frame") < 2:
        part = await r.content.read(4096)
        if not part:
            break
        got += part
    total = f.camera_total
    jpg, why = await loop.run_in_executor(
        None, w.c.printer.snapshot, "camera", ctx)
    check("the live view, and a picture from it without a second "
          "connection", got.count(fe.JPG) >= 1 and jpg == fe.JPG
          and f.camera_total == total, (got[:80], total, f.camera_total))
    r.close()
    check("...its connection closed once nobody watches",
          await wait_for(lambda: f.camera_open == 0, 10), f.camera_open)
    # -- diagnostics --
    import importlib
    diag = importlib.import_module(
        type(cl).__module__.rsplit(".", 1)[0] + ".diagnostics")
    diag.RECORD = 2.

    async def in_thread(fn, *a):
        return await loop.run_in_executor(None, fn, *a)
    total = f.camera_total
    name, data = await diag.collect(cl, {"harness": "elegoo_centauri"},
                                    "0.5", "Centauri", in_thread)
    z = zipfile.ZipFile(io.BytesIO(data))
    texts = {n: z.read(n).decode() for n in z.namelist()}
    every = "\n".join(texts.values())
    check("diagnostics: what is in the file is what its README says",
          sorted(texts) == sorted((
              "README.txt", "pushraker.json", "printer.json", "state.json",
              "recent.jsonl", "recording.jsonl", "last-print.json",
              "camera.txt", "ports.txt"))
          and all(n in texts["README.txt"] for n in texts), sorted(texts))
    check("...one connection to the camera, for the picture",
          f.camera_total == total + 1 and "a picture of" in
          texts["camera.txt"] and "3031" not in texts["ports.txt"]
          and "8080" not in texts["ports.txt"],
          (f.camera_total - total, texts["camera.txt"]))
    check("...the model, the firmware, the messages, the print's record",
          "V1.4.49" in texts["printer.json"]
          and "Centauri Carbon" in texts["printer.json"]
          and '"CurrentTicks"' in texts["recording.jsonl"]
          and "ErrorStatusReason" in texts["last-print.json"], texts)
    check("...nothing private: board id, addresses, the printer's name, an "
          "e-mail in a file's name",
          not [x for x in (fe.BOARD, fe.BOARD.upper(), "192.168.1.77",
                           "00:11:22", "Anna's", "anna@example.com")
               if x in every],
          [x for x in (fe.BOARD, "192.168.1.77", "00:11:22", "Anna's",
                       "anna@example.com") if x in every])
    # -- another printer at its address --
    f.board = "ffffffff80103147000001c000000000"
    await f.drop()
    ok = await wait_for(lambda: cl.last_error and
                        not cl.connected.is_set(), 10)
    await parts.pause(1.5)
    check("another printer at its address: refused, and said",
          ok and not cl.connected.is_set() and w.p.other(),
          cl.last_error)
    del TOLD[:]
    await f.complete()
    check("...nothing of its prints told", await told(), TOLD)
    f.board = fe.BOARD
    check("...back when it is this printer again",
          await wait_for(cl.connected.is_set, 15), cl.last_error)
    # -- too many --
    import aiohttp
    async with aiohttp.ClientSession() as s:
        await f.drop()
        others = [await s.ws_connect(f"ws://127.0.0.1:{f.port}/websocket")
                  for _ in range(5 - len(f.sockets))]
        ok = await wait_for(lambda: "too many programs" in cl.last_error, 10)
        check("no place left: said in words", ok, cl.last_error)
        for o in others:
            await o.close()
        check("...connected once there is one",
              await wait_for(cl.connected.is_set, 15), cl.last_error)


@world(fe.Centauri2)
async def test_cc2_whole(w):
    """Centauri Carbon 2: added with its access code, whole prints, the
    Canvas"""
    f, c = w.fake, w.c
    check("added", w.job.get("done") and not w.job.get("error")
          and "Connected" in w.job["lines"], w.job)
    check("its harness, model, serial number; the code kept as the password",
          c.printer.key == "elegoo_centauri2"
          and c.printer.model() == "Elegoo Centauri Carbon 2"
          and w.p.conf["url"] == "elegoo2://127.0.0.1"
          and w.p.conf["username"] == fe.SERIAL
          and w.p.conf["password"] == f.code, w.p.conf)
    check("no web page: no Web UI button", c._no_web_page())
    page = await (await w.client.get(f"/p/{w.p.id}/")).text()
    r = await (await w.client.get("/api/printers")).text()
    check("the access code isn't on a page", f.code not in page + r)
    await parts.pause(.5)
    units = c.printer.mmu_units(c._status)
    check("the Canvas: four slots, the one in use, an empty one",
          len(units) == 1 and units[0]["type"] == "canvas"
          and [s["status"] for s in units[0]["slots"]]
          == ["ready", "loaded", "ready", "empty"]
          and units[0]["slots"][1]["label"] == "Canvas slot 2", units)
    await f.begin()
    await f.printing(1)
    check("started, with the picture of the model",
          await told("started") and TOLD[0][3], TOLD)
    await f.printing(20)
    await parts.pause(1.)
    ps = c._status["print_stats"]
    check("the number of layers from the file's details; time left",
          ps["info"] == {"total_layer": 50, "current_layer": 20}
          and c.printer._left == 2160, (ps, c.printer._left))
    del TOLD[:]
    await f.complete()
    check("complete, once, though its name goes in the same message",
          await told("complete") and "benchy" in TOLD[0][2], TOLD)
    await parts.pause(1.)
    del TOLD[:]
    await f.begin("two.gcode")
    await f.printing(4)
    await told("started")
    del TOLD[:]
    await f.complete(said=False)
    check("a complete that wasn't said: told by the printer's list",
          await told("complete"), TOLD)
    await parts.pause(1.)
    del TOLD[:]
    await f.begin("three.gcode")
    await f.printing(4)
    await told("started")
    del TOLD[:]
    await f.cancel()
    check("cancelled", await told("cancelled"), TOLD)
    gaps = [b - a for a, b in zip(f.at, f.at[1:])]
    check("never two requests at once", min(gaps) >= .09, min(gaps))


@world(fe.Centauri2)
async def test_cc2_pauses(w):
    """Centauri Carbon 2: pauses and why, error codes"""
    f = w.fake
    await f.begin()
    await f.printing(5)
    await told("started")
    del TOLD[:]
    await f.pause()
    check("paused by a person", await told("paused")
          and "Why" not in TOLD[0][2], TOLD)
    await f.resume()
    await told("paused", "resumed")
    for with_it in (True, False):
        del TOLD[:]
        await f.printing(6)
        await f.pause(109, with_it)
        check("a runout" + ("" if with_it else
                            ", its code just after the pause"),
              await told("paused") and "Filament ran out" in TOLD[0][2],
              TOLD)
        await f.resume()
        await told("paused", "resumed")
    del TOLD[:]
    await f.printing(7)
    await f.pause(1243)
    check("a clog: told once, with its code and Elegoo's words for it in "
          "ours", await told("error") and "1243" in TOLD[0][2]
          and "clogged" in TOLD[0][2], TOLD)
    await f.resume()
    await wait_for(lambda: "resumed" in events())
    del TOLD[:]
    await f.printing(8)
    f.push({"exception_status": [1211]})
    ok = await wait_for(lambda: TOLD, 6)
    check("a runout the print goes on after (the Canvas takes another "
          "spool): a warning", ok and events() == ["warning"], TOLD)
    f.push({"exception_status": []})
    del TOLD[:]
    f.push({"exception_status": [701]})
    check("an error with the print going on",
          await told("error") and "701" in TOLD[0][2], TOLD)
    del TOLD[:]
    f.push({"exception_status": [701, 9876]})
    check("a code nobody has described: its number",
          await told("error") and "9876" in TOLD[0][2], TOLD)
    del TOLD[:]
    f.push({"exception_status": []})
    await f.pause()
    await told("paused")
    del TOLD[:]
    await f.cancel()
    check("cancelled while paused: not told as resumed first",
          await told("cancelled"), TOLD)


@world(fe.Centauri2)
async def test_cc2_away(w):
    """Centauri Carbon 2: Pushraker restarts, drops, a power cut, no place"""
    f = w.fake

    async def nothing():
        pass
    f.push({"exception_status": [2002]})
    await f.begin()
    await f.printing(10)
    await wait_for(lambda: "started" in events())
    await parts.pause(1.)
    await w.restart(nothing)
    check("restarted in a print, with an error there from before: nothing "
          "told", await told(), TOLD)
    await w.drop()
    check("a drop: nothing told", await told(), TOLD)
    await w.restart(lambda: f.pause(109))
    check("paused by a runout meanwhile", await told("paused")
          and "ran out" in TOLD[0][2], TOLD)
    await w.restart(f.resume)
    check("resumed meanwhile", await told("resumed"), TOLD)
    await w.restart(f.complete)
    check("complete meanwhile, and the printer shows nothing of it",
          await told("complete"), TOLD)
    await w.restart(nothing)
    check("...not again", await told(), TOLD)
    del TOLD[:]
    await f.begin("two.gcode")
    await f.printing(4)
    await told("started")
    del TOLD[:]
    await f.power_cut()
    await parts.pause(1.)
    await f.broker.start()
    await wait_for(w.p.client.connected.is_set, 20)
    check("a power cut: how it ended isn't known, nothing told",
          await told(), TOLD)
    f.others = f.MOST
    await f.drop()
    cl = w.p.client
    check("no place left at the printer: said in words",
          await wait_for(lambda: "too many programs" in cl.last_error, 10),
          cl.last_error)
    f.others = 0
    check("...connected once there is one",
          await wait_for(cl.connected.is_set, 15), cl.last_error)
    f.broker.password = "other"
    await f.drop()
    check("the access code changed: said in words",
          await wait_for(lambda: "refused the access code" in cl.last_error,
                         10), cl.last_error)
    n = len(f.broker.logins)
    f.lan = 0
    check("...LAN Only mode off: what to do",
          await wait_for(lambda: "LAN Only" in cl.last_error, 10),
          cl.last_error)
    f.lan, f.broker.password = 1, f.code
    f.serial = "F01OTHER0000001"
    await parts.pause(1.5)
    n = len(f.broker.logins)
    await parts.pause(3.)
    check("another printer at its address: the access code never goes "
          "there", len(f.broker.logins) <= n + 1
          and not cl.connected.is_set() and w.p.other(),
          (cl.last_error, f.broker.logins[n:]))
    import importlib
    diag = importlib.import_module(
        type(cl).__module__.rsplit(".", 1)[0] + ".diagnostics")
    diag.RECORD = 1.
    loop = asyncio.get_running_loop()

    async def in_thread(fn, *a):
        return await loop.run_in_executor(None, fn, *a)
    _n, data = await diag.collect(cl, {}, "0.5", "Centauri", in_thread)
    z = zipfile.ZipFile(io.BytesIO(data))
    every = "\n".join(z.read(n).decode() for n in z.namelist())
    seen = [x for x in (f.code, fe.SERIAL, "192.168.1.78", "AA:BB:CC",
                        "Anna's") if x in every]
    check("diagnostics without a connection: made all the same, says so, "
          "nothing private", "wasn't connected" in every and not seen, seen)


@world(fe.CentauriCarbon)
async def test_cc_board(w):
    """Centauri Carbon: nothing is sent without its own board id"""
    f, cl = w.fake, w.p.client
    check("what it says by itself isn't asked for", 1 not in f.asked,
          f.asked)
    await f.begin()
    await f.printing(3)
    await told("started")
    await f.pause()
    await told("started", "paused")
    await w.drop()
    check("paused, it doesn't say who it is: asked by the id it had",
          cl.connected.is_set() and not f.crashed and 1 in f.asked, f.asked)
    # -- its id isn't known, and it doesn't say it --
    f.silent = f.mute = True
    had = cl.serial
    cl.serial = ""
    await f.drop()
    ok = await wait_for(lambda: "serial number" in cl.last_error, 10)
    n = len(f.asked)
    await parts.pause(2.)
    check("...not known at all: said in words, and only what it is was asked",
          ok and set(f.asked[n:]) == {1} and not cl.connected.is_set()
          and not f.crashed, (cl.last_error, f.asked[n:]))
    f.mute = False
    check("...asked as its own web page asks, with an empty id: connected",
          await wait_for(cl.connected.is_set, 15) and cl.serial == had
          and not f.crashed, cl.last_error)
    f.mute, cl.serial = True, ""
    await f.drop()
    await wait_for(lambda: "serial number" in cl.last_error, 10)
    await f.answer_udp()
    w.m["sdcp"].FIND_PORT = f.udp_port
    check("...asked over UDP, connected", await wait_for(
        cl.connected.is_set, 15) and cl.serial == had, cl.last_error)
    # -- a record it doesn't answer --
    w.m["sdcp"].ASK_TIMEOUT = .5
    try:
        f.silent, f.no_records = False, True
        await f.resume()
        n = f.asked.count(321)
        for _ in range(3):
            await f.pause()
            await parts.pause(1.)
            await f.resume()
            await parts.pause(.5)
        check("Cmd 321 not answered: not asked again on this connection",
              f.asked.count(321) == n + 1, f.asked.count(321) - n)
        f.no_records = False
        await w.drop()
        await f.pause(45)
        await parts.pause(1.)
        check("...on the next one it is", f.asked.count(321) > n + 1)
    finally:
        w.m["sdcp"].ASK_TIMEOUT = 6.


async def test_scan_asks_nothing():
    """A scan and Test ask a Centauri Carbon only what it is, and only one
    that doesn't say so by itself"""
    print((test_scan_asks_nothing.__doc__ or "").strip())
    import aiohttp
    from pushraker.standalone import scan
    wait = scan.ELEGOO_ANSWER
    old = scan.ELEGOO_PORT, scan.ELEGOO_ASK, scan.ELEGOO_LISTEN, \
        scan.ANNOUNCE_WAIT, scan.PROBERS
    f = fe.CentauriCarbon()
    f.address = "127.0.9.1"
    await f.start()
    try:
        scan.ELEGOO_PORT, scan.ELEGOO_LISTEN = f.port, .6
        scan.ELEGOO_ANSWER = .6
        scan.ELEGOO_ASK = ((9, b"M99999"),)
        scan.ANNOUNCE_WAIT = 0.
        scan.PROBERS = [("elegoo", scan.probe_elegoo)]
        async with aiohttp.ClientSession() as s:
            r = await scan.probe_elegoo(s, "127.0.9.1")
            check("Test: found by what it says by itself", r.get("found")
                  and r["serial"] == fe.BOARD and f.asked == [], (r, f.asked))
            got = await scan.scan(s, "127.0.9.0/30")
            check("a scan too", [x["address"] for x in got] == ["127.0.9.1"]
                  and f.asked == [], (got, f.asked))
            f.silent = True
            r = await scan.probe_elegoo(s, "127.0.9.1")
            check("one that says nothing (1.4.49, idle) is asked what it "
                  "is: found", r.get("found") and r["serial"] == fe.BOARD
                  and f.asked == [1] and not f.crashed, (r, f.asked))
            got = await scan.scan(s, "127.0.9.0/30")
            check("a scan too, by the same question",
                  [x["address"] for x in got] == ["127.0.9.1"]
                  and f.asked == [1, 1] and not f.crashed, (got, f.asked))
            f.mute = True
            r = await scan.probe_elegoo(s, "127.0.9.1")
            check("no answer: not found, nothing else asked",
                  not r.get("found") and f.asked == [1, 1, 1], (r, f.asked))
            f.silent, f.model = False, "Saturn 4 Ultra"
            await f.answer_udp()
            scan.ELEGOO_ASK = ((f.udp_port, b"M99999"),)
            n = f.opened
            got = await scan.scan(s, "127.0.9.0/30")
            r = await scan.probe_elegoo(s, "127.0.9.1")
            check("a resin printer that answered over UDP: not even "
                  "connected to, not offered", got == [] and not
                  r.get("found") and f.opened == n and f.udp_asked,
                  (got, r, f.opened - n))
            check("no connection is left open",
                  await wait_for(lambda: not f.sockets, 3))
    finally:
        scan.ELEGOO_PORT, scan.ELEGOO_ASK, scan.ELEGOO_LISTEN, \
            scan.ANNOUNCE_WAIT, scan.PROBERS = old
        scan.ELEGOO_ANSWER = wait
        await f.close()


@world(fe.Centauri2)
async def test_cc2_forgotten(w):
    """Centauri Carbon 2: the printer forgets the client but goes on sending
    its status"""
    f, cl, cc2 = w.fake, w.p.client, w.m["cc2"]
    old = cc2.PING_EVERY, cc2.QUIET, cc2.ASK_TIMEOUT
    try:
        cc2.PING_EVERY, cc2.QUIET, cc2.ASK_TIMEOUT = .5, 3., .6
        await f.drop()
        await wait_for(lambda: not cl.connected.is_set())
        await wait_for(cl.connected.is_set, 15)
        await f.begin()
        await f.printing(1)
        await told("started")
        del TOLD[:]
        cid, n = cl._cid, len(f.broker.logins)
        f.logged_out.add(cid)
        t0 = time.monotonic()
        while len(f.broker.logins) == n and time.monotonic() - t0 < 12:
            await f.printing(2)
            await parts.pause(.2)
        took = time.monotonic() - t0
        check("noticed though its status keeps coming, and logged in again",
              len(f.broker.logins) > n and took < cc2.QUIET + 2, took)
        check("...by the same name", {x[0] for x in f.broker.logins} == {cid},
              f.broker.logins)
        await wait_for(cl.connected.is_set, 10)
        await parts.pause(1.5)
        f.logged_out.add(cid)
        await parts.pause(1.4)
        await f.complete(said=False)
        check("an end it doesn't say, just then: asked again once "
              "reconnected, and told", await told("complete", wait=15), TOLD)
    finally:
        cc2.PING_EVERY, cc2.QUIET, cc2.ASK_TIMEOUT = old


@world(fe.Centauri2)
async def test_cc2_pace(w):
    """Centauri Carbon 2: what is sent, by the clock (130 s, shortened
    tenfold)"""
    f, cl, cc2 = w.fake, w.p.client, w.m["cc2"]
    old = {k: getattr(cc2, k) for k in ("PING_EVERY", "SPACING",
                                        "CANVAS_EVERY", "WHOLE_EVERY")}
    try:
        cc2.PING_EVERY, cc2.SPACING, cc2.CANVAS_EVERY, cc2.WHOLE_EVERY = \
            1., .2, 6., 6.
        await f.drop()
        await wait_for(lambda: not cl.connected.is_set())
        await wait_for(cl.connected.is_set, 15)
        await f.begin()
        del f.sent_to[:]
        end = time.monotonic() + 13.
        while time.monotonic() < end:
            await f.printing(3)
            await parts.pause(.25)
        at = [t for t, _ in f.sent_to]
        kinds = {k for _, k in f.sent_to}
        close = [c - a for a, c in zip(at, at[2:])]
        check("a PING, the status and the Canvas, never three within twice "
              "the spacing", {"PING", 1002, 2005} <= kinds
              and min(close) >= .38, (min(close), f.sent_to))
    finally:
        for k, v in old.items():
            setattr(cc2, k, v)


@world(fe.Centauri2)
async def test_cc2_code_kept(w):
    """Centauri Carbon 2: the access code only goes to the printer"""
    f, cl = w.fake, w.p.client
    check("its serial number is kept once it let us in",
          w.p.conf["identity"] == {"serial": fe.SERIAL}, w.p.conf)
    f.udp.close()
    n = len(f.broker.logins)
    await f.drop()
    await wait_for(lambda: not cl.connected.is_set())
    await parts.pause(5.)
    check("something at its address that doesn't say which printer it is: "
          "no login", len(f.broker.logins) == n
          and not cl.connected.is_set(), f.broker.logins[n:])
    f.udp_port = w.m["cc2"].FIND_PORT
    f.udp = await fe.udp_server(f, f.udp_port, lambda d: json.dumps({
        "id": 0, "result": {"machine_model": f.model, "sn": f.serial,
                            "lan_status": 1}}).encode())
    check("...connected once it does", await wait_for(
        cl.connected.is_set, 20), cl.last_error)


async def test_cc2_unproved():
    """A serial number from before the login isn't kept"""
    print((test_cc2_unproved.__doc__ or "").strip())
    m = connector()
    quicker(m)

    class Identity:
        known, kept = {}, []

        def serial_other(self, *_a):
            return False

        def serial_good(self, s):
            self.kept.append(s)
    f = fe.Centauri2()
    await f.start()
    m["cc2"].PORT, m["cc2"].FIND_PORT = f.port, f.udp_port
    cl = m["cc2"].Cc2Client("elegoo2://127.0.0.1", session=object(),
                            password="wrong")
    cl.identity = Identity()
    cl.start()
    await wait_for(lambda: "refused" in cl.last_error, 10)
    check("the login refused: not kept", cl.last_error
          and Identity.kept == [], (cl.last_error, Identity.kept))
    await cl.close()
    await f.close()


async def test_memory():
    """What a hostile printer sends doesn't fill the memory"""
    print((test_memory.__doc__ or "").strip())
    import tracemalloc
    m = connector()
    big = "x" * (1 << 20)
    tracemalloc.start()

    def held(name, fn):
        before = tracemalloc.get_traced_memory()[0]
        c = fn()
        mb = (tracemalloc.get_traced_memory()[0] - before) / 2 ** 20
        check(f"{name}: {mb:.0f} MB", mb < 30, mb)
        return c

    def sdcp(make):
        def run():
            c = m["sdcp"].SdcpClient("elegoo://127.0.0.1", session=object())
            for i in range(400):
                c._message(json.dumps(make(i)))
            return c
        return run
    held("400 messages of 1 MB", sdcp(lambda i: {"n": i, "pad": big}))
    held("400 of 60 KB", sdcp(lambda i: {"n": i, "pad": big[:60000]}))
    c = held("400 statuses, each with a new name", sdcp(lambda i: {
        "Status": {"CurrentStatus": [i], f"k{i}": big[:200000]}}))
    check("...and what was there before is still read",
          c.raw["CurrentStatus"] == [0] and len(c._looks._waiting) <= 50)

    def cc2():
        c = m["cc2"].Cc2Client("elegoo2://127.0.0.1", session=object(),
                               username=fe.SERIAL, password="1234")
        top = f"elegoo/{fe.SERIAL}/"
        c._message(top + "x/api_response", {"id": 1, "method": 1002,
                   "result": {"machine_status": {"status": 1}}}, 90)
        for i in range(400):
            d = {"id": i, "method": 6000, "result": {f"k{i}": big[:200000]}}
            c._message(top + "api_status", d, 200040)
            c._message(top + "x/api_response", {
                "id": 9, "method": 1001, "result": {"pad": big + str(i)}},
                len(big))
        return c
    held("Centauri Carbon 2: the same", cc2)
    tracemalloc.stop()


async def test_kept_messages():
    """What a diagnostics file is wanted for stays in `recent`"""
    print((test_kept_messages.__doc__ or "").strip())
    m = connector()
    c = m["cc2"].Cc2Client("elegoo2://127.0.0.1", session=object(),
                           username=fe.SERIAL, password="1234")
    top = f"elegoo/{fe.SERIAL}/"

    def whole(i, sub):
        c._message(top + "x/api_response", {
            "id": i, "method": 1002, "result": {
                "extruder": {"temperature": 200 + i % 7},
                "machine_status": {"status": 2, "sub_status": sub},
                "print_status": {"uuid": "t", "print_duration": i}}}, 200)
        c._message(top + "x/api_response", {
            "id": i, "method": 2005, "result": {"canvas_info": {}}}, 50)
    whole(0, 1405)
    whole(1, 2502)
    for i in range(1000):
        whole(i, 2075)
    subs = [x["msg"]["result"]["machine_status"]["sub_status"]
            for x in c.recent if x["msg"]["method"] == 1002]
    check("a day of whole statuses: the start and the pause are still there",
          subs == [1405, 2502, 2075] and len(c.recent) == 4, len(c.recent))
    c = m["sdcp"].SdcpClient("elegoo://127.0.0.1", session=object())
    for i in range(1000):
        c._message(json.dumps({"Id": str(i), "Data": {
            "Cmd": 0, "Data": {"Ack": 0}, "RequestID": str(i)}}))
    check("...nor does a Centauri Carbon's \"asked\" count",
          len(c.recent) == 0, len(c.recent))
    looks = m["base"].Looks()
    for i, state in enumerate((1, 1, 1, 9, 0, 0)):
        looks.put(state, json.dumps({"n": i}))
    got = [(await looks.get())["n"] for _ in range(3)]
    check("statuses that wait: every state in order, the newest of each",
          got == [2, 3, 5] and not looks._waiting, got)


async def test_dropped_at_once():
    """A printer that lets Pushraker in and drops it at once"""
    print((test_dropped_at_once.__doc__ or "").strip())
    m = connector()
    base = m["base"]
    waits, real = [], asyncio.sleep

    class Client(base.ElegooBase):
        async def _connect(self):
            pass

        async def _watch(self):
            raise base.RpcError("gone")

        async def _hang_up(self):
            if len(waits) > 6:
                self._closing = True

    async def sleep(s, *a):
        waits.append(s)
        await real(0)
    old, base.RECONNECT_MAX = base.RECONNECT_MAX, 30.
    asyncio.sleep = sleep
    try:
        await Client("elegoo://127.0.0.1", session=object())._run()
        check("is asked less and less often", waits[:6] ==
              [1., 2., 4., 8., 16., 30.], waits)
        del waits[:]
        base.STEADY, steady = 0., base.STEADY
        await Client("elegoo://127.0.0.1", session=object())._run()
        check("...one that held for a while: soon again",
              set(waits) == {1.}, waits)
        base.STEADY = steady
    finally:
        asyncio.sleep, base.RECONNECT_MAX = real, old


@world(fe.CentauriCarbon)
async def test_cc_details(w):
    """What is known of a print that Pushraker didn't see begin"""
    f, base = w.fake, w.m["base"]

    async def nothing():
        pass

    async def late():
        await f.begin("/local/late.gcode")
        await f.printing(25)
    steady, base.SEEN = base.SEEN, .1
    try:
        await w.drop(late)
        ok = await wait_for(lambda: TOLD, 10)
        job = w.p.client.job
        check("begun half an hour ago, while the printer couldn't be "
              "reached: how long ago is told", ok and events() == ["started"]
              and "30m ago" in TOLD[0][2]
              and abs(time.time() - job.start - 1800) < 30,
              (TOLD, time.time() - job.start))
    finally:
        base.SEEN = steady
    await wait_for(lambda: w.p.client.job.thumb)
    await w.restart(nothing)
    await wait_for(lambda: w.p.client.job.thumb, 10)
    job = w.p.client.job
    check("after a restart: the model's picture and the slicer's time are "
          "asked for again", job.thumb == fe.PNG
          and job.meta["estimated_time"] == 3600, job.meta)
    check("...nothing told", await told(), TOLD)


@world(fe.Centauri2)
async def test_cc2_details(w):
    """Centauri Carbon 2: a restart in a pause; UDP that is blocked"""
    f = w.fake

    async def nothing():
        pass
    await f.begin()
    await f.printing(5)
    await told("started")
    await f.pause(1243)
    await wait_for(lambda: "error" in events())
    await parts.pause(1.)
    await w.restart(nothing)
    why = w.c.printer.pause_reason(w.c._status)
    check("why it paused is still known", why and "clogged" in why[0], why)
    check("...and not told again", await told(), TOLD)
    cl = w.p.client
    f.udp.close()
    await f.drop()
    check("it doesn't say which one it is: said so, not \"no answer\"",
          await wait_for(lambda: "didn't say which one" in cl.last_error,
                         12), cl.last_error)
    await f.broker.stop()
    check("...off: no answer", await wait_for(
        lambda: "no answer" in cl.last_error, 12), cl.last_error)


async def test_adding():
    """What the add-printer form asks and gets"""
    # A Centauri Carbon 2's camera is where a camera server is looked for
    from pushraker import discover
    f = fe.Centauri2()
    f.address = "127.0.9.7"
    await f.start()
    t0 = time.monotonic()
    got = await asyncio.get_running_loop().run_in_executor(
        None, discover.probe, f"http://127.0.9.7:{f.camera_port}/snapshot")
    check("a video stream isn't a camera server's picture, and isn't read "
          "for ever", got is False and time.monotonic() - t0 < 2
          and await wait_for(lambda: f.camera_open == 0, 3),
          (got, time.monotonic() - t0, f.camera_open))
    await f.close()
    print("adding: the test, a missing code, a printer that is off")
    for make in (fe.CentauriCarbon, fe.Centauri2):
        with tempfile.TemporaryDirectory() as data:
            w = World(data, make())
            try:
                await w.open()
                r = await (await w.client.post("/api/probe", json={
                    "address": "127.0.0.1"})).json()
                check("Test: the model, the harness, the way",
                      r.get("found") and r.get("kind") == "elegoo"
                      and r["model"] == w.p.component.printer.model()
                      and r["harness"] == w.p.component.printer.key
                      and r["way"] == w.p.way(), r)
                r = await w.client.post(f"/api/printers/{w.p.id}/address",
                                        json={"address": "127.0.0.1"})
                check("its address set again to where it is",
                      r.status == 200, await r.text())
                if w.cc2:
                    r = await w.client.post("/api/printers", json={
                        "kind": "elegoo", "way": "cc2", "name": "B",
                        "address": "127.0.0.2"})
                    check("a Centauri Carbon 2 needs its access code",
                          r.status == 400 and "access code" in
                          await r.text())
                j = await w.add(name="Off", address="127.0.0.3",
                                harness="elegoo_centauri"
                                if not w.cc2 else "elegoo_centauri2")
                conf = next(c for c in w.host.conf["printers"]
                            if c["name"] == "Off")
                check("one that is off is added as its harness says, and "
                      "waits", j.get("done") and not j.get("error")
                      and conf["url"] == ("elegoo2" if w.cc2 else "elegoo")
                      + "://127.0.0.3", (j, conf))
            finally:
                await w.close()


async def light_test(w, make_state, refuse):
    """Turn on light for pictures, on either way. `make_state`(on): the
    light as the printer has it, set and told; `refuse`(how): 0 it does it,
    None no answer, another number refused."""
    from pushraker import lights
    f, c, cl = w.fake, w.c, w.p.client
    lights.EXPOSURE, lights.LINGER = .2, .3
    lights.LATE_EVERY, w.m["base"].LIGHT_STALE = .2, .3
    w.m["sdcp"].LIGHT_TIMEOUT = w.m["cc2"].LIGHT_TIMEOUT = .5
    seen = []

    def shot(*_a, **_k):
        seen.append(cl._light_now())
        return None, "none"
    c.printer.snapshot = shot

    async def picture(on=True):
        c.settings = dict(c.settings, picture_light=on)
        t = time.monotonic()
        await c._fetch_snapshot(url="printer:camera")
        return time.monotonic() - t

    async def later():
        await wait_for(lambda: c._light._rec is None, 4)
        await parts.pause(1.)
    await make_state(0)
    await wait_for(lambda: cl._light_now() is False)
    check("the setting is there", c.printer.light() == "elegoo_light"
          and (await c._env()).picture_light, c.printer.light())
    await picture(False)
    await parts.pause(.5)
    check("at No: no command", f.light_asked == [])
    await picture()
    await later()
    check("on, the picture, off", seen[-1] is True
          and f.light_asked == [1, 0] and cl._light_now() is False,
          (seen, f.light_asked))
    f.light_asked.clear()
    await make_state(1)
    await wait_for(lambda: cl._light_now() is True)
    await picture()
    await later()
    check("on already: left alone", f.light_asked == [], f.light_asked)
    await make_state(0)
    await wait_for(lambda: cl._light_now() is False)
    refuse(7)
    took = await picture()
    await later()
    check("refused: the picture without it", f.light_asked == [1]
          and seen[-1] is False and took < 1., (f.light_asked, took))
    refuse(None)
    f.light_asked.clear()
    took = await picture()
    again = await picture()
    check("no answer: in time, and the next picture doesn't ask again",
          took < 1.5 and again < .3 and f.light_asked.count(1) == 1,
          (took, again, f.light_asked))
    refuse(0)
    await later()
    check("nothing else was sent, and it goes on", not f.crashed
          and cl.connected.is_set())


@world(fe.CentauriCarbon)
async def test_light(w):
    """Centauri Carbon: its light for pictures"""
    async def state(on):
        await w.fake.push(LightStatus={"SecondLight": on,
                                       "RgbLight": [0, 0, 0]})

    def refuse(how):
        w.fake.light_ack = how
    await light_test(w, state, refuse)


@world(fe.CentauriCarbon)
async def test_light_first(w):
    """Centauri Carbon: the light's first command with a firmware"""
    from pushraker import lights
    f, c, cl = w.fake, w.c, w.p.client
    lights.EXPOSURE, lights.LINGER = .05, .1

    async def picture():
        f.light_asked.clear()
        await f.push(LightStatus={"SecondLight": 0, "RgbLight": [0, 0, 0]})
        await wait_for(lambda: cl._light_now() is False)
        c.settings = dict(c.settings, picture_light=True)
        await c._fetch_snapshot(url="printer:camera")
        await wait_for(lambda: c._light._rec is None, 4)
        await parts.pause(.4)
        return [bool(x) for x in f.light_asked]
    await f.begin()
    await f.printing(5)
    await parts.pause(.8)
    check("in a print: not sent", await picture() == [])
    await f.complete()
    await f.push(0, {"Status": 0})
    await parts.pause(1.2)
    check("nothing prints: sent", await picture() == [True, False])
    await f.begin()
    await f.printing(5)
    await parts.pause(.8)
    check("...then in prints too", await picture() == [True, False])
    cl._light_known = None
    check("...also after a restart of Pushraker",
          await picture() == [True, False])
    cl.firmware = "V9.9.9"
    check("another firmware: not in a print again", await picture() == [])


@world(lambda: fe.CentauriCarbon(pushes=False))
async def test_light_first_time_as_a_print_begins(w):
    """Centauri Carbon: a print begins while the light is asked after, for
    the first command with this firmware"""
    f, cl = w.fake, w.p.client
    w.m["sdcp"].POLL = w.m["sdcp"].POLL_IDLE = 30.
    f.status["LightStatus"]["SecondLight"] = 0
    cl._light_known = ""
    asked = f._asked

    async def begins(ws, d):
        if d["Data"]["Cmd"] == 0:
            f.status["CurrentStatus"] = [1]
            f.status["PrintInfo"].update(Status=13, Filename="cube.gcode",
                                         TaskId="t-first")
        await asked(ws, d)
    await parts.pause(.5)     # (what it heard of the light is old)
    f._asked = begins
    try:
        await cl.set_light("", [(0., 0., 0., 1.)])
        said = ""
    except cl.call.__globals__["RpcError"] as e:
        said = str(e)
    f._asked = asked
    check("no command into the print", "not tried" in said
          and f.light_asked == [], (said, f.light_asked))
    cl.connected.clear()
    f.status["CurrentStatus"] = [0]
    try:
        await cl.set_light("", [(0., 0., 0., 1.)])
        said = ""
    except cl.call.__globals__["RpcError"] as e:
        said = str(e)
    cl.connected.set()
    check("nor while what it knows is from before a drop", "not tried"
          in said and f.light_asked == [], (said, f.light_asked))


@world(lambda: fe.CentauriCarbon(pushes=False))
async def test_light_toggles(w):
    """Centauri Carbon 1.1.46: the light's command switches over, whatever
    value is sent"""
    from pushraker import lights
    f, c = w.fake, w.c
    lights.EXPOSURE, lights.LINGER = .2, .6
    w.m["sdcp"].POLL = w.m["sdcp"].POLL_IDLE = 30.
    f.light_toggles = True
    light = f.status["LightStatus"]
    light["SecondLight"] = 0
    seen = []

    def shot(*_a, **_k):
        seen.append(f.status["LightStatus"]["SecondLight"])
        return None, "none"
    c.printer.snapshot = shot
    c.settings = dict(c.settings, picture_light=True)

    async def later():
        await wait_for(lambda: c._light._rec is None, 6)
        await parts.pause(.5)
    # (what Pushraker heard last is old: it was on then)
    await c._fetch_snapshot(url="printer:camera")
    await later()
    check("off, though last heard of as on: on for the picture, then off",
          seen == [1] and f.light_asked == [True, False]
          and not f.status["LightStatus"]["SecondLight"],
          (seen, f.light_asked, f.status["LightStatus"]))
    f.light_asked.clear()
    await c._fetch_snapshot(url="printer:camera")
    f.status["LightStatus"]["SecondLight"] = 0
    await later()
    check("switched off at the printer meanwhile: it stays off",
          f.light_asked == [True]
          and not f.status["LightStatus"]["SecondLight"], f.light_asked)
    f.light_asked.clear()
    f.status["LightStatus"]["SecondLight"] = 1
    await c._fetch_snapshot(url="printer:camera")
    await later()
    check("switched on at the printer a moment ago: left on",
          f.light_asked == [] and f.status["LightStatus"]["SecondLight"],
          f.light_asked)
    w.m["sdcp"].LIGHT_TIMEOUT = .5
    cl = w.p.client
    asked = f._asked

    async def deaf(ws, d):
        if d["Data"]["Cmd"] != 0:
            await asked(ws, d)
    f._asked = deaf
    await parts.pause(.5)
    try:
        await cl.set_light("", [(0., 0., 0., 0.)])
        said = ""
    except cl.call.__globals__["RpcError"] as e:
        said = str(e)
    f._asked = asked
    check("it doesn't say how the light is: no command", said
          and f.light_asked == [], (said, f.light_asked))


@world(fe.CentauriCarbon)
async def test_camera_off(w):
    """Centauri Carbon: its camera is off (after a power cycle, or closed on
    its web page)"""
    f, cl = w.fake, w.p.client
    w.m["camera"].WAKE_AFTER = .5
    loop = asyncio.get_running_loop()

    async def picture():
        t = time.monotonic()
        jpg, why = await loop.run_in_executor(
            None, w.c.printer.snapshot, "camera", {})
        return jpg == fe.JPG, why, time.monotonic() - t
    ok, why, _t = await picture()
    check("on: not asked for", ok and f.camera_asked == 0, why)
    for n in (1, 2):
        f.camera_off, total = True, f.camera_total
        ok, why, took = await picture()
        check("off: switched on once, and the picture comes, on one "
              "connection", ok and f.camera_asked == n and took < 2.
              and f.camera_total == total + 1, (why, f.camera_asked, took))
    # -- it can't be switched on --
    w.m["camera"].TIMEOUT = 1.5
    w.m["camera"].frames.__defaults__ = (1.5, None)
    f.camera_off, f.camera_ack = True, 1
    n = f.camera_asked
    for _ in range(2):
        ok, why, took = await picture()
    check("refused: no later than before, and not asked for each picture",
          not ok and "no picture" in why and took < 2.5
          and f.camera_asked == n + 1, (why, took, f.camera_asked - n))
    f.camera_ack, cl._camera_asked = 0, float("-inf")
    # -- the live view --
    w.c.settings["live_camera"] = "bridge"
    r = await w.client.get(f"/p/{w.p.id}/live.mjpeg")
    got, end = b"", time.monotonic() + 5
    while fe.JPG not in got and time.monotonic() < end:
        got += await asyncio.wait_for(r.content.read(4096), 5)
    check("the live view switches it on too", fe.JPG in got
          and f.camera_asked == n + 2, (got[:60], f.camera_asked - n))
    r.close()
    check("nothing else was sent", not f.crashed, f.asked)


@world(fe.Centauri2)
async def test_cc2_held(w):
    """Centauri Carbon 2: after a drop it says "already registered" to the
    name it knows"""
    f, cl = w.fake, w.p.client
    await f.begin()
    await f.printing(3)
    await told("started")
    f.holds, name, t = True, cl._cid, time.monotonic()
    await w.drop()
    check("connected again at once, under its name", cl.connected.is_set()
          and cl._cid == name and time.monotonic() - t < 5
          and "refused" not in cl.last_error,
          (cl.last_error, time.monotonic() - t))
    check("...nothing told", await told("started"), TOLD)
    del TOLD[:]
    # -- an error that comes during the drop --
    await f.drop()
    await wait_for(lambda: not cl.connected.is_set(), 10)
    f.push({"exception_status": [2002]})
    await wait_for(cl.connected.is_set, 20)
    check("an error from during the drop is told, once",
          await told("warning"), TOLD)
    del TOLD[:]
    await w.drop()
    check("...not again after the next one", await told(), TOLD)
    await f.drop()
    await wait_for(lambda: not cl.connected.is_set(), 10)
    await f.pause(1243)
    await wait_for(cl.connected.is_set, 20)
    await told("paused")
    await parts.pause(3.)
    check("a pause by an error from during the drop: told once, with it",
          events() == ["paused"] and "clog" in str(TOLD[0]), TOLD)
    # -- it answers nobody under that name --
    w.m["cc2"].ASK_TIMEOUT = 1.
    try:
        f.deaf.add(name)
        await f.drop()
        await wait_for(lambda: not cl.connected.is_set(), 10)
        check("no answer under the old name: a new one",
              await wait_for(cl.connected.is_set, 20) and cl._cid != name,
              (cl.last_error, cl._cid))
    finally:
        w.m["cc2"].ASK_TIMEOUT = 10.


@world(fe.Centauri2)
async def test_cc2_name_taken(w):
    """Centauri Carbon 2: "already registered" under a name never asked
    under before is another program's place: a new name, not theirs"""
    f, cl = w.fake, w.p.client
    await f.begin()
    await wait_for(cl.connected.is_set, 20)
    cl._cid = "1_PC_0001"
    f.held.add("1_PC_0001")
    await f.drop()
    await wait_for(lambda: not cl.connected.is_set(), 10)
    check("another program's name is left to it",
          await wait_for(cl.connected.is_set, 30)
          and cl._cid != "1_PC_0001", (cl.last_error, cl._cid))


@world(fe.Centauri2)
async def test_light2(w):
    """Centauri Carbon 2: its light for pictures"""
    async def state(on):
        w.fake.push(led={"status": on})

    def refuse(how):
        w.fake.light_error = how
    await light_test(w, state, refuse)


class Sent:
    """What a Centauri Carbon 2 is asked, and when; it answers nothing."""

    def __init__(self):
        self.sent, self.t0 = [], time.monotonic()

    def publish(self, _topic, text):
        self.sent.append((round(time.monotonic() - self.t0, 1),
                          json.loads(text).get("method")))


def cc2_alone(m):
    cl = m["cc2"].Cc2Client("elegoo2://192.0.2.1", username="SN12345678",
                            password="x")
    cl._mqtt = Sent()
    cl.connected.set()
    cl._light_says(0)
    return cl


async def test_light2_ahead():
    """Centauri Carbon 2: the light doesn't wait behind a print's details"""
    m = connector()
    cc2, base = m["cc2"], m["base"]
    was = cc2.SPACING, cc2.ASK_TIMEOUT, cc2.LIGHT_TIMEOUT, cc2.LIGHT_TURN
    cc2.SPACING, cc2.ASK_TIMEOUT, cc2.LIGHT_TIMEOUT = .2, 3., .3
    cc2.LIGHT_TURN = .5
    try:
        cl = cc2_alone(m)
        job = base.Job(base.Seen(file="cube.gcode", task="u1"))
        details = asyncio.ensure_future(cl._file_details(job))
        await asyncio.sleep(.05)        # (as a print begins)
        t, how = time.monotonic(), ""
        try:
            await cl.set_light("", [(0., 0., 0., 1.)])
        except Exception as e:
            how = type(e).__name__
        took = time.monotonic() - t
        check("sent while the details are waited for",
              [x[1] for x in cl._mqtt.sent] == [cc2.FILE_DETAIL,
                                                 cc2.SET_LIGHT]
              and took < 1., (cl._mqtt.sent, took))
        check("...no answer: a TimeoutError", how == "TimeoutError", how)
        # -- its turn doesn't come: not sent late --
        del cl._mqtt.sent[:]
        cc2.SPACING = 2.
        cl._sent_at = time.monotonic()
        t, how = time.monotonic(), None
        try:
            await cl.set_light("", [(0., 0., 0., 1.)])
        except Exception as e:
            how = e
        await parts.pause(.3)
        check("no turn in time: given up, nothing sent after it",
              isinstance(how, base.RpcError) and cl._mqtt.sent == []
              and time.monotonic() - t < 1.5, (how, cl._mqtt.sent))
        details.cancel()
        await asyncio.wait([details])
    finally:
        cc2.SPACING, cc2.ASK_TIMEOUT, cc2.LIGHT_TIMEOUT, cc2.LIGHT_TURN = was


async def test_cancelled_as_it_hangs_up():
    """Centauri: a task stopped while the connection goes stays stopped"""
    m = connector()
    cc2, base = m["cc2"], m["base"]
    was = cc2.SPACING
    cc2.SPACING = 0.
    try:
        cl = cc2_alone(m)
        job = base.Job(base.Seen(file="cube.gcode", task="u1"))
        t = asyncio.ensure_future(cl._file_details(job))
        await asyncio.sleep(.05)
        t.cancel()                      # (close(), a timeout)
        await cl._hang_up()
        await asyncio.wait([t], timeout=3.)
        check("Centauri Carbon 2: cancelled", t.done() and t.cancelled(), t)
        # hung up alone: no answer, and it goes on
        cl = cc2_alone(m)
        t = asyncio.ensure_future(cl._ask(cc2.STATUS))
        await asyncio.sleep(.05)
        await cl._hang_up()
        await asyncio.wait([t], timeout=3.)
        check("...hung up only: no answer",
              t.done() and not t.cancelled() and t.result() is None, t)
        # the same of the other Centauris' way
        f = asyncio.get_running_loop().create_future()
        t = asyncio.ensure_future(base.answer(f, 5.))
        await asyncio.sleep(0)
        t.cancel()
        f.cancel()
        await asyncio.wait([t], timeout=3.)
        check("Centauri Carbon: cancelled", t.cancelled(), t)
        f = asyncio.get_running_loop().create_future()
        t = asyncio.ensure_future(base.answer(f, 5.))
        await asyncio.sleep(0)
        f.cancel()
        await asyncio.wait([t], timeout=3.)
        check("...hung up only: HungUp, a TimeoutError",
              isinstance(t.exception(), base.HungUp)
              and isinstance(t.exception(), asyncio.TimeoutError), t)
    finally:
        cc2.SPACING = was


@world(lambda: without_light(fe.CentauriCarbon()))
async def test_no_light(w):
    """Centauri: a printer that reports no light"""
    check("no setting", w.c.printer.light() == "")
    w.c.settings = dict(w.c.settings, picture_light=True)
    await w.c._fetch_snapshot(url="printer:camera")
    check("nothing sent", w.fake.light_asked == [])


def without_light(f):
    del f.status["LightStatus"]
    return f


def main():
    logging.disable(0 if os.environ.get("ELEGOO_LOG") else logging.CRITICAL)
    if os.environ.get("ELEGOO_LOG"):
        logging.basicConfig(level=logging.INFO)
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_")]
    for name, fn in tests:
        if not parts.wanted(name):
            continue
        r = fn()
        if asyncio.iscoroutine(r):
            asyncio.run(r)
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)


if __name__ == "__main__":
    main()
