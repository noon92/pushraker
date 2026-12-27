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
import json
import os
import shutil
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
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


def lines(text):
    """Sets of times as they are typed, "; " between them."""
    return [x for x in text.split("; ") if x]


def text(raw):
    return "; ".join(st.dnd_clean(lines(raw) if isinstance(raw, str)
                                  else raw))


def now(raw, when, *who):
    return st.dnd_now(lines(raw), when, *who)


def test_rules():
    print("Do not disturb: the times as text")
    both = f"{NIGHT} to=* on=*; {SATURDAY} to=d1+d2 on=voron+@pushraker"
    check("silent at night everywhere, off on Saturday for some: read and "
          "written the same", text(both) == both, text(both))
    rules = st.dnd_rules(lines(both))
    more = {"now": False, "hours": None, "until": 0, "paused": False,
            "id": "", "name": ""}
    check("...as rules", rules == [dict(x, **more) for x in [
        {"days": [0, 1, 2, 3, 4], "from": 22 * 60, "to": 7 * 60,
         "lower": 1, "faults": True, "off": False, "dark": False,
         "dests": None, "printers": None},
        {"days": [5], "from": 0, "to": 24 * 60, "lower": 0,
         "faults": False, "off": True, "dark": False,
         "dests": ["d1", "d2"], "printers": ["voron", "@pushraker"]}]], rules)
    check("...and the rules read again are the same",
          st.dnd_rules(rules) == rules
          and [st.dnd_line(x) for x in rules] == lines(both))
    check("nothing said of whom: everything",
          text(NIGHT) == NIGHT + " to=* on=*")
    check("days as a range, a time without its zero, in any case",
          text("Mon-Fri 9:00-17:30 LOWER; sat-mon 08:00-09:00 off to=d1")
          == "mon,tue,wed,thu,fri 09:00-17:30 lower to=* on=*; "
             "mon,sat,sun 08:00-09:00 off to=d1 on=*")
    check("nothing sent: the other two aren't kept with it",
          text("sun 00:00-24:00 lower,faults,off")
          == "sun 00:00-24:00 off to=* on=*")
    bad = ["mon 25:00-07:00 off", "someday 10:00-11:00 off", "nonsense",
           "mon 10:00-11:00 quiet"]
    check("a line that can't be read does nothing, is told, and stays",
          st.dnd_rules(bad) == [] and st.dnd_unread(bad + [NIGHT]) == bad
          and st.dnd_clean(bad + [NIGHT]) == bad + [NIGHT + " to=* on=*"])
    check("no day ticked yet: kept, and never applies",
          text("none 22:00-07:00 lower")
          == "none 22:00-07:00 lower to=* on=*"
          and now("none 22:00-07:00 lower", at(2026, 12, 25, 23)) == {})
    check("more than the page adds stay and work", len(st.dnd_rules(
        ["mon 10:00-11:00 off"] * 30)) == 30 and st.DND_PAGE_MAX == 8)
    check("nothing, or something that isn't a list: none",
          [st.dnd_clean(x) for x in ("", None, 5, {"a": 1}, "off")]
          == [[]] * 5)


def test_who():
    print("Do not disturb: whom it applies to")
    noon = at(2026, 12, 26, 12)
    some = "sat 00:00-24:00 off to=d1 on=voron+@pushraker"
    check("its destination and its printer: both have to be ticked", [
        bool(now(some, noon, d, p)) for d, p in (
            ("d1", "voron"), ("d1", "@pushraker"), ("d1", "u1"),
            ("d2", "voron"))] == [True, True, False, False])
    check("all: one added later too",
          now("sat 00:00-24:00 off", noon, "new", "new") == {"off": True})
    check("several at once: the strictest", now(
        "sat 00:00-24:00 off to=d1; sat 00:00-24:00 lower,by2 on=voron; "
        "sat 00:00-24:00 lower,faults", noon, "d1", "voron")
        == {"off": True} and now(
        "sat 00:00-24:00 off to=d1; sat 00:00-24:00 lower,by2 on=voron; "
        "sat 00:00-24:00 lower,faults", noon, "d2", "voron")
        == {"lower": 2, "faults": 1})
    gone = st.dnd_only(["sat 00:00-24:00 off to=d1 on=voron"], dests={"d2"},
                       gone="voron")
    check("its last destination and printer removed: for nothing, never "
          "for everything", gone == ["sat 00:00-24:00 off to=- on=-"]
          and st.dnd_now(gone, noon) == {}
          and st.dnd_now(gone, noon, "d2", "u1") == {}, gone)
    check("one of two removed: the other stays", st.dnd_only(
        lines("sat 00:00-24:00 off to=d1+d2 on=voron+u1"), dests={"d2"},
        gone="voron") == ["sat 00:00-24:00 off to=d2 on=u1"])
    check("from a backup: by the ids here, one that isn't here left out",
          st.dnd_moved(lines("sat 00:00-24:00 off to=d1+d2 on=voron+"
                             "@pushraker; " + NIGHT), {"d1": "x7"},
                       {"u1": "u1"})
          == ["sat 00:00-24:00 off to=x7 on=@pushraker",
              NIGHT + " to=* on=*"])
    check("times each destination had of its own: once for each different "
          "one, with the destinations that had it", st.dnd_from_dests([
              {"id": "a", "do_not_disturb": f"{NIGHT}; {SATURDAY}"},
              {"id": "b"}, {"id": "c", "do_not_disturb": NIGHT},
              {"id": "e", "do_not_disturb": "nonsense"}])
          == [NIGHT + " to=a+c on=*", SATURDAY + " to=a on=*", "nonsense"])


