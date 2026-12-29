#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker standalone sending to real servers on this computer, nothing of
the sending replaced: a security update at a destination that is busy, its
priority, a button named in another script, and a server that sends the
message on to another address.

    python3 tests/test_end_to_end.py [test_name]
"""
import asyncio
import logging
import os
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_restarts as tr  # noqa: E402
import test_standalone as ts  # noqa: E402
from pushraker import component as comp, settings as st  # noqa: E402

check = ts.check


class Web:
    """A server: got, what it was asked ((method, headers, body)); rule,
    its answer (status, headers)."""

    def __init__(self):
        self.got, self.rule = [], lambda: (200, {})
        self.asked = []         # ...and what was after the address's ?
        me = self

        class Asked(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                me.got.append((self.command, dict(self.headers.items()),
                               self.rfile.read(n) if n else b""))
                me.asked.append(dict(urllib.parse.parse_qsl(
                    self.path.partition("?")[2])))
                code, more = me.rule()
                self.send_response(code)
                for k, v in more.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")
            do_GET = do_PUT = do_POST
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Asked)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()

    def priorities(self):
        return [q.get("priority", "default")
                for q in self.asked[len(self.asked) - len(self.got):]]


class Printer:
    """Pushraker standalone with one printer, set up over its own API."""

    def __init__(self, data):
        self.w = tr.World(data)
        self.w.fake.files["config/pushraker.cfg"] = b""

    async def start(self):
        await self.w.start()
        self.c = self.w.c
        self.id = next(iter(self.w.host.printers))

    async def ask(self, name, body=None):
        path = f"/p/{self.id}/server/pushraker/{name}"
        r = await (self.w.client.get(path) if body is None
                   else self.w.client.post(path, json=body))
        d = await r.json()
        assert r.status == 200, d
        return d.get("result", d)

    async def save(self, dests, rows, topics, **more):
        await self.ask("config", dict({
            "enabled": True, "destinations": dests, "dest_channels": topics,
            "rows": {r: rows.get(r, {"to": []}) for r in st.ROW_IDS
                     if r not in st.UNIVERSAL_ROWS}}, **more))
        now = (await self.ask("config"))["rows"]
        await self.ask("universal", {"templates": {}, "rows": {
            r: dict(now[r], **rows.get(r, {"to": []}))
            for r in st.UNIVERSAL_ROWS}})

    async def last(self, rid):
        """The history's newest of this notification: name -> sent."""
        h = await self.ask("history")
        return {s["name"]: bool(s["ok"]) for s in next(
            e for e in h["entries"] if e["rid"] == rid)["sends"]}


async def test_security_update(p):
    print("a security update, and a destination that it isn't ticked for")
    a, b = Web(), Web()
    dests = [{"id": "a", "type": "ntfy", "name": "A", "server": a.url},
             {"id": "b", "type": "ntfy", "name": "B", "server": b.url}]
    await p.save(dests, {"pushraker_update": {"to": ["a"]}},
                 {"a": "ta", "b": "tb"})
    await p.c.pushraker_update({"latest": "90.0.1"})
    await parts.pause(1.)
    check("an ordinary one: only where it is ticked",
          (a.priorities(), b.priorities()) == (["default"], []),
          (a.priorities(), b.priorities()))
    a.got.clear()
    left = [2]

    def busy():
        left[0] -= 1
        return (503, {}) if left[0] >= 0 else (200, {})
    b.rule = busy
    await p.c.pushraker_update({"latest": "90.0.2", "security": True})
    await tr.wait_for(lambda: len(b.got) >= 3, 10)
    await parts.pause(.6)
    check("a security update: tried again at the busy one until it has it, "
          "at high priority at both",
          (a.priorities(), b.priorities()) == (["high"], ["high"] * 3)
          and await p.last("pushraker_update") == {"A": True, "B": True},
          (a.priorities(), b.priorities(), await p.last("pushraker_update")))
    a.got.clear(), b.got.clear()
    await p.c.pushraker_update({"latest": "90.0.3"})
    await parts.pause(1.)
    check("...and the next ordinary one as before",
          (a.priorities(), b.priorities()) == (["default"], []),
          (a.priorities(), b.priorities()))


