#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Bambu Lab connector (harnesses/bambu/) and the A1 harness
(harnesses/bambu_a1/), against a stand-in printer: an MQTT broker over TLS
replaying a real A1 mini's messages (tests/fixtures/bambu-a1mini-cube.jsonl:
a 75-layer, two-filament job with a failed filament load that paused it,
the filament change, and a runout during the end-of-print unload;
recorded Dec 2026, serial number replaced) and the job's real
.gcode.3mf.

  python3 tests/test_bambu.py
"""

import asyncio
import inspect
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import parts  # noqa: E402
FIX = os.path.join(ROOT, "tests", "fixtures")
SERIAL = "030900TEST00001"
CODE = "12345678"

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


free_port = parts.free_port


def test_new_models(bp, bambu):
    """The H2D, X2D and P2S: values as their reports had them (a tester's
    diagnostics, Dec 2026)."""
    print("H2D / X2D / P2S: nozzles, chamber, camera")
    # An H2D printing on its right nozzle (0): 182 aiming for 245; the
    # left one cold
    h2d = {"device": {"extruder": {"state": 524290, "info": [
        {"id": 0, "temp": 0x00F500B6}, {"id": 1, "temp": 27}]},
        "ctc": {"info": {"temp": 30}, "state": 0}},
        "ipcam": {"rtsp_url": "disable"}, "nozzle_temper": 27.0}
    check("each nozzle: target in the top 16 bits, now in the bottom",
          bp.nozzles(h2d) == [("extruder", 182.0, 245.0),
                              ("extruder1", 27.0, 0.0)], bp.nozzles(h2d))
    check("the nozzle printing: the right one (0) on this H2D print",
          bp.active_nozzle(h2d) == "extruder")
    # An X2D printing on its left nozzle (1): state 274
    x2d = {"device": {"extruder": {"state": 274, "info": [
        {"id": 0, "temp": 47}, {"id": 1, "temp": 0x01180118}]}}}
    check("...the left one (1) on this X2D print",
          bp.active_nozzle(x2d) == "extruder1")
    p2s = {"device": {"extruder": {"state": 1, "info": [
        {"id": 0, "temp": 35}]}, "ctc": {"info": {"temp": 30}}},
        "chamber_temper": 5}
    check("one nozzle (P2S): no extra extruders, no toolhead switch",
          bp.nozzles(p2s) == [] and bp.active_nozzle(p2s) == "")
    check("chamber: the device report's (H2D, P2S), before chamber_temper",
          bp.chamber_temp(h2d) == 30.0 and bp.chamber_temp(p2s) == 30.0)
    check("...else chamber_temper (whether it's real is the harness's to "
          "say)", bp.chamber_temp({"chamber_temper": 31}) == 31.0
          and bp.chamber_temp({}) is None)
    check("LAN Mode Liveview: off, on, or not reported (A1/P1)",
          bp.rtsp_state(h2d) == "off"
          and bp.rtsp_state({"ipcam": {"rtsp_url":
                                       "rtsps://x:322/streaming/live/1"}})
          == "on" and bp.rtsp_state({}) == "")
    check("the X2D is known by name (no serial prefix needed)",
          bp.model_from_modules([{"name": "ota",
                                  "product_name": "Bambu Lab X2D"}])
          == ("x2d", "Bambu Lab X2D"))
    # Each model's harness: Bambu's nozzle names on the two-nozzle
    # models, the chamber sensor; the connector's fallback has neither
    from pushraker import printers
    two = printers.detect(["bambu", "bambu_model h2d", "extruder",
                           "extruder1", bp.CHAMBER_OBJECT], False)
    check("H2D: its harness; Right nozzle (0), Left nozzle (1); the "
          "chamber sensor", two.key == "bambu_h2"
          and tuple(two.toolhead_labels) == ("Right nozzle", "Left nozzle")
          and two.chamber_sensor == bp.CHAMBER_OBJECT
          and two.model_name == "Bambu Lab H2D"
          and bp.CHAMBER_OBJECT not in two.hidden_objects, two.key)
    h2c = printers.detect(["bambu", "bambu_model h2c", "extruder",
                           "extruder1"], False)
    check("a model of the family not checked yet that reports two "
          "nozzles: both named", h2c.key == "bambu_h2"
          and tuple(h2c.toolhead_labels) == ("Right nozzle", "Left nozzle"),
          h2c.key)
    h2s = printers.detect(["bambu", "bambu_model h2s", "extruder"], False)
    check("H2S: the H2 harness, one nozzle (no names)",
          h2s.key == "bambu_h2" and not h2s.toolhead_labels
          and h2s.model_name == "Bambu Lab H2S", h2s.key)
    x2d = printers.detect(["bambu", "bambu_model x2d", "extruder",
                           "extruder1"], False)
    check("X2D: its own harness, both nozzles named",
          x2d.key == "bambu_x2d"
          and tuple(x2d.toolhead_labels) == ("Right nozzle", "Left nozzle"),
          x2d.key)
    one = printers.detect(["bambu", "bambu_model p2s", "extruder",
                           bp.CHAMBER_OBJECT], False)
    check("P2S: its own harness; no nozzle names (one nozzle); the "
          "chamber sensor", one.key == "bambu_p2s"
          and not one.toolhead_labels
          and one.chamber_sensor == bp.CHAMBER_OBJECT
          and one.model_name == "Bambu Lab P2S", one.key)
    x1 = printers.detect(["bambu", "bambu_model x1c", "extruder"], False)
    check("X1 Carbon: the X1 harness, its chamber sensor",
          x1.key == "bambu_x1" and x1.chamber_sensor == bp.CHAMBER_OBJECT
          and x1.model_name == "Bambu Lab X1 Carbon", x1.key)
    P = bambu.FALLBACK
    bare = P(["bambu", "bambu_model p3c", "extruder", "extruder1",
              bp.CHAMBER_OBJECT])
    p1 = printers.detect(["bambu", "bambu_model p1s",
                          bp.CHAMBER_OBJECT], False)
    check("the connector alone: no nozzle names, no chamber sensor (a "
          "model's harness says); the P1S's fixed chamber reading hidden",
          not bare.toolhead_labels and not bare.chamber_sensor
          and bp.CHAMBER_OBJECT in P.hidden_objects
          and not p1.chamber_sensor
          and bp.CHAMBER_OBJECT in p1.hidden_objects)
    check("the model markers are hidden from the values, X2D's too",
          "bambu_model x2d" in P.hidden_objects)
    # The camera: 6000 refused, liveview off: said plainly, RTSP not tried
    from types import SimpleNamespace
    cl = sys.modules[bambu.__name__ + ".client"]
    real = (bp.snapshot, bp.rtsp_snapshot)
    tried = []

    def no6000(*_a, **_k):
        tried.append("6000")
        raise OSError("the camera closed the connection")

    def rtsp(*_a, **_k):
        tried.append("rtsp")
        return b"\xff\xd8jpeg\xff\xd9"
    bp.snapshot, bp.rtsp_snapshot = no6000, rtsp
    try:
        fake = SimpleNamespace(raw=h2d, host="h", code="c", _frame=b"",
                               _live_task=None, _frame_at=0.,
                               _lit_at=float("-inf"))
        try:
            cl.BambuClient.snapshot(fake)
            why = ""
        except Exception as e:
            why = str(e)
        check("6000 closed, LAN Mode Liveview off: says to turn it on",
              why == bp.liveview_off() and tried == ["6000"], why)
        tried.clear()
        fake.raw = {"ipcam": {"rtsp_url": "rtsps://x/streaming/live/1"}}
        check("liveview on: the RTSP picture, port 6000 never tried (it "
              "may time out)",
              cl.BambuClient.snapshot(fake) == b"\xff\xd8jpeg\xff\xd9"
              and tried == ["rtsp"], tried)
        tried.clear()
        fake.raw = {}
        check("a model that says nothing: 6000, then RTSP",
              cl.BambuClient.snapshot(fake) == b"\xff\xd8jpeg\xff\xd9"
              and tried == ["6000", "rtsp"], tried)
    finally:
        bp.snapshot, bp.rtsp_snapshot = real
    try:
        bp.rtsp_snapshot("127.0.0.1", "c", 1)
        why = ""
    except Exception as e:
        why = str(e)
    check("RTSP without the FFmpeg plugin: names the plugin",
          why == bp.no_ffmpeg(), why)
    from pushraker import extensions as exm
    check("an RTSP-only camera is what offers the FFmpeg plugin",
          "rtsp_camera" in P.hidden_objects
          and exm.matches(exm.load_catalog().get("ffmpeg")
                          or {"match": {"objects_any": ["rtsp_camera"]}},
                          ["bambu", "rtsp_camera"]))


def test_protocol(bp):
    print("protocol")
    check("model from the serial number",
          bp.model("0309DA542703256") == ("a1_mini", "Bambu Lab A1 mini")
          and bp.model("03919A000000000")[0] == "a1"
          and bp.model("XYZ")[0] == "")
    check("HMS code and Bambu's text",
          bp.hms_code(301998592, 196609) == "HMS_1200_2200_0003_0001"
          and "Slot3 filament has run out" in bp.hms_text(301998592, 196609))
    check("print error code and text",
          bp.error_code(302022662) == "1200_8006"
          and "Unable to feed filament" in bp.error_text(302022662))
    check("a cancel's print error is known as one",
          0x0300400C in bp.CANCEL_ERRORS
          and "canceled" in bp.error_text(0x0300400C).lower())
    f = bp.read_3mf(os.path.join(FIX, "bambu-cube.gcode.3mf"))
    m = f["meta"]
    check("3MF: the plate's G-code and thumbnail",
          f["plate"] == 1 and f["gcode"] == "Metadata/plate_1.gcode"
          and bp.png_size(f["thumbnail"])[0] > 0, (f["plate"],))
    check("3MF: the slicer's estimate, filament and layers",
          m.get("estimated_time") == 622. and m.get("filament_total") == 290.
          and m.get("filament_weight_total") == .86
          and m.get("layer_count") == 75 and m.get("slicer") == "OrcaSlicer",
          m)
    check("3MF: the objects", f["objects"] == ["Cube", "Cube"], f["objects"])


class FakePrinter:
    """An MQTT client playing the printer: answers pushall with the full
    status, then replays the recording when told."""

    def __init__(self, port):
        import paho.mqtt.client as mqtt
        rows = [json.loads(x) for x in open(
            os.path.join(FIX, "bambu-a1mini-cube.jsonl"))]
        self.full = rows[0]["msg"]
        self.rest = [r["msg"] for r in rows[1:]]
        self.requests = []
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id="fake-printer")
        self.c.on_message = self._msg
        self.c.connect("127.0.0.1", port)
        self.c.subscribe(f"device/{SERIAL}/request")
        self.c.loop_start()

    def _msg(self, _c, _u, msg):
        body = json.loads(msg.payload)
        self.requests.append(body)
        if "pushing" in body:
            # Not waited for here: this runs in paho's own network thread
            self.c.publish(f"device/{SERIAL}/report", json.dumps(self.full))

    def send(self, body):
        self.c.publish(f"device/{SERIAL}/report", json.dumps(body)).wait_for_publish()

    def replay(self, stop_at=None, gap=0.004):
        for m in self.rest:
            self.send(m)
            time.sleep(gap)

    def close(self):
        self.c.loop_stop()
        self.c.disconnect()


def broker(port, cert, key):
    """amqtt over TLS on `port`, in its own thread and loop."""
    from amqtt.broker import Broker
    ready = threading.Event()

    def run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        b = Broker({"listeners": {
            "default": {"type": "tcp", "bind": f"127.0.0.1:{port}"},
            "tls": {"type": "tcp", "bind": f"127.0.0.1:{port + 1}",
                    "ssl": True, "certfile": cert, "keyfile": key}},
            "auth": {"allow-anonymous": True, "plugins": ["auth_anonymous"]},
            "topic-check": {"enabled": False}}, loop=loop)
        loop.run_until_complete(b.start())
        ready.set()
        loop.run_forever()
    threading.Thread(target=run, daemon=True).start()
    ready.wait(10)


async def test_host(bp, tmp):
    print("standalone: a Bambu printer added, its job reported")
    from aiohttp.test_utils import TestClient, TestServer
    from pushraker import extensions as exmod
    from pushraker.standalone import host as hostmod
    cert, key = os.path.join(tmp, "c.pem"), os.path.join(tmp, "k.pem")
    # Like a printer's: issued by "BBL CA" to its serial number
    cakey, cacert = os.path.join(tmp, "ca.key"), os.path.join(tmp, "ca.pem")
    csr = os.path.join(tmp, "c.csr")
    quiet = dict(check=True, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                    "-nodes", "-keyout", cakey, "-out", cacert, "-days", "1",
                    "-subj", "/C=CN/O=BBL Technologies Co., Ltd/CN=BBL CA"],
                   **quiet)
    subprocess.run(["openssl", "req", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", key, "-out", csr, "-subj", f"/CN={SERIAL}"],
                   **quiet)
    subprocess.run(["openssl", "x509", "-req", "-in", csr, "-CA", cacert,
                    "-CAkey", cakey, "-CAcreateserial", "-out", cert,
                    "-days", "1"], **quiet)
    port = free_port()
    broker(port, cert, key)
    # The connector's ports: MQTT over TLS here; the SD card and camera
    # stand-ins
    bp.MQTT_PORT = port + 1
    jpg = b"\xff\xd8 a picture \xff\xd9"
    fetched = []

    def download(host, code, name, dest, limit):
        fetched.append(name)
        shutil.copy(os.path.join(FIX, "bambu-cube.gcode.3mf"), dest)
        return "/" + name
    bp.download = download
    bp.snapshot = lambda host, code, timeout=15.: jpg

    def frames(host, code, stop, timeout=15.):
        n = 0
        while not stop() and n < 50:
            n += 1
            yield jpg
            time.sleep(0.05)
    bp.frames = frames
    printer = FakePrinter(port)
    from pushraker.standalone import scan
    scan.BAMBU_PORT = port + 1
    r = await scan.probe_bambu(None, "127.0.0.1")
    check("found by its certificate, without logging in: serial and model",
          r.get("found") and r.get("kind") == "bambu"
          and r.get("serial") == SERIAL
          and r.get("model") == "Bambu Lab A1 mini", r)

    data = os.path.join(tmp, "data")
    exmod.REGISTRY.install_dir = None
    host = hostmod.Host(data)
    client = TestClient(TestServer(host.app()))
    await client.start_server()
    try:
        r = await client.post("/api/printers", json={
            "kind": "bambu", "name": "A1", "address": "127.0.0.1"})
        check("a Bambu printer needs its serial number",
              r.status == 400 and "serial" in (await r.json())["error"]
              ["message"])
        r = await client.post("/api/printers", json={
            "kind": "bambu", "name": "A1", "address": "127.0.0.1",
            "serial": SERIAL, "access_code": CODE})
        jid = (await r.json())["job"]
        j = {}
        for _ in range(200):
            j = await (await client.get("/api/jobs/" + jid)).json()
            if j.get("done"):
                break
            await parts.pause(.1)
        check("added and connected",
              j.get("done") and not j.get("error")
              and "Connected" in j.get("lines", []), j)
        p = next(iter(host.printers.values()))
        check("kept as a Bambu printer (serial and code as its login)",
              p.conf.get("connector") == "bambu"
              and p.conf["url"] == "bambu://127.0.0.1"
              and p.conf.get("username") == SERIAL
              and p.conf.get("password") == CODE, p.conf)
        comp = p.component
        for _ in range(100):
            if getattr(comp.printer, "key", "") == "bambu_a1":
                break
            await parts.pause(.1)
        check("the A1 harness, by the serial number",
              comp.printer.key == "bambu_a1"
              and comp.printer.model() == "Bambu Lab A1 mini",
              (comp.printer.key, comp.printer.model()))
        s = (await (await client.get("/api/printers")).json())["printers"][0]
        # pushraker's live view (the Live Camera link's bridge)
        pid = s["id"]
        # Adding a Bambu Lab printer whose camera is RTSP asks about the
        # FFmpeg plugin: the page has it with the model's harness
        # (FFmpeg not installed yet: here it runs from the repository)
        reg0 = hostmod.extensions.REGISTRY
        real_inst = reg0.installed
        reg0.installed = lambda i: i != "ffmpeg" and real_inst(i)
        try:
            hs = {h["id"]: h for h in host.harnesses()}
            # (adding and restoring both ask the server, by the serial
            # number: 00M an X1 Carbon, 030 an A1 mini)
            asked = [(await (await client.post("/api/probe", json={
                "kind": "bambu", "serial": sn, "harness": hn})).json())
                for sn, hn in (("00M00A000000001", ""),
                               ("00M00A000000001", "bambu"),
                               ("03000A000000001", ""),
                               ("ZZZ00A000000001", "bambu_h2"))]
        finally:
            reg0.installed = real_inst
        check("adding or restoring a Bambu Lab printer asks about FFmpeg "
              "by its model: an X1 Carbon (also with the generic connector "
              "chosen), not an A1 mini; an unknown serial by the harness "
              "chosen for it",
              [[x["id"] for x in r["plugins"]] for r in asked]
              == [["ffmpeg"], ["ffmpeg"], [], ["ffmpeg"]], asked)
        check("the X1, H2, X2D and P2S harnesses bring the FFmpeg plugin "
              "to the add-printer questions; the A1's doesn't",
              all([x["id"] for x in hs[i]["plugins"]] == ["ffmpeg"]
                  for i in ("bambu_x1", "bambu_h2", "bambu_x2d",
                            "bambu_p2s"))
              and hs["bambu_a1"]["plugins"] == [],
              {i: hs[i]["plugins"] for i in hs if i.startswith("bambu")})
        check("a printer seen for the first time: nothing new, but what "
              "adding it couldn't ask about",
              reg0.hardware_new("first-a", ["ffmpeg", "afc"]) == []
              and reg0.hardware_new("first-b", ["ffmpeg", "afc"],
                                    ["ffmpeg"]) == ["ffmpeg"]
              and reg0.hardware_new("first-b", ["ffmpeg", "afc"],
                                    ["ffmpeg"]) == [])
        reg0.hardware_new("first-a", None)
        reg0.hardware_new("first-b", None)
        # (its settings are read once the printer is known)
        for _ in range(100):
            if comp.settings:
                break
            await parts.pause(.1)
        check("the camera bridge is on from the start (a new printer's "
              "second button is the Live Camera)",
              comp.settings.get("live_camera") == "bridge",
              comp.settings.get("live_camera"))
        from pushraker import settings as cfgmod
        none = cfgmod.bridge_in_use({"buttons": {"slots": [
            {"kind": "auto"}, {"kind": "none"}, {"kind": "auto"}],
            "fault": {"kind": "auto"}}, "live_camera": "bridge"})
        moved = cfgmod.bridge_in_use({"buttons": {"slots": [
            {"kind": "auto"}, {"kind": "none"}, {"kind": "camera"}],
            "fault": {"kind": "auto"}}, "live_camera": ""})
        check("...off when no button is the Live Camera, on when any is",
              none["live_camera"] == "" and moved["live_camera"] == "bridge",
              (none["live_camera"], moved["live_camera"]))
        comp.settings["live_camera"] = ""
        off = await client.get(f"/p/{pid}/live")
        check("...and off, its page doesn't exist", off.status == 404,
              off.status)
        comp.settings["live_camera"] = "bridge"
        page = await client.get(f"/p/{pid}/live")
        check("the live view page", page.status == 200
              and "live.mjpeg" in await page.text(), page.status)
        r = await client.get(f"/p/{pid}/live.mjpeg")
        body = b""
        while body.count(b"--frame") < 3:
            chunk = await r.content.read(4096)
            if not chunk:
                break
            body += chunk
        r.close()
        check("...its MJPEG: the camera's pictures as they are",
              r.headers.get("Content-Type", "").startswith(
                  "multipart/x-mixed-replace")
              and body.count(jpg) >= 2, body[:120])
        # A camera that's RTSP (the X1, H2, X2D and P2S): the bridge
        # shows it through the FFmpeg plugin's live pictures
        cli = comp.server.client
        for _ in range(60):             # (the watcher above has gone)
            if cli._live_task is None or cli._live_task.done():
                break
            await parts.pause(.1)
        real_raw, used = cli.raw, []
        rjpg = b"\xff\xd8rtsp\xff\xd9"

        def rtsp_frames(host, code, stop, timeout=20.):
            used.append((host, code))
            n = 0
            while not stop() and n < 50:
                n += 1
                yield rjpg
                time.sleep(0.05)
        real_rtsp, bp.rtsp_frames = bp.rtsp_frames, rtsp_frames
        real_snap = bp.rtsp_snapshot
        real_video = bp.rtsp_video

        def no_second(*_a, **_k):
            raise AssertionError("a second connection to the camera")
        bp.rtsp_snapshot = no_second
        real_frames = bp.frames
        try:
            cli.raw = dict(real_raw, ipcam={"rtsp_url": "rtsps://x/live"})
            r = await client.get(f"/p/{pid}/live.mjpeg")
            body = b""
            while body.count(b"--frame") < 3:
                chunk = await r.content.read(4096)
                if not chunk:
                    break
                body += chunk
            check("an RTSP camera in the camera bridge: its pictures, "
                  "through the FFmpeg plugin", body.count(rjpg) >= 2
                  and used and used[0][1] == cli.code, body[:80])
            loop = asyncio.get_event_loop()
            shot = await loop.run_in_executor(None, cli.snapshot)
            check("...a notification's picture while someone watches is "
                  "the live view's newest (no second connection)",
                  shot == rjpg, shot[:20])
            r.close()
            for _ in range(60):
                if cli._live_task is None or cli._live_task.done():
                    break
                await parts.pause(.1)

            # ...and its own video, passed on as it is, for a browser
            # that can play it: its type, its header, then each stretch;
            # a second viewer starts with the header too, on the same
            # connection to the camera
            starts = []

            def rtsp_video(host, code, stop, timeout=20.):
                starts.append(1)
                yield ("start", 'video/mp4; codecs="avc1.640028"', b"HEAD")
                n = 0
                while not stop() and n < 200:
                    n += 1
                    yield ("part", b"<%d>" % n)
                    time.sleep(0.05)
            bp.rtsp_video = rtsp_video
            v1 = await client.get(f"/p/{pid}/live.mp4")
            b1 = await v1.content.read(4)
            while b1.count(b">") < 3:
                b1 += await v1.content.read(64)
            v2 = await client.get(f"/p/{pid}/live.mp4")
            b2 = await v2.content.read(4)
            while b2.count(b">") < 2:
                b2 += await v2.content.read(64)
            check("the camera's own video in the camera bridge: its type "
                  "for the browser, the header, then the video in order",
                  v1.headers.get("Content-Type")
                  == 'video/mp4; codecs="avc1.640028"'
                  and b1.startswith(b"HEAD<1><2><3>"), b1[:40])
            check("...a second viewer: the header, then from the newest "
                  "stretch, on the one connection to the camera",
                  b2.startswith(b"HEAD<") and len(starts) == 1
                  and int(b2[5:b2.index(b">")]) >= 3, (b2[:30], starts))
            v1.close()
            v2.close()
            for _ in range(60):
                if cli._video_task is None or cli._video_task.done():
                    break
                await parts.pause(.1)
            check("...and ends when nobody watches",
                  cli._video_task.done())
            page = await (await client.get(f"/p/{pid}/live")).text()
            check("the bridge's page tries the video, with the pictures "
                  "to fall back on", "live.mp4" in page
                  and "live.mjpeg" in page and "ManagedMediaSource" in page)
            check("...the empty picture is out of the way while the "
                  "video plays (it filled the page, the video under it)",
                  "<img hidden" in page
                  and "[hidden]{display:none!important}" in page)
            cli.raw = dict(real_raw)        # (an A1: pictures, no video)
            none = await client.get(f"/p/{pid}/live.mp4")
            check("a camera that sends pictures (the A1, the P1): no "
                  "video, the page shows the pictures", none.status == 404,
                  none.status)
            cli.raw = dict(real_raw, ipcam={"rtsp_url": "rtsps://x/live"})

            # LAN Mode Liveview off: the page says so
            def refused(*_a, **_k):
                raise OSError("refused")
                yield b""
            bp.frames = refused
            cli.raw = dict(real_raw, ipcam={"rtsp_url": "disable"})
            r = await client.get(f"/p/{pid}/live.mjpeg")
            await r.read()
            why = await (await client.get(f"/p/{pid}/live.why")).text()
            check("LAN Mode Liveview off: the bridge's page says to turn "
                  "it on", bp.liveview_off() in why, why)
        finally:
            cli.raw = real_raw
            bp.frames = real_frames
            bp.rtsp_video = real_video
            bp.rtsp_frames, bp.rtsp_snapshot = real_rtsp, real_snap
        check("the printers list shows it connected, by its model",
              s["connected"] and s["harness"] == "bambu_a1"
              and s["model"] == "Bambu Lab A1 mini", s)
        st = await comp._query({"print_stats": None, "extruder": None,
                                "bambu": None})
        units = comp._mmu_units()
        check("the AMS Lite as mmu.ams, slots 1-4 as on the printer",
              units and units[0]["type"] == "ams"
              and units[0]["name"] == "AMS Lite"
              and [x["number"] for x in units[0]["slots"]][:3] == [1, 2, 3]
              and units[0]["slots"][0]["material"] == "PLA", units)
        ext = (await comp._query({"external_spool": None})).get(
            "external_spool") or {}
        check("the external spool as printer.external_spool, not an AMS "
              "unit", ext.get("status") in ("loaded", "ready", "empty")
              and not [u for u in units if u["id"] == "external"], ext)
        check("the AMS auto refill setting read (home_flag bit 10)",
              units[0].get("auto_refill") in (True, False), units[0])
        check("idle, with its temperatures, as Klipper objects",
              st["print_stats"]["state"] == "standby"
              and st["extruder"]["temperature"] > 0
              and st["bambu"]["model"] == "Bambu Lab A1 mini", st)

        sent = []

        async def fake_send(rid, title, body, *a, **k):
            sent.append((rid, title, body, k.get("event")))
        comp._send = fake_send
        # Rows count only where a destination is set up: every one here
        for rid in ("complete", "cancelled", "error", "warning", "shutdown",
                    "layer_started", "first_layer", "progress_25",
                    "progress_50", "progress_75"):
            comp.rows.setdefault(rid, ("snapshot", []))
        # A fault waits this long for the pause it caused (sped up)
        comp.settle_time = .5
        await asyncio.get_event_loop().run_in_executor(None, printer.replay)
        for _ in range(100):
            if any(x[0] == "complete" for x in sent):
                break
            await parts.pause(.2)
        await parts.pause(2)
        rids = [x[0] for x in sent]
        check("print started", "started" in rids, rids)
        check("the job before ended on layer 25, 100%: this one's first "
              "layer, layer complete and percentages all the same",
              [rids.count(x) for x in ("layer_started", "first_layer",
                                       "progress_50", "progress_75")]
              == [1, 1, 1, 1], rids)
        load = [x for x in sent if "1200_8006" in str(x[2])]
        check("the failed filament load: one notification, the pause with "
              "Bambu's code and text", len(load) == 1
              and load[0][0] == "error"
              and (load[0][3] or {}).get("kind") == "paused"
              and "Unable to feed filament" in load[0][2], load)
        check("resumed", "resumed" in rids, rids)
        check("the runout during the end-of-print unload: a warning with "
              "the HMS code and text",
              any(x[0] == "warning" and "HMS_1200_2200_0003_0001" in x[2]
                  and "Slot3" in x[2] for x in sent), sent)
        check("complete", "complete" in rids, rids)
        # The runout with a matching spool, as the A1 mini sent it (from a
        # later recording): Switched to backup spool, not a warning
        comp.rows.setdefault("spool_switch", ("graphic", []))
        n = len(sent)
        printer.send({"print": {"command": "push_status", "hms": [
            {"attr": 301998848, "code": 196610, "action": 0,
             "timestamp": 1}]}})
        for _ in range(30):
            if len(sent) > n:
                break
            await parts.pause(.2)
        new = sent[n:]
        check("Bambu's automatic switch to a matching spool: Switched to "
              "backup spool, from AMS Lite slot 4",
              new and new[0][0] == "spool_switch"
              and new[0][3]["from"]["label"] == "AMS Lite slot 4", new)
        check("the job's file fetched from the SD card",
              fetched and fetched[0] == "Cube.gcode.3mf", fetched)
        hist = await p.client.call("server.history.list", {"limit": 5})
        check("history: the job, completed",
              hist["jobs"] and hist["jobs"][0]["filename"] == "Cube.gcode.3mf"
              and hist["jobs"][0]["status"] == "completed", hist)
        data_, why = await asyncio.get_event_loop().run_in_executor(
            None, comp.printer.snapshot, "camera", {})
        check("the camera picture through the harness", data_ == jpg, why)
        import importlib
        diag = importlib.import_module(
            exmod.REGISTRY.module("bambu").__name__ + ".diagnostics")
        diag.RECORD = 1.
        stages = []
        name, data_ = await diag.collect(
            p.client, {"x": 1}, "test", "A1",
            lambda fn, *a: asyncio.get_event_loop().run_in_executor(
                None, fn, *a), lambda pct, stage: stages.append(
                    (stage, pct)),
            now=datetime.datetime(2026, 12, 24, 3, 5))
        check("diagnostics: named by the time it's given (the settings' "
              "time zone)", name.endswith("-20261224-0305.zip"), name)
        check("diagnostics progress: gathering up to 100%, then "
              "anonymizing up to 100%",
              stages and stages[0][0] == "gathering"
              and ("gathering", 100) in stages
              and stages[-1] == ("anonymizing", 100)
              and stages.index(("gathering", 100)) < next(
                  i for i, x in enumerate(stages) if x[0] == "anonymizing"),
              stages)
        import io
        import zipfile
        z = zipfile.ZipFile(io.BytesIO(data_))
        text = "".join(z.read(n).decode() for n in z.namelist())
        check("diagnostics: state, live messages, the job, no access code "
              "or full serial",
              {"README.txt", "state.json", "mqtt.jsonl", "sdcard.txt",
               "job/Cube.gcode.3mf.json"} <= set(z.namelist())
              and CODE not in text and SERIAL not in text
              and name.endswith(".zip"), (name, z.namelist()))
        check("diagnostics for a new model: the ports, the announcement, "
              "the job's G-code, every module asked for",
              {"ports.txt", "announce.txt", "job/Cube.gcode.3mf.gcode"}
              <= set(z.namelist())
              and "8883 MQTT" in z.read("ports.txt").decode()
              and sum(1 for b in printer.requests if b.get("info", {})
                      .get("command") == "get_version") >= 2,
              z.namelist())
        check("read only: only pushall and get_version were sent",
              {next(iter(b)) for b in printer.requests} <= {"pushing", "info"},
              printer.requests)
        # The end-of-print marker (stage 199, from the slicer's end G-code):
        # complete right then, before the park; FINISH adds no second one
        n = len(sent)
        printer.send({"print": {"command": "push_status",
                                "gcode_state": "RUNNING", "stg_cur": 0,
                                "subtask_name": "Cube", "mc_percent": 99}})
        await parts.pause(.5)
        printer.send({"print": {"command": "push_status", "stg_cur": 199}})
        for _ in range(30):
            if any(x[0] == "complete" for x in sent[n:]):
                break
            await parts.pause(.2)
        check("the end-of-print marker (stage 199): Print complete while "
              "still printing, before the park",
              [x[0] for x in sent[n:]].count("complete") == 1,
              [x[0] for x in sent[n:]])
        printer.send({"print": {"command": "push_status",
                                "gcode_state": "FINISH", "stg_cur": 255}})
        await parts.pause(1.5)
        check("...and FINISH after it sends no second Print complete",
              [x[0] for x in sent[n:]].count("complete") == 1,
              [x[0] for x in sent[n:]])
        # A calibration from the printer's menu, as the A1 mini sent it
        # (print_type "system", auto_cali_for_user_param.gcode: homing,
        # motor noise, its show-off): a calibration, not a print job
        comp.rows.setdefault("calibration", ("none", []))
        printer.send({"print": {"command": "push_status",
                                "gcode_state": "IDLE", "stg_cur": 0,
                                "print_type": "idle"}})
        await parts.pause(1)
        jobs_before = len(p.client.jobs)
        n = len(sent)
        for row in (json.loads(x) for x in open(
                os.path.join(FIX, "bambu-a1mini-calibration.jsonl"))):
            printer.send(row["msg"])
            await asyncio.sleep(.004)
        for _ in range(40):
            if any(x[0] == "calibration" for x in sent[n:]):
                break
            await parts.pause(.2)
        await parts.pause(1)
        new = sent[n:]
        cal = [x for x in new if x[0] == "calibration"]
        check("a calibration from the printer's menu: Calibration complete "
              "(motor noise), no Print started or job",
              len(p.client.jobs) == jobs_before
              and not any(x[0] in ("started", "complete") for x in new)
              and cal and "Motor noise" in cal[0][1]
              and (cal[0][3] or {}).get("calibration", {}).get("result")
              == "complete", [(x[0], x[1]) for x in new])
        # Two at once (vibration compensation, then bed levelling, with a
        # nozzle wipe between): each reported done, the second named next
        printer.send({"print": {"command": "push_status",
                                "gcode_state": "IDLE", "stg_cur": 0,
                                "print_type": "idle"}})
        await parts.pause(1)
        n = len(sent)
        for row in (json.loads(x) for x in open(
                os.path.join(FIX, "bambu-a1mini-calibration-2.jsonl"))):
            printer.send(row["msg"])
            await asyncio.sleep(.004)
        for _ in range(40):
            if len([x for x in sent[n:] if x[0] == "calibration"]) >= 2:
                break
            await parts.pause(.2)
        cal = [x[3]["calibration"] for x in sent[n:]
               if x[0] == "calibration"]
        check("two calibrations at once: vibration compensation complete, "
              "bed levelling next; then bed levelling complete",
              [(c["name"], c["result"], c.get("next")) for c in cal] == [
                  ("Vibration compensation", "complete", "Bed levelling"),
                  ("Bed levelling", "complete", None)], cal)
        client_, was = p.client, dict(p.client.raw)
        printer.send({"print": {"command": "push_status", "made_up": 1,
                                "x": "y" * (2 << 20)}})
        await asyncio.wait_for(p.client._dropped.wait(), 10)
        check("a message far larger than any printer's: hung up on, not "
              "read", "made_up" not in p.client.raw and len(was) > 5,
              len(p.client.raw))
        await asyncio.wait_for(client_.connected.wait(), 30)
        check("...and connected again after it", client_.connected.is_set())
    finally:
        printer.close()
        await client.close()
        for pr in list(host.printers.values()):
            await pr.close()


async def as_async(fn, *args):
    fn(*args)       # (the client's events need a loop)


def two_plates(path):
    """A sliced 3MF with two plates: 100 and 200 layers."""
    import zipfile
    with zipfile.ZipFile(path, "w") as z:
        xml = "<config>"
        for n in (1, 2):
            z.writestr(f"Metadata/plate_{n}.gcode",
                       "; generated by BambuStudio 2.0\n"
                       f"; total layer number: {n * 100}\n")
            z.writestr(f"Metadata/plate_{n}.png", b"\x89PNG plate %d" % n)
            xml += (f'<plate><metadata key="index" value="{n}"/><metadata '
                    f'key="prediction" value="{n * 1000}"/></plate>')
        z.writestr("Metadata/slice_info.config", xml + "</config>")


async def test_jobs(bp, bambu, tmp):
    """Print after print, through the real host and component: the
    printer's messages handed straight to the client (no broker)."""
    print("print jobs: the messages of an evening")
    from pushraker import extensions as exmod
    from pushraker.standalone import host as hostmod
    from pushraker import component as pn
    cm = sys.modules[bambu.__name__ + ".client"]
    real = (cm.BambuClient._connect, bp.download, bp.snapshot,
            getattr(cm, "FILE_AGAIN", 0), cm.QUIET_PUSHALL)
    cube = os.path.join(FIX, "bambu-cube.gcode.3mf")
    two = os.path.join(tmp, "two.3mf")
    two_plates(two)
    with open(os.path.join(FIX, "bambu-a1mini-cube.jsonl")) as f:
        full = json.loads(f.readline())["msg"]["print"]
    link = asyncio.Event()
    link.set()
    card = {"file": cube, "wait": 0., "asked": []}

    def download(host, code, name, dest, limit):
        card["asked"].append(name)
        src = card["file"]
        time.sleep(card["wait"])
        if src is None or (card.get("only") and name != card["only"]):
            return None
        shutil.copy(src, dest)
        return "/" + name

    async def connect(self):
        await link.wait()
        self._dropped = asyncio.Event()
        self.version = {"ota": "1"}
        self._report({"print": dict(full, command="push_status")})
        self._hms_seen = set()
        self._error_seen = int(self.raw.get("print_error") or 0)
        self.connected.set()
        self._subscribed = False
        if self.on_connect:
            await self.on_connect()
    cm.BambuClient._connect = connect
    bp.download, bp.snapshot = download, lambda *a, **k: b"\xff\xd8\xff\xd9"
    cm.FILE_AGAIN = .5
    exmod.REGISTRY.install_dir = None
    host = hostmod.Host(os.path.join(tmp, "jobs"))
    await host.ensure_connector(name="bambu")
    await host.ensure_connector()
    p = await host.add_printer("A1", "127.0.0.1", "", SERIAL, CODE,
                               kind="bambu")
    c, comp, sent = p.client, p.component, []

    async def feed(gap=.05, **kw):
        full.update(kw)
        c._report({"print": dict(kw, command="push_status")})
        await asyncio.sleep(gap)

    async def fake_send(rid, title, body, *a, **k):
        sent.append((rid, body, k.get("event") or {}))

    async def until(cond, wait=8.):
        end = time.monotonic() + wait
        while not cond() and time.monotonic() < end:
            await asyncio.sleep(.05)

    def rids(n=0):
        return [x[0] for x in sent[n:]]

    fresh = dict(print_type="local", print_error=0, plate_idx=0,
                 task_id="0", subtask_id="0")
    try:
        await asyncio.wait_for(c.connected.wait(), 20)
        await until(lambda: getattr(comp.printer, "key", "") == "bambu_a1"
                    and c._subscribed)
        await parts.pause(1)
        comp._send = fake_send
        comp.settle_time = .3

        def rows():
            for rid in ("started", "layer_started", "first_layer",
                        "progress_25", "progress_50", "progress_75",
                        "complete", "cancelled", "error", "warning",
                        "paused", "resumed"):
                comp.rows.setdefault(rid, ("none", []))
        rows()
        want = ["started", "layer_started", "progress_25", "first_layer",
                "progress_50", "progress_75", "complete"]
        for n in range(2):
            at = len(sent)
            c._report({"print": dict(
                command="project_file", result="success", bed_leveling=True,
                auto_bed_leveling=1 + n, flow_cali=True,
                extrude_cali_flag=1, vibration_cali=False)})
            await feed(.6, gcode_state="PREPARE", gcode_file="A.gcode.3mf",
                       subtask_name="A", stg=[1, 3], **fresh)
            ahead = [comp._preprint_line()]
            await feed(.3, gcode_state="RUNNING", layer_num=0,
                       total_layer_num=75, mc_percent=0,
                       stg=[2, 4, 3, 14, 54, 1, 8])
            ahead.append(comp._preprint_line())
            said = "\n📐 Pre-print calibrations selected: "
            check(["its calibrations: bed levelling as it was asked for, "
                   "then the stages the printer announces",
                   "...levelling left to the printer (auto): not said, nor "
                   "the last print's stages"][n], ahead == [
                       [said + "Bed levelling.",
                        said + "Vibration compensation, Bed levelling, "
                        "Flow dynamics calibration."],
                       ["", said + "Vibration compensation, Flow dynamics "
                        "calibration."]][n], ahead)
            if n:
                # (an H2S: the last print's layer once more)
                await feed(.1, layer_num=75)
            for pct, layer in ((10, 0), (20, 1), (26, 2), (30, 3), (51, 30),
                               (76, 60), (97, 75)):
                await feed(.1, mc_percent=pct, layer_num=layer)
            await feed(.5, gcode_state="FINISH", mc_percent=100,
                       gcode_file="", print_type="idle")
            check(["a print: started, first layer, a layer, 25/50/75%, "
                   "complete", "...and the next one the same, the printer "
                   "still saying layer 75, 100% as it starts"][n],
                  rids(at) == want, rids(at))

        # Cancelled while the job's file is still being read
        at = len(sent)
        card["wait"] = 1.
        await feed(.3, gcode_state="PREPARE", gcode_file="B.gcode.3mf",
                   subtask_name="B", **fresh)
        await feed(.1, gcode_state="FAILED", print_error=0x0300400C)
        await until(lambda: len(sent) >= at + 2)
        await parts.pause(.5)
        check("cancelled a moment after it started: Print started, then "
              "Print cancelled, and not printing any more",
              rids(at) == ["started", "cancelled"]
              and comp._status["print_stats"]["state"] == "cancelled",
              (rids(at), comp._status["print_stats"].get("state")))
        card["wait"] = 0.

        # Failed, then its error cleared on the printer's screen
        # (what its start sends may take a while on a busy computer)
        at = len(sent)
        await feed(.6, gcode_state="PREPARE", gcode_file="C.gcode.3mf",
                   subtask_name="C", **fresh)
        await feed(.2, gcode_state="RUNNING", layer_num=1, mc_percent=5)
        await until(lambda: "started" in rids(at)
                    and "layer_started" in rids(at))
        at = len(sent)
        await feed(1., gcode_state="FAILED", print_error=0x03008009)
        await until(lambda: len(sent) > at)
        await feed(.6, print_error=0)
        check("a failed print, its error cleared afterwards: one Error",
              rids(at) == ["error"]
              and c.jobs[-1].status == "error", rids(at))

        # Paused for a fault, then failing with that same fault
        at = len(sent)
        await feed(.6, gcode_state="PREPARE", gcode_file="D.gcode.3mf",
                   subtask_name="D", **fresh)
        await feed(.2, gcode_state="RUNNING", layer_num=2, mc_percent=6)
        await until(lambda: "started" in rids(at)
                    and "layer_started" in rids(at))
        at = len(sent)
        await feed(1., gcode_state="PAUSE", print_error=0x12008006)
        await until(lambda: len(sent) > at)
        paused = rids(at)
        await feed(1., gcode_state="FAILED")
        await until(lambda: len(sent) > at + 1)
        check("paused for a fault: one Error; ending with it: that the "
              "print ended is told too", paused == ["error"]
              and rids(at) == ["error", "error"]
              and [x[2].get("kind") for x in sent[at:]]
              == ["paused", "error"], sent[at:])

        # From Bambu's cloud: the printer downloads the file first
        card["file"] = None
        at = len(sent)
        n = len(card["asked"])
        await feed(.5, gcode_state="PREPARE", gcode_file="E.3mf",
                   subtask_name="E", gcode_file_prepare_percent="10",
                   **dict(fresh, print_type="cloud"))
        early = card["asked"][n:]
        card["file"] = cube
        await feed(1., gcode_file_prepare_percent="100")
        meta = p.component.server.files.meta.get("E.3mf") or {}
        check("a cloud print: its file asked for once the printer has it, "
              "and Pushraker then has its details",
              early == [] and card["asked"][n:] == ["E.3mf"]
              and meta.get("estimated_time") and rids(at) == ["started"],
              (early, card["asked"][n:], meta, rids(at)))
        await feed(.2, gcode_state="RUNNING", layer_num=0, mc_percent=0)
        await feed(.3, gcode_state="FINISH", mc_percent=100, gcode_file="")

        # Its file there only a while after the print began: told at once,
        # its details later
        card["file"] = None
        at = len(sent)
        t = time.monotonic()
        await feed(0., gcode_state="PREPARE", gcode_file="F.gcode.3mf",
                   subtask_name="F", **fresh)
        await until(lambda: len(sent) > at)
        took = time.monotonic() - t
        await feed(.2, gcode_state="RUNNING", layer_num=0, mc_percent=0)
        card["file"] = cube
        await until(lambda: "F.gcode.3mf" in p.component.server.files.meta)
        check("no file on the SD card yet: Print started doesn't wait for "
              "it, and the file is looked for again",
              rids(at) == ["started"] and took < 2
              and "F.gcode.3mf" in p.component.server.files.meta,
              (rids(at), took))
        await feed(.3, gcode_state="FINISH", mc_percent=100, gcode_file="")

        # An X1 names the plate in its own memory
        card.update(only="Box.3mf", asked=[])
        await feed(.8, gcode_state="PREPARE", subtask_name="Box",
                   gcode_file="/data/Metadata/plate_1.gcode",
                   gcode_file_prepare_percent="100",
                   **dict(fresh, print_type="cloud"))
        name = c._status()["print_stats"]["filename"]
        from pushraker.component import shown
        check("an X1's cloud print: named by its project, its file found",
              shown(name) == "Box" and card["asked"] == ["Box.3mf"]
              and (c.files.get(name) or {}).get("gcode"),
              (name, card["asked"]))
        card.pop("only")
        await feed(.3, gcode_state="FINISH", mc_percent=100, gcode_file="")

        # Several plates in one file: the plate the printer names, else
        # the one with the print's layers, else none
        card["file"] = two
        got = []
        for kw, total in ((dict(plate_idx=2), 7), ({}, 200), ({}, 7)):
            await feed(.8, gcode_state="PREPARE", gcode_file="G.gcode.3mf",
                       subtask_name="G", **dict(fresh, **kw))
            await feed(.2, gcode_state="RUNNING", layer_num=0, mc_percent=0,
                       total_layer_num=total)
            await until(lambda: "G.gcode.3mf" in c.files, 4)
            f = c.files.get("G.gcode.3mf") or {}
            got.append((f.get("plate"),
                        (f.get("meta") or {}).get("estimated_time"),
                        bool(f.get("thumbnail"))))
            await feed(.3, gcode_state="FINISH", mc_percent=100,
                       gcode_file="")
        check("a file with two plates: plate 2 as the printer says; by its "
              "layers; unknown: no preview or estimate",
              got == [(2, 2000., True), (2, 2000., True), (0, None, False)],
              got)
        card["file"] = cube

        # Its name a message after its state, the last project's still there
        await feed(.3, gcode_state="PREPARE", **fresh)
        first = c.jobs[-1].filename
        await feed(.3, gcode_file="Late.gcode.3mf", subtask_name="Late")
        check("a job's name that comes after its state: taken then, never "
              "the last job's", (first, c.jobs[-1].filename)
              == ("", "Late.gcode.3mf"), (first, c.jobs[-1].filename))
        await feed(.3, gcode_state="RUNNING", layer_num=0, mc_percent=0)

        # Another print started while disconnected
        await feed(.2, layer_num=40, mc_percent=50)
        n = len(c.jobs)
        link.clear()
        c._dropped.set()
        await until(lambda: not c.connected.is_set())
        full.update(gcode_file="Other.gcode.3mf", subtask_name="Other",
                    layer_num=5, mc_percent=10)
        link.set()
        await asyncio.wait_for(c.connected.wait(), 30)
        await until(lambda: comp._job_filename == "Other.gcode.3mf")
        await parts.pause(.5)
        rows()          # (the settings were read again)
        at = len(sent)
        await feed(.5, gcode_state="FINISH", mc_percent=100, gcode_file="")
        check("another print started while disconnected: a job of its own, "
              "and its end has its own name",
              len(c.jobs) == n + 1
              and c.jobs[-2].status == ""
              and rids(at) == ["complete"]
              and "Other" in str(sent[at][1]), (rids(at), sent[at:], c.jobs[-2].status,
               comp._job_filename, comp._job_active, c._subscribed,
               comp._status["print_stats"]))
        # The same print still running after a reconnect: the same job
        await feed(.5, gcode_state="PREPARE", gcode_file="H.gcode.3mf",
                   subtask_name="H", **fresh)
        await feed(.3, gcode_state="RUNNING", layer_num=3, mc_percent=9)
        n = len(c.jobs)
        link.clear()
        c._dropped.set()
        await until(lambda: not c.connected.is_set())
        link.set()
        await asyncio.wait_for(c.connected.wait(), 30)
        check("...and the same print after a reconnect: the same job",
              len(c.jobs) == n and c.jobs[-1].status == "in_progress")

        # What happened while it couldn't be reached for an hour
        reload = comp._reload

        async def reloaded(*a, **k):
            got = await reload(*a, **k)
            rows()
            return got
        comp._reload = reloaded

        async def away(minutes, **kw):
            c._heard_at -= minutes * 60
            link.clear()
            c._dropped.set()
            await until(lambda: not c.connected.is_set())
            full.update(kw)
            link.set()
            await asyncio.wait_for(c.connected.wait(), 40)
            await until(lambda: c._subscribed)
            await parts.pause(1.)
            rows()

        def body(x):
            return x[1]() if callable(x[1]) else x[1]

        async def begin(name, pct=0, **kw):
            await feed(.6, gcode_state="PREPARE", subtask_name=name,
                       gcode_file=name + ".gcode.3mf", **dict(fresh, **kw))
            await feed(.3, gcode_state="RUNNING", layer_num=pct // 2,
                       mc_percent=pct, mc_remaining_time=1)
        await begin("H", 98)
        at = len(sent)
        await away(300, gcode_state="FINISH", mc_percent=100, layer_num=75,
                   gcode_file="", print_type="idle", mc_remaining_time=0)
        j = c.jobs[-1].record(time.time())
        check("a print that ended while the printer couldn't be reached: "
              "told without a time it took or a time it ended",
              rids(at) == ["complete"] and "Print time" not in body(sent[at])
              and "Ended while" in body(sent[at])
              and sent[at][2]["ended_ago"] == "", sent[at:])
        check("...and counted with no more than was left of it",
              j["end_time"] is None and j["print_duration"] < 70, j)
        await begin("I", 50)
        at = len(sent)
        await away(0, gcode_state="FINISH", mc_percent=100, gcode_file="")
        check("a drop of moments: its print time is told",
              rids(at) == ["complete"] and "Ended while" in body(sent[at])
              and "0m ago" not in body(sent[at])
              and c.jobs[-1].whole, sent[at:])

        await begin("J", 90)
        at, n = len(sent), len(c.jobs)
        first = comp._print["id"]
        await away(60, gcode_state="RUNNING", mc_percent=10, layer_num=5,
                   mc_remaining_time=9)
        check("the same file sent again over the network meanwhile: another "
              "print, and nothing said of how the first ended",
              len(c.jobs) == n + 1 and rids(at) == []
              and comp._print["id"] != first, (sent[at:], len(c.jobs) - n))
        await feed(.2, layer_num=40, mc_percent=55)
        await feed(.5, gcode_state="FINISH", mc_percent=100, gcode_file="")
        check("...its own progress is told, and its end without a print "
              "time (its start wasn't seen)",
              rids(at) == ["progress_50", "complete"]
              and "Print time" not in body(sent[-1]), sent[at:])

        await begin("K", 60, task_id="71", subtask_id="72")
        at = len(sent)
        await away(60, gcode_state="FINISH", mc_percent=100, layer_num=75,
                   task_id="81", subtask_id="82", gcode_file="",
                   subtask_name="L")
        check("another print that is over too: only that one is told, "
              "nothing of the first", rids(at) == ["complete"]
              and c.jobs[-2].status == "" and c.jobs[-1].whole is False,
              sent[at:])

        # Pushraker restarts in the middle of a muted print
        for kw, pct, same in (({}, 62, True), ({}, 10, False), (dict(
                task_id="91", subtask_id="92"), 62, True)):
            await begin("M", 60, **kw)
            comp._mute_set(True)
            comp._print_seen = 0.
            comp._print_saved = -1e9
            await feed(.3, mc_percent=61)
            key = comp._mute["key"]
            kept = pn.whichprint.load(comp._print_path)
            # (started afresh: the connector knows of no print before this)
            c.jobs, c._state = [], ""
            comp._job_active, comp._print = False, kept
            comp._mute = pn.mutemod.load(comp._mute_path)
            await away(0, mc_percent=pct, layer_num=pct // 2)
            check("Pushraker restarted in a muted print: " + (
                "still muted" if same else "another print of the same file, "
                "less far: not muted") + (", by its ids" if kw else ""),
                (comp._mute["key"] == key) is same
                and comp._mute["muted"] is same, (comp._mute, kept,
                                                  comp._print))
            comp._mute_set(False)
            at = len(sent)
            await feed(.5, gcode_state="FINISH", mc_percent=100,
                       gcode_file="")
            check("...and its end has no print time",
                  rids(at) == ["complete"]
                  and "Print time" not in body(sent[at]), sent[at:])

        # Pushraker restarts, and the print ends meanwhile
        async def restarted(followed=True, **kw):
            await parts.pause(.3)
            comp._print_keep()
            kept = pn.whichprint.load(comp._print_path) if followed else None
            c.jobs, c._state = [], ""
            comp._job_active, comp._print = False, kept
            comp._job_hist, comp._kept_due = "", True
            n = len(sent)
            await away(0, **kw)
            await parts.pause(.5)
            return n
        for name, err, rid in (("N", 0, "complete"),
                               ("O", 0x03008009, "error"),
                               ("P", 0x0300400C, "cancelled")):
            await begin(name, 60)
            over = dict(gcode_state="FAILED" if err else "FINISH",
                        print_error=err, gcode_file="",
                        mc_percent=60 if err else 100)
            at = await restarted(**over)
            check(f"ended ({rid}) while Pushraker restarted: told once, "
                  "without a time", rids(at) == [rid]
                  and "Ended while" in body(sent[at])
                  and "Print time" not in body(sent[at]), sent[at:])
            at = await restarted(**over)
            check("...and not again at the next restart", rids(at) == [],
                  sent[at:])
            # (over, it goes by its project's name: a cloud print's file
            # had another)
            comp._print["file"] = name + ".3mf"
            at = await restarted(**over)
            check("...nor when it goes by another name", rids(at) == [],
                  sent[at:])
            at = await restarted(followed=False, **over)
            check("...nor of a print that was never followed",
                  rids(at) == [], sent[at:])
        # (its first look finds it idle; a calibration ends after that)
        at = await restarted(gcode_state="IDLE", print_error=0,
                             print_type="idle")
        c._report({"print": dict(full, command="push_status",
                                 gcode_state="FINISH", mc_percent=100)})
        full.update(gcode_state="FINISH")
        await parts.pause(.5)
        check("something ends that was never a print: no job is made of it",
              not c.jobs and rids(at) == [], (sent[at:], c.jobs))
        await begin("Q", 60)
        at = await restarted(gcode_state="RUNNING", mc_percent=61)
        await feed(.5, gcode_state="FINISH", mc_percent=100, gcode_file="")
        check("still printing after the restart: its end is told once",
              rids(at) == ["complete"], sent[at:])

        # A printer that has gone quiet
        await parts.pause(.5)
        asked = []
        c._pushall = lambda: asked.append(1)
        cm.QUIET_PUSHALL = 8.
        c._heard = time.monotonic() - 61
        await parts.pause(13)
        check("a printer that has gone quiet: asked for its status once "
              "in that time, not every 5 seconds", len(asked) == 1, asked)
    finally:
        link.set()
        (cm.BambuClient._connect, bp.download, bp.snapshot, cm.FILE_AGAIN,
         cm.QUIET_PUSHALL) = real
        for pr in list(host.printers.values()):
            await pr.close()


def test_pause_and_ams(bp, bambu):
    """Why it paused; the AMS from messages that say only a part."""
    print("pause reasons, AMS units and slots")
    from pushraker import printers
    client = sys.modules[bambu.__name__ + ".client"]
    pr = printers.detect(["bambu", "bambu_model p1s"], False)
    code = next(k for k in bp._texts()["device_hms"]
                if "umidity" in bp._text("device_hms", k))
    old = {"attr": int(code[:8], 16), "code": int(code[8:], 16)}

    def why(**b):
        return pr.pause_reason({"bambu": dict(
            b, gcode_state="PAUSE", hms=[old])})
    check("an HMS message there for days isn't why it paused: the user, "
          "the front cover, the failed load are",
          why(stg_cur=16)[1] == "user"
          and why(stg_cur=17)[0] == "Front cover falling"
          and why(stg_cur=0, print_error=0x12008006)[1] == "print_error",
          (why(stg_cur=16), why(stg_cur=17)))
    check("a pause in another stage with no error: no reason made up",
          why(stg_cur=4) is None and why(stg_cur=255) is None,
          why(stg_cur=4))
    with open(os.path.join(FIX, "bambu-a1mini-cube.jsonl")) as f:
        prints = [json.loads(x)["msg"].get("print") for x in f]
    prints = [p for p in prints if isinstance(p, dict)]
    whole = [len(p) for p in prints if client._full_status(p)]
    check("a real print: only the answers with everything are taken for "
          "that, not a change of state", len(whole) == 4
          and min(whole) > 60, whole)
    c = client.BambuClient("bambu://127.0.0.1", username=SERIAL,
                           password=CODE)
    c.connected.set()
    reasons, was, plans = [], None, []
    for p in prints:
        c._report({"print": p})
        b = c._status()["bambu"]
        if [b["gcode_state"], b["preprint"]] not in plans[-1:]:
            plans.append([b["gcode_state"], b["preprint"]])
        if b["gcode_state"] != was and b["gcode_state"] == "PAUSE":
            got = pr.pause_reason({"bambu": b})
            reasons.append(got and got[1])
        was = b["gcode_state"]
    whole = ["vibration", "bed", "flow"]
    check("...its calibrations: what it was started with, then its stages",
          [x for x in plans if x[1]] == [["PREPARE", ["bed"]]] + [
              [s, whole] for s in ("RUNNING", "PAUSE") * 2 + ("RUNNING",)]
          and plans[-1] == ["FINISH", []], plans)
    check("...its failed load: the error, then a pause of the printer's own "
          "with no reason", reasons == ["print_error", None], reasons)
    check("...one that came with the pause is",
          why(stg_cur=16, pause_hms=[old])[1] == "hms")
    c = client.BambuClient("bambu://127.0.0.1", username=SERIAL,
                           password=CODE)
    c.connected.set()
    c._report({"print": {"hms": [old]}})
    c._hms_at = {k: v - 3600 for k, v in getattr(
        c, "_hms_at", {}).items()}
    new = {"attr": 0x07002000, "code": 0x00020001}
    c._report({"print": {"gcode_state": "PAUSE", "hms": [old, new]}})
    check("which came with the pause, from the printer's messages",
          c._status()["bambu"].get("pause_hms") == [new],
          c._status()["bambu"].get("pause_hms"))

    err = {"print": {"gcode_state": "RUNNING", "print_type": "local",
                     "print_error": 0x12008006}}
    c._report(err)
    c._report({"print": {"gcode_state": "PAUSE"}})
    near = c._status()["print_stats"]["exception"]
    c._report(err)
    c._error_at -= 3600
    c._report({"print": {"gcode_state": "PAUSE"}})
    check("a print error that came with the pause is its fault; one there "
          "for an hour isn't", near and near["display"] == "1200_8006"
          and c._status()["print_stats"]["exception"] is None, near)

    def slots():
        return [(u["name"], [(s["number"], s["material"], s["active"])
                             for s in u["slots"]])
                for u in pr.mmu_units({"bambu": c._status()["bambu"]})]

    def ams(units, **kw):
        c._report({"print": {"ams": dict(kw, ams=units)}})
    ams([{"id": "0", "humidity": "4", "tray": [
        {"id": "0", "tray_type": "PLA"}, {"id": "1", "tray_type": "PETG"},
        {"id": "2"}]},
        {"id": "128", "tray": [{"id": "0", "tray_type": "PA"}]}],
        tray_now="128")
    both = [("AMS 1", [(1, "PLA", False), (2, "PETG", False),
                       (3, "", False)]), ("AMS HT 1", [(1, "PA", True)])]
    check("an AMS HT: named so, and its spool the one in use",
          slots() == both, slots())
    ams([{"id": "0", "tray": [{"id": "0", "state": 11}]}])
    ams([{"id": "128", "tray": [{"id": "0", "state": 9}]}])
    check("a message with one slot's id and state: everything else stays",
          slots() == both and c.raw["ams"]["ams"][0]["humidity"] == "4",
          slots())
    ams([{"id": "0", "tray": [{"id": "0", "state": 9}]}])
    ams([], tray_exist_bits="0", power_on_flag=False)
    check("a spool taken out: that slot empty, the others not",
          [x[1] for x in slots()[0][1]] == ["", "PETG", ""], slots())
    ams([], tray_exist_bits="10000", power_on_flag=True)
    check("...as when tray_exist_bits says so",
          [x[1] for x in slots()[0][1]] == ["", "", ""]
          and slots()[1][1][0][1] == "PA", slots())
    ams([], ams_exist_bits="10")
    check("an AMS unplugged: gone", [u[0] for u in slots()] == ["AMS HT"],
          slots())


def raw_client(bambu, serial=SERIAL, family=None):
    """A client that is handed messages; what it reports as a fault is in
    .told."""
    client = sys.modules[bambu.__name__ + ".client"]
    c = client.BambuClient("bambu://127.0.0.1", username=serial,
                           password=CODE)
    c.family = c.family if family is None else family
    c.connected.set()
    c._prefetch = lambda name: None
    c.told = []
    c._call = lambda fn, *a: c.told.append(a[0].get("display"))
    c.notify["notify_exception_notification"] = lambda *a: None
    return c


def test_answers(bp, bambu):
    """The printer answers every command on the topic of its status."""
    print("answers to commands aren't the printer's status")

    def say(c, **kw):
        c._report({"print": dict(kw, command="push_status")})

    def state(c):
        st = c._status()
        return json.dumps([st, c.raw, c.version, c.family, [
            (j.filename, j.ids, j.status, j.plate) for j in c.jobs]],
            sort_keys=True, default=str)
    c = raw_client(bambu)
    with open(os.path.join(FIX, "bambu-a1mini-cube.jsonl")) as f:
        full = json.loads(f.readline())["msg"]["print"]
    c._report({"print": full})
    c._report({"info": {"command": "get_version", "module": [
        {"name": "ota", "sw_ver": "1.2", "project_name": "N1"}]}})
    say(c, gcode_state="PREPARE", gcode_file="A.gcode.3mf",
        subtask_name="A", task_id="11", print_type="local", cfg="20000")
    say(c, gcode_state="RUNNING", mc_percent=40, layer_num=9)
    real = time.time, time.monotonic
    stop = real[0](), real[1]()
    mine = {"gcode_state": "FAILED", "print_error": 0x0300800C, "cfg": "0",
            "subtask_name": "B", "task_id": "99", "subtask_id": "98",
            "gcode_file": "B.gcode.3mf", "home_flag": 0, "stg_cur": 16,
            "nozzle_temper": 1, "mc_percent": 1, "layer_num": 1,
            "plate_idx": 7, "hms": [{"attr": 0x07002000, "code": 0x20001}],
            "ams": {"ams": [], "tray_now": "3", "ams_exist_bits": "0"},
            "lights_report": [{"node": "chamber_light", "mode": "on"}],
            "device": {"ctc": {"info": {"temp": 99}}}, "msg": 0,
            "ams_mapping": [3], "sw_ver": "9", "reason": "x"}
    changed = []
    try:
        time.time, time.monotonic = lambda: stop[0], lambda: stop[1]
        was = state(c)
        kinds = [("print", x) for x in (
            "project_file", "gcode_file", "gcode_line", "pause", "resume",
            "stop", "clean_print_error", "print_option", "print_speed",
            "skip_objects", "calibration", "unload_filament",
            "ams_change_filament", "ams_control", "ams_user_setting",
            "ams_filament_setting", "ams_filament_drying", "ams_get_rfid",
            "extrusion_cali", "extrusion_cali_get", "extrusion_cali_set",
            "extrusion_cali_sel", "flowrate_cali", "set_airduct",
            "set_nozzle_temp", "set_bed_temp", "buzzer_ctrl",
            "something_new")]
        kinds += [("info", x) for x in ("get_version", "something_new")]
        kinds += [("system", x) for x in (
            "get_access_code", "set_accessories", "get_accessories", "sntp",
            "uiop", "ledctrl", "something_new")]
        kinds += [("xcam", "xcam_control_set"), ("mc_print", "push_info"),
                  ("upgrade", "start"), ("upgrade", "get_history"),
                  ("upgrade", "consistency_confirm"), ("pushing", "pushall"),
                  ("camera", "ipcam_record_set"),
                  ("camera", "ipcam_timelapse"), ("update", "name"),
                  ("event", "client.connected"), ("liveview", "init"),
                  ("upload", "start")]
        for kind, command in kinds:
            for result in ("success", "fail"):
                c._report({kind: dict(mine, command=command,
                                      result=result)})
                if state(c) != was or c.told:
                    changed.append((kind, command, result, c.told))
                    was, c.told = state(c), []
    finally:
        time.time, time.monotonic = real
    check("none of them changes anything, whatever is in it", not changed,
          changed)
    # The print that a command starts: its ids and plate, from its answer
    # where the status doesn't say (an A1, until its next full status)
    c = raw_client(bambu)
    say(c, gcode_state="FINISH", gcode_file="", subtask_name="Old",
        task_id="11", subtask_id="12", print_type="cloud")
    start = {"command": "project_file", "subtask_name": "New",
             "task_id": "21", "subtask_id": "22", "use_ams": True,
             "ams_mapping": [2], "param": "Metadata/plate_2.gcode"}

    def begin(result="success"):
        c._report({"print": dict(start, result=result)})
        said = c.raw["task_id"]
        say(c, gcode_state="PREPARE", gcode_file="New.gcode.3mf")
        return said, c.jobs[-1]
    said, job = begin()
    check("the job that a command starts: its ids, plate and slots",
          said == "11" and (job.ids.get("task_id"), job.ids.get(
              "subtask_id"), job.plate, job.slots) == ("21", "22", 2,
                                                       [(0, 2)]),
          (said, job.ids, job.plate, job.slots))
    say(c, gcode_state="FINISH", task_id="31", subtask_id="32")
    _said, job = begin("fail")
    check("...nothing of a refused one", (job.ids.get("task_id"), job.plate,
                                          job.slots) == ("31", 0, None),
          (job.ids, job.plate, job.slots))


def test_odd_numbers(bambu):
    """A number that isn't one (too big, endless) stops nothing: what the
    printer says next is still read."""
    client = importlib.import_module(bambu.__name__ + ".client")
    c = client.BambuClient("bambu://127.0.0.1", username=SERIAL,
                           password=CODE)
    for k in ("print_error", "layer_num", "stg_cur", "nozzle_temper"):
        for v in (10 ** 400, float("inf"), float("nan")):
            try:
                c._report({"print": {"command": "push_status",
                                     "gcode_state": "RUNNING", k: v}})
                got = c._status()["print_stats"]["state"]
            except Exception as e:
                got = repr(e)
            check(f"{k}: {str(v)[:4]}", got == "printing", got)


def test_clock_set(bambu):
    """A Raspberry Pi has no clock of its own: hours off until the network
    has set it, maybe in the middle of a print."""
    print("the computer's clock is set during a print")
    mod = sys.modules[bambu.__name__ + ".client"]
    real, at = (time.time, mod._steady), [1.79e9, 500.]

    def go(s):
        at[0] += s
        at[1] += s

    def say(c, **kw):
        c._report({"print": dict(kw, command="push_status")})
    try:
        time.time, mod._steady = lambda: at[0], lambda: at[1]
        for name, by in (("isn't touched", 0.), ("is set 10 hours forward",
                         36000.), ("is set 2 hours back", -7200.)):
            c = raw_client(bambu)
            c._rejoin = False
            say(c, gcode_state="IDLE", gcode_file="")
            say(c, gcode_state="PREPARE", gcode_file="A.gcode.3mf")
            go(600)
            say(c, gcode_state="RUNNING", mc_percent=1)
            go(1800)
            at[0] += by
            say(c, mc_percent=50)
            mid = c._status()["print_stats"]
            go(1800)
            say(c, gcode_state="FINISH", mc_percent=100)
            go(900)
            end, rec = c._status()["print_stats"], c.jobs[-1].record(at[0])
            check(f"it {name}: an hour of printing is an hour",
                  (mid["print_duration"], mid["total_duration"],
                   end["print_duration"], end["total_duration"],
                   rec["print_duration"], rec["total_duration"])
                  == (1800., 2400., 3600., 4200., 3600., 4200.),
                  (mid, end, rec))
    finally:
        time.time, mod._steady = real


def test_pause_codes(bp, bambu):
    """print_error also says pauses that are no error."""
    print("a pause that somebody made, or the file")
    from pushraker import printers

    def paused(model="a1_mini", **kw):
        c = raw_client(bambu, family=model)
        for st in ("PREPARE", "RUNNING"):
            c._report({"print": {
                "gcode_state": st, "gcode_file": "A.gcode.3mf",
                "print_type": "local", "print_error": 0, "stg_cur": 0}})
        c._report({"print": dict(kw, gcode_state="PAUSE")})
        st = c._status()
        pr = printers.detect(list(st), False)
        why = pr.pause_reason(st)
        c._report({"print": {"gcode_state": "FAILED"}})
        return (st["print_stats"]["exception"], c.told, why and why[1],
                c.jobs[-1].status)
    got = [paused(print_error=0x03008001), paused(print_error=0x03008013),
           paused(stg_cur=30), paused(stg_cur=16)]
    check("no error, and who did it; ended from there: cancelled",
          got == [(None, [], who, "cancelled") for who in (
              "user", "file", "file", "user")], got)
    check("on an H2S, 0300_8001 is the file's",
          [paused(m, print_error=0x03008001)[2] for m in ("h2s", "h2d")]
          == ["file", "user"])
    bad = paused(print_error=0x0300800C)
    check("a real error still is one", bad[0] and bad[1] == ["0300_800C"]
          and bad[2:] == ("print_error", "error"), bad)


def test_two_ams(bp, bambu):
    """Newer models: the unit is in the nozzle's `snow`."""
    print("two AMS, two nozzles")
    from pushraker import printers

    def tray(n, left):
        return {"id": str(n), "tray_type": "PLA", "tray_weight": "1000",
                "remain": left, "tag_uid": f"A{n}{left}", "state": 11}

    def made(model, state, snow, now="0", **kw):
        c = raw_client(bambu, family=model)
        c._report({"print": dict({
            "gcode_state": "RUNNING", "print_type": "local",
            "gcode_file": "A.gcode.3mf", "layer_num": 5,
            "total_layer_num": 50, "home_flag": 0x480,
            "ams": {"tray_now": now, "ams": [
                {"id": "0", "info": "40001001", "tray": [tray(0, 4)]},
                {"id": "1", "info": "40001101", "tray": [tray(0, 80)]}]},
            "device": {"extruder": {"state": state, "info": [
                {"id": n, "temp": 27, "snow": x}
                for n, x in enumerate(snow)]}}}, **kw)})
        return c

    def used(c):
        st = c._status()
        pr = printers.detect(list(st), False)
        return ([(u["name"], s["number"]) for u in pr.mmu_units(st)
                 for s in u["slots"] if s["active"]],
                [(r["unit"], r["left"]) for r in pr.own_spools(st)
                 if r["active"]])
    second = ([("AMS 2", 1)], [("1", 800.)])
    h2d = made("h2d", 0x12, (0xFFFF, 0x100))
    p2s = made("p2s", 1, (0x100,))
    check("an H2D and a P2S that print from the second AMS",
          used(h2d) == used(p2s) == second, (used(h2d), used(p2s)))
    check("nothing loaded (65535, or 255 on an X1C)",
          used(made("h2d", 0x12, (0x100, 0xFFFF))) == ([], [])
          and used(made("x1c", 1, (0xFF,), "255")) == ([], []))
    p2s._report({"print": {"ams": {"tray_now": "0"}}})
    same = used(p2s)
    p2s._report({"print": {"ams": {"tray_now": "255"}}})
    check("a message with tray_now only: the same slot, then none",
          same == second and used(p2s) == ([], []), (same, used(p2s)))
    h2d = made("h2d", 0x12, (0xFFFF, 0x100))
    tools = []
    for state in (0x12, 0xF2, 0x02):
        h2d._report({"print": {"device": {"extruder": {"state": state}}}})
        tools.append(h2d._status()["toolhead"].get("extruder"))
    check("a nozzle change: one, none in between",
          tools == ["extruder1", "extruder1", "extruder"], tools)
    holders = [{"id": "254", "tray_type": "PETG"},
               {"id": "255", "tray_type": "TPU"}]
    spools = [made("h2d", state, snow, "254", vir_slot=holders)._status()
              .get("external_spool") or {} for state, snow in (
                  (0x12, (0xFFFF, 0xFE00)), (0x02, (0xFF00, 0xFFFF)),
                  (0x02, (0x100, 0xFFFF)))]
    check("the external spool of the nozzle in use, and whether it prints",
          [(s.get("material"), s.get("active")) for s in spools]
          == [("PETG", True), ("TPU", True), ("TPU", False)], spools)


def test_codes(bp, bambu):
    """What a code means on this printer."""
    print("codes: a backup spool, the model's own text")
    from pushraker import printers
    def switch(model, code, units):
        pr = printers.detect(["bambu", "bambu_model " + model], False)
        pr._last_status = {"bambu": {"ams": {"ams": [
            {"id": x, "tray": [{"id": "0"}]} for x in units]}}}
        attr = int(code[:8], 16)
        row = pr.fault_row({"id": attr, "display": bp.hms_code(
            attr, int(code[8:], 16))})
        return row and (row[0], row[1]["from"]["label"])
    got = [switch("p1s", "0701200000030002", ("0", "1")),
           switch("h2d", "1802200000030002", ("0", "130")),
           switch("a1", "1200230000030002", ("0",)),
           switch("a1", "1201230000030002", ("0", "1")),
           switch("p1s", "07FF200000030002", ("0",)),
           switch("p1s", "0701200000030001", ("0", "1"))]
    check("Switched to backup spool: an AMS, an AMS HT, an AMS Lite; not a "
          "nozzle's code, nor the runout before it", got == [
              ("spool_switch", "AMS 2 slot 1"),
              ("spool_switch", "AMS HT 3 slot 1"),
              ("spool_switch", "AMS Lite slot 4"),
              ("spool_switch", "AMS Lite 2 slot 4"), None, None], got)

    # Error texts for the model
    texts = [bp.error_text(0x07008006, m) for m in ("p1s", "h2d", "")]
    c = raw_client(bambu, family="p1s")
    pr = printers.detect(["bambu", "bambu_model p1s"], False)
    why = pr.pause_reason({"bambu": {"gcode_state": "PAUSE",
                                     "print_error": 0x07008006}})
    check("an error's text is the one for this model",
          ["AMS Setup" in t for t in texts] == [False, True, False]
          and why[0] == texts[0]
          and c._error_fault(0x07008006, 2)["message"] == texts[0],
          (texts, why))


async def test_job_file_race(bp, bambu, tmp):
    """The job's file read while the same file is started again: the
    read of the job before is cancelled, and whoever waited for it gets
    the new job's file, not a cancellation of their own (23 Dec review)."""
    print("the job's file, the same file started again")
    client_mod = sys.modules[bambu.__name__ + ".client"]
    c = client_mod.BambuClient("bambu://127.0.0.1", username=SERIAL,
                               password="12345678")
    c.cache = os.path.join(tmp, "race")
    go = threading.Event()
    seen = []
    real_dl, real_read = bp.download, bp.read_3mf

    def download(host, code, name, dest, limit):
        seen.append(dest)
        if len(seen) == 1:
            go.wait(5)              # the first read: slow
        shutil.copy(os.path.join(FIX, "bambu-cube.gcode.3mf"), dest)
        return "/" + name
    bp.download = download
    try:
        c._prefetch("cube.gcode.3mf")
        first = c._file_tasks["cube.gcode.3mf"]
        waiter = asyncio.ensure_future(c._file("cube.gcode.3mf"))
        await parts.pause(.2)
        # The same file started again (what _track_job does)
        old = c._file_tasks.pop("cube.gcode.3mf", None)
        old.cancel()
        c._prefetch("cube.gcode.3mf")
        second = c._file_tasks["cube.gcode.3mf"]
        got = await asyncio.wait_for(waiter, 10)
        check("whoever waited for the read that was cancelled gets the "
              "new job's file", bool(got and got.get("gcode"))
              and first.cancelled() and second.done()
              and not second.cancelled(), (got or {}).keys())
        check("...each read wrote a file of its own, and the new read's "
              "entry wasn't taken away by the old one ending",
              len(seen) == 2 and seen[0] != seen[1]
              and "cube.gcode.3mf" in c.files, seen)
        go.set()
        await parts.pause(.5)
        left = [f for f in os.listdir(c.cache) if f != os.path.basename(
            seen[0])]
        check("...only the current job's file on disk",
              left == [os.path.basename(seen[1])], (left, seen))
        # A caller cancelled itself is still cancelled
        c.files.clear()
        go.clear()
        seen.clear()
        w2 = asyncio.ensure_future(c._file("cube.gcode.3mf"))
        await parts.pause(.2)
        w2.cancel()
        try:
            await w2
            mine = False
        except asyncio.CancelledError:
            mine = True
        go.set()
        check("a caller that is cancelled itself: cancelled (the read "
              "goes on for the next one)",
              mine and not c._file_tasks["cube.gcode.3mf"].cancelled())
        await asyncio.wait_for(c._file_tasks["cube.gcode.3mf"], 10)
    finally:
        go.set()
        bp.download, bp.read_3mf = real_dl, real_read


async def test_job_file_memory(bp, bambu, tmp):
    """A plate's G-code is never whole in memory: the 3MF stays on disk
    while its job is the current one, and the G-code is copied out of it
    in pieces (24 Dec; a 3MF can hold hundreds of MB of G-code)."""
    import importlib
    import tracemalloc
    import zipfile
    print("a large plate's G-code")
    client_mod = sys.modules[bambu.__name__ + ".client"]
    diag = importlib.import_module(bambu.__name__ + ".diagnostics")
    MB = 1024 * 1024
    big = os.path.join(tmp, "big.gcode.3mf")
    block = b"G1 X10 Y10 E1\n" * 4096
    head = (b"; generated by OrcaSlicer 2.3.0\n"
            b"; total layer number: 42\n; max_z_height: 8.40\n")
    size = len(head)
    with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as z:
        with z.open("Metadata/plate_1.gcode", "w") as out:
            out.write(head)
            for n in range(450):
                if n == 150:
                    out.write(b"M620 S1A\n")
                    size += 9
                out.write(block)
                size += len(block)
            out.write(b"; the very end\n")
            size += 15
        z.writestr("Metadata/plate_1.png", b"\x89PNG small")
    real = bp.download

    def download(host, code, name, dest, limit):
        shutil.copyfile(big, dest)
        return "/" + name
    bp.download = download
    c = client_mod.BambuClient("bambu://127.0.0.1", username=SERIAL,
                               password="12345678")
    c.cache = os.path.join(tmp, "big-cache")
    path = "/server/files/gcodes/big.gcode.3mf"
    dest = os.path.join(tmp, "big-out", "big.gcode")
    tracemalloc.start()
    try:
        meta = await c._metadata("big.gcode.3mf")
        ok = await c.download(path, dest)
        peak = tracemalloc.get_traced_memory()[1]
        check("its layers and slicer are read from its start",
              meta.get("layer_count") == 42
              and meta.get("slicer") == "OrcaSlicer", meta)
        check("the whole G-code arrives, copied in pieces: "
              f"{size // MB} MB with under 10 MB of memory",
              ok and os.path.getsize(dest) == size and peak < 10 * MB,
              (ok, peak // MB))
        over = os.path.join(tmp, "big-out", "over.gcode")
        ok = await c.download(path, over, MB)
        check("over the limit: refused, nothing left",
              not ok and os.listdir(os.path.dirname(over)) == ["big.gcode"],
              os.listdir(os.path.dirname(over)))
        tracemalloc.reset_peak()
        f = c.files["big.gcode.3mf"]
        text, whole = await asyncio.get_event_loop().run_in_executor(
            None, diag._gcode, f["file"], f["gcode"])
        peak = tracemalloc.get_traced_memory()[1]
        check("diagnostics: its start, filament changes and end, read "
              "line by line", not whole and text.startswith("; generated")
              and "; ----- line 614404 -----\nM620 S1A\n" in text
              and text.endswith("; the very end\n")
              and len(text) < MB and peak < 10 * MB,
              (whole, [x for x in text.splitlines()
                       if not x.startswith("G1")], peak // MB))
        # Its copy deleted by someone (a cache cleared): fetched again
        os.remove(f["file"])
        check("its copy on disk deleted: fetched again",
              await c.download(path, dest))
        # The next job replaces it; closing leaves nothing
        await c._file("next.gcode.3mf")
        check("the next job's file replaces it on disk",
              len(os.listdir(c.cache)) == 1 and list(c.files)
              == ["next.gcode.3mf"], (os.listdir(c.cache), list(c.files)))
        await c.close()
        check("closed: nothing left on disk", os.listdir(c.cache) == [],
              os.listdir(c.cache))
    finally:
        tracemalloc.stop()
        bp.download = real


async def test_rtsp_live():
    """The camera bridge of any camera that only sends RTSP (a Klipper
    printer's webcam), standalone: rtsplive.py."""
    from types import SimpleNamespace
    from pushraker import rtsplive, settings as cfgmod
    print("the camera bridge of an RTSP-only camera")
    asked = []

    def frames(url, stop, timeout=20., secret=""):
        asked.append(("frames", url, secret))
        n = 0
        while not stop() and n < 100:
            n += 1
            yield b"\xff\xd8%d\xff\xd9" % n
            time.sleep(0.03)

    def video(url, stop, timeout=20., secret=""):
        asked.append(("video", url, secret))
        yield ("start", 'video/mp4; codecs="avc1.640028"', b"HEAD")
        n = 0
        while not stop() and n < 100:
            n += 1
            yield ("part", b"<%d>" % n)
            time.sleep(0.03)
    real = rtsplive.plugin
    rtsplive.plugin = lambda needs: SimpleNamespace(frames=frames,
                                                    video=video)
    try:
        url = ["rtsp://user:secret@192.168.1.9:8554/stream"]
        cam = rtsplive.RtspLive(lambda: url[0])
        got = []
        async for jpg in cam.live():
            got.append(jpg)
            if len(got) >= 3:
                break
        vid = []
        async for part in cam.live_video():
            vid.append(part)
            if len(vid) >= 3:
                break
        await parts.pause(.3)
        check("its pictures and its video, the camera's password kept "
              "out of what FFmpeg says",
              len(got) == 3 and got[0][:2] == b"\xff\xd8"
              and vid[0] == ('video/mp4; codecs="avc1.640028"', b"HEAD")
              and vid[1] == b"<1>" and vid[2] == b"<2>"
              and ("video", url[0], "secret") in asked, (got, vid, asked))
        check("...each stops when nobody watches",
              cam._task.done() and cam._vtask.done())
        url[0] = "http://192.168.1.9/snap"
        gone = [x async for x in cam.live_video()]
        check("a camera that isn't RTSP any more: no video, and why",
              gone == [] and "RTSP" in cam.video_error, cam.video_error)
        rtsplive.plugin = real
        url[0] = "rtsp://192.168.1.9/stream"
        reg = rtsplive.extensions.REGISTRY
        try:
            rtsplive.extensions.REGISTRY = SimpleNamespace(
                installed=lambda name: False, module=lambda name: None)
            none = [x async for x in cam.live()]
            check("without the FFmpeg plugin: says to install it",
                  none == [] and cam.live_error == rtsplive.i18n.t(
                      rtsplive.NO_FFMPEG),
                  cam.live_error)
            rtsplive.extensions.REGISTRY = SimpleNamespace(
                installed=lambda name: True,
                module=lambda name: SimpleNamespace(program=lambda: "x"))
            none = [x async for x in cam.live_video()]
            check("with one too old for video: says to update it",
                  none == [] and cam.video_error == rtsplive.i18n.t(
                      rtsplive.OLD_FFMPEG),
                  cam.video_error)
        finally:
            rtsplive.extensions.REGISTRY = reg
        # The camera's address never written whole
        full = "rtsp://user:pa@ss@192.168.1.9:8554/live?token=abc"
        notes = rtsplive._Notes(full)
        notes.append("[rtsp] " + full + ": Connection refused")
        check("the camera's address as written: where it is, nothing of "
              "its login, path or query (a password with @ in it)",
              rtsplive.shown(full) == "rtsp://192.168.1.9:8554/…"
              and rtsplive.shown("nonsense") == "the camera"
              and notes == ["[rtsp] rtsp://192.168.1.9:8554/…: "
                            "Connection refused"], (rtsplive.shown(full),
                                                    list(notes)))
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "ffmpeg_plugin_shown", os.path.join(ROOT, "plugins", "ffmpeg",
                                                "__init__.py"))
        ff = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ff)
        doubt = ("rtsp://192.168.1.5/live?user=admin&password=p@ssword",
                 "rtsp://user:pa/ss@word@192.168.1.9/live",
                 "rtsp://user:p@ss/word@192.168.1.9/live",
                 "rtsp://admin:secretpa")
        check("an @ after the host's place (a password in the query, or "
              "one with a / in a login): nothing of the address is "
              "written, by the bridge or the FFmpeg plugin",
              all(f(u) == "the camera" for u in doubt
                  for f in (rtsplive.shown, ff._shown))
              and ff._shown(full) == "rtsp://192.168.1.9:8554/…",
              [f(u) for u in doubt for f in (rtsplive.shown, ff._shown)])
        check("why FFmpeg stopped: its own reason, without its "
              "summing-up or its \"[rtsp @ 0x…]\" before it",
              ff._why(b"Error opening input files: Connection refused\n",
                      "") == "Connection refused"
              and ff._why(b"[rtsp @ 0x5581] method DESCRIBE failed: 404 "
                          b"Not Found\nError opening input files: Server "
                          b"returned 404 Not Found\n", "")
              == "method DESCRIBE failed: 404 Not Found"
              and ff._why(b"Error opening input file rtsp://x/y: "
                          b"Connection timed out\n", "")
              == "Connection timed out"
              and ff._why(b"", "") == "no picture")
        cut = rtsplive._Notes("rtsp://admin:pw@192.168.1.5/live?token=S3")
        cut.append("open rtsp://admin:…@192.168.1.5/live?token=S3 failed")
        check("a line an older FFmpeg plugin already changed (the "
              "password dotted out): the login name and the query go too",
              list(cut) == ["open rtsp://192.168.1.5/… failed"], list(cut))

        q = "rtsp://192.168.1.5/live?user=admin&password=p@ssword"
        check("what an older FFmpeg plugin wrote wrongly isn't passed "
              "on: part of a password where the host belongs, an "
              "address cut short, a token left after the place",
              rtsplive.scrub("a rtsp://ssword/… b", q) == "a the camera b"
              and rtsplive.scrub("x rtsp://admin:pa y",
                                 "rtsp://admin:pass@h/x")
              == "x the camera y"
              and rtsplive.scrub("x rtsp://admin:…@h/…/live?tok=S3 y",
                                 "rtsp://admin:pw@h/S3/live?tok=S3")
              == "x rtsp://h/… y"
              and rtsplive.scrub("(rtsp://u:p@h:554/x): refused",
                                 "rtsp://u:p@h:554/x")
              == "(rtsp://h:554/…): refused"
              and rtsplive.scrub("open rtsps://bblp:Ab12!! failed",
                                 "rtsps://bblp:Ab12!!@10.0.0.5:322/s")
              == "open the camera failed"
              and rtsplive.scrub("o rtsps://…@10.0.0.5:322/s?pw=abc== x",
                                 "rtsps://bblp:Ab12!!@10.0.0.5:322/s")
              == "o rtsps://10.0.0.5:322/… x")

        # Another camera chosen while one is watched: whoever comes then
        # gets the new camera, not the end of the old one's run
        rtsplive.plugin = lambda needs: SimpleNamespace(frames=frames,
                                                        video=video)
        del asked[:]
        url[0] = "rtsp://192.168.1.9:8554/a"
        cam5 = rtsplive.RtspLive(lambda: url[0])
        one = cam5.live_video()
        first5 = await one.__anext__()
        url[0] = "rtsp://192.168.1.9:8554/b"
        two = []
        async for part in cam5.live_video():
            two.append(part)
            if len(two) >= 2:
                break
        vids = [a[1] for a in asked if a[0] == "video"]
        check("another camera chosen, a viewer opening at once: the new "
              "camera's video from its start",
              first5[1] == b"HEAD" and len(two) == 2 and two[0][1] == b"HEAD"
              and vids == ["rtsp://192.168.1.9:8554/a",
                           "rtsp://192.168.1.9:8554/b"], vids)
        await one.aclose()
        # No camera for a moment (the printer didn't answer one page
        # load): the bridge goes on
        url[0] = "rtsp://192.168.1.9:8554/c"
        cam6 = rtsplive.RtspLive(lambda: url[0])
        n6 = 0
        async for part in cam6.live_video():
            n6 += 1
            if n6 == 2:
                url[0] = ""
            if n6 == 3:
                await parts.pause(.4)
            if n6 >= 8:
                break
        check("no camera listed for a moment: the video goes on",
              n6 >= 8 and not cam6.video_error, (n6, cam6.video_error))
        # ...none for longer than that: it ends (the limits made short)
        was_after = (rtsplive.MOVED_AFTER, rtsplive.GONE_AFTER)
        rtsplive.MOVED_AFTER, rtsplive.GONE_AFTER = .2, .6
        try:
            url[0] = "rtsp://192.168.1.9:8554/c"
            cam8 = rtsplive.RtspLive(lambda: url[0])
            n8, t8 = 0, time.time()
            async for part in cam8.live_video():
                n8 += 1
                if n8 == 2:
                    url[0] = ""
                    t8 = time.time()
            gone_in = time.time() - t8
            check("...no camera for longer than its allowance: the "
                  "bridge ends, later than for another camera chosen",
                  .5 < gone_in < 2.5, gone_in)
        finally:
            rtsplive.MOVED_AFTER, rtsplive.GONE_AFTER = was_after
        # Two who open it in the same moment: both at once (the second
        # once took the run just started for the one before, and waited)
        url[0] = "rtsp://192.168.1.9:8554/c"
        cam9 = rtsplive.RtspLive(lambda: url[0])

        async def first_of(gen):
            t = time.time()
            async for part in gen:
                await gen.aclose()
                return time.time() - t
        # (after one who came and left: that run's stop flag is set)
        await first_of(cam9.live_video())
        await parts.pause(.4)
        took = await asyncio.gather(first_of(cam9.live_video()),
                                    first_of(cam9.live_video()))
        check("two viewers opening in the same moment: neither waits",
              max(took) < 2, took)
        await parts.pause(.4)
        url[0] = "rtsp://192.168.1.9:8554/c"
        # A run that ended keeps its own stop flag: it never stops the next
        old_flag = cam6._stopping["video"]
        await parts.pause(.4)
        seen7 = []
        async for part in cam6.live_video():
            seen7.append(part)
            old_flag[0] = True          # (the old thread, ending late)
            if len(seen7) >= 5:
                break
        check("a run before, ending late, doesn't stop the one after it",
              len(seen7) == 5 and cam6._stopping["video"] is not old_flag,
              len(seen7))
        await parts.pause(.4)

        # FFmpeg fails with the address in what it says
        def bad(u, stop, timeout=20., secret=""):
            raise RuntimeError("could not open " + u)
            yield b""
        rtsplive.plugin = lambda needs: SimpleNamespace(frames=bad, video=bad)
        url[0] = "rtsp://user:secret@192.168.1.9:8554/stream"
        cam2 = rtsplive.RtspLive(lambda: url[0])
        none = [x async for x in cam2.live()]
        nonev = [x async for x in cam2.live_video()]
        check("why it stopped is said without the camera's login",
              none == [] and nonev == [] and cam2.live_error
              and "secret" not in cam2.live_error + cam2.video_error
              and "user" not in cam2.live_error + cam2.video_error,
              (cam2.live_error, cam2.video_error))

        # A viewer who leaves and one who comes at once: the one who
        # comes gets video, not the end of the run that was stopping
        rtsplive.plugin = lambda needs: SimpleNamespace(frames=frames,
                                                        video=video)
        cam3 = rtsplive.RtspLive(lambda: url[0])
        first = []
        async for part in cam3.live_video():
            first.append(part)
            if len(first) >= 2:
                break
        again = []
        async for part in cam3.live_video():
            again.append(part)
            if len(again) >= 2:
                break
        check("leave and come back at once: video again, from its start",
              len(again) == 2 and again[0][1] == b"HEAD"
              and not cam3.video_error, (again, cam3.video_error))
        await parts.pause(.5)
        check("...nothing of the video kept once nobody watches",
              cam3._vtask.done() and cam3._vparts == [], cam3._vparts)

        # A slow viewer: only the last few stretches are ever kept
        made = [0]

        def flood(u, stop, timeout=20., secret=""):
            yield ("start", "video/mp4", b"HEAD")
            while not stop() and made[0] < 5000:
                made[0] += 1
                yield ("part", b"x" * 1000)
        rtsplive.plugin = lambda needs: SimpleNamespace(frames=frames,
                                                        video=flood)
        cam4 = rtsplive.RtspLive(lambda: url[0])
        n, most = 0, 0
        async for part in cam4.live_video():
            n += 1
            await asyncio.sleep(.05)
            most = max(most, len(cam4._vparts))
            if n >= 4:
                break
        check("a slow viewer: however much FFmpeg sends, only the last "
              "few stretches are kept for it",
              made[0] > 20 and most <= rtsplive.VIDEO_KEPT, (made[0], most))
        cam4.close()
        await parts.pause(.5)
    finally:
        rtsplive.plugin = real
    # The Live Camera link of such a camera: pushraker's own page, never
    # the rtsp:// address (no browser opens it; it may hold a password)
    s = cfgmod.defaults("P")
    s["printer_url"] = "http://192.168.1.9"
    s["camera"] = "cam"
    cams = {"cam": {"snapshot": "rtsp://u:pw@192.168.1.9/s",
                    "stream": "rtsp://u:pw@192.168.1.9/s"}}
    with_bridge = cfgmod.live_link(s, cfgmod.Env(
        cameras=cams, bridge_url="http://192.168.1.2:4665/p/p/live"))
    without = cfgmod.live_link(s, cfgmod.Env(cameras=cams))
    check("an RTSP-only camera's Live Camera link is the camera bridge "
          "(standalone); on a printer there's no link, never rtsp://",
          with_bridge == "http://192.168.1.2:4665/p/p/live"
          and without == "", (with_bridge, without))


def test_ffmpeg_frames():
    """The FFmpeg plugin's live pictures (the camera bridge on an RTSP
    camera), with a stand-in for the program."""
    import importlib.util
    import stat
    import tempfile
    print("the FFmpeg plugin's live pictures")
    if os.name == "nt":
        print("  (skipped: the stand-in program is a script)")
        return
    spec = importlib.util.spec_from_file_location(
        "ffmpeg_plugin_test", os.path.join(ROOT, "plugins", "ffmpeg",
                                           "__init__.py"))
    ff = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ff)
    work = tempfile.mkdtemp()
    real = ff.PROGRAM

    def stand_in(body):
        path = os.path.join(work, "ffmpeg")
        with open(path, "w") as f:
            f.write("#!" + sys.executable + "\nimport sys, time\n"
                    "out = sys.stdout.buffer\n" + body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        ff.PROGRAM = path
    try:
        # Three pictures, cut across the pieces they arrive in; the
        # arguments noted, to see what FFmpeg is asked for
        args = os.path.join(work, "args")
        stand_in("open(%r, 'w').write(' '.join(sys.argv[1:]))\n"
                 "a = b'\\xff\\xd8one\\xff\\xd9'\n"
                 "b = b'\\xff\\xd8two\\xff\\xd9'\n"
                 "c = b'\\xff\\xd8three\\xff\\xd9'\n"
                 "for piece in (a[:3], a[3:] + b[:1], b[1:] + c):\n"
                 "    out.write(piece); out.flush(); time.sleep(.1)\n"
                 "time.sleep(60)\n" % args)
        got = []
        t0 = time.monotonic()
        for jpg in ff.frames("rtsps://u:code@h/live", lambda: len(got) >= 3,
                             timeout=10, secret="code"):
            got.append(jpg)
        asked = open(args).read()
        check("each picture whole, however the pieces arrive; it ends "
              "when nobody watches",
              got == [b"\xff\xd8one\xff\xd9", b"\xff\xd8two\xff\xd9",
                      b"\xff\xd8three\xff\xd9"]
              and time.monotonic() - t0 < 5, got)
        check("FFmpeg is asked for one picture a second, as JPEGs, over "
              "TCP", "-rtsp_transport tcp" in asked and "-r 1 " in asked
              and "image2pipe" in asked and "mjpeg" in asked, asked)
        # Nobody watching while the camera is silent: ended all the same
        stand_in("time.sleep(60)\n")
        watching = [True]
        threading.Timer(.6, lambda: watching.__setitem__(0, False)).start()
        t0 = time.monotonic()
        none = list(ff.frames("rtsp://h/live", lambda: not watching[0],
                              timeout=30))
        check("...also while the camera is sending nothing",
              none == [] and time.monotonic() - t0 < 5,
              time.monotonic() - t0)
        # The camera's own video, repacked (nothing decoded): the MP4's
        # boxes put back together however the pieces arrive
        def box(name, body=b""):
            return (len(body) + 8).to_bytes(4, "big") + name + body
        head = box(b"ftyp", b"isom") + box(b"moov", box(
            b"trak", b"....avc1" + box(b"avcC", bytes([1, 0x64, 0, 0x28]))))
        p1 = box(b"moof", b"one") + box(b"mdat", b"x" * 300)
        p2 = box(b"moof", b"two") + box(b"mdat", b"y" * 200)
        stand_in("open(%r, 'w').write(' '.join(sys.argv[1:]))\n"
                 "data = %r\n"
                 "for i in range(0, len(data), 37):\n"
                 "    out.write(data[i:i + 37]); out.flush(); time.sleep(.01)\n"
                 "time.sleep(60)\n" % (args, head + p1 + p2))
        got = []
        for item in ff.video("rtsps://u:code@h/live", lambda: len(got) >= 3,
                             timeout=10, secret="code"):
            got.append(item)
        asked = open(args).read()
        check("the camera's video passed on: its type and header first, "
              "then each stretch whole",
              got == [("start", 'video/mp4; codecs="avc1.640028"', head),
                      ("part", p1), ("part", p2)], [x[:2] for x in got])
        check("...copied, not decoded: no processor time to speak of",
              "-c:v copy" in asked and "frag_keyframe" in asked
              and "-f mp4" in asked and "-tag:v" not in asked, asked)
        # H.265 named hev1 (Safari wants hvc1): asked for again, renamed
        hv = bytes([1, 1, 0x60, 0, 0, 0, 0xB0, 0, 0, 0, 0, 0, 120])
        hhead = box(b"ftyp", b"isom") + box(b"moov", box(
            b"trak", b"....hev1" + box(b"hvcC", hv)))
        stand_in("open(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                 "data = %r if '-tag:v' in sys.argv else %r\n"
                 "out.write(data); out.flush(); time.sleep(60)\n"
                 % (args, hhead.replace(b"hev1", b"hvc1") + p1, hhead + p1))
        open(args, "w").close()
        got = []
        for item in ff.video("rtsp://h/live", lambda: len(got) >= 2,
                             timeout=10):
            got.append(item)
        runs = open(args).read().strip().split("\n")
        check("H.265: named the way every browser takes (hvc1), its type "
              "as browsers write it",
              len(runs) == 2 and "-tag:v hvc1" in runs[1]
              and got[0][1] == 'video/mp4; codecs="hvc1.1.6.L120.B0"'
              and b"hvc1" in got[0][2] and got[1] == ("part", p1),
              (runs, got[0][1] if got else None))
        stand_in("out.write(%r); out.flush(); time.sleep(60)\n"
                 % (box(b"ftyp", b"isom") + box(b"moov", b"mp4v")))
        try:
            list(ff.video("rtsp://h/live", lambda: False, timeout=5))
            why = ""
        except RuntimeError as e:
            why = str(e)
        check("a video that's neither H.264 nor H.265: said",
              why == "the camera's video isn't H.264 or H.265", why)
        if hasattr(os, "getpriority"):
            stand_in("import os\nopen(%r, 'w').write(str(os.getpriority("
                     "os.PRIO_PROCESS, 0)))\ntime.sleep(60)\n" % args)
            n = [0]

            def soon():
                n[0] += 1
                return n[0] > 4
            list(ff.frames("rtsp://h/live", soon, timeout=10))
            check("FFmpeg is started at the lowest CPU priority, whoever "
                  "starts it", open(args).read() == "19", open(args).read())
        # A camera that sends nothing
        try:
            list(ff.frames("rtsp://h/live", lambda: False, timeout=1))
            why = ""
        except RuntimeError as e:
            why = str(e)
        check("a camera that sends nothing: said, after the wait",
              why == "the camera sent no picture in 1 s", why)
        # FFmpeg's own reason, the access code taken out
        stand_in("sys.stderr.write('rtsps://bblp:hunter2@h: 401 "
                 "Unauthorized\\n'); sys.exit(1)\n")
        try:
            list(ff.frames("rtsps://bblp:hunter2@h/live", lambda: False,
                           timeout=5, secret="hunter2"))
            why = ""
        except RuntimeError as e:
            why = str(e)
        check("FFmpeg's own reason, without the access code",
              "401 Unauthorized" in why and "hunter2" not in why, why)
    finally:
        ff.PROGRAM = real
        shutil.rmtree(work, ignore_errors=True)


def test_models_found(bp):
    """What a printer's announcement, serial number and own answer say of its
    model."""
    from pushraker.standalone import scan as scanmod
    pkt = (b"NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\n"
           b"Server: UPnP/1.0\r\nLocation: 192.168.1.50\r\n"
           b"NT: urn:bambulab-com:device:3dprinter:1\r\n"
           b"USN: 030900TEST00001\r\nDevModel.bambu.com: N1\r\n"
           b"DevName.bambu.com: Workshop A1\r\n"
           b"DevConnect.bambu.com: lan\r\n"
           b"DevVersion.bambu.com: 01.03.30.01\r\n\r\n")
    e = scanmod.announce_entry("192.168.1.50", scanmod.parse_announce(pkt))
    check("a Bambu announcement: its serial, model, name and firmware",
          e["serial"] == "030900TEST00001" and e["model"] ==
          "Bambu Lab A1 mini" and e["hostname"] == "Workshop A1"
          and e["firmware"] == "01.03.30.01" and e["mode"] == "lan", e)
    x2 = scanmod.announce_entry("192.168.1.51", scanmod.parse_announce(
        pkt.replace(b"030900TEST00001", b"ZZZ900TEST00002")
        .replace(b"DevModel.bambu.com: N1", b"DevModel.bambu.com: N6")))
    check("a model its serial number doesn't name, by the code it "
          "announces: the X2D (N6), with its harness",
          x2["model"] == "Bambu Lab X2D" and x2["harness"] == "bambu_x2d"
          and scanmod.bambu_identify("ZZZ900TEST00002")["model"]
          == "Bambu Lab printer", x2)
    check("the X2D by its serial number (20P), with its harness",
          scanmod.bambu_identify("20P900TEST00003")["model"]
          == "Bambu Lab X2D"
          and scanmod.bambu_identify("20P900TEST00003")["harness"]
          == "bambu_x2d" and bp.model("20P900TEST00003")
          == ("x2d", "Bambu Lab X2D"))
    check("...and by the code it gives once connected",
          bp.model_from_modules([{"name": "ota", "project_name": "N6"}])
          == ("x2d", "Bambu Lab X2D"))
    check("the X1, H2S, H2C and H2D Pro by the codes Bambu Studio has for "
          "them, announced or once connected",
          [(scanmod.BAMBU_CODES[k][0], bp.PROJECTS[k][0]) for k in (
              "BL-P001", "BL-P002", "C13", "O1S", "O1C", "O1C2", "O1E")]
          == [(m, m) for m in ("x1c", "x1", "x1e", "h2s", "h2c", "h2c",
                               "h2d_pro")])
    check("other SSDP traffic is ignored",
          scanmod.parse_announce(b"NOTIFY * HTTP/1.1\r\nNT: upnp:rootdevice"
                                 b"\r\n\r\n") == {})
    from pushraker import printers
    pr = printers.detect(["bambu", "bambu_model p3c", "extruder"], False)
    check("a Bambu model with no harness: what every Bambu has "
          "(no Klipper, AMS, model name)",
          pr.key == "bambu" and pr.klipper is False
          and pr.model() == "Bambu Lab P3C" and pr.mmu_word == "AMS",
          (pr.key, pr.model()))
    pr = printers.detect(["bambu", "bambu_model p1s"], False)
    check("the P1S: the P1 harness, its full AMS",
          pr.key == "bambu_p1" and pr.ams_name == "AMS"
          and pr.model() == "Bambu Lab P1S", (pr.key, pr.model()))
    pr = printers.detect(["bambu", "bambu_model a1_mini"], False,
                         harness="bambu")
    check("the generic Bambu Lab connector chosen for an A1 mini: no "
          "harness, what every Bambu has", pr.key == "bambu"
          and pr.klipper is False, pr.key)
    pr.objects = ["bambu", "bambu_model a1_mini", "heater_bed"]
    check("no Klipper: Printer on and Klipper restarted aren't on the page",
          {"printer_on", "klipper_restart"} <= pr.missing_rows()
          and "reconnected" not in pr.missing_rows(), pr.missing_rows())
    pr = printers.detect(["bambu", "bambu_model a2l"], False)
    check("the A2L: the A1 harness (experimental for it)",
          pr.key == "bambu_a1", pr.key)
    check("the model from the code the printer reports (N1: A1 mini; "
          "N9: A2L), its product name before that",
          bp.model_from_modules([{"name": "ota", "project_name": "N1"}])
          == ("a1_mini", "Bambu Lab A1 mini")
          and bp.model_from_modules([{"name": "esp32",
                                      "project_name": "N9"}])[0] == "a2l"
          and bp.model_from_modules([{"name": "ota",
                                      "product_name": "Bambu Lab P2S"}])
          == ("p2s", "Bambu Lab P2S")
          and bp.model_from_modules([{"name": "mc"}]) is None)
    pr = printers.detect(["bambu", "bambu_model a1_mini"], False)
    check("the A1 mini: its own harness",
          pr.key == "bambu_a1" and pr.model() == "Bambu Lab A1 mini"
          and pr.prep_minutes == 6, (pr.key, pr.model()))


def main():
    try:
        import paho.mqtt.client  # noqa: F401
        import amqtt  # noqa: F401
    except ImportError:
        if sys.version_info < (3, 10):
            # amqtt (the stand-in printer's broker) needs Python 3.10
            print("skipped: the stand-in printer needs Python 3.10+ (amqtt)")
            sys.exit(0)
        print("needs paho-mqtt and amqtt (pip install paho-mqtt amqtt)")
        sys.exit(1)
    from pushraker import extensions as exmod
    exmod.REGISTRY.install_dir = None
    bambu = exmod.REGISTRY.module("bambu")
    bp = sys.modules[bambu.__name__ + ".protocol"]
    with tempfile.TemporaryDirectory() as race_tmp:
        for t, args in (
                (test_protocol, (bp,)), (test_new_models, (bp, bambu)),
                (test_ffmpeg_frames, ()), (test_rtsp_live, ()),
                (test_pause_and_ams, (bp, bambu)),
                (test_answers, (bp, bambu)), (test_clock_set, (bambu,)),
                (test_pause_codes, (bp, bambu)), (test_codes, (bp, bambu)),
                (test_two_ams, (bp, bambu)),
                (test_jobs, (bp, bambu, race_tmp)),
                (test_job_file_race, (bp, bambu, race_tmp)),
                (test_job_file_memory, (bp, bambu, race_tmp)),
                (test_models_found, (bp,))):
            if not parts.wanted(t.__name__):
                continue
            if inspect.iscoroutinefunction(t):
                asyncio.run(t(*args))
            elif t in (test_protocol, test_new_models, test_ffmpeg_frames,
                       test_models_found):
                t(*args)
            else:
                asyncio.run(as_async(t, *args))
    if parts.wanted("test_host"):
        tmp = tempfile.mkdtemp()
        try:
            asyncio.run(test_host(bp, tmp))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
