#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Marlin connector (harnesses/marlin/) and its generic harness,
standalone as it runs (host, connector, component), against

  - a stand-in OctoPrint that replays what real ones (1.11.8 and 2.0.3)
    sent while they ran whole prints on a real Marlin 2.1 compiled for a
    computer (tests/fixtures/octoprint-*.jsonl: complete, M600, M0, a
    filament runout, cancelled, paused, a heater out of control, the cable
    pulled), faster than they were.

Only the last step of a send is replaced (test_restarts.py's).

  python3 tests/test_marlin.py [test_name ...]     (needs tornado)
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
import test_standalone as ts  # noqa: E402
import test_restarts as tr  # noqa: E402

check, wait_for, SENT, told, rids = \
    ts.check, ts.wait_for, tr.SENT, tr.told, tr.rids
KEY = "OCTOKEYOCTOKEYOCTOKEYOCTOKEY1234"
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 500


def scenes(version):
    out, now = {}, []
    with open(os.path.join(HERE, "fixtures", f"octoprint-{version}.jsonl"),
              encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if isinstance(d, dict):
                now = out[d["scene"]] = [d["gcode"]]
            else:
                now.append(d)
    return out


def part(name):
    """A module of the connector."""
    from pushraker import extensions
    return importlib.import_module(
        extensions.REGISTRY.module("marlin").__name__ + "." + name)


class Octo:
    """A stand-in OctoPrint."""

    def __init__(self, version="2.0.3"):
        self.version, self.scenes = version, scenes(version)
        self.socks, self.asked, self.files = [], [], {}
        self.prints = {}        # file: its last print's record
        self.last = None        # the last "current"
        self.mark = None
        self.webcam = {}
        self.settings = {}
        self.redirect = ""
        self.srv = None

    def app(self):
        app = ts.web.Application()
        for path, fn in (
                ("/api/version", self.h_version), ("/api/login", self.h_login),
                ("/api/currentuser", self.h_me),
                ("/api/settings", self.h_settings),
                ("/api/files/local/{name:.+}", self.h_file),
                ("/downloads/files/local/{name:.+}", self.h_download),
                ("/plugin/discovery/discovery.xml", self.h_xml),
                ("/sockjs/websocket", self.h_ws), ("/shot", self.h_shot)):
            app.router.add_route("*", path, fn)
        return app

    async def start(self, port=0):
        self.srv = ts.TestServer(self.app(), port=port)
        await self.srv.start_server()

    async def stop(self):
        for ws in list(self.socks):
            await ws.close()
        await self.srv.close()

    def ok(self, r):
        self.asked.append((r.method, r.path))
        if self.redirect:
            raise ts.web.HTTPFound(self.redirect)
        if r.headers.get("X-Api-Key") != KEY:
            raise ts.web.HTTPForbidden(text="{}")

    async def h_version(self, r):
        self.ok(r)
        return ts.web.json_response({
            "api": "0.1", "server": self.version,
            "text": "OctoPrint " + self.version})

    async def h_login(self, r):
        self.ok(r)
        return ts.web.json_response({"name": "steveexample",
                                     "session": "SESSIONSECRET1"})

    async def h_me(self, r):
        self.ok(r)
        return ts.web.json_response({"name": "steveexample", "permissions": [
            "STATUS", "MONITOR_TERMINAL", "SETTINGS_READ"]})

    async def h_settings(self, r):
        self.ok(r)
        return ts.web.json_response(dict(
            {"webcam": self.webcam, "plugins": {"tuya": {}}},
            **self.settings))

    async def h_file(self, r):
        self.ok(r)
        name = r.match_info["name"]
        if name not in self.files:
            raise ts.web.HTTPNotFound()
        return ts.web.json_response({"name": name, "prints": {
            "last": self.prints.get(name)}})

    async def h_download(self, r):
        self.ok(r)
        return ts.web.Response(body=self.files[r.match_info["name"]])

    async def h_xml(self, r):
        return ts.web.Response(
            text="<root><manufacturer>The OctoPrint Project</manufacturer>"
            "</root>", content_type="application/xml")

    async def h_shot(self, r):
        return ts.web.Response(body=JPEG, content_type="image/jpeg")

    async def h_ws(self, r):
        ws = ts.web.WebSocketResponse()
        await ws.prepare(r)
        first = await ws.receive_json()
        if first.get("auth") != "steveexample:SESSIONSECRET1":
            await ws.close()
            return ws
        await ws.send_json({"connected": {"version": self.version}})
        await ws.send_json({"history": self.stamped(
            self.last or {"state": {"text": "Operational", "flags": {
                "operational": True, "ready": True}},
                "job": {"file": {}}, "progress": {}, "logs": []})})
        self.socks.append(ws)
        async for _m in ws:
            pass
        self.socks.remove(ws)
        return ws

    def stamped(self, cur):
        return dict(cur, serverTime=time.time(), markings=[
            {"type": "print", "label": "Start", "time": self.mark}]
            if self.mark else [])

    async def say(self, msg):
        for ws in list(self.socks):
            await ws.send_json(msg)

    async def play(self, scene, until=None, start=None):
        """A recorded print, about 20 times as fast. `until`, `start`: a
        message (by a test of it) to stop after, or begin after."""
        gcode, *msgs = self.scenes[scene]
        self.files[scene + ".gcode"] = gcode.encode()
        before = 0.
        for t, msg in msgs:
            kind, m = next(iter(msg.items()))
            if start is not None:
                if start(msg):
                    start = None
                continue
            await asyncio.sleep(min(max(0., t - before) / 20., .3))
            before = t
            if kind == "event":
                if m["type"] == "PrintStarted":
                    self.mark = time.time()
                elif m["type"] in ("PrintDone", "PrintFailed"):
                    self.prints[scene + ".gcode"] = {
                        "date": time.time(), "printTime": 60.,
                        "success": m["type"] == "PrintDone"}
                await self.say(msg)
            elif kind in ("current", "history"):
                self.last = dict(m, logs=[], temps=m.get("temps") or [])
                await self.say({"current": self.stamped(m)})
            if until is not None and until(msg):
                return


def printing(pct):
    """A "current" of a print at least that far."""
    return lambda msg: ((msg.get("current") or {}).get("progress")
                        or {}).get("completion", 0) and \
        msg["current"]["progress"]["completion"] >= pct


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
            out = await ts.add_printer(self.client, kind="marlin",
                                       name="Ender", **self.body)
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


async def with_octo(fn, version="2.0.3", prepare=None):
    octo = Octo(version)
    if prepare:
        prepare(octo)
    await octo.start()
    with tempfile.TemporaryDirectory() as data:
        w = World(data, {"address": f"127.0.0.1:{octo.srv.port}",
                         "api_key": KEY})
        await w.start()
        try:
            await fn(octo, w)
        finally:
            if w.client is not None:
                await w.stop()
            await octo.stop()


# ---- through OctoPrint ---------------------------------------------------

async def test_prints():
    """Each recorded print: told once, in order, in the right words."""
    print("Whole prints through OctoPrint")
    for version, scene, want, words in (
            ("2.0.3", "complete", ["started", "complete"], {}),
            ("2.0.3", "m600", ["started", "paused", "resumed", "complete"],
             {1: "filament change"}),
            ("2.0.3", "runout", ["started", "paused", "resumed", "complete"],
             {1: "Filament ran out"}),
            ("2.0.3", "cancel", ["started", "cancelled"], {}),
            ("2.0.3", "kill", ["started", "error"], {1: "The nozzle got "}),
            ("2.0.3", "unplug", ["started", "error"],
             {1: "OctoPrint lost its connection"}),
            ("1.11.8", "kill", ["started", "error"], {1: "The nozzle got "}),
            ("1.11.8", "pause", ["started", "paused", "resumed",
                                 "complete"], {1: "Paused in OctoPrint"}),
            ("1.11.8", "m0", ["started", "paused"], {1: "Insert magnets"})):

        async def run(octo, w):
            await octo.play(scene, until=(lambda m: (m.get("current") or {})
                                          .get("state", {}).get("text")
                                          == "Paused")
                            if scene == "m0" else None)
            ok = await told(*want)
            check(f"{version} {scene}: {', '.join(want)}, once each", ok,
                  SENT)
            for i, text in words.items():
                check(f"...{want[i]} says: {text}",
                      ok and text in SENT[i][1], SENT)
            sent = {p for _m, p in octo.asked}
            check("...and only questions were asked of OctoPrint",
                  all(m == "GET" or p == "/api/login"
                      for m, p in octo.asked), sent)
        await with_octo(run, version)


async def test_file_names():
    """A file's name never decides whether its print is told."""
    print("File names")
    b = part("base")
    for name, good in (
            ("Cube v2.gcode", True), ("Cube\u00a0v2.gcode", True),
            ("3.05\u202fPM.gcode", True), ("a\u200bb\u00adc.gcode", True),
            ("\U0001f469\u200d\U0001f527.gcode", True), ("a/b.gcode", True),
            ("../../etc/passwd", False), ("a/../../b", False),
            ("a\\..\\b.gcode", False), ("a\r\nX: 1.gcode", False),
            ("a\0.gcode", False), ("\ud800.gcode", False),
            ("x" * 400 + ".gcode", False), ("a//b", False)):
        said, known = b.job_name(name)
        check(f"{ascii(name)[:40]}: {'asked for' if good else 'only told'}",
              known == good and said and (said == name) == good and
              ".." not in said.split("/") and "\n" not in said and
              said.encode(), (ascii(said), known))
    check("no name is no name", b.job_name(None) == ("", False)
          and b.job_name("..")[0] == "")

    for name in ("Cube\u00a0v2", "\U0001f469\u200d\U0001f527 3.05\u202fPM",
                 "up\\..\\a\u0007b", ""):
        async def run(octo, w):
            sc = octo.scenes["complete"]
            full = name and name + ".gcode"
            octo.scenes["X"] = [sc[0]] + json.loads(
                json.dumps(sc[1:]).replace(
                    "complete.gcode", json.dumps(full)[1:-1]))
            octo.files[full] = sc[0].encode()
            await octo.play("X")
            ok = await told("started", "complete")
            check(f"{ascii(name)}: started and complete", ok, SENT)
            usable = b.safe_path(full)
            asked = [p for _m, p in octo.asked if "/files/" in p]
            check("...its file " + ("read" if usable else "left alone"),
                  bool(asked) == bool(usable), asked)
            if not name:
                check("...called something", "Unnamed file" in
                      " ".join(SENT[0]), SENT)
        await with_octo(run)


async def test_layers():
    async def run(octo, w):
        await octo.play("complete", until=printing(60))
        await parts.pause(.5)
        st = w.mr._status()
        info = st["print_stats"]["info"]
        check("layers, from the file", info["total_layer"] == 4 and
              info["current_layer"] in (2, 3, 4), info)
        check("the time left is OctoPrint's",
              st["marlin"]["time_left"] is not None or
              w.c._left_seconds("octoprint") is not None)
        check("rows a Marlin printer can't have aren't there",
              {"printer_on", "klipper_restart"} <=
              w.c.printer.missing_rows() and {
                  "power_loss", "spool_switch", "filament_low"} <=
              set(w.c.printer.rows_unavailable))
        check("...nor is a Klipper shutdown", "shutdown" in
              w.c.printer.rows_unavailable and "layer_started" not in
              w.c.printer.rows_unavailable)
        meta = (await (await w.client.get(
            f"/p/{next(iter(w.host.printers))}/server/pushraker/config")
            ).json())
        meta = meta.get("result", meta)["meta"]
        check("the page links to OctoPrint", meta["web_page"] == {
            "url": f"http://{{host}}:{octo.srv.port}/",
            "name": "OctoPrint"}, meta["web_page"])
        check("its harness, marked experimental",
              w.c.printer.key == "marlin_generic" and any(
                  h["id"] == "marlin_generic" and h["experimental"]
                  for h in w.host.harnesses()))
    print("What is known of a print")
    await with_octo(run)


async def test_restarts():
    """Pushraker or OctoPrint restarted during a print."""
    print("Restarts")

    async def goes_on(octo, w):
        await octo.play("complete", until=printing(40))
        await told("started")
        await w.restart()
        check("Pushraker restarted: nothing told twice", await told(), SENT)
        await octo.play("complete", start=printing(40))
        check("...and the end, once", await told("complete"), SENT)
    await with_octo(goes_on)

    async def state_first(octo, w):
        await octo.play("complete")
        await told("started", "complete")
        del SENT[:]
        old = octo.mark = time.time() - 60.
        octo.prints["complete.gcode"]["date"] -= 60.
        starting = {"state": {"text": "Starting", "flags": {
            "operational": True, "printing": True}}, "job": {"file": {
                "name": "complete.gcode", "path": "complete.gcode",
                "origin": "local"}}, "progress": {}, "logs": []}
        await octo.say({"current": octo.stamped(starting)})
        await parts.pause(.4)
        check("(the last print's mark is still there)", octo.mark == old)
        await octo.play("complete", until=printing(40), start=lambda m: (
            m.get("event") or {}).get("type") == "PrinterStateChanged")
        check("the state before the event: started, once",
              await told("started"), SENT)
        was = w.c._print["id"]
        await w.restart()
        # (a second Print started would come some seconds later)
        check("...and after a restart it is the same print, nothing again",
              await told() and w.c._print["id"] == was, SENT)
    await with_octo(state_first)

    async def ended(octo, w):
        await octo.play("complete", until=printing(40))
        await told("started")
        await w.restart(lambda: octo.play("complete", start=printing(40)))
        check("ended while Pushraker was away: complete",
              await told("complete"), SENT)
        await w.restart()
        check("...not again at the next start", await told(), SENT)
    await with_octo(ended)

    async def cancelled(octo, w):
        await octo.play("cancel", until=printing(15))
        await told("started")
        await w.restart(lambda: octo.play("cancel", start=printing(15)))
        check("cancelled while Pushraker was away",
              await told("cancelled"), SENT)
    await with_octo(cancelled)

    async def crashed(octo, w):
        await octo.play("complete", until=printing(40))
        await told("started")
        port = octo.srv.port
        await octo.stop()
        octo.last = octo.mark = None
        await parts.pause(.5)
        await octo.start(port)
        ok = await told("started", "error", wait=20)
        check("OctoPrint restarted during a print: an error, never "
              "complete", ok and "restarted or switched off" in SENT[1][1],
              SENT)
    await with_octo(crashed)

    async def off(octo, w):
        lost = []
        w.c.server.register_event_handler(
            "pushraker:connection_lost", lambda *a: lost.append(1))
        away = {"state": {"text": "Offline", "flags": {
            "operational": False, "closedOrError": True}},
            "job": {"file": {}}, "progress": {}, "logs": []}
        here = dict(away, state={"text": "Operational", "flags": {
            "operational": True}})
        await octo.say({"current": octo.stamped(away)})
        await wait_for(lambda: lost, 5)
        await octo.say({"current": octo.stamped(here)})
        await parts.pause(1.)
        check("the printer switched off and on: its connection, no "
              "firmware restart", lost and await told(), (lost, SENT))
    await with_octo(off)


async def test_key():
    """The API key: refused when wrong, never where it can be read."""
    print("The API key")
    octo = Octo()
    await octo.start()
    seen = io.StringIO()
    h = logging.StreamHandler(seen)
    logging.disable(logging.NOTSET)
    root = logging.getLogger()
    level = root.level
    root.addHandler(h)
    root.setLevel(logging.DEBUG)
    try:
        with tempfile.TemporaryDirectory() as data:
            at = f"127.0.0.1:{octo.srv.port}"
            w = World(data, {"address": at, "api_key": "WRONGKEY12345678"})
            _st, j = await w.start()
            check("a wrong key isn't added", not w.host.printers and
                  "API key" in j.get("error", ""), j)
            r = await w.client.post("/api/printers", json={
                "kind": "marlin", "name": "Ender", "address": at})
            check("no key: said", r.status == 400)
            _st, j = await ts.add_printer(w.client, kind="marlin",
                                          name="Ender", address=at,
                                          api_key=KEY)
            check("the right one is", j.get("error") == "", j)
            w.c = next(iter(w.host.printers.values())).component
            await wait_for(lambda: w.c._ready_once, 15)
            pid = next(iter(w.host.printers))
            page = await (await w.client.get(f"/p/{pid}/")).text()
            ps = await (await w.client.get("/api/printers")).text()
            b = await w.client.post(f"/p/{pid}/server/pushraker/backup",
                                    json={"how": "download"})
            backup = await b.text()
            check("not on the pages", KEY not in page + ps)
            check("not in a backup, which is one",
                  b.status == 200 and KEY not in backup, b.status)
            check("not in the log", KEY not in seen.getvalue()
                  and "SESSIONSECRET1" not in seen.getvalue())
            path = os.path.join(data, "standalone.json")
            check("its file is this user's alone",
                  os.name == "nt" or os.stat(path).st_mode & 0o077 == 0)
            # A redirect would take the key somewhere else
            other = Octo()
            await other.start()
            octo.redirect = f"http://127.0.0.1:{other.srv.port}/api/version"
            for ws in list(octo.socks):
                await ws.close()
            await parts.pause(2.5)
            check("a redirect isn't followed with the key",
                  other.asked == [], other.asked)
            await other.stop()
            await w.stop()
    finally:
        root.removeHandler(h)
        root.setLevel(level)
        logging.disable(logging.CRITICAL)
        await octo.stop()


async def test_hostile():
    """What comes from OctoPrint isn't trusted."""
    print("Hostile answers")
    base = part("base")
    for bad in ("../../etc/passwd", "a/../b", "..", "a\\b", "x\0y",
                "n" * 300, None, 5.5j):
        check(f"a file called {str(bad)[:20]!r} isn't one",
              base.safe_path(bad) in ("", "5.5j"))
    check("no number that isn't one", base.number("nan") == 0. and
          base.number("inf") == 0. and base.number({}) == 0.
          and base.number(10 ** 400) == 0.)
    octo = part("octoprint")
    at = "http://192.168.1.9:5000"
    for url, want in (
            ("/webcam/?action=stream", at + "/webcam/?action=stream"),
            ("http://127.0.0.1:8080/?action=snapshot",
             "http://192.168.1.9:8080/?action=snapshot"),
            ("http://localhost/x", "http://192.168.1.9/x"),
            ("http://[::1]:81/x", "http://192.168.1.9:81/x"),
            ("http://0.0.0.0/x", "http://192.168.1.9/x"),
            ("file:///etc/passwd", ""), ("gopher://x/", ""),
            ("javascript:alert(1)", ""),
            ("http://169.254.169.254/latest/meta-data", ""),
            ("http://a\nb/", ""), ("http://" + "a" * 2000, ""),
            (["http://x"], ""), ("http://[bad", "")):
        got = octo.address(url, at)
        check(f"a webcam at {str(url)[:44]!r}", got == want or
              isinstance(url, list) and not got.startswith("http://x"), got)

    async def run(o, w):
        for msg in ({"current": {"state": "x", "job": [], "progress": 7,
                                 "logs": "abc", "temps": [5]}},
                    {"current": {"state": {"flags": []}, "job": {
                        "file": "x"}, "logs": [None, {}, "Recv: " +
                                               "T:" * 5000]}},
                    {"event": {"type": ["x"], "payload": 3}},
                    {"event": {"type": "PrintStarted", "payload": {
                        "path": "../../../x.gcode"}}},
                    {"event": {"type": "PrintDone", "payload": {
                        "time": "NaN"}}}, {"plugin": None},
                    {"connected": []}, {"history": {}}):
            await o.say(msg)
        await parts.pause(.6)
        ok = await told("started", "complete")
        check("odd messages: still connected; a print with a hostile name "
              "is told, by a clean one, and its file isn't asked for",
              w.mr.connected.is_set() and ok and ".." not in str(SENT)
              and not any("/files/" in p for _m, p in o.asked), SENT)
        del SENT[:]
        await o.say({"event": {"type": "Error", "payload": {
            "reason": "firmware",
            "error": "<img src=x onerror=alert(1)>\r\n" + "x" * 5000}}})
        ok = await told("error")
        check("an error's text is cut, on one line", ok and
              len(SENT[0][1]) < 400, SENT and len(SENT[0][1]))
    await with_octo(run)


async def test_webcam():
    print("The webcam")

    async def run(octo, w):
        cams = (await w.mr.call("server.webcams.list"))["webcams"]
        check("a webcam only OctoPrint's machine reaches is looked for "
              "at OctoPrint's address", len(cams) == 1 and cams[0][
                  "snapshot_url"].startswith("http://127.0.0.1:"), cams)

    def prepare(o):
        async def later():
            pass
        o.webcam = {"webcamEnabled": True, "streamUrl":
                    "/webcam/?action=stream",
                    "snapshotUrl": "http://localhost:1/shot"}
    await with_octo(run, prepare=prepare)


async def test_no_serial():
    """Nothing is sent where a Wi-Fi module has the printer's serial port,
    for any kind of printer; no printer is reached there."""
    print("Ports 23 and 2323")
    from pushraker.standalone import scan
    octo = Octo()
    await octo.start()
    got = []

    async def serial(r, w):
        got.append("connected")
        got.append(await r.read(200))
        w.close()
    srv = await asyncio.start_server(serial, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    was, scan.SERIAL_PORTS = scan.SERIAL_PORTS, scan.SERIAL_PORTS + (port,)
    try:
        with tempfile.TemporaryDirectory() as data:
            w = World(data, {"address": f"127.0.0.1:{octo.srv.port}",
                             "api_key": KEY})
            await w.start()
            pid = next(iter(w.host.printers))
            for at in (f"127.0.0.1:{port}", f"http://localhost:{port}/x"):
                for more in (
                        {}, {"kind": "marlin", "api_key": KEY},
                        {"username": "steve", "password": "hunter2"},
                        {"kind": "elegoo", "access_code": "12345678"},
                        {"kind": "anycubic"},
                        {"kind": "bambu", "serial": "01P00A000000001",
                         "access_code": "12345678"}):
                    body = dict(more, name="B", address=at)
                    what = f"{more.get('kind') or 'Moonraker'}, {at[:9]}"
                    if more.get("kind") != "bambu":     # (it isn't asked)
                        r = await w.client.post("/api/probe", json=body)
                        d = await r.json()
                        check(f"Test, {what}: why", str(port) in
                              d["error"] and not d["found"], d)
                    r = await w.client.post("/api/printers", json=body)
                    d = await r.json()
                    check(f"Add, {what}: refused", r.status == 400 and
                          str(port) in d["error"]["message"], d)
                r = await w.client.post(f"/api/printers/{pid}/address",
                                        json={"address": at})
                d = await r.json()
                check("a printer's new address: refused, and it stays",
                      r.status == 400 and str(port) in
                      d["error"]["message"] and pid in w.host.printers, d)
            r = await scan.probe_octoprint(
                w.host.session, f"127.0.0.1:{port}", {"X-Api-Key": KEY})
            check("nothing got there", got == [] and not r["found"], got)
            check("23 and 2323 are such ports, 8888 isn't",
                  was == (23, 2323))
            r = await w.client.post("/api/printers", json={
                "kind": "marlin", "way": "net", "name": "B",
                "address": "192.0.2.5:8888", "api_key": KEY})
            check("a test version's backup: only OctoPrint", r.status == 400
                  and "through OctoPrint" in
                  (await r.json())["error"]["message"])

            # A printer a test version added
            await w.stop()
            path = os.path.join(data, "standalone.json")
            with open(path, encoding="utf-8") as f:
                conf = json.load(f)
            conf["printers"][0]["url"] = f"tcp://127.0.0.1:{port}"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(conf, f)
            await w.start()
            ps = (await (await w.client.get("/api/printers")).json()
                  )["printers"]
            check("its old address: said why, no crash", len(ps) == 1 and
                  not ps[0]["connected"] and "through OctoPrint" in
                  ps[0]["error"] and got == [], (ps, got))
            page = await w.client.get(f"/p/{pid}/")
            check("...and its page opens", page.status == 200)
            r = await w.client.delete(f"/api/printers/{pid}")
            check("...and it can be removed", r.status == 200
                  and not w.host.printers)
            await w.stop()
    finally:
        scan.SERIAL_PORTS = was
        srv.close()
        await octo.stop()


async def test_redirects():
    """OctoPrint's key and login stay with OctoPrint."""
    print("Redirects")
    from fakeweb import web
    seen = []

    async def any_(r):
        seen.append((r.path, dict(r.headers)))
        if r.path == "/sockjs/websocket":
            ws = web.WebSocketResponse()
            await ws.prepare(r)
            async for m in ws:
                seen.append(("said", m.data))
            return ws
        return web.json_response({"result": {
            "klippy_state": "ready", "components": []}})
    app = web.Application()
    app.router.add_route("*", "/{p:.*}", any_)
    other = ts.TestServer(app)
    await other.start_server()

    async def away(r):
        raise web.HTTPFound(f"http://127.0.0.1:{other.port}{r.path}")
    app = web.Application()
    app.router.add_route("*", "/{p:.*}", away)
    first = ts.TestServer(app)
    await first.start_server()
    octo = Octo()
    await octo.start()

    def leaked(word):
        return [x for x in seen if word in str(x)]
    try:
        with tempfile.TemporaryDirectory() as data:
            w = World(data, {"address": f"127.0.0.1:{octo.srv.port}",
                             "api_key": KEY})
            await w.start()
            pid = next(iter(w.host.printers))
            at = f"127.0.0.1:{first.port}"
            await w.client.post("/api/probe", json={
                "kind": "marlin", "address": at, "api_key": KEY})
            check("Test: the key isn't taken along", not leaked(KEY), seen)
            await w.client.post(f"/api/printers/{pid}/address",
                                json={"address": at})
            check("a new address: nor there", not leaked(KEY), seen)
            await w.client.post("/api/probe", json={
                "address": at, "api_key": "MOONKEYMOONKEY1"})
            check("nor Moonraker's", not leaked("MOONKEY"), seen)
            await w.client.post("/api/probe", json={
                "kind": "marlin", "address": f"127.0.0.1:{other.port}",
                "api_key": KEY})
            asked = [p for p, h in seen if KEY in str(h)]
            check("what isn't OctoPrint gets the key from nobody",
                  asked == [], asked)

            # The push socket
            del seen[:]
            real = Octo.h_ws

            async def elsewhere(self, r):
                raise web.HTTPFound(
                    f"http://127.0.0.1:{other.port}/sockjs/websocket")
            Octo.h_ws = elsewhere
            port = octo.srv.port
            await octo.stop()
            octo2 = Octo()
            await octo2.start(port)
            try:
                await wait_for(lambda: "isn't OctoPrint" in
                               w.mr.last_error, 15)
                await parts.pause(.5)
                check("the push socket: the login neither", seen == [] and
                      "isn't OctoPrint" in w.mr.last_error,
                      (seen, w.mr.last_error))
            finally:
                Octo.h_ws = real
                await octo2.stop()
            await w.stop()
    finally:
        await first.close()
        await other.close()


async def test_new_address():
    """A printer whose new address fails stays as it was."""
    print("A new address")
    octo, second = Octo(), Octo()
    await octo.start()
    await second.start()
    try:
        with tempfile.TemporaryDirectory() as data:
            old = f"http://127.0.0.1:{octo.srv.port}"
            w = World(data, {"address": old, "api_key": KEY})
            await w.start()
            pid = next(iter(w.host.printers))
            mod = part("octoprint")
            real = mod.OctoPrintClient.__init__

            def fails(self, url, *a, **k):
                if url != old:
                    raise ValueError("no such address")
                real(self, url, *a, **k)
            mod.OctoPrintClient.__init__ = fails
            try:
                r = await w.client.post(
                    f"/api/printers/{pid}/address",
                    json={"address": f"127.0.0.1:{second.srv.port}"})
                d = await r.json()
            finally:
                mod.OctoPrintClient.__init__ = real
            with open(os.path.join(data, "standalone.json"),
                      encoding="utf-8") as f:
                kept = json.load(f)["printers"][0]["url"]
            check("it is said, and the printer is there at its old address",
                  r.status == 500 and "no such address" in str(d)
                  and pid in w.host.printers and kept == old
                  and w.mr.url == old, (d, kept, list(w.host.printers)))
            await wait_for(lambda: w.mr.connected.is_set(), 15)
            check("...connected", w.mr.connected.is_set())
            r = await w.client.post(
                f"/api/printers/{pid}/address",
                json={"address": f"127.0.0.1:{second.srv.port}"})
            check("one that works is taken", r.status == 200 and
                  w.mr.url.endswith(str(second.srv.port)))
            await w.stop()
    finally:
        await octo.stop()
        await second.stop()


async def test_scan():
    print("Finding OctoPrint")
    from pushraker import webclient
    from pushraker.standalone import scan
    octo, fake = Octo(), ts.FakeMoonraker()
    await octo.start()
    mr = ts.TestServer(fake.app())
    await mr.start_server()
    async with webclient.ClientSession() as s:
        r = await scan.probe(s, f"127.0.0.1:{octo.srv.port}")
        check("found without a key", r.get("kind") == "marlin" and
              r["harness"] == "marlin_generic" and "key_ok" not in r, r)
        r = await scan.probe(s, f"127.0.0.1:{octo.srv.port}",
                             {"X-Api-Key": "nope"})
        check("a wrong key is said to be", r.get("key_ok") is False, r)
        r = await scan.probe(s, f"127.0.0.1:{mr.port}")
        check("Moonraker is still Moonraker",
              r.get("protocol") == "moonraker", r)
        r = await scan.probe_octoprint(s, f"127.0.0.1:{mr.port}")
        check("...and no OctoPrint", not r.get("found"), r)
        # One computer with both, seen by Scan
        was = (scan._own_address, scan.MOONRAKER_PORTS, scan.OCTOPRINT_PORTS)
        scan.MOONRAKER_PORTS = (mr.port,)
        scan.OCTOPRINT_PORTS = (octo.srv.port,)
        more = [ts.TestServer(a, host="127.0.0.2", port=p) for a, p in (
            (octo.app(), octo.srv.port), (ts.FakeMoonraker().app(), mr.port))]
        for x in more:
            await x.start_server()
        try:
            for own, network, at, what in (
                    ("", "192.0.2.0/30", "127.0.0.1",
                     "only reached at 127.0.0.1, another network scanned"),
                    ("127.0.0.2", "192.0.2.0/30", "127.0.0.2",
                     "at its own address, another network scanned"),
                    ("127.0.0.2", "127.0.0.0/30", "127.0.0.2",
                     "in the network that is scanned")):
                scan._own_address = lambda: own
                prog = {}
                t0 = time.monotonic()
                got = await scan.scan(s, network, .5, prog)
                # (127.0.0.1 and .2 are both this computer here)
                check(f"this computer, {what}: Moonraker and OctoPrint, "
                      "once each", [(x["protocol"], x["address"],
                                     x.get("own")) for x in got] == [
                          ("moonraker", at, True), ("octoprint", at, True)]
                      and prog == {"done": 2, "total": 2}, (got, prog))
                check("...in no more time", time.monotonic() - t0 < 9.,
                      time.monotonic() - t0)
        finally:
            for x in more:
                await x.close()
            (scan._own_address, scan.MOONRAKER_PORTS,
             scan.OCTOPRINT_PORTS) = was
        r = await scan.probe(s, f"127.0.0.1:{octo.srv.port}", None, "marlin")
        check("Test for a Marlin printer asks OctoPrint first",
              r.get("kind") == "marlin")
    await octo.stop()
    await mr.close()

    def there(url, conf_url, conn="", own=False, kind="marlin"):
        return scan.same_printer(
            dict({"url": url, "own": own}, **({"kind": kind} if kind
                                             else {})),
            {"url": conf_url, "connector": conn})
    o = "http://192.0.2.5:5000"
    check("OctoPrint beside an added Klipper printer isn't added yet",
          not there(o, "http://192.0.2.5:7125"))
    check("...added: it is", there(o, o, "marlin"))
    check("...by the web server in front of it",
          there(o, "http://192.0.2.5", "marlin"))
    check("...by 127.0.0.1, on this computer",
          there(o, "http://127.0.0.1:5000", "marlin", True) and
          not there(o, "http://127.0.0.1:5000", "marlin"))
    check("a Klipper printer added by its web page's port is",
          there("http://192.0.2.5:7125", "http://192.0.2.5:4408", "",
                False, ""))
    check("...another Klipper on the same computer isn't",
          not there("http://192.0.2.5:7125", "http://192.0.2.5:7126", "",
                    False, ""))

    # Which network
    was = scan._own_address, dict(scan._NAMES)
    scan._own_address = lambda: "172.17.0.2"
    try:
        g = scan.network_guess
        check("the network of the address the page was opened at",
              g("192.168.4.7:4665", "192.168.9.9") == "192.168.4.0/24")
        check("opened as localhost: this computer's",
              g("localhost:4665") == "172.17.0.0/24" ==
              g("127.0.0.1:4665", "192.168.9.9"))
        check("...in Docker: of the address it was opened at before",
              g("localhost:4665", "192.168.9.9", True) == "192.168.9.0/24")
        await scan.learn_name("localhost:4665")
        check("...the name leads to this computer: no other network",
              g("localhost:4665") == "172.17.0.0/24")
        scan._NAMES["printbox.local"] = "192.168.6.3"
        check("opened by a name: the network it leads to",
              g("printbox.local:4665") == "192.168.6.0/24")
        check("...one that leads nowhere", g("nowhere.invalid:4665") ==
              "172.17.0.0/24")
    finally:
        scan._own_address = was[0]
        scan._NAMES.clear()
        scan._NAMES.update(was[1])
    for typed, want in (("http://192.0.2.5:5000/", "192.0.2.5:5000"),
                        ("https://192.0.2.5/#temp", "192.0.2.5"),
                        ("localhost:5000", "127.0.0.1:5000"),
                        ("localhost", "127.0.0.1"),
                        ("192.0.2.5", "192.0.2.5"),
                        ("[fd00::5]:80", "[fd00::5]:80")):
        check(f"{typed} is {want}", scan.bare(typed) == want)
    with tempfile.TemporaryDirectory() as data:
        from pushraker.standalone import host as hostmod
        h = hostmod.Host(data)
        c = ts.TestClient(ts.TestServer(h.app()))
        await c.start_server()
        try:
            async def test(address):
                r = await c.post("/api/probe", json={
                    "address": address, "kind": "marlin"})
                return (await r.json()).get("error") or ""
            free = ts.free_port() if hasattr(ts, "free_port") else 9
            said = await test(f"localhost:{free}")
            check("localhost where nothing answers",
                  "OctoPrint doesn't answer" in said, said)
            os.environ["PUSHRAKER_DOCKER"] = "1"
            said = await test(f"localhost:{free}")
            check("...in Docker: says why", "runs in Docker" in said, said)
            check("...not for another address", "Docker" not in
                  await test(f"192.0.2.1:{free}"))
        finally:
            os.environ.pop("PUSHRAKER_DOCKER", None)
            await c.close()


# ---- diagnostics ----------------------------------------------------------

PRIVATE = {
    "the key": KEY, "a user name": "steveexample", "a password": "hunter2",
    "a webcam's token": "WEBCAMTOKEN9", "an address": "192.168.7.77",
    "a name on the network": "steves-octopi", "a Wi-Fi name": "StevesWifi",
    "a plugin's secret": "TUYASECRET55", "an e-mail address":
    "steve@example.com", "a USB serial number": "AB0KX93Z",
    "a session": "SESSIONSECRET1", "a path key": "k3ycamPath77"}


async def test_diagnostics():
    """All that is needed, and nothing private: with hostile examples."""
    print("Diagnostics")
    diag = part("diagnostics")
    was, diag.RECORD = diag.RECORD, 2.
    cam = ("http://steveexample:hunter2@192.168.7.77:8080/k3ycamPath77/"
           "?action=snapshot&token=WEBCAMTOKEN9")

    def prepare(o):
        o.webcam = {"webcamEnabled": True, "snapshotUrl": cam,
                    "streamUrl": cam, "webcams": [{
                        "name": "c", "provider": "classicwebcam",
                        "compat": {"snapshot": cam, "stream": cam}}]}
        o.settings = {
            "api": {"key": KEY}, "folder": {"uploads":
                                            "/home/steveexample/uploads"},
            "server": {"host": "steves-octopi"},
            "serial": {"port": "/dev/serial/by-id/usb-1a86_AB0KX93Z-if00",
                       "baudrate": 115200, "log": True},
            "plugins": {"tuya": {"password": "hunter2",
                                 "secret": "TUYASECRET55"},
                        "mqtt": {"host": "steves-octopi"},
                        "serial_connector": {"exclusive": True}}}

    async def run(octo, w):
        gcode = octo.scenes["complete"][0]
        octo.scenes["complete"][0] = (
            "; path = /home/steveexample/box.stl\n; wifi_ssid = StevesWifi\n"
            "M117 mail steve@example.com\n" + gcode)
        await octo.play("complete", until=printing(40))
        await parts.pause(.5)

        ended = []

        async def talk():
            cur = dict(octo.last, logs=[
                "Recv: FIRMWARE_NAME:Marlin 2.0.9.7 MACHINE_TYPE:Ender-3 "
                "V2 EXTRUDER_COUNT:1 UUID:cede2a2f-41a2-4748-9b12-"
                "c55c62f367ff", "Recv: Cap:AUTOREPORT_TEMP:1",
                "Connecting to port /dev/serial/by-id/usb-1a86_AB0KX93Z-"
                "if00, baudrate 115200", "Send: M117 " + cam,
                "Recv: echo: mail steve@example.com"])
            await octo.say({"current": octo.stamped(cur)})
            # (for as long as it is gathered: a fast computer records before
            # a slow one has begun)
            while not ended:
                await octo.say({"event": {"type": "ClientAuthed", "payload": {
                    "username": "steveexample",
                    "remoteAddress": "192.168.7.77"}}})
                await octo.say({"event": {"type": "PrintPaused", "payload": {
                    "path": "complete.gcode", "owner": "steveexample",
                    "user": "steveexample"}}})
                await parts.pause(.2)
        t = asyncio.ensure_future(talk())
        # (what it says of itself is there before the gathering begins)
        await parts.pause(1.)
        cl = w.mr
        end = time.monotonic() + 20.
        while time.monotonic() < end and not (
                cl.fw.m115 and cl.fw.caps and any(
                    f.get("file") for f in cl.files.values())):
            await asyncio.sleep(.05)

        async def thread(fn, *a):
            return await asyncio.get_event_loop().run_in_executor(
                None, fn, *a)
        name, data = await diag.collect(
            w.mr, {"harness": "marlin_generic"}, "0", "Ender", thread)
        ended.append(1)
        await t
        z = zipfile.ZipFile(io.BytesIO(data))
        files = {n: z.read(n).decode() for n in z.namelist()}
        text = "\n".join(files) + "\n".join(files.values())
        for what, word in PRIVATE.items():
            i = text.lower().find(word.lower())
            check(f"{what} isn't in it", i < 0,
                  text[max(0, i - 80):i + 60])
        fw = json.loads(files["firmware.json"])
        check("the firmware is", fw["m115"].get("MACHINE_TYPE") ==
              "Ender-3 V2" and "2.0.9-7" in fw["m115"]["FIRMWARE_NAME"]
              and fw["capabilities"].get("AUTOREPORT_TEMP") is True, fw)
        st = json.loads(files["state.json"])
        check("OctoPrint's version, plugins and the key's rights are",
              st["octoprint"] == "2.0.3" and "tuya" in st["plugins"]
              and "STATUS" in st["permissions"], st.get("plugins"))
        o = json.loads(files["octoprint.json"])
        check("the settings that matter are", o["serial"]["baudrate"]
              == 115200 and o["serial_connector"] == {"exclusive": True}
              and "action=snapshot" in o["webcam"]["snapshotUrl"], o)
        check("the recording is", "PrintPaused" in files["recording.jsonl"]
              and "Ender-3" in files["recent.jsonl"])
        check("the print's file is", any(
            n.startswith("job/") and n.endswith(".gcode") for n in files),
            list(files))
    try:
        await with_octo(run, prepare=prepare)
    finally:
        diag.RECORD = was


async def test_webcam_addresses():
    """OctoPrint's webcam addresses: none leads to this machine."""
    print("Webcam addresses")
    a = part("octoprint").address
    base = "http://192.0.2.7:5000"
    for url in ("http://127.1:8080/", "http://2130706433/",
                "http://0x7f.0.0.1/", "http://0177.0.0.1/", "http://0/",
                "http://169.254.1.1/", "file:///etc/passwd"):
        check(f"{url}: refused", a(url, base) == "", a(url, base))
    for url in ("http://127.0.0.1:8080/", "http://[::1]:8080/",
                "http://[::ffff:127.0.0.1]:8080/", "http://localhost.:8080/"):
        check(f"{url}: OctoPrint's machine",
              a(url, base) == "http://192.0.2.7:8080/", a(url, base))
    for url in ("http://192.0.2.9/a.jpg", "http://cam1.example/a.jpg",
                "http://3dcam/a.jpg"):
        check(f"{url}: as it is", a(url, base) == url, a(url, base))


async def test_lines():
    """Marlin's lines, as real ones write them."""
    print("Marlin's lines")
    m = part("lines")
    f = m.Firmware()
    for text in ("echo:Insert magnets", "//action:prompt_end",
                 "//action:prompt_begin M0 Stop",
                 "echo:busy: paused for user"):
        f.line(text)
    check("M0's message (2.0.9.7)", f.why == ("prompt", "Insert magnets")
          and f.waiting, f.why)
    f = m.Firmware()
    f.line("File opened: filament_runout.gco Size: 1000")
    check("a file called so isn't a runout", f.why == ("", ""), f.why)
    check("only \"resumed\" says that it goes on",
          [f.line("//action:" + x) for x in ("paused", "resumed", "cancel")]
          == [False, True, False])
    check("temperatures", m.temperatures(
        " T:92.94 /200.00 B:19.37 /0.00 @:127 W:?") == {
            "T0": (92.94, 200.), "B": (19.37, 0.)})
    check("...not from a position", not m.temperatures(
        "X:0.00 Y:0.00 Z:0.00 E:0.00 Count X:0"))
    for text in ("Error:checksum mismatch, Last Line: 5",
                 'echo:Unknown command: "M73"', "Error:Line Number is not "
                 "Last Line Number+1, Last Line: 3"):
        check(f"no error to tell: {text[:32]}", not m.error(text))
    check("a runaway, in words", "Thermal runaway at nozzle 2" in m.explain(
        m.error("Error:Thermal Runaway, system stopped! Heater_ID: E1")))
    from pushraker import jobfile
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.gcode")
        with open(path, "w") as out:
            out.write(";FLAVOR:Marlin\n;TIME:3600\n;Filament used: 2.5m\n"
                      ";LAYER_COUNT:2\n;Generated with Cura_SteamEngine "
                      "5.8.0\n;LAYER:0\nG1 X1\nM0 S30 Insert the magnets\n"
                      ";LAYER:1\nG1 X2\n")
        got = part("base").read_gcode(path)
        check("Cura's file", got["meta"]["estimated_time"] == 3600. and
              got["meta"]["filament_total"] == 2500. and
              len(got["layers"]) == 2, got["meta"])
        _m, pauses = jobfile.scan(path, {jobfile.PAUSES})
        check("M0's message in the file", len(pauses) == 1 and
              pauses[0]["message"] == "Insert the magnets", pauses)


async def test_cancelled_for_an_error():
    """OctoPrint set to cancel a print at an error of the printer's (and
    stay connected) says which error with PrintCancelling, not with
    PrintCancelled (its events' documentation; serial_comm.py)."""
    print("A print OctoPrint cancelled for the printer's error")
    c = part("octoprint").OctoPrintClient("octoprint://127.0.0.1:9", KEY)
    file = {"name": "a.gcode", "path": "a.gcode", "origin": "local"}
    c._event("PrintStarted", file)
    c._event("Error", {"error": "Probing Failed", "reason": "firmware",
                       "consequence": "cancel"})
    c._event("PrintCancelling", dict(file, firmwareError="Probing Failed"))
    c._event("PrintCancelled", dict(file, time=12.))
    c._event("PrintFailed", dict(file, time=12., reason="cancelled"))
    job = c.jobs[-1]
    check("told as an error, with what the printer said",
          job.status == "error" and "probing failed" in job.error.lower(),
          (job.status, job.error))
    c._event("PrintStarted", file)
    c._event("PrintCancelling", dict(file, user="someone"))
    c._event("PrintCancelled", dict(file, time=3., user="someone"))
    job = c.jobs[-1]
    check("the next one, cancelled by somebody: cancelled",
          len(c.jobs) == 2 and job.status == "cancelled" and not job.error,
          (job.status, job.error))


async def test_cancelled_by_a_restart():
    """The printer restarts in a print (its power, its reset button):
    OctoPrint cancels the job itself, with the events of a cancelled
    print and nobody named, then says PrinterReset (comm.py: "Printer sent
    'start' while printing. External reset? Aborting job")."""
    print("A print OctoPrint cancelled because the printer restarted")
    octo = part("octoprint")
    file = {"name": "a.gcode", "path": "a.gcode", "origin": "local"}
    gone = {"state": {"text": "Operational", "flags": {"operational": True}}}

    def begun():
        c = octo.OctoPrintClient("octoprint://127.0.0.1:9", KEY)
        c._rejoined = False
        c._event("PrintStarted", file)
        return c

    def cancel(c, **who):
        c._event("PrintCancelling", dict(file, **who))
        c._event("PrintCancelled", dict(file, time=12., **who))
        c._event("PrintFailed", dict(file, time=12., reason="cancelled"))

    def how(c):
        return [(j.status, j.error) for j in c.jobs]
    c = begun()
    cancel(c)
    check("nobody named: not told yet", c.job is not None, how(c))
    c._event("PrinterReset", {"idle": False})
    check("PrinterReset behind it: an error, the printer restarted",
          c.job is None and how(c)[-1][0] == "error"
          and "restarted" in how(c)[-1][1], how(c))
    c = begun()
    c._event("PrinterReset", {"idle": False})
    cancel(c)
    check("...ahead of it: the same, at once",
          c.job is None and how(c)[-1][0] == "error", how(c))
    c = begun()
    cancel(c)
    await c._current(dict(gone, logs=["Recv: start", "Printer sent 'start' "
                                      "while printing. External reset?"]),
                     False)
    check("...by the printer's line alone",
          how(c)[-1][0] == "error" and "restarted" in how(c)[-1][1], how(c))
    c = begun()
    cancel(c)
    await c._current(dict(gone, logs=["Recv: ok"]), False)
    check("cancelled on the printer's screen: cancelled, with the next "
          "state", how(c) == [("cancelled", "")], how(c))
    c = begun()
    cancel(c)
    await asyncio.sleep(octo.CANCEL_HOLD + .2)
    check("...or within a second without one", how(c) == [("cancelled", "")],
          how(c))
    c = begun()
    c._event("PrinterReset", {"idle": True})
    cancel(c, user="someone")
    check("cancelled by somebody: cancelled at once",
          how(c) == [("cancelled", "")], how(c))
    c = begun()
    cancel(c)
    c._event("PrintStarted", dict(file, name="b.gcode", path="b.gcode"))
    check("the next print begins meanwhile: told before it",
          how(c)[0] == ("cancelled", "") and len(c.jobs) == 2
          and c.job is not None and c.job.filename == "b.gcode", how(c))
    await asyncio.sleep(octo.CANCEL_HOLD + .2)
    check("...which goes on", c.job is not None, how(c))
    # The connection to OctoPrint lost within that second: told before it
    # is (later nothing is told to a printer that isn't connected)
    c = begun()
    said = []
    c._subscribed = True
    c.notify["notify_status_update"] = lambda d, t: said.append(
        (d.get("print_stats") or {}).get("state"))
    c.connected.set()
    c._changed()
    cancel(c)

    async def lost():
        raise octo.RpcError("Connection lost")
    c._session_run = lost
    task = asyncio.ensure_future(c._run())
    await asyncio.sleep(octo.CANCEL_HOLD + .2)
    check("the connection lost meanwhile: told as cancelled, not lost",
          how(c) == [("cancelled", "")] and "cancelled" in said,
          (how(c), said))
    c._closing = True
    task.cancel()
    # Pushraker stopping within it: the print stays as it is, for the next
    # start to find out how it ended (nothing is told while it stops)
    c = begun()

    async def listening():
        await parts.pause(60.)
    c._session_run = listening
    c._task = asyncio.ensure_future(c._run())
    await asyncio.sleep(0)
    cancel(c)
    await c.close()
    await asyncio.sleep(octo.CANCEL_HOLD + .2)
    check("Pushraker stopping meanwhile: left for its next start",
          c.job is not None and c._held is None, how(c))


async def main():
    tr.REPEAT = 600.        # (Repeat until dealt with isn't what is tested)
    back = tr.stand_in()
    try:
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
        back()


if __name__ == "__main__":
    if ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
