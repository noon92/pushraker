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
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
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
    async with gs.standalone() as (host, client, alpha):
        srv, beta = await second(client, host)
        try:
            await ts.wait_for(lambda: beta.component.env.known)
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
            await beta.close()
            await srv.close()


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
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
