#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the review of 26 Dec 2026 found around many printers, starts and
stops, clocks and files left behind, each with the case that went wrong.

  python3 tests/test_host_fixes.py [test_name ...]     (needs aiohttp)
"""

import asyncio
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import test_pushraker as tp  # noqa: E402
import test_core_fixes as cf  # noqa: E402

pn, check, patched = tp.pn, cf.check, cf.patched


async def test_lost_for_good():
    print("A printer that drops again within the hour, and stays off")
    tp.reset_world()
    log = []
    server, c = tp.make({}, {"reconnected": [
        ("ntfy", tp.FakeService(log, "ntfy"), False)]})
    c.reconnect_minutes = .1 / 60
    texts = []
    real = c._send

    async def send(rid, title, body, **k):
        texts.append((k["event"]["kind"], float(k["event"]["down"])))
        return await real(rid, title, body, **k)
    c._send = send
    with patched(pn, LOST_EVERY_MINUTES=1.5 / 60):
        await c._on_connection_lost()
        await asyncio.sleep(.4)
        await c._on_reconnected(.4)
        await c._on_connection_lost()
        await asyncio.sleep(.4)
        check("the second time: not sent while the limit lasts",
              [k for k, _ in texts] == ["lost", "restored"], texts)
        await asyncio.sleep(1.4)
        check("...sent once it is over, with the whole time without an "
              "answer", [k for k, _ in texts] == [
                  "lost", "restored", "lost"] and texts[-1][1] > .9, texts)
        await c._on_reconnected(2.)
        await asyncio.sleep(.2)
        check("...and then its Connection restored",
              [k for k, _ in texts][3:] == ["restored"], texts)
        del texts[:]
        await c._on_connection_lost()
        await asyncio.sleep(.4)
        await c._on_reconnected(.4)
        await asyncio.sleep(1.5)
        check("back before the limit is over: nothing", not texts, texts)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if not name.startswith("test_") or not callable(t) or \
                (only and name not in only):
            continue
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(name, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{cf._passes} passed, {cf._failures} failed")
    sys.exit(1 if cf._failures else 0)
