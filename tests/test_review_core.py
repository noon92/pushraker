#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the reviews of 25 Dec 2026 found in how a notification gets lost,
late, doubled or wrong, each with the case that went wrong. On
test_pushraker.py's stand-in Moonraker.

  python3 tests/test_review_core.py
"""

import asyncio
import errno
import logging
import os
import shutil
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
JobEvent = tp.JobEvent
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def mk(rids, values=None, **fake):
    """A component sending these notifications to one stand-in ntfy; its
    log."""
    tp.reset_world()
    log = []
    svc = tp.FakeService(log, "ntfy", **fake)
    server, c = tp.make(values or {}, {r: [("ntfy", svc, False)]
                                       for r in rids})
    return server, c, log


def titles(log):
    return [e["title"] for e in log if e["ok"]]


async def status(c, **objs):
    for k, v in objs.items():
        tp.STATE.setdefault(k, {}).update(v)
    await c._on_status_update(objs, 0.)
    await asyncio.sleep(.05)


async def job(server, event, state, **kw):
    tp.STATE["print_stats"] = tp.ps(state, **kw)
    await server.handlers["job_state:state_changed"](
        event, {}, tp.STATE["print_stats"])


async def test_full_temp_folder():
    print("A full temp folder: the notification without its picture")
    server, c, log = mk(["complete"])
    c._fetch_snapshot = types.MethodType(
        pn.PushNotifications._fetch_snapshot, c)
    c.snapshot_url = "http://127.0.0.1:9/snap"
    c._picture = lambda url: (b"\xff\xd8\xff\xd9", "")

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")
    real = tempfile.mkdtemp
    tempfile.mkdtemp = full
    try:
        ok = await c._send("complete", "Print complete", "Benchy")
    finally:
        tempfile.mkdtemp = real
    check("the text is sent", ok and len(titles(log)) == 1,
          (ok, log))
    check("and says why there's no picture",
          log and "No space left" in log[0]["body"] and
          not log[0]["attach"], log)

    # Anything else a picture fails with
    log.clear()

    async def broken(*a, **k):
        raise RuntimeError("camera code broke")
    c._fetch_snapshot = broken
    ok = await c._send("complete", "Print complete", "Benchy")
    check("a picture that raises: the text still sent",
          ok and len(titles(log)) == 1, (ok, log))


async def main():
    only = sys.argv[1:]
    for t in [v for k, v in globals().items() if k.startswith("test_")
              and callable(v) and (not only or k in only)]:
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(t.__name__, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
