#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Whether a server that hung up may have a message (then it is sent three
times at most), or never read it: Docker takes connections for a server that
is still starting, and drops each. And a Google Apps Script whose result
can't be read, which has run all the same; and what is said of a send outside
the service's own part.

  python3 tests/test_unread.py"""

import os
import re
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)
import mqtt_broker  # noqa: E402
from pushraker import arrived, sending, services, web, webhooksend  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


def server(each, tls=None):
    s = socket.create_server(("127.0.0.1", 0))

    def run():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            try:
                if tls:
                    c = tls.wrap_socket(c, server_side=True)
                each(c)
            except OSError:
                pass
            c.close()       # (TLS: without its own goodbye, as a crash is)
    threading.Thread(target=run, daemon=True).start()
    return s, f"http{'s' if tls else ''}://127.0.0.1:{s.getsockname()[1]}/x"


def whole(c):
    b = b""
    while b"\r\n\r\n" not in b:
        b += c.recv(65536)
    head, _, body = b.partition(b"\r\n\r\n")
    n = int(re.search(rb"(?i)content-length: (\d+)", head)[1])
    while len(body) < n:
        body += c.recv(65536)


def partly(c):
    whole(c)
    c.sendall(b"HTTP/1.1 ")


def reset(c):
    """All of it read, then a reset (a crash, or a server that is told to
    end its connections at once)."""
    whole(c)
    c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


def hung_up():
    told = []
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = mqtt_broker.certificate(tmp)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
    was, arrived.no_answer = arrived.no_answer, lambda *a: told.append(1)
    try:
        for name, each, there in (
                ("drops it at once", lambda c: None, False),
                ("drops it once it is there, unread",
                 lambda c: time.sleep(.05), False),
                ("reads it, then hangs up", whole, True),
                ("begins to answer, then hangs up", partly, True),
                # (over http it can't be told from Docker's)
                ("reads it, then resets", reset, "https")):
            for size, over in ((5, None), (300000, None), (5, tls),
                               (300000, tls)):
                if over and not there or there == "https" and not over:
                    continue    # (no TLS with a server that isn't up yet)
                s, url = server(each, over)
                del told[:]
                for _ in range(6):
                    try:
                        web.post(url, data=b"x" * size, timeout=5,
                                 verify=False)
                    except web.RequestException:
                        pass
                s.close()
                check(f"a server that {name}, {url[:5]} {size} bytes: may be there: "
                      f"{bool(there)}", len(told) == (6 if there else 0), told)
    finally:
        arrived.no_answer = was


def google():
    """The script has run once Google sends on to its result."""
    was = web.request
    ran = "https://script.google.com/macros/s/x/exec"
    result = "https://script.googleusercontent.com/macros/echo"
    meta = {"kind": webhooksend.SCHEMA, "qsd": {}}
    written, webhooksend._written = webhooksend._written, \
        lambda _m: (ran, {}, {})
    try:
        for to, code, want in ((result, 500, True), (result, None, True),
                               (result, 404, True), (None, 500, False),
                               (None, None, False)):
            def ask(method, url, **_k):
                if to:
                    check("...the result is read",
                          not webhooksend._moved(method, 302, ran, to))
                if code is None:
                    raise web.Timeout("timed out")
                r = web.Response()
                r.status_code, r.headers, r._content = code, {}, b""
                return r
            web.request = ask
            got = webhooksend.send("b", "t", "info", None, meta)
            check(f"Apps Script, {'its result' if to else 'itself'}: "
                  f"{code or 'no answer'}: {'' if want else 'not '}sent",
                  got is want, got)
    finally:
        web.request, webhooksend._written = was, written


def outside():
    class Service:
        kind, stay = "ntfy", False

        def __init__(self, send):
            self._pushraker_msgs, self.send = [], send

    def bad(**_k):
        raise KeyError("a-secret")
    note = {"title": "", "body": "x", "notify_type": "info", "attach": None}
    s = Service(lambda **k: True)
    sending._one(s, note, time.monotonic() - 1, None)
    check("its turn came too late: said for that send",
          any("timed out" in m for m in s._pushraker_msgs),
          s._pushraker_msgs)
    s = Service(lambda **k: True)
    ok = sending._one(s, dict(note, attach=["/no/such.jpg"]),
                      float("inf"), None)
    check("its picture is gone: said for that send",
          ok and services.no_picture(s._pushraker_msgs), s._pushraker_msgs)
    s = Service(bad)
    sending._one(s, note, float("inf"), None)
    check("a mistake of ours: its kind, not what it holds",
          any("KeyError" in m for m in s._pushraker_msgs)
          and "a-secret" not in str(s._pushraker_msgs), s._pushraker_msgs)


if __name__ == "__main__":
    hung_up()
    google()
    outside()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
