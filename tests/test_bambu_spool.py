#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Not enough filament and Spool running low on a Bambu Lab printer, from
what its AMS says is left (harnesses/bambu/spools.py), without Spoolman.
The spools with a tag are made up from Bambu Studio's source: the
recordings in tests/fixtures have none.

  python3 tests/test_bambu_spool.py [folder for pictures]

The page's part needs Playwright and a browser (tests/test_settings_page.py);
skipped, and said so, without them.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys

SHOTS = sys.argv.pop(1) if len(sys.argv) > 1 else ""
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
from pages import settle  # noqa: E402
import test_pushraker as tp  # noqa: E402

pn = tp.pn
bambu = tp._ext("bambu")
client = sys.modules[bambu.__name__ + ".client"]
bp = sys.modules[bambu.__name__ + ".protocol"]
sp = sys.modules[bambu.__name__ + ".spools"]
FIX = os.path.join(HERE, "fixtures")
_passes = _failures = 0
POLL = 0.25
ON = 0x480                  # home_flag: measuring on, auto refill on
ALONE = 0x080               # ...auto refill off
ACCURATE = format(1 << 30 | 0x1001, "x")
ROUGH = "1001"


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:700]}")


def tray(n, remain, tag=None, color="FF0000FF", **kw):
    tag = f"A{n}00000000000{n}" if tag is None else tag
    return dict({"id": str(n), "remain": remain, "tag_uid": tag,
                 "tray_uuid": tag * 2, "tray_type": "PLA",
                 "tray_sub_brands": "PLA Basic", "tray_info_idx": "GFA00",
                 "tray_color": color, "tray_weight": "1000",
                 "cols": [color]}, **kw)


def third_party(n, remain):
    return tray(n, remain, tag="0" * 16, tray_weight="0",
                tray_sub_brands="", tray_info_idx="GFL95")


def ams(*trays, info=ACCURATE, now=255, uid="0"):
    return {"ams": [{"id": uid, "info": info, "tray": list(trays)}],
            "tray_now": str(now)}


def state(units, slots=None, flag=ALONE, **kw):
    return dict({"ams": units, "home_flag": flag, "job_slots": slots,
                 "gcode_state": "RUNNING"}, **kw)


def one(t, **kw):
    b = state(ams(t, info=kw.pop("info", ACCURATE)), [[0, 0]],
              kw.pop("flag", ALONE), **kw)
    r = sp.rows(b, 1, True)
    return (r[0]["left"], r[0]["full"], r[0]["exact"]) if r else None


def test_amounts():
    print("What the printer reports")
    check("a Bambu Lab spool: its part of a full one, in grams",
          one(tray(0, 37)) == (370., 1000., True), one(tray(0, 37)))
    check("an AMS that calls its amounts a rough estimate",
          one(tray(0, 37), info=ROUGH) == (370., 1000., False)
          and one(tray(0, 37), info=None)[2] is False)
    check("the grams themselves, from newer firmware",
          one(tray(0, 37, remain_g=342))[0] == 342.)
    check("no tag: not known, whatever is reported",
          [one(third_party(0, x))[0] for x in (100, 5, 0, -1)]
          == [None] * 4
          and one(tray(0, 5, tag="0" * 16))[0] is None
          and one(tray(0, 5, tag="0" * 16, remain_g=20))[0] is None)
    check("a tag, and 0, -1, nothing or nonsense: not known, never empty",
          [one(tray(0, x))[0] for x in (0, -1, None, "", "x", 101)]
          == [None] * 6
          and one(tray(0, 5, remain_g=0))[0] is None
          and one(tray(0, 5, tray_weight="0"))[0] is None,
          [one(tray(0, x))[0] for x in (0, -1, None, "", "x", 101)])
    check("still finding out: not known",
          one(tray(0, 5, state=11 | 1 << 5))[0] is None
          and one(tray(0, 5, state=27))[0] == 50.)
    check("Update remaining capacity off: not known, however it is said",
          one(tray(0, 5), flag=0x400)[0] is None
          and one(tray(0, 5), flag=None)[0] is None
          and one(tray(0, 5), cfg="0")[0] is None
          and one(tray(0, 5), flag=0, cfg="20000")[0] == 50.)
    with open(os.path.join(FIX, "bambu-a1mini-cube.jsonl")) as f:
        full = json.loads(f.readline())["msg"]["print"]
    rec = sp.rows(dict(full, job_slots=[None, [0, 1], [0, 2]]), 1, True)
    check("the A1 mini recording (a BMCU, spools without a tag): nothing "
          "known", len(rec) == 3 and all(r["left"] is None for r in rec),
          rec)
    ht = sp.rows(state({"ams": [{"id": "128", "info": ACCURATE,
                                 "tray": [tray(0, 50)]}],
                        "tray_now": "128"}, [[128, 0]]), 1, True)
    check("an AMS HT: its one spool, in use",
          ht[0]["active"] and ht[0]["tools"] == [0], ht)
    two = {"ams": [
        {"id": "0", "info": "1001", "tray": [tray(0, 50)]},
        {"id": "1", "info": "1101", "tray": [tray(1, 50)]},
        {"id": "2", "info": "1e01", "tray": [tray(2, 50)]}]}
    r = sp.rows(state(two, flag=ON), 2, True)
    check("two nozzles: which one each AMS feeds, and only a spool on the "
          "same one is gone on from",
          [x["nozzle"] for x in r] == [0, 1, None]
          and r[0]["backups"] == [r[2]["key"]]
          and r[1]["backups"] == [r[2]["key"]], r)


