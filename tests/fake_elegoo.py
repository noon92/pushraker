# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Stand-in Elegoo printers, by the sources in harnesses/elegoo/NOTICE.md:

  CentauriCarbon   SDCP v3 over a WebSocket: attributes, the status (sent
                   when something changes, or asked for), a print's record,
                   the picture, five connections at most, and a "crash" on
                   any command the real one isn't known to take, or one that
                   doesn't name its own board id (but Cmd 1, which may
                   have an empty one: its own web page asks like that)
  Centauri2        an MQTT broker of its own (Broker): login, registration,
                   PING, requests by method, what changed pushed
  Broker           MQTT 3.1.1, as much as that needs (QoS 0)

A print is told what to do: begin(), printing(layer), pause(reason),
resume(), complete(), cancel(), error(), power_cut(). What isn't known of
the real ones (NOTICE.md, Not known) isn't played."""

import asyncio
import base64
import fnmatch
import json
import struct
import time
import uuid

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwAD"
    "hgGAWjR9awAAAABJRU5ErkJggg==")
JPG = b"\xff\xd8\xff\xe0 a picture \xff\xd9"
BOARD = "48551d180103147000001c0000000000"
SERIAL = "F01TEST00000001"


async def camera_server(printer):
    """MJPEG on a port of its own."""
    async def serve(r, w):
        printer.camera_open += 1
        printer.camera_total += 1
        try:
            await r.readuntil(b"\r\n\r\n")
            w.write(b"HTTP/1.1 200 OK\r\nContent-Type: multipart/"
                    b"x-mixed-replace; boundary=foo\r\n\r\n")
            left = asyncio.ensure_future(r.read(1))
            while not left.done():
                if not printer.camera_off:
                    w.write(b"--foo\r\nContent-Type: image/jpeg\r\n\r\n"
                            + JPG + b"\r\n")
                await w.drain()
                await asyncio.wait([left], timeout=.05)
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            printer.camera_open -= 1
            w.close()
    return await asyncio.start_server(serve, printer.address,
                                      printer.camera_port)


async def udp_server(printer, port, answer):
    class Udp(asyncio.DatagramProtocol):
        def connection_made(self, t):
            self.t = t

        def datagram_received(self, data, addr):
            said = answer(data)
            if said:
                self.t.sendto(said, addr)
    t, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        Udp, local_addr=(printer.address, port))
    return t


