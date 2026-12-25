# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A stand-in Anycubic Kobra in LAN mode, by the public descriptions of
its protocol (harnesses/anycubic/NOTICE.md): GET /info and POST /ctrl on
one port, its own MQTT broker (3.1.1, TLS) on another, and the camera's
FLV. The order of a print's messages is that of the whole print recorded
on a Kobra S1 (firmware 2.7.2.7, "bridge" there); every value is made up.

The login is encrypted by the openssl program, not by our own code."""

import asyncio
import base64
import hashlib
import json
import os
import socket
import ssl
import subprocess
import threading
import urllib.parse

TOKEN = "0123456789abcdefFEDCBA9876543210"
SEAL = "seal-of-16-bytes"
SERIAL = "TESTCN00000001"
DEVICE = "00112233445566778899aabbccddeeff"
USER, PASSWORD = "userTest01", "passTest0123456"
HOST = "127.0.0.1"


def md5(s):
    return hashlib.md5(s.encode()).hexdigest()


def certificate(folder, name="printer"):
    cert, key = (os.path.join(folder, name + e) for e in (".pem", ".key"))
    if not os.path.exists(cert):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                        "-nodes", "-keyout", key, "-out", cert, "-days", "2",
                        "-subj", f"/CN={name}"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return cert, key


def encrypt(text):
    return base64.b64encode(subprocess.run(
        ["openssl", "enc", "-aes-128-cbc", "-K", TOKEN[16:32].encode().hex(),
         "-iv", SEAL.encode().hex()], input=text.encode(),
        capture_output=True, check=True).stdout).decode()


class Strict:
    """A broker that takes nobody's certificate, and says so as OpenSSL
    does before it hangs up (asyncio's servers hang up without a word)."""

    def __init__(self, port, ctx):
        self.ctx = ctx
        self.sockets = [socket.create_server((HOST, port))]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                s, _ = self.sockets[0].accept()
            except OSError:
                return
            s.settimeout(3)
            try:
                self.ctx.wrap_socket(s, server_side=True).close()
            except OSError:
                pass
            s.close()

    def close(self):
        try:
            self.sockets[0].shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sockets[0].close()


class Kobra:
    def __init__(self, folder, model_id="20025", name="Anycubic Kobra S1",
                 ace=1):
        self.folder, self.model_id, self.name = folder, model_id, name
        self.lan, self.limit = True, None       # connections it takes
        self.needs_cert = False     # "maker": one that it doesn't give out
        self.hang_up = False        # ends a connection before its login
        self.newest = False         # one place: whoever comes last has it
        self.pieces = 1             # its HTTP answers come in so many
        self.kick = False           # ends every connection at once
        self.serial = SERIAL
        self.clients, self.asked, self.logins = [], [], []
        self.http = self.broker = None
        self.port = self.mqtt = 0
        self.quiet = False          # doesn't answer
        self.lights = {2: 0}        # its lights, by its own number
        self.light_code = 200       # another: refused; None: no answer
        self.project = self.last = None
        self.pushed_last = True     # last_project kept up to date
        self.files = {}
        self.camera = None          # FLV bytes
        self.temp = {"curr_nozzle_temp": 25, "target_nozzle_temp": 0,
                     "curr_hotbed_temp": 24, "target_hotbed_temp": 0}
        self.boxes = [self.box(i) for i in range(ace)]
        self.n = 0

    @staticmethod
    def box(i, model=40001):
        return {"id": i, "status": 1, "model_id": model, "auto_feed": 1,
                "loaded_slot": -1, "temp": 30, "humidity": 0,
                "feed_status": {"code": 200, "type": -1},
                "drying_status": {"status": 0, "target_temp": 0,
                                  "duration": 0, "remain_time": 0},
                "slots": [
                    {"index": 0, "type": "PLA", "color": [255, 0, 0],
                     "sku": "AHPLRD-101", "status": 5,
                     "consumables_percent": 0},
                    {"index": 1, "type": "PETG", "color": [0, 0, 255],
                     "sku": "", "status": 5},
                    {"index": 2, "type": "PLA", "color": [0, 0, 0],
                     "sku": "", "status": 4},
                    {"index": 3, "type": "", "color": [0, 0, 0], "sku": "",
                     "status": 4}]}

    # -- on and off --

    async def on(self):
        self.http = await asyncio.start_server(self._http, HOST, self.port)
        self.port = self.http.sockets[0].getsockname()[1]
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*certificate(self.folder))
        if self.needs_cert:
            ctx.verify_mode = ssl.CERT_REQUIRED
            ctx.load_verify_locations(certificate(
                self.folder, "maker" if self.needs_cert == "maker"
                else "client")[0])
        if self.needs_cert == "maker":
            self.broker = Strict(self.mqtt, ctx)
        else:
            self.broker = await asyncio.start_server(
                self._mqtt, HOST, self.mqtt, ssl=ctx)
        self.mqtt = self.broker.sockets[0].getsockname()[1]

    async def off(self):
        for s in (self.http, self.broker):
            if s:
                s.close()
        self.http = self.broker = None
        self.drop()

    def drop(self):
        for w in list(self.clients):
            w.transport.abort()
        self.clients = []

    async def power_cut(self):
        await self.off()
        self.project = self.last = None

    # -- HTTP --

    def about(self):
        d = {"ctrlType": "lan" if self.lan else "cloud", "cn": self.serial,
             "usn": "uuid:fdm:AA-BB-CC-DD-EE-FF", "modelId": self.model_id,
             "modelName": self.name, "deviceType": "fdm",
             "deviceName": "Workshop of Robin"}
        if self.lan:
            # (another host's address: it must not be followed)
            d.update(token=TOKEN, ctrlInfoUrl="http://192.0.2.9:%d/ctrl"
                     % self.port)
        return d

    async def _http(self, r, w):
        try:
            head = (await r.readuntil(b"\r\n\r\n")).decode()
            method, path = head.split()[:2]
            self.asked.append((method, path.split("?")[0]))
            status, body = 200, b""
            if path == "/info":
                body = json.dumps(self.about()).encode()
            elif path.startswith("/ctrl") and method == "POST":
                body = json.dumps(self._login(dict(urllib.parse.parse_qsl(
                    path.partition("?")[2])))).encode()
            elif path.startswith("/live/") and self.camera:
                w.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"
                        + self.camera)
                await w.drain()
                await asyncio.sleep(3)
                return
            else:
                status = 404
            w.write(b"HTTP/1.1 %d x\r\nContent-Type: text/plain\r\n"
                    b"Content-Length: %d\r\n\r\n" % (status, len(body)))
            size = len(body) // self.pieces + 1
            for at in range(0, len(body), size):
                w.write(body[at:at + size])
                await w.drain()
                if self.pieces > 1:
                    await asyncio.sleep(.1)
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            w.close()

    def _login(self, q):
        self.logins.append(q.get("did"))
        if q.get("sign") != md5(md5(TOKEN[:16]) + q["ts"] + q["nonce"]) or \
                len(q["nonce"]) != 6 or len(q["did"]) != 32:
            return {"code": 19001, "message": "sign"}
        if self.limit is not None and len(self.clients) >= self.limit:
            return {"code": 19002, "message": "limit"}
        got = {"broker": f"mqtts://192.0.2.9:{self.mqtt}", "username": USER,
               "password": PASSWORD, "deviceId": DEVICE,
               "modelName": self.name}
        cert, key = certificate(self.folder, "client")
        with open(cert) as c, open(key) as k:
            got.update(devicecrt=c.read(), devicepk=k.read())
        return {"code": 200, "message": "success", "data": {
            "token": SEAL, "info": encrypt(json.dumps(got))}}

    # -- MQTT --

    async def _mqtt(self, r, w):
        async def packet():
            kind = (await r.readexactly(1))[0]
            size = shift = 0
            while True:
                b = (await r.readexactly(1))[0]
                size |= (b & 127) << shift
                shift += 7
                if not b & 128:
                    return kind, await r.readexactly(size)

        def part(b, at):
            n = int.from_bytes(b[at:at + 2], "big")
            return b[at + 2:at + 2 + n], at + 2 + n
        try:
            _kind, b = await packet()
            if self.hang_up:
                w.transport.abort()
                return
            _who, at = part(b, 10)
            user, at = part(b, at)
            word, at = part(b, at)
            full = self.limit is not None and len(self.clients) >= self.limit
            ok = (user.decode(), word.decode()) == (USER, PASSWORD) and \
                not full
            w.write(bytes([0x20, 2, 0, 0 if ok else 5]))
            await w.drain()
            if not ok:
                return
            if self.newest:
                self.drop()
            self.clients.append(w)
            if self.kick:
                await asyncio.sleep(.2)
                w.transport.abort()
                return
            while True:
                kind, b = await packet()
                if kind >> 4 == 8:
                    topic, _ = part(b, 2)
                    assert topic.decode() == self.reports() + "/#", topic
                    w.write(bytes([0x90, 3]) + b[:2] + b"\0")
                elif kind >> 4 == 3:
                    topic, at = part(b, 0)
                    self._question(topic.decode(), json.loads(b[at:]))
                elif kind >> 4 == 12:
                    w.write(b"\xd0\0")
                elif kind >> 4 == 14:
                    return
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if w in self.clients:
                self.clients.remove(w)
            w.close()

    def reports(self):
        return ("anycubic/anycubicCloud/v1/printer/public/"
                f"{self.model_id}/{DEVICE}")

    def _question(self, topic, body):
        assert topic == ("anycubic/anycubicCloud/v1/web/printer/"
                         f"{self.model_id}/{DEVICE}/{body['type']}"), topic
        self.asked.append((body["type"], body["action"]))
        if self.quiet:
            return
        kind = body["type"]
        self.send("response", None, raw={"type": "", "action": "",
                                         "code": 0, "msgid": body["msgid"]})
        if (kind, body["action"]) == ("info", "query"):
            self.info()
        elif (kind, body["action"]) == ("multiColorBox", "getInfo"):
            self.send(kind, {"multi_color_box": self.boxes}, "getInfo",
                      "success")
        elif (kind, body["action"]) == ("peripherie", "query"):
            self.send(kind, {"camera": 1, "multiColorBox":
                             int(bool(self.boxes)), "udisk": 0}, "query")
        elif kind == "light" and self.light_code is not None:
            if self.light_code != 200:
                self.send(kind, None, body["action"], "failed",
                          self.light_code, "refused")
            elif body["action"] == "query":
                self.send(kind, {"lights": [
                    {"type": t, "status": s, "brightness": 100 * s}
                    for t, s in self.lights.items()]}, "query")
            else:
                d = body["data"]
                self.lights[d["type"]] = d["status"]
                self.send(kind, d, "control")
        elif (kind, body["action"]) == ("file", "fileDetails"):
            name = body["data"]["filename"]
            if name in self.files:
                self.send(kind, dict(self.files[name], filename=name,
                                     root="local"), "fileDetails")

    def send(self, kind, data, action="report", state="done", code=200,
             msg="done", raw=None):
        self.n += 1
        body = raw or {"type": kind, "action": action, "timestamp": self.n,
                       "msgid": f"m{self.n}", "state": state, "code": code,
                       "msg": msg, "data": data}
        topic = (self.reports() + (
            "/response" if raw else f"/{kind}/report")).encode()
        load = len(topic).to_bytes(2, "big") + topic + json.dumps(
            body).encode()
        size, n = b"", len(load)
        while True:
            size += bytes([n % 128 | (128 if n > 127 else 0)])
            n //= 128
            if not n:
                break
        for w in self.clients:
            try:
                w.write(b"\x30" + size + load)
            except OSError:
                pass

    def info(self):
        live = "live/tok3n" if self.model_id in ("20028", "20030") else "flv"
        self.send("info", {
            "printerName": "Workshop of Robin", "model": self.name,
            "ip": "192.0.2.9", "version": "2.7.2.7",
            "state": "busy" if self.project else "free",
            "urls": {"fileUploadurl": "http://192.0.2.9:18910/gcode_upload"
                     "?s=UPLOADSECRET",
                     "rtspUrl": f"http://192.0.2.9:{self.port}/{live}"},
            "temp": self.temp, "print_speed_mode": 2, "fan_speed_pct": 40,
            "aux_fan_speed_pct": 0, "box_fan_level": 0,
            "project": self.project,
            "last_project": None if self.project and self.pushed_last
            else self.last, "features": {}})

    # -- a print --

    def step(self, word, action="start", code=200, msg="", quiet=False,
             **changes):
        """The print goes to its next state: its "print" report, and what
        "info" says from now on."""
        if self.project is None:
            self.project = {
                "remain_time": 60, "curr_layer": 0, "total_layers": 100,
                "supplies_usage": 0, "print_time": 0, "progress": 0,
                "state": "", "pause": 0, "filename": "cube.gcode.3mf",
                "task_id": -1, "localtask": "", "project_type": 2}
        p = self.project
        p.update(changes, state=word, pause=1 if word == "paused" else 0)
        if not quiet:
            d = {k: v for k, v in p.items() if k not in (
                "state", "pause", "task_id", "project_type")}
            self.send("print", dict(d, taskid=str(p["task_id"])), action,
                      word, code, msg)
        if word in ("finished", "stoped", "failed"):
            if self.pushed_last:
                self.last = dict(p, progress=100 if word == "finished"
                                 else p["progress"])
            self.project = None

    def reset(self, **k):
        self.project = None
        self.step("auto_leveling", quiet=True, **k)