def test_by_hand():
    print("Do not disturb: turned on by hand")
    fri = at(2026, 12, 25, 21, zone="Europe/Berlin")
    t = int(fri.timestamp())
    line = "now 8h faults to=d1 on=*"
    tail = " id=ab12 name=Movie %232 50%25"
    typed = line + f" until={t + 60}" + tail
    check("written and read the same", st.dnd_clean([
        typed, "now stay off to=* on=* until=on", "now 1.5h off to=* on=*",
        NIGHT + " to=* on=* paused id=x name=to=* on=*"]) == [
            typed, "now stay off to=* on=* until=on",
            "now 1.5h off to=* on=*",
            NIGHT + " to=* on=* paused id=x name=to=* on=*"])
    check("its name", st.dnd_rules([typed])[0]["name"] == "Movie #2 50%")
    check("a file: a # in the name isn't a comment there",
          st.plain(typed) == typed)

    def now_at(x, secs, *who):
        return st.dnd_now([x], at_moment(t + secs), *who)

    def at_moment(x):
        return datetime.datetime.fromtimestamp(x, fri.tzinfo)
    check("on until that second, for its destination", [
        now_at(typed, 59, "d1"), now_at(typed, 60, "d1"),
        now_at(typed, 0, "d2")] == [{"faults": True}, {}, {}])
    check("off: nothing; on without an end: always", [
        now_at(line, 0), now_at("now stay off until=on", 10 ** 8)]
        == [{}, {"off": True}])
    check("a schedule that is turned off: nothing",
          now_at("daily 00:00-24:00 off paused", 0) == {})
    out = st.dnd_switch([NIGHT, line], line, line, True, t)
    check("the switch: on for its hours, in its place", out == [
        NIGHT + " to=* on=*", line + f" until={t + 8 * 3600}"], out)
    check("...off again", st.dnd_switch(out, line, out[1], False, t)
          == [NIGHT + " to=* on=*", line])
    check("...one that isn't saved yet: goes first", st.dnd_switch(
        [NIGHT], "now stay off id=n", None, True, t)
        == ["now stay off to=* on=* until=on id=n", NIGHT + " to=* on=*"])
    check("...a schedule", st.dnd_switch(
        [NIGHT], NIGHT, NIGHT + " to=* on=*", False, t)
        == [NIGHT + " to=* on=* paused"])
    check("...what can't be read: refused",
          st.dnd_switch([NIGHT], "now", None, True, t) is None)
    on = "now 8h off to=* on=* until=%d id=a" % (t + 3600)
    check("a page's save: the switch stays as stored", [
        st.dnd_keep([x], [on], t) for x in (
            "now 8h faults id=a", "now 8h off until=on id=b")]
        == [["now 8h faults to=* on=* until=%d id=a" % (t + 3600)],
            ["now 8h off to=* on=* until=on id=b"]])
    check("...other hours while it is on: from when it was turned on", [
        st.dnd_keep([x], [on], t) for x in ("now 10h off id=a",
                                            "now stay off id=a")]
        == [["now 10h off to=* on=* until=%d id=a" % (t + 3 * 3600)],
            ["now stay off to=* on=* until=on id=a"]])
    check("...made a schedule: on", st.dnd_keep(
        [NIGHT + " id=a"], [on], t) == [NIGHT + " to=* on=* id=a"])
    check("from a backup: off", st.dnd_moved([on], {}, {})
          == ["now 8h off to=* on=* id=a"])
    check("until when: 05:00 in its time zone, wherever Pushraker runs",
          st.dnd_active([line + f" until={t + 8 * 3600}"], ["d1", "d2"],
                        {"u1": fri}) == {
              "dests": {"d1": {"time": "05:00", "day": None}},
              "printers": {"u1": {"time": "05:00", "day": None}}})
    check("...over a schedule that goes on: its end", st.dnd_active(
        [line + f" until={t + 8 * 3600}", "daily 04:00-09:00 off"], ["d1"],
        {"u1": fri})["dests"] == {"d1": {"time": "09:00", "day": None}})
    check("...no end", st.dnd_active(["now stay off until=on"], ["d1"],
                                     {"u1": fri})["dests"] == {"d1": {}})