class CentauriCarbon:
    """A Centauri Carbon. `parks`: the state it shows all through a print
    (13, or 20 as firmware 1.4.46 does). `keeps_end`: whether "complete"
    is still there at the next look."""
    KNOWN = (0, 1, 321, 386, 403)

    def __init__(self, parks=13, keeps_end=True, pushes=True,
                 model="Centauri Carbon", board=BOARD):
        self.parks, self.keeps_end, self.pushes = parks, keeps_end, pushes
        self.model, self.board = model, board
        self.sockets, self.asked, self.crashed = set(), [], False
        self.off = False
        self.port = self.camera_port = 0
        self.address = "127.0.0.1"
        self.camera_open = self.camera_total = 0
        self.camera_off = False
        self.camera = None
        self.answers_scan = False   # (firmware 1.4.49 doesn't)
        self.udp_port, self.udp_asked = 0, 0
        self.light_ack = 0          # Cmd 403's answer; None: none
        self.light_asked = []       # what came with it
        self.light_toggles = False  # it switches over, whatever came
        self.camera_ack = 0         # Cmd 386's answer
        self.camera_asked = 0
        self.mute = False           # doesn't answer Cmd 1 without its id
        self.silent = False         # never says by itself what it is
        self.no_records = False     # doesn't answer Cmd 321
        self.opened = 0             # WebSockets, ever
        self.udp = None
        self.reason = 0
        self.records = {}
        self.clock = 0.         # its clock, less the real one
        self.status = {
            "CurrentStatus": [0], "TimeLapseStatus": 0, "PlatFormType": 0,
            "TempOfHotbed": 24.1, "TempOfNozzle": 25.3, "TempOfBox": 24.5,
            "TempTargetHotbed": 0, "TempTargetNozzle": 0,
            "TempTargetBox": 0, "CurrenCoord": "202.00,264.50,24.59",
            "CurrentFanSpeed": {"ModelFan": 0, "AuxiliaryFan": 0,
                                "BoxFan": 0},
            "ZOffset": 0.0, "LightStatus": {"SecondLight": 1,
                                            "RgbLight": [0, 0, 0]},
            "PrintInfo": {"Status": 0, "CurrentLayer": 0, "TotalLayer": 0,
                          "CurrentTicks": 0, "TotalTicks": 0,
                          "Filename": "", "TaskId": "",
                          "PrintSpeedPct": 100, "Progress": 0}}

    @property
    def info(self):
        return self.status["PrintInfo"]

    async def start(self):
        from fakeweb import web
        app = web.Application()
        app.router.add_get("/websocket", self._ws)
        app.router.add_get("/board-resource/thumb.png", self._thumb)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.address, self.port)
        await site.start()
        self.port = site.port
        if self.camera is None:
            self.camera = await camera_server(self)
            self.camera_port = self.camera.sockets[0].getsockname()[1]
        if self.answers_scan:
            await self.answer_udp()

    async def answer_udp(self):
        """M99999 answered from now on."""
        def answer(d):
            self.udp_asked += 1
            return json.dumps({"Id": "x", "Data": {
                "Name": "Anna's printer", "MachineName": self.model,
                "MainboardID": self.board, "MainboardIP": "192.168.1.77",
                "FirmwareVersion": "V1.1.46"}}).encode() \
                if d == b"M99999" else b""
        self.udp = await udp_server(self, self.udp_port, answer)
        self.udp_port = self.udp.get_extra_info("sockname")[1]

    async def close(self):
        await self.drop()
        await self.runner.cleanup()
        self.camera.close()
        if self.udp is not None:
            self.udp.close()

    async def drop(self):
        for ws in list(self.sockets):
            await ws.close()
            self.sockets.discard(ws)        # (its handler ends in a moment)

    async def _thumb(self, _r):
        from fakeweb import web
        return web.Response(body=PNG, content_type="image/png")

    async def _ws(self, request):
        from fakeweb import WSMsgType, web
        if self.off:
            raise web.HTTPServiceUnavailable()
        if len(self.sockets) >= 5:
            return web.Response(status=500, text="too many client")
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.add(ws)
        self.opened += 1
        try:
            # (pycentauri: by itself when idle or printing, not when paused
            # or stopped by an error)
            if not self.silent and self.info["Status"] not in (5, 6, 14):
                await ws.send_str(self._attributes())
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    break
                if m.data == "ping":
                    self.asked.append("ping")
                    await ws.send_str("pong")
                    continue
                await self._asked(ws, json.loads(m.data))
        finally:
            self.sockets.discard(ws)
        return ws

    async def _asked(self, ws, d):
        cmd, data = d["Data"]["Cmd"], d["Data"]["Data"]
        self.asked.append(cmd)
        board = d["Data"]["MainboardID"]
        if not board and cmd == 1 and self.mute:
            return
        if cmd not in self.KNOWN or \
                board != self.board and (board or cmd != 1) or \
                d["Topic"] != "sdcp/request/" + board:
            self.crashed = True
            await self.drop()
            return
        answer = {"Ack": 0}
        if cmd == 403:
            light = data.get("LightStatus")
            if set(data) != {"LightStatus"} or light not in (
                    {"SecondLight": True, "RgbLight": [0, 0, 0]},
                    {"SecondLight": False, "RgbLight": [0, 0, 0]}) or \
                    not isinstance(light["SecondLight"], bool):
                # (not as the printer's own web page sends it)
                self.crashed = True
                return
            self.light_asked.append(light["SecondLight"])
            if self.light_ack is None:
                return
            answer = {"Ack": self.light_ack}
            if self.light_ack == 0:
                on = not self.status["LightStatus"]["SecondLight"] \
                    if self.light_toggles else light["SecondLight"]
                self.status["LightStatus"] = dict(light, SecondLight=int(on))
        if cmd == 386:
            self.camera_asked += 1
            answer = {"Ack": self.camera_ack}
            if data != {"Enable": 1}:
                self.crashed = True
                return
            if self.camera_ack == 0:
                self.camera_off = False
                answer["VideoUrl"] = "192.168.1.77:3031/video"
        if cmd == 321 and self.no_records:
            return
        if cmd == 321:
            answer["HistoryDetailList"] = [
                dict(self.records[i]) for i in data["Id"]
                if i in self.records]
        await ws.send_str(json.dumps({
            "Id": d["Id"], "Data": {
                "Cmd": cmd, "Data": answer,
                "RequestID": d["Data"]["RequestID"],
                "MainboardID": self.board, "TimeStamp": self.now()},
            "Topic": f"sdcp/response/{self.board}"}))
        if cmd in (0, 403):
            await ws.send_str(self._status())
        if cmd == 1:
            await ws.send_str(self._attributes())

    def _attributes(self):
        return json.dumps({"Attributes": {
                "Name": "Anna's printer", "MachineName": self.model,
                "BrandName": "ELEGOO", "ProtocolVersion": "V3.0.0",
                "FirmwareVersion": "V1.4.49", "XYZsize": "256x256x256",
                "MainboardIP": "192.168.1.77", "MainboardID": self.board,
                "NumberOfVideoStreamConnected": 0,
                "MaximumVideoStreamAllowed": 1, "NetworkStatus": "wlan",
                "MainboardMAC": "00:11:22:33:44:55", "UsbDiskStatus": 0,
                "CameraStatus": 1, "RemainingMemory": 123455},
                "MainboardID": self.board, "TimeStamp": self.now(),
                "Topic": f"sdcp/attributes/{self.board}"})

    def now(self):
        return int(time.time() + self.clock)

    def _status(self):
        # (some firmware writes the length in front)
        text = json.dumps({"Status": self.status, "MainboardID": self.board,
                           "TimeStamp": self.now(),
                           "Topic": f"sdcp/status/{self.board}"})
        return f"{len(text)}{text}"

    async def push(self, machine=None, info=None, **top):
        if machine is not None:
            self.status["CurrentStatus"] = [machine]
        self.info.update(info or {})
        self.status.update(top)
        if self.pushes:
            for ws in list(self.sockets):
                await ws.send_str(self._status())

    # -- a print --

    async def begin(self, name="/local/benchy.gcode", layers=50,
                    seconds=3600):
        task = str(uuid.uuid4())
        self.reason = 0
        self.records[task] = {
            "Thumbnail": f"http://192.168.1.77:{self.port}"
                         "/board-resource/thumb.png",
            "TaskName": name, "BeginTime": self.now(), "EndTime": 0,
            "TaskStatus": 0, "SliceInformation": {
                "total_layer_numbers": layers, "print_time": seconds},
            "AlreadyPrintLayer": 0, "TaskId": task, "ErrorStatusReason": 0}
        # (the last print's layer and time are still there for a moment)
        await self.push(1, {"Status": 18, "Filename": name, "TaskId": task},
                        TempTargetNozzle=220, TempTargetHotbed=60)
        self.info.update(TotalLayer=layers, TotalTicks=seconds,
                         CurrentLayer=0, CurrentTicks=0, Progress=0)
        await self.push(1, {"Status": 16})
        return task

    async def printing(self, layer):
        n = self.info["TotalLayer"]
        await self.push(1, {
            "Status": self.parks, "CurrentLayer": layer,
            "CurrentTicks": self.info["TotalTicks"] * layer / n + .25,
            "Progress": int(100 * layer / n)}, TempOfNozzle=219.6,
            TempOfHotbed=59.8)

    def _record(self, **k):
        self.records[self.info["TaskId"]].update(k)

    async def pause(self, reason=0):
        self._record(ErrorStatusReason=reason)
        await self.push(1, {"Status": 5})
        await self.push(1, {"Status": 6})

    async def resume(self):
        self._record(ErrorStatusReason=0)
        for s in (12, 16, 20, self.parks):
            await self.push(1, {"Status": s})

    async def _over(self, state, status, reason=0):
        self._record(TaskStatus=status, ErrorStatusReason=reason,
                     EndTime=self.now(),
                     AlreadyPrintLayer=self.info["CurrentLayer"])
        gone = {"Filename": "", "TaskId": "", "Progress": 0}
        if self.keeps_end:
            await self.push(0, dict(gone, Status=state),
                            TempTargetNozzle=0, TempTargetHotbed=0)
        else:
            await self.push(0, dict(gone, Status=0),
                            TempTargetNozzle=0, TempTargetHotbed=0)

    async def complete(self):
        self.info["CurrentTicks"] = self.info["TotalTicks"]
        self.info["CurrentLayer"] = self.info["TotalLayer"] - 1
        await self._over(9, 1)

    async def cancel(self):
        await self.push(1, {"Status": 7})
        await self._over(8, 3)

    async def error(self, reason):
        """Stopped by an error, and nobody resumes it."""
        self._record(ErrorStatusReason=reason)
        await self.push(1, {"Status": 14})

    async def give_up(self, reason):
        await self._over(14, 2, reason)

    async def power_cut(self, how=0):
        """Off in the middle of a print; on again it is idle and has no
        print. `how`: what its record then says."""
        self.off = True
        await self.drop()
        self._record(TaskStatus=how)
        self.status["CurrentStatus"] = [0]
        self.info.update(Status=0, Filename="", TaskId="", CurrentLayer=0,
                         TotalLayer=0, CurrentTicks=0, TotalTicks=0,
                         Progress=0)


