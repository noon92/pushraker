#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Another printer at a printer's address (standalone; the router gave it
away): refused when that's certain, and never otherwise. A printer refused
by mistake sends no notifications.

  python3 tests/test_identity.py
"""

import asyncio
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import socket

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["PUSHRAKER_DIAG_RELAY"] = "none"
sys.path.insert(0, HERE)
import parts  # noqa: E402
sys.path.insert(0, os.path.dirname(HERE))
import test_standalone as ts  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from pushraker.standalone import identity as im  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def info(cpu="", sd="", mac="", **more):
    """machine.system_info, as Moonraker answers it."""
    return {"system_info": {
        "cpu_info": {"serial_number": cpu, "cpu_count": 4},
        "sd_info": {"serial_number": sd} if sd else {},
        "network": {**({"wlan0": {"mac_address": mac, "ip_addresses": []}}
                       if mac else {}),
                    "docker0": {"mac_address": "02:42:00:11:22:33"}}, **more}}


def head(x=270, y=270, z=275):
    return {"axis_minimum": [0, 0, 0, 0], "axis_maximum": [x, y, z, 0]}


A = dict(cpu="1a2b3c4d5e6f", sd="a1b2c3d4", mac="b8:27:eb:aa:aa:aa")
B = dict(cpu="9f8e7d6c5b4a", sd="d4c3b2a1", mac="b8:27:eb:bb:bb:bb")
NEW = dict(cpu="77665544aabb", sd="0badcafe", mac="dc:a6:32:cc:cc:cc")


def test_rules():
    print("What answers: the printer, or another one")

    def one(known=None, others=(), told=True):
        said, conf = [], {"url": "http://192.0.2.5:7125"}
        if known is not None:
            conf["identity"] = known
        return im.Identity(conf, lambda: list(others), lambda: None,
                           lambda w: said.append(w) or told), conf, said
    a, b = im.facts(info(**A), head()), im.facts(info(**B), head())
    bob = {"name": "Bob", "identity": b}

    i, conf, said = one()
    check("added before this version: taken, and remembered quietly",
          i.check(info(**A), head()) == "" and conf["identity"] == a
          and not said, conf)
    i, conf, said = one(a, [bob])
    why = i.check(info(**B), head())
    check("another printer added here, same model and size: refused by name",
          why == "Another printer answers at 192.0.2.5: Bob"
          and conf["identity"] == a, why)
    i.check(info(**B), head())
    check("...said once", said == [why], said)
    i2 = im.Identity(conf, lambda: [bob], lambda: None,
                     lambda w: said.append(w) or True)
    i2.check(info(**B), head())
    check("...and not again after a restart", said == [why], said)
    i2.check(info(**A), head())
    i2.check(info(**B), head())
    check("...the printer was back in between: said again", len(said) == 2)
    i, conf, said = one(a, [bob], told=False)
    i.check(info(**B), head())
    i.check(info(**B), head())
    check("...couldn't be sent yet: tried again", len(said) == 2)

    i, conf, said = one(a, [bob])
    why = i.check(info(**NEW), head(350, 350, 340), "voron")
    check("a stranger of another size: refused, with its host name",
          why == "Another printer answers at 192.0.2.5: voron", why)
    i.same_printer()
    check("It's the same printer: accepted from then on",
          i.check(info(**NEW), head(350, 350, 340)) == ""
          and i.other is None and conf["identity"]["cpu"] == NEW["cpu"])

    for what, si, size in (
            ("a new mainboard (everything else new)", info(**NEW), head()),
            ("...and a slightly changed size", info(**NEW), head(275, 265)),
            ("a new SD card", info(**dict(A, sd=NEW["sd"])), head()),
            ("a new Wi-Fi adapter", info(**dict(A, mac=NEW["mac"])), head()),
            ("another printer's Wi-Fi adapter",
             info(cpu=A["cpu"], mac=B["mac"]), head()),
            ("a new size only", info(**A), head(350, 350, 400)),
            ("firmware that reports only the card", info(sd=A["sd"]), head()),
            ("firmware that reports nothing", info(cpu="0", sd="00000000"),
             head(350, 350, 400)),
            ("no answer", None, None), ("nonsense", [1], {"axis_maximum": 3})):
        i, conf, said = one(a, [bob])
        got = i.check(si, size)
        check(f"{what}: never refused", not got and not said, got)
    # Only a network adapter to go by, moved from one printer to another
    i, conf, said = one(im.facts(info(mac=A["mac"]), head()), [
        {"name": "Bob", "identity": im.facts(info(mac=B["mac"]), head())}])
    check("Bob's adapter in a printer known by its adapter only: not refused",
          i.check(info(mac=B["mac"]), head()) == "")
    # Bob's old mainboard in this printer: it's this one's size
    i, conf, said = one(dict(a), [dict(bob, identity=dict(
        b, size=[350., 350., 400.]))])
    check("Bob's mainboard in this printer (this one's size): not refused",
          i.check(info(**B), head()) == "")
    # Two on one computer, or two that report the same numbers
    i, conf, said = one(a, [{"name": "Twin", "identity": dict(a)}])
    check("a twin with the same numbers: not refused",
          i.check(info(**A), head()) == "")
    i, conf, said = one(a)
    check("Klipper not ready: its size asked again when it is",
          i.check(info(**NEW), None) is None and conf["identity"] == a
          and bool(i.check(info(**NEW), head(120, 120, 120))))


class Printer(ts.FakeMoonraker):
    def __init__(self, hardware, size=(270, 270, 275), trusted=True):
        super().__init__()
        self.hardware, self.size, self.trusted = hardware, size, trusted
        self.keys = []

    def app(self):
        app = super().app()
        app.router.add_get("/machine/system_info", self.h_sys)
        app.router.add_get("/printer/objects/query", self.h_query)
        return app

    def seen(self, request):
        k = request.headers.get("X-Api-Key")
        if k:
            self.keys.append(k)
        return self.trusted or k == "KEY" or \
            request.query.get("token") == "ONESHOT"

    async def h_sys(self, request):
        if not self.seen(request):
            return ts.web.json_response({"error": {"message": "no"}},
                                        status=401)
        return ts.web.json_response({"result": info(**self.hardware)})

    async def h_query(self, request):
        if not self.seen(request):
            return ts.web.json_response({}, status=401)
        return ts.web.json_response({"result": {"status": {
            "toolhead": head(*self.size)}}})

    async def h_oneshot(self, request):
        self.seen(request)
        return ts.web.json_response({"result": "ONESHOT"})

    async def answer(self, method, params):
        if method == "machine.system_info":
            return info(**self.hardware)
        r = await super().answer(method, params)
        if method == "printer.objects.query" and "toolhead" in r["status"]:
            r["status"]["toolhead"].update(head(*self.size))
        return r


async def test_host():
    print("Standalone: the router gives a printer's address away")
    from pushraker import extensions
    from pushraker.standalone import host as hostmod
    extensions.REGISTRY.install_dir = None

    async def serve(p, port=0):
        s = TestServer(p.app(), port=port)
        await s.start_server()
        return s

    async def stop(server, p):
        # (its open connections first: the server waits a minute for them)
        for ws in p.ws:
            await ws.close()
        await server.close()
    martha, bob = Printer(A), Printer(B)
    sm, sb = await serve(martha), await serve(bob)
    port = sm.port          # (a closed TestServer forgets it)
    data = tempfile.mkdtemp(prefix="identity_")
    path = os.path.join(data, "standalone.json")
    with open(path, "w") as f:
        json.dump({"printers": [
            {"id": "martha", "name": "Martha", "api_key": "KEY",
             "url": f"http://127.0.0.1:{sm.port}"},
            {"id": "bob", "name": "Bob",
             "url": f"http://127.0.0.1:{sb.port}"}]}, f)
    host = hostmod.Host(data)
    client = TestClient(TestServer(host.app()))
    await client.start_server()
    try:
        m = host.printers["martha"]
        # A destination: an ntfy server here
        said = []

        async def ntfy(request):
            said.append(str(dict(request.headers)) + str(
                (await request.read()).decode("utf-8", "replace")))
            return ts.web.json_response({"id": "x"})
        app = ts.web.Application()
        app.router.add_route("*", "/{x:.*}", ntfy)
        phone = TestServer(app)
        await phone.start_server()
        for what, body in (
                ("config", {"enabled": True, "destinations": [
                    {"id": "d1", "type": "ntfy", "name": "Phone",
                     "enabled": True, "server":
                     f"http://127.0.0.1:{phone.port}"}],
                    "dest_channels": {"d1": "test"}}),
                ("universal", {"rows": {"pushraker_error": {
                    "enabled": True, "priority": "high", "to": ["d1"]}},
                    "templates": {}, "channels": {"d1": "test"}})):
            r = await client.post(f"/p/martha/server/pushraker/{what}",
                                  json=body)
            check(f"(set up: {what})", r.status == 200, await r.text())

        def saved(pid):
            with open(path) as f:
                return next(p for p in json.load(f)["printers"]
                            if p["id"] == pid).get("identity")
        await ts.wait_for(lambda: saved("martha") and saved("bob"), 15)
        check("two printers from before: connected, what they're known by "
              "stored", m.client.connected.is_set()
              and (saved("martha") or {}).get("cpu") == A["cpu"]
              and (saved("bob") or {}).get("cpu") == B["cpu"], saved("bob"))
        # Martha off; Bob's printer answers there too
        await stop(sm, martha)
        await ts.wait_for(lambda: not m.client.connected.is_set(), 10)
        bob2 = Printer(B)
        s2 = await serve(bob2, port)
        await ts.wait_for(lambda: m.other(), 45)
        s = m.summary()
        check("not connected, and why", s["other"] and not s["connected"]
              and s["error"] == "Another printer answers at 127.0.0.1:"
              f"{port}: Bob", s)
        await parts.pause(3)
        check("...Martha's API key never sent to Bob's printer, nothing "
              "registered on it", not bob2.keys and not bob2.agents,
              (bob2.keys, bob2.agents))
        said = [x for x in said if "Another printer answers" in x]
        check("...one notification, with her name", len(said) == 1
              and "Martha: Not connected: " + s["error"] in said[0], said)
        page = await (await client.get("/p/martha/")).text()
        check("...its page is told", '"other": true' in page
              and 'id="nt-same"' in page)
        # The user says it's the same
        d = await (await client.post("/api/printers/martha/same")).json()
        check("It's the same printer: connected at once",
              d.get("connected") and not d.get("other"), d)
        m = host.printers["martha"]
        # Martha back
        await stop(s2, bob2)
        await ts.wait_for(lambda: not m.client.connected.is_set(), 10)
        m.conf["identity"] = im.facts(info(**A), head())
        p3 = Printer(A)
        s3 = await serve(p3, port)
        await ts.wait_for(lambda: m.client.connected.is_set(), 45)
        check("Martha back at her address: connected by herself",
              m.client.connected.is_set() and not m.other())
        # A new mainboard and a login: connected all the same
        await stop(s3, p3)
        await ts.wait_for(lambda: not m.client.connected.is_set(), 10)
        p4 = Printer(NEW, trusted=False)
        s4 = await serve(p4, port)
        await ts.wait_for(lambda: m.client.connected.is_set(), 45)
        check("a new mainboard, and a login needed: connected",
              m.client.connected.is_set(), m.client.last_error)
        await stop(s4, p4)
    finally:
        await client.close()
        await stop(sb, bob)
        await phone.close()
        shutil.rmtree(data, ignore_errors=True)


def bambu_cert(folder, serial):
    q = dict(check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    f = [os.path.join(folder, serial + x) for x in (
        ".cak", ".ca", ".key", ".csr", ".pem")]
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                    "-nodes", "-keyout", f[0], "-out", f[1], "-days", "1",
                    "-subj", "/CN=BBL CA"], **q)
    subprocess.run(["openssl", "req", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", f[2], "-out", f[3], "-subj",
                    f"/CN={serial}"], **q)
    subprocess.run(["openssl", "x509", "-req", "-in", f[3], "-CA", f[1],
                    "-CAkey", f[0], "-CAcreateserial", "-out", f[4],
                    "-days", "1"], **q)
    return f[4], f[2]


class BambuServer:
    """A Bambu Lab printer's port 8883 that refuses the access code."""

    def __init__(self, cert, key):
        self.got = []
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        c.load_cert_chain(cert, key)
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]

        def run():
            while True:
                try:
                    raw, _ = self.sock.accept()
                except OSError:
                    return
                try:
                    raw.settimeout(5)
                    s = c.wrap_socket(raw, server_side=True)
                    data = s.recv(4096)
                    self.got.append(data)
                    if data:
                        s.sendall(b"\x20\x02\x00\x05")  # not authorized
                    s.close()
                except OSError:
                    pass
        threading.Thread(target=run, daemon=True).start()