def test_slots():
    print("Which slot each filament comes from")
    check("ams_mapping: the four AMS, an AMS HT (both ways), an A2L's; the "
          "spool holder and none",
          [sp.location(x) for x in (0, 6, 16, 17, 516, 26, 254, -1, None)]
          == [(0, 0), (1, 2), (128, 0), (129, 0), (129, 0), (16, 2), None,
              None, None])
    check("mapping, in newer firmware's status",
          sp.status_slots({"mapping": [0xFFFF, 0x0102, 0x8000, 0xFE00]})
          == [None, (1, 2), (128, 0), None])

    def run():
        c = client.BambuClient("bambu://127.0.0.1", username="X",
                               password="Y")
        c._prefetch = lambda name: None
        c.connected.set()

        def say(**kw):
            c._report({"print": kw})
            return c._status()["bambu"]["job_slots"]
        return c, say
    c, say = run()
    say(command="push_status", gcode_state="FINISH", print_type="local")
    first = say(command="project_file", ams_mapping=[-1, 1, 2],
                use_ams=True, result="success")
    got = say(command="push_status", gcode_state="PREPARE",
              gcode_file="Cube.gcode.3mf")
    check("the command that starts a print names them for that print",
          first is None and got == [None, (0, 1), (0, 2)], (first, got))
    say(gcode_state="RUNNING")
    over = say(gcode_state="FINISH")
    again = say(gcode_state="PREPARE", gcode_file="Other.gcode.3mf")
    check("the next print, whose command didn't come: not known, never "
          "the last one's", over is None and again is None, (over, again))
    check("...known once newer firmware's status says it while it prints",
          say(gcode_state="PREPARE", mapping=[3]) is None
          and say(gcode_state="RUNNING", mapping=[2]) == [(0, 2)],
          c._status()["bambu"]["job_slots"])
    c, say = run()
    say(command="project_file", ams_mapping=[1], result="success")
    c._slots_at -= 3600
    check("a command no print followed: not the one's an hour later",
          say(gcode_state="PREPARE", gcode_file="A.gcode.3mf") is None)
    c, say = run()
    say(command="project_file", ams_mapping=[1], use_ams=False)
    check("a print from the spool holder: from no slot",
          say(gcode_state="PREPARE", gcode_file="A.gcode.3mf") == [])
    c, say = run()
    say(command="project_file", ams_mapping=[1], result="fail")
    check("a command the printer refused",
          say(gcode_state="PREPARE", gcode_file="A.gcode.3mf") is None)

    c, _say = run()
    c._report({"print": {"ams": ams(tray(0, 50))}})
    c._report({"print": {"ams": {"ams": [{"id": "0", "tray": [
        {"id": "0", "state": 27}]}]}}})
    left = c.raw["ams"]["ams"][0]["tray"][0]
    check("a slot whose state says its tag was read isn't empty",
          left.get("remain") == 50, left)
    m = bp.read_3mf(os.path.join(FIX, "bambu-cube.gcode.3mf"))["meta"]
    check("the file's grams for each filament, by its number in the slicer",
          m.get("filament_weights") == [0., .22, .65], m)


