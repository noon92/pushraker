#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Obico plugin (plugins/obico, pushraker.obico), against a stand-in
server (obico_server.py) and test_pushraker.py's stand-in Moonraker.

  python3 tests/test_obico.py
"""

import asyncio
import json
import os
import stat
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
import obico_server as fake  # noqa: E402

pn = tp.pn
ob = pn.obicomod
st = pn.cfgmod
REG = pn.extensions.REGISTRY
JobEvent = tp.JobEvent
Request = tp.WebRequest
_passes = _failures = 0
ROWS = ("paused", "resumed", "print_failure", "obico_unwatched")
# (seconds; the real ones are minutes)
ob.PRINTING = ob.IDLE = .15
ob.UNWATCHED_FOR = 1.
ob.PAUSE_WAIT = 2.


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def told_file():
    return os.path.join(tp.WORK, "data", "pushraker", "obico.json")


def world(rows=ROWS, fresh=True, name="U1"):
    """A printer that nothing was told of, and its messages."""
    if fresh:
        tp.reset_world()
        if os.path.exists(told_file()):
            os.remove(told_file())
    log = []
    server, c = tp.make({"name": name}, {
        r: [("ntfy", tp.FakeService(log, "ntfy"), False)] for r in rows})
    server.component = c
    return server, c, log


def connect(s, **choices):
    """Set up, its first printer associated (or as given)."""
    ob.LINK = ob.Link()
    choices = choices or {"printer": s.printers[0].id if s.printers else 1}
    REG.set_option("obico", "server", s.url)
    REG.set_option("obico", "token", s.token)
    REG.set_option("obico", "printers", choices)


async def link(c):
    ob.LINK.attach(c._obico)
    await tp.came(lambda: ob.LINK.at is not None
                  or ob.LINK.trouble is not None, 5)


async def over(*cs):
    for c in cs:
        await c.close()


async def event(server, what, state, **kw):
    tp.STATE["print_stats"] = tp.ps(state, **kw)
    server.component._status["print_stats"].update(tp.STATE["print_stats"])
    await server.handlers["job_state:state_changed"](
        what, {}, tp.STATE["print_stats"])


def titles(log):
    return [e["title"].split(" ", 1)[1] for e in log]


def errors_of(fn):
    try:
        return fn()
    except Exception as e:
        return e


# ---- the plugin alone ----------------------------------------------------

def test_reading():
    print("What the server answers")
    mod = ob.plugin()
    s = fake.Server()
    a, b = s.add(1, "U1"), s.add(2, "Martha")
    a.start(7)
    a.score = .4
    rows = mod.look(s.url, s.token, 5)
    r = rows[0]
    check("both printers, in one request", [x["name"] for x in rows]
          == ["U1", "Martha"] and len(s.asked) == 1, rows)
    check("only read, and only the list", s.asked[0][:2]
          == ("GET", "/api/v1/printers/"), s.asked)
    check("the printers' own keys are dropped", fake.AGENT_KEY
          not in repr(rows))
    check("watched, with a score", r["watching"] and r["score"] == .4
          and r["why"] == "" and not r["alert"], r)
    check("nothing prints: no score, not 0", rows[1]["score"] is None
          and rows[1]["why"] == "idle", rows[1])
    a.alert()
    r = mod.look(s.url, s.token, 5)[0]
    check("an alert", r["alert"] and abs(r["alerted"] - time.time()) < 5
          and r["paused"] is None, r)
    a.print["alert_acknowledged_at"] = fake.iso()
    check("...answered in Obico", not mod.look(s.url, s.token, 5)[0]["alert"])
    why = {}
    a.watching = False
    why["off"] = mod.look(s.url, s.token, 5)[0]
    a.watching, a.hours = True, -1
    why["hours"] = mod.look(s.url, s.token, 5)[0]
    a.hours, a.print["alert_muted_at"] = 1, fake.iso()
    why["muted"] = mod.look(s.url, s.token, 5)[0]
    a.print["alert_muted_at"], a.agent = None, False
    why["agent"] = mod.look(s.url, s.token, 5)[0]
    check("why it isn't watching, by Obico's own rules",
          all(r["why"] == k and not r["watching"] and r["score"] is None
              and mod.why_text(k) for k, r in why.items()), why)
    data = mod.picture(s.url, r["picture"], 5)
    check("the picture, without the token", data == fake.JPEG
          and s.asked[-1][2] is None, s.asked[-1])
    s.close()


def test_hostile():
    print("Answers that aren't what they should be")
    mod = ob.plugin()
    s, other = fake.Server(), fake.Server()
    s.add(1, "U1").start(7)

    def kind():
        e = errors_of(lambda: mod.look(s.url, s.token, 1.5))
        return e.kind if isinstance(e, mod.Trouble) else e

    def body(data, code=200, **head):
        s.answer = lambda h: h.send(code, data, **head)
        return kind()
    for name, data in (("a web page", b"<html>"), ("a table", b"{}"),
                       ("nothing", b""), ("no text", b"\xff\xfe\x00"),
                       ("nested without end", b"[" * 200000),
                       ("far too much", b"[" + b" " * (5 << 20) + b"]")):
        check(name, body(data) == "answer", body(data))
    odd = [1, None, {}, {"id": True}, {"id": "1"}, {"id": -1}, {"id": 1.5},
           {"id": 9, "name": "a\u202eb\n" + "x" * 500, "normalized_p": 1e999,
            "pic": {"img_url": "http://10.0.0.1/admin"},
            "current_print": {"id": 1, "alerted_at": "99999-01-01T00:00:00Z",
                              "paused_at": 5, "alert_acknowledged_at": "x"},
            "not_watching_reason": ["x"]},
           {"id": 8, "name": None, "pic": "x", "current_print": [],
            "normalized_p": "0.9", "status": None},
           {"id": 7, "normalized_p": 7, "current_print": {"id": 2},
            "pic": {"img_url": "/media/../../etc/passwd"}},
           {"id": 9, "name": "twice"}]
    rows = body(json.dumps(odd).encode())
    ids = [r["id"] for r in rows]
    nine = rows[0]
    check("what isn't a printer is left out, the rest read",
          ids == [9, 8, 7], rows)
    check("...no times, scores or pictures made up",
          nine["alerted"] is None and nine["paused"] is None
          and nine["score"] is None and nine["picture"] == ""
          and rows[2]["score"] == 1 and rows[2]["picture"] == ""
          and rows[1]["name"] == "#8", rows)
    check("...a name of one line, not turned about", "\n" not in nine["name"]
          and "\u202e" not in nine["name"] and len(nine["name"]) <= 60)
    check("a wrong token", body(b"", 403) == "token"
          and body(b"", 401) == "token")
    check("an error of the server's", body(b"", 502) == "away")
    check("another page", body(b"", 404) == "answer")

    def hold(after):
        s.answer = lambda h: h.send(429, b"", Retry_After=after)
        e = errors_of(lambda: mod.look(s.url, s.token, 1.5))
        return e.kind, e.hold
    check("too many requests: for as long as it says", hold("120")
          == ("busy", 120))
    check("...within reason", hold("999999999") == ("busy", 60)
          and hold("99999") == ("busy", 3600) and hold("-5") == ("busy", 60)
          and hold("soon") == ("busy", 60))
    # Redirects
    s.answer = lambda h: h.send(302, Location=other.url + "/api/v1/printers/")
    check("sent on to another server: refused", kind() == "redirect")
    check("...which never sees the token", other.asked == [], other.asked)
    s.answer = lambda h: h.send(302, Location="//[bad")
    check("...nor to an address that is none", kind() == "redirect")
    s.answer = lambda h: h.send(301, Location="/api/v1/printers/")
    check("round and round: given up", kind() == "redirect")
    s.answer = lambda h: h.send(301, Location="/new/") \
        if h.path != "/new/" else h.send(200, b"[]")
    check("on the same server: followed", kind() == [])
    check("http to https on the same host is the same server",
          mod._follows("http://o.lan/x", "https://o.lan/x")
          and not mod._follows("https://o.lan/x", "http://o.lan/x")
          and not mod._follows("http://o.lan/x", "https://p.lan/x")
          and not mod._follows("http://o.lan:3334/x", "http://o.lan:80/x"))
    check("...on its own port or https's, not another program's",
          mod._follows("http://o.lan:3334/x", "https://o.lan:3334/x")
          and mod._follows("http://o.lan:3334/x", "https://o.lan/x")
          and not mod._follows("http://o.lan:3334/x", "https://o.lan:9999/x"))

    def drip(h):
        h.send_response(200)
        h.end_headers()
        for _ in range(60):
            h.wfile.write(b" ")
            h.wfile.flush()
            time.sleep(.1)
    s.answer = drip
    at = time.monotonic()
    check("one that never ends: no longer than the time given",
          kind() == "away" and time.monotonic() - at < 3,
          time.monotonic() - at)
    s.close()
    other.close()
    check("none at all", kind() == "away")


def test_settings():
    print("Its settings")
    mod = ob.plugin()
    o = mod.origin
    check("an address as it was pasted", o("192.168.1.20:3334")
          == o("http://192.168.1.20:3334/printers/?a=1#x")
          == "http://192.168.1.20:3334"
          and o(" https://obico.example.com/ ") == "https://obico.example.com"
          and o("http://[fd00::2]:3334") == "http://[fd00::2]:3334")
    bad = [errors_of(lambda x=x: o(x)) for x in (
        "", "ftp://x", "http://", "http://u:p@host", "http://a b",
        "http://x:99999", "file:///etc/passwd")]
    check("what isn't one is refused", all(isinstance(e, mod.Trouble)
                                           for e in bad), bad)
    REG.set_option("obico", "server", "10.0.0.5:3334")
    REG.set_option("obico", "token", " s3cret-token ")
    REG.set_option("obico", "printers", {"printer": 4, "x": True, "y": []})
    path = os.path.join(REG.install_dir, pn.extensions.SECRETS_FILE)
    check("the token in a file of its own, its owner's alone",
          REG.secret("obico", "token") == "s3cret-token"
          and stat.S_IMODE(os.stat(path).st_mode) == 0o600)
    with open(os.path.join(REG.install_dir, "_updates.json")) as f:
        rest = f.read()
    check("...not among the other settings", "s3cret" not in rest, rest)
    row = next(x for x in REG.overview([]) if x["id"] == "obico")
    check("...nor on the page, which only learns that there is one",
          "s3cret" not in json.dumps(row)
          and [x.get("has") for x in row["options"]] == [None, None, True, None],
          row["options"])
    check("...and taken out of logs and diagnostics", {
        "s3cret-token", "10.0.0.5"} <= set(
            pn.cfgmod and __import__("pushraker.scrub", fromlist=["x"])
            .settings_literals(st.defaults())))
    check("which printer is which", REG.options("obico")["printers"]
          == {"printer": 4}, REG.options("obico"))
    REG.set_option("obico", "printers", {"b": "none"})
    REG.set_option("obico", "server", "http://10.0.0.5:3334/")
    check("the same address saved again changes nothing",
          REG.secret("obico", "token") == "s3cret-token"
          and REG.options("obico")["printers"] == {"printer": 4, "b": "none"})
    REG.set_option("obico", "server", "http://10.0.0.6:3334")
    check("another server doesn't get this one's token, or its printers",
          REG.secret("obico", "token") == ""
          and not REG.options("obico")["printers"]
          and not os.path.exists(path), REG.options("obico"))
    REG.set_option("obico", "token", "again")
    e = errors_of(lambda: REG.set_option("obico", "token", "two words"))
    check("a token that can't be one is refused", isinstance(e, mod.Trouble)
          and REG.secret("obico", "token") == "again")
    REG._forget_versions("obico")
    check("uninstalled: all of it gone", REG.secret("obico", "token") == ""
          and REG.options("obico")["server"] == ""
          and not os.path.exists(path))


# ---- which printer is which ----------------------------------------------

class Stub:
    snapshot_urls = {}
    rows = {}
    env = None

    def __init__(self, key, name):
        self.printer_key, self.name = key, name
        self._obico = ob.Watch(self, "/nonexistent/x.json")

    def _ps_state(self):
        return "standby"

    def _print_id(self):
        return ""


def test_which():
    print("Which of Obico's printers is which: as chosen, never guessed")

    def got(theirs, ours, **choices):
        ob.LINK = ob.Link()
        ob.LINK.rows = [{"id": i, "name": n} for i, n in theirs]
        ob.LINK.choices = choices
        ob.LINK.watches = [Stub(k, n)._obico for k, n in ours]
        return [(ob.LINK.row_of(w) or {}).get("id")
                for w in ob.LINK.watches]
    check("the same name, one and one: still not guessed",
          got([(5, "x")], [("a", "x")]) == [None])
    check("as chosen", got([(5, "x"), (6, "y")], [("a", "x"), ("b", "y")],
                           a=6, b=5) == [6, 5])
    check("a choice for one that isn't started is not the other's",
          got([(5, "x")], [("b", "x")], a=5) == [None])
    check("not in Obico", got([(5, "x")], [("a", "x")], a="none") == [None])
    check("chosen, and gone from the server", got([(5, "x")], [("a", "x")],
                                                  a=9) == [None])


# ---- Possible print failure ----------------------------------------------

async def test_alerts():
    print("Possible print failure")
    s = fake.Server()
    p = s.add(1, "U1")
    p.start(7)
    p.alert()                       # before Pushraker ever looked
    connect(s)
    server, c, log = world()
    await tp.start_job(server)
    await link(c)
    await parts.pause(.5)
    check("an alert from before the first look isn't told", log == [], log)
    p.print["alert_acknowledged_at"] = fake.iso()
    p.alert()
    await tp.came(lambda: log)
    await parts.pause(.6)
    check("a new one is, once", titles(log)
          == ["U1 possible print failure"], log)
    check("...with who saw it, and the score", "Found by Obico. The print is "
          "still running." in log[0]["body"] and "Failure score: "
          in log[0]["body"] and "Benchy" in log[0]["body"], log[0]["body"])
    got = [x for x in s.asked if x[1].startswith("/media/")]
    check("...and Obico's picture", len(got) == 1 and got[0][2] is None, got)
    p.print["alert_acknowledged_at"] = fake.iso()
    p.alert()
    await tp.came(lambda: len(log) > 1)
    await parts.pause(.5)
    check("a second alert in the print: a second notification",
          len(log) == 2, titles(log))
    # Restarted in the middle: nothing twice, nothing missed
    await over(c)
    server, c, log = world(fresh=False)
    connect(s)
    await tp.start_job(server)
    await link(c)
    await parts.pause(.5)
    check("Pushraker restarted: not told again", log == [], log)
    await over(c)
    p.print["alert_acknowledged_at"] = fake.iso()
    p.alert()
    server, c, log = world(fresh=False)
    connect(s)
    await tp.start_job(server)
    await link(c)
    await tp.came(lambda: log, 5)
    check("one that came while it was off is told", len(log) == 1,
          titles(log))
    # Answered in Obico before it was seen here
    await over(c)
    p.alert()
    p.print["alert_acknowledged_at"] = fake.iso()
    server, c, log = world(fresh=False)
    connect(s)
    await tp.start_job(server)
    await link(c)
    await parts.pause(.5)
    check("one that was answered meanwhile isn't", log == [], log)
    # The next print's
    p.start(8)
    p.alert()
    await tp.came(lambda: log, 5)
    check("the next print's own alert", len(log) == 1, titles(log))
    check("only ever read", {a[0] for a in s.asked} == {"GET"}
          and {a[1].split("?")[0].split("/")[1] for a in s.asked}
          == {"api", "media"}, {a[:2] for a in s.asked})
    await over(c)
    s.close()


async def test_pause():
    print("Obico pauses the print")
    s = fake.Server()
    p = s.add(1, "U1")
    p.pause = True
    p.start(7)
    connect(s)
    server, c, log = world()
    await tp.start_job(server)
    await link(c)
    sent, send = [], c._send

    async def noted(rid, *a, **k):
        path = k.get("snapshot")
        if path:
            with open(path, "rb") as f:
                sent.append((rid, f.read(), k["snapshot_ready"]))
        return await send(rid, *a, **k)
    c._send = noted
    p.alert()
    pn.PAUSE_SNAPSHOT_DELAY, short = 3., pn.PAUSE_SNAPSHOT_DELAY
    await event(server, JobEvent.PAUSED, "paused")
    await tp.came(lambda: log)
    pn.PAUSE_SNAPSHOT_DELAY = short
    check("Print paused has Obico's picture", sent
          == [("paused", fake.JPEG, True)] and log[0]["attach"], sent)
    await parts.pause(2.5)
    check("one notification: Print paused, and why", titles(log)
          == ["U1 print paused"] and "Obico found a possible print failure"
          in log[0]["body"], log)
    await event(server, JobEvent.RESUMED, "printing")
    await parts.pause(.3)
    log.clear()
    await event(server, JobEvent.PAUSED, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 1)
    check("a later pause isn't Obico's", titles(log) == ["U1 print paused"]
          and "Obico" not in log[0]["body"], log)
    await over(c)
    # The look sees it before the printer pauses
    p.start(8)
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    p.alert()
    await parts.pause(.8)
    check("seen before the printer has paused: nothing yet", log == [], log)
    await event(server, JobEvent.PAUSED, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 2.5)
    check("...then the one, with why", titles(log) == ["U1 print paused"]
          and "Obico" in log[0]["body"], log)
    await over(c)
    # Print paused isn't sent anywhere
    p.start(9)
    server, c, log = world(rows=("print_failure",))
    connect(s)
    await tp.start_job(server)
    await link(c)
    p.alert()
    await event(server, JobEvent.PAUSED, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 2.5)
    check("Print paused is off: Possible print failure in its place",
          titles(log) == ["U1 possible print failure"] and
          "which paused the print" in log[0]["body"], log)
    await over(c)
    # ...also when the look sees it before the printer has paused
    p.start(12)
    server, c, log = world(rows=("print_failure",))
    connect(s)
    await tp.start_job(server)
    await link(c)
    p.alert()
    await parts.pause(.8)
    early = list(log)
    await event(server, JobEvent.PAUSED, "paused")
    await tp.came(lambda: log)
    await parts.pause(.5)
    check("...which waits for the pause, and doesn't say it is still "
          "running", not early and len(log) == 1
          and "which paused the print" in log[0]["body"], (early, log))
    await over(c)
    # Its picture is slow: the camera's
    p.start(13)
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    dropped = []

    async def late(*_a):
        await parts.pause(1.5)
        return "/tmp/late.jpg"
    c._obico._picture = late
    c._drop_picture = dropped.append
    p.alert()
    await event(server, JobEvent.PAUSED, "paused")
    await tp.came(lambda: log)
    await parts.pause(2)
    check("a picture that is late: the camera's, and it isn't left behind",
          len(log) == 1 and log[0]["attach"]
          and "/tmp/late.jpg" in dropped, (log, dropped))
    await over(c)
    # Muted print: paused is kept back, the failure isn't
    p.start(10)
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    c._mute_set(True)
    p.alert()
    await event(server, JobEvent.PAUSED, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 2.5)
    check("a muted print: Possible print failure, a fault, is sent",
          titles(log) == ["U1 possible print failure"], log)
    await over(c)
    # Obico says it paused the print; the printer never does
    p.start(11)
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    p.alert()
    await tp.came(lambda: log, 6)
    check("a pause that never comes: the failure is told all the same",
          titles(log) == ["U1 possible print failure"]
          and "still running" in log[0]["body"], log)
    await over(c)
    s.close()


async def test_slow():
    print("Print paused is never late")
    s = fake.Server()
    p = s.add(1, "U1")
    p.pause = True
    p.start(7)
    connect(s)
    server, c, log = world()
    await tp.start_job(server)
    await link(c)
    ob.PRINTING, was = 30., ob.PRINTING
    await parts.pause(.4)
    slow = [True]

    def answer(h):
        if slow[0]:
            time.sleep(4)
        h.send(200, json.dumps([p.json("x")]).encode())
    s.answer = answer
    p.alert()
    at = time.monotonic()
    await event(server, JobEvent.PAUSED, "paused")
    await tp.came(lambda: log)
    took = time.monotonic() - at
    check("a server that is slow to answer: sent without the reason, in time",
          took < ob.PAUSE_TIMEOUT + 1.5 and titles(log)
          == ["U1 print paused"] and "Obico" not in log[0]["body"],
          (took, log))
    slow[0], ob.PRINTING = False, was
    ob.LINK.poke()
    await parts.pause(3)
    check("...and that it was a failure once Obico says so", titles(log)
          == ["U1 print paused", "U1 possible print failure"]
          and "which paused the print" in log[1]["body"], log)
    await over(c)
    # Away at the pause, but the look before it had the pause already
    p.start(8)
    s.answer = None
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    p.alert()
    await tp.came(lambda: c._obico._waits, 5)
    s.answer = lambda h: h.send(503)
    await event(server, JobEvent.PAUSED, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 2.5)
    check("known from the look before: one, with why", titles(log)
          == ["U1 print paused"] and "Obico" in log[0]["body"], log)
    await over(c)
    # Headers that never end
    s.answer = None
    connect(s)
    await ob.LINK.refresh()

    def drip(h):
        for _ in range(60):
            h.wfile.write(b"H")
            h.wfile.flush()
            time.sleep(.1)
    s.answer = drip
    at = time.monotonic()
    got = [await ob.LINK.look(.3) for _ in range(2)]
    check("headers a letter at a time: let go in time, and said",
          got == [False, False] and time.monotonic() - at < 4
          and ob.LINK.trouble.kind == "away"
          and "doesn't answer" in str(ob.LINK.trouble),
          (got, time.monotonic() - at, ob.LINK.trouble))
    at = time.monotonic()
    await ob.LINK.refresh()
    check("...and saving the settings doesn't wait for it",
          time.monotonic() - at < 1, time.monotonic() - at)
    s.close()


async def test_away():
    print("A server that is away, busy, or refuses")
    ob.IDLE = ob.PRINTING = .15
    s = fake.Server()
    p = s.add(1, "U1")
    p.start(7)
    p.score = .7
    connect(s)
    server, c, log = world(rows=ROWS + ("pushraker_error",))
    await tp.start_job(server)
    await link(c)
    read = "{{ obico.score }}|{{ obico.watching }}|{{ obico.printer }}"
    got = await c._render_template(read)
    check("values", got == "0.7|yes|U1", got)
    known, ob.KNOWN = ob.KNOWN, (.5, 2.5)
    s.answer = lambda h: h.send(503)
    n = len(s.asked)
    await parts.pause(2.2)
    tries = len(s.asked) - n
    check("asked less and less often", 2 <= tries <= 6, tries)
    got = await c._render_template(read)
    check("unknown while it is away, not 0", "0" not in got.split("|")[0]
          and "U1" not in got, got)
    check("said on the page", ob.LINK.status()["ok"] is False
          and "503" in ob.LINK.status()["text"], ob.LINK.status())
    check("no notification about it", log == [], titles(log))
    s.answer = None
    p.alert()
    ob.LINK.poke()
    await tp.came(lambda: log, 5)
    check("an alert from meanwhile is told when it is back",
          titles(log) == ["U1 possible print failure"], log)
    ob.KNOWN = known
    # Too many requests
    s.answer = lambda h: h.send(429, b"", Retry_After="60")
    await parts.pause(.5)
    n = len(s.asked)
    for _ in range(4):
        ob.LINK.poke()
        await parts.pause(.1)
    check("429: not one more request before its time", len(s.asked) == n
          and ob.LINK.pause() > 50, (len(s.asked) - n, ob.LINK.pause()))
    log.clear()
    await event(server, JobEvent.PAUSED, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 1)
    check("...a pause doesn't ask either, and is told", len(s.asked) == n
          and titles(log) == ["U1 print paused"], (len(s.asked) - n, log))
    await over(c)
    # A wrong token
    s.answer = None
    server, c, log = world(rows=ROWS + ("pushraker_error",))
    connect(s)
    REG.set_option("obico", "token", "wrong")
    await link(c)
    n = len(s.asked)
    await parts.pause(1)
    check("a wrong token: said, and not tried over and over",
          "access token" in ob.LINK.status()["text"]
          and len(s.asked) == n and log == [],
          (ob.LINK.status(), len(s.asked) - n))
    REG.set_option("obico", "token", s.token)
    await ob.LINK.changed()
    check("...the right one works at once", ob.LINK.status()["ok"],
          ob.LINK.status())
    await over(c)
    s.close()


async def test_unwatched():
    print("Obico isn't watching this print")
    s = fake.Server()
    p = s.add(1, "U1")
    connect(s)
    server, c, log = world()
    p.watching = False
    await tp.start_job(server)
    await link(c)
    await parts.pause(1.6)
    check("not before Obico knows of the print", log == [], log)
    p.start(7)
    await parts.pause(.5)
    check("not at once", log == [], log)
    await tp.came(lambda: log, 5)
    check("then once, and why", titles(log) == [
        "U1 Obico isn't watching this print"] and "turned off for this "
        "printer in Obico" in log[0]["body"], log)
    p.watching = True
    await parts.pause(.5)
    p.print["alert_muted_at"] = fake.iso()
    await parts.pause(1.6)
    check("once for each print", len(log) == 1, titles(log))
    await over(c)
    server, c, log = world(fresh=False)
    connect(s)
    await tp.start_job(server)
    await link(c)
    await parts.pause(1.8)
    # (start_job is a print of its own to a component that starts; the same
    # print, by its id, is what a restart goes on with)
    kept = c._obico.kept().get("unwatched")
    check("told by the print's own id, kept on disk", bool(kept)
          and json.load(open(told_file()))["unwatched"] == kept)
    await over(c)
    # In the middle, and what isn't a reason
    p.start(8)
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    p.agent = False
    await parts.pause(.5)
    p.agent = True
    await parts.pause(1.5)
    check("a connection that was lost for a moment isn't told", log == [],
          log)
    await event(server, JobEvent.PAUSED, "paused")
    p.active = False
    p.print["alert_muted_at"] = fake.iso()
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 1.5)
    check("nor anything while the print is paused", titles(log)
          == ["U1 print paused"], titles(log))
    await event(server, JobEvent.RESUMED, "printing")
    p.active = True
    log.clear()
    await tp.came(lambda: any("watching" in t for t in titles(log)), 5)
    check("stopped in the middle of a print", any(
        "Alerts are muted" in e["body"] for e in log), log)
    await over(c)
    # Its agent isn't connected from the start: Obico can't know the print
    p.print, p.agent = None, False
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    await tp.came(lambda: log, 5)
    check("not connected to Obico at all", len(log) == 1
          and "isn't connected to Obico" in log[0]["body"], log)
    await over(c)
    # The server away
    p.agent = True
    p.start(9)
    server, c, log = world()
    connect(s)
    await tp.start_job(server)
    await link(c)
    long, ob.UNREACHED_FOR = ob.UNREACHED_FOR, 2.5
    s.answer = lambda h: h.send(502)
    await parts.pause(1.6)
    check("a server that can't be reached: not at once", log == [], log)
    s.answer = None
    ob.LINK.poke()
    await parts.pause(1.5)
    check("...nor one that answers again in time", log == [], log)
    s.answer = lambda h: h.send(502)
    ob.LINK.poke()
    await tp.came(lambda: log, 6)
    check("away for as long as that: told, and what it means", titles(log)
          == ["U1 Obico isn't watching this print"]
          and "hasn't answered for" in log[0]["body"]
          and "127.0.0.1" not in log[0]["body"], log)
    await parts.pause(3)
    check("...once for the print", len(log) == 1, titles(log))
    await over(c)
    # Away before the print began, and the token refused
    server, c, log = world()
    connect(s)
    await link(c)
    await parts.pause(3)
    check("not while nothing prints", log == [], titles(log))
    s.answer = lambda h: h.send(401)
    await tp.start_job(server)
    ob.LINK.poke()
    await tp.came(lambda: log, 6)
    check("a refused token: that reason", len(log) == 1
          and "access token" in log[0]["body"], log)
    await over(c)
    ob.UNREACHED_FOR = long
    s.close()


async def test_restart_same_print():
    print("Restarted: the same print")
    s = fake.Server()
    p = s.add(1, "U1")
    p.start(7)
    p.watching = False
    connect(s)
    server, c, log = world()
    await tp.start_job(server)
    await link(c)
    await tp.came(lambda: log, 5)
    c._print_keep()
    ident = c._print_id()
    await over(c)
    server, c, log = world(fresh=False)
    connect(s)
    await server.handlers["server:klippy_ready"]()
    await link(c)
    await tp.came(lambda: c._print_id() != "", 5)
    await parts.pause(1.8)
    check("not told again", c._print_id() == ident and log == [],
          (ident, c._print_id(), log))
    await over(c)
    s.close()


async def test_two():
    print("Two printers, one request")
    s = fake.Server()
    a, b = s.add(1, "U1"), s.add(2, "Martha")
    a.start(7)
    b.start(8)
    connect(s, printer=1, martha=2)
    server, c, log = world()
    log2 = []
    _, d = tp.make({"name": "Martha"}, {r: [
        ("ntfy", tp.FakeService(log2, "ntfy"), False)] for r in ROWS})
    d.printer_key = "martha"
    d._obico.path = told_file() + ".2"
    await tp.start_job(server)
    ob.LINK.attach(c._obico)
    await link(d)
    ob.PRINTING = ob.IDLE = .3
    n = len(s.asked)
    await parts.pause(1.5)
    check("one request for both", 3 <= len(s.asked) - n <= 6,
          len(s.asked) - n)
    b.alert()
    await tp.came(lambda: log2, 5)
    await parts.pause(.5)
    check("each hears of its own", log == [] and titles(log2)
          == ["Martha possible print failure"], (log, log2))
    said = ob.LINK.describe(REG.overview([]))
    o = next(x for x in said if x["id"] == "obico")
    check("the page's choices", o["status"]["ok"] and [
        (x["name"], x["said"]) for x in o["options"][3]["printers"]]
        == [("Martha", 2), ("U1", 1)], o)
    check("...without a key of theirs", fake.AGENT_KEY
          not in json.dumps(said))
    await over(d)
    await over(c)
    check("the last one gone: no more requests", ob.LINK._task is None)
    ob.PRINTING = ob.IDLE = .15
    s.close()


async def test_adopted():
    print("A match that version 1.0 made by itself")
    s = fake.Server()
    p = s.add(1, "Ender")
    p.start(7)
    server, c, log = world()
    connect(s, other=5)
    with open(told_file(), "w") as f:
        json.dump({"of": f"{s.url} 1", "print": "7", "alert": None,
                   "pause": None}, f)
    await tp.start_job(server)
    await link(c)
    check("is that printer's choice from now on", REG.options("obico")[
        "printers"] == {"other": 5, "printer": 1} and c._obico.here(),
        REG.options("obico"))
    p.alert()
    await tp.came(lambda: log, 5)
    check("...and its alerts go on", titles(log)
          == ["U1 possible print failure"], log)
    REG.set_option("obico", "printers", {"printer": ""})
    await ob.LINK.changed()
    check("...once: Not in Obico stays so", REG.options("obico")["printers"]
          == {"other": 5} and not c._obico.here(), REG.options("obico"))
    await over(c)
    server, c, log = world()
    connect(s, other=5)
    await link(c)
    check("a new printer: Not in Obico", not c._obico.here()
          and ob.LINK.status()["ok"], ob.LINK.status())
    await over(c)
    s.close()


async def test_connect():
    print("Connect")
    REG._forget_versions("obico")
    s = fake.Server()
    s.add(1, "Ender")
    _, c, _log = world()
    ob.LINK = ob.Link()
    await link_quiet(c)
    say = await ob.connect({"server": s.url, "token": "wrong"})
    check("a wrong token: said, nothing kept", not say["ok"]
          and "access token" in say["text"]
          and REG.options("obico")["server"] == ""
          and REG.secret("obico", "token") == "", say)
    say = await ob.connect({"server": s.url, "token": ""})
    check("no token: said, and which box", say == {
        "ok": False, "text": "Enter the access token.",
        "fields": {"token": "Enter the access token."}}, say)
    say = await ob.connect({"server": "ftp://x", "token": "x"})
    check("no address", not say["ok"] and "address" in say["text"], say)
    say = await ob.connect({"server": s.url + "/printers/",
                            "token": s.token})
    check("connected, and kept at once", say["ok"] and say["text"]
          == "Connected" and REG.options("obico")["server"] == s.url
          and REG.secret("obico", "token") == s.token, say)
    say = await ob.connect({"server": s.url, "token": ""})
    check("again, with the token that is stored", say["ok"], say)
    n = len(s.asked)
    other = fake.Server()
    say = await ob.connect({"server": other.url, "token": ""})
    check("...which goes to no other server", not say["ok"]
          and other.asked == [] and len(s.asked) == n, say)
    s.answer = lambda h: h.send(503)
    say = await ob.connect({"server": s.url, "token": s.token})
    check("a failed Reconnect: said, what was stored stays",
          not say["ok"] and "503" in say["text"]
          and REG.secret("obico", "token") == s.token, say)
    s.answer = None
    # The same Obico by another address
    REG.set_option("obico", "printers", {"printer": 1})
    await ob.LINK.changed()
    by_name = s.url.replace("127.0.0.1", "localhost")
    say = await ob.connect({"server": by_name, "token": s.token})
    check("by another address: the printers stay associated", say["ok"]
          and REG.options("obico")["server"] == by_name
          and REG.options("obico")["printers"] == {"printer": 1},
          REG.options("obico"))
    check("on a printer there is no Same computer", (await ob.connect(
        {"same": True, "server": "", "token": "x"}))["ok"] is False)
    # Same computer as Pushraker
    keep = (ob.PORT, ob.on_network, ob.in_docker, ob.gateway, ob.DOCKER_HOST)
    ob.PORT = s.port
    ob.LINK.own = lambda: "192.168.7.7"
    asked = []
    ob.on_network = lambda h: asked.append(h) or False
    say = await ob.connect({"same": True, "token": s.token,
                            "page_host": "pushraker.example.com"})
    check("Same computer: found, and shown as it is reached", say["ok"]
          and REG.options("obico")["server"] == f"http://localhost:{s.port}"
          and asked == ["pushraker.example.com", "192.168.7.7"],
          (say, REG.options("obico"), asked))
    check("...its page by the computer's address, for a phone",
          ob.LINK.rows[0]["url"].startswith(
              f"http://pushraker.example.com:{s.port}/printers/1/"),
          ob.LINK.rows[0]["url"])
    said = next(x for x in ob.LINK.describe(REG.overview([]))
                if x["id"] == "obico")["options"][0]
    check("...and the page is told", said["same"] is True and said["own"]
          == f"http://192.168.7.7:{s.port}", said)
    ob.on_network = lambda h: True
    ob.in_docker = lambda: True
    ob.gateway = lambda: "172.17.0.1"
    check("the order: the page's address, Pushraker's own, then Docker's "
          "ways", ob.own_addresses("192.168.0.199", "192.168.7.7") == [
              f"http://{h}:{s.port}" for h in (
                  "192.168.0.199", "192.168.7.7", "host.docker.internal",
                  "172.17.0.1", "localhost")],
          ob.own_addresses("192.168.0.199", "192.168.7.7"))
    ob.LINK.same, ob.LINK.own = "", lambda: ""
    check("nothing that a phone could open: no address, not a wrong one",
          ob.LINK.outside("http://host.docker.internal:3334/x") == ""
          and ob.LINK.outside("http://172.17.0.1:3334/x") == ""
          and ob.LINK.outside("http://10.0.0.4:3334/x")
          == "http://10.0.0.4:3334/x")
    ob.PORT, ob.on_network, ob.in_docker, ob.gateway, ob.DOCKER_HOST = keep
    check("the token goes by itself to the local network only",
          ob.on_network("192.168.0.199") and ob.on_network("100.90.1.2")
          and ob.on_network("127.0.0.1") and not ob.on_network("8.8.8.8")
          and not ob.on_network("no.such.host.invalid"))
    await over(c)
    s.close()
    other.close()


async def link_quiet(c):
    """Attached, with nothing set up yet."""
    ob.LINK.attach(c._obico)
    await parts.pause(.2)


async def test_disabled():
    print("Enable plugin, off")
    s = fake.Server()
    p = s.add(1, "U1")
    p.start(7)
    p.score = .9
    connect(s)
    server, c, log = world()
    await tp.start_job(server)
    await link(c)
    REG.set_enabled("obico", False)
    await ob.LINK.refresh()
    n = len(s.asked)
    p.alert()
    await parts.pause(.6)
    got = await c._render_template(
        "{% if obico.score > 0.6 %}yes{% else %}no{% endif %}|"
        "{{ obico.printer }}")
    env = await c._env()
    check("nothing asked, told or known", len(s.asked) == n and log == []
          and "yes" not in got and "U1" not in got
          and set(ob.ROWS) <= env.rows_missing, (len(s.asked) - n, log, got))
    row = next(x for x in ob.LINK.describe(REG.overview([]))
               if x["id"] == "obico")
    check("in the list: installed, not enabled, no status", row["installed"]
          and row["enabled"] is False and "status" not in row, row)
    check("Connect says why it can't", (await ob.connect(
        {"server": s.url, "token": s.token}))["text"]
        == "The plugin is disabled.")
    check("its settings stay", REG.secret("obico", "token") == s.token
          and REG.options("obico")["printers"] == {"printer": 1})
    REG.set_enabled("obico", True)
    await ob.LINK.changed()
    await tp.came(lambda: log, 5)
    check("on again: as before", ob.LINK.status()["ok"] and titles(log)
          == ["U1 possible print failure"], (ob.LINK.status(), log))
    await over(c)
    s.close()


async def test_shown():
    print("Shown only where the plugin is on")
    REG._forget_versions("obico")
    ob.LINK = ob.Link()
    _, c, _log = world()
    await ob.LINK.refresh()
    env = await c._env()
    check("not set up: neither notification, no values, no example",
          set(ob.ROWS) <= env.rows_missing and c._obico.values() == {})
    ex = {x["id"]: x for x in pn.cfgmod.examples.examples("", False)}
    check("...the example isn't in the list", "obico" not in ex)
    s = fake.Server()
    p = s.add(1, "U1")
    p.start(7)
    connect(s)
    await link(c)
    env = await c._env()
    check("set up: both", not set(ob.ROWS) & env.rows_missing)
    tree = await c._ep_objects(Request({}))
    cat = next((x for x in tree["categories"] if x["id"] == "obico"), None)
    check("...and the values in the list", cat and [
        x["expr"] for x in cat["children"]][:3] == [
        "obico.score", "obico.alert", "obico.watching"], cat)
    REG.set_option("obico", "printers", {"printer": "none"})
    await ob.LINK.refresh()
    env = await c._env()
    check("Not in Obico: neither", set(ob.ROWS) <= env.rows_missing)
    d = st.defaults()["rows"]
    check("both on by default, a failure high", d["print_failure"]["enabled"]
          and d["print_failure"]["priority"] == "high"
          and d["obico_unwatched"]["enabled"]
          and d["obico_unwatched"]["priority"] == "default")
    check("only the failure is a fault for Do not disturb",
          st.dnd_fault("print_failure") and not st.dnd_fault(
              "obico_unwatched"))
    await over(c)
    s.close()


async def test_button():
    print("Its button")
    _, c, _log = world()
    c.settings = st.defaults()
    c.env = st.Env()
    url = "http://10.0.0.5:3334/printers/1/control/"
    got = c._obico_button("print_failure", {"url": url}, {}, None)
    check("the third opens the printer in Obico", got
          and got[-1] == ("obico", "Obico", url), got)
    c.settings["templates"]["print_failure"] = {"buttons": ",,none"}
    check("...unless another was chosen", c._obico_button(
        "print_failure", {"url": url}, {}, None) is None)
    await over(c)


async def test_score():
    print("The score in a condition")
    ob.PRINTING = ob.IDLE = .15
    s = fake.Server()
    p = s.add(1, "U1")
    p.start(7)
    p.score = .9
    connect(s)
    server, c, _log = world()
    await tp.start_job(server)
    await link(c)

    async def holds():
        got = await c._render_template(
            "{% if obico.score > 0.6 %}yes{% else %}no{% endif %}")
        return got.strip()
    check("over the limit", await holds() == "yes", await holds())
    p.watching = False
    await parts.pause(.5)
    check("unknown isn't over it", await holds() != "yes", await holds())
    await over(c)
    s.close()


async def main():
    await over(world()[1])          # (where the plugins' settings go)
    for t in (test_reading, test_hostile, test_settings, test_which):
        if parts.wanted(t.__name__):
            t()
    for t in (test_alerts, test_pause, test_slow, test_away, test_unwatched,
              test_restart_same_print, test_two, test_adopted, test_connect,
              test_disabled, test_shown, test_button,
              test_score):
        if parts.wanted(t.__name__):
            await t()
    REG._forget_versions("obico")


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
