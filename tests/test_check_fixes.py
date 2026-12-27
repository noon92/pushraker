#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What going through the whole of Pushraker by a list, with sixteen
printers, found on 26 Dec 2026: each with the case that went wrong.

  python3 tests/test_check_fixes.py [test_name ...]     (needs aiohttp)
"""

import asyncio
import logging
import os
import ssl
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
sys.path.insert(0, os.path.dirname(HERE))
import test_gaps_standalone as gs  # noqa: E402

from pushraker import settings as st  # noqa: E402

ts, check = gs.ts, gs.ts.check
CONFIG = "/p/{}/server/pushraker/config"


async def second(client, host, name="Beta"):
    srv = ts.TestServer(ts.FakeMoonraker().app())
    await srv.start_server()
    _st, j = await ts.add_printer(
        client, address=f"127.0.0.1:{srv.port}", name=name)
    return srv, host.printers[j["result"]["id"]]


async def config(client, p, **body):
    r = await (client.post(CONFIG.format(p.id), json=body) if body else
               client.get(CONFIG.format(p.id)))
    return (await r.json()).get("result")


def zone(p):
    """The time zone it uses (set up or not)."""
    return st.time_zone(p.component.settings)


async def test_zone_and_address():
    print("A printer whose own page was never saved: time zone and address")
    from pushraker.standalone import host as hostmod
    # (the stand-in printers are on this computer, 127.0.0.1: taken here
    # as an address a phone can open, which a real one's is)
    opens, st.phone_host_ok = st.phone_host_ok, st.remote_host_ok
    async with gs.standalone() as (host, client, alpha):
        srv, beta = await second(client, host)
        try:
            await ts.wait_for(lambda: beta.component.env.known
                              and beta.component.settings.get("remote_host"))
            s = beta.component.settings
            check("nobody's browser yet: its address, no time zone",
                  s["remote_host"] == "127.0.0.1"
                  and s["printer_url"].startswith("http://127.0.0.1")
                  and s["browser_timezone"] == "", (
                      s["remote_host"], s["printer_url"],
                      s["browser_timezone"]))
            d = await (await client.get("/api/printers")).json()
            check("...which the page is told", d.get("timezone") == "", d)
            await client.post("/api/timezone", json={"timezone": "Mars !"})
            check("no time zone at all: not taken", host.zone() == "")
            r = await client.post("/api/timezone",
                                  json={"timezone": "Asia/Tokyo"})
            await ts.wait_for(lambda: all(
                zone(p) for p in (alpha, beta)))
            check("a page opened: every printer has its time zone",
                  r.status == 200 and all(
                      zone(p) == "Asia/Tokyo"
                      for p in (alpha, beta)),
                  [zone(p) for p in (alpha, beta)])
            await client.post("/api/timezone",
                              json={"timezone": "Europe/Paris"})
            check("...another browser's page only opened: as it was",
                  host.zone() == "Asia/Tokyo", host.zone())
            await config(client, alpha, name="Alpha",
                         browser_timezone="Europe/Athens")
            await ts.wait_for(
                lambda: zone(beta) == "Europe/Athens")
            check("one printer's page saved: the other's too",
                  zone(beta) == "Europe/Athens",
                  zone(beta))
            await config(client, alpha, name="Alpha", destinations=[{
                "id": "a1", "type": "webhook", "name": "Hook",
                "webhook_url": "http://127.0.0.1:9/x"}])
            await config(client, beta, enabled=True)
            got = beta.component.store.load()
            check("Enable now: stored with both, and used",
                  str(beta.component._zone()) == "Europe/Athens"
                  and got["enabled"] and got["remote_host"] == "127.0.0.1"
                  and got["printer_url"].startswith("http://127.0.0.1")
                  and got["browser_timezone"] == "Europe/Athens", got)
            # As an install before this one has it: Alpha's page saved,
            # Beta only turned on
            path = beta.component.store.settings_path
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(
                    x for x in text.splitlines() if not x.startswith((
                        "browser_timezone:", "remote_host:",
                        "printer_url:"))) + "\n")
            host.conf.pop("browser_timezone")
            host.save()
            again = hostmod.Host(host.data_dir)
            other = ts.TestClient(ts.TestServer(again.app()))
            await other.start_server()
            try:
                b = again.printers[beta.id].component
                await ts.wait_for(lambda: b.settings and b.env.known
                                  and b.settings.get("remote_host"))
                check("already stored without: both after a start, nothing "
                      "saved", str(b._zone()) == "Europe/Athens"
                      and b.settings["remote_host"] == "127.0.0.1"
                      and b.settings["printer_url"].startswith("http://127")
                      and not b.store.load()["remote_host"],
                      (b._zone(), b.settings.get("remote_host")))
            finally:
                await other.close()
        finally:
            st.phone_host_ok = opens
            await beta.close()
            await srv.close()


async def test_no_internet():
    print("Plugins, versions and updates without internet")
    import urllib.error
    from pushraker import extensions, i18n
    was = extensions.REGISTRY.opener

    def refuse(e):
        def opener(*_a, **_k):
            raise e
        return opener
    reg = extensions.REGISTRY
    try:
        for ask in (reg.check_updates, reg._history):
            for e, want in (
                    (urllib.error.URLError(OSError(
                        -2, "Name or service not known")), "no internet"),
                    (TimeoutError("timed out"), "no internet"),
                    (urllib.error.HTTPError("x", 503, "Busy", None, None),
                     "503")):
                reg.opener = refuse(e)
                try:
                    said = ask()
                except RuntimeError as err:
                    said = i18n.in_english(err)
                check(f"{ask.__name__}: {want}", want in str(said)
                      and "urlopen" not in str(said), said)
    finally:
        reg.opener = was


async def test_dest_names():
    print("A destination's name: as a printer's")
    for name in ("Dad's phone", "Phone #2", "Phone # 2", "# 1", '"q"',
                 "a, b", "[x]", "50% off", "naïve 📱", "x" * 32):
        with tempfile.TemporaryDirectory() as d:
            x = dict(st.new_destination("ntfy", "a1"), name=name)
            try:
                st.DestinationStore(d).save(
                    st.validate_destinations([x], [], {}))
                got = st.DestinationStore(d).load()[0]["name"]
            except st.ConfigError as e:
                got = e
        check(f"{name}: stored and read as it is", got == name, got)
    for name in ("x" * 33, "y" * 40):
        try:
            got = st.validate_destinations([dict(
                st.new_destination("ntfy", "a1"), name=name)], [], {})
        except st.ConfigError:
            got = None
        check(f"{name[:5]!r}...: refused", got is None, got)


async def login(client, p, word):
    r = await client.post(f"/api/printers/{p.id}/login",
                          json={"login": word})
    d = await r.json()
    return r.status, d.get("line") or (d.get("error") or {}).get("message")


async def changed(client, host, kind, refuse, new, bad):
    """What the General tab does: another code, key or password typed for
    this printer, which `refuse` made the printer want."""
    p = next(iter(host.printers.values()))
    pid, field = p.id, host.LOGINS[kind][0]
    was = p.conf[field]
    await config(client, p, name="Mine", bed_cool_temp=37)
    page = await (await client.get(f"/p/{pid}/")).text()
    check(f"{kind}: the page has a box for it, never what is stored",
          f'"login": "{kind}"' in page and f'"{was}"' not in page)
    st_, said = await login(client, p, bad)
    p = host.printers[pid]
    check("...a wrong one: said, and not kept",
          st_ == 400 and "refused" in str(said) and p.conf[field] == was,
          (st_, said))
    st_, said = await login(client, p, "")
    check("...an empty one is none", st_ == 400
          and host.printers[pid].conf[field] == was, (st_, said))
    refuse(new)
    st_, said = await login(client, p, new)
    p = host.printers[pid]
    await ts.wait_for(p.client.connected.is_set, 10)
    got = await config(client, p)
    with open(host.path, encoding="utf-8") as f:
        kept = new in f.read()
    check("...the new one: connected with it, its settings kept",
          st_ == 200 and said == "Connected" and kept
          and got["name"] == "Mine" and got["bed_cool_temp"] == 37
          and new not in str(got), (st_, said, p.client.last_error))


async def test_new_key():
    print("Another access code, key or password for a printer added before")
    import test_marlin as tm
    import test_prusa as tpr
    import prusa_printer as pp

    async def octo(o, w):
        def refuse(new):
            tm.KEY = new
        old = tm.KEY
        try:
            await changed(w.client, w.host, "octoprint", refuse,
                          "N" * 32, "W" * 32)
        finally:
            tm.KEY = old
    await tm.with_octo(octo)

    async def prusa(link, w):
        def refuse(new):
            link.password = new
        await changed(w.client, w.host, "prusa", refuse, "N3wPw", "Wr0ng")
    await tpr.with_printer(prusa)

    fake = ts.FakeMoonraker()
    fake.login = True
    word = ["KEY"]
    fake.authorised = lambda r: r.headers.get("X-Api-Key") == word[0] or \
        r.query.get("token") == "ONESHOT"
    async with gs.standalone() as (host, client, alpha):
        await host.remove_printer(alpha.id)
        srv = ts.TestServer(fake.app())
        await srv.start_server()
        await ts.add_printer(client, address=f"127.0.0.1:{srv.port}",
                             name="Klip", api_key="KEY")
        try:
            await changed(client, host, "key",
                          lambda new: word.__setitem__(0, new),
                          "NEWKEY", "WRONG")
        finally:
            for p in list(host.printers.values()):
                await p.close()
            await srv.close()


async def test_own_login():
    print("Pushraker's own password: its login page still lets in")
    async with gs.standalone() as (_host, client, _alpha):
        await client.post("/api/password", json={"password": "right"})
        client.session.cookie_jar.clear()
        for word, want in (("wrong", 200), ("right", 302)):
            r = await client.post("/login", data={"password": word},
                                  allow_redirects=False)
            check(f"{word}: {'in' if want == 302 else 'not in'}",
                  (r.status == 302) == (want == 302) and r.status < 500,
                  r.status)
        # (800 KB of small fields: a minute of the event loop to read)
        for path, body in (("/login", b"a=1&" * 200000),
                           ("/p/1/server/pushraker/mute_press",
                            b"[" + b"{}," * 9000 + b"{}]")):
            t0 = time.monotonic()
            r = await client.post(path, data=body, headers={
                "Content-Type": "application/x-www-form-urlencoded"})
            check(f"{path}, far more than it needs: refused at once",
                  r.status == 413 and time.monotonic() - t0 < 2,
                  (r.status, time.monotonic() - t0))

            if path != "/login":
                r = await client.get(path.replace("mute_press", "mute_print"),
                                     data=body, headers={
                                         "Content-Type": "application/json"})
                check("...with a GET too", r.status == 413, r.status)
                r = await client.post(path + "?key=made-up", headers={
                    "Content-Length": "0"})
                check("...one with nothing in it is answered",
                      r.status not in (413, 500), r.status)

            async def pieces():
                yield body
            r = await client.post(path, data=pieces())
            check("...also when it doesn't say how much it sends",
                  r.status == 413, r.status)


async def test_new_code():
    print("Another access code for an Elegoo and a Bambu Lab printer")
    import fake_elegoo as fe
    import test_elegoo as te

    async def cc2(w):
        await w.client.post(f"/api/printers/{w.p.id}/login",
                            json={"login": "x"})

        def refuse(new):
            w.fake.broker.password = new
        await changed(w.client, w.host, "cc2", refuse, "N3wCode", "Wr0ng")
        w.p = next(iter(w.host.printers.values()))
    await te.world(fe.Centauri2)(cc2)()

    import mqtt_broker as mb
    with tempfile.TemporaryDirectory() as d:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(*mb.certificate(d))

        def asked(topic, _payload):
            broker.publish(topic.replace("/request", "/report"), {
                "print": {"command": "push_status", "msg": 0,
                          "gcode_state": "IDLE", "hms": [],
                          "print_error": 0, "nozzle_temper": 25.,
                          "bed_temper": 24., "mc_percent": 0}})
        broker = fe.Broker("bblp", "12345678", asked, tls=tls)
        await broker.start()
        async with gs.standalone() as (host, client, alpha):
            await host.remove_printer(alpha.id)
            await host.ensure_connector(name="bambu")
            pr = await host.add_printer(
                "A1", "127.0.0.1", "", "03919A000000000", "12345678",
                kind="bambu")
            bp = sys.modules[type(pr.client).__module__].bp
            was, bp.MQTT_PORT = bp.MQTT_PORT, broker.port
            try:
                await ts.wait_for(pr.client.connected.is_set, 15)

                def refuse(new):
                    broker.password = new
                await changed(client, host, "bambu", refuse, "87654321",
                              "00000000")
                await broker.stop()
                p = next(iter(host.printers.values()))
                await ts.wait_for(lambda: not p.client.connected.is_set())
                st_, said = await login(client, p, "11112222")
                p = next(iter(host.printers.values()))
                check("switched off: kept for when it is back, and said",
                      st_ == 200 and str(said).startswith("Saved, not conn")
                      and p.conf["password"] == "11112222", (st_, said))
            finally:
                bp.MQTT_PORT = was
                for p in list(host.printers.values()):
                    await p.close()


async def test_removal_stopped_halfway():
    """A printer whose removal stopped before its folder was deleted (the
    computer went off): the next printer added under its name is a new one"""
    from pushraker.standalone import host as hostmod
    async with gs.standalone() as (host, client, alpha):
        await ts.wait_for(alpha.client.connected.is_set, 10)
        cur = await config(client, alpha)
        await config(client, alpha, **dict(cur, enabled=False,
                                           remote_host="10.9.8.7"))
        folder = os.path.join(host.data_dir, "printers", alpha.id)
        real, hostmod.shutil.rmtree = hostmod.shutil.rmtree, \
            lambda *a, **k: None
        try:
            await host.remove_printer(alpha.id)
        finally:
            hostmod.shutil.rmtree = real
        check("(the removed printer's folder is still there)",
              os.path.isdir(folder) and not host.conf["printers"])
        srv, p = await second(client, host, "Alpha")
        try:
            await ts.wait_for(p.client.connected.is_set, 10)
            s = await config(client, p)
            check("its settings aren't the removed printer's",
                  p.id == "alpha" and s.get("remote_host") != "10.9.8.7",
                  (p.id, s.get("remote_host")))
            # One that can't be deleted: left alone, under another id
            await host.remove_printer(p.id)
            os.makedirs(os.path.join(folder, "config"))
            hostmod.shutil.rmtree = lambda *a, **k: None
            try:
                srv2, p = await second(client, host, "Alpha")
            finally:
                hostmod.shutil.rmtree = real
            check("a folder that can't be deleted isn't the new printer's",
                  p.id == "alpha-2", p.id)
            await srv2.close()
        finally:
            for q in list(host.printers.values()):
                await q.close()
            await srv.close()


async def main():
    for name, t in list(globals().items()):
        if name.startswith("test_") and parts.wanted(name):
            try:
                await asyncio.wait_for(t(), 90)
            except BaseException as e:
                if os.environ.get("TRACE"):
                    import traceback
                    traceback.print_exc()
                check(name, False, repr(e))


if __name__ == "__main__":
    if ts.web is None:
        print("aiohttp isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
