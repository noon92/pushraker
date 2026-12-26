#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An incoming webhook with a very long title or message: cut at the
endpoint (250 and 20000 characters), with an ellipsis.

  python3 tests/test_hook_limit.py     (needs aiohttp)
"""

import asyncio
import json
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
import test_before_ready as tb  # noqa: E402

ts, pn, check = tb.ts, tp.pn, tb.check


async def main():
    print("A webhook's long title and message are cut")
    tp.reset_world()
    Request = tp.WebRequest
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(name="M")))
    await c._on_klippy_ready()
    s = json.loads(json.dumps(tb.SETTINGS))
    s["rows"]["macro_default"] = {"enabled": True, "to": ["d1"]}
    await c._save(s)
    key = (await c._ep_hooks(Request("POST", {"add": "Home"}))
           )["hooks"][0]["key"]
    seen = []

    async def macro(rid, title, message, priority, **more):
        seen.append((title, message))
    c._macro = macro
    try:
        for title, message in (("t" * 251, "m" * 20001),
                               ("t" * 250, "m" * 20000),
                               ("t" * 249 + " " + "x" * 9, "m" * 10 ** 6)):
            got = await c._ep_hook(Request("POST", {
                "key": key, "title": title, "message": message,
                "priority": "default"}))
            check("queued", got["queued"] is True, got)
        await parts.pause(.1)
        (t1, m1), (t2, m2), (t3, m3) = seen
        check("a title of 251: 250, ending in an ellipsis",
              t1 == "t" * 249 + "\u2026", len(t1))
        check("a message of 20001: 20000, ending in an ellipsis",
              m1 == "m" * 19999 + "\u2026", len(m1))
        check("exactly at the limits: as sent",
              t2 == "t" * 250 and m2 == "m" * 20000, (len(t2), len(m2)))
        check("no space before the ellipsis; a megabyte is 20000",
              t3 == "t" * 249 + "\u2026" and len(m3) == 20000,
              (t3[-3:], len(m3)))
        s["custom"] = [{"name": "Door", "enabled": True, "to": ["d1"],
                        "when": "", "title": "x", "contents": "y"}]
        await c._save(s)
        events = []

        async def send(rid, *a, event=None, **more):
            events.append(event)
            return True
        c._send = send
        await c._ep_hook(Request("POST", {
            "key": key, "notification": "Door", "values": {
                "file": "f" * 10 ** 6, "n": 3, "fault": {
                    "code": "c" * 10 ** 6}, "all": ["a" * 10 ** 6]}}))
        await tp.came(lambda: events, 5.)
        e = events[0]
        check("a custom notification's values: each text cut the same",
              [len(x) for x in (e["file"], e["fault"]["code"],
                                e["all"][0])] == [20000] * 3
              and e["n"] == 3, {k: len(str(v)) for k, v in e.items()})
    finally:
        await c.close()


if __name__ == "__main__":
    if ts.web is None:
        print("aiohttp isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