def test_dark():
    print("Dark mode: the light isn't turned on for pictures")
    night = "mon,tue,wed,thu,fri,sat,sun 22:00-07:00 "
    check("alone, or with the first two; Send nothing replaces it", [text(night + x) for x in (
        "dark", "lower,by2,faults,dark", "off,dark")] == [
            night + x + " to=* on=*" for x in (
                "dark", "lower,by2,faults,dark", "off")])
    raw, late, noon = lines(night + "dark to=- on=u1"), at(
        2026, 12, 25, 23, 30), at(2026, 12, 25, 12)
    check("at its times, for its printer, whatever the destinations",
          [st.dnd_dark(raw, w, p) for w, p in (
              (late, "u1"), (noon, "u1"), (late, "hi"))]
          == [True, False, False])
    check("turned off: not", not st.dnd_dark(lines(
        night + "dark to=* on=* paused"), late, "u1"))
    check("another one that applies, without it: not", not st.dnd_dark(lines(
        night + "off to=* on=*"), late, "u1"))
    every = lines(night + "dark")
    check("no notification is held back, and no moon",
          st.dnd_now(every, late) == {} and st.dnd_active(
              every, ["d1"], {"u1": late}) == {"dests": {}, "printers": {}})


def test_until():
    print("Do not disturb: what it applies to now, and until when")
    fri = at(2026, 12, 25, 23)      # a Friday
    night = "daily 22:00-07:00 lower to=d1 on=voron"
    zones = {"voron": fri, "u1": fri}

    def active(text, zones=zones):
        return st.dnd_active(lines(text), ["d1", "d2"], zones)
    seven = {"time": "07:00", "day": None}
    check("its destination and its printer, no other", active(night) == {
        "dests": {"d1": seven}, "printers": {"voron": seven}}, active(night))
    check("not at noon", active(night, {"voron": at(2026, 12, 25, 12)})
          == {"dests": {}, "printers": {}})
    check("one begins as another ends: until the last", active(
        night + "; sat 06:00-10:30 faults to=d1 on=voron")["dests"]["d1"]
        == {"time": "10:30", "day": None})
    check("more than a day away: its day", active(
        "fri,sat,sun 00:00-24:00 off")["printers"]["u1"]
        == {"time": "00:00", "day": 0})
    check("without an end", active("daily 00:00-24:00 off")["dests"]
          == {"d1": {}, "d2": {}})
    check("each printer by its own time zone", active(
        "daily 22:00-07:00 off", {"voron": fri, "u1": at(
            2026, 12, 25, 21)}) == {
        "dests": {"d1": seven, "d2": seven}, "printers": {"voron": seven}})
    check("Pushraker's own only: the destinations, no printer", active(
        night.replace("voron", "@pushraker")) == {
            "dests": {"d1": seven}, "printers": {}})
    check("nothing for one that does nothing", active(
        "daily 22:00-07:00 to=d1; daily 22:00-07:00 off to=-; "
        "daily 22:00-07:00 off on=-") == {"dests": {}, "printers": {}})
    check("a year no calendar has, typed into the file: a line that can't "
          "be read, which does nothing", active(
              "now stay lower to=* on=* until=300000000000; " + night)
          == active(night) and st.dnd_unread(lines(
              "now stay lower to=* on=* until=300000000000")), "")
    # The same answer as what decides about a notification, at any minute
    texts = lines(f"{NIGHT}; {SATURDAY}; sun 08:00-08:00 lower; "
                  "wed 18:00-24:00 off")
    wrong = [n for n in range(0, 8 * 24 * 60, 7) for t in [
        at(2026, 12, 20) + datetime.timedelta(minutes=n)]
        if bool(st.dnd_now(texts, t)) != bool(st.dnd_end(
            texts, t, "d1", "voron"))]
    check("...it agrees with what holds notifications back", not wrong,
          wrong[:5])


