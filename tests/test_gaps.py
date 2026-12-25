#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What small breakages of the code went unnoticed by the other tests (the
review of 25 Dec 2026): each test here fails with its breakage in. On
test_pushraker.py's stand-in Moonraker.

  python3 tests/test_gaps.py [test_name ...]
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as T  # noqa: E402
from test_pushraker import (pn, ps, STATE, JobEvent, FakeService,  # noqa: E402
                            make, reset_world, start_job)

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:400]}")


async def test_queue_moves_on():
    """One nobody gets (its template: send = false) lets the next go."""
    reset_world(); log = []
    ntfy = FakeService(log, "ntfy")
    _s, c = make({}, {r: [("ntfy", ntfy, False)] for r in ("paused", "resumed")})
    c.settings = dict(pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"paused": {"contents": "{% set send = false %}x"}}
    first = asyncio.ensure_future(c._send("paused", "p", "x", delay=0.2))
    await asyncio.sleep(0.05)
    second = asyncio.ensure_future(c._send_unchecked("resumed", "r", "x"))
    done, _ = await asyncio.wait([second], timeout=2)
    first.cancel(); second.cancel()
    check("the next notification goes out", done and [e["title"] for e in log] == ["r"], log)


async def tries_for(why, fail=99):
    reset_world(); log = []
    ch = "email" if "b'" in why else "ntfy"
    svc = FakeService(log, ch, fail=fail, why=why)
    _s, c = make({}, {"complete": [(ch, svc, ch == "email")]})
    await c._send_unchecked("complete", "done", "x")
    return len(log), log[-1]["ok"]


async def test_wrong_password_not_retried():
    for why in ("error=403", "SMTPAuthenticationError: (535, b'5.7.8 bad')",
                "SMTPAuthenticationError: (534, b'5.7.9 app password')"):
        got = await tries_for("Failed: " + why)
        check(f"{why}: one attempt", got == (1, False), got)


async def test_busy_server_retried():
    """429, 404, 413, 5xx: tried again (only a wrong login isn't)."""
    for code in (404, 408, 413, 429, 500, 503):
        got = await tries_for(f"Failed: error={code}", fail=1)
        check(f"HTTP {code}: tried again, and sent", got == (2, True), got)


async def test_no_internet_not_counted():
    reset_world(); log = []
    svc = FakeService(log, "ntfy", fail=99, why="Connection refused")
    _s, c = make({}, {"complete": [("ntfy", svc, False)]})
    net, real = iter([False, True]), pn.has_internet
    pn.has_internet = lambda *a: next(net, True)
    try:
        await c._send_unchecked("complete", "done", "x")
    finally:
        pn.has_internet = real
    want = 2 + len(pn.SEND_RETRY_DELAYS)
    check("the attempt made without internet isn't one of the five",
          len(log) == want, (len(log), want))


async def test_public_server_needs_internet():
    for host, local in (("192.168.1.20", True), ("fd00::1", True),
                        ("ntfy.lan", True), ("nas", True), ("8.8.8.8", False),
                        ("2001:4860:4860::8888", False), ("ntfy.example.com", False)):
        d = pn.Destination("ntfy", FakeService([], "ntfy"), False)
        d.ap.srv.host = host
        check(f"{host}: {'local' if local else 'needs the internet'}",
              pn.dest_is_local(d) is local)


async def test_real_retry_times():
    """The values as shipped (test_pushraker.py replaces them)."""
    import subprocess
    out = subprocess.run([sys.executable, "-c", (
        "import sys; sys.path[:0] = %r; import pushraker.component as p; "
        "print(p.SEND_RETRY_DELAYS, p.STATUS_EXPIRY, p.INTERNET_WAIT, "
        "p.SEND_GAP, p.HOOK_RECHECK)") % [T.WORK, T.SRC]],
        stdout=subprocess.PIPE, text=True).stdout.strip()
    check("five attempts over a minute; status ones for 5 minutes; the "
          "internet for 10; ntfy 2 s apart", out ==
          "(6, 10, 14, 30) 300.0 600.0 {'ntfy': 2.0} (10.0, 20.0, 60.0)", out)


async def test_error_through_the_other_ntfy():
    reset_world(); log = []; pn._ERRORS_SEEN.clear()
    bad = FakeService([], "ntfy", fail=99, why="Failed: error=401")
    good = FakeService(log, "ntfy")
    _s, c = make({}, {r: [] for r in ("complete", "pushraker_error")})
    a, b = (pn.Destination("ntfy", bad, False, "Phone"),
            pn.Destination("ntfy", good, False, "Tablet"))
    c.rows["complete"] = ("none", [a])
    c.rows["pushraker_error"] = ("none", [a, b])
    await c._send_unchecked("complete", "done", "x")
    await asyncio.sleep(0.4)
    check("one ntfy destination failing is told through the other",
          len(log) == 1 and "Phone" in log[0]["body"], log)