def bambu_printer(units, slots, grams, flag=ALONE, low=True, short=True,
                  spoolman=False, **kw):
    tp.reset_world()
    del tp.STATE["print_task_config"]
    tp.STATE.update({"bambu": state(units, slots, flag),
                     "bambu_model p1s": {"name": "Bambu Lab P1S"},
                     "extruder": {}}, **kw)
    if grams:
        tp.META["filament_weights"] = grams
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    rows = {}
    if short:
        rows["filament_short"] = [("ntfy", ntfy, False)]
    if low:
        rows["filament_low"] = [("ntfy", ntfy, False)]
    conf = {"filament_low_percent": "10", "filament_low_grams": "50"}
    if spoolman:
        conf["spoolman_url"] = "http://spoolman:7912"
    server, c = tp.make(conf, rows)
    return server, c, log


def sent(log):
    return [(e["title"], e["body"]) for e in log if e["ok"]]


async def start(server, wait=.4, **kw):
    tp.STATE["print_stats"] = tp.ps("standby")
    await server.handlers["server:klippy_ready"]()
    tp.STATE["print_stats"] = tp.ps("printing", **kw)
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["job_state:state_changed"](
        tp.JobEvent.STARTED, {}, tp.STATE["print_stats"])
    await asyncio.sleep(wait)


async def said(*a, wait=.4, **kw):
    server, c, log = bambu_printer(*a, **kw)
    await start(server, wait)
    out = sent(log)
    await end(c)
    return out


async def end(c):
    c._filament_job += 1
    for t in list(c._tasks):
        t.cancel()
    await asyncio.sleep(0)


SHORT, LOW = "🧵 U1 not enough filament", "🧵 U1 spool running low"


async def test_short():
    print("Not enough filament")
    got = await said(ams(tray(0, 20), tray(1, 90)), [[0, 0], [0, 1]],
                     [300., 100.])
    check("a slot with less than the print needs, named by its slot, "
          "without a spool number",
          got == [(SHORT, "Benchy\nAMS slot 1 (Bambu Lab PLA Basic): not "
                   "enough filament. Needs ~300 g, 200 g left.")], got)
    got = await said(ams(tray(0, 20), tray(1, 90)), [[0, 0], [0, 0]],
                     [150., 100.])
    check("two filaments from one slot: both count",
          [t for t, _b in got] == [SHORT] and "~250 g" in got[0][1], got)
    got = await said(ams(tray(0, 30), info=ROUGH), [[0, 0]], [900.])
    check("a rough estimate: never Not enough filament", got == [], got)
    got = await said(ams(tray(0, 50)), [[0, 0]], [505.])
    check("within what the AMS can be off: only that it may not be enough",
          [t for t, _b in got] == ["🧵 U1 filament may be insufficient"],
          got)
    for name, t in (("no tag, 100 %", third_party(0, 100)),
                    ("no tag, 0 %", third_party(0, 0)),
                    ("no tag, -1", third_party(0, -1)),
                    ("a tag, 0 %", tray(0, 0))):
        got = await said(ams(t), [[0, 0]], [900.])
        check(f"{name}: nothing at all", got == [], got)
    got = await said(ams(tray(0, 20)), None, [900.])
    check("which slot the print uses isn't known: nothing", got == [], got)

    # The file comes after the start (Bambu's cloud)
    server, c, log = bambu_printer(ams(tray(0, 20)), [[0, 0]], None)
    await start(server)
    before = sent(log)
    tp.META["filament_weights"] = [300.]
    await parts.pause(POLL * 3)
    check("the file there only after the start: said once it is",
          before == [] and [t for t, _b in sent(log)] == [SHORT],
          (before, sent(log)))
    log.clear()
    c._status["bambu"]["ams"]["ams"][0]["tray"][0]["remain"] = 15
    await parts.pause(POLL * 3)
    check("...once", sent(log) == [], sent(log))
    await end(c)