def test_steps():
    print("Do not disturb: lowered by more than 1")
    rule = "fri 22:00-07:00 lower,by3,faults"
    tail = " to=* on=*"
    check("written and read the same", text(rule) == rule + tail
          and st.dnd_rules([rule])[0]["lower"] == 3, text(rule))
    check("saved before there were steps: by 1",
          st.dnd_rules([NIGHT])[0]["lower"] == 1)
    check("only 1 to 4; without lower it says nothing", [
        text(f"fri 22:00-07:00 {w}") for w in (
            "lower,by1", "lower,by0", "lower,by9", "by3,faults",
            "off,lower,by2")] == [f"fri 22:00-07:00 {w}{tail}" for w in (
                "lower", "lower", "lower,by4", "faults", "off")])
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
        got = now(both, at(*when))
        check(name, got == want, got)
    check("two rules at once: what both do, together",
          now("fri 20:00-23:00 lower; fri 22:00-23:30 faults",
                     at(2026, 12, 25, 22, 30)) == night)
    check("from and to the same: a whole day from then",
          now("fri 08:00-08:00 off", at(2026, 12, 26, 7, 59))
          == {"off": True}
          and now("fri 08:00-08:00 off", at(2026, 12, 26, 8, 0))
          == {} and now("fri 08:00-08:00 off",
                               at(2026, 12, 25, 7, 59)) == {})
    check("until midnight: 18:00-24:00 ends as Saturday starts",
          now("fri 18:00-24:00 off", at(2026, 12, 25, 23, 59))
          == {"off": True}
          and now("fri 18:00-24:00 off", at(2026, 12, 26, 0, 0))
          == {})
    # The clock changes. Berlin, 29 March 2026: 02:00 becomes 03:00;
    # 25 October 2026: 03:00 becomes 02:00 (02:30 comes twice)
    rule = "sat 22:00-07:00 off; sun 02:00-03:00 faults"
    berlin = "Europe/Berlin"
    check("the night the clock goes forward: until 07:00 on the clock",
          now(rule, at(2026, 3, 29, 6, 59, zone=berlin))
          == {"off": True}
          and now(rule, at(2026, 3, 29, 7, 0, zone=berlin)) == {})
    check("...an hour that isn't there that night does nothing wrong",
          now("sun 02:00-03:00 faults",
                     at(2026, 3, 29, 3, 0, zone=berlin)) == {}
          and now("sun 02:00-03:00 faults",
                         at(2026, 3, 29, 1, 59, zone=berlin)) == {})
    check("the night the clock goes back: 02:30 both times",
          [now("sun 02:00-03:00 faults",
                      at(2026, 10, 25, 2, 30, zone=berlin, fold=f))
           for f in (0, 1)] == [{"faults": True}] * 2)
    # ...and by the moment, as the component gets it: 00:30 UTC is 02:30
    # the first time, 01:30 UTC the second, 02:00 UTC is 03:00
    from zoneinfo import ZoneInfo
    utc = datetime.timezone.utc
    got = [now("sun 02:00-03:00 faults", datetime.datetime(
        2026, 10, 25, h, 30, tzinfo=utc).astimezone(ZoneInfo(berlin)))
        for h in (0, 1, 2)]
    check("...the same from the moment itself, and 03:30 is over",
          got == [{"faults": True}, {"faults": True}, {}], got)
    check("London, Sunday 29 March 2026, 01:00 becomes 02:00: a "
          "night rule holds until 07:00",
          now("sat 22:00-07:00 lower", at(
              2026, 3, 29, 6, 30, zone="Europe/London")) == {"lower": True}
          and now("sat 22:00-07:00 lower", at(
              2026, 3, 29, 7, 0, zone="Europe/London")) == {})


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
    yes = ["error", "warning", "shutdown", "power_loss", "driver_hot", "disk_full",
           "print_failure", "chamber_fault", "dryer_fault", "reconnected", "pushraker_error"]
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
    both = [NIGHT + " to=* on=*", SATURDAY + " to=n on=printer"]
    phone = dict(st.new_destination("ntfy", "n"), name="Phone",
                 server="https://ntfy.example.com")
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")
        s = st.defaults("U1")
        s["destinations"] = [phone, st.new_destination("email", "e")]
        store.save(s)
        first = [x for x in store.load()["do_not_disturb"]]
        check("a new install: one that is there already, turned off: only "
              "faults and errors, for 8 hours", first == [
                  "now 8h faults to=* on=* id=first "
                  "name=Do not disturb for 8 hours"]
              and not any(st._dnd_on(r, datetime.datetime.now())
                          for r in st.dnd_rules(first)), first)
        store.save(dict(s, do_not_disturb=[]))
        check("...deleted: it doesn't come back",
              store.load()["do_not_disturb"] == [])
        os.remove(store.settings_path)
        store.look_again()
        check("...nor is it missing in a file from before it",
              store.load()["do_not_disturb"] == first)
        s["do_not_disturb"] = both
        store.save(s)
        with open(store.settings_path, encoding="utf-8") as f:
            had = f.read()
        check("a section of its own", "\n[pushraker do_not_disturb]\n" in had
              and f"\n1: {both[0]}\n2: {both[1]}\n" in had, had[-900:])
        check("...read again", store.load()["do_not_disturb"] == both)
        with open(store.settings_path, "w", encoding="utf-8") as f:
            f.write(had.replace("2: ", "2: oops   # mine\nweekend: "))
        store.look_again()
        s = store.load()
        check("typed by hand: any names, comments, a line that can't be "
              "read is kept", s["do_not_disturb"]
              == [both[0], "oops", both[1]], s["do_not_disturb"])
        store.save(s)
        check("...also after the next save",
              store.load()["do_not_disturb"] == s["do_not_disturb"])
        # From when each destination had its own
        with open(store.settings_path, "w", encoding="utf-8") as f:
            f.write(had[:had.index("[pushraker do_not_disturb]")].replace(
                "name: Phone\n", f"name: Phone\ndo_not_disturb: {NIGHT}; "
                f"{SATURDAY}\n") + st.FILE_END + "\n")
        store.look_again()
        want = [NIGHT + " to=n on=*", SATURDAY + " to=n on=*"]
        s = store.load()
        check("a destination's own, from before: taken over",
              s["do_not_disturb"] == want
              and not any("do_not_disturb" in x for x in s["destinations"]),
              s["do_not_disturb"])
        store.save(s)
        check("...and once", store.load()["do_not_disturb"] == want)
        s["do_not_disturb"] = both
        # A destination removed on the page
        got = st.validate({"destinations": [
            {"id": "e", "type": "email", "name": "Email"}]}, s)
        check("its destination removed: out of the list, not for all",
              got["do_not_disturb"] == [
                  both[0], SATURDAY + " to=- on=printer"],
              got["do_not_disturb"])
        got = st.validate({"name": "X"}, s)
        check("a save that says nothing about it: as stored",
              got["do_not_disturb"] == both)
    with tempfile.TemporaryDirectory() as d:
        shared = st.DestinationStore(d)
        shared.save([phone], quiet=both)
        check("standalone: with the destinations every printer shares",
              shared.load_all()[1] == both)
        shared.save(shared.load())
        check("...kept by a save that doesn't say",
              shared.load_all()[1] == both)
        shared.printer_gone("printer")
        check("...a printer removed", shared.load_all()[1]
              == [both[0], SATURDAY + " to=n on=-"])
        shared.save([], forget=True)
        check("...a reset of the destinations: as in a new install",
              shared.load_all() == ([], first))
    file = st.backup_file(
        [st.backup_printer(s, "1", "U1", list(st.BACKUP_PARTS))],
        st.backup_destinations(s), "1", "", quiet={
            "times": both, "printers": {"printer": "U1"}})
    check("in a backup, with the destinations and not as a printer's",
          file["do_not_disturb"] == {"times": both,
                                     "printers": {"printer": "U1"}}
          and "do_not_disturb" not in file["printers"][0]["settings"], file)
    check("...read", st.backup_read(file)["do_not_disturb"]
          == file["do_not_disturb"])
    check("...without the destinations: nothing about it",
          "do_not_disturb" not in st.backup_file(
              file["printers"], None, "1", "", quiet=file["do_not_disturb"]))
    old = dict(file)
    del old["do_not_disturb"]
    old["destinations"] = [dict(x, do_not_disturb=NIGHT)
                           for x in file["destinations"]]
    got = st.backup_read(old)
    check("a backup from when each destination had its own",
          got["do_not_disturb"] == {"times": [NIGHT + " to=n+e on=*"],
                                    "printers": {}}
          and "do_not_disturb" not in got["destinations"][0], got)
    out, _, _ = st.reset(s, st.defaults("U1"), ["destinations"])
    check("Reset, Destinations: as in a new install",
          out["destinations"] == [] and out["do_not_disturb"] == first)
    out, _, _ = st.reset(s, st.defaults("U1"), ["general"])
    check("...a printer's General: as it is",
          out["do_not_disturb"] == s["do_not_disturb"])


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
    s["do_not_disturb"] = st.dnd_from_dests(s["destinations"])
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
    await parts.pause(0.3)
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