async def test_limit_whole_time():
    reset_world(); log = []
    svc = FakeService(log, "ntfy")
    _s, c = make({}, {"error": [("ntfy", svc, False)]})
    c.settings = dict(pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"error": {"limit": 5}}
    n = len(pn.PARITY_LOG)
    await c._send("error", "x", "code")
    c._last_sent["error"] -= 290
    await c._send("error", "x", "code")
    check("4 min 50 s later: still held back", len(log) == 1, len(log))
    del pn.PARITY_LOG[n:]


async def test_unsent_doesnt_count_for_limit():
    reset_world(); log = []
    svc = FakeService(log, "ntfy")
    _s, c = make({}, {"error": [("ntfy", svc, False)]})
    c.settings = dict(pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"error": {
        "limit": 5, "contents": "{% if event.kind == 'fault' %}{% set send = false %}{% endif %}b"}}
    n = len(pn.PARITY_LOG)
    await c._send("error", "x", "code", event={"kind": "fault"})
    await c._send("error", "x", "code", event={"kind": "paused"})
    check("one a template held back doesn't use up the 5 minutes",
          len(log) == 1, len(log))
    del pn.PARITY_LOG[n:]


async def test_priority_keeps_timeouts():
    reset_world()
    _s, c = make({}, {})
    ap = pn.apprise.Apprise(); ap.add("ntfy://ntfy.example.com/a")
    d = pn.Destination("ntfy", ap, False, "Phone")
    c.priority_urls = {"complete": "ntfy://ntfy.example.com/a?priority=default",
                       "complete@high": "ntfy://ntfy.example.com/a?priority=high"}
    got = c._at_priority("complete", [d], "high")[0]
    srv = list(got.ap)[0]
    check("a template's priority: the same long timeouts", got is not d and
          srv.socket_read_timeout >= pn.SEND_READ_TIMEOUT and
          srv.socket_connect_timeout >= pn.SEND_CONNECT_TIMEOUT,
          (srv.socket_read_timeout, srv.socket_connect_timeout))


async def job(rows, **kw):
    reset_world(); log = []
    svc = FakeService(log, "ntfy")
    s, c = make({}, {r: [("ntfy", svc, False)] for r in rows})
    return s, c, log


async def test_ended_while_starting():
    s, c, log = await job(("started", "cancelled"))
    on = s.handlers["job_state:state_changed"]
    STATE["print_stats"] = ps("printing")
    await s.handlers["server:klippy_ready"]()
    real = c._start_job

    async def slow(*a, **k):
        got = await real(*a, **k)
        await asyncio.sleep(0.2)
        return got
    c._start_job = slow
    t = asyncio.ensure_future(on(JobEvent.STARTED, {}, ps("printing")))
    await asyncio.sleep(0.1)
    STATE["print_stats"] = ps("cancelled")
    await on(JobEvent.CANCELLED, {}, ps("cancelled"))
    await t; await asyncio.sleep(0.4)
    check("cancelled while it was starting: no Print started after it",
          len(log) == 1 and "cancelled" in log[0]["title"], [e["title"] for e in log])


async def test_paused_fault_then_error():
    s, c, log = await job(("error", "paused", "shutdown"))
    await start_job(s); on = s.handlers["job_state:state_changed"]
    ex = {"level": 2, "id": 532, "index": 0, "code": 2, "message": "noodle"}
    STATE["print_stats"] = ps("paused", exception=ex)
    await on(JobEvent.PAUSED, {}, STATE["print_stats"])
    STATE["print_stats"] = ps("error", exception=ex)
    await on(JobEvent.ERROR, {}, STATE["print_stats"])
    await asyncio.sleep(0.6)
    check("a fault that pauses, then ends the print: told once",
          len(log) == 1, [e["title"] for e in log])