async def test_refill():
    print("AMS auto refill")
    same, other = tray(1, 60), tray(1, 60, color="00FF00FF")
    got = await said(ams(tray(0, 20), same), [[0, 0]], [300.], flag=ON)
    check("the same filament in another slot has the rest: nothing",
          got == [], got)
    got = await said(ams(tray(0, 20), other), [[0, 0]], [300.], flag=ON)
    check("another colour isn't gone on from",
          got == [(SHORT, "Benchy\nAMS slot 1 (Bambu Lab PLA Basic): not "
                   "enough filament. Needs ~300 g, 200 g left.\nRefill is "
                   "on. No exact match spool for refill found on "
                   "printer.")], got)
    got = await said(ams(tray(0, 20), same), [[0, 0]], [300.], flag=ALONE)
    check("auto refill off: only its own slot counts",
          [t for t, _b in got] == [SHORT] and "Refill" not in got[0][1], got)
    got = await said(ams(tray(0, 20), same), [[0, 0]], [900.], flag=ON)
    check("not enough together: both slots said",
          [t for t, _b in got] == [SHORT] and
          "Refill is on. Next: AMS slot 2 (Bambu Lab PLA Basic), 600 g "
          "left, an exact match.\nTogether 800 g: still not enough."
          in got[0][1], got)
    got = await said(ams(tray(0, 20), tray(1, 0)), [[0, 0]], [900.],
                     flag=ON)
    check("what the other slot holds isn't known: nothing", got == [], got)
    got = await said(ams(tray(0, 20), same), [[0, 0], [0, 1]],
                     [300., 550.], flag=ON)
    check("the print needs the other slot's filament itself",
          [t for t, _b in got] == [SHORT]
          and "This print also needs ~550 g from it.\nTogether 250 g"
          in got[0][1], got)


async def test_low():
    print("Spool running low")
    got = await said(ams(tray(0, 8), tray(1, 3), info=ROUGH),
                     [[0, 0]], [20.])
    check("from a rough estimate too, only the slot the print uses, "
          "without what the print needs",
          got == [(LOW, "AMS slot 1 (Bambu Lab PLA Basic): 80 of 1000 g "
                   "left.")], got)
    got = await said(ams(tray(0, 8)), [[0, 0]], [20.])
    check("accurate: enough for this print, but low",
          got == [(LOW, "AMS slot 1 (Bambu Lab PLA Basic): 80 of 1000 g "
                   "left.\nThis print needs ~20 g: enough is left for "
                   "it.")], got)
    got = await said(ams(tray(0, 8), now=0), None, None)
    check("which slot isn't known, before the first layer: the slot loaded "
          "may be the last print's", got == [], got)

    server, c, log = bambu_printer(ams(tray(0, 14), now=0, info=ROUGH),
                                   None, None)
    await start(server, info={"current_layer": 2, "total_layer": 9})
    t = c._status["bambu"]["ams"]["ams"][0]["tray"][0]
    before = sent(log)
    t["remain"] = 10
    await parts.pause(POLL * 3)
    check("...after it, the slot in use, when it gets low",
          before == [] and [x for x, _b in sent(log)] == [LOW], sent(log))
    log.clear()
    for n in (11, 10, 14, 9, 19, 8):
        t["remain"] = n
        await parts.pause(POLL * 1.5)
    check("an estimate going up and down around the limit: not again",
          sent(log) == [], sent(log))
    t.update(remain=100, tag_uid="BB", tray_uuid="BBBB")
    await parts.pause(POLL * 1.5)
    t["remain"] = 6
    await parts.pause(POLL * 2)
    check("another spool in that slot is a spool of its own",
          [x for x, _b in sent(log)] == [LOW], sent(log))
    with open(c._low_path) as f:
        kept = f.read()
    check("the tags' numbers aren't in Pushraker's file",
          "bambu-" in kept and "BBBB" not in kept and "A00000" not in kept,
          kept)
    await end(c)


async def test_spoolman_too():
    print("With Spoolman as well")
    asked = []
    real = pn.PushNotifications._spool

    async def spool(self, sid):
        asked.append(sid)
        return await real(self, sid)
    pn.PushNotifications._spool = spool
    try:
        got = await said(ams(tray(0, 20)), [[0, 0]], [300.], spoolman=True,
                         wait=POLL * 4)
    finally:
        pn.PushNotifications._spool = real
    check("one warning, and Spoolman isn't asked",
          [t for t, _b in got] == [SHORT] and asked == [], (got, asked))