async def test_own():
    print("Do not disturb: a printer's, and Pushraker's own notifications")
    tp.reset_world()
    log = []
    server, c = quiet_component({}, ("paused", "pushraker_error"), log,
                                at(2026, 12, 25, 12))
    for on, want in (("printer", ["pushraker_error"]),
                     ("@pushraker", ["paused"]), ("another", [
                         "paused", "pushraker_error"]), ("*", []),
                     ("-", ["paused", "pushraker_error"])):
        c.settings["do_not_disturb"] = [f"fri 00:00-24:00 off to=* on={on}"]
        got = []
        for rid in ("paused", "pushraker_error"):
            log.clear()
            await c._send(rid, "T", "x")
            got += [rid] if log else []
        check(f"on={on}: sent: {', '.join(want) or 'nothing'}", got == want,
              got)
    c.printer_key = "voron"
    c.settings["do_not_disturb"] = ["fri 00:00-24:00 off to=a on=voron"]
    log.clear()
    await c._send("paused", "T", "x")
    check("standalone: by the printer's id, and only its destination",
          sorted(e["channel"] for e in log) == ["B", "Mail"], log)


async def test_values():
    print("Do not disturb: in a template and a condition")
    tp.reset_world()
    log = []
    night, noon = at(2026, 12, 25, 23), at(2026, 12, 25, 12)
    server, c = quiet_component({}, ("paused", "pushraker_error",
                                     "custom_hot"), log, night)
    both = ("{{ pushraker.do_not_disturb.active }}|"
            "{{ pushraker.do_not_disturb.destinations|join(',') }}|"
            "{{ 'A' in pushraker.do_not_disturb.destinations }}")

    async def r(text, **event):
        return pn.jj.render(text, await c._template_context(
            [text], False, event))
    check("no times: no, nobody", await r(both) == "no||no", await r(both))
    c.settings["do_not_disturb"] = [
        "daily 22:00-07:00 lower to=a on=printer",
        "daily 22:00-07:00 off to=b+mail on=@pushraker",
        "daily 11:00-13:00 off to=b on=*"]
    check("a printer's: its own times, only a lower priority too",
          await r(both) == "yes|A|yes", await r(both))
    check("a System notification: Pushraker's", await r(
        both, _key="pushraker_error") == "yes|B,Mail|no",
        await r(both, _key="pushraker_error"))
    c._dnd_at = lambda event: noon
    check("at noon", await r(both) == "yes|B|no", await r(both))
    c._dnd_at = lambda event: at(2026, 12, 25, 15)
    check("in the afternoon: no", await r(both) == "no||no", await r(both))
    del c._dnd_at
    # (the moment it is about, in the printer's time zone, as for sending)
    c.tz = datetime.timezone(datetime.timedelta(hours=9))
    moment = datetime.datetime(2026, 12, 25, 14, tzinfo=datetime.timezone.utc)
    check("by the printer's time zone, at the notification's moment",
          await r(both, _at=moment.timestamp()) == "yes|A|yes")
    c.settings["custom"] = [dict(
        st.CUSTOM_DEFAULT, name="hot",
        when='not pushraker.do_not_disturb.active')]
    c._dnd_at = lambda event: night
    text = "{{ (not pushraker.do_not_disturb.active)|string }}"
    quiet = await r(text)
    c._dnd_at = lambda event: at(2026, 12, 25, 15)
    check("in a condition: true once it is over",
          (quiet, await r(text)) == ("False", "True"), quiet)

    # The editor's preview, and what its Objects list offers
    c._dnd_at = lambda event: night
    seen = [(await c._ep_preview(Request("POST", {
        "key": k, "title": "T", "contents": both})))["text"]
        for k in ("paused", "pushraker_error")]
    check("the preview: as it is now, for each notification",
          seen == ["yes|A|yes", "yes|B,Mail|no"], seen)
    tree = json.dumps(c._pushraker_tree())
    check("in the Objects list, both", all(
        f'"pushraker.do_not_disturb.{x}"' in tree
        for x in ("active", "destinations")))

    # The documentation's example, word for word
    with open(os.path.join(HERE, "..", "docs", "templates.md"),
              encoding="utf-8") as f:
        example = f.read().split(
            "**Another destination while one is quiet.**")[1].split(
                "```jinja\n")[1].split("```")[0]
    c.settings["templates"]["paused"] = {
        "title": "T", "contents": example.replace("Phone", "A").replace(
            "Email", "Mail") + "text"}
    c.settings["do_not_disturb"] = ["daily 22:00-07:00 lower to=a"]

    async def goes(when, ticked="AB"):
        row = [d for d in rows if d.name[0] in ticked]
        c.rows["paused"] = ("none", row)
        c._dnd_at = lambda event: when
        log.clear()
        await c._send("paused", "Paused", "x")
        return sorted(e["channel"] for e in log), [e["body"] for e in log]
    rows = c.rows["paused"][1]
    got = [await goes(w, t) for w in (night, noon) for t in ("AM", "ABM")]
    check("the example in docs/templates.md: Mail while A is quiet, else A, "
          "with others ticked or not", [x for x, _ in got]
          == [["Mail"], ["Mail"], ["A"], ["A"]]
          and all("text" in b[0] and "{%" not in b[0] for _, b in got),
          [x for x, _ in got])
    check("...one that isn't ticked is never sent to",
          (await goes(night, "A"))[0] == [])
    c.settings["do_not_disturb"] = ["daily 22:00-07:00 off"]
    check("...nor one that is quiet itself", (await goes(night))[0] == [])