async def test_button_names(p):
    print("a button's name with other letters than English ones")
    a = Web()
    for name in ("カメラ", "Öffnen", "'90s lamp"):
        await p.save(
            [{"id": "a", "type": "ntfy", "name": "A", "server": a.url}],
            {"complete": {"to": ["a"]}}, {"a": "ta"},
            buttons={"slots": [{"kind": "custom", "id": "c1"},
                               {"kind": "none"}, {"kind": "none"}],
                     "fault": {"kind": "none"}, "custom": [
                         {"id": "c1", "name": name,
                          "url": "http://10.0.0.5:81/x"}]})
        a.got.clear()
        await p.c._send("complete", "Done", "x")
        await tr.wait_for(lambda: a.got, 5)
        said = a.asked[-1].get("actions", "") if a.got else ""
        want = f'view, "{name}", http' if name[0] == "'" \
            else f"view, {name}, http"
        check(f"{name}: ntfy gets the notification, and the name whole",
              said.startswith(want), (said, len(a.got)))


async def test_sent_on(p):
    print("a server that sends the message on to another address")
    here, there = Web(), Web()
    await p.save([{"id": "n", "type": "ntfy", "name": "N",
                   "server": here.url},
                  {"id": "g", "type": "gotify", "name": "G",
                   "gotify_server": here.url, "secret": "Example1234"},
                  {"id": "w", "type": "webhook", "name": "W",
                   "webhook_url": here.url + "/x"}],
                 {"complete": {"to": ["n", "g", "w"]}}, {"n": "ta"})
    was, comp.SEND_LATER_FOR = comp.SEND_LATER_FOR, .5
    try:
        for code, arrives in ((301, False), (302, False), (308, True)):
            here.rule = lambda c=code: (c, {"Location": there.url + "/y"})
            there.got.clear()
            await p.c._send("complete", f"Done {code}", "x")
            got = {}
            for _ in range(60):
                await parts.pause(.25)
                got = await p.last("complete")
                if {"N", "G"} <= set(got):
                    break
            if code == 308:
                # ...by another name: to another host
                here.rule = lambda: (308, {"Location": there.url.replace(
                    "127.0.0.1", "localhost") + "/y"})
                n = len(there.got)
                await p.c._send("complete", "Elsewhere", "x")
                await parts.pause(1.)
                check("308 to another host: Gotify's token doesn't go along",
                      not any("Gotify" in str(h) for _m, h, _b
                              in there.got[n:]), there.got[n:])
                check("...and ntfy's message arrives there",
                      any(h["User-Agent"] == "pushraker" and b"Print time" in b
                          for _m, h, b in there.got[n:]), there.got[n:])
            lost = [m for m, h, b in there.got if m == "GET"
                    and "Gotify" in str(h)]
            # (another port is another server: not with Gotify's key)
            check(f"{code}: " + ("ntfy's message goes along, and it is sent"
                  if arrives else "nothing arrives at ntfy and Gotify, and "
                  "it isn't said to be sent; no token goes along"),
                  got.get("N") is arrives
                  and got.get("G") is False and not lost,
                  (got, [m for m, _h, _b in there.got]))
    finally:
        comp.SEND_LATER_FOR = was


async def test_name(p):
    print("the printer's name while notifications are off")
    await p.save([{"id": "w", "type": "webhook", "name": "W",
                   "webhook_url": "http://127.0.0.1:1/x"}], {}, {},
                 enabled=False)
    check("it is the printer's", p.c.name == "Alpha", p.c.name)


async def main():
    was = {k: getattr(comp, k) for k in (
        "SEND_RETRY_DELAYS", "SEND_LATER_EVERY", "SEND_LATER_FOR")}
    comp.SEND_RETRY_DELAYS = (.6, .3, .3, .3)
    comp.SEND_LATER_EVERY, comp.SEND_LATER_FOR = .5, 30.
    try:
        for name, t in list(globals().items()):
            if name.startswith("test_") and parts.wanted(name):
                with tempfile.TemporaryDirectory() as data:
                    p = Printer(data)
                    try:
                        await p.start()
                        await asyncio.wait_for(t(p), 120)
                    except Exception as e:
                        check(name, False, repr(e))
                    finally:
                        await p.w.close()
    finally:
        for k, v in was.items():
            setattr(comp, k, v)


if __name__ == "__main__":
    if ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
