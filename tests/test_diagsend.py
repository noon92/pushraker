#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Send to the Pushraker team (diagsend.py) against a relay of the test's
own that speaks as the real one does (tools/diagnostics-relay/worker.js),
and the real relay's own checks where Node is here to run them."""

import http.client
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import threading
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
from pushraker import diagsend  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


class Relay(http.server.BaseHTTPRequestHandler):
    got = []            # (query, token header, body) of each part sent
    asked = []          # the tokens it was asked with what it has
    have = set()        # the parts it holds, where it keeps them
    keep = False
    answer = None       # (status, body) to give in place of storing

    def log_message(self, *a):
        pass

    def do_POST(self):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(
            self.path).query))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if len(body) < int(self.headers.get("Content-Length") or 0):
            return                      # (a send stopped halfway)
        token = self.headers.get("X-Upload-Token") or ""
        if q.get("check"):
            Relay.asked.append(token)
        else:
            Relay.got.append((q, token, body,
                              self.headers.get("User-Agent") or ""))
            if Relay.keep and not Relay.answer:
                Relay.have.add(int(q["part"]))
        if Relay.answer:
            status, out = Relay.answer
        else:
            status, out = 200, json.dumps({
                "code": "K7M2QX", "have": sorted(Relay.have)}).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def main():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    srv.handle_error = lambda *a: None      # (a send stopped halfway)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "pushraker-diagnostics-20261223-1200-K7M2QX.zip")
    data = bytes(range(256)) * 400          # 102,400 bytes
    with open(path, "wb") as f:
        f.write(data)
    real_part = diagsend.PART_MAX
    try:
        os.environ.pop("PUSHRAKER_DIAG_RELAY", None)
        check("the project's relay is where a send goes, over https",
              diagsend.available()
              and diagsend.relay().startswith("https://")
              and not diagsend.relay().endswith("/"), diagsend.relay())
        os.environ["PUSHRAKER_DIAG_RELAY"] = "none"
        check("no relay (none): the button isn't offered, and a send "
              "says so", not diagsend.available())
        try:
            diagsend.send(path)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        check("...nothing is sent without one", "no relay" in said, said)
        os.environ["PUSHRAKER_DIAG_RELAY"] = url
        seen = []
        out = diagsend.send(path, progress=lambda a, b: seen.append((a, b)))
        q, token, body, agent = Relay.got[-1]
        check("one part: the whole file, under the identifier in its "
              "name",
              out == {"code": "K7M2QX", "parts": 1} and body == data
              and q["part"] == "1" and q["parts"] == "1"
              and q["name"].endswith("-K7M2QX.zip") and q["code"] == "K7M2QX"
              and agent.startswith("pushraker/")
              and len(token) == 64 and Relay.asked == [token], (out, q))
        check("...progress as it goes, to the whole",
              seen and seen[-1] == (len(data), len(data))
              and len(seen) > 0, seen[-1:])
        # A file above the part size: several parts under one code
        del Relay.got[:]
        diagsend.PART_MAX = 40000
        out = diagsend.send(path)
        parts = Relay.got
        check("above the part size: split, the parts in order and whole "
              "together, all under the file's identifier and its own "
              "token (the same every time: made from the file)",
              out["parts"] == 3 and [p[0]["part"] for p in parts]
              == ["1", "2", "3"] and b"".join(p[2] for p in parts) == data
              and all(p[0]["code"] == "K7M2QX" for p in parts)
              and {p[1] for p in parts} == {token}
              and token == diagsend.file_token(path, len(data)),
              [(p[0], p[1]) for p in parts])
        other_file = path + ".other"
        with open(other_file, "wb") as f:
            f.write(data[::-1])
        check("...another file's token is another",
              diagsend.file_token(other_file, len(data)) != token)
        # Sent before, and Pushraker has forgotten (it restarted): the
        # relay is asked, and nothing is sent again
        Relay.keep, Relay.have = True, {1, 2, 3}
        del Relay.got[:]
        seen = []
        out = diagsend.send(path, progress=lambda a, b: seen.append(a))
        check("a file the relay has whole (sent before a restart): found, "
              "its identifier back, nothing sent again",
              out == {"code": "K7M2QX", "parts": 3} and not Relay.got
              and seen[-1] == len(data), (out, len(Relay.got)))
        Relay.have = {1, 3}
        out = diagsend.send(path)
        check("...the relay has some of its parts (cut off partway): only "
              "the missing one is sent",
              out["parts"] == 3 and [g[0]["part"] for g in Relay.got]
              == ["2"] and Relay.got[0][2] == data[40000:80000],
              [g[0] for g in Relay.got])
        Relay.keep, Relay.have = False, set()
        diagsend.PART_MAX = 10000
        diagsend.PARTS_MAX, was = 4, diagsend.PARTS_MAX
        del Relay.got[:]
        try:
            diagsend.send(path)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        diagsend.PARTS_MAX = was
        check("too large even in parts: refused before anything is sent",
              "too large" in said and not Relay.got, said)
        diagsend.PART_MAX = real_part
        # The relay's reasons, in its words or by its answer
        for status, body, want in (
                (429, b'{"error": "too many sent from here today: try '
                      b'again tomorrow"}', "tomorrow"),
                (413, b"", "too large"), (500, b"oops", "answered 500"),
                (200, b"not json", "made no sense")):
            Relay.answer = (status, body)
            try:
                diagsend.send(path)
                said = ""
            except diagsend.Refused as e:
                said = str(e)
            check(f"the relay answers {status}: said plainly", want in said,
                  said)
        Relay.answer = None
        try:
            diagsend.send(path, stop=lambda: True)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        check("stopped: nothing more is sent", said == "stopped", said)
        # The identifier: made with the file, in it and in its name
        import zipfile
        zp = os.path.join(tmp, "pushraker-diagnostics-x.zip")
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr("logs/pushraker.log", "one line\n")
        ident = diagsend.stamp(zp)
        with zipfile.ZipFile(zp) as z:
            inside = z.read("identifier.txt").decode().strip()
            kept = z.read("logs/pushraker.log")
        with zipfile.ZipFile(zp, "a") as z:
            pass
        other = diagsend.stamp(zp)
        nm = diagsend.named("pushraker-diagnostics-x.zip", ident)
        check("a file's identifier: six letters and digits with no "
              "look-alikes, written into the file (what was in it kept), "
              "and into its name",
              diagsend.RX_ID.fullmatch(ident) and inside == ident
              and kept == b"one line\n" and not set(ident) & set("0O1ILU")
              and nm == f"pushraker-diagnostics-x-{ident}.zip"
              and diagsend.of_name(nm) == ident
              and diagsend.of_name("pushraker-diagnostics-x.zip") == "",
              (ident, inside, nm))
        check("...another file's is another", other != ident, other)
        try:
            diagsend.send(zp)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        check("a file with no identifier in its name: not sent, said",
              "no identifier" in said, said)
        Relay.answer = (409, b"")
        try:
            diagsend.send(path)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        Relay.answer = None
        check("the relay says another file has the identifier: said, "
              "with what to do", "another file has this identifier" in said
              and "download diagnostics again" in said, said)
        os.environ["PUSHRAKER_DIAG_RELAY"] = "http://127.0.0.1:9"
        try:
            diagsend.send(path)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        check("a relay that can't be reached: said", "couldn't be reached"
              in said, said)
        # The relay says no before it has read the part, and closes
        def early(answer):
            ours, theirs = socket.socketpair()

            def serve():
                theirs.recv(65536)
                theirs.sendall(answer)
                theirs.shutdown(socket.SHUT_RDWR)
            conn = http.client.HTTPConnection("127.0.0.1")
            conn.sock = ours
            threading.Thread(target=serve, daemon=True).start()
            real = diagsend._connection
            diagsend._connection = lambda url: (conn, urllib.parse.urlsplit(url))

            def body(c):
                for _ in range(200):
                    c.send(b"x" * 65536)
            try:
                diagsend._post("http://127.0.0.1", {"code": "K7M2QX"}, "t",
                         200 * 65536, body)
                return ""
            except diagsend.Refused as e:
                return str(e)
            finally:
                diagsend._connection = real
                theirs.close()
        no = b'{"error": "too many sent from here today"}'
        got = early(b"HTTP/1.1 429 Too Many Requests\r\nContent-Length: "
                    + str(len(no)).encode() + b"\r\n\r\n" + no)
        check("the relay answers before the whole part is sent, and closes: "
              "its reason is said", got == "too many sent from here today",
              got)
        got = early(b"")
        check("...closed without an answer: couldn't be reached",
              "couldn't be reached" in got, got)
        os.environ["PUSHRAKER_DIAG_RELAY"] = "http://relay.example.com"
        try:
            diagsend.send(path)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        check("a relay not on https: never sent to in the clear",
              "https" in said, said)
        got = diagsend.issue_fields(
            diagsend.IN_DOCKER,
            [{"model": "Creality Hi", "harness": "creality 1.0.9",
              "connector": "Moonraker"},
             {"model": "", "harness": "", "connector": "Bambu Lab"},
             {"model": "Creality Hi", "harness": "creality 1.0.9",
              "connector": "Moonraker"}],
            [("FFmpeg", "1.2.5"), ("Bambu Lab", "")])
        check("the issue form's fields from an install: version, where, "
              "each model once, and the details line by line",
              got["version"] == diagsend.__version__
              and "where" not in got
              and got["printer"] == "Creality Hi, unknown model"
              and got["install"].split("\n")[0] == "Pushraker "
              + diagsend.__version__ + ", standalone, in Docker"
              and "Printer: Creality Hi; harness: creality 1.0.9; "
              "connector: Moonraker" in got["install"]
              and "Printer: unknown model; harness: generic; connector: "
              "Bambu Lab" in got["install"]
              and got["install"].endswith("Installed: FFmpeg 1.2.5, "
                                          "Bambu Lab"), got)
        # On a printer: the component's own Send (never while printing)
        import asyncio
        from types import SimpleNamespace
        from pushraker.component import PushNotifications as PN

        class Err(Exception):
            def __init__(self, msg, code=400):
                super().__init__(msg)
                self.code = code
        state = ["printing"]
        me = SimpleNamespace(
            _diag_file={"path": path, "name": os.path.basename(path),
                        "size": len(data), "made": 0},
            _on_printer=True, _ps_state=lambda: state[0],
            _closed=False, _spawn=asyncio.ensure_future,
            server=SimpleNamespace(error=Err))
        os.environ["PUSHRAKER_DIAG_RELAY"] = url
        del Relay.got[:]

        me._diag_upload = lambda f, up: PN._diag_upload(me, f, up)

        def go():
            async def run():
                out = await PN._diag_send(me)
                up = (me._diag_file or {}).get("up")
                for _ in range(200):        # (the send, in the background)
                    if up is None or not up.running:
                        break
                    await asyncio.sleep(0.02)
                return out
            try:
                return asyncio.run(run()), None
            except Err as e:
                return None, e
        out, err = go()
        check("on a printer, printing: not sent, said why, nothing "
              "uploaded", out is None and err.code == 409
              and "Not while printing" in str(err) and not Relay.got,
              (out, err))
        state[0] = "standby"
        Relay.answer = (507, b'{"error": "the relay is full"}')
        out, err = go()
        info = me._diag_file["up"].info()
        check("...the relay refusing: started, then its reason for the "
              "page, nothing marked as sent", out == {"started": True}
              and info["running"] is False
              and "relay is full" in info["error"]
              and not me._diag_file.get("code"), (out, err, info))
        Relay.answer = None
        del Relay.got[:]
        out, err = go()
        out2, _ = go()
        info = me._diag_file["up"].info()
        sent_mark = os.path.isfile(path + ".sent")
        me2 = SimpleNamespace(_diag_file=None, _diag_timer=None,
                              DIAG_KEEP=86400, _diag_drop=lambda: None,
                              eventloop=SimpleNamespace(
                                  delay_callback=lambda *a: None))
        try:
            PN._diag_adopt(me2, path)
            again_code = me2._diag_file.get("code")
        except Exception as e:
            again_code = repr(e)
        check("...and still known after a restart (the file found again "
              "is found as sent: the box opens at Upload complete)",
              sent_mark and again_code == "K7M2QX", (sent_mark, again_code))
        logs = tempfile.mkdtemp()
        pre = PN.DIAG_PREFIX
        for n, age in ((pre + "old-AAAAAA.zip", 500),
                       (pre + "old-AAAAAA.zip.sent", 500),
                       (pre + "new-BBBBBB.zip", 5),
                       (pre + "new-BBBBBB.zip.sent", 5)):
            open(os.path.join(logs, n), "w").close()
            os.utime(os.path.join(logs, n),
                     (time.time() - age, time.time() - age))
        adopted = []
        PN._diag_find(SimpleNamespace(
            _on_printer=True, _logs_dir=logs, DIAG_PREFIX=pre,
            _diag_adopt=adopted.append))
        check("...at start the newest file's mark is kept with it; an "
              "older file and its mark go",
              sorted(os.listdir(logs)) == [pre + "new-BBBBBB.zip",
                                           pre + "new-BBBBBB.zip.sent"]
              and adopted == [os.path.join(logs, pre + "new-BBBBBB.zip")]
              and diagsend.was_sent(adopted[0]) == "BBBBBB",
              os.listdir(logs))
        diagsend.forget_sent(adopted[0])
        check("...a deleted file's mark goes with it",
              diagsend.was_sent(adopted[0]) == "")
        shutil.rmtree(logs, ignore_errors=True)
        check("...not printing: started, sent in the background, its "
              "identifier kept with the file (asked again: the same, no "
              "second upload)",
              out == {"started": True} and out2 == {"code": "K7M2QX"}
              and len(Relay.got) == 1 and me._diag_file["code"] == "K7M2QX"
              and info == {"running": False, "percent": 100, "error": ""},
              (out, err, len(Relay.got), info))
        # The upload itself: its percent, a stop, going on from the part
        # it was at, a print starting
        diagsend.PART_MAX = len(data) // 4 + 1
        del Relay.got[:]
        up = diagsend.Upload()
        seen = []
        real_send = diagsend.send

        Relay.keep, Relay.have = True, set()

        def slow(p, progress, stop):
            def prog(sent, total):
                progress(sent, total)
                seen.append(up.percent)
                if len(Relay.got) >= 1 and not up._stop.is_set() \
                        and not seen.count(-1):
                    seen.append(-1)
                    up.stop()
            return real_send(p, prog, stop)
        diagsend.send = slow
        up.begin()
        got = up.run(path)
        after_stop = (got, up.info(), len(Relay.got))
        diagsend.send = real_send
        up.begin()
        got = up.run(path)
        parts = 4
        check("an upload: its percent as it goes; stopped by the user, "
              "nothing said and not running",
              after_stop[0] is None and after_stop[1]["running"] is False
              and after_stop[1]["error"] == ""
              and 0 < after_stop[2] < parts
              and any(0 < v < 100 for v in seen), (after_stop, seen[:8]))
        check("...started again: it goes on from the part it was at "
              "(no part sent twice)",
              got == {"code": "K7M2QX", "parts": parts}
              and up.info() == {"running": False, "percent": 100,
                                "error": ""}
              and len(Relay.got) == parts
              and b"".join(g[2] for g in Relay.got) == data,
              (got, len(Relay.got), parts))
        Relay.keep, Relay.have = False, set()
        up2 = diagsend.Upload()
        up2.begin()
        del Relay.got[:]
        got = up2.run(path, lambda: "Stopped: a print started")
        check("...a print starting: stopped, saying so",
              got is None and up2.info()["error"].startswith(
                  "Stopped: a print started")
              and not [g for g in Relay.got if g[2]], up2.info())
        diagsend.PART_MAX = real_part
        me._diag_file = None
        out, err = go()
        check("...no file: said", out is None and err.code == 404, err)
    finally:
        diagsend.PART_MAX = real_part
        os.environ.pop("PUSHRAKER_DIAG_RELAY", None)
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    # The relay's own code, where Node is here
    node = shutil.which("node")
    relay = os.path.join(ROOT, "tools", "diagnostics-relay")
    if node:
        r = subprocess.run([node, "test.mjs"], cwd=relay,
                           capture_output=True, text=True, timeout=120)
        last = (r.stdout.strip().splitlines() or [""])[-1]
        check("the relay's own checks (tools/diagnostics-relay/test.mjs)",
              r.returncode == 0 and last.endswith(" 0 failed"),
              r.stdout[-400:] + r.stderr[-200:])
    else:
        print("  skipped: the relay's own checks need Node")


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
