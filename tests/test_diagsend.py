#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Send to the Pushraker team (diagsend.py) against a relay of the test's
own that speaks as the real one does (tools/diagnostics-relay/worker.js),
and the real relay's own checks where Node is here to run them."""

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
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
    got = []            # (query, token header, body)
    answer = None       # (status, body) to give in place of storing

    def log_message(self, *a):
        pass

    def do_POST(self):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(
            self.path).query))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        Relay.got.append((q, self.headers.get("X-Upload-Token") or "",
                          body, self.headers.get("User-Agent") or ""))
        if Relay.answer:
            status, out = Relay.answer
        else:
            status, out = 200, json.dumps({"code": "K7M2QX",
                                           "token": "tok"}).encode()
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
              and agent.startswith("pushraker/"), (out, q))
        check("...progress as it goes, to the whole",
              seen and seen[-1] == (len(data), len(data))
              and len(seen) > 0, seen[-1:])
        # A file above the part size: several parts under one code
        del Relay.got[:]
        diagsend.PART_MAX = 40000
        out = diagsend.send(path)
        parts = Relay.got
        check("above the part size: split, the parts in order and whole "
              "together, the later ones under the first's code and token",
              out["parts"] == 3 and [p[0]["part"] for p in parts]
              == ["1", "2", "3"] and b"".join(p[2] for p in parts) == data
              and parts[0][1] == ""
              and all(p[0]["code"] == "K7M2QX" for p in parts)
              and all(p[1] == "tok" for p in parts[1:]),
              [(p[0], p[1]) for p in parts])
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
        check("the relay says the identifier is taken: said, with what "
              "to do", "download diagnostics again" in said, said)
        os.environ["PUSHRAKER_DIAG_RELAY"] = "http://127.0.0.1:9"
        try:
            diagsend.send(path)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        check("a relay that can't be reached: said", "couldn't be reached"
              in said, said)
        os.environ["PUSHRAKER_DIAG_RELAY"] = "http://relay.example.com"
        try:
            diagsend.send(path)
            said = ""
        except diagsend.Refused as e:
            said = str(e)
        check("a relay not on https: never sent to in the clear",
              "https" in said, said)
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
            server=SimpleNamespace(error=Err))
        os.environ["PUSHRAKER_DIAG_RELAY"] = url
        del Relay.got[:]

        def go():
            try:
                return asyncio.run(PN._diag_send(me)), None
            except Err as e:
                return None, e
        out, err = go()
        check("on a printer, printing: not sent, said why, nothing "
              "uploaded", out is None and err.code == 409
              and "Not while printing" in str(err) and not Relay.got,
              (out, err))
        state[0] = "standby"
        out, err = go()
        out2, _ = go()
        check("...not printing: sent, its identifier kept with the file "
              "(asked again: the same, no second upload)",
              out == {"code": "K7M2QX"} and out2 == out
              and len(Relay.got) == 1 and me._diag_file["code"] == "K7M2QX",
              (out, err, len(Relay.got)))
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
