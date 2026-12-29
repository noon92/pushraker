#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Mute this print and Mute error codes (pushraker.mute). On
test_pushraker.py's stand-in Moonraker.

  python3 tests/test_mute.py
"""

import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
webhook = tp.pn.cfgmod.webhook

pn = tp.pn
st = pn.cfgmod
mm = pn.mutemod
JobEvent = tp.JobEvent
Request = tp.WebRequest
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:500]}")


async def refused(coro):
    try:
        await coro
        return ""
    except Exception as e:
        return f"{getattr(e, 'status_code', '')} {type(e).__name__}: {e}"


def forget():
    """No mute kept from the test before."""
    path = os.path.join(tp.WORK, "data", "pushraker", "mute.json")
    if os.path.exists(path):
        os.remove(path)
    return path


ROWS = ("started", "paused", "resumed", "progress_50", "complete",
        "cancelled", "bed_cooled", "error", "warning", "shutdown",
        "driver_hot", "macro_default", "custom_mine", "filament_change")


async def until(cond, wait=8.):
    """Waits for it as long as a busy computer needs (or wait seconds)."""
    end = time.monotonic() + wait
    while not cond() and time.monotonic() < end:
        await asyncio.sleep(0.02)


def titles(log):
    return [e["title"].split(" ", 1)[1] for e in log]


def history(c):
    return [(e["rid"], e.get("why"), e.get("code"), len(e["sends"]))
            for e in sorted(c.history.entries(), key=lambda e: e["id"])]


def test_codes():
    print("Error codes, as they are typed")
    key = mm.code_key
    check("one Bambu Lab code in every way it is shown",
          len({key(x) for x in (
              "HMS_0300_0100_0001_0007", "0300-0100-0001-0007",
              "[0300 0100 0001 0007]", "hms_0300_0100_0001_0007",
              "0300010000010007")}) == 1)
    check("a print error's, with either sign",
          key("0300_400C") == key("0300-400c") == "0300400C")
    bambu = r"[0-9A-F]{16}|[0-9A-F]{8}"
    good, bad = mm.parse_codes(
        "HMS_0300_0100_0001_0007, 0300 400c,,0300-0100-0001-0007", bambu)
    check("kept tidy, each once", good == ["0300-0100-0001-0007",
                                           "0300-400C"] and not bad,
          (good, bad))
    good, bad = mm.parse_codes("0300-400C, Nozzle clogged, 12", bambu)
    check("what isn't a code is named", bad == ["Nozzle clogged", "12"]
          and good == ["0300-400C"], (good, bad))
    u1 = r"\d{16}|\d{12}"
    good, bad = mm.parse_codes("0002-0532-0000-0002, 0523-0000-0001", u1)
    check("a Snapmaker U1's, with or without its level",
          good == ["0002-0532-0000-0002", "0523-0000-0001"] and not bad,
          (good, bad))
    check("...a Bambu Lab code isn't one of its codes",
          mm.parse_codes("0300-400C", u1)[1] == ["0300-400C"])
    keys = mm.code_keys("0002-0532-0000-0002, 0523-0000-0001, 0300-400C")
    check("a fault's code is found among them",
          mm.code_muted(keys, "0002-0532-0000-0002")
          and mm.code_muted(keys, "0003-0523-0000-0001")
          and mm.code_muted(keys, "0300_400C")
          and not mm.code_muted(keys, "0002-0532-0000-0003")
          and not mm.code_muted(set(), "0002-0532-0000-0002"))
    check("a printer without a pattern: anything with a digit",
          mm.parse_codes("E004, abc, x1", "") == (["E004"], ["abc", "x1"]),
          mm.parse_codes("E004, abc, x1", ""))


def test_setting():
    print("Mute error codes, the setting")
    s = st.defaults()
    env = st.Env(fault_codes={"example": "HMS_0300_0100_0001_0007",
                              "pattern": r"[0-9A-F]{16}|[0-9A-F]{8}"})
    check("nothing muted to start with", s["mute_codes"] == "")
    v = st.validate({"mute_codes": "HMS_0300_0100_0001_0007,0300_400c"},
                    s, env)
    check("saved tidy", v["mute_codes"] == "0300-0100-0001-0007, 0300-400C",
          v["mute_codes"])
    try:
        st.validate({"mute_codes": "0300-400C, clog"}, s, env)
        check("what isn't a code refuses the save", False)
    except st.ConfigError as e:
        check("what isn't a code refuses the save, naming it and the box",
              "clog" in str(e) and "HMS_0300_0100_0001_0007" in str(e)
              and getattr(e, "field", "") == "mute_codes",
              (str(e), getattr(e, "field", None)))
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "Printer")
        store.save(v)
        with open(store.settings_path, encoding="utf-8") as f:
            text = f.read()
        check("in pushraker.conf, and read back",
              "mute_codes: 0300-0100-0001-0007, 0300-400C" in text
              and store.load()["mute_codes"] == v["mute_codes"], text[:600])
        store.save(st.validate({"mute_codes": ""}, v, env))
        with open(store.settings_path, encoding="utf-8") as f:
            text = f.read()
        check("at its default: a comment",
              re.search(r"(?m)^# mute_codes:", text) is not None, text[:600])
    short = st.Env(fault_codes={"example": "123", "pattern": "[0-9]{3,4}"})
    had = st.usable(dict(s, mute_codes="123, 456"), short)[0]
    out, fixes, why = st.usable(had, st.Env(known=False))
    check("a printer whose codes are short, its harness not here yet: the "
          "muted codes stay", out["mute_codes"] == "123, 456" and not fixes
          and not why, (out["mute_codes"], fixes, why))
    check("...also in a save meanwhile", st.validate(
        {"console": "none"}, had, st.Env(known=False))["mute_codes"]
        == "123, 456")
    view = st.public_view(v, env, False, "1")
    check("the page is told this printer's faults have codes",
          view["meta"]["fault_code"] == "HMS_0300_0100_0001_0007"
          and view["mute_codes"] == v["mute_codes"])
    check("...and one whose faults have none isn't",
          st.public_view(s, st.Env(), False, "1")["meta"]["fault_code"]
          == "")


def test_button():
    print("Mute this print, as a button")
    s = st.defaults()
    env = st.Env(mute_url="http://host:7130/p/u1/server/pushraker/mute_print")
    check("a choice for a notification's buttons",
          st.clean_note_buttons("ui,mute,") == "ui,mute,"
          and st.note_button_named(s, "Mute") == "mute")
    s["templates"] = {"started": {"buttons": ",,mute"}}
    items = st.button_items(s, "started", env)
    check("its page is what it opens",
          ("mute", "Mute this print", env.mute_url) in items, items)
    check("no button where Pushraker's address isn't known",
          not any(k == "mute" for k, _t, _u in
                  st.button_items(s, "started", st.Env())))
    url = "ntfy://host/topic?actions=" + st.quote(
        st.ntfy_actions(items), safe="")
    new = st.swap_address(url, env.mute_url, env.mute_url + "?k=" + "a" * 32)
    check("the running print's key is put into the address sent",
          st.quote("mute_print?k=" + "a" * 32, safe="") in new, new)


def hook_fields(*a):
    return json.loads(webhook.unpack(
        st.webhook_url(*a).partition("&fields=")[2]))


def test_page():
    print("The page a Mute this print button opens")
    key = "0123456789abcdef" * 2
    page = mm.page("U1 <b>", "Benchy</script>", key, False)
    check("one button, the faults said, nothing from the names run",
          'id="go"' in page and "Faults still arrive" in page
          and "<b>" not in page.split("<style>")[0] + page.split(
              "</style>")[1].split("<script>")[0]
          and "</script>" not in page.split("<script>")[1].split(
              "})();")[0], page[-900:])
    check("it posts: the link alone never mutes",
          "method: 'POST'" in page and "mute_press" in page)
    over = mm.page_over()
    check("a link whose print has ended: nothing to press, no names",
          'id="go"' not in over and "<script" not in over
          and "This print has ended" in over, over[-300:])


async def test_mute_print():
    print("Mute this print")
    tp.reset_world()
    path = forget()
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make({}, {r: [("ntfy", ntfy, False)] for r in ROWS})
    events = server.handlers["job_state:state_changed"]
    await tp.start_job(server)
    await until(lambda: log and c._mute)
    check("a print starts unmuted", titles(log) == ["U1 print started"]
          and c._mute and not c._mute["muted"], titles(log))
    key = c._mute["key"]
    check("...with a key of its own, kept in a file",
          mm.RX_KEY.fullmatch(key) and mm.load(path)["key"] == key)
    log.clear()
    check("muted", c._mute_set(True) and c._mute_view()["muted"]
          and mm.load(path)["muted"])
    tp.STATE["print_stats"] = tp.ps("paused")
    await events(JobEvent.PAUSED, {}, tp.STATE["print_stats"])
    # (one over within moments isn't told at all: a timelapse's)
    await parts.pause(4.5)
    tp.STATE["print_stats"] = tp.ps("printing")
    await events(JobEvent.RESUMED, {}, tp.STATE["print_stats"])
    await c._send("progress_50", "U1 50%", "half")
    await c._send("progress_50", "U1 50%", "half")
    await c._send("custom_mine", "Mine", "x")
    await c._send("macro_default", "From G-code", "x",
                  event={"source": "G-code"})
    await c._send_parts("filament_change", [("U1 loaded", "PLA", [{}])])
    await parts.pause(4.5)
    check("nothing more about the print is sent", titles(log) == [],
          titles(log))
    ex = {"level": 2, "id": 532, "index": 0, "code": 2,
          "message": "noodle"}
    await server.handlers["snapmaker:exception_notification"](ex)
    await c._send("driver_hot", "U1 driver hot", "x")
    await c._send("macro_default", "From a webhook", "x",
                  event={"source": "ha", "webhook": True})
    await parts.pause(0.6)
    check("faults still arrive, and another program's notification",
          len(log) == 3 and sum("0002-0532-0000-0002" in e["body"]
                                for e in log) == 1, titles(log))
    hist = history(c)
    check("Notification history says why each kind wasn't sent, once",
          sorted(h for h in hist if h[1] == "mute") == sorted(
              (r, "mute", None, 0) for r in (
                  "paused", "resumed", "progress_50", "custom_mine",
                  "macro_default", "filament_change")), hist)
    check("...and a coded fault's entry has its code",
          ("error", None, "0002-0532-0000-0002", 1) in hist, hist)

    # A restart in the middle of it
    log.clear()
    server2, c2 = tp.make({}, {r: [("ntfy", ntfy, False)] for r in ROWS})
    tp.STATE["print_stats"] = tp.ps("printing", total_duration=5.)
    await server2.handlers["server:klippy_ready"]()
    check("the mute survives a restart", c2._mute and c2._mute["muted"]
          and c2._mute["key"] == key, c2._mute)
    events = server2.handlers["job_state:state_changed"]
    await c2._send("progress_50", "U1 50%", "half")
    # Its end
    await server2.remote["pushraker"](event="complete")
    tp.STATE["print_stats"] = tp.ps("complete")
    await events(JobEvent.COMPLETE, {}, tp.STATE["print_stats"])
    await c2._send("bed_cooled", "U1 bed cooled", "x")
    await parts.pause(0.6)
    check("its own end isn't told either", titles(log) == [], titles(log))
    check("...and its link is good for nothing more",
          c2._mute_for(key) is None and not c2._mute_view()["printing"])
    await c2._send("filament_change", "U1 loaded", "PLA")
    await parts.pause(0.2)
    check("what happens after the print is told again",
          len(log) == 1 and "filament" in log[0]["title"], titles(log))
    # The next print
    log.clear()
    await tp.start_job(server2)
    tp.STATE["print_stats"] = tp.ps("paused")
    await events(JobEvent.PAUSED, {}, tp.STATE["print_stats"])
    await parts.pause(4.5)
    check("the next print isn't muted, and has another key",
          titles(log)[:1] == ["U1 print started"]
          and "U1 print paused" in titles(log)
          and not c2._mute["muted"] and c2._mute["key"] != key,
          (titles(log), c2._mute))

    # The same file printed again while Pushraker was off
    c2._mute_set(True)
    server3, c3 = tp.make({}, {r: [("ntfy", ntfy, False)] for r in ROWS})
    tp.STATE["print_stats"] = tp.ps("printing", total_duration=5.)
    c3._print["start"] -= 7200
    await server3.handlers["server:klippy_ready"]()
    check("another print of the same file isn't the muted one",
          not c3._mute["muted"] and c3._mute["key"] != c2._mute["key"],
          c3._mute)
    forget()


def test_stop_button():
    print("Stop reminding, as a button")
    s = st.defaults()
    env = st.Env(mute_url="http://host:7130/p/u1/server/pushraker/mute_print")
    s["templates"] = {"paused": {"buttons": "ui,mute,stop"}}
    items = {k: (t, u) for k, t, u in st.button_items(s, "paused", env)}
    base = "http://host:7130/p/u1/server/pushraker/"
    check("it opens its own page", items.get("stop") == (
        "Stop reminding", base + "stop_reminding"), items)
    slots = {"slots": [{"kind": "stop"}, {"kind": "camera"},
                       {"kind": "none"}], "fault": {"kind": "none"},
             "custom": []}
    try:
        st.validate({"buttons": slots}, st.defaults(), env)
        check("not for every notification (Buttons/links)", False)
    except st.ConfigError:
        check("not for every notification (Buttons/links)", True)
    s["webhook_url"] = "http://ha/hook"
    check("not a webhook's field", "stop_reminding" not in str(
        hook_fields(s, "paused", env)))
    over = mm.page_over("stop")
    check("reminders that are over: nothing to press",
          'id="go"' not in over and "reminders are over" in over)


def test_third():
    print("The third button, unless chosen")
    s = st.defaults()
    env = st.Env(mute_url="http://host:7130/p/u1/server/pushraker/mute_print",
                 spoolman_url="http://sp:7912")
    env.error_index_url = "http://maker/errors"

    def third(rid, live=("mute",), s=s, env=env):
        x = st.button_slots(s, rid, env, None, live)[2]
        return x and x[0]
    during = ("started", "paused", "resumed", "upcoming_pause",
              "layer_started", "first_layer", "progress", "progress_50",
              "status_report", "preprint_done", "chamber_waiting",
              "macro_default", "custom_mine")
    spools = ("filament_low", "filament_short", "spool_switch",
              "slot_empty")
    check("while a print runs: Mute this print", all(
        third(r) == "mute" for r in during),
        [r for r in during if third(r) != "mute"])
    check("about how much filament there is: Spoolman, where there is one",
          all(third(r) == "spoolman" for r in spools)
          and all(third(r, env=st.Env(mute_url=env.mute_url)) == "mute"
                  for r in spools), [third(r) for r in spools])
    apart = ("complete", "cancelled", "bed_cooled", "maintenance", "updates",
             "dryer_done", "driver_hot", "chamber_fault", "mmu_humid",
             "printer_on", "filament_change")
    check("its end, faults, and what isn't the print's: Spoolman", all(
        third(r) == "spoolman" for r in apart),
        [r for r in apart if third(r) != "spoolman"])
    check("nothing prints: Spoolman", all(
        third(r, ()) == "spoolman" for r in during))
    check("an error: the maker's page", third("error") == "error")
    check("Pushraker's address isn't known: Spoolman",
          third("started", env=st.Env(spoolman_url="http://sp:7912"))
          == "spoolman")
    rem = dict(s, templates={"paused": {"remind": 10}})
    check("repeated: Stop reminding; its last time: Mute this print",
          third("paused", ("mute", "stop"), rem) == "stop"
          and third("paused", ("mute",), rem) == "mute"
          and third("paused", ("mute", "stop")) == "mute")
    own = dict(s, templates={"started": {"buttons": ",,spoolman"},
                             "paused": {"buttons": "mute,,"}})
    check("chosen: that one", third("started", s=own) == "spoolman")
    check("...on another button already: not twice",
          third("paused", s=own) == "spoolman")
    tab = dict(s, buttons=dict(s.get("buttons") or st.DEFAULT_BUTTONS,
                               slots=[{"kind": "ui"}, {"kind": "camera"},
                                      {"kind": "spoolman"}]))
    check("...on the Buttons/links tab too", third("started", s=tab)
          == "spoolman")
    s["webhook_url"] = "http://ha/hook"
    check("a webhook keeps its spoolman field", "spoolman" in
          hook_fields(s, "started", env))


async def test_power_loss():
    print("Mute this print over a power loss, and an answer that is lost")
    for muted in (True, False):
        tp.reset_world()
        forget()
        log = []
        ntfy = tp.FakeService(log, "ntfy")
        rows = {r: [("ntfy", ntfy, False)] for r in ROWS}
        server, c = tp.make({}, rows)
        await tp.start_job(server)
        await parts.pause(0.3)
        key = c._mute["key"]
        c._mute_set(muted)
        await c.close()
        log.clear()
        # The printer comes back with nothing printing; then the U1 goes
        # on with the print, as a new job part-way into the file
        server, c = tp.make({}, rows)
        tp.STATE["print_stats"] = tp.ps("standby", "")
        await server.handlers["server:klippy_ready"]()
        check("nothing prints now: the link is good for nothing",
              c._mute_for(key) is None)
        c.printer.power_loss_env_paths = ["/nonexistent"]
        tp.STATE["print_stats"] = tp.ps("printing", print_duration=4000)
        tp.STATE["virtual_sdcard"] = {"file_position": 6000,
                                      "progress": 0.5}
        await server.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, tp.STATE["print_stats"])
        await parts.pause(0.3)
        await c._send("progress_50", "U1 50%", "half")
        await parts.pause(0.2)
        check("resumed after a power loss: " + (
            "still muted, the same link" if muted else
            "not muted, the same link"),
            c._mute["key"] == key and c._mute_for(key) is not None
            and bool(log) is not muted, (titles(log), c._mute))
        # The next print is another one
        await server.handlers["job_state:state_changed"](
            JobEvent.COMPLETE, {}, tp.ps("complete"))
        tp.STATE["print_stats"] = tp.ps("printing", print_duration=4000)
        await server.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, tp.STATE["print_stats"])
        check("...once its end was seen, nothing goes on with it",
              c._mute["key"] != key and not c._mute["muted"], c._mute)
        # Moonraker restarts, and Klipper's first answer doesn't come
        c._mute_set(True)
        key = c._mute["key"]
        await c.close()
        server, c = tp.make({}, rows)
        c._onemsg_load()
        c._onemsgs.append({"file": "Benchy.gcode", "print": c._print["id"],
                           "at": 0, "end": "", "sent": {}, "back": True})
        real = tp.Klippy.subscribe_objects

        async def lost(self, *a, **kw):
            raise RuntimeError("Klippy Request Timed Out")
        tp.Klippy.subscribe_objects = lost
        try:
            await server.handlers["server:klippy_ready"]()
        finally:
            tp.Klippy.subscribe_objects = real
        check("no answer: the mute and the Progress message aren't ended",
              c._mute["key"] == key and c._mute["muted"]
              and not c._mute["ended"] and not c._onemsgs[-1]["end"],
              (c._mute, c._onemsgs))
        await c.close()
    forget()


async def test_repeats():
    print("A repeat isn't the next print's")
    tp.reset_world()
    forget()
    server, c = tp.make({}, {"paused": [("ntfy", tp.FakeService(
        [], "ntfy"), False)]})
    c._remind_every = lambda key: 3600.
    await tp.start_job(server)
    c._status["print_stats"].update(tp.ps("paused"))
    got = {"print_stats": tp.ps("paused"),
           "virtual_sdcard": {"file_position": 1500}}
    c._remind_begin("paused", "U1 paused", "x", "", {})
    first = c._remind
    on = c._remind_on(first, got), c._remind_on(first, got)
    # The same file again, paused at the same place, while the connection
    # was gone
    c._print_join(dict(tp.ps("paused")), True)
    check("the same file paused at the same place in another print: over",
          on == (True, True) and c._remind_on(first, got) is False, on)
    first["since"] -= 9999
    c._remind_begin("paused", "U1 paused", "x", "", {})
    check("...and that one's pause counts from its own start",
          c._remind["since"] > first["since"] + 9000, c._remind)
    c._remind_over()
    await c.close()


def test_which_print():
    print("Which print it is")
    wp = pn.whichprint

    def said(kept, **now):
        base = {"file": "A", "ids": {}, "start": None, "total": None,
                "pct": None, "running": True}
        return wp.same(dict(base, **dict({"over": False}, **kept)),
                       dict(base, **now))
    check("another file, or its end was seen: another print",
          said({"file": "B"}) is False and said({"over": True}) is False
          and said({"over": True}, running=False) is not False)
    check("the job history's id decides, whatever else is said",
          said({"ids": {"job": "1"}, "pct": 60.}, ids={"job": "1"},
               pct=1.) is True
          and said({"ids": {"job": "1"}}, ids={"job": "2"}) is False)
    check("begun later: another; a clock set back says nothing",
          said({"start": 1e9}, start=1e9 + 7200) is False
          and said({"start": 1e9}, start=1e9 + 60) is None
          and said({"start": 1e9}, start=1e9 - 7200) is None)
    check("less far than it was: another, although its ids are the same "
          "(some programs send constant ones)",
          said({"pct": 60.}, pct=10.) is False
          and said({"pct": 60., "ids": {"task_id": "1"}},
                   ids={"task_id": "1"}, pct=10.) is False
          and said({"pct": 60., "ids": {"task_id": "1"}},
                   ids={"task_id": "1"}, pct=60.) is True)
    check("nothing said against it: None", said({"pct": 60.}, pct=61.)
          is None and said({}) is None)
    path = os.path.join(tp.WORK, "data", "pushraker", "print.json")
    rec = wp.new({"file": "A", "ids": {"task_id": "1", "_job": "7"},
                  "start": 5., "total": None, "pct": 3.})
    wp.save(path, rec)
    check("kept in a file, without this run's own count",
          wp.load(path) == dict(rec, ids={"task_id": "1"}), wp.load(path))
    for bad in ("", "{", "[]", '{"id": 5}', '{"id": "x", "file": "A", '
                '"ids": [], "start": "soon"}'):
        with open(path, "w") as f:
            f.write(bad)
        if wp.load(path) is not None:
            check("a damaged file: as if there were none", False, bad)
    wp.save(path, None)
    check("forgotten", wp.load(path) is None and not os.path.exists(path))


async def test_mute_unmuted_end():
    print("A print that wasn't muted")
    tp.reset_world()
    path = forget()
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make({}, {r: [("ntfy", ntfy, False)] for r in ROWS})
    events = server.handlers["job_state:state_changed"]
    await tp.start_job(server)
    key = c._mute["key"]
    check("can't be muted with a key that isn't its own",
          c._mute_for("f" * 32) is None and c._mute_for("") is None
          and c._mute_for(key) is c._mute)
    tp.STATE["print_stats"] = tp.ps("complete")
    await events(JobEvent.COMPLETE, {}, tp.STATE["print_stats"])
    await parts.pause(0.5)
    check("its end is told, and nothing is kept of it",
          "U1 print complete" in titles(log) and c._mute is None
          and not os.path.exists(path), (titles(log), c._mute))
    check("nothing printing: nothing to mute", not c._mute_set(True))


async def test_endpoints():
    print("Mute this print: the page, its button, and other programs")
    tp.reset_world()
    forget()
    server = tp.Server()
    d = tempfile.mkdtemp(prefix="mute_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(server, dict(
        name="U1", config_dir=d, data_dir=d)))
    eps = server.endpoints
    for path in ("/server/pushraker/mute", pn.MUTE_PAGE_ENDPOINT,
                 pn.MUTE_PRESS_ENDPOINT):
        check(f"{path} is there", path in eps, sorted(eps)[:5])
    kw = server.endpoint_kw
    check("the page and its button need no login (the key is the lock); "
          "the rest does",
          kw[pn.MUTE_PAGE_ENDPOINT].get("auth_required") is False
          and kw[pn.MUTE_PRESS_ENDPOINT].get("auth_required") is False
          and kw[pn.MUTE_PAGE_ENDPOINT].get("wrap_result") is False
          and kw["/server/pushraker/mute"].get("auth_required")
          is not False, {k: kw[k] for k in kw if "mute" in k})
    get = eps["/server/pushraker/mute"]
    page = eps[pn.MUTE_PAGE_ENDPOINT]
    press = eps[pn.MUTE_PRESS_ENDPOINT]
    check("nothing printing: said so, and refused",
          (await get(Request("GET", {}))) == {
              "printing": False, "muted": False,
              "file": "", "link": ""}
          and (await refused(get(Request("POST", {"mute": True}))))
          .startswith("409"))
    tp.STATE["print_stats"] = tp.ps("printing")
    c._status["print_stats"].update(tp.STATE["print_stats"])
    c._print_begin(tp.STATE["print_stats"])
    key = c._mute["key"]
    c.settings["printer_url"] = "http://u1.home/"
    c.env.mute_url = c._mute_url()
    view = await get(Request("GET", {}))
    check("printing: the print's own link",
          view == {"printing": True, "muted": False,
                   "file": "Benchy",
                   "link": "http://u1.home/server/pushraker/mute_print?k="
                   + key}, view)
    html = await page(Request("GET", {"k": key}))
    check("opening the link shows the page and mutes nothing",
          'id="go"' in html and "Benchy" in html and key in html
          and not c._mute["muted"], html[-400:])
    other = await page(Request("GET", {"k": "0" * 32}))
    check("another key: the page of a print that has ended",
          'id="go"' not in other and "Benchy" not in other
          and "U1" not in other)
    check("...and its button does nothing",
          (await refused(press(Request("POST", {"key": "0" * 32,
                                                "mute": True}))))
          .startswith("410") and not c._mute["muted"])
    r = await press(Request("POST", {"key": key, "mute": True}))
    check("the page's button mutes", r == {"muted": True, "on": True}
          and c._mute["muted"])
    r = await press(Request("POST", {"key": key, "mute": False}))
    check("...and unmutes at the same place", r == {"muted": False, "on": False}
          and not c._mute["muted"])
    r = await get(Request("POST", {"mute": True}))
    check("another program mutes without the key, behind the login",
          r["muted"] and c._mute["muted"])
    r = await get(Request("POST", {"mute": "false"}))
    check("...and unmutes", not r["muted"])
    c._mute_set(True)
    c._status["print_stats"]["state"] = "complete"
    c._mute_end()
    check("after the print the same key is refused",
          (await refused(press(Request("POST", {"key": key,
                                                "mute": False}))))
          .startswith("410")
          and 'id="go"' not in await page(Request("GET", {"k": key})))
    forget()
    shutil.rmtree(d, ignore_errors=True)


async def test_mute_codes():
    print("Mute error codes")
    tp.reset_world()
    forget()
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make({}, {r: [("ntfy", ntfy, False)] for r in ROWS})
    c.settings = dict(c.settings or {}, mute_codes="0532-0000-0002")
    await tp.start_job(server)
    await parts.pause(0.2)
    log.clear()
    ex = {"level": 2, "id": 532, "index": 0, "code": 2, "message": "noodle"}
    other = {"level": 2, "id": 523, "index": 0, "code": 1,
             "message": "runout"}
    warn = dict(ex, level=1)
    fault = server.handlers["snapmaker:exception_notification"]
    await fault(ex)
    await fault(warn)
    await parts.pause(0.6)
    check("a muted code sends no Error and no Warning", titles(log) == [],
          titles(log))
    hist = history(c)
    check("Notification history says so, with the code, once",
          [h for h in hist if h[1] == "mute_code"] == [
              ("error", "mute_code", "0002-0532-0000-0002", 0),
              ("warning", "mute_code", "0001-0532-0000-0002", 0)], hist)
    await fault(other)
    await parts.pause(0.6)
    check("another code is sent", len(log) == 1
          and "0002-0523-0000-0001" in log[0]["body"], titles(log))
    log.clear()
    events = server.handlers["job_state:state_changed"]
    tp.STATE["print_stats"] = tp.ps("paused", exception=ex)
    await events(JobEvent.PAUSED, {}, tp.STATE["print_stats"])
    await fault(ex)
    await parts.pause(4.5)
    check("a pause the muted code causes is still told, naming it",
          len(log) == 1 and "paused" in log[0]["title"]
          and "0002-0532-0000-0002" in log[0]["body"],
          [(e["title"], e["body"]) for e in log])
    forget()


async def main():
    for t in [v for k, v in globals().items() if k.startswith("test_")
              and callable(v)]:
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 90)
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
