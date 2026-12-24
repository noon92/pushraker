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


class NoPictures(tp.FakeService):
    """A destination that refuses attachments (ntfy as it is installed)."""

    async def async_notify(self, body, title, attach=None, notify_type=None):
        self.fail = 1 if attach is not None else 0
        return await super().async_notify(body, title, attach, notify_type)


async def test_picture_refused():
    print("A destination that refuses pictures")
    tp.reset_world()
    log = []
    svc = NoPictures(log, "ntfy", why="Failed to send: error=413.")
    server, c = tp.make({}, {r: [("ntfy", svc, False)]
                             for r in ("first_layer", "paused")})
    waits = []
    real = asyncio.sleep

    async def sleep(d, *a):
        waits.append(d)
        await real(min(d, .01))
    asyncio.sleep = sleep
    try:
        t0 = time.monotonic()
        one = asyncio.ensure_future(c._send("first_layer", "First", "x"))
        await real(.05)
        two = asyncio.ensure_future(c._send("paused", "Paused", "x"))
        got = await asyncio.gather(one, two)
    finally:
        asyncio.sleep = real
    sent = [e for e in log if e["ok"]]
    check("both arrive, as text, in order", got == [True, True]
          and len(sent) == 2 and "layer" in sent[0]["title"]
          and "paused" in sent[1]["title"]
          and all(e["attach"] is None for e in sent), log)
    check("with no wait between the refusal and the text",
          not [w for w in waits if w >= pn.SEND_RETRY_DELAYS[0]], waits)
    check("each tried with its picture once", len(log) == 4, len(log))

    # A server that is only busy keeps its picture and its retries
    log.clear()
    busy = tp.FakeService(log, "ntfy", fail=1, why="error=503.")
    c.rows["first_layer"] = ("snapshot", [pn.Destination("ntfy", busy,
                                                         False)])
    with_delays = pn.SEND_RETRY_DELAYS
    pn.SEND_RETRY_DELAYS = (.05, .05, .05, .05)
    try:
        ok = await c._send("first_layer", "First", "x")
    finally:
        pn.SEND_RETRY_DELAYS = with_delays
    check("a 503: tried again with the picture", ok and len(log) == 2
          and log[1]["attach"] is not None, log)


async def pause(server, c, state, **kw):
    tp.STATE["print_stats"] = tp.ps(state, **kw)
    c._status["print_stats"].update(state=state)
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED if state == "paused" else JobEvent.RESUMED, {},
        tp.STATE["print_stats"])


async def test_timelapse_pause():
    print("A pause that nothing explains and that is over within moments "
          "(a timelapse parking the head)")
    was = pn.PAUSE_SNAPSHOT_DELAY
    pn.PAUSE_SNAPSHOT_DELAY = 1.
    try:
        await timelapse_pause()
    finally:
        pn.PAUSE_SNAPSHOT_DELAY = was


async def timelapse_pause():
    server, c, log = mk(["paused", "resumed", "error"])
    await tp.start_job(server)
    for _ in range(3):
        await pause(server, c, "paused")
        await asyncio.sleep(.2)
        await pause(server, c, "printing")
        await asyncio.sleep(.3)
    await asyncio.sleep(1.2)
    check("neither Print paused nor Print resumed, layer after layer",
          not log, titles(log))
    check("job.pause isn't left set", c._pause_now is None, c._pause_now)

    # One that lasts is told, and its resume after it
    await pause(server, c, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .3)
    told = titles(log)
    await pause(server, c, "printing")
    await asyncio.sleep(.4)
    got = titles(log)
    check("a pause that lasts: Print paused, on time", len(told) == 1
          and "paused" in told[0], told)
    check("...and Print resumed after it", len(got) == 2
          and "resumed" in got[1], got)

    # One with a reason is told, however short
    log.clear()
    c._pause_said = (time.monotonic(), "Filament sensor says no")
    await pause(server, c, "paused")
    await pause(server, c, "printing")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .5)
    got = titles(log)
    check("a pause with a reason, over at once: still told, then resumed",
          len(got) == 2 and "paused" in got[0] and "resumed" in got[1]
          and "Filament sensor says no" in log[0]["body"], log)

    # Paused off, resumed on: the same
    server, c, log = mk(["resumed"])
    await tp.start_job(server)
    await pause(server, c, "paused")
    await pause(server, c, "printing")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .4)
    check("with Print paused off: no Print resumed at every layer either",
          not log, titles(log))
    await pause(server, c, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .3)
    await pause(server, c, "printing")
    await asyncio.sleep(.4)
    check("...a pause that lasted: Print resumed", len(log) == 1,
          titles(log))


async def test_runout_resumed_by_hand():
    print("A runout with a backup spool expected, resumed by hand "
          "meanwhile")
    wait = pn.REFILL_WAIT
    pn.REFILL_WAIT = 1.5
    try:
        server, c, log = mk(["error", "paused", "resumed", "cancelled"])
        await tp.start_job(server)
        ex = {"level": 2, "id": 523, "index": 0, "code": 0,
              "message": "filament runout"}
        c._refill_expected = lambda e: True
        await pause(server, c, "paused", exception=ex)
        await asyncio.sleep(.6)
        await pause(server, c, "printing", exception=ex)
        await asyncio.sleep(2.5)
        got = titles(log)
        check("Print resumed, and no Error: paused after it",
              len(got) == 1 and "resumed" in got[0], got)
        # No refill and nobody there: the error, as before
        log.clear()
        ex = dict(ex, id=524, index=1)
        await pause(server, c, "paused", exception=ex)
        await asyncio.sleep(2.6)
        got = titles(log)
        check("still paused when the wait is over: the error",
              len(got) == 1 and "Error" in got[0], got)
    finally:
        pn.REFILL_WAIT = wait


async def test_job_pause_after_resume():
    print("job.pause after a quick resume")
    server, c, log = mk(["paused", "resumed"])
    await tp.start_job(server)
    real = c._query

    async def slow(objs, *a, **k):
        await asyncio.sleep(.3)
        return await real(objs, *a, **k)
    c._query = slow
    await pause(server, c, "paused")
    await pause(server, c, "printing")
    await asyncio.sleep(.8)
    check("not set again once the print has resumed", c._pause_now is None,
          c._pause_now)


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