class Broker:
    """MQTT 3.1.1 with QoS 0. on_message(topic, payload): what a client
    published."""

    def __init__(self, user, password, on_message, address="127.0.0.1",
                 tls=None):
        self.address, self.tls = address, tls
        self.user, self.password, self.on_message = user, password, on_message
        self.clients = {}       # writer -> [filters]
        self.ids = {}           # writer -> client id
        self.port = 0
        self.logins = []

    async def start(self):
        self.srv = await asyncio.start_server(self._client, self.address,
                                              self.port, ssl=self.tls)
        self.port = self.srv.sockets[0].getsockname()[1]

    async def stop(self):
        self.srv.close()
        self.drop()

    def drop(self):
        for w in list(self.clients):
            w.close()
        self.clients.clear()

    @staticmethod
    async def _packet(r):
        head = (await r.readexactly(1))[0]
        size, shift = 0, 0
        while True:
            b = (await r.readexactly(1))[0]
            size |= (b & 127) << shift
            shift += 7
            if b < 128:
                break
        return head >> 4, await r.readexactly(size)

    @staticmethod
    def _make(kind, body, flags=0):
        n, size = len(body), b""
        while True:
            n, b = n >> 7, n & 127
            size += bytes([b | (128 if n else 0)])
            if not n:
                return bytes([kind << 4 | flags]) + size + body

    async def _client(self, r, w):
        def text(b, i):
            n = struct.unpack(">H", b[i:i + 2])[0]
            return b[i + 2:i + 2 + n].decode(), i + 2 + n
        try:
            while True:
                kind, b = await self._packet(r)
                if kind == 1:
                    _name, i = text(b, 0)
                    flags = b[i + 1]
                    cid, i = text(b, i + 4)
                    user = password = ""
                    if flags & 128:
                        user, i = text(b, i)
                    if flags & 64:
                        password, i = text(b, i)
                    ok = (user, password) == (self.user, self.password)
                    self.logins.append((cid, user, ok))
                    w.write(self._make(2, bytes([0, 0 if ok else 5])))
                    if not ok:
                        await w.drain()
                        return
                    self.clients[w], self.ids[w] = [], cid
                elif kind == 8:
                    i, got = 2, b""
                    while i < len(b):
                        f, i = text(b, i)
                        self.clients[w].append(f)
                        i, got = i + 1, got + b"\0"
                    w.write(self._make(9, b[:2] + got))
                elif kind == 10:
                    f, _ = text(b, 2)
                    self.clients[w] = [x for x in self.clients[w] if x != f]
                    w.write(self._make(11, b[:2]))
                elif kind == 3:
                    topic, i = text(b, 0)
                    self.on_message(topic, b[i:])
                elif kind == 12:
                    w.write(self._make(13, b""))
                elif kind == 14:
                    return
                await w.drain()
        except (OSError, asyncio.IncompleteReadError, KeyError):
            pass
        finally:
            self.clients.pop(w, None)
            w.close()

    def publish(self, topic, what):
        t = topic.encode()
        packet = self._make(3, struct.pack(">H", len(t)) + t
                            + json.dumps(what).encode())
        for w, filters in list(self.clients.items()):
            if any(fnmatch.fnmatchcase(topic, f.replace("+", "*")
                                       .replace("#", "*"))
                   and (f.count("/") == topic.count("/")) for f in filters):
                w.write(packet)


