#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Moonraker client on Tornado (harnesses/moonraker/tornado_http.py):
what a printer whose Moonraker has no aiohttp (the Creality Hi) runs.
The client always uses it (on printers and standalone); here against the
standalone tests' fake Moonraker.

  python3 tests/test_tornado_client.py
"""

import asyncio
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "harnesses"))
sys.path.insert(0, HERE)

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


async def run():
    try:
        import tornado  # noqa: F401
    except ImportError:
        print("  skip  Tornado isn't installed")
        return
    from aiohttp.test_utils import TestServer
    from test_standalone import FakeMoonraker
    from moonraker import client as cl
    from moonraker import tornado_http as th
    fake = FakeMoonraker()
    srv = TestServer(fake.app())
    await srv.start_server()
    c = cl.MoonrakerClient(f"http://127.0.0.1:{srv.port}")
    try:
        check("the session is Tornado's stand-in",
              isinstance(c.session, th.ClientSession))
        c.start()
        await asyncio.wait_for(c.connected.wait(), 10)
        check("connects over the websocket and identifies",
              c.connected.is_set() and not c.last_error, c.last_error)
        r = await c.call("printer.objects.list")
        check("a JSON-RPC call", "print_stats" in (r or {}).get("objects", []),
              r)
        info = await c.http_json("GET", "/server/info")
        check("HTTP JSON", info.get("klippy_state") == "ready", info)
        with tempfile.TemporaryDirectory() as d:
            dest = os.path.join(d, "p.cfg")
            ok = await c.download("/server/files/config/printer.cfg", dest,
                                  1 << 20)
            with open(dest, "rb") as f:
                got = f.read()
            check("a download", ok and got == fake.files["config/printer.cfg"])
            check("a download over the limit is refused", not await
                  c.download("/server/files/config/printer.cfg",
                             os.path.join(d, "x"), 3))
        st, text = await c.fetch("/server/files/config/missing.cfg")
        check("a missing file: 404, told apart", st == 404 and text == "",
              (st, text))
        check("fetch_text", (await c.fetch_text(
            "/server/files/config/printer.cfg") or "").startswith(
                fake.files["config/printer.cfg"].decode()[:10]))
        await c.upload("config", "pushraker.cfg", b"[gcode_macro X]\n")
        check("an upload (multipart form)",
              fake.files.get("config/pushraker.cfg") == b"[gcode_macro X]\n",
              list(fake.files))
        fake.login = True
        c2 = cl.MoonrakerClient(f"http://127.0.0.1:{srv.port}",
                                username="paula", password="pw")
        c2.start()
        await asyncio.wait_for(c2.connected.wait(), 10)
        check("a user login, then the websocket with a one-shot token",
              c2.connected.is_set(), c2.last_error)
        await c2.close()
        fake.login = False
        await c.close()
        dead = cl.MoonrakerClient("http://127.0.0.1:9")
        dead.start()
        await asyncio.sleep(1.5)
        check("nothing answering: an error in words, no crash",
              not dead.connected.is_set() and dead.last_error, dead.last_error)
        await dead.close()
    finally:
        await srv.close()


def run_tornado_client_tests():
    asyncio.run(run())
    return _failures


if __name__ == "__main__":
    run_tornado_client_tests()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
