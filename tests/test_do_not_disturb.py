#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Do not disturb, each destination's own: its rules in the settings file,
a backup and a restore; when a rule applies (over midnight, whole days,
several at once, days the clock changes); what a priority lowered by 1 is
for each service; what counts as a fault or error; and the component:
nothing held back is sent later, the history says what happened, Send
Test always goes through. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_do_not_disturb.py
"""

import asyncio
import datetime
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
st = pn.cfgmod
Request = tp.WebRequest
_passes = _failures = 0
NIGHT = "mon,tue,wed,thu,fri 22:00-07:00 lower,faults"
SATURDAY = "sat 00:00-24:00 off"


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:500]}")


def at(*when, zone=None, fold=0):
    tz = None
    if zone:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(zone)
    return datetime.datetime(*when, tzinfo=tz, fold=fold)


def test_rules():
    print("Do not disturb: the rules as text")
    both = f"{NIGHT}; {SATURDAY}"
    check("silent at night, off on Saturday: read and written the same",
          st.dnd_text(both) == both, st.dnd_text(both))
    rules = st.dnd_rules(both)
    check("...as rules", rules == [
        {"days": [0, 1, 2, 3, 4], "from": 22 * 60, "to": 7 * 60,
         "lower": True, "faults": True, "off": False},
        {"days": [5], "from": 0, "to": 24 * 60, "lower": False,
         "faults": False, "off": True}], rules)
    check("...and the rules read again are the same",
          st.dnd_rules(rules) == rules and st.dnd_text(rules) == both)
    check("days as a range, a time without its zero, in any case",
          st.dnd_text("Mon-Fri 9:00-17:30 LOWER; sat-mon 08:00-09:00 off")
          == "mon,tue,wed,thu,fri 09:00-17:30 lower; "
             "mon,sat,sun 08:00-09:00 off")
    check("disabled: the other two aren't kept with it",
          st.dnd_text("sun 00:00-24:00 lower,faults,off")
          == "sun 00:00-24:00 off")
    check("a rule that can't be read is left out, the others stay",
          st.dnd_text("mon 25:00-07:00 off; someday 10:00-11:00 off; "
                      "nonsense; tue 10:00-11:00 faults")
          == "tue 10:00-11:00 faults")
    check("no day ticked yet: kept, and never applies",
          st.dnd_text("none 22:00-07:00 lower") == "none 22:00-07:00 lower"
          and st.dnd_now("none 22:00-07:00 lower", at(2026, 12, 25, 23))
          == {})
    check("at most ten", len(st.dnd_rules("; ".join(
        ["mon 10:00-11:00 off"] * 30))) == st.DND_MAX)
    check("nothing, or something that isn't rules: none",
          [st.dnd_text(x) for x in ("", None, 5, {"a": 1}, "off")]
          == [""] * 5)


# How dnd_rules read the last word of a rule before there were steps: only
# the words it knew
def _before(text):
    out = []
    for part in text.split(";"):
        words = part.split()[-1].lower().split(",")
        out.append([w for w in ("lower", "faults", "off") if w in words])
    return out


def test_steps():
    print("Do not disturb: lowered by more than 1")
    rule = "fri 22:00-07:00 lower,by3,faults"
    check("written and read the same", st.dnd_text(rule) == rule
          and st.dnd_rules(rule)[0]["lower"] == 3, st.dnd_text(rule))
    check("a rule saved before: by 1, and written as it was",
          st.dnd_rules(NIGHT)[0]["lower"] == 1 and st.dnd_text(NIGHT) == NIGHT)
    check("an earlier Pushraker reads it as lowered, and keeps the rule",
          _before(rule) == [["lower", "faults"]])
    check("it isn't among the rules that can't be read",
          st.dnd_unread(rule) == [] and st.dnd_kept(rule) == rule)
    check("only 1 to 4; without lower it says nothing", [
        st.dnd_text(f"fri 22:00-07:00 {w}") for w in (
            "lower,by1", "lower,by0", "lower,by9", "by3,faults",
            "off,lower,by2")] == [f"fri 22:00-07:00 {w}" for w in (
                "lower", "lower", "lower,by4", "faults", "off")])
    check("as a list of rules (a page's): True is 1", [
        st.dnd_rules([{"days": [4], "from": "22:00", "to": "07:00",
                       "lower": x}])[0]["lower"]
        for x in (True, 2, 7, False, None, -1)] == [1, 2, 4, 0, 0, 0])
    check("two at once: the larger number", st.dnd_now(
        "fri 20:00-23:00 lower; fri 22:00-23:30 lower,by2",
        at(2026, 12, 25, 22, 30)) == {"lower": 2})
    want = {"ntfy": ["max", "high", "default", "low", "min", "min"],
            "pushover": ["max", "default", "low", "min", "min", "min"],
            "discord": ["max", "default", "low", "low", "low", "low"],
            "telegram": ["max", "low", "low", "low", "low", "low"],
            "signal": ["max"] * 6, "email": ["max"] * 6}
    for service, steps in want.items():
        got = [st.dnd_lowered(service, "max", n) for n in range(6)]
        check(f"{service}, max by 0 to 5: {' '.join(steps)}", got == steps,
              got)


def test_when():
    print("Do not disturb: when a rule applies")
    both = f"{NIGHT}; {SATURDAY}"
    night = {"lower": True, "faults": True}
    # 25 Dec 2026 is a Friday
    cases = [
        ("Friday 21:59: not yet", (2026, 12, 25, 21, 59), {}),
        ("Friday 22:00: on", (2026, 12, 25, 22, 0), night),
        ("Thursday night at 3: Thursday's rule, into Friday",
         (2026, 12, 25, 3, 0), night),
        ("Friday night at 6:59 on Saturday: both apply, disabled wins",
         (2026, 12, 26, 6, 59), {"off": True}),
        ("Saturday 23:59: the whole day", (2026, 12, 26, 23, 59),
         {"off": True}),
        ("Sunday 00:00: over", (2026, 12, 27, 0, 0), {}),
        ("Sunday night: not a day that is ticked", (2026, 12, 27, 23, 0),
         {}),
        ("Monday 06:00: Sunday night wasn't ticked", (2026, 12, 28, 6, 0),
         {}),
        ("Monday 07:00 the next week: the night just over",
         (2026, 12, 29, 7, 0), {}),
    ]
    for name, when, want in cases:
        got = st.dnd_now(both, at(*when))
        check(name, got == want, got)
    check("two rules at once: what both do, together",
          st.dnd_now("fri 20:00-23:00 lower; fri 22:00-23:30 faults",
                     at(2026, 12, 25, 22, 30)) == night)
    check("from and to the same: a whole day from then",
          st.dnd_now("fri 08:00-08:00 off", at(2026, 12, 26, 7, 59))
          == {"off": True}
          and st.dnd_now("fri 08:00-08:00 off", at(2026, 12, 26, 8, 0))
          == {} and st.dnd_now("fri 08:00-08:00 off",
                               at(2026, 12, 25, 7, 59)) == {})
    check("until midnight: 18:00-24:00 ends as Saturday starts",
          st.dnd_now("fri 18:00-24:00 off", at(2026, 12, 25, 23, 59))
          == {"off": True}
          and st.dnd_now("fri 18:00-24:00 off", at(2026, 12, 26, 0, 0))
          == {})
    # The clock changes. Berlin, 29 March 2026: 02:00 becomes 03:00;
    # 25 October 2026: 03:00 becomes 02:00 (02:30 comes twice)
    rule = "sat 22:00-07:00 off; sun 02:00-03:00 faults"
    berlin = "Europe/Berlin"
    check("the night the clock goes forward: until 07:00 on the clock",
          st.dnd_now(rule, at(2026, 3, 29, 6, 59, zone=berlin))
          == {"off": True}
          and st.dnd_now(rule, at(2026, 3, 29, 7, 0, zone=berlin)) == {})
    check("...an hour that isn't there that night does nothing wrong",
          st.dnd_now("sun 02:00-03:00 faults",
                     at(2026, 3, 29, 3, 0, zone=berlin)) == {}
          and st.dnd_now("sun 02:00-03:00 faults",
                         at(2026, 3, 29, 1, 59, zone=berlin)) == {})
    check("the night the clock goes back: 02:30 both times",
          [st.dnd_now("sun 02:00-03:00 faults",
                      at(2026, 10, 25, 2, 30, zone=berlin, fold=f))
           for f in (0, 1)] == [{"faults": True}] * 2)
    # ...and by the moment, as the component gets it: 00:30 UTC is 02:30
    # the first time, 01:30 UTC the second, 02:00 UTC is 03:00
    from zoneinfo import ZoneInfo
    utc = datetime.timezone.utc
    got = [st.dnd_now("sun 02:00-03:00 faults", datetime.datetime(
        2026, 10, 25, h, 30, tzinfo=utc).astimezone(ZoneInfo(berlin)))
        for h in (0, 1, 2)]
    check("...the same from the moment itself, and 03:30 is over",
          got == [{"faults": True}, {"faults": True}, {}], got)
    check("Jerusalem, Friday 27 March 2026, 02:00 becomes 03:00: a "
          "night rule holds until 07:00",
          st.dnd_now("thu 22:00-07:00 lower", at(
              2026, 3, 27, 6, 30, zone="Asia/Jerusalem")) == {"lower": True}
          and st.dnd_now("thu 22:00-07:00 lower", at(
              2026, 3, 27, 7, 0, zone="Asia/Jerusalem")) == {})


def test_lowered():
    print("Do not disturb: a priority lowered by 1, service by service")
    want = {
        # min, low, default, high, max ->
        "ntfy": ["min", "min", "low", "default", "high"],
        "gotify": ["min", "min", "low", "default", "high"],
        # Pushover sends high and max alike: both become normal
        "pushover": ["min", "min", "low", "default", "default"],
        # Telegram: with a sound, or without
        "telegram": ["min", "low", "low", "low", "low"],
        # Discord: with a mention, with a sound, without
        "discord": ["min", "low", "low", "default", "default"],
        "email": ["min", "low", "default", "high", "max"],
        "webhook": ["min", "low", "default", "high", "max"],
    }
    for service, lowered in want.items():
        got = [st.dnd_lowered(service, p) for p in st.PRIORITIES]
        check(f"{service}: {' '.join(lowered)}", got == lowered, got)
    env = st.Env(name="U1")
    v = st.view(dict(st.defaults("U1"), enabled=True), dict(
        st.new_destination("pushover", "p"), pushover_user="u" * 30,
        secret="a" * 30))
    check("Pushover: max lowered is really another priority there",
          "priority=1" in st.row_url(v, "error", "max", env)
          and "priority=0" in st.row_url(
              v, "error", st.dnd_lowered("pushover", "max"), env))
    v = st.view(dict(st.defaults("U1"), enabled=True), dict(
        st.new_destination("telegram", "t"), telegram_chat="123456",
        secret="123456:" + "a" * 35))
    check("Telegram: default lowered arrives without a sound",
          "silent=no" in st.row_url(v, "paused", "default", env)
          and "silent=yes" in st.row_url(
              v, "paused", st.dnd_lowered("telegram", "default"), env))


def test_faults():
    print("Do not disturb: what counts as a fault or error")
    yes = ["error", "warning", "shutdown", "power_loss", "driver_hot",
           "chamber_fault", "dryer_fault", "reconnected", "pushraker_error"]
    got = [r for r in st.ROW_IDS if r != "macro" and st.dnd_fault(r, "max")]
    check("the stock and system notifications that are", sorted(got)
          == sorted(yes), got)
    check("...every notification in the page's Faults group is one",
          all(st.dnd_fault(r[0]) for r in st.ROWS if r[6] == "fault"))
    check("a custom notification: at max priority only",
          [st.dnd_fault("custom_hot", p) for p in st.PRIORITIES]
          == [False, False, False, False, True])
    check("an incoming notification: at max priority only",
          [st.dnd_fault(f"macro_{p}", p) for p in st.PRIORITIES]
          == [False, False, False, False, True])


def test_file():
    print("Do not disturb: in the settings file, a backup, a restore")
    both = f"{NIGHT}; {SATURDAY}"
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")
        s = st.defaults("U1")
        s["destinations"] = [
            dict(st.new_destination("ntfy", "n"), name="Phone",
                 server="https://ntfy.example.com", do_not_disturb=both),
            dict(st.new_destination("email", "e")),
            dict(st.new_destination("webhook", "w"),
                 do_not_disturb=SATURDAY)]
        store.save(s)
        with open(store.settings_path, encoding="utf-8") as f:
            text = f.read()
        check("written in the destination's section",
              f"\ndo_not_disturb: {both}\n" in text, text[-900:])
        check("...none: a comment", text.count("\n# do_not_disturb:\n") == 1)
        got = [x["do_not_disturb"] for x in store.load()["destinations"]]
        check("...and read again", got == [both, "", SATURDAY], got)
        tp._put(store.settings_path, text.replace(
            f"do_not_disturb: {both}",
            "do_not_disturb: Mon-Fri 22:00-7:00 faults,lower; "
            "sat 00:00-24:00 off   # nights and Saturdays")) \
            if hasattr(tp, "_put") else open(
                store.settings_path, "w", encoding="utf-8").write(
                text.replace(
                    f"do_not_disturb: {both}",
                    "do_not_disturb: Mon-Fri 22:00-7:00 faults,lower; "
                    "sat 00:00-24:00 off   # nights and Saturdays"))
        store.look_again()
        check("typed by hand, with a comment after it",
              store.load()["destinations"][0]["do_not_disturb"] == both,
              store.load()["destinations"][0]["do_not_disturb"])
        s = store.load()
    with tempfile.TemporaryDirectory() as d:
        shared = st.DestinationStore(d)
        shared.save(s["destinations"])
        check("standalone's file of destinations: the same",
              [x["do_not_disturb"] for x in shared.load()]
              == [both, "", SATURDAY])
    file = st.backup_file(
        [st.backup_printer(s, "1", "U1", list(st.BACKUP_PARTS))],
        st.backup_destinations(s), "1", "")
    check("in a backup", [x.get("do_not_disturb") for x in
                          file["destinations"]] == [both, "", SATURDAY],
          file["destinations"])
    here = [dict(st.new_destination("ntfy", "x1"), name="Phone",
                 server="https://ntfy.example.com")]
    kept, _ids = st.restore_destinations(file["destinations"], here)
    got = st.validate_destinations(kept, here, dict(st.defaults("U1"),
                                                    destinations=here))
    check("...and restored, onto the destination of that name too",
          [x["do_not_disturb"] for x in got] == [both, "", SATURDAY],
          [(x["name"], x["do_not_disturb"]) for x in got])
    fresh = st.defaults("U1")
    out, _, _ = st.reset(s, fresh, ["destinations"])
    check("Reset, Destinations: gone with them", out["destinations"] == [])
    old = [dict(x) for x in s["destinations"]]
    for x in old:
        x.pop("do_not_disturb")
    got = st.validate_destinations(
        [{"id": "n", "type": "ntfy", "name": "Phone",
          "server": "https://ntfy.example.com"}], old,
        dict(st.defaults("U1"), destinations=old))
    check("a page from before, which doesn't send it: as stored",
          st.validate_destinations(
              [{"id": "n", "type": "ntfy", "name": "Phone",
                "server": "https://ntfy.example.com"}], s["destinations"],
              s)[0]["do_not_disturb"] == both
          and got[0].get("do_not_disturb", "") == "")
    check("the page's list of rules is taken as its text is",
          st.validate_destinations(
              [{"id": "n", "type": "ntfy", "name": "Phone",
                "do_not_disturb": [{"days": [5], "from": "00:00",
                                    "to": "24:00", "off": True}]}],
              s["destinations"], s)[0]["do_not_disturb"] == SATURDAY)
    check("a new destination has none",
          st.new_destination("ntfy", "z")["do_not_disturb"] == "")


def quiet_component(rules, rows, log, now):
    """A component whose destinations A and B (ntfy) and Mail (email)
    have these Do not disturb rules, at a moment."""
    fakes = [("ntfy", tp.FakeService(log, "A"), False, "A"),
             ("ntfy", tp.FakeService(log, "B"), False, "B"),
             ("email", tp.FakeService(log, "Mail"), True, "Mail")]
    server, c = tp.make({}, {})
    c.rows = {rid: ("none", [pn.Destination(ch, f, em, n)
                             for ch, f, em, n in fakes])
              for rid in rows}
    s = st.defaults("U1")
    s["destinations"] = [dict(st.new_destination(
        "email" if n == "Mail" else "ntfy", n.lower()), name=n,
        do_not_disturb=rules.get(n, "")) for _, _, _, n in fakes]
    s["custom"] = [dict(st.CUSTOM_DEFAULT, name="hot", priority="max"),
                   dict(st.CUSTOM_DEFAULT, name="mild", priority="high")]
    c.settings = s
    c._dnd_at = lambda event: now
    return server, c


def held(c):
    return [(e["rid"], sorted((x["name"], x.get("held") or x["ok"])
                              for x in e["sends"]))
            for e in reversed(c.history.entries())]


async def test_send():
    print("Do not disturb: a notification, destination by destination")
    tp.reset_world()
    log = []
    friday_night = at(2026, 12, 25, 23, 0)
    rows = ("paused", "error", "custom_hot", "custom_mild", "macro_max",
            "macro_default", "reconnected", "filament_low", "complete")
    server, c = quiet_component(
        {"A": SATURDAY, "B": NIGHT, "Mail": NIGHT}, rows, log, friday_night)
    c.history.own = True
    c.history.clear()
    ok = await c._send("paused", "Paused", "x")
    got = sorted(e["channel"] for e in log)
    check("only faults and errors: Print paused goes to the destination "
          "without a rule that applies, and to no other",
          got == ["A"] and ok, (got, ok))
    log.clear()
    await c._send("error", "Error", "x")
    got = sorted(e["channel"] for e in log)
    check("...an error goes to every one", got == ["A", "B", "Mail"], got)
    for rid, want in (("custom_hot", True), ("custom_mild", False),
                      ("macro_max", True), ("macro_default", False)):
        log.clear()
        await c._send(rid, "T", "x")
        got = sorted(e["channel"] for e in log)
        check(f"...{rid}: {'counts' if want else 'held back'}",
              got == (["A", "B", "Mail"] if want else ["A"]), got)
    log.clear()
    await c._send("reconnected", "Lost", "x", event={"kind": "lost"})
    lost = sorted(e["channel"] for e in log)
    log.clear()
    await c._send("reconnected", "Back", "x", event={"kind": "restored"})
    check("...Connection lost is a fault, Connection restored isn't",
          lost == ["A", "B", "Mail"]
          and sorted(e["channel"] for e in log) == ["A"], (lost, log))
    log.clear()
    await c._send_parts("filament_low", [("Spool low", "x", [])])
    got = sorted(e["channel"] for e in log)
    check("...a filament notification (sent in parts): the same rule",
          got == ["A"], got)
    h = held(c)
    check("the history says which destination it wasn't sent to, and why",
          h[0] == ("paused", [("A", True), ("B", "faults"),
                              ("Mail", "faults")])
          and h[1] == ("error", [("A", True), ("B", True), ("Mail", True)])
          and h[-1] == ("filament_low", [("A", True), ("B", "faults"),
                                         ("Mail", "faults")]), h)
    entry = c.history.entries()[-1]
    sends = {x["name"]: x for x in entry["sends"]}
    check("...in words too, for the log under it",
          "Do not disturb" in sends["B"]["log"][0][1]
          and sends["B"]["cause"] == "Do not disturb"
          and not sends["B"]["ok"], sends["B"])

    # Saturday: A is disabled; a template that names A alone
    c._dnd_at = lambda event: at(2026, 12, 26, 12, 0)
    c.history.clear()
    log.clear()
    before = dict(c._sent)
    ok = await c._send("complete", "Done", "x",
                       sets={"destinations": "A"})
    check("disabled, and the template sends to that one alone: nothing "
          "is sent, and the notification is done with", ok is True
          and log == [], (ok, log))
    check("...the history has it, held back", held(c) == [
        ("complete", [("A", "off")])], held(c))
    check("...it doesn't count as sent", c._sent == before, c._sent)
    c._dnd_at = lambda event: at(2026, 12, 27, 12, 0)
    await asyncio.sleep(0.3)
    check("...and nothing arrives later, the rule over", log == [], log)
    ok = await c._send("complete", "Done", "x", sets={"skip": "A"})
    check("a template leaves a destination out: Do not disturb isn't "
          "asked about it", sorted(e["channel"] for e in log)
          == ["B", "Mail"], log)
    log.clear()
    c._dnd_at = lambda event: at(2026, 12, 26, 12, 0)
    ok = await c._send("complete", "Done", "x", sets={"send": "false"})
    check("{% set send = false %} is still not sent, and not held back",
          not ok and log == [] and len(c.history.entries()) == 2,
          (ok, held(c)))
    for t in list(c._tasks):
        t.cancel()


async def test_limit():
    print("Do not disturb: with \"at most one every N minutes\"")
    tp.reset_world()
    log = []
    server, c = quiet_component({"A": "fri 00:00-24:00 off",
                                 "B": "fri 00:00-24:00 off",
                                 "Mail": "fri 00:00-24:00 off"},
                                ("complete",), log, at(2026, 12, 25, 12))
    template = c._template
    c._template = lambda key: dict(template(key), limit=5)
    await c._send("complete", "Done", "x")
    c._dnd_at = lambda event: at(2026, 12, 26, 12)
    ok = await c._send("complete", "Done again", "x")
    check("one held back uses the limit, as one sent does: the next "
          "within it isn't sent in its place", ok is False and log == [],
          (ok, log))


async def test_priority():
    print("Do not disturb: the priority, after the template's")
    tp.reset_world()
    server = tp.Server()
    d = tempfile.mkdtemp(prefix="quiet_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(server, dict(
        name="U1", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    always = "mon,tue,wed,thu,fri,sat,sun 00:00-24:00 lower"
    dests = [
        dict(st.new_destination("ntfy", "n"), name="Phone",
             server="https://ntfy.example.com", do_not_disturb=always),
        dict(st.new_destination("pushover", "p"), name="Pushover",
             pushover_user="u" * 30, secret="a" * 30,
             do_not_disturb=always),
        dict(st.new_destination("ntfy", "o"), name="Other",
             server="https://ntfy.example.com"),
        dict(st.new_destination("email", "e"), name="Mail",
             email_host="smtp.example.com", email_from="a@example.com",
             do_not_disturb=always)]
    rows = {r: {"enabled": True, "priority": p, "email": True,
                "to": ["n", "p", "o", "e"]}
            for r, p in (("paused", "default"), ("error", "max"),
                         ("progress", "min"))}
    await c._save({"enabled": True, "destinations": dests, "rows": rows,
                   "dest_channels": {"n": "one", "o": "two",
                                     "e": "me@example.com"}})
    check("saved with the destinations", [
        x["do_not_disturb"] for x in c.store.load()["destinations"]]
        == [always, always, "", always])

    def prio(rid, template=None):
        own = c.rows[rid][1]
        moved = c._at_priority(rid, own, template) if template else own
        out, held_back = c._quieted(rid, own, moved, template, "", None,
                                    None, None)
        got = {}
        for x in out:
            url = x.ap.urls()[0] if len(x.ap) else ""
            got[x.name] = (url.split("priority=")[1].split("&")[0]
                           if "priority=" in url else "", x.quiet)
        return got, held_back
    got, none = prio("paused")
    # (Apprise's names for Pushover's: low -2, moderate -1, normal 0)
    check("default: ntfy at low, Pushover at low (-1); the destination "
          "without a rule and email as they were",
          (got["Phone"][0], got["Pushover"][0], got["Other"][0],
           got["Mail"][0]) == ("low", "moderate", "default", "")
          and not none,
          got)
    check("...the history's log will say so",
          got["Phone"][1] == "Do not disturb: priority default lowered "
          "to low" and got["Other"][1] == "" and got["Mail"][1] == "",
          got)
    got, _ = prio("error")
    check("max: ntfy at high, Pushover at normal (max and high are the "
          "same there)", (got["Phone"][0], got["Pushover"][0],
                          got["Other"][0]) == ("high", "normal", "max"),
          got)
    got, _ = prio("paused", "max")
    check("the template sets max first, then it is lowered: high, not "
          "the notification's own lowered",
          (got["Phone"][0], got["Other"][0]) == ("high", "max"), got)
    got, _ = prio("error", "low")
    check("...the template sets low: min",
          (got["Phone"][0], got["Other"][0]) == ("min", "low"), got)
    got, none = prio("progress_25")
    check("the lowest stays the lowest, and is still sent",
          (got["Phone"][0], got["Pushover"][0]) == ("min", "low")
          and got["Phone"][1] == "" and not none, got)
    await c.close() if hasattr(c, "close") else None


async def test_send_test():
    print("Do not disturb: Send Test")
    tp.reset_world()
    server = tp.Server()
    d = tempfile.mkdtemp(prefix="quiet_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(server, dict(
        name="U1", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    sent = []

    class Ap:
        def __init__(self):
            self.urls_ = []

        def add(self, url):
            self.urls_.append(url)
            return True

        def __iter__(self):
            return iter([tp.FakeServer()])

        def __len__(self):
            return len(self.urls_)

        async def async_notify(self, title, body, attach=None, **_kw):
            sent.append(self.urls_[0])
            return True
    real = pn.apprise.Apprise
    pn.apprise.Apprise = Ap
    try:
        always = "mon,tue,wed,thu,fri,sat,sun 00:00-24:00 "
        res = await c._ep_test(Request("POST", {
            "name": "U1", "destinations": [
                dict(st.new_destination("ntfy", "n"), name="Phone",
                     server="https://ntfy.example.com",
                     do_not_disturb=always + "off"),
                dict(st.new_destination("ntfy", "o"), name="Other",
                     server="https://ntfy.example.com",
                     do_not_disturb=always + "lower,faults"),
                dict(st.new_destination("ntfy", "q"), name="Free",
                     server="https://ntfy.example.com")],
            "dest_channels": {"n": "one", "o": "two", "q": "three"}}))
    finally:
        pn.apprise.Apprise = real
    lines = res.get("lines") or []
    check("sent to every destination, disabled now or not, at max "
          "priority", len(sent) == 3 and all("priority=max" in u
                                             for u in sent) and res["ok"],
          (sent, lines))
    said = [ln for ln in lines if "Do not disturb" in ln]
    check("...and the window says where Do not disturb would apply now, "
          "and what it does", said == [
              "Do not disturb applies to Phone now (destination disabled). "
              "The test is sent anyway.",
              "Do not disturb applies to Other now (priority lowered by 1, "
              "only faults and errors). The test is sent anyway."], lines)


async def main():
    for t in [v for k, v in globals().items() if k.startswith("test_")
              and callable(v)]:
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
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
