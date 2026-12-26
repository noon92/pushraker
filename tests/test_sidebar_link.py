#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Mainsail sidebar link, standalone, changed while the printer
couldn't be reached. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_sidebar_link.py
"""

import asyncio
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


async def test_sidebar_link():
    print("Mainsail sidebar link, standalone: the printer not reachable")
    from pushraker import sidebar
    tp.reset_world()
    server, c = tp.make({}, {})
    files = {}

    class Client:
        down = True

        async def fetch(self, path):
            if self.down:
                raise RuntimeError("not connected to Moonraker")
            return (200, files[path]) if path in files else (404, "")

        async def fetch_bytes(self, path):
            got = None if self.down else files.get(path)
            return None if got is None else got.encode()

        async def call(self, method, params=None):
            if method != "server.files.move":
                raise RuntimeError("no such folder")
            files["/server/files/" + params["dest"]] = files.pop(
                "/server/files/" + params["source"])

        async def upload(self, root, name, data, path=""):
            files[f"/server/files/{root}/{path}/{name}"] = data.decode()

        async def delete_file(self, path):
            files.pop("/server/files/" + path, None)
    server.client = Client()
    c._on_printer = False
    c.store = c.store or object()     # (only looked at: is there one)
    c.page_url = lambda: "http://pushraker.lan:7130/p/u1/"
    c.settings = dict(c.settings or {}, mainsail_link=sidebar.SHOWN)
    c._sidebar_want = None
    await c._mainsail_link()
    check("the write failed: nothing on the printer", files == {}, files)
    server.client.down = False
    await c._mainsail_link()          # as at Klipper ready
    navi = json.loads(files.get(
        "/server/files/config/.theme/navi.json") or "[]")
    check("the printer back: the link is written then",
          [e.get("href") for e in navi]
          == ["http://pushraker.lan:7130/p/u1/"], files)
    server.client.down = True
    await c._mainsail_link()
    check("...and once written, not written again", c._sidebar_want is True)
    c.settings = dict(c.settings, mainsail_link=sidebar.HIDDEN)
    await c._mainsail_link()
    server.client.down = False
    await c._mainsail_link()
    check("taking it out while the printer is off waits the same way",
          "/server/files/config/.theme/navi.json" not in files, files)
    for t in list(c._tasks):
        t.cancel()
    await asyncio.sleep(0)


def main():
    print("Testing the Mainsail sidebar link")
    asyncio.run(test_sidebar_link())
    shutil.rmtree(tp.WORK, ignore_errors=True)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
