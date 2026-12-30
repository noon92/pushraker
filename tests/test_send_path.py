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
import json
import logging
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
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
# (test_pushraker.py shortens these three for its own tests)
REAL["SEND_RETRY_DELAYS"] = (6, 10, 14, 30)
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
    takes it, anything else is what its sender would log for the failure."""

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
    await parts.pause(4.5)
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

async def test_refused_text():
    print("One notification that its destination refuses")
    k = 100.
    scaled(k)
    log = []
    tg = Svc(log, "telegram",
             lambda t, b, a: REFUSED_400 if "paused" in t else "")
    server, c = mk(["paused", "resumed", "progress_50", "complete"],
                   {"Phone": tg, "Other": Svc(log, "ntfy")})
    t0 = time.monotonic()
    first = asyncio.ensure_future(c._send("paused", "U1 paused", "x"))
    await asyncio.sleep(.02)
    for rid, title in (("resumed", "U1 resumed"), ("progress_50", "U1 50%"),
                       ("complete", "U1 complete")):
        asyncio.ensure_future(c._send(rid, title, "x"))
    await asyncio.sleep(150 / k)
    at = [when(log, t0, k, t, "telegram")
          for t in ("resumed", "50%", "complete")]
    check("what follows it arrives at once, Progress too (not 10 minutes "
          "later)", None not in at and max(at) < 120, at)
    tries = [e for e in log if e["title"].endswith("paused")
             and e["channel"] == "telegram"]
    check("...and the refused one was tried once", len(tries) == 1,
          len(tries))
    check("...the other destination got all four",
          len(got(log, "ntfy")) == 4 and await first is True, got(log))
    # Email's 4xx mean "later": tried on
    for channel in ("email",):
        log.clear()
        state = {"n": 0}

        def rule(*a):
            state["n"] += 1
            return "" if state["n"] > 2 else \
                "Socket Exception: (450, b'mailbox busy')"  # (as mailsend.py)
        server, c = mk(["paused"], {"D": Svc(log, channel, rule)})
        sent = await c._send("paused", "Paused", "x")
        check(f"{channel}: a 4xx is tried again", sent is True
              and state["n"] == 3, (sent, state))


async def test_later_picture():
    print("A destination that refuses pictures, down for a minute and a "
          "half")
    k = 100.
    scaled(k)
    log = []
    t0 = time.monotonic()

    def rule(t, b, a):
        if (time.monotonic() - t0) * k < 90:
            return DOWN
        return REFUSED_400 if a else ""
    server, c = mk(["complete", "resumed"], {"Phone": Svc(log, "ntfy", rule)},
                   image="snapshot")
    first = asyncio.ensure_future(c._send("complete", "Complete", "x"))
    await parts.pause(.2)
    second = asyncio.ensure_future(c._send("resumed", "Resumed", "x"))
    sent = await first, await second
    at = when(log, t0, k, "complete")
    late = [e for e in log if (e["t"] - t0) * k > 90
            and e["title"].endswith("complete")]
    check("once it is back the text goes at once, when the picture is "
          "refused", sent == (True, True) and at is not None and at < 330
          and [bool(e["attach"]) for e in late] == [True, False],
          (sent, at, [(e["ok"], bool(e["attach"])) for e in late]))
    check("...and what waited behind it follows",
          got(log) == ["complete", "resumed"], got(log))


async def test_later_card_and_repeat():
    print("The attempts after the first minute")
    k = 200.
    scaled(k)
    log = []
    down = [True]
    cards = []
    real = pn.discord.carry_card if pn.discord is not None else None
    if real is not None:
        pn.discord.carry_card = lambda ap, card: cards.append(card)
    try:
        server, c = mk(["complete"], {"D": Svc(
            log, "discord", lambda *a: DOWN if down[0] else "")})
        r = asyncio.ensure_future(c._attempts(
            "complete", c.rows["complete"][1][0],
            c._reserve("discord:D", "complete"), "Complete", "x", {}, None,
            {}, {"state": "complete"}))
        await asyncio.sleep(100 / k)
        n = len(cards)
        down[0] = False
        ok = await r
        check("Discord: each later attempt carries its own status card",
              real is None or ok and len(cards) > n
              and cards[-1] == {"state": "complete"}, (ok, n, cards[-2:]))
    finally:
        if real is not None:
            pn.discord.carry_card = real
    # A repeat that was dealt with while its destination was down
    log.clear()
    down[0] = False
    server, c = mk(["error"], {"Phone": Svc(
        log, "ntfy", lambda *a: DOWN if down[0] else "")})
    c.settings["templates"] = {"error": {"remind": 5}}
    c._remind_every = lambda key: pn.PushNotifications._remind_every(
        c, key) / k
    await tp.start_job(server)
    await job(server, JobEvent.ERROR, "error", message="Heater fault")
    await asyncio.sleep(250 / k)
    down[0] = True
    while not (c._remind and c._remind["n"]):
        await asyncio.sleep(.01)
    await asyncio.sleep(120 / k)            # (past the first minute)
    await job(server, JobEvent.STARTED, "printing", filename="Next.gcode")
    down[0] = False
    await asyncio.sleep(200 / k)
    check("a repeat dealt with meanwhile isn't sent minutes later",
          c._remind is None and len(got(log)) == 1, got(log))


async def test_no_internet():
    print("No internet for 45 minutes")
    k = 400.
    scaled(k)
    log = []
    t0 = time.monotonic()

    def up():
        return (time.monotonic() - t0) * k > 45 * 60
    server, c = mk(["paused"], {"Phone": Svc(
        log, "telegram", lambda *a: "" if up() else DOWN)})
    pn.has_internet = lambda *a: up()
    pn.dest_is_local = lambda d: False
    sent = await c._send("paused", "Paused", "x")
    took = (time.monotonic() - t0) * k
    check("waited for 10 minutes in all, not for each attempt",
          sent is False and 550 < took < 1500, (sent, took))
    # Back within the 10 minutes: it arrives then
    log.clear()
    t0 = time.monotonic()

    def up():                               # noqa: F811
        return (time.monotonic() - t0) * k > 5 * 60
    pn.has_internet = lambda *a: up()
    server, c = mk(["paused"], {"Phone": Svc(
        log, "telegram", lambda *a: "" if up() else DOWN)})
    pn.dest_is_local = lambda d: False
    sent = await c._send("paused", "Paused", "x")
    at = when(log, t0, k, "paused")
    check("back after 5 minutes: sent then", sent is True
          and at is not None and 290 < at < 560, (sent, at))


async def test_lost_without_internet():
    print("The printer and the internet gone together")
    k = 400.
    scaled(k)
    log, net = [], [False]
    server, c = mk(["reconnected"], {"Phone": Svc(
        log, "telegram", lambda *a: "" if net[0] else DOWN)})
    pn.has_internet = lambda *a: net[0]
    pn.dest_is_local = lambda d: False
    c.reconnect_minutes = 10 / k
    again, pn.LOST_AGAIN = pn.LOST_AGAIN, tuple(
        x / k for x in pn.LOST_AGAIN)

    def out():
        return [e["title"] for e in log if e["ok"]]
    try:
        await c._on_connection_lost()
        await asyncio.sleep(25 * 60 / k)
        check("neither answers: nothing arrived", out() == [], out())
        net[0] = True
        await asyncio.sleep(45 * 60 / k)
        check("the internet is back and the printer isn't: Connection lost, "
              "once", len(out()) == 1 and "unreachable" in out()[0], out())
        await c._on_reconnected(4200.)
        await asyncio.sleep(.5)
        check("...then its Connection restored", len(out()) == 2, out())
        # Gone, back and gone again while the first is still being sent
        log.clear()
        net[0] = False
        c._lost_sent_at = None
        c.reconnect_minutes = 2 / k
        await c._on_connection_lost()
        await asyncio.sleep(4 * 60 / k)
        await c._on_reconnected(240.)
        await c._on_connection_lost()
        await asyncio.sleep(20 * 60 / k)
        net[0] = True
        await asyncio.sleep(90 * 60 / k)
        check("gone, back and gone again without internet: Connection lost "
              "once", len(out()) == 1, out())
        await c._on_reconnected(6000.)
        await asyncio.sleep(.5)
        check("...and its Connection restored", len(out()) == 2, out())
        c.reconnect_minutes = 10 / k
        # The printer answers before the internet does: neither is told
        log.clear()
        net[0] = False
        c._lost_sent_at = None
        await c._on_connection_lost()
        await asyncio.sleep(22 * 60 / k)
        await c._on_reconnected(1300.)
        net[0] = True
        await asyncio.sleep(40 * 60 / k)
        check("the printer is back first: nothing old is told",
              out() == [], out())
    finally:
        pn.LOST_AGAIN = again


# ---- repeats and maintenance under Do not disturb ---------------------------

def night(c, t0, k, start=(22, 30)):
    """The clock runs k times faster from 25 Dec, `start`."""
    c._dnd_at = lambda ev=None: datetime.datetime(
        2026, 12, 25, *start) + datetime.timedelta(
            seconds=(time.monotonic() - t0) * k)


async def test_repeat_do_not_disturb():
    print("Repeat until dealt with, through a night of Do not disturb")
    k = 2000.
    scaled(k)
    for mixed in (False, True):
        log = []
        dests = {"Phone": Svc(log, "ntfy")}
        if mixed:
            dests["Chat"] = Svc(log, "discord")
        server, c = mk(["paused", "resumed"], dests)
        c.settings["do_not_disturb"] = [
            "daily 22:00-07:00 faults to="
            + c.settings["destinations"][0]["id"]]
        c.settings["templates"] = {"paused": {"remind": 30}}
        c._remind_every = lambda key, c=c: \
            pn.PushNotifications._remind_every(c, key) / k
        c.history.own = True
        c.history.clear()
        t0 = time.monotonic()
        night(c, t0, k)
        await tp.start_job(server)
        await job(server, JobEvent.PAUSED, "paused")
        await asyncio.sleep(8.2 * 3600 / k)                 # to 06:42
        phone, chat = got(log, "ntfy"), got(log, "discord")
        if mixed:
            check("one destination awake: it gets the pause and 11 "
                  "repeats, the last one is kept for the morning",
                  phone == [] and len(chat) == 12
                  and c._remind is not None, (len(chat), c._remind))
        else:
            check("held back all night: nothing arrives, and none of the "
                  "12 repeats is used up", phone == []
                  and c._remind is not None and c._remind["n"] == 0,
                  (phone, c._remind and c._remind["n"]))
            held = [e for e in c.history.entries() if e["rid"] == "paused"]
            check("...and Notification history says it once, not at each "
                  "repeat", len(held) <= 1, len(held))
        if c._remind is not None:
            c._remind["since"] -= 8.5 * 3600    # (as long, on the clock)
        await asyncio.sleep(.7 * 3600 / k)                  # to 07:24
        body = next((e["body"] for e in log if e["ok"]
                     and e["channel"] == "ntfy"), "")
        check("in the morning one repeat arrives, saying how long the "
              "printer has waited", len(got(log, "ntfy")) == 1
              and "8h" in body, (got(log, "ntfy"), body))
        if mixed:
            check("...the last one, for both", "ast" in body
                  and len(got(log, "discord")) == 13 and c._remind is None,
                  (body, len(got(log, "discord"))))
        c._remind_over()


async def test_repeat_pace():
    print("Repeats with one destination dead")
    k = 200.
    scaled(k)
    log = []
    server, c = mk(["paused", "resumed"], {
        "Phone": Svc(log, "ntfy"),
        "Mail": Svc(log, "email", lambda *a: DOWN)})
    c.settings["templates"] = {"paused": {"remind": 5}}
    c._remind_every = lambda key: pn.PushNotifications._remind_every(
        c, key) / k
    await tp.start_job(server)
    t0 = time.monotonic()
    await job(server, JobEvent.PAUSED, "paused")
    await asyncio.sleep(1100 / k)
    at = [round((e["t"] - t0) * k) for e in log if e["ok"]][1:]
    check("the good one gets them every 5 minutes all the same",
          len(at) == 3 and at[0] < 450 and at[2] < 1100, at)
    late = [e for e in log if e["channel"] == "email"
            and "5m" in e["body"] and (e["t"] - t0) * k > 660]
    check("...and the dead one isn't tried with a repeat that the next "
          "one has overtaken", late == [], len(late))
    c._remind_over()
    # The last repeat, at a destination whose first attempt fails
    scaled(k)
    log, bad, n = [], [False], [0]

    def once(*a):
        n[0] += bad[0]
        return DOWN if n[0] == 1 else ""
    server, c = mk(["error"], {"Phone": Svc(log, "ntfy"),
                               "Other": Svc(log, "gotify", once)})
    c.settings["templates"] = {"error": {"remind": 5}}
    c._remind_every = lambda key: pn.PushNotifications._remind_every(
        c, key) / k
    await tp.start_job(server)
    await job(server, JobEvent.ERROR, "error", message="Heater fault")
    await parts.pause(.3)
    c._remind["n"] = pn.REMIND_MOST - 1
    bad[0] = True
    log.clear()
    await asyncio.sleep(400 / k)
    check("the last repeat reaches a destination whose first attempt "
          "failed", (len(got(log, "ntfy")), len(got(log, "gotify")))
          == (1, 1) and c._remind is None, [
              (e["channel"], e["ok"]) for e in log])
    # ...unless the printer no longer waits by then
    c._remind_over()
    await job(server, JobEvent.ERROR, "error", message="Heater fault")
    await parts.pause(.3)
    c._remind["n"] = pn.REMIND_MOST - 1
    log.clear()

    def dealt_with(*a):
        tp.STATE["print_stats"] = tp.ps("standby")
        return DOWN
    c.rows["error"][1][1].ap.rule = dealt_with
    await asyncio.sleep(400 / k)
    check("...and isn't tried again once that was dealt with",
          [(e["channel"], e["ok"]) for e in log]
          == [("ntfy", True), ("gotify", False)], [
              (e["channel"], e["ok"]) for e in log])
    await c.close()


async def test_maintenance_do_not_disturb():
    print("Maintenance due at night")
    scaled(1.)
    log = []
    server, c = mk(["maintenance"], {"Phone": Svc(log, "ntfy"),
                                     "Chat": Svc(log, "discord")})
    c.settings["do_not_disturb"] = [
        "daily 22:00-07:00 off to=" + c.settings["destinations"][0]["id"]]
    now = [datetime.datetime(2026, 12, 25, 23, 0)]
    c._dnd_at = lambda ev=None: now[0]
    item = {"id": "belts", "name": "Belts", "every": 1}
    c._maint_items = lambda: [item]
    c._maint.on = True
    c._maint.follow([item])
    c._maint.total += 2 * 3600
    c._ready_once = True
    c._maint_look = False
    pn.MAINT_GAP = 0.                   # (between prints: test_maintenance)
    c._status["print_stats"]["state"] = "standby"
    c.history.own = True
    c.history.clear()
    first = await c._maint_check()
    again = await c._maint_check()
    check("the destination that is awake gets it, once",
          first and not again
          and [e["channel"] for e in log] == ["discord"],
          (first, again, [(e["channel"], e["title"]) for e in log]))
    now[0] = datetime.datetime(2026, 12, 26, 7, 1)
    await c._maint_check()
    await c._maint_check()
    check("the one held back gets it once its Do not disturb is over; "
          "the other not a second time",
          sorted(e["channel"] for e in log) == ["discord", "ntfy"],
          [e["channel"] for e in log])
    # Pushraker started again in the night: still owed
    c._maint.owed = {"Phone": {"belts"}}
    c._maint_save()
    from pushraker import maintenance
    check("what one is still owed: kept over a restart",
          maintenance.Counter(c._maint.path).owed == {"Phone": {"belts"}})
    c._maint.owed = {}
    # Held back everywhere: said once, sent once in the morning
    log.clear()
    c.history.clear()
    c.settings["do_not_disturb"] = ["daily 22:00-07:00 off"]
    c._maint.done("belts")
    c._maint.total += 2 * 3600
    now[0] = datetime.datetime(2026, 12, 26, 23, 0)
    for _ in range(3):
        await c._maint_check()
    entries = [e for e in c.history.entries() if e["rid"] == "maintenance"]
    check("held back everywhere: nothing sent, one entry in the history",
          log == [] and len(entries) == 1, (log, len(entries)))
    now[0] = datetime.datetime(2026, 12, 27, 7, 1)
    for _ in range(3):
        await c._maint_check()
    check("...and each destination gets it once in the morning",
          sorted(e["channel"] for e in log) == ["discord", "ntfy"],
          [e["channel"] for e in log])
    log.clear()
    c._maint.owed = {"Phone": {"belts"}}
    c._maint.done("belts")
    await c._maint_check()
    check("done meanwhile: nothing more is owed", log == []
          and not any(c._maint.owed.values()), (log, c._maint.owed))


# ---- what is out of date, or isn't news --------------------------------------

async def test_timelapse():
    print("A timelapse that pauses and resumes at every layer")
    scaled(1.)
    pn.PAUSE_SNAPSHOT_DELAY = .4
    pn.CUSTOM_EVENT_GAP = 0.
    log = []
    server, c = mk(["paused", "resumed", "driver_hot", "custom_cam"],
                   {"Phone": Svc(log, "ntfy")})
    c.settings["custom"] = [dict(st.CUSTOM_DEFAULT, name="cam",
                                 when="job.layer >= 2", evaluate="layer",
                                 repeat="job_pause")]
    edits = []

    async def edit(rec, picture=True, paused=None, pictured=False):
        if not pictured:        # (the picture, after the text)
            edits.append(paused)
    c._onemsg_update = edit
    c.rows["progress_live"] = c.rows["paused"]
    await tp.start_job(server)
    c.printer.drivers = {"tmc2240 stepper_x": "X"}
    c._status.setdefault("tmc2240 stepper_x", {})
    c._onemsg_now()["sent"] = {"k": {"id": "1"}}
    c._onemsg_due = time.monotonic() + 999
    for layer in range(1, 9):
        await c._on_status_update({
            "print_stats": tp.ps("printing", info={"current_layer": layer}),
            "tmc2240 stepper_x": {"temperature": 108.}}, None)
        await asyncio.sleep(.05)
        await job(server, JobEvent.PAUSED, "paused")
        await asyncio.sleep(.02)
        await job(server, JobEvent.RESUMED, "printing")
        await parts.pause(.5)
    await parts.pause(.3)
    titles = got(log)
    hot = [t for t in titles if t == "hot"]
    check("Driver running hot once, not at every layer", len(hot) == 1,
          titles)
    check("a custom notification \"again after a pause\": once",
          titles.count("cam") == 1, titles)
    check("the Progress message isn't edited for them", edits == [], edits)
    check("...and no Print paused or resumed",
          len(titles) == 2, titles)
    # A pause that is told: all three as before
    await job(server, JobEvent.PAUSED, "paused")
    await parts.pause(.9)
    await job(server, JobEvent.RESUMED, "printing")
    await parts.pause(.3)
    await c._on_status_update({
        "print_stats": tp.ps("printing", info={"current_layer": 9}),
        "tmc2240 stepper_x": {"temperature": 108.}}, None)
    await parts.pause(.3)
    titles = got(log)
    check("a pause that is told: the Progress message says paused and "
          "resumed, and both notifications may come again",
          edits == [True, False]
          and titles.count("cam") == 2 and titles.count("hot") == 2,
          (edits, titles))


async def test_paused_then_failed():
    print("A pause with a reason, and the print fails before its picture")
    scaled(1.)
    pn.PAUSE_SNAPSHOT_DELAY = .4
    for end, state in ((JobEvent.ERROR, "error"),
                       (JobEvent.CANCELLED, "cancelled")):
        log = []
        server, c = mk(["paused", "error", "cancelled"],
                       {"Phone": Svc(log, "ntfy")})
        await tp.start_job(server)
        server.handlers["server:gcode_response"]("notify_pause Clogged")
        await job(server, JobEvent.PAUSED, "paused")
        await parts.pause(.1)
        await job(server, end, state)
        await parts.pause(1.)
        titles = got(log)
        if state == "error":
            check("failed: the Error alone, no Print paused after it",
                  titles == ["error"], titles)
        else:
            check("canceled: Print paused still comes, before it",
                  titles == ["paused", "cancelled"], titles)
    log = []
    server, c = mk(["paused"], {"Phone": Svc(log, "ntfy")})
    await tp.start_job(server)
    server.handlers["server:gcode_response"]("notify_pause Clogged")
    await job(server, JobEvent.PAUSED, "paused")
    await parts.pause(.1)
    await job(server, JobEvent.ERROR, "error")
    await parts.pause(1.)
    check("Error turned off: Print paused is still told",
          got(log) == ["paused"], got(log))


async def test_restored_and_limits():
    print("At most one every N minutes")
    scaled(1.)
    log = []
    server, c = mk(["reconnected", "dryer_lost"], {"Phone": Svc(log, "ntfy")})
    c.settings["templates"] = {"reconnected": {"limit": 60},
                               "dryer_lost": {"limit": 60}}
    c.reconnect_minutes = 0.
    await c._on_connection_lost()
    await parts.pause(.2)
    await c._on_reconnected(700.)
    await parts.pause(.2)
    check("Connection restored follows its Connection lost within the "
          "limit", len(got(log)) == 2, got(log))
    await c._send("dryer_lost", "Dryer lost", "x", event={"kind": "lost"})
    await c._send("dryer_lost", "Dryer back", "x", event={"kind": "back"})
    more = await c._send("dryer_lost", "Dryer lost again", "x",
                         event={"kind": "lost"})
    check("...a dryer's \"answers again\" too; the next lost is still "
          "limited", len(got(log)) == 4 and not more, got(log))
    # A send that reached nobody doesn't use the limit up
    k = 2000.
    scaled(k)
    log.clear()
    dead = [True]
    server, c = mk(["filament_low", "error"], {"Phone": Svc(
        log, "ntfy", lambda *a: DOWN if dead[0] else "")})
    c.settings["templates"] = {"filament_low": {"limit": 60},
                               "error": {"limit": 60}}
    a = await c._send_parts("filament_low", [("Low 1", "x", [ROW])])
    dead[0] = False
    b = await c._send_parts("filament_low", [("Low 2", "x", [ROW])])
    d = await c._send_parts("filament_low", [("Low 3", "x", [ROW])])
    check("a spool notification that reached nobody: the next one is "
          "sent, the one after that is limited",
          (bool(a), bool(b), bool(d)) == (False, True, False), (a, b, d))
    # Pushraker errors about the only destination it would go to
    scaled(1.)
    log.clear()
    server, c = mk([pn.ERROR_ROW], {"Phone": Svc(log, "ntfy")})
    c.settings["templates"] = {pn.ERROR_ROW: {"limit": 60}}
    only = c.rows[pn.ERROR_ROW][1][0]
    await c._send(pn.ERROR_ROW, "Error 1", "x", skip=only)
    sent = await c._send(pn.ERROR_ROW, "Error 2", "x")
    check("a Pushraker error that went nowhere doesn't silence the next",
          sent is True and len(got(log)) == 1, (sent, got(log)))
    # A custom notification, once per print job, that reached nobody
    k = 2000.
    scaled(k)
    log.clear()
    dead[0] = True
    server, c = mk(["custom_door"], {"Phone": Svc(
        log, "ntfy", lambda *a: DOWN if dead[0] else "")})
    cust = dict(st.CUSTOM_DEFAULT, name="door", repeat="job")
    c.settings["custom"] = [cust]
    await tp.start_job(server)
    await c._send_custom(cust, "condition")
    dead[0] = False
    check("a custom notification \"once per print job\" that reached "
          "nobody may be sent again", c._custom_due(cust),
          c._custom_job)
    await c._send_custom(cust, "condition")
    check("...and once it arrived, it isn't", not c._custom_due(cust)
          and len(got(log)) == 1, (c._custom_job, got(log)))


async def test_muted_end_and_queue():
    print("A muted print ends, the next one of the queue starts")
    scaled(1.)
    log = []
    server, c = mk(["started", "complete"], {"Phone": Svc(log, "ntfy")},
                   image="snapshot")

    async def slow(*a, **kw):
        await parts.pause(.3)
        return tp.snapshot_file()
    c._fetch_snapshot = slow
    await tp.start_job(server)
    await parts.pause(.6)
    log.clear()
    c._mute_set(True)
    await job(server, JobEvent.COMPLETE, "complete")
    await asyncio.sleep(.05)
    await job(server, JobEvent.STARTED, "printing", filename="Next.gcode")
    await parts.pause(1.2)
    check("its Print complete stays muted while the picture would be "
          "taken", "complete" not in got(log), got(log))


async def test_muted_end_and_queue_bed():
    print("A muted print ends, the next one starts while the bed is asked")
    scaled(1.)
    log = []
    server, c = mk(["started", "complete"], {"Phone": Svc(log, "ntfy")},
                   image="snapshot")

    async def slow():
        await parts.pause(.3)
        return False
    c._bed_cold = slow
    await tp.start_job(server)
    await parts.pause(.6)
    log.clear()
    c._mute_set(True)
    await job(server, JobEvent.COMPLETE, "complete")
    await asyncio.sleep(.05)
    await job(server, JobEvent.STARTED, "printing", filename="Next.gcode")
    await parts.pause(1.2)
    check("its Print complete stays muted while the bed's temperature "
          "is asked for", "complete" not in got(log), got(log))


async def test_cancelled_while_seeding():
    print("Cancelled during its set-up, the next print started at once")
    scaled(1.)
    log = []
    server, c = mk(["started", "progress_50"], {"Phone": Svc(log, "ntfy")})
    await server.handlers["server:klippy_ready"]()
    real = c._start_job
    gate = asyncio.Event()

    async def start(filename):
        if filename == "Big.gcode":
            await gate.wait()
            return 0.
        return await real(filename)
    c._start_job = start
    tp.STATE["print_stats"] = tp.ps("printing", "Big.gcode")
    first = asyncio.ensure_future(server.handlers[
        "job_state:state_changed"](JobEvent.STARTED, {},
                                   tp.STATE["print_stats"]))
    await asyncio.sleep(.05)
    await job(server, JobEvent.CANCELLED, "cancelled", filename="Big.gcode")
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await job(server, JobEvent.STARTED, "printing", filename="Small.gcode")
    await parts.pause(.2)
    active = c._job_active
    gate.set()
    await first
    check("the second print is still followed once the first one's "
          "set-up ends", active and c._job_active, (active, c._job_active))


# ---- around the send ----------------------------------------------------------

async def test_spool_picture_no_temp():
    print("A temp folder that can't be written: spool notifications")
    scaled(1.)
    log = []
    server, c = mk(["filament_low"], {"Phone": Svc(log, "ntfy")})
    real = tempfile.mkdtemp

    def refuse(*a, **kw):
        raise OSError(30, "Read-only file system")
    tempfile.mkdtemp = refuse
    try:
        sent = await c._send_parts("filament_low", [("Low", "x", [ROW])])
    finally:
        tempfile.mkdtemp = real
    check("sent, without the spool picture", sent is True
          and got(log) == ["low"] and not log[0]["attach"],
          (sent, got(log)))
    # ...and a look at the spools that raises doesn't end the watch
    looks = []

    async def poll(filename, track):
        looks.append(1)
        raise OSError(30, "Read-only file system")
    src = pn.PushNotifications._filament_watch
    import inspect
    text = inspect.getsource(src)
    check("a look at the spools that fails is caught in the watch's loop",
          re.search(r"await self\._poll_spools\(filename, track\)\n"
                    r"(?: {16}.*\n)*            except", text), "")


async def test_answer_limit_at_priority():
    print("A notification with its own priority or topic: answers limited")
    server, c = mk(["paused"], {"Phone": Svc([], "ntfy")})
    ap = pn.sending.Services()
    ap.add("json://127.0.0.1:9/x")
    c.rows["paused"] = ("none", [pn.Destination("ntfy", ap, False, "Phone",
                                                "json://127.0.0.1:9/x")])
    c.priority_urls = {"paused": "json://127.0.0.1:9/x",
                       "paused@max": "json://127.0.0.1:9/y"}
    moved = c._at_priority("paused", c.rows["paused"][1], "max")
    seen = []
    for s in moved[0].ap:
        s._send = lambda *a: seen.append(pn.answers._here.on) or True
    await moved[0].ap.async_notify(title="t", body="b")
    check("the address at a template's priority reads only the start of "
          "an answer", moved[0].ap is not ap and seen == [True], seen)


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


async def test_trickling_answer():
    print("A server that trickles its answer")
    from pushraker import answers
    real = answers.WITHIN if hasattr(answers, "WITHIN") else None
    answers.WITHIN = .5
    pn.SEND_LIMIT = .3
    servers = [trickle_server(True), trickle_server(False)]
    try:
        aps = []
        for s in servers:
            ap = pn.sending.Services()
            ap.add(f"json://127.0.0.1:{s.getsockname()[1]}/x")
            aps.append(ap)
        before = threading.active_count()
        for _ in range(14):
            await pn.PushNotifications._notify(aps[0], body="b", title="t")
        t = time.monotonic()
        ok = await pn.PushNotifications._notify(aps[1], body="b", title="t")
        check("after 14 attempts at it, a healthy destination is still "
              "sent to", ok is True and time.monotonic() - t < .3,
              (ok, time.monotonic() - t))
        await parts.pause(1.5)
        ok = await asyncio.wait_for(aps[0].async_notify(body="b", title="t"),
                                    5)
        # (it has said 200: the message is there)
        check("...and its own attempt ends when the answer doesn't", ok, ok)
        check("...no thread left reading", threading.active_count()
              <= before + 40, threading.active_count())
    finally:
        pn.SEND_LIMIT = REAL["SEND_LIMIT"]
        if real is not None:
            answers.WITHIN = real
        for s in servers:
            s.close()


async def test_dryer_raises():
    print("A plugin's dryer that raises")
    scaled(1.)

    class Adapter:
        name, object, fields = "Box", "box", ["t"]
        mode, n = "", 0

        def connected(self, status):
            return True

        def error(self, status):
            return ""

        def chambers(self, status):
            Adapter.n += 1
            if Adapter.mode == "ready" or Adapter.n > 1:
                raise KeyError("humidity")
            return {}
    find = pn.dryers.find
    pn.dryers.find = lambda *_args: [Adapter()]
    try:
        for mode in ("ready", "update"):
            Adapter.mode, Adapter.n = mode, 0
            log = []
            server, c = mk(["started", "progress_50", "complete"],
                           {"Phone": Svc(log, "ntfy")})
            tp.STATE["box"] = {"t": 1}
            failed = []
            try:
                await tp.start_job(server)
                await parts.pause(.3)
                await c._on_status_update({
                    "box": {"t": 2},
                    "virtual_sdcard": {"file_position": 6500,
                                       "progress": .55},
                    "print_stats": {"print_duration": 1200}}, 0.)
            except Exception as e:
                failed.append(repr(e))
            await parts.pause(.3)
            check(f"raising at {'Klipper ready' if mode == 'ready' else 'a status update'}"
                  ": started and 50 % arrive all the same",
                  not failed and got(log) == ["started", "50%"],
                  (failed, got(log)))
            check("...and that dryer is left alone from then on",
                  c._dryers == [], c._dryers)
    finally:
        pn.dryers.find = find


# ---- what is known before the slowest destination is through ---------------

def entry_of(c, title):
    return next((e for e in c.history.entries() if e["title"] == title), None)


async def test_history_before_the_end():
    print("History and pushraker.* while one destination is still tried")
    k = 100.
    scaled(k)
    log = []
    server, c = mk(["complete"], {"Phone": Svc(log, "ntfy"),
                                  "Mail": Svc(log, "email", lambda *a: DOWN)})
    await c._send("complete", "U1 complete h1", "x", plain=True)
    await asyncio.sleep(120 / k)
    e = entry_of(c, "U1 complete h1")
    check("in History once the first destination has it",
          e is not None and [(x["name"], x["ok"]) for x in e["sends"]]
          == [("Phone", True)], e)
    sent = c._sent.get("complete") or {}
    check("counted as sent from then (pushraker.complete.count)",
          sent.get("count") == 1 and sent.get("failed") is False
          and c._sent_last == "complete", sent)
    await c.close()
    await parts.pause(.2)
    e = entry_of(c, "U1 complete h1")
    mail = [x for x in (e or {}).get("sends", []) if x["name"] == "Mail"]
    check("Pushraker stopped: the destination that was still tried is in "
          "History, with its attempts",
          len(mail) == 1 and not mail[0]["ok"] and mail[0]["tries"] >= 5
          and "Attempt 1" in str(mail[0]["log"]), e)


async def test_history_written_by_several():
    print("Four destinations done at the same moment, on real threads")
    from pushraker import lowprio
    scaled(100.)
    log, slow = [], [.003]
    server, c = mk(["complete"], {n: Svc(log, "ntfy") for n in "ABCD"},
                   image="snapshot")

    # (test_pushraker.py's stand-in does the work in place)
    async def in_thread(fn, *args):
        return await asyncio.get_running_loop().run_in_executor(
            lowprio.POOL, fn, *args)
    c.eventloop.run_in_thread = in_thread
    c.history.keep = 200         # (one folder for all of these tests)
    replace = os.replace

    def slowly(a, b):
        if "entry.json" in str(a):
            time.sleep(slow[0])         # a printer's memory card
        return replace(a, b)
    os.replace = slowly
    try:
        for i in range(20):
            await c._send("complete", f"U1 several {i}", "x", plain=True,
                          snapshot=picture(), snapshot_ready=True)
        await parts.pause(.5)
    finally:
        os.replace = replace
    entries = [e for e in c.history.entries()
               if e["title"].startswith("U1 several ")]
    lost = [e["title"] for e in entries for x in e["sends"]
            if not x["picture"] or not c.history.picture_path(
                e["id"], x["picture"])]
    check("each has its entry, with all four destinations",
          len(entries) == 20 and all(len(e["sends"]) == 4 for e in entries),
          len(entries))
    check("...and its picture", not lost, lost)
    await c.close()


async def test_last_by_when_it_happened():
    print("pushraker.last with an older notification given up later")
    k = 200.
    scaled(k)
    log = []
    server, c = mk(["paused", "resumed"],
                   {"Phone": Svc(log, "ntfy"),
                    "Mail": Svc(log, "email", lambda *a: DOWN)})
    c.rows["resumed"] = ("none", c.rows["resumed"][1][:1])
    await c._send("paused", "U1 paused", "x")
    await asyncio.sleep(60 / k)
    await c._send("resumed", "U1 resumed", "x")
    await asyncio.sleep(700 / k)
    sent = c._sent.get("paused") or {}
    check("pushraker.last stays the newer one",
          c._sent_last == "resumed", c._sent_last)
    check("the older one counted once, and as failed at one destination",
          (sent.get("count"), sent.get("failed_count"), sent.get("failed"))
          == (1, 1, True), sent)
    # Nobody gets the older one: still not the last
    scaled(k)
    log = []
    server, c = mk(["paused", "resumed"],
                   {"Phone": Svc(log, "ntfy", lambda t, *a: DOWN
                                 if t.endswith("paused") else "")})
    first = asyncio.ensure_future(c._send("paused", "U1 paused", "x"))
    await asyncio.sleep(1 / k)
    c._gates["ntfy:Phone"]._tickets.clear()     # (not in each other's way)
    await c._send("resumed", "U1 resumed", "x")
    await first
    sent = c._sent.get("paused") or {}
    check("one that reached nobody isn't the last either",
          c._sent_last == "resumed" and sent.get("count") == 1
          and sent.get("failed") is True, (c._sent_last, sent))


async def test_closed_while_put_together():
    print("Pushraker stops while a notification is put together")
    scaled(100.)
    log = []
    server, c = mk(["paused"], {"Phone": Svc(log, "ntfy")})
    sending = asyncio.ensure_future(
        c._send("paused", "U1 paused", "x", delay=.3))
    await asyncio.sleep(.05)
    await c.close()
    sent = await sending
    await parts.pause(.1)
    check("not sent after close()", not sent and not log, (sent, log))
    check("its place in the line given up",
          not c._gates["ntfy:Phone"].waiting)


async def test_limit_while_failing():
    print("At most one every, with the destination down")
    k = 200.
    scaled(k)
    log, down = [], [True]
    server, c = mk(["paused"], {"Phone": Svc(
        log, "ntfy", lambda *a: DOWN if down[0] else "")})
    c.settings["templates"] = {"paused": {"limit": 60}}
    t0 = time.monotonic()
    first = asyncio.ensure_future(c._send("paused", "U1 A", "x", plain=True))
    await asyncio.sleep(540 / k)
    second = asyncio.ensure_future(c._send("paused", "U1 B", "x", plain=True))
    await asyncio.sleep(90 / k)
    down[0] = False
    await asyncio.sleep(70 / k)
    check("the first is given up, the second arrives",
          (await first, await second, got(log)) == (False, True, ["B"]),
          got(log))
    third = await c._send("paused", "U1 C", "x", plain=True)
    check("and uses the limit: the third is dropped",
          not third and got(log) == ["B"], got(log))
    # The first arrives after all: the second isn't sent on top of it
    scaled(k)
    log, down = [], [True]
    server, c = mk(["paused"], {"Phone": Svc(
        log, "ntfy", lambda *a: DOWN if down[0] else "")})
    c.settings["templates"] = {"paused": {"limit": 60}}
    first = asyncio.ensure_future(c._send("paused", "U1 A", "x", plain=True))
    await asyncio.sleep(200 / k)
    second = asyncio.ensure_future(c._send("paused", "U1 B2", "x", plain=True))
    await asyncio.sleep(20 / k)
    down[0] = False
    await asyncio.sleep(120 / k)
    e = entry_of(c, "U1 B2") or {}
    check("the first arrives late: the second isn't sent, and History "
          "says why", (await first, await second, got(log))
          == (True, False, ["A"]) and "at most one every"
          in str(e.get("sends")), (got(log), e.get("sends")))
    sent = c._sent.get("paused") or {}
    check("...and it counts neither as sent nor as failed",
          (sent.get("count"), sent.get("failed_count"), sent.get("failed"))
          == (1, 0, False), sent)
    # More than one behind the first: one of them is sent, no more
    scaled(k)
    log, down = [], [True]
    server, c = mk(["paused"], {
        "Phone": Svc(log, "ntfy", lambda *a: DOWN if down[0] else ""),
        "Tablet": Svc(log, "gotify", lambda *a: DOWN if down[0] else "")})
    c.settings["templates"] = {"paused": {"limit": 60}}
    t0 = time.monotonic()
    sends = [asyncio.ensure_future(c._send("paused", "U1 L0", "x",
                                           plain=True))]
    for i in range(1, 5):
        await asyncio.sleep(60 / k)
        sends.append(asyncio.ensure_future(
            c._send("paused", f"U1 L{i}", "x", plain=True)))
    await asyncio.sleep(max(0, t0 + 630 / k - time.monotonic()))
    # (one that comes after the first was given up, before any arrived)
    sends.append(asyncio.ensure_future(
        c._send("paused", "U1 L5", "x", plain=True)))
    await asyncio.sleep(1 / k)
    down[0] = False
    await asyncio.wait(sends, timeout=300 / k)
    await asyncio.sleep(120 / k)
    phone, tablet = got(log, "ntfy"), got(log, "gotify")
    check("five waited behind the first, which was given up: one of them "
          "arrives, once at a destination", len(set(phone + tablet)) == 1
          and len(phone) < 2 and len(tablet) < 2, (phone, tablet))



# ---- settings saved while a notification waits ------------------------------

def tries(log, t0, k, after):
    return len([e for e in log if (e["t"] - t0) * k > after])


async def test_destination_changed():
    print("A destination changed while a notification is tried again")
    k = 200.
    scaled(k)
    old, new = [], []
    server, c = mk(["paused", "progress_50", "complete"],
                   {"Phone": Svc(old, "ntfy", lambda *a: DOWN)})
    t0 = time.monotonic()
    asyncio.ensure_future(c._send("paused", "U1 A", "x", plain=True))
    await asyncio.sleep(90 / k)
    # Its address corrected (what _apply_options does at a save)
    c.rows = {r: ("none", [pn.Destination("ntfy", Svc(new, "ntfy"), False,
                                          "Phone")]) for r in c.rows}
    asyncio.ensure_future(c._send("progress_50", "U1 50%", "x", plain=True))
    asyncio.ensure_future(c._send("complete", "U1 done", "x", plain=True))
    await asyncio.sleep(120 / k)
    at = [when(new, t0, k, x) for x in ("A", "50%", "done")]
    check("address corrected: the one from before arrives at the new "
          "address at its next attempt, the later ones behind it",
          all(x is not None and x < 180 for x in at)
          and got(new) == ["A", "50%", "done"], (at, got(new)))
    check("...and the old address isn't tried again",
          tries(old, t0, k, 95) == 0, tries(old, t0, k, 95))
    e = entry_of(c, "U1 A") or {}
    check("...which its history says", "settings were changed"
          in str(e.get("sends")), e.get("sends"))

    for what in ("removed", "disabled or unticked"):
        scaled(k)
        old = []
        server, c = mk(["paused"], {"Phone": Svc(old, "ntfy",
                                                 lambda *a: DOWN)})
        t0 = time.monotonic()
        sending = asyncio.ensure_future(
            c._send("paused", "U1 " + what, "x", plain=True))
        await asyncio.sleep(90 / k)
        c.rows = {}
        if what == "removed":
            c.settings["destinations"] = []
        sent = await asyncio.wait_for(sending, 100 / k)
        await parts.pause(.1)
        e = entry_of(c, "U1 " + what) or {}
        check(f"destination {what}: given up at its next attempt",
              sent is False and tries(old, t0, k, 95) == 0
              and "no longer one of its destinations" in str(e.get("sends"))
              and not c._gates["ntfy:Phone"].waiting,
              (sent, tries(old, t0, k, 95), e.get("sends")))

    scaled(k)
    old, new = [], []
    server, c = mk(["paused"], {"Phone": Svc(old, "ntfy", lambda *a: DOWN)})
    t0 = time.monotonic()
    asyncio.ensure_future(c._send("paused", "U1 B", "x", plain=True))
    await asyncio.sleep(90 / k)
    c.settings["destinations"][0]["name"] = "Handy"
    c.rows = {"paused": ("none", [pn.Destination(
        "ntfy", Svc(new, "ntfy"), False, "Handy")])}
    await asyncio.sleep(70 / k)
    check("renamed and its address changed in one save: arrives there",
          got(new) == ["B"] and tries(old, t0, k, 95) == 0,
          (got(new), tries(old, t0, k, 95)))

    scaled(k)
    old = []
    server, c = mk(["paused"], {"Phone": Svc(old, "ntfy", lambda *a: DOWN)})
    t0 = time.monotonic()
    asyncio.ensure_future(c._send("paused", "U1 C", "x", plain=True))
    await asyncio.sleep(40 / k)
    # A save that leaves the destination as it was, under a new name
    c.settings["destinations"][0]["name"] = "Handy"
    c.rows = {"paused": ("none", [c.rows["paused"][1][0]._replace(
        name="Handy")])}
    await asyncio.sleep(100 / k)
    check("only renamed: tried on as before",
          tries(old, t0, k, 45) >= 2, tries(old, t0, k, 45))
    await c.close()

    scaled(k)
    old, new = [], []
    server, c = mk(["paused"], {"Phone": Svc(old, "ntfy", delay=40 / k)})
    sending = asyncio.ensure_future(
        c._send("paused", "U1 D", "x", plain=True))
    await asyncio.sleep(10 / k)
    c.rows = {"paused": ("none", [pn.Destination(
        "ntfy", Svc(new, "ntfy"), False, "Phone")])}
    await sending
    await asyncio.sleep(10 / k)
    check("a save in the middle of an attempt: that attempt counts, "
          "nothing twice", (got(old), got(new)) == (["D"], []),
          (got(old), got(new)))


async def test_saved_while_retried():
    print("A real save while a notification is tried again: its own "
          "priority, Do not disturb and Mute this print link")
    k = 200.
    scaled(k)
    pn.dest_is_local = lambda d: True
    for name, template, want in (
            ("Do not disturb", None, "high"),
            ("its template's priority, and Do not disturb", "default",
             "low")):
        tp.reset_world()
        server = tp.Server()
        d = tempfile.mkdtemp(prefix="saved_", dir=tp.WORK)
        c = pn.PushNotifications(tp.Config(server, dict(
            name="U1", config_dir=d, data_dir=d)))
        await c._ep_config(Request())
        c._on_printer = True
        dest = dict(
            st.new_destination("ntfy", "n"), name="Phone",
            server="https://ntfy.example.com")
        body = {
            "do_not_disturb": ["daily 00:00-24:00 lower"],
            "enabled": True, "printer_url": "http://u1.home",
            "destinations": [dest], "dest_channels": {"n": "one"},
            "rows": {"error": {"enabled": True, "priority": "max",
                               "image": "none", "to": ["n"]}}}
        await c._save(body)
        base, key = c._mute_url(), "a" * 32
        c.env.mute_url = base
        c._mute_swap = lambda: (base, base + "?k=" + key)
        c._set_buttons = lambda rid, sets, live: [
            ("mute", "Mute this print", base)]
        if template:
            compose = c._compose

            async def set_priority(*a, **kw):
                title, text, sets = await compose(*a, **kw)
                return title, text, dict(sets, priority=template)
            c._compose = set_priority
        tried, down = [], [True]

        async def notify(ap, **kw):
            tried.append(([ap[0].meta["fullpath"].strip("/")],
                          ap[0].meta["qsd"]["priority"],
                          key in str(vars(ap[0]))))
            return not down[0]
        c._notify = notify
        sending = asyncio.ensure_future(c._send("error", "U1 fault", "x"))
        await asyncio.sleep(20 / k)
        await c._save(dict(body, dest_channels={"n": "two"}))
        down[0] = False
        sent = await asyncio.wait_for(sending, 10)
        check(f"to the new topic, with {name} and its link",
              sent and tried[0] == (["one"], want, True)
              and tried[-1] == (["two"], want, True), tried)
        await c.close()


class Request:
    def get_action(self):
        return "GET"

    def get_args(self):
        return {}


# ---- a destination that is down for hours -----------------------------------

def picture():
    d = tempfile.mkdtemp(prefix="pushraker_")
    with open(os.path.join(d, "s.jpg"), "wb") as f:
        f.write(b"\xff\xd8" + b"x" * 2000 + b"\xff\xd9")
    return os.path.join(d, "s.jpg")


def temp_folders():
    return {n for n in os.listdir(tempfile.gettempdir())
            if n.startswith("pushraker_")}


async def test_long_line():
    print("Many notifications for a destination that is down")
    gate = pn.ChannelGate()
    faults = [gate.ticket(True) for _ in range(pn.LINE_MOST)]
    plain = gate.ticket(False)
    check("a line of faults: an ordinary notification doesn't take a "
          "fault's place", gate.crowded(pn.LINE_MOST)
          and plain in gate.dropped and set(faults) == gate._tickets)
    gate._tickets.discard(faults[-1])
    first, second = gate.ticket(False), gate.ticket(False)
    check("the oldest ordinary one leaves, never a fault",
          gate.crowded(pn.LINE_MOST) and first in gate.dropped
          and second in gate._tickets
          and set(faults[:-1]) < gate._tickets)

    k = 300.
    scaled(k)
    log, errors = [], []
    pn._ERRORS_SEEN.clear()
    phone = ["down"]
    server, c = mk(["complete", "error", pn.ERROR_ROW],
                   {"Phone": Svc(log, "ntfy",
                                 lambda *a: DOWN if phone[0] else ""),
                    "Other": Svc(errors, "gotify")}, image="snapshot")
    c.rows = {r: (i, [d for d in ds if (d.name == "Other")
                      == (r == pn.ERROR_ROW)]) for r, (i, ds) in
              c.rows.items()}
    before = temp_folders()
    t0 = time.monotonic()
    asyncio.ensure_future(c._send("error", "U1 fault", "x", plain=True))
    n = pn.DOWN_MOST + 10
    for i in range(n):
        asyncio.ensure_future(c._send(
            "complete", f"U1 n{i}", "x", plain=True, snapshot=picture(),
            snapshot_ready=True))
        await asyncio.sleep(.002)   # (each takes its place in turn)
    # (it is down once the first minute's attempts have failed)
    await asyncio.sleep(130 / k)
    gate = c._gates["ntfy:Phone"]
    check("no more than DOWN_MOST wait", len(gate._tickets) == pn.DOWN_MOST,
          len(gate._tickets))
    folders = temp_folders() - before
    check("...and only the first few keep their pictures",
          len(folders) <= 2 * pn.LINE_PICTURES, len(folders))
    hist = {e["title"]: str(e["sends"]) for e in c.history.entries()}
    gone = [i for i in range(n) if "waiting for this destination"
            in hist.get(f"U1 n{i}", "") and "Not sent" in hist[f"U1 n{i}"]]
    check("the oldest ordinary ones were given up, which History says",
          gone == list(range(11)), gone)
    check("...the fault wasn't", "U1 fault" not in hist, hist.get("U1 fault"))
    said = [e["body"] for e in errors if "queue overloaded" in e["body"]]
    check("nothing said of it while the destination is still down", not said
          and sum(e["ok"] for e in log) == 0, said)
    await asyncio.sleep(800 / k)
    said = [e["body"] for e in errors if "queue overloaded" in e["body"]]
    check("...still nothing while it can't be reached", not said, said)
    phone[0] = ""               # the destination comes back
    await asyncio.sleep(200 / k)
    await c._send("complete", "U1 back", "x", plain=True)
    await asyncio.sleep(200 / k)
    said = [e["body"] for e in errors if "queue overloaded" in e["body"]]
    check("...one Pushraker error for all of them once it can be reached",
          said == ["Notification queue overloaded (Phone): 11 notifications "
                   "dropped. See Notification history for details."], said)
    late = sorted(len([e for e in log if e["title"] == f"U1 n{i}"])
                  for i in range(11, n))
    # (but the first ones, whose turn came between 10 and 11 minutes)
    check("those whose turn comes after 11 minutes: one attempt each",
          late.count(1) >= n - 20 and late[0] == 1, late)
    last = f"U1 n{n - 1}"
    check("...without the picture, which History says", [
        bool(e["attach"]) for e in log if e["title"] == last] == [False]
        and "Without its picture" in str((entry_of(c, last) or {})
                                         .get("sends")), entry_of(c, last))
    await c.close()
    await parts.pause(.2)
    check("no pictures left behind", temp_folders() - before == set(),
          len(temp_folders() - before))



# ---- Pushraker errors -------------------------------------------------------

def waiting(**lines):
    """Lines of printers that can't reach one destination: a letter for
    each notification in the order they came ("f" a fault), and those that
    are left, by when they came."""
    w, gates = pn.Waiting(), {}
    w.kept = gates              # (it holds them weakly)
    w.down = True
    for name, kinds in lines.items():
        g = gates[name] = pn.ChannelGate()
        g.shared = w
        w.lines.add(g)
        g.all = []
    for i in range(max(map(len, lines.values()))):
        for name, kinds in lines.items():
            if i < len(kinds):
                gates[name].all.append(gates[name].ticket(
                    kinds[i] == "f", expiring=kinds[i] == "e"))
    w.trim()
    # (trim doesn't count; a send does, at OVERLOADED. Here: what left)
    w.cut = sum(len(g.dropped) for g in gates.values())
    return w, {name: [g.all.index(t) for t in g.all if t in g._tickets]
               for name, g in gates.items()}


async def test_kept():
    print("How many wait for a destination that is down")
    w, left = waiting(a="nnnn", b="nnnn")
    check("8 of two printers: all stay", left == {
        "a": [0, 1, 2, 3], "b": [0, 1, 2, 3]} and not w.cut, left)
    w, left = waiting(a="n" * 11)
    check("11 of one printer: the oldest goes", left["a"] == list(
        range(1, 11)) and w.cut == 1, left)
    w, left = waiting(a="n" * 12, b="n")
    check("one busy printer, one quiet: 10 in all, the quiet one's stays",
          left["b"] == [0] and left["a"] == list(range(3, 12)), left)
    w, left = waiting(**{f"p{i}": "n" * 6 for i in range(5)})
    check("5 printers with 6 each: the newest 3 of each", all(
        x == [3, 4, 5] for x in left.values()) and w.cut == 15, left)
    w, left = waiting(**{f"p{i}": "nnn" for i in range(20)})
    check("20 printers with 3 each: 45, the oldest gone, each one's newest "
          "there", sum(map(len, left.values())) == 45 and all(
              x[-1] == 2 for x in left.values()) and w.cut == 15, left)
    w, left = waiting(**{f"p{i}": "nn" for i in range(60)})
    check("60 printers: over 45 rather than none of one", all(
        x == [1] for x in left.values()), left)
    w, left = waiting(a="f" + "n" * 11)
    check("a fault stays while an ordinary one can go", left["a"] == [
        0, *range(3, 12)], left)
    w, left = waiting(a="ee" + "n" * 10)
    check("a status one that will expire goes before an ordinary one",
          left["a"] == list(range(2, 12)) and w.cut == 2, left)
    w, left = waiting(a="e" + "f" + "n" * 10)
    check("...before a fault too; the fault stays", 1 in left["a"]
          and 0 not in left["a"] and w.cut == 2, left)
    w, left = waiting(a="f" * 13)
    check("13 faults: all stay", len(left["a"]) == 13, left)
    w, left = waiting(a="ffff", b="nnn", c="nnn", d="nnn")
    check("no fault goes for other printers' ordinary ones",
          left["a"] == [0, 1, 2, 3], left)
    w, left = waiting(a="f" * 50 + "nn")
    check("over 45: the ordinary ones first, then the oldest faults, the "
          "newest stays", len(left["a"]) == 45 and left["a"][-1] == 51
          and left["a"][0] == 6, left)
    g = pn.ChannelGate()
    first = g.ticket(False)
    await g.acquire(first)
    for _ in range(50):
        g.ticket(False)
    check("more than fit at one that works: not the one being sent",
          g.crowded(50) and first not in g.dropped and len(g.dropped) == 1)
    w, left = waiting(a="n" * 20)
    g = next(iter(w.lines))
    w.down = False
    for _ in range(20):
        g.ticket(False)
    w.trim()
    check("a destination that works: no limit of these", g.count == 30,
          g.count)


def two(log, rule, names=("A",), rows=("complete", "driver_hot"), **more):
    """Printers that send to one destination, and to those in `more`."""
    pn._ERRORS_SEEN.clear()
    pn._WAITING.clear()
    comps = []
    for _name in names:
        _server, c = mk([*rows, pn.ERROR_ROW], dict(
            {"Phone": Svc(log, "ntfy", rule)}, **more))
        c.settings["destinations"][0]["id"] = "shared1"
        comps.append(c)
    return comps


def told(log):
    return [e["body"] for e in log if e["ok"] and "overloaded" in e["body"]]


async def burst(comps, names, n, rid="complete", start=0):
    for i in range(start, start + n):
        for c, name in zip(comps, names):
            asyncio.ensure_future(c._send(rid, f"{name}{i}", "x", plain=True))
            await asyncio.sleep(.001)


async def test_dropped_told():
    print("A destination is back: how many were dropped, two printers'")
    k = 300.
    scaled(k)
    log, up = [], []
    comps = two(log, lambda *a: "" if up else DOWN, "AB")
    await burst(comps, "AB", 1, "driver_hot", 90)
    await burst(comps, "AB", 8)
    await asyncio.sleep(120 / k)
    up.append(1)
    await asyncio.sleep(400 / k)
    there = [e for e in log if e["ok"]]
    mine = [e["title"] for e in there if e["title"][0] in "AB"]
    check("both printers' faults arrive, though the oldest",
          {"A90", "B90"} <= set(mine), mine)
    a = [t for t in mine if t[0] == "A" and t != "A90"]
    check("...each one's newest, in the order they happened",
          {"A7", "B7"} <= set(mine) and a == sorted(a), mine)
    check("...then one message says how many, the last of all",
          len(told(log)) == 1 and f": {18 - len(mine)} notification"
          in told(log)[0] and "overloaded" in there[-1]["body"],
          (told(log), len(mine)))
    for c in comps:
        await c.close()


async def test_dropped_long():
    print("The only destination, down until all was given up")
    k = 600.
    scaled(k)
    log, up = [], []
    [c] = two(log, lambda *a: "" if up else DOWN)
    await burst([c], "A", 20)
    await asyncio.sleep(2400 / k)
    w = pn._WAITING["shared1"]
    check("nothing waits any more; nobody could be told",
          w.empty and w.lost and not told(log), (w.empty, w.lost))
    lost, w.told = w.lost, -1e9
    up.append(1)
    await burst([c], "A", 1, start=50)
    await asyncio.sleep(60 / k)
    check("...it is told once something gets through", len(told(log)) == 1
          and f": {lost} notification" in told(log)[0] and not w.lost,
          (told(log), lost))
    await c.close()


async def test_down_rearm():
    print("A destination back after its queue drained: a new burst is not "
          "trimmed")
    k = 600.
    scaled(k)
    log, up = [], []
    [c] = two(log, lambda *a: "" if up else DOWN)
    await burst([c], "A", 20)
    await asyncio.sleep(2400 / k)       # every one given up
    w = pn._WAITING["shared1"]
    check("the queue drained while down, and down is cleared with it",
          w.empty and not w.down, (w.empty, w.down))
    up.append(1)                        # the destination comes back
    await burst([c], "A", 50, start=100)
    await asyncio.sleep(700 / k)
    got = len([e for e in log if e["ok"] and e["title"][0] == "A"])
    check("all 50 of the fresh burst arrive (not cut to DOWN_MOST)",
          got == 50, got)
    await c.close()


async def test_hiccup():
    print("One failed attempt, and a refusal, drop nothing")
    k = 300.
    for what, rule in (("one attempt that fails", [DOWN]),
                       ("one it refuses", [
                           "Failed to send ntfy notification: error=400."])):
        scaled(k)
        log, answers = [], list(rule)
        [c] = two(log, lambda *a: answers.pop() if answers else "")
        await burst([c], "A", 24)
        await asyncio.sleep(300 / k)
        got_all = [e["title"] for e in log if e["ok"] and e["title"][0] == "A"]
        w = pn._WAITING["shared1"]
        check(f"{what}, 24 waiting: the others all arrive",
              len(got_all) >= 23 and not w.lost and not told(log),
              (len(got_all), w.lost))
        await burst([c], "A", 14, start=30)
        await asyncio.sleep(120 / k)
        check("...and 14 more at once", len([
            e for e in log if e["ok"] and e["title"][0] == "A"])
            == len(got_all) + 14)
        await c.close()


async def test_dropped_often():
    print("A connection that comes and goes")
    k = 600.
    scaled(k)
    real, pn.DROPPED_EVERY = pn.DROPPED_EVERY, 600 / k
    try:
        log, up = [], []
        [c] = two(log, lambda *a: "" if up else DOWN)
        for n in range(5):
            up.clear()
            await burst([c], "A", 14, start=100 * n)
            await asyncio.sleep(150 / k)
            up.append(1)
            await asyncio.sleep(120 / k)
        await asyncio.sleep(900 / k)
        lost = 70 - len([e for e in log if e["ok"] and e["title"][0] == "A"])
        said = [int(x.split("): ")[1].split()[0]) for x in told(log)]
        check("all that were dropped are told, in a few messages",
              lost and sum(said) == lost and len(said) < 5, (lost, said))
        c._pushraker_error("Something else", "wrong password")
        await asyncio.sleep(60 / k)
        check("...and another error still comes through", any(
            "Something else" in e["body"] for e in log if e["ok"]))
        await c.close()
    finally:
        pn.DROPPED_EVERY = real


async def test_renamed():
    print("A destination's name given to another one")
    log = []
    [c] = two(log, lambda *a: "")
    d = c.rows["complete"][1][0]
    c._reserve("ntfy:Phone", "complete", d)
    c.settings["destinations"][0]["id"] = "other2"
    t = c._reserve("ntfy:Phone", "complete", d)
    check("not counted together", pn._WAITING["shared1"]
          is not pn._WAITING["other2"] and t.gate.shared
          is pn._WAITING["other2"] and not list(
              pn._WAITING["shared1"].lines))
    await c.close()


async def test_own_errors_first():
    print("Many destinations down: their Pushraker errors don't push a "
          "Print complete out")
    log = []
    [c] = two(log, lambda *a: "")
    d = c.rows["complete"][1][0]
    done = c._reserve("ntfy:Phone", "complete", d)
    done.gate.shared.down = True
    status = c._reserve("ntfy:Phone", "progress_50", d)
    fault = c._reserve("ntfy:Phone", "error", d)
    own = [c._reserve("ntfy:Phone", "pushraker_error", d)
           for _ in range(pn.DOWN_MOST + 5)]
    there = done.gate._tickets
    check("Print complete and the fault stay", done.ticket in there
          and fault.ticket in there, there)
    check("the status notification and the oldest errors went",
          status.ticket not in there and own[0].ticket not in there
          and own[-1].ticket in there and len(there) == pn.DOWN_MOST, there)
    await c.close()


async def test_burst():
    print("Many notifications at once for a destination that takes them")
    scaled(100.)
    log, gap = [], pn.SEND_GAP
    pn.SEND_GAP = {"ntfy": .05}
    before = temp_folders()
    try:
        server, c = mk(["complete"], {"Phone": Svc(log, "ntfy")},
                       image="snapshot")
        for n, want in ((10, 10), (pn.LINE_MOST, pn.BURST_PICTURES + 1)):
            del log[:]
            await asyncio.gather(*(c._send(
                "complete", f"U1 b{i}", "x", plain=True, snapshot=picture(),
                snapshot_ready=True) for i in range(n)))
            await parts.pause(.2)
            pictured = [bool(e["attach"]) for e in log if e["ok"]]
            # (the first can be on its way before the last take a place)
            check(f"{n} at once: all arrive, {'each' if n == 10 else 'the first %d or so' % pn.BURST_PICTURES} "
                  "with its picture", len(pictured) == n
                  and (all(pictured) if n == 10 else pn.BURST_PICTURES
                       <= sum(pictured) <= want), pictured)
    finally:
        pn.SEND_GAP = gap
    check("no pictures left behind", temp_folders() == before)


async def test_pushraker_error_sent():
    print("A Pushraker error after one destination failed")
    scaled(100.)
    server, c = mk([pn.ERROR_ROW], {})

    def dest(name, topic):
        url = f"ntfy://ntfy.example.org/{topic * 22}?priority=high"
        ap = pn.sending.Services()
        ap.add(url)
        return pn.Destination("ntfy", ap, False, name, url)
    phone, tablet = dest("Phone", "a"), dest("Tablet", "b")
    c.rows = {pn.ERROR_ROW: ("none", [phone, tablet])}
    c.priority_urls = {
        pn.ERROR_ROW: phone.url + "\n" + tablet.url,
        pn.ERROR_ROW + "@default": (phone.url + "\n" + tablet.url).replace(
            "high", "default")}
    s = st.defaults("U1")
    s["destinations"] = [dict(
        st.new_destination("ntfy", n.lower()), name=n)
        for n in ("Phone", "Tablet")]
    s["do_not_disturb"] = ["daily 00:00-24:00 lower"]
    s["rows"][pn.ERROR_ROW]["priority"] = "high"
    c.settings = s
    out, held = c._quieted(pn.ERROR_ROW, [tablet], [tablet], None, "", None,
                           None, {})
    check("Do not disturb lowers its priority at the destination that is "
          "left", [(d.name, d.url.rsplit("=", 1)[-1]) for d in out]
          == [("Tablet", "default")] and not held, [d.url for d in out])
    moved = c._at_priority(pn.ERROR_ROW, [tablet], "default")
    check("...a template's priority too, at that destination's own address",
          [d.url for d in moved] == [tablet.url.replace("high", "default")],
          [d.url for d in moved])

    log = []
    pn._ERRORS_SEEN.clear()
    server, c = mk([pn.ERROR_ROW], {"Phone": Svc(log, "ntfy")})

    async def repeat():
        # (as _remind_run: a repeat that was dealt with meanwhile)
        pn.REMINDER.set(({"n": 3}, 3))
        c._pushraker_error("Couldn't send 'x' to Mail", "failed")
    await asyncio.ensure_future(repeat())
    await parts.pause(.3)
    check("one raised while a repeat was sent isn't dropped with that "
          "repeat", len(got(log)) == 1, log)



async def test_object_complete():
    print("Print by object: one object complete, then the print")
    for limit in (0, 10):
        log, cards = [], []
        server, c = mk(["complete"], {"Chat": Svc(log, "discord")})
        c.settings["templates"] = {"complete": {"limit": limit}}
        card = c._status_card

        async def keep(*a, **k):
            cards.append(await card(*a, **k))
            return cards[-1]
        c._status_card = keep
        tp.STATE["print_stats"] = tp.ps("printing", filename="three.gcode")
        c._status["print_stats"].update(tp.STATE["print_stats"])
        c._status["exclude_object"].update(
            objects=[{"name": n} for n in "ABC"], current_object="B")
        c.complete_objects = "each"
        c._job_filename, c._job_active = "three.gcode", True
        c._object_done("A", "three.gcode")
        await parts.pause(.3)
        check(f"limit {limit}: the object's status card says that the print "
              "goes on", [x["state"] for x in cards] == ["printing"], cards)
        await c._report_end("complete", dict(
            c._status["print_stats"], state="complete"))
        await parts.pause(.3)
        check("...the print's own arrives too, its card complete",
              len([e for e in log if e["ok"]]) == 2
              and cards[-1]["state"] == "complete",
              ([e["title"] for e in log], cards))
        c._object_done("B", "three.gcode")
        await parts.pause(.3)
        check("...and the limit holds between objects",
              len(log) == (2 if limit else 3), [e["title"] for e in log])


async def test_limit_after_restart():
    print("At most one every, over a restart of Pushraker")
    log = []
    server, c = mk(["paused"], {"Phone": Svc(log, "ntfy")})
    c.settings["templates"] = {"paused": {"limit": 60}}
    path = c._low_path = os.path.join(tp.WORK, "limits.json")
    await c._send("paused", "First", "x", plain=True)

    async def restarted():
        _, new = tp.make({}, {})
        new.settings, new.rows, new._low_path = c.settings, c.rows, path
        await new._send("paused", "Next", "x", plain=True)
    await restarted()
    check("one within the limit isn't sent after it", got(log) == ["First"],
          got(log))
    # (kept rounded up, the time was ahead of the clock for up to 50 ms and
    # one read back that soon was dropped as a clock set back)
    off = time.time() - time.monotonic()
    wall = int(time.time()) - 5 + .07
    c._last_sent["paused"] = wall - off
    c._low_save()
    with open(path) as f:
        saved = json.load(f)["limits"]["paused"]
    check("...its time is never kept ahead of when it was sent",
          wall - .11 < saved <= wall + .005, (saved, wall))
    with open(path) as f:
        kept = json.load(f)
    kept["limits"] = {k: v - 3601 for k, v in kept["limits"].items()}
    with open(path, "w") as f:
        json.dump(kept, f)
    await restarted()
    check("...one after the limit is", got(log) == ["First", "Next"],
          got(log))


async def test_dryer_back_limited():
    print("A dryer that keeps dropping, with At most one every")
    was = pn.dryers.LOST_WAIT, pn.dryers.reading
    pn.dryers.LOST_WAIT, pn.dryers.reading = .03, lambda ad, status: {}

    class Adapter:
        name, on = "Dryer", True

        def connected(self, status):
            return self.on

        def chambers(self, status):
            return {}

        def error(self, status):
            return ""
    try:
        log = []
        server, c = mk(["dryer_lost"], {"Phone": Svc(log, "ntfy")})
        c.settings["templates"] = {"dryer_lost": {"limit": 60}}
        a = Adapter()
        w = pn.dryers.DryerWatch(a)
        c._dryers = [w]
        c._track_dryer(w)
        for _ in range(3):
            a.on = False
            c._track_dryer(w)
            await parts.pause(.2)
            a.on = True
            c._track_dryer(w)
            await parts.pause(.2)
        check("one not responding, one responding again", len(log) == 2,
              [e["title"] for e in log])
    finally:
        pn.dryers.LOST_WAIT, pn.dryers.reading = was


async def test_bed_first_look():
    print("Bed cooled, the first look unanswered")
    was, pn.BED_COOL_POLL = pn.BED_COOL_POLL, .02
    try:
        for bed in (True, False):
            log, n = [], [0]
            server, c = mk(["bed_cooled"], {"Phone": Svc(log, "ntfy")})
            c.printer.objects = {"heater_bed": {}} if bed else {"fan": {}}

            async def query(objects):
                n[0] += 1
                if n[0] == 1 or not bed:
                    return {}
                return {"heater_bed": {
                    "temperature": 60. if n[0] < 5 else 30.}}
            c._query = query
            await asyncio.wait_for(c._watch_bed("complete", "a.gcode"), 5)
            check("told once it has cooled" if bed else
                  "a printer without a heated bed: looked once",
                  (len(log), n[0]) == ((1, 5) if bed else (0, 1)),
                  (len(log), n))
    finally:
        pn.BED_COOL_POLL = was


async def test_same_boot():
    print("Printer on, after Pushraker was restarted beside the printer")
    log = []
    server, c = mk(["printer_on"], {"Phone": Svc(log, "ntfy")})
    c._low_path = os.path.join(tp.WORK, "boots.json")
    c._uptime = lambda: 100.
    for boot in ("1700000000", "1700000001", "1700000400"):
        c._boot_id = lambda boot=boot: boot
        told = c._pl_told()
        await c._check_printer_on()
        want = {"1700000000": (1, False), "1700000001": (1, True),
                "1700000400": (2, False)}[boot]
        check(f"boot {boot}", (len(log), told) == want, (len(log), told))
    check("a printer's own boot ID is compared as it is",
          not pn.same_boot("a1b2", "a1b3") and pn.same_boot("a1", "a1")
          and not pn.same_boot("1700000000", ""))


async def main():
    # (a folder of its own: another program's in /tmp aren't counted)
    tempfile.tempdir = os.path.join(tp.WORK, "tmp")
    os.makedirs(tempfile.tempdir, exist_ok=True)
    for t in [v for name, v in globals().items() if name.startswith("test_")
              and callable(v)]:
        if not parts.wanted(t.__name__):
            continue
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
    parts.written()
    os._exit(1 if _failures else 0)
