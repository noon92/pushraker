#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Home Assistant plugin (plugins/home_assistant, pushraker.hass),
against a stand-in MQTT broker (mqtt_broker.py) and test_pushraker.py's
stand-in Moonraker.

  python3 tests/test_hass.py
"""

import asyncio
import json
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402
import mqtt_broker as fake  # noqa: E402

pn = tp.pn
hs = pn.hassmod
st = pn.cfgmod
REG = pn.extensions.REGISTRY
JobEvent = tp.JobEvent
ID = "home_assistant"
_passes = _failures = 0
hs.LOOK = .05
hs.EVERY = .3
hs.AWAY = (.1, .3)
hs.TIDY_TIMEOUT = 1.
OK = {"user": "ha", "token": "let-me-in"}


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def world(rows=("started", "paused", "error", "complete"), name="Martha",
          **kw):
    tp.reset_world()
    log = []
    server, c = tp.make({"name": name}, {
        r: [("ntfy", tp.FakeService(log, "ntfy", **kw), False)]
        for r in rows})
    server.component = c
    return server, c, log


def fresh():
    """No plugin settings, and nothing known to be at a broker."""
    REG._forget_versions(ID)
    hs.LINK = hs.Link()
    try:
        os.remove(hs.LINK._file())
    except OSError:
        pass


async def linked(b, *cs):
    fresh()
    for c in cs:
        hs.LINK.attach(c._hass)
    got = await hs.connect(dict(OK, server=b.address))
    await tp.came(lambda: len([t for t in b.retained if t.endswith("/state")])
                  >= len(cs), 5)
    return got


def state(b):
    return json.loads(b.kept("/state") or b"{}")


def events(b):
    return [json.loads(p) for p in b.of("/event")]


async def over(*cs):
    for c in cs:
        await c.close()


async def paused(server, why=""):
    tp.STATE["print_stats"] = tp.ps("paused")
    server.component._status["print_stats"].update(tp.STATE["print_stats"])
    if why:
        server.component._pause_said = (time.monotonic(), why)
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, tp.STATE["print_stats"])


def refused(fn):
    try:
        return fn()
    except Exception as e:
        return e


def test_settings():
    print("Its settings")
    fresh()
    mod = hs.plugin()
    o = mod.origin
    check("an address as people type it", o("192.168.1.30")
          == o("mqtt://192.168.1.30:1883/") == o(" 192.168.1.30:1883 ")
          == "mqtt://192.168.1.30:1883")
    check("Home Assistant's own page: the broker beside it",
          o("http://homeassistant.local:8123/lovelace/0")
          == "mqtt://homeassistant.local:1883")
    check("an encrypted one, by its port or by its name",
          o("192.168.1.30:8883") == o("mqtts://192.168.1.30")
          == "mqtts://192.168.1.30:8883")
    check("IPv6", o("mqtt://[fd00::2]") == "mqtt://[fd00::2]:1883")
    bad = [refused(lambda x=x: o(x)) for x in (
        "", "ftp://x", "mqtt://", "mqtt://u:p@host", "a b", "x:99999",
        "x:0")]
    check("what isn't one is refused", all(isinstance(e, mod.Trouble)
                                           for e in bad), bad)
    REG.set_option(ID, "server", "10.0.0.5")
    REG.set_option(ID, "user", " printer-user ")
    REG.set_option(ID, "password", " s3cret pass ")
    check("a password is kept as it was typed",
          REG.secret(ID, "password") == " s3cret pass "
          and REG.options(ID)["user"] == "printer-user")
    row = next(x for x in REG.overview([]) if x["id"] == ID)
    check("the page isn't given it", "s3cret" not in json.dumps(row), row)
    from pushraker import scrub
    check("out of logs and diagnostics: password, user, broker", {
        " s3cret pass ", "printer-user", "10.0.0.5"} <= set(
            scrub.settings_literals(st.defaults())))
    REG.set_option(ID, "server", "10.0.0.6")
    check("another broker doesn't get this one's password",
          REG.secret(ID, "password") == "")
    e = refused(lambda: REG.set_option(ID, "user", "a\nb"))
    check("a line break is refused", isinstance(e, mod.Trouble), e)
    fresh()


async def test_connect():
    print("Connect")
    b, (server, c, _log) = fake.Broker(), world()
    fresh()
    hs.LINK.attach(c._hass)
    r = await hs.connect({"server": b.address, "user": "ha",
                          "token": "wrong"})
    check("a wrong password, said", not r["ok"]
          and "doesn't accept" in r["text"], r)
    r = await hs.connect({"server": b.address})
    check("no login where one is needed", not r["ok"]
          and "wants a user name" in r["text"], r)
    check("...nothing stored, nothing sent", not REG.options(ID)["server"]
          and not b.messages, b.messages)
    r = await hs.connect({"server": b.address, "user": "ha"})
    check("a user name alone", not r["ok"] and "password" in r["text"], r)
    r = await hs.connect({"server": "127.0.0.1:9"})
    check("nobody there", not r["ok"] and "127.0.0.1:9" in r["text"], r)
    hs.CONNECT_TIMEOUT, was = .4, hs.CONNECT_TIMEOUT
    b.deaf = True
    r = await hs.connect(dict(OK, server=b.address))
    check("one that never answers", not r["ok"]
          and "doesn't answer" in r["text"], r)
    b.deaf, hs.CONNECT_TIMEOUT = False, was
    r = await hs.connect(dict(OK, server=b.address))
    await tp.came(lambda: b.kept("/state"), 5)
    check("connected", r == {"ok": True, "text": "Connected"}, r)
    r = await hs.connect({"server": b.address, "user": "ha", "token": ""})
    check("Reconnect with the stored password", r["ok"], r)
    r = await hs.connect({"server": b.address, "user": "other", "token": ""})
    check("...which isn't tried for another user", not r["ok"]
          and b.logins[-1] == ("ha", "let-me-in"), b.logins)
    check("every packet as the standard has it", not b.wrong, b.wrong)
    check("nothing is subscribed to: it can't be controlled",
          set(b.kinds) <= {3, 12, 14}, set(b.kinds))
    await over(c)

    async def not_mqtt(r, w):
        await r.read(10)
        w.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        w.close()
    s = await asyncio.start_server(not_mqtt, "127.0.0.1", 0)
    r = await hs.connect(dict(OK, server="127.0.0.1:%d"
                              % s.sockets[0].getsockname()[1]))
    check("a web server", not r["ok"] and "not as an MQTT" in r["text"], r)
    s.close()
    b.stop()


async def test_tls():
    print("Encrypted")
    folder = tempfile.mkdtemp()
    try:
        cert = fake.certificate(folder)
        other = fake.certificate(folder, "other")
    except (OSError, fake.subprocess.CalledProcessError):
        print("  skipped: no openssl here")
        return
    fresh()
    b, (_s, c, _log) = fake.Broker(cert=cert), world()
    hs.LINK.attach(c._hass)
    at = f"mqtts://{b.address}"
    r = await hs.connect(dict(OK, server=at))
    check("its own certificate: asked, and no password sent before",
          not r["ok"] and len(r["cert"]) == 64 and not b.logins, r)
    pin = r["cert"]
    r = await hs.connect(dict(OK, server=at, trust=pin))
    check("trusted: connected", r["ok"] and REG.options(ID)["certificate"]
          == pin, r)
    r = await hs.connect(dict(OK, server=at))
    check("...and still trusted with Reconnect", r["ok"], r)
    b.ctx.load_cert_chain(*other)
    n = len(b.logins)
    r = await hs.connect(dict(OK, server=at))
    check("another certificate since: not connected, no password sent",
          not r["ok"] and "another certificate" in r["text"]
          and r["cert"] not in ("", pin) and len(b.logins) == n, r)
    await over(c)
    b.stop()
    plain = fake.Broker()
    r = await hs.connect(dict(OK, server=f"mqtts://{plain.address}"))
    check("encrypted to a broker that isn't: said", not r["ok"], r)
    plain.stop()


async def test_values():
    print("What Home Assistant is told")
    b, (server, c, log) = fake.Broker(), world()
    c.page_url = lambda: "http://192.168.1.5:4665/p/martha/"
    await linked(b, c)
    what = json.loads(b.kept("/config"))
    node = what["device"]["identifiers"][0]
    check("a device by discovery, with its page", what["device"]["name"]
          == "Martha" and what["origin"]["name"] == "Pushraker"
          and what["device"]["configuration_url"].endswith("/martha/"), what)
    ids = [x["unique_id"] for x in what["components"].values()]
    check("each entity its own id, none that controls anything",
          len(set(ids)) == len(ids) and not re.search(
              "command_topic", json.dumps(what)), ids)
    check("no name or address in a topic", all(re.fullmatch(
        r"(homeassistant/device/pushraker_[0-9a-f]{12}/config|"
        r"pushraker/[0-9a-f]{12}/(status|state|event|picture))", t)
        for t, _p, _r in b.messages), {t for t, _p, _r in b.messages})
    check("online, by the topic that its availability names",
          b.retained[what["availability_topic"]] == b"online")
    keys = set(state(b))
    read = set(re.findall(r"value_json\.(\w+)", json.dumps(what)))
    check("every value that it reads is there", read == keys, read ^ keys)
    check("only what can be sent is an event",
          set(hs.kinds()) >= {"paused", "error", "progress", "macro",
                              "custom"} and "progress_25" not in hs.kinds())
    tp.STATE["virtual_sdcard"] = {"file_position": 5000, "progress": .4}
    await tp.start_job(server)
    await tp.came(lambda: state(b).get("status") == "printing"
                  and events(b), 5)
    s = state(b)
    check("printing: file, progress, ETA", s["file"] == "Benchy"
          and isinstance(s["progress"], int) and s["eta"].endswith("+00:00")
          and s["attention"] == "OFF", s)
    n = len(b.of("/state"))
    await asyncio.sleep(1.)
    check("the same values aren't sent again", len(b.of("/state")) <= n + 1,
          len(b.of("/state")) - n)
    c.short_now.add(1)
    await tp.came(lambda: state(b).get("filament_short") == "ON", 5)
    check("not enough filament", state(b)["filament_short"] == "ON")
    await paused(server, "Filament ran out")
    await tp.came(lambda: state(b).get("reason") == "Filament ran out", 8)
    s = state(b)
    check("paused: needs attention, with the reason", s["attention"] == "ON"
          and s["reason"] == "Filament ran out" and s["status"] == "paused",
          s)
    await tp.came(lambda: len(events(b)) == 2 and b.kept("/picture"), 8)
    e = events(b)[-1]
    check("the notification as an event", e["event_type"] == "paused"
          and e["title"] == log[-1]["title"]
          and e["message"] == log[-1]["body"]
          and e["reason"] == "Filament ran out" and e["file"] == "Benchy",
          (e, log[-1]))
    check("...never kept by the broker", not any(
        t.endswith("/event") for t in b.retained))
    check("its camera picture", (b.kept("/picture") or b"")[:3]
          == b"\xff\xd8\xff")
    c.server.component = c
    c._maint_reached = lambda: False
    await tp.came(lambda: state(b).get("status") == "offline", 5)
    check("not reached during a print: attention", state(b)["reason"]
          == "Connection lost during a print", state(b))
    await over(c)
    await tp.came(lambda: b.retained.get(what["availability_topic"])
                  == b"offline", 5)
    check("Pushraker stopped: offline, still there",
          b.retained[what["availability_topic"]] == b"offline"
          and b.kept("/config") and node)
    b.stop()


async def test_not_sent():
    print("What isn't a notification isn't an event")
    b, (server, c, log) = fake.Broker(), world()
    await linked(b, c)
    c._muted, was = (lambda *a: True), c._muted
    await c._send("paused", "t", "b")
    c._muted = was
    compose = c._compose

    async def no(*a, **k):
        t, x, s = await compose(*a, **k)
        return t, x, dict(s, send="false")
    c._compose = no
    await c._send("paused", "t", "b")
    c._compose = compose
    await asyncio.sleep(.3)
    check("muted, or refused by its template", not events(b) and not log,
          events(b))
    c._quieted = lambda rid, own, dests, *a: (
        dests, {i: "test" for i in range(len(dests))})
    c._hist_held = lambda *a: None
    await c._send("paused", "t", "b")
    await tp.came(lambda: events(b), 5)
    check("held back by Do not disturb, which is for destinations: an "
          "event", len(events(b)) == 1 and not log, (events(b), log))
    await over(c)
    b.stop()


async def test_slow():
    print("A broker that is away never holds a notification up")
    b, (server, c, log) = fake.Broker(), world()
    await linked(b, c)
    b.stop()
    await tp.came(lambda: not hs.LINK.connected, 5)
    t = time.monotonic()
    ok = await c._send("error", "Failed", "x")
    check("sent as ever", ok and log and time.monotonic() - t < 2, log)
    check("said in the plugin's Settings", hs.LINK.status()["ok"] is False
          or hs.LINK.trouble is None, hs.LINK.status())
    b.retained.clear()
    b.start()
    await tp.came(lambda: events(b), 5)
    check("back: all of it again, and the event that waited",
          b.kept("/config") and b.kept("/status") == b"online"
          and len(events(b)) == 1, b.retained.keys())
    check("...once the broker has it, no more", not hs.LINK._events)
    b.acks = False
    await c._send("error", "Failed 2", "x")
    await tp.came(lambda: len(events(b)) == 2, 5)
    b.acks = True
    b.cut()
    await tp.came(lambda: len(events(b)) == 3, 5)
    check("one the broker never confirmed: again", events(b)[-1]["title"]
          == events(b)[-2]["title"], events(b))
    b.stop()
    hs.LATE, was = .3, hs.LATE
    await c._send("error", "Failed 3", "x")
    await asyncio.sleep(.5)
    b.start()
    await tp.came(lambda: hs.LINK.connected, 5)
    await asyncio.sleep(.3)
    hs.LATE = was
    check("a late one is dropped", len(events(b)) == 3, events(b))
    await over(c)
    b.stop()


async def test_gone():
    print("Removed")
    b = fake.Broker()
    (_s1, c1, _), (_s2, c2, _) = world(), world(name="Other")
    c1.printer_key, c2.printer_key = "one", "two"
    await linked(b, c1, c2)
    await c1._hass.picture(tp.snapshot_file())
    await tp.came(lambda: b.kept("/picture"), 5)
    check("two printers, two devices", len(b.retained) == 6,
          b.retained.keys())
    await over(c1)
    await hs.LINK.gone("one")
    check("a printer removed: all of its own, at once",
          len([t for t in b.retained if t.endswith("/config")]) == 1
          and not b.kept("/picture") and b.kept("/status") == b"online",
          b.retained.keys())
    b.stop()
    await tp.came(lambda: not hs.LINK.connected, 5)
    _s3, c3, _ = world()
    c3.printer_key = "three"
    hs.LINK.attach(c3._hass)
    await over(c2)
    await hs.LINK.gone("two")
    b.start()
    await tp.came(lambda: hs.LINK.connected
                  and not hs.LINK._kept()["gone"], 5)
    await tp.came(lambda: len(b.retained) == 3, 5)
    check("with the broker away: when it is back", [json.loads(p)["device"][
        "name"] for t, p in b.retained.items() if t.endswith("/config")]
        == ["Martha"], b.retained.keys())
    # Turned off
    REG.set_enabled(ID, False)
    await hs.LINK.refresh()
    await tp.came(lambda: b.kept("/status") == b"offline", 5)
    check("turned off: there, but offline", b.kept("/config")
          and b.kept("/status") == b"offline")
    await c3._send("error", "x", "y")
    REG.set_enabled(ID, True)
    await hs.LINK.refresh()
    await tp.came(lambda: b.kept("/status") == b"online", 5)
    await asyncio.sleep(.2)
    check("...and on again, with nothing from in between",
          b.kept("/status") == b"online" and not events(b))
    # Another broker
    b2 = fake.Broker()
    r = await hs.connect(dict(OK, server=b2.address))
    await tp.came(lambda: b2.kept("/state"), 5)
    check("another broker: gone from the old one", r["ok"]
          and not b.retained and b2.kept("/config"), b.retained)
    # Uninstalled
    was, REG.installed = REG.installed, lambda i: i != ID and was(i)
    try:
        await hs.LINK.refresh()
    finally:
        REG.installed = was
    await asyncio.sleep(.3)
    check("uninstalled: nothing left at the broker", not b2.retained,
          b2.retained)
    check("...nor here", not os.path.exists(hs.LINK._file()))
    check("no packet was wrong", not b.wrong and not b2.wrong,
          b.wrong + b2.wrong)
    await over(c3)
    b.stop()
    b2.stop()


async def test_off_then_uninstalled():
    print("Turned off, then uninstalled")
    b, (_server, c, _log) = fake.Broker(), world()
    await linked(b, c)
    REG.set_enabled(ID, False)
    await hs.LINK.refresh()
    await tp.came(lambda: b.kept("/status") == b"offline", 5)
    check("turned off: there, but offline", b.kept("/config"))
    was, REG.installed = REG.installed, lambda i: i != ID and was(i)
    try:
        await hs.LINK.refresh()
    finally:
        REG.installed = was
        REG.set_enabled(ID, True)
    await asyncio.sleep(.3)
    check("uninstalled after that: nothing left at the broker",
          not b.retained, b.retained.keys())
    check("...nor here", not os.path.exists(hs.LINK._file()))
    check("no packet was wrong", not b.wrong, b.wrong)
    await over(c)
    b.stop()


async def test_flood():
    print("A broker that never stops answering")
    b, (_server, c, _log) = fake.Broker(), world()
    got = await linked(b, c)
    client = hs.LINK.client
    check("connected", got.get("ok") and b.conns, got)
    late, last = 0., time.monotonic()
    junk = b"\xd0\x00" * 200000        # (answers to pings never sent)

    conn = b.conns[-1]

    def pour():
        try:
            for _ in range(20):
                conn.sendall(junk)
        except OSError:
            pass
    pouring = asyncio.get_running_loop().run_in_executor(None, pour)
    until = time.monotonic() + 1.5
    while time.monotonic() < until:
        await asyncio.sleep(.01)
        late = max(late, time.monotonic() - last - .01)
        last = time.monotonic()
    check("that connection is given up", client.over.is_set())
    check("everything else went on meanwhile", late < .2, late)
    b.cut()
    await pouring
    await tp.came(lambda: hs.LINK.connected, 5)
    check("...and it is connected to again", hs.LINK.connected)
    await over(c)
    b.stop()


async def main():
    await over(world()[1])          # (where the plugins' settings go)
    test_settings()
    for t in (test_connect, test_tls, test_values, test_not_sent, test_slow,
              test_gone, test_off_then_uninstalled, test_flood):
        await t()
    fresh()


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