async def test_clock_at_boot():
    print("Do not disturb: after a power cut, before the clock is set")
    for what, first, then, want in (
            ("off at 5:50, on at 7:30", (5, 50), (7, 30), True),
            ("off at 21:30, on at 2:00", (21, 30), (26, 0), False)):
        tp.reset_world()
        log = []
        server, c = quiet_component({"A": "daily 22:00-07:00 off"},
                                    ("power_loss",), log, None)
        del c.__dict__["_dnd_at"]
        c.rows["power_loss"] = ("none", c.rows["power_loss"][1][:1])
        begin = at(2026, 12, 25, 0).timestamp()
        clock = [begin + first[0] * 3600 + first[1] * 60 - time.monotonic()]
        real = time.time
        time.time = lambda: clock[0] + time.monotonic()
        is_set = [False]
        c._boot_clock = types.SimpleNamespace(known=lambda: is_set[0])
        try:
            t = asyncio.ensure_future(c._send("power_loss", "Back", "x"))
            await parts.pause(.5)
            check(f"{what}: it waits", not log and not t.done(), log)
            clock[0] += (then[0] - first[0]) * 3600 + \
                (then[1] - first[1]) * 60
            is_set[0] = True
            await t
        finally:
            time.time = real
        check(f"...{'sent' if want else 'held back'}, by the right time",
              bool(log) == want, log)
    tp.reset_world()
    log = []
    server, c = quiet_component({"A": "daily 22:00-07:00 off"},
                                ("filament_low",), log, None)
    del c.__dict__["_dnd_at"]
    c._boot_clock = types.SimpleNamespace(known=lambda: is_set[0])
    is_set = [False]
    t = asyncio.ensure_future(
        c._send_parts("filament_low", [("Spool low", "x", [])]))
    await parts.pause(.5)
    check("a notification sent in parts waits too", not t.done(), log)
    is_set[0] = True
    await t
    tp.reset_world()
    log = []
    server, c = quiet_component({"A": "daily 22:00-07:00 off paused"},
                                ("error",), log, None)
    del c.__dict__["_dnd_at"]
    c._boot_clock = types.SimpleNamespace(known=lambda: False)
    await asyncio.wait_for(c._send("error", "Error", "x"), 5)
    check("only one that is turned off: at once", bool(log), log)
    tp.reset_world()
    log = []
    server, c = quiet_component({"A": "daily 22:00-07:00 faults"},
                                ("error",), log, None)
    del c.__dict__["_dnd_at"]
    c._boot_clock = types.SimpleNamespace(known=lambda: False)
    await asyncio.wait_for(c._send("error", "Error", "x"), 5)
    check("a fault that is let through at any time: at once", bool(log), log)