async def test_restart_mid_print():
    """Moonraker restarted at 60 %: nothing already passed is sent again."""
    s, c, log = await job(("progress_25", "progress_50", "progress_75"))
    STATE["print_stats"] = ps("printing")
    STATE["virtual_sdcard"] = {"file_position": 7000, "progress": 0.6}
    await s.handlers["server:klippy_ready"]()
    await asyncio.sleep(0.3)
    if not c._job_active:
        await s.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, STATE["print_stats"])
    await c._on_status_update({"virtual_sdcard": {"file_position": 7100}}, 0.)
    await asyncio.sleep(0.4)
    check("joined at 60 %: no 25 % or 50 %", c._job_active and not log,
          (c._job_active, [e["title"] for e in log]))
    await c._on_status_update({"virtual_sdcard": {"file_position": 8600}}, 0.)
    await asyncio.sleep(0.4)
    check("...75 % when it gets there", len(log) == 1, [e["title"] for e in log])


async def test_unseen_end_then_new_job():
    s, c, log = await job(("complete",))
    await start_job(s)
    real = c._report_unseen

    async def slow(*a, **k):
        await asyncio.sleep(0.3)
    c._report_unseen = slow
    t = asyncio.ensure_future(c._report_unseen_end(ps("complete")))
    await asyncio.sleep(0.05)
    await start_job(s, "Next.gcode")
    await t
    check("a print started while the last one's end was being sent stays "
          "followed", c._job_active)


async def test_shutdown_told_once():
    s, c, log = await job(("shutdown", "error"))
    await start_job(s)
    STATE["webhooks"] = {"state": "shutdown", "state_message": "MCU lost"}
    ex = {"level": 3, "id": 1, "index": 0, "code": 9, "message": "MCU lost"}
    pn_sleep = c.settle_time
    await s.handlers["snapmaker:exception_notification"](ex)
    await s.handlers["server:klippy_shutdown"]()
    await asyncio.sleep(pn_sleep + 2.8)
    check("a shutdown with an error code: one notification",
          len(log) == 1, [e["title"] for e in log])


async def test_small_file_is_not_a_recovery():
    s, c, log = await job(("started", "resumed"))
    c.printer = T._ext("snapmaker_u1").SnapmakerU1([])
    c._pick = None
    STATE["virtual_sdcard"] = {"file_position": 1400, "progress": 0.04}
    c._status["virtual_sdcard"].update(STATE["virtual_sdcard"])
    st = ps("printing", print_duration=5)
    STATE["print_stats"] = st
    await s.handlers["job_state:state_changed"](JobEvent.STARTED, {}, st)
    await asyncio.sleep(0.4)
    check("4 % into a small file after 5 s (its start G-code): Print started",
          len(log) == 1 and "started" in log[0]["title"], [e["title"] for e in log])
    log.clear()
    STATE["print_stats"] = st = ps("printing", print_duration=400)
    await s.handlers["job_state:state_changed"](JobEvent.STARTED, {}, st)
    await asyncio.sleep(0.4)
    check("4 % with 400 s already printed (power back on): Print resumed",
          len(log) == 1 and "started" not in log[0]["title"], [e["title"] for e in log])


async def test_settings_written_whole():
    d = tempfile.mkdtemp(dir=T.WORK); st = pn.cfgmod
    p = os.path.join(d, "f"); st.Store._write(p, "old", 0o600)
    real, modes = os.open, []
    os.open = lambda *a, **k: (modes.append(a[2] if len(a) > 2 else None), real(*a, **k))[1]
    seen = []
    rep = os.replace
    os.replace = lambda a, b: (seen.append((open(a).read(), open(b).read())), rep(a, b))[1]
    try:
        st.Store._write(p, "new", 0o600)
    finally:
        os.open, os.replace = real, rep
    check("written beside, whole, then renamed over", seen == [("new", "old")], seen)
    check("a secrets file is never readable by others, not while written either",
          modes == [0o600], modes)


async def test_klippers_state():
    """Klipper's state, on every Moonraker that can say it"""
    from pushraker import compat

    class Getter:
        """Moonraker with nothing but its own function for it."""
        def __init__(self, state):
            self.get_klippy_state = lambda: state
    for state in ("startup", "shutdown", "ready"):
        for how, server in (("its function", Getter(state)),
                            ("its connection", type("S", (), {
                                "klippy_connection": type(
                                    "C", (), {"state": state})})())):
            got = (compat.klippy_starting(server),
                   compat.klippy_shutdown(server), compat.klippy_ready(server))
            check(f"{state}, from {how}", got == (
                state == "startup", state == "shutdown", state == "ready"),
                got)


async def main():
    for t in [v for k, v in globals().items() if k.startswith("test_")
              and callable(v) and (not sys.argv[1:] or k in sys.argv[1:])]:
        print((t.__doc__ or t.__name__).split("\n\n")[0])
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(t.__name__, False, repr(e))
    shutil.rmtree(T.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
