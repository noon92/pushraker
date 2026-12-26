#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings page against the real component, on a stand-in U1 (the
test suite's fakes): for looking at the page and clicking through it, in any language that has
a file (docs/translating.md).

    python3 tests/serve_page.py [port]     # http://127.0.0.1:7813/

SERVE_PRINTER=bambu: a stand-in Bambu Lab P1S with an AMS, in place of the
U1 (bambu_no_ams: without one).

The CodeMirror plugin isn't installed at first, and installs from this
checkout. SERVE_CODEMIRROR=before: left by a version from before it was a
plugin, and no network. SERVE_TURN=1: the camera "case" is mounted upside
down and turned in Fluidd, "nozzle" on its side with its video from another
device (SERVE_PHOTO: its picture). /test/printing?on=1 (on=): the printer prints.
"""

import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.argv = sys.argv[:1] + sys.argv[1:2]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import codemirror_files  # noqa: E402
import test_pushraker as T  # noqa: E402  (sets up the stand-in Moonraker)

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 7813
WEB = os.path.join(HERE, "..", "src", "pushraker", "web", "index.html")


def u1_state():
    T.reset_world()
    T.STATE.update({
        "heater_bed": {"temperature": 54.7, "target": 60.0, "power": 0.62},
        "temperature_sensor cavity": {"temperature": 31.2},
        "temperature_host host": {"temperature": 48.0},
        "tmc2240 stepper_x": {"temperature": 48.1},
        "tmc2240 stepper_y": {"temperature": 46.3},
        "tmc2209 stepper_z": {"temperature": None, "run_current": 0.8},
        "fan": {"speed": 0.55, "rpm": None},
        "heater_fan e0_nozzle_fan": {"speed": 1.0, "rpm": 6100},
        "fan_generic cavity_fan": {"speed": 0.3, "rpm": None},
        "purifier": {"exhaust_fan": {"speed": 0.4}, "inner_fan":
                     {"speed": 1.0}, "inner_fan_rpm": 3200},
        "homing_precise_corexy": {"use_calibration_origin": True},
        "led cavity_led": {"color_data": [[0.0, 0.0, 0.0, 0.0]]},
        "filament_switch_sensor e0_filament": {"filament_detected": True,
                                               "enabled": True},
        "machine_state_manager": {"main_state": 0, "action_code": 0},
        "ace": {"head_source": {"1": {"ace_index": 0, "slot": 2}},
                "aces": []},
    })
    for i, n in enumerate(("extruder", "extruder1", "extruder2",
                           "extruder3")):
        T.STATE[n] = {"temperature": 219.8 if i != 2 else 25.0,
                      "target": 220.0 if i != 2 else 0.0, "power": 0.31,
                      "nozzle_diameter": 0.4}
    T.STATE["print_task_config"] = {
        "extruder_map_table": [0, 1, 2, 3],
        "filament_type": ["PLA", "PETG", "TPU", "NONE"],
        "filament_vendor": ["Snapmaker", "Elegoo", "eSun", ""],
        "filament_sub_type": ["SnapSpeed", "", "LW", ""],
        "filament_color_rgba": ["FFFFFFFF", "000000FF", "F98C36FF", ""],
        "filament_exist": [True, True, True, False],
        "filament_spool_id": [0, 0, 0, 0]}
    T.STATE["print_stats"] = T.ps("standby")


def bambu_state(ams):
    T.reset_world()
    del T.STATE["print_task_config"]
    tray = {"id": "0", "remain": 64, "tag_uid": "A100", "tray_uuid": "A100",
            "tray_type": "PLA", "tray_sub_brands": "PLA Basic",
            "tray_color": "F98C36FF", "tray_weight": "1000"}
    T.STATE.update({
        "extruder": {"temperature": 219.8, "target": 220.0},
        "heater_bed": {"temperature": 54.7, "target": 60.0},
        "bambu_model p1s": {"name": "Bambu Lab P1S"},
        "bambu": {"gcode_state": "IDLE", "home_flag": 0x480, "ams": {
            "ams": [{"id": "0", "info": "1001", "tray": [tray]}]
            if ams else [], "tray_now": "255"}},
        **({"ams_humidity": {"units": [{
            "id": "0", "percent": None, "level": "B", "drying": False}]}}
           if ams else {}),
        "print_stats": T.ps("standby")})


async def make():
    kind = os.environ.get("SERVE_PRINTER") or ""
    if kind.startswith("bambu"):
        bambu_state(kind == "bambu")
    else:
        u1_state()
    server = T.Server()
    # Two webcams, their snapshots served by this server (the sample
    # render and a grey frame)
    server.extra_components = {"webcam": T.Webcams([
        T.Webcam("case", f"http://127.0.0.1:{PORT}/webcam/case.jpg", "/webcam/webrtc"),
        T.Webcam("nozzle", f"http://127.0.0.1:{PORT}/webcam/nozzle.jpg", "/webcam2/webrtc")])}
    if os.environ.get("SERVE_TURN"):
        case, nozzle = server.extra_components["webcam"].cams
        case.rotation, nozzle.rotation = 180, 90
        nozzle.stream_url = "http://10.9.8.7/live"
        nozzle.service = "mjpegstreamer"
    data = os.path.join(T.WORK, "data")
    os.makedirs(os.path.join(data, "config"), exist_ok=True)
    old = os.environ.get("SERVE_CODEMIRROR") == "before"
    codemirror_files.apart(T.pn.extensions.REGISTRY, codemirror_files.github(
        lambda: old, lambda: float(os.environ.get("SERVE_SLOW") or 0)))
    if old:
        codemirror_files.before(os.path.join(data, "pushraker", "codemirror"))
    c = T.pn.PushNotifications(T.Config(server, dict(name="U1-martha")))
    await server.handlers["server:klippy_ready"]()
    c._ace_on = True
    T.pn.obicomod.LINK.attach(c._obico)
    T.pn.hassmod.LINK.attach(c._hass)
    return server, c


LOOP = asyncio.new_event_loop()
threading.Thread(target=LOOP.run_forever, daemon=True).start()
SERVER, COMP = asyncio.run_coroutine_threadsafe(make(), LOOP).result()


def call(path, method, args):
    handler = SERVER.endpoints.get(path)
    if handler is None:
        return 404, {"error": {"code": 404, "message": "not here"}}
    try:
        res = asyncio.run_coroutine_threadsafe(
            handler(T.WebRequest(method, args)), LOOP).result(60)
        return 200, {"result": res}
    except Exception as e:
        return getattr(e, "status_code", 500), \
            {"error": {"code": 400, "message": str(e)}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/webcam/"):
            return self._send(200, open(
                os.environ.get("SERVE_PHOTO") or os.path.join(
                    HERE, "..", "src", "pushraker", "web",
                    "sample-render.jpg"), "rb").read(), "image/jpeg")
        if path == "/test/printing":
            COMP._status.setdefault("print_stats", {})["state"] = \
                "printing" if self.path.endswith("on=1") else "standby"
            return self._send(200, {})
        if path.startswith("/server/") or path.startswith("/machine/"):
            from urllib.parse import parse_qsl, urlsplit
            args = dict(parse_qsl(urlsplit(self.path).query))
            return self._send(*call(path, "GET", args))
        # (as Pushraker serves it: its texts filled in, in the language
        # the address asks for (?klingon), else the one chosen in the
        # page's own list)
        from urllib.parse import parse_qsl, urlsplit
        from pushraker import extensions, i18n
        asked = i18n.by_argument(dict(parse_qsl(
            urlsplit(self.path).query, keep_blank_values=True)))
        with open(WEB, encoding="utf-8") as f:
            page = extensions.docs_links(f.read())
        self._send(200, i18n.localize(
            page, asked or i18n.language()).encode("utf-8"), "text/html")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        args = json.loads(self.rfile.read(n) or b"{}")
        self._send(*call(self.path.split("?")[0], "POST", args))


print(f"http://127.0.0.1:{PORT}/", flush=True)
ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
