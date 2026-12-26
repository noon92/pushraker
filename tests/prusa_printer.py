# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A stand-in Prusa printer: PrusaLink by Prusa's source
(harnesses/prusa/NOTICE.md), every value made up. And Replay, which has it
answer what the test kit for Prusa owners recorded (its rev4 format:
recording.jsonl, one [seconds, source, kind, data] a line)."""

import asyncio
import hashlib
import json
import re
import zipfile

PASSWORD = "Pr1saL1nkPw77"
SERIAL = "CZPX4720X004XC34242"
HOSTNAME = "steves-prusa"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 300
STATUS, JOB, OLD, VERSION, INFO = (
    "/api/v1/status", "/api/v1/job", "/api/job", "/api/version",
    "/api/v1/info")


def md5(text):
    return hashlib.md5(text.encode()).hexdigest()


class PrusaLink:
    def __init__(self, web, server, model="7.1.0", firmware="6.5.3+12780"):
        self.web, self.TestServer = web, server
        self.model, self.firmware = model, firmware
        self.password, self.serial = PASSWORD, SERIAL
        self.realm = "Printer API"
        self.boot, self.clock, self.oldest = 0xA1B2C3D4, 100, 0
        self.state, self.number, self.cancelling = "IDLE", 7, False
        self.name = "Box 0.2mm PLA.bgcode"
        self.job = None         # {"progress", "time_remaining", ...}
        self.more = {}          # over the status' printer part
        self.asked = []         # (method, path, was it let in)
        self.raw = {}           # path: (status, body), instead of its answer
        self.redirect = ""
        self.srv = None
        self.port = 0

    async def start(self):
        app = self.web.Application()
        app.router.add_route("*", "/{path:.*}", self.answer)
        self.srv = self.TestServer(app, port=self.port)
        await self.srv.start_server()
        self.port = self.srv.port

    async def off(self):
        if self.srv is not None:
            await self.srv.close()
        self.srv = None

    async def restart(self, meanwhile=.3):
        await self.off()
        await asyncio.sleep(meanwhile)
        self.boot = (self.boot * 7 + 1) & 0xffffffff
        self.clock = self.oldest = 1
        await self.start()

    def let_in(self, r):
        """req_parser.cpp: the digest is right, and its nonce of this start
        and not too old."""
        m = re.fullmatch(
            r'Digest username="maker", realm="Printer API", nonce="(\w{16})"'
            r', uri="([^"]*)", response="(\w{32})"',
            r.headers.get("Authorization", ""))
        if not m or m.group(2) != r.raw_path:
            return False
        want = md5(md5(f"maker:Printer API:{self.password}")
                   + f":{m.group(1)}:" + md5(f"{r.method}:{r.raw_path}"))
        n = int(m.group(1), 16)
        return want == m.group(3) and n >> 32 == self.boot and \
            self.oldest <= n & 0xffffffff

    def print(self, state="PRINTING", progress=0., left=1200, printed=0,
              change_in=None, name=None):
        """A print, or how it goes on; a new one: job number first."""
        self.state, self.name = state, name or self.name
        self.job = {"progress": progress, "time_remaining": left,
                    "filament_change_in": change_in,
                    "time_printing": printed}
        self.job = {k: v for k, v in self.job.items() if v is not None}

    def over(self, state):
        self.state, self.job = state, None

    def body(self, path):
        """(status, body)"""
        if path in self.raw:
            return self.raw[path]
        job = dict({"id": self.number}, **self.job) if self.job else None
        if path == STATUS:
            return 200, dict({"job": job} if job else {}, storage={
                "path": "/usb/", "name": "usb", "read_only": False},
                printer=dict({
                    "state": self.state, "temp_bed": 60.1, "target_bed": 60.,
                    "temp_nozzle": 215.2, "target_nozzle": 215.,
                    "axis_z": 3.4, "flow": 100, "speed": 100,
                    "fan_hotend": 7000, "fan_print": 4200}, **self.more))
        if path == JOB:
            return (200, dict(job, state=self.state, file={
                "refs": {"icon": "/thumb/s/usb/BOX~1.BGC",
                         "thumbnail": "/thumb/l/usb/BOX~1.BGC",
                         "download": "/usb/BOX~1.BGC"},
                "name": "BOX~1.BGC", "display_name": self.name,
                "path": "/usb"})) if job else (204, None)
        if path == OLD:
            return 200, {"state": "Cancelling" if self.cancelling else
                         "Printing" if job else "Operational", "job": None}
        if path == VERSION:
            return 200, dict({
                "api": "2.0.0", "server": "2.1.2", "text": "PrusaLink",
                "hostname": HOSTNAME}, **({
                    "firmware": self.firmware, "printer": self.model}
                    if self.model else {}))
        if path == INFO:
            return 200, {"nozzle_diameter": .4, "mmu": False,
                         "serial": self.serial, "hostname": HOSTNAME,
                         "min_extrusion_temp": 170}
        if path.startswith("/thumb/l/"):
            return 200, PNG
        return 404, None

    async def answer(self, r):
        self.clock += 1
        known = r.path.startswith(("/api/", "/thumb/"))
        ok = not known or self.let_in(r)
        self.asked.append((r.method, r.path, ok))
        if self.redirect:
            raise self.web.HTTPFound(self.redirect + r.path)
        if not ok:
            return self.web.Response(status=401, headers={
                "WWW-Authenticate": f'Digest realm="{self.realm}", nonce='
                f'"{self.boot << 32 | self.clock:016x}", stale=false'})
        status, body = self.body(r.path)
        if isinstance(body, bytes):
            return self.web.Response(status=status, body=body)
        if body is None:
            return self.web.Response(status=status)
        return self.web.json_response(body, status=status)


# ---- the kit's recordings ----------------------------------------------------

GONE, OTHERS = "<gone>", "<other fields>"
RECORDING_MAX = 200 << 20   # (no more of a recording is read)


def merged(old, change):
    out = dict(old) if isinstance(old, dict) else {}
    for k, v in change.items():
        if v == GONE:
            out.pop(k, None)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merged(out[k], v)
        else:
            out[k] = v
    return out


def as_sent(v):
    """A kept answer as the printer might have sent it: what the kit left
    out filled in with anything of its kind."""
    if isinstance(v, dict):
        return {k: as_sent(x) for k, x in v.items() if k != OTHERS}
    if isinstance(v, list):
        return [as_sent(x) for x in v]
    if isinstance(v, str) and v.startswith("<"):
        m = re.fullmatch(r"<id-(\d+)>", v)
        return int(m.group(1)) if m else {
            "<number>": 1, "<text>": "recorded", "<object>": {},
            "<list>": [], "<true or false>": True}.get(v)
    return v


def only_numbers(v):
    return all(only_numbers(x) for x in v.values()) if isinstance(v, dict) \
        else type(v) in (int, float)


def recorded(path):
    """The lines of a recording.jsonl, or of the one in the .zip that the
    kit's owner sends (in a folder or not; it isn't unpacked)."""
    if not zipfile.is_zipfile(path):
        with open(path, encoding="ascii") as f:
            return f.read(RECORDING_MAX).splitlines()
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist()
                 if n.rsplit("/", 1)[-1] == "recording.jsonl"]
        if len(names) != 1:
            raise ValueError(f"{len(names)} recording.jsonl in {path}")
        with z.open(names[0]) as f:
            return f.read(RECORDING_MAX).decode("ascii").splitlines()


class Replay:
    """One printer of a recording.jsonl, played by a PrusaLink as fast as
    SPEED times. `on(when, text)` is told each step and each new state."""
    SPEED, LONGEST = 20., 2.5
    JOB_LATE = 12.              # the kit asks for the job after its state

    def __init__(self, path, printer=1):
        self.lines, self.source = [], f"printer-{printer}"
        for raw in recorded(path):
            when, source, kind, data = json.loads(raw)
            if source in (self.source, "owner"):
                self.lines.append((when, source, kind, data))
        self.now = {}           # path: (status, body as kept)

    def take(self, link, kind, data):
        path = data["path"]
        if kind == "answer":
            self.now[path] = (data["http"], data.get("body"))
        elif path in self.now:
            self.now[path] = (self.now[path][0], merged(
                self.now[path][1], data["body"]))
        status, body = self.now[path]
        body = as_sent(body)
        if path == INFO and isinstance(body, dict):
            body["serial"] = SERIAL
        if path == JOB and isinstance(body, dict):
            body["file"] = {"display_name": f"print {body.get('id')}.bgcode"}
        link.raw[path] = (status, body)

    def begin(self, link):
        """What was answered first, up to the first state."""
        link.raw = {p: (404, None) for p in (JOB, OLD, VERSION, INFO)}
        for i, (_t, source, kind, data) in enumerate(self.lines):
            if source == self.source and kind == "answer" and \
                    data["path"] not in self.now:
                self.take(link, kind, data)

    async def play(self, link, on=lambda *_: None):
        self.now, step, last, done, state = {}, 0, 0., set(), None
        for i, (when, source, kind, data) in enumerate(self.lines):
            if source == "owner":
                step = data.get("step", step)
                on(when, " ".join(str(v) for v in data.values()))
                continue
            if i in done or kind in ("dropped", "stopped"):
                continue
            quiet = kind == "change" and only_numbers(data["body"])
            if not quiet:
                await asyncio.sleep(min(self.LONGEST, max(
                    .02, (when - last) / self.SPEED)))
                last = when
            if kind == "away":
                on(when, "no answer")
                await link.off()
            elif kind == "back":
                on(when, f"answers after {data['seconds']} s")
                # (the kit doesn't record a nonce: a restart only in the
                # step in which the printer is switched off)
                if step == 8:
                    link.boot += 1
                    link.clock = link.oldest = 1
                # (what it says first, before it answers again)
                for n in range(i + 1, len(self.lines)):
                    t, source, k, d = self.lines[n]
                    if source == self.source and k == "answer" and \
                            d["path"] == STATUS:
                        await self.ahead(link, n, t, done)
                        self.take(link, k, d)
                        break
                await link.start()
            elif kind in ("answer", "change"):
                if data["path"] == STATUS and not quiet:
                    await self.ahead(link, i, when, done)
                self.take(link, kind, data)
                body = self.now.get(STATUS, (0, {}))[1]
                was, state = state, ((body or {}).get("printer") or {}).get(
                    "state")
                if state != was:
                    on(when, str(state))
        await asyncio.sleep(1.)

    async def ahead(self, link, i, when, done):
        """The job's answers that the kit asked for just after this: the
        first of each, and none from after the printer's next state (a
        print cancelled within JOB_LATE isn't "Cancelling" as it begins)."""
        had = set()
        for n in range(i + 1, len(self.lines)):
            t, source, kind, data = self.lines[n]
            if t - when > self.JOB_LATE:
                break
            if source != self.source or kind not in ("answer", "change"):
                continue
            if data["path"] == STATUS:
                if "state" in ((data.get("body") or {}).get("printer")
                               or {}):
                    break
            elif data["path"] in (JOB, OLD, INFO, VERSION) and \
                    data["path"] not in had and n not in done:
                had.add(data["path"])
                done.add(n)
                self.take(link, kind, data)