async def test_bambu():
    print("Bambu Lab: by the serial number in the certificate")
    import importlib
    bc = importlib.import_module("harnesses.bambu.client")
    bp = importlib.import_module("harnesses.bambu.protocol")
    tmp = tempfile.mkdtemp(prefix="identity_b_")
    mine, other = "030900TEST00001", "030900TEST00002"
    srv = BambuServer(*bambu_cert(tmp, other))
    port, bp.MQTT_PORT = bp.MQTT_PORT, srv.port

    async def attempt(others=(), **conf):
        conf = dict({"url": "bambu://127.0.0.1", "username": mine,
                     "connector": "bambu"}, **conf)
        srv.got.clear()
        c = bc.BambuClient("bambu://127.0.0.1", "", None, conf["username"],
                           "12345678")
        c.identity = im.Identity(conf, lambda: list(others), lambda: None,
                                 lambda w: True)
        try:
            await c._connect()
            why = ""
        except Exception as e:
            why = str(e)
        c._stop_mqtt()
        await parts.pause(.3)
        return why, any(b"12345678" in x for x in srv.got), c.identity
    try:
        bob = {"name": "Bob", "connector": "bambu", "username": other}
        why, sent, _i = await attempt([bob])
        check("another one added here: refused by name, no access code sent",
              (why, sent) == ("Another printer answers at 127.0.0.1: Bob",
                              False), (why, sent))
        why, sent, _i = await attempt(identity={"serial": mine})
        check("a stranger, the printer connected before: the same",
              (why, sent) == ("Another printer answers at 127.0.0.1: "
                              + other, False), (why, sent))
        why, sent, i = await attempt()
        check("a printer from before this version: tried, and then why",
              sent and why.endswith(other), (why, sent))
        i.same_printer()
        check("...It's the same printer (a new mainboard): its new serial "
              "number", i.conf["username"] == other, i.conf)
        why, sent, i = await attempt(username=other)
        check("its own certificate: the printer's own reason",
              sent and why == "the printer refused the access code", why)
        why, sent, i = await attempt(identity={"serial": other})
        check("a certificate it connected with before: never refused for it",
              sent and why == "the printer refused the access code", why)
    finally:
        bp.MQTT_PORT = port
        srv.sock.close()
        shutil.rmtree(tmp, ignore_errors=True)


async def main():
    test_rules()
    for t in (test_host, test_bambu):
        try:
            await asyncio.wait_for(t(), 240)
        except Exception as e:
            check(t.__name__, False, repr(e))


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.stdout.flush()
    os._exit(1 if _failures else 0)