async def test_page():
    print("On the page")
    st = pn.cfgmod
    server, c, _log = bambu_printer(ams(tray(0, 20)), None, None)
    await start(server)
    env = await c._env()
    s = st.defaults("P1S")
    meta = st.public_view(s, env, False, "0")["meta"]
    check("an AMS: the two are there, with what each needs",
          {"filament_short", "filament_low"} <= set(st.available_rows(env))
          and "accurately" in meta["spool_notes"].get("filament_short", "")
          and meta["spool_notes"].get("filament_low.tip")
          and not meta["spoolman"], meta.get("spool_notes"))
    c._status["bambu"]["ams"] = {"ams": []}
    env = await c._env()
    check("no AMS: no notes, so not shown", env.spool_notes == {})
    await end(c)
    tp.reset_world()
    server, c = tp.make({}, {})
    check("a Klipper printer has neither",
          c.env.spool_notes == {} and not c.env.own_spools)


def test_humidity():
    print("How damp it is in an AMS")

    def of(lite=False, **u):
        return [(x["percent"], x["level"], x["drying"]) for x in sp.humidity(
            {"ams": {"ams": [dict({"id": "0"}, **u)]}}, lite)]
    check("5 is A, the driest; 1 is E, the dampest",
          [of(info="1001", humidity=str(n))[0][1] for n in range(1, 6)]
          == ["E", "D", "C", "B", "A"])
    check("the percentage where it says one",
          of(info="1003", humidity="4", humidity_raw="30") ==
          [(30, "B", False)])
    check("...0 is no reading, and neither is a level of 0",
          of(info="1001", humidity="2", humidity_raw="0") ==
          [(None, "D", False)] and not of(info="1001", humidity="0"))
    check("drying", of(info="1003", humidity_raw="60", humidity="2",
                       dry_time=300)[0][2])
    check("an AMS Lite measures nothing, whatever it says",
          not of(info="1002", humidity="5") and not of(True, humidity="1")
          and of(True, info="1003", humidity_raw="20"))
    for name in ("cube", "calibration", "calibration-2"):
        with open(os.path.join(FIX, f"bambu-a1mini-{name}.jsonl")) as f:
            said = [json.loads(x)["msg"].get("print") or {} for x in f]
        check(f"...as an A1 mini sent it ({name})", any(
            (m.get("ams") or {}).get("ams") for m in said) and not any(
                sp.humidity(m, True) for m in said))


def damp_units(*units):
    """(the AMS, its humidity object) of units (percent, level, drying)."""
    raw = [dict({"id": str(i), "info": "1003" if p else "1001", "tray": [],
                 "humidity": str(n), "dry_time": 90 if dry else 0},
                **({"humidity_raw": str(p)} if p else {}))
           for i, (p, n, dry) in enumerate(units)]
    return {"ams": raw, "tray_now": "255"}