class Centauri2:
    """A Centauri Carbon 2."""
    KNOWN = (1001, 1002, 1029, 1036, 1045, 1046, 2005)
    MOST = 4

    def __init__(self, code="Ab3dEf", canvas=True, layers_told=False,
                 model="Centauri Carbon 2", serial=SERIAL):
        self.code, self.model, self.serial = code, model, serial
        self.canvas, self.layers_told = canvas, layers_told
        self.broker = Broker("elegoo", code, self._published)
        self.address = "127.0.0.1"
        self.camera_port = self.udp_port = 0
        self.camera = None
        self.camera_open = self.camera_total = 0
        self.camera_off = False
        self.registered, self.asked, self.at = {}, [], []
        self.pings = 0
        self.crashed = False
        self.others = 0             # places taken by other programs
        self.holds = False          # keeps the place of a lost connection
        self.held = set()           # clients whose place it keeps
        self.deaf = set()           # ...and answers nobody there
        self.mute = False           # answers nobody
        self.light_error = 0        # 1029's answer; None: none
        self.light_asked = []       # what came with it
        self.sent_to = []           # (when, what) came to api_request
        self.logged_out = set()     # clients it has forgotten
        self.lan = 1
        self.history, self.files = [], {}
        self.seq = 0
        self.tray = 1
        self.status = {
            "error_code": 0,
            "extruder": {"filament_detect_enable": 1, "filament_detected": 1,
                         "target": 0, "temperature": 26},
            "fans": {n: {"speed": 0.0} for n in (
                "aux_fan", "box_fan", "controller_fan", "fan",
                "heater_fan")},
            "gcode_move": {"extruder": 0.0, "speed": 3000, "speed_mode": 1,
                           "x": 52.5, "y": 264.0, "z": 80.0},
            "heater_bed": {"target": 0, "temperature": 24},
            "led": {"status": 1},
            "machine_status": {"exception_status": [], "progress": 0,
                               "status": 1, "sub_status": 0,
                               "sub_status_reason_code": 0},
            "print_status": {"current_layer": 0, "filename": "",
                             "print_duration": 0, "remaining_time_sec": 0,
                             "state": "", "total_duration": 0, "uuid": ""},
            "ztemperature_sensor": {"temperature": 22},
            "external_device": {"camera": True, "type": "0303",
                                "u_disk": True},
            "tool_head": {"homed_axes": ""}}

    async def start(self):
        self.broker.address = self.address
        await self.broker.start()
        self.port = self.broker.port
        if self.camera is None:
            self.camera = await camera_server(self)
            self.camera_port = self.camera.sockets[0].getsockname()[1]
        self.udp = await udp_server(self, self.udp_port, lambda d: json.dumps(
            {"id": 0, "result": {
                "host_name": "Anna's CC2", "machine_model": self.model,
                "sn": self.serial, "token_status": 1,
                "lan_status": self.lan}}).encode()
            if b"7000" in d else b"")
        self.udp_port = self.udp.get_extra_info("sockname")[1]

    async def close(self):
        self.udp.close()
        await self.broker.stop()
        self.camera.close()

    async def drop(self):
        self.broker.drop()
        if self.holds:
            self.held |= set(self.registered)
        self.registered.clear()

    def _published(self, topic, payload):
        d = json.loads(payload)
        parts = topic.split("/")
        base = f"elegoo/{self.serial}"
        if topic == f"{base}/api_register":
            error = "too many clients" if len(self.registered) \
                + self.others >= self.MOST else "ok"
            if d["client_id"] in self.held:
                error = "already registered"
            self.logged_out.discard(d["client_id"])
            if error != "too many clients":
                self.registered[d["client_id"]] = True
            self.broker.publish(f"{base}/{d['request_id']}/"
                                "register_response",
                                {"client_id": d["client_id"],
                                 "error": error})
            return
        cid = parts[2]
        self.sent_to.append((time.monotonic(), d.get("method")
                             or d.get("type")))
        if cid in self.logged_out or cid in self.deaf:
            return
        if parts[-1] != "api_request" or cid not in self.registered or \
                self.mute:
            return
        answer = f"{base}/{cid}/api_response"
        if d.get("type") == "PING":
            self.pings += 1
            self.broker.publish(answer, {"type": "PONG"})
            return
        method, p = d["method"], d.get("params") or {}
        self.asked.append(method)
        self.at.append(time.monotonic())
        r = {"error_code": 0}
        if method not in self.KNOWN:
            self.crashed = True
        elif method == 1001:
            r.update(hostname="Anna's CC2", machine_model=self.model,
                     sn=self.serial, ip="192.168.1.78",
                     mac="AA:BB:CC:DD:EE:FF", protocol_version="1.0.0",
                     software_version={"ota_version": "02.01.01.07",
                                       "mcu_version": "00.00.00.00"})
        elif method == 1002:
            r = self.status
        elif method == 1029:
            self.light_asked.append(p["power"])
            if self.light_error is None:
                return
            r = {"error_code": self.light_error}
            if self.light_error == 0:
                self.push(led={"status": p["power"]})
        elif method == 1036:
            r["history_task_list"] = self.history
        elif method == 1046:
            f = self.files.get(p.get("filename"))
            r = dict(r, **f) if f else {"error_code": 1003}
        elif method == 1045:
            r = {"error_code": 0, "thumbnail": base64.b64encode(
                PNG).decode()} if p.get("file_name") in self.files else {
                    "error_code": 1003}
        elif method == 2005:
            r["canvas_info"] = self._canvas()
        self.broker.publish(answer, {"id": d["id"], "method": method,
                                     "result": r})

    def _canvas(self):
        if not self.canvas:
            return {"active_canvas_id": 0, "active_tray_id": -1,
                    "auto_refill": False, "canvas_list": []}
        return {"active_canvas_id": 0, "active_tray_id": self.tray,
                "auto_refill": True, "canvas_list": [{
                    "canvas_id": 0, "connected": 1, "tray_list": [{
                        "tray_id": i, "brand": "ELEGOO",
                        "filament_type": "PLA", "filament_name": n,
                        "filament_color": c, "min_nozzle_temp": 190,
                        "max_nozzle_temp": 230,
                        "status": 2 if i == self.tray else s}
                        for i, (n, c, s) in enumerate((
                            ("PLA Basic", "#FFFFFF", 1),
                            ("PLA Silk", "#F32FF8", 1),
                            ("PLA", "#000000", 1), ("", "", 0)))]}]}

    def push(self, machine=None, prints=None, **more):
        """Only what changed, as method 6000."""
        def into(a, b):
            for k, v in b.items():
                if isinstance(v, dict) and isinstance(a.get(k), dict):
                    into(a[k], v)
                else:
                    a[k] = v
        r = dict(more)
        if machine:
            r["machine_status"] = machine
        if prints:
            r["print_status"] = prints
        into(self.status, r)
        self.seq += 1
        self.broker.publish(f"elegoo/{self.serial}/api_status", {
            "id": self.seq, "method": 6000, "result": r})

    # -- a print --

    async def begin(self, name="benchy.gcode", layers=50, seconds=3600):
        self.task = str(uuid.uuid4())
        self.layers, self.seconds = layers, seconds
        self.files[name] = {"filename": name, "size": 5712759,
                            "layer": layers, "print_time": seconds,
                            "total_filament_used": 24.8}
        self.history.append({"task_id": self.task, "task_name": name,
                             "task_status": 4, "begin_time": 1, "end_time":
                             0})
        self.push({"status": 2, "sub_status": 1405, "progress": 0},
                  dict({"filename": name, "uuid": self.task,
                        "print_duration": 0, "state": "printing",
                        "remaining_time_sec": seconds},
                       **({"total_layer": layers} if self.layers_told
                          else {})),
                  heater_bed={"target": 60}, extruder={"target": 220})
        return self.task

    async def printing(self, layer):
        done = int(self.seconds * layer / self.layers)
        self.push({"status": 2, "sub_status": 2075,
                   "progress": int(100 * layer / self.layers)},
                  {"current_layer": layer, "print_duration": done,
                   "remaining_time_sec": self.seconds - done,
                   "filament_used": 80. * layer},
                  extruder={"temperature": 219.5},
                  heater_bed={"temperature": 59.8})

    async def pause(self, code=0, with_it=True):
        """`with_it`: the code comes in the same message, else just
        after."""
        self.push({"sub_status": 2501})
        self.push(dict({"sub_status": 2505 if code else 2502},
                       **({"exception_status": [code]} if code and with_it
                          else {})), {"state": "paused"})
        if code and not with_it:
            await asyncio.sleep(.3)
            self.push({"exception_status": [code]})

    async def resume(self):
        self.push({"sub_status": 2401, "exception_status": []})
        self.push({"sub_status": 2402})
        self.push({"sub_status": 2075}, {"state": "printing"})

    def _over(self, sub, status, state):
        self.history[-1].update(task_status=status, end_time=2)
        gone = {"filename": "", "uuid": "", "current_layer": 0,
                "state": state}
        if sub:
            self.push({"sub_status": sub, "progress": 0}, gone,
                      extruder={"target": 0}, heater_bed={"target": 0})
            self.push({"status": 1, "sub_status": 0}, {"state": ""})
        else:
            self.push({"status": 1, "sub_status": 0, "progress": 0}, gone,
                      extruder={"target": 0}, heater_bed={"target": 0})

    async def complete(self, said=True):
        self._over(2077 if said else 0, 1, "complete" if said else "")

    async def cancel(self):
        self.push({"sub_status": 2503})
        self._over(2504, 2, "cancelled")

    async def power_cut(self, how=0):
        await self.broker.stop()
        self.registered.clear()
        self.history[-1]["task_status"] = how
        self.status["machine_status"].update(
            status=1, sub_status=0, progress=0, exception_status=[])
        self.status["print_status"].update(
            filename="", uuid="", current_layer=0, state="")