async def test_update_found_at_night():
    print("Do not disturb: an update that is always found during it")
    su = tp.pn.selfupdate
    was = su.AUTO_EVERY, su.HELD_EVERY, su.auto
    su.AUTO_EVERY, su.HELD_EVERY, su.auto = .8, .05, True
    try:
        looked, held = [], {"A", "B"}

        async def tell(look):
            looked.append((look, sorted(held)))
        t = asyncio.ensure_future(su.day(tell, lambda: set(held)))
        await asyncio.sleep(.2)
        check("held back: not asked again while it is on",
              looked == [(True, ["A", "B"])], looked)
        held.discard("A")
        await asyncio.sleep(.15)
        held.clear()
        await t
        check("...told as each destination's is over, with no new check",
              looked[1:] == [(False, ["B"]), (False, [])], looked)
    finally:
        su.AUTO_EVERY, su.HELD_EVERY, su.auto = was
    _s, c = quiet_component({"A": "daily 22:00-07:00 off"},
                            ("pushraker_update",), [],
                            at(2026, 12, 25, 23))
    check("whose Do not disturb holds an update now", c.updates_held()
          == {"A"}, c.updates_held())
    c._dnd_at = lambda event: at(2026, 12, 26, 9)
    check("...and in the morning", not c.updates_held(), c.updates_held())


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
    got = await c._ep_do_not_disturb(Request("POST", {
        "times": st.dnd_from_dests(dests)}))
    check("saved", got == {"times": [always + " to=n+p+e on=*"]}
          and c.store.load()["do_not_disturb"] == got["times"]
          and len(c.store.load()["destinations"]) == 4, got)

    def prio(rid, template=None):
        own = c.rows[rid][1]
        moved = c._at_priority(rid, own, template) if template else own
        out, held_back = c._quieted(rid, own, moved, template, "", None,
                                    None, None)
        got = {}
        for x in out:
            url = x.ap[0].url if len(x.ap) else ""
            got[x.name] = (url.split("priority=")[1].split("&")[0]
                           if "priority=" in url else "", x.quiet)
        return got, held_back
    got, none = prio("paused")
    check("default: ntfy at low, Pushover at low (-1); the destination "
          "without a rule and email as they were",
          (got["Phone"][0], got["Pushover"][0], got["Other"][0],
           got["Mail"][0]) == ("low", "-1", "default", "")
          and not none,
          got)
    check("...the history's log will say so",
          got["Phone"][1] == "Do not disturb: priority default lowered "
          "to low" and got["Other"][1] == "" and got["Mail"][1] == "",
          got)
    got, _ = prio("error")
    check("max: ntfy at high, Pushover at normal (max and high are the "
          "same there)", (got["Phone"][0], got["Pushover"][0],
                          got["Other"][0]) == ("high", "0", "max"),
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
          (got["Phone"][0], got["Pushover"][0]) == ("min", "-2")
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
    real = pn.sending.Services
    pn.sending.Services = Ap
    try:
        always = "mon,tue,wed,thu,fri,sat,sun 00:00-24:00 "
        res = await c._ep_test(Request("POST", {
            "name": "U1", "do_not_disturb": [
                always + "off to=n", always + "lower,faults to=o",
                always + "off to=q on=@pushraker"], "destinations": [
                dict(st.new_destination("ntfy", "n"), name="Phone",
                     server="https://ntfy.example.com"),
                dict(st.new_destination("ntfy", "o"), name="Other",
                     server="https://ntfy.example.com"),
                dict(st.new_destination("ntfy", "q"), name="Free",
                     server="https://ntfy.example.com")],
            "dest_channels": {"n": "one", "o": "two", "q": "three"}}))
    finally:
        pn.sending.Services = real
    lines = res.get("lines") or []
    check("sent to every destination, disabled now or not, at max "
          "priority", len(sent) == 3 and all("priority=max" in u
                                             for u in sent) and res["ok"],
          (sent, lines))
    said = [ln for ln in lines if "Do not disturb" in ln]
    check("...and the window says where Do not disturb would apply now, "
          "and what it does", said == [
              "Do not disturb applies to Phone now (nothing is sent). "
              "The test is sent anyway.",
              "Do not disturb applies to Other now (priority lowered by 1, "
              "only faults and errors). The test is sent anyway."], lines)
    # A set of times that only has Dark mode has nothing to wait for
    c.settings = dict(c.settings or {}, do_not_disturb=[always + "dark"])
    c._boot_clock = types.SimpleNamespace(known=lambda: False)
    try:
        await asyncio.wait_for(c._right_time({"_at": 0.}, 0.), .3)
        waited = False
    except asyncio.TimeoutError:
        waited = True
    check("the clock not set yet: Dark mode alone holds no notification up",
          not waited)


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