async def test_humidity_sent():
    print("AMS humidity high")
    hold, pn.dryers.HUMID_HOLD = pn.dryers.HUMID_HOLD, .15

    async def run_through(*readings, wait=.35, limit=40., off=False,
                          late=False):
        """What is sent when each of the readings has come. `off`: the
        printer is switched off before each and on again with it; `late`:
        the notification is turned on after the first of them."""
        tp.reset_world()
        del tp.STATE["print_task_config"]
        log = []

        def objects(units):
            a = damp_units(*units)
            damp = sp.humidity({"ams": a}, False)
            return {"bambu": state(a), "ams_humidity": {"units": damp}}
        tp.STATE.update(objects(readings[0]),
                        **{"bambu_model p1s": {"name": "Bambu Lab P1S"}})
        server, c = tp.make({}, {"mmu_humid": [
            ("ntfy", tp.FakeService(log, "ntfy"), False)]})
        c.mmu_humidity = limit
        row = c.rows.pop("mmu_humid") if late else None
        await server.handlers["server:klippy_ready"]()
        out = []
        for units in readings[1:]:
            before = len(log)
            tp.STATE.update(objects(units))
            if off:
                await server.handlers["server:klippy_ready"]()
            if row and out:
                c.rows["mmu_humid"], row = row, None
            await c._on_status_update(objects(units), 0.)
            await asyncio.sleep(wait)
            out.append(sent(log)[before:])
        available = "mmu_humid" not in c.printer.rows_unavailable
        await end(c)
        return out, available
    text = "Replace the desiccant, or dry it."
    out, there = await run_through(
        [(30, 4, 0), (30, 4, 0)], [(45, 3, 0), (30, 4, 0)],
        [(52, 3, 0), (30, 4, 0)], [(37, 4, 0), (30, 4, 0)],
        [(41, 3, 0), (30, 4, 0)], [(34, 4, 0), (30, 4, 0)],
        [(41, 3, 0), (30, 4, 0)])
    check("once at the limit, with the AMS and the percentage",
          out[0] == [("💧 U1 AMS 1 humidity 45 %", text)] and not out[1], out)
    check("...again only after it was well below", not out[2] and not out[3]
          and out[5] == [("💧 U1 AMS 1 humidity 41 %", text)], out)
    check("the notification is offered", there)
    steps = ([(0, 4, 0)], [(0, 3, 0)], [(0, 2, 0)], [(0, 4, 0)],
             [(0, 3, 0)])
    first = [("💧 U1 AMS humidity level C", text)]
    out, _ = await run_through(*steps)
    check("without a percentage: at C, not again for D or right after B",
          out == [first, [], [], []], out)
    stay, pn.dryers.LEVEL_DRY = pn.dryers.LEVEL_DRY, .1
    out, _ = await run_through(*steps)
    pn.dryers.LEVEL_DRY = stay
    check("...again once it stayed at B", out == [first, [], [], first], out)
    out, _ = await run_through([(30, 4, 0)], [(60, 2, 1)], [(60, 2, 0)])
    check("not while it dries, after it if it's still damp", not out[0]
          and out[1] == [("💧 U1 AMS humidity 60 %", text)], out)
    out, _ = await run_through([(60, 2, 0)], [(61, 2, 0)])
    check("damp already when Pushraker starts: nothing", out == [[]], out)
    out, _ = await run_through([(30, 4, 0)], [(45, 3, 0)], [(46, 3, 0)],
                               off=True)
    check("damp when the printer is switched on again: told, once",
          [len(x) for x in out] == [1, 0], out)
    out, _ = await run_through([(30, 4, 0)], [(45, 3, 0)], [(46, 3, 0)],
                               [(47, 3, 0)], late=True)
    check("turned on while the AMS is damp: told, once",
          [len(x) for x in out] == [0, 1, 0], out)
    out, _ = await run_through([(30, 4, 0)], [(45, 3, 0)],
                               limit=50.)
    check("the limit is the setting's", out == [[]], out)
    out, _ = await run_through([(30, 4, 0)], [(88, 1, 0)], [(30, 4, 0)],
                               wait=.03)
    check("one wrong reading: nothing", out == [[], []], out)
    pn.dryers.HUMID_HOLD = hold
    lite = pn.printers.detect(["bambu", "bambu_model a1_mini"])
    check("an A1 with an AMS Lite isn't offered it",
          "mmu_humid" in lite.rows_unavailable)
    for objs in (["print_stats", "extruder"], ["mmu", "extruder"]):
        check("...nor is a Klipper printer", "mmu_humid" in
              pn.printers.detect(objs).rows_unavailable)


async def test_dryer_done():
    print("Drying done, an AMS's")

    def units(left, other=0, kind="1003"):
        return {"ams": [
            {"id": "0", "info": "1001", "tray": [], "humidity": "4"},
            {"id": "1", "info": kind, "tray": [], "humidity": "4",
             "humidity_raw": "18", "temp": "55.3", "dry_time": left},
            {"id": "128", "info": "1004", "tray": [], "humidity": "4",
             "temp": "60.0", "dry_time": other}], "tray_now": "255"}

    def objects(a):
        return dict({"bambu": state(a)}, **sp.dryers({"ams": a}))
    check("only the AMS that can dry", sorted(objects(units(0))) == [
        "ams_dryer 1", "ams_dryer 128", "bambu"], objects(units(0)))
    check("...by its number too, or by drying", sorted(sp.dryers({"ams": {
        "ams": [{"id": "0"}, {"id": "129"}, {"id": "2", "dry_time": 9},
                {"id": "3", "info": "junk", "dry_time": "x"}]}})) == [
                    "ams_dryer 129", "ams_dryer 2"])

    async def run_through(*readings):
        tp.reset_world()
        del tp.STATE["print_task_config"]
        log = []
        tp.STATE.update(objects(readings[0]),
                        **{"bambu_model h2d": {"name": "Bambu Lab H2D"}})
        server, c = tp.make({}, {"dryer_done": [
            ("ntfy", tp.FakeService(log, "ntfy"), False)]})
        await server.handlers["server:klippy_ready"]()
        for a in readings[1:]:
            tp.STATE.update(objects(a))
            await c._on_status_update(objects(a), 0.)
            await parts.pause(.1)
        gone = set(c.printer.rows_unavailable)
        await end(c)
        return sent(log), gone
    out, gone = await run_through(units(3), units(2), units(1), units(0),
                                  units(0))
    check("it ran out: once, with the AMS, its temperature and humidity",
          out == [("💨 U1 AMS 2 done drying", "55 °C, 18 % humidity.")], out)
    check("the notification is offered, and no other of a dryer's",
          "dryer_done" not in gone and {"dryer_fault", "dryer_lost",
                                        "dryer_humid"} <= gone, gone)
    out, _ = await run_through(units(300), units(299), units(0))
    check("stopped early: nothing", out == [], out)
    out, _ = await run_through(units(0), units(0))
    check("not drying: nothing", out == [], out)
    out, _ = await run_through(units(200, 2), units(199, 1), units(198, 0))
    check("two of them: the one that is done", out == [
        ("💨 U1 AMS HT 1 done drying", "60 °C.")], out)
    old = pn.printers.detect(["bambu", "bambu_model p1s", "ams_humidity"])
    check("an AMS that can't dry: not offered",
          "dryer_done" in old.rows_unavailable)


