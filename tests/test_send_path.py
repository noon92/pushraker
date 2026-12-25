#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""One destination that fails never holds up or loses anything for the
others, nor its own later notifications for longer than is useful; and
what is out of date by the time it could go out isn't sent. Simulated
prints with dead, slow and refusing destinations beside a good one, on
test_pushraker.py's stand-in Moonraker. Minutes are run in fractions of a
second (scaled()); the times checked are in real seconds.

  python3 tests/test_send_path.py [test_name ...]
"""

import asyncio
import datetime
import logging
import os
import shutil
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
st = pn.cfgmod
JobEvent = tp.JobEvent
_passes = _failures = 0
REAL = {k: getattr(pn, k) for k in (
    "SEND_RETRY_DELAYS", "SEND_LATER_EVERY", "SEND_LATER_FOR",
    "INTERNET_WAIT", "INTERNET_POLL", "STATUS_EXPIRY", "REMIND_POLL",
    "PAUSE_SNAPSHOT_DELAY", "CUSTOM_EVENT_GAP", "SEND_LIMIT")
    if hasattr(pn, k)}
REAL["SEND_LATER_FOR"] = 600.
REAL["INTERNET_POLL"] = 15.
REAL.update({k: getattr(pn, k) for k in ("SEND_TOGETHER", "REMIND_HELD")
             if hasattr(pn, k)})
REFUSED_400 = "Failed to send notification: Bad Request, error=400."
DOWN = "Connection refused"


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:700]}")


def scaled(k):
    """Time runs k times faster in the send path."""
    for name, real in REAL.items():
        setattr(pn, name, tuple(x / k for x in real)
                if isinstance(real, tuple) else real / k)
    pn.SEND_LIMIT = REAL["SEND_LIMIT"]
    pn.PAUSE_SNAPSHOT_DELAY = REAL["PAUSE_SNAPSHOT_DELAY"]
    pn.CUSTOM_EVENT_GAP = REAL["CUSTOM_EVENT_GAP"]


class Svc(tp.FakeService):
    """A destination that answers as rule(title, body, attach) says: ""
    takes it, anything else is what Apprise would log for the failure."""

    def __init__(self, log, channel, rule=None, delay=0.):
        super().__init__(log, channel, delay=delay)
        self.rule = rule or (lambda *a: "")

    async def async_notify(self, body, title, attach=None, notify_type=None,
                           **_k):
        self.why = self.rule(title, body, attach)
        self.fail = 1 if self.why else 0
        return await super().async_notify(body, title, attach, notify_type)


def mk(rows, dests, image="none"):
    """A component sending these notifications to {name: Svc}."""
    tp.reset_world()
    server, c = tp.make({}, {})
    c.rows = {r: ("spool" if r.startswith(("filament", "spool")) else image,
                  [pn.Destination(s.channel, s, s.channel == "email", n)
                   for n, s in dests.items()]) for r in rows}
    s = st.defaults("U1")
    s["destinations"] = [dict(st.new_destination(
        "email" if v.channel == "email" else "ntfy", n.lower()), name=n)
        for n, v in dests.items()]
    c.settings = s
    pn.dest_is_local = lambda d: True
    pn.has_internet = lambda *a: True
    return server, c


def got(log, channel=None):
    """What arrived, each by its title's last word ("⏸️ U1 paused":
    "paused")."""
    return [e["title"].split()[-1] for e in log if e["ok"]
            and channel in (None, e["channel"])]


def when(log, t0, k, title, channel=None):
    """When a notification arrived, in real seconds (None: it didn't)."""
    return next((round((e["t"] - t0) * k) for e in log if e["ok"]
                 and e["title"].endswith(title)
                 and channel in (None, e["channel"])), None)


async def job(server, event, state, **kw):
    tp.STATE["print_stats"] = tp.ps(state, **kw)
    await server.handlers["job_state:state_changed"](
        event, {}, tp.STATE["print_stats"])


ROW = dict(toolhead="T1", word="", status="red", needs="", remaining=0.,
           full=None, colour=None, name="PLA")


# ---- a dead, a slow destination beside a good one --------------------------

async def test_dead_beside_good():
    print("A dead destination beside a good one")
    k = 150.
    scaled(k)
    log = []
    server, c = mk(["paused", "resumed", "filament_low", "filament_short"],
                   {"Phone": Svc(log, "ntfy"),
                    "Mail": Svc(log, "email", lambda *a: DOWN)})
    t0 = time.monotonic()
    sent = await c._send("paused", "Paused", "x")
    took = (time.monotonic() - t0) * k
    check("a send answers once one destination has it, not when the dead "
          "one is given up", sent is True and took < 150, (sent, took))
    # What is sent one after the other (Not enough filament, then Spool
    # running low)
    await c._send_parts("filament_short", [("Short", "x", [ROW])])
    await c._send_parts("filament_low", [("Low", "x", [ROW])])
    at = [when(log, t0, k, t, "ntfy") for t in ("paused", "unknown", "low")]
    check("...so what follows it reaches the good one at once",
          None not in at and max(at) < 300, at)
    tries = len([e for e in log if e["channel"] == "email"])
    await asyncio.sleep(700 / k)
    more = len([e for e in log if e["channel"] == "email"])
    check("...while the dead one is still tried, for 10 minutes",
          tries < more and got(log, "email") == [], (tries, more))
    check("...and the good one got each of them once",
          got(log, "ntfy") == ["paused", "unknown", "low"], got(log, "ntfy"))
    # All dead: False, once nobody will get it
    log.clear()
    server, c = mk(["paused"], {"Mail": Svc(log, "email", lambda *a: DOWN)})
    t0 = time.monotonic()
    sent = await c._send("paused", "Paused", "x")
    took = (time.monotonic() - t0) * k
    check("with no destination that takes it: answered once all gave up",
          sent is False and 500 < took < 1200, (sent, took))


async def test_slow_beside_good():
    print("A slow destination beside a good one")
    scaled(1.)
    pn.SEND_TOGETHER = .1
    log = []
    server, c = mk(["paused", "resumed"], {
        "Phone": Svc(log, "ntfy"), "Slow": Svc(log, "gotify", delay=2.)})
    t0 = time.monotonic()
    sent = await c._send("paused", "Paused", "x")
    await c._send("resumed", "Resumed", "x")
    took = time.monotonic() - t0
    check("the good one has both before the slow one answered the first",
          sent is True and took < 1.5
          and got(log, "ntfy") == ["paused", "resumed"], (took, got(log)))
    await asyncio.sleep(4.5)
    check("...and the slow one gets both, in their order",
          got(log, "gotify") == ["paused", "resumed"], got(log, "gotify"))
    check("...each recorded once sent",
          c._sent.get("paused", {}).get("count") == 1
          and not c._sent["paused"]["failed"], c._sent)


async def test_went_out():
    print("What went out with one destination dead")
    k = 300.
    scaled(k)
    log = []
    server, c = mk(["reconnected", "updates"],
                   {"Phone": Svc(log, "ntfy"),
                    "Mail": Svc(log, "email", lambda *a: DOWN)})
    c.reconnect_minutes = 0.
    t0 = time.monotonic()
    for _ in range(2):
        await c._on_connection_lost()
        await asyncio.sleep(700 / k)        # (unreachable for 11 min 40)
        await c._on_reconnected(700.)
        await asyncio.sleep(90 / k)
    titles = got(log, "ntfy")
    check("Connection lost, then Connection restored; a second outage "
          "within the hour isn't told",
          len(titles) == 2 and c._lost_sent_at is not None, titles)
    sent = await c._send("updates", "Updates", "x")
    check("an update's notification counts as sent (it isn't sent again "
          "at each check)", sent is True, sent)


# ---- a destination that refuses ---------------------------------------------

# ---- repeats and maintenance under Do not disturb ---------------------------

def night(c, t0, k, start=(22, 30)):
    """The clock runs k times faster from 25 Dec, `start`."""
    c._dnd_at = lambda ev=None: datetime.datetime(
        2026, 12, 25, *start) + datetime.timedelta(
            seconds=(time.monotonic() - t0) * k)


# ---- what is out of date, or isn't news --------------------------------------

# ---- around the send ----------------------------------------------------------

def trickle_server(trickle):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(64)

    def one(conn):
        try:
            conn.recv(65536)
            if trickle:
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: "
                             b"text/event-stream\r\n\r\n")
                while True:
                    conn.sendall(b": keepalive\n")
                    time.sleep(.05)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            conn.close()
        except OSError:
            pass

    def run():
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=one, args=(conn,), daemon=True).start()
    threading.Thread(target=run, daemon=True).start()
    return s


async def main():
    only = sys.argv[1:]
    for t in [v for name, v in globals().items() if name.startswith("test_")
              and callable(v) and (not only or name in only)]:
        try:
            await asyncio.wait_for(t(), 120)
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
    # (threads of the trickling server's sends may still be reading)
    sys.stdout.flush()
    os._exit(1 if _failures else 0)