def test_recording():
    """A real print: the command that started it comes back with the
    slicer's `cfg`, which isn't the printer's."""
    print("A recorded print")
    c = client.BambuClient("bambu://127.0.0.1", username="030900TEST00001",
                           password="12345678")
    c.connected.set()
    c._prefetch = lambda name: None
    known = []
    with open(os.path.join(FIX, "bambu-a1mini-cube.jsonl")) as f:
        for line in f:
            c._report(json.loads(line)["msg"])
            known.append(sp.measuring(c._status()["bambu"]))
    check("Update remaining capacity on, from its first message to its last",
          all(known), known.count(False))


async def test_whole_way():
    """The printer's messages, its file, the real host and component."""
    print("From the printer's messages to the notification")
    from pushraker import extensions as exmod
    from pushraker.standalone import host as hostmod
    real = client.BambuClient._connect, bp.download, bp.snapshot
    with open(os.path.join(FIX, "bambu-a1mini-cube.jsonl")) as f:
        full = json.loads(f.readline())["msg"]["print"]
    full = dict(full, home_flag=ON, ams=ams(
        tray(1, 1, remain_g=1), tray(2, 40, color="00FF00FF")))

    async def connect(self):
        self._dropped = asyncio.Event()
        self.version = {"ota": "1"}
        self._report({"print": dict(full, command="push_status")})
        self._hms_seen, self._error_seen = set(), 0
        self.connected.set()
        self._subscribed = False
        if self.on_connect:
            await self.on_connect()

    def download(host, code, name, dest, limit):
        shutil.copy(os.path.join(FIX, "bambu-cube.gcode.3mf"), dest)
        return "/" + name
    client.BambuClient._connect = connect
    bp.download, bp.snapshot = download, lambda *a, **k: b"\xff\xd8\xff\xd9"
    exmod.REGISTRY.install_dir = None
    host = hostmod.Host(os.path.join(tp.WORK, "whole"))
    p = None
    try:
        await host.ensure_connector(name="bambu")
        await host.ensure_connector()
        p = await host.add_printer("A1", "127.0.0.1", "", "030900TEST00001",
                                   "12345678", kind="bambu")
        c, comp, log = p.client, p.component, []

        async def until(cond, wait=20.):
            for _ in range(int(wait / .05)):
                if cond():
                    break
                await asyncio.sleep(.05)
        await until(lambda: getattr(comp.printer, "key", "") == "bambu_a1"
                    and c._subscribed)
        await parts.pause(1)
        ntfy = tp.FakeService(log, "ntfy")
        comp.rows = {r: ("spool", [pn.Destination("ntfy", ntfy, False)])
                     for r in ("filament_short", "filament_low")}
        c._report({"print": {"command": "project_file", "use_ams": True,
                             "ams_mapping": [-1, 1, 2],
                             "result": "success"}})
        for st in ("PREPARE", "RUNNING"):
            c._report({"print": {"command": "push_status",
                                 "gcode_state": st, "print_type": "local",
                                 "subtask_name": "Cube",
                                 "gcode_file": "Cube.gcode.3mf"}})
            await parts.pause(.2)
        await until(lambda: sent(log))
        got = sent(log)
        check("a Cube that needs 0.22 g of the 1 g left in slot 2",
              len(got) == 1 and "filament may be insufficient" in got[0][0]
              and "AMS Lite slot 2 (Bambu Lab PLA Basic)" in got[0][1],
              (got, comp._status.get("bambu", {}).get("job_slots")))
        comp.rows["complete"] = ("none", [
            pn.Destination("ntfy", ntfy, False)])
        got = {}
        for end in (True, False):
            got[end] = comp._filament_used(
                comp._job_filename, comp._status["print_stats"], end)
        check("...complete: what was sliced, as Bambu Lab's printers don't "
              "count it; cancelled: nothing", got[False] == {}
              and got[True].get("filament_grams") == 1
              and [(f["label"], f["grams"]) for f in got[True]["filaments"]]
              == [("Generic PLA High Speed", .7)], got)
    finally:
        client.BambuClient._connect, bp.download, bp.snapshot = real
        if p is not None:
            await p.close()


def test_browser():
    print("The page, in a browser")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  skipped: needs Playwright (pip install playwright)")
        return
    import test_settings_page as P
    look = """() => {
        const row = id => document.querySelector(
            `#nt-rows tr[data-row="${id}"]`);
        const shown = id => document.getElementById(id).offsetParent !== null;
        return {rows: ["filament_short", "filament_low"].map(
                    id => (row(id)?.querySelector(".nt-sub")?.textContent
                           || (row(id) ? "" : null))),
                off: document.getElementById("nt-fl-percent").disabled,
                tip: shown("nt-fl-info"), zero: shown("nt-fl-unknown")};
    }"""
    seen = {}
    with sync_playwright() as p:
        for kind in ("bambu", "bambu_no_ams", ""):
            port = P.free_port()
            srv = subprocess.Popen(
                [sys.executable, os.path.join(HERE, "serve_page.py"),
                 str(port)], env=dict(os.environ, SERVE_PRINTER=kind),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            b = P.browser(p)
            try:
                url = srv.stdout.readline().strip()
                for width in ((1280, 390) if kind == "bambu" else (1280,)):
                    pg = b.new_page(viewport={"width": width,
                                              "height": 900})
                    errors = []
                    pg.on("pageerror", lambda e: errors.append(str(e)))
                    pg.route(lambda u: "127.0.0.1" not in u
                             and not u.startswith(("data:", "blob:")),
                             lambda r: r.abort())
                    pg.goto(url)
                    settle(pg, 2500)
                    if pg.locator("[data-a=agree]").count():
                        pg.click("[data-a=agree]")
                        settle(pg, 900)
                    pg.evaluate("document.querySelector("
                                "'[data-tab=stock]').click()")
                    settle(pg, 500)
                    seen[kind, width] = dict(pg.evaluate(look),
                                             errors=errors)
                    if SHOTS and kind:
                        pg.evaluate("document.getElementById('nt-filament')"
                                    ".scrollIntoView({block: 'center'})")
                        settle(pg, 300)
                        pg.screenshot(path=os.path.join(
                            SHOTS, f"{kind}-spools-{width}.png"))
                    pg.close()
            finally:
                b.close()
                srv.terminate()
    for width in (1280, 390):
        got = seen["bambu", width]
        check(f"an AMS ({width} px): both rows, what each needs, the limits "
              "to set, nothing about Spoolman",
              all(x and "Bambu Lab spools" in x for x in got["rows"])
              and not got["off"] and not got["tip"] and not got["zero"]
              and not got["errors"], got)
    got = seen["bambu_no_ams", 1280]
    check("no AMS: neither row", got["rows"] == [None, None] and got["off"]
          and not got["errors"], got)
    got = seen["", 1280]
    check("the U1 without Spoolman: as before", got["rows"] == [None, None]
          and got["off"] and got["tip"] and got["zero"], got)


async def run():
    pn.FILAMENT_POLL = POLL
    for t in (test_short, test_refill, test_low, test_spoolman_too,
              test_page, test_humidity_sent, test_dryer_done,
              test_whole_way):
        await t()


def main():
    print("Testing Bambu Lab printers' own filament amounts")
    test_amounts()
    test_slots()
    test_humidity()

    async def recording():
        test_recording()
    asyncio.run(recording())
    asyncio.run(run())
    test_browser()
    shutil.rmtree(tp.WORK, ignore_errors=True)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
