#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Not enough filament and Spool running low on a printer without the
Snapmaker U1's toolhead map: Moonraker's active spool with one toolhead,
the spools an MMU's software knows (AFC, Happy Hare), and nothing where
it can't be known. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_spool.py
"""

import asyncio
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
_passes = _failures = 0
POLL = 0.25


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


class Sm:
    """Moonraker's [spoolman] component: its address and active spool."""
    spoolman_url = "http://spoolman:7912/api"

    def __init__(self, spool_id=None):
        self.spool_id = spool_id


def spool(sid, rem, name="PLA"):
    tp.SPOOLS[sid] = {"id": sid, "remaining_weight": rem,
                      "initial_weight": 1000,
                      "filament": {"name": name, "vendor": {"name": "X"},
                                   "color_hex": "FF0000", "weight": 1000}}


def plain(sm=None, low=True, short=True, **state):
    """A Klipper printer with no harness of its own, one toolhead unless
    `state` has more, Spoolman through Moonraker."""
    tp.reset_world()
    del tp.STATE["print_task_config"]
    tp.STATE.update(state)
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    rows = {}
    if short:
        rows["filament_short"] = [("ntfy", ntfy, False)]
    if low:
        rows["filament_low"] = [("ntfy", ntfy, False)]
    server, c = tp.make({"spoolman_url": "http://spoolman:7912",
                         "filament_low_percent": "10",
                         "filament_low_grams": "50"}, rows)
    if sm is not None:
        server.extra_components = {"spoolman": sm}
    return server, c, log


def sent(log):
    return [(e["title"], e["body"]) for e in log if e["ok"]]


async def start(server, wait=0.4, used=0.):
    tp.STATE["print_stats"] = tp.ps("standby")
    await server.handlers["server:klippy_ready"]()
    tp.STATE["print_stats"] = tp.ps("printing", filament_used=used)
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["job_state:state_changed"](
        tp.JobEvent.STARTED, {}, tp.STATE["print_stats"])
    await asyncio.sleep(wait)


async def end(server, c):
    c._filament_job += 1
    for t in list(c._tasks):
        t.cancel()
    await asyncio.sleep(0)


async def test_active_spool():
    print("One toolhead: Moonraker's active spool")
    sm = Sm(10)
    server, c, log = plain(sm)
    # Moonraker's own name for the grams of each filament
    tp.META["filament_weights"] = [50.0]
    spool(10, 5.0)
    await start(server)
    check("a plain Klipper printer isn't the U1",
          not c.printer.toolhead_map, c.printer.name)
    check("not enough filament at the start, from Moonraker's active "
          "spool and the file's grams",
          sent(log) == [("🧵 U1 not enough filament",
                         "Benchy\nX PLA, spool #10: not enough filament. "
                         "Needs ~50 g, 5 g left.")], sent(log))
    await end(server, c)

    server, c, log = plain(sm)
    tp.META["filament_weights"] = [20.0]
    spool(10, 80.0)
    await start(server)
    check("enough for the print, but low: Spool running low, the only "
          "toolhead not named",
          sent(log) == [("🧵 U1 spool running low",
                         "X PLA, spool #10: 80 of 1000 g left.\n"
                         "This print needs ~20 g: enough is left for it.")],
          sent(log))
    log.clear()
    await asyncio.sleep(POLL * 3)
    check("...once in that print job", sent(log) == [], sent(log))
    await end(server, c)

    # The next file: said before, said again at its start, once
    server2, c2, log2 = plain(sm)
    with open(c2._low_path, "w") as f:
        json.dump({"low_sent": {"10": 123.0}}, f)
    c2._low_sent = None
    tp.META["filament_weights"] = [20.0]
    spool(10, 80.0)
    await start(server2)
    await asyncio.sleep(POLL * 2)
    check("a spool said to be low before is said again at the next print "
          "job's start, once",
          [t for t, _b in sent(log2)] == ["🧵 U1 spool running low"],
          sent(log2))
    await end(server2, c2)

    server, c, log = plain(sm)
    tp.META["filament_weights"] = [20.0]
    spool(10, 900.0)
    await start(server)
    check("nothing with a spool that has plenty", sent(log) == [], sent(log))
    await end(server, c)


async def test_changes_mid_print():
    print("The active spool changing mid-print, chosen late, Spoolman "
          "offline")
    sm = Sm(10)
    server, c, log = plain(sm)
    tp.META["filament_weights"] = [100.0]
    tp.META["filament_total"] = 1000.
    spool(10, 900.0)
    spool(11, 30.0)
    await start(server)
    check("nothing at the start", sent(log) == [], sent(log))
    # Half printed; another spool is put on and chosen
    c._status["print_stats"]["filament_used"] = 500.
    sm.spool_id = 11
    await asyncio.sleep(POLL * 2.5)
    check("another spool chosen mid-print is checked against what the "
          "rest of the print needs",
          sent(log) == [("🧵 U1 not enough filament",
                         "Benchy\nX PLA, spool #11: not enough filament. "
                         "Needs ~50 g, 30 g left.")], sent(log))
    log.clear()
    sm.spool_id = 10
    await asyncio.sleep(POLL * 2.5)
    sm.spool_id = 11
    await asyncio.sleep(POLL * 2.5)
    check("...once, however often the active spool goes back and forth "
          "(AFC sets it at each filament change)", sent(log) == [], sent(log))
    await end(server, c)

    # No spool chosen at the start
    sm = Sm(None)
    server, c, log = plain(sm)
    tp.META["filament_weights"] = [100.0]
    tp.META["filament_total"] = 1000.
    spool(12, 60.0)
    await start(server)
    check("no active spool: nothing", sent(log) == [], sent(log))
    c._status["print_stats"]["filament_used"] = 200.
    sm.spool_id = 12
    await asyncio.sleep(POLL * 2.5)
    check("a spool chosen only after the start is checked then",
          sent(log) == [("🧵 U1 not enough filament",
                         "Benchy\nX PLA, spool #12: not enough filament. "
                         "Needs ~80 g, 60 g left.")], sent(log))
    await end(server, c)

    # ...without the file's length there is no measure of what is left to
    # print: only running low
    sm = Sm(None)
    server, c, log = plain(sm)
    tp.META["filament_weights"] = [100.0]
    spool(12, 60.0)
    await start(server)
    sm.spool_id = 12
    await asyncio.sleep(POLL * 2.5)
    check("chosen late, and the rest of the print can't be measured: "
          "never Not enough filament, only Spool running low",
          [t for t, _b in sent(log)] == ["🧵 U1 spool running low"]
          and "This print needs" not in sent(log)[0][1], sent(log))
    await end(server, c)

    # Spoolman can't be reached at the start
    sm = Sm(13)
    server, c, log = plain(sm)
    tp.META["filament_weights"] = [100.0]
    tp.META["filament_total"] = 1000.
    await start(server)
    check("Spoolman offline: nothing, and no error", sent(log) == [],
          sent(log))
    spool(13, 40.0)
    await asyncio.sleep(POLL * 2.5)
    check("...and checked once Spoolman is back",
          [t for t, _b in sent(log)] == ["🧵 U1 not enough filament"],
          sent(log))
    await end(server, c)

    # Pushraker started during the print job
    sm = Sm(10)
    server, c, log = plain(sm)
    with open(c._low_path, "w") as f:
        json.dump({"low_sent": {"10": 123.0}}, f)
    c._low_sent = None
    tp.META["filament_weights"] = [20.0]
    spool(10, 30.0)
    tp.STATE["print_stats"] = tp.ps("printing")
    tp.STATE["virtual_sdcard"] = {"file_position": 6000, "progress": 0.5}
    await server.handlers["server:klippy_ready"]()
    await asyncio.sleep(POLL * 2.5)
    check("Pushraker started during a print job: what was said isn't "
          "said again", sent(log) == [], sent(log))
    await end(server, c)


async def test_not_known():
    print("Where it can't be known: nothing")
    sm = Sm(10)
    server, c, log = plain(sm)
    # Two filaments in the file, one active spool: which is which?
    tp.META["filament_weights"] = [300.0, 200.0]
    spool(10, 80.0)
    await start(server)
    check("a file with two filaments and one active spool: no Not enough "
          "filament; the spool is low all the same",
          [t for t, _b in sent(log)] == ["🧵 U1 spool running low"]
          and "This print needs" not in sent(log)[0][1], sent(log))
    await end(server, c)

    server, c, log = plain(sm)
    # Only a total, and the file changes filament
    tp.META["filament_weight_total"] = 500.0
    tp.META["filament_change_count"] = 12
    spool(10, 400.0)
    await start(server)
    check("only a total, in a file with filament changes: nothing",
          sent(log) == [], sent(log))
    await end(server, c)

    server, c, log = plain(sm)
    tp.META["filament_weight_total"] = 500.0
    tp.META["referenced_tools"] = [0, 2]
    spool(10, 400.0)
    await start(server)
    check("only a total, for two tools: nothing", sent(log) == [], sent(log))
    await end(server, c)

    server, c, log = plain(sm)
    tp.META["filament_weight_total"] = 500.0
    spool(10, 400.0)
    await start(server)
    check("only a total, one filament: that is the spool's",
          [t for t, _b in sent(log)] == ["🧵 U1 not enough filament"],
          sent(log))
    await end(server, c)

    # Two toolheads, no MMU software: Moonraker has one active spool
    server, c, log = plain(sm, extruder={}, extruder1={})
    tp.META["filament_weights"] = [300.0, 200.0]
    spool(10, 5.0)
    await start(server)
    check("two toolheads and nothing that says which spool is on which: "
          "nothing", len(c.printer.extruders) == 2 and sent(log) == [],
          (c.printer.extruders, sent(log)))
    check("...and the two aren't offered on its page",
          {"filament_short", "filament_low"}
          <= set(c.printer.rows_unavailable), c.printer.rows_unavailable)
    await end(server, c)

    server, c, log = plain(sm)
    check("one toolhead: they are offered",
          not {"filament_short", "filament_low"}
          & set(c.printer.rows_unavailable), c.printer.rows_unavailable)
    await end(server, c)

    # Spoolman isn't in Moonraker at all
    server, c, log = plain(None)
    tp.META["filament_weights"] = [50.0]
    spool(10, 5.0)
    await start(server)
    check("no [spoolman] in Moonraker: nothing", sent(log) == [], sent(log))
    await end(server, c)


async def test_standalone():
    print("Standalone: the active spool asked of the printer's Moonraker")
    calls = []

    class Client:
        async def call(self, method, params=None):
            calls.append(method)
            return {"spool_id": 10}
    # (as the Moonraker connector's: an address, no spool_id of its own)
    server, c, log = plain(tp.Spoolman())
    server.client = Client()
    tp.META["filament_weights"] = [50.0]
    spool(10, 5.0)
    await start(server)
    check("asked with server.spoolman.get_spool_id, and checked",
          calls[:1] == ["server.spoolman.get_spool_id"]
          and [t for t, _b in sent(log)] == ["🧵 U1 not enough filament"],
          (calls, sent(log)))
    await end(server, c)

    class Down:
        async def call(self, method, params=None):
            raise RuntimeError("not connected to Moonraker")
    server, c, log = plain(tp.Spoolman())
    server.client = Down()
    tp.META["filament_weights"] = [50.0]
    tp.META["filament_total"] = 1000.
    spool(10, 5.0)
    await start(server)
    check("the printer can't be asked: nothing, and the watch goes on",
          sent(log) == [], sent(log))
    server.client = Client()
    await asyncio.sleep(POLL * 2.5)
    check("...checked when it can",
          [t for t, _b in sent(log)] == ["🧵 U1 not enough filament"],
          sent(log))
    await end(server, c)


def afc_state(spools=(31, 32, 33)):
    lanes = {}
    for i, sid in enumerate(spools):
        lanes[f"AFC_lane lane{i + 1}"] = {
            "status": "Ready", "map": f"T{i}", "extruder": "extruder",
            "material": "PLA", "color": "#FF0000", "spool_id": sid,
            "weight": 500., "unit": "Turtle_1", "load": True, "prep": True}
    return dict({"AFC": {"current_load": "lane1"}}, **lanes)


async def test_afc():
    print("AFC: each lane's spool")
    afc = tp._ext("afc")
    st = afc_state()
    check("the plugin says which spool is behind each tool",
          [(r["tool"], r["spool_id"], r["slot"], r["active"])
           for r in afc.tool_spools(st, list(st))]
          == [(0, 31, "lane1", True), (1, 32, "lane2", False),
              (2, 33, "lane3", False)], afc.tool_spools(st, list(st)))
    two = afc_state()
    two["AFC_lane lane3"]["map"] = "T1"
    check("...and leaves out a tool two lanes claim",
          [r["tool"] for r in afc.tool_spools(two, list(two))] == [0],
          afc.tool_spools(two, list(two)))

    # Moonraker's active spool is lane1's; the print needs lane2's too
    sm = Sm(31)
    server, c, log = plain(sm, **afc_state())
    tp.META["filament_weights"] = [10.0, 50.0, 0.0]
    spool(31, 900.0)
    spool(32, 20.0)
    spool(33, 5.0)
    await start(server)
    check("not enough in a lane that isn't the one loaded, named by its "
          "lane; a lane the print doesn't use isn't looked at",
          sent(log) == [("🧵 U1 not enough filament",
                         "Benchy\nTurtle_1 lane 2 (X PLA, spool #32): not "
                         "enough filament. Needs ~50 g, 20 g left.")],
          sent(log))
    log.clear()
    # lane2 ran out; AFC gave its tool to lane3
    spool(32, 1.0)
    spool(33, 25.0)
    await c._on_status_update({"AFC_lane lane3": {"map": "T1"},
                               "AFC_lane lane2": {"map": "T2"}}, 0)
    await asyncio.sleep(POLL * 2.5)
    check("a tool moved to another lane: that lane's spool is checked "
          "against what the tool still needs (50 g, less the 19 g the "
          "lane before it gave)",
          [t for t, _b in sent(log)] == ["🧵 U1 not enough filament"]
          and "Turtle_1 lane 3 (X PLA, spool #33): not enough filament. "
          "Needs ~31 g, 25 g left." in sent(log)[0][1], sent(log))
    await end(server, c)

    # No grams for each filament in the file: no Not enough filament, and
    # only the loaded lane's spool, then each as it is loaded
    server, c, log = plain(sm, **afc_state())
    tp.META["filament_weight_total"] = 500.0
    spool(31, 900.0)
    spool(32, 20.0)
    spool(33, 5.0)
    await start(server)
    check("a file with only a total: nothing about the lanes not loaded",
          sent(log) == [], sent(log))
    await c._on_status_update({"AFC": {"current_load": "lane2"}}, 0)
    await asyncio.sleep(POLL * 2.5)
    check("...a lane's low spool is said when the lane is loaded, never "
          "as not enough",
          [t for t, _b in sent(log)] == ["🧵 U1 spool running low"]
          and sent(log)[0][1].startswith("Turtle_1 lane 2 (X PLA, spool "
                                         "#32): 20 of 1000 g left."),
          sent(log))
    await end(server, c)

    # A lane with no spool chosen
    server, c, log = plain(sm, **afc_state((31, 0, 33)))
    tp.META["filament_weights"] = [10.0, 50.0]
    spool(31, 900.0)
    await start(server)
    check("a lane with no spool chosen: nothing, never the active spool "
          "in its place", sent(log) == [], sent(log))
    await end(server, c)


async def test_afc_lists():
    print("AFC since 15 August 2026: a lane's tools are a list")
    afc = tp._ext("afc")

    def listed(*tools, current=""):
        st = afc_state()
        for i, names in enumerate(tools):
            st[f"AFC_lane lane{i + 1}"].update(
                map=list(names), current_map=names[0] if names else "")
        if current:
            st["AFC_lane lane1"]["current_map"] = current
        return st
    st = listed(["T0"], ["T1"], ["T2"])
    check("one tool each, in a list: the same as before",
          afc.tool_spools(st, list(st))
          == afc.tool_spools(afc_state(), list(st)),
          afc.tool_spools(st, list(st)))
    st = listed(["T0", "T3"], ["T1"], [], current="T3")
    check("a lane with two tools: both, the one printing active; one with "
          "none: nothing",
          [(r["tool"], r["spool_id"], r["active"])
           for r in afc.tool_spools(st, list(st))]
          == [(0, 31, False), (1, 32, False), (3, 31, True)],
          afc.tool_spools(st, list(st)))
    check("...named with both", afc.label(st, "AFC_lane lane1")
          == "lane1 (T0, T3)" and afc.label(st, "AFC_lane lane3") == "lane3")
    check("as AFC's own file joins them; NONE is none",
          afc.mapped("T1,T2") == ["T1", "T2"] and afc.mapped("NONE") == []
          and afc.mapped(["NONE"]) == [] and afc.mapped(None) == [])
    st = listed(["T0", "T1"], ["T1"], ["T2"])
    check("a tool two lanes claim is left out, the lane's other one isn't",
          [r["tool"] for r in afc.tool_spools(st, list(st))] == [0, 2],
          afc.tool_spools(st, list(st)))

    server, c, log = plain(Sm(31), **listed(["T0"], ["T1"], ["T2"]))
    tp.META["filament_weights"] = [10.0, 50.0, 0.0]
    spool(31, 900.0)
    spool(32, 20.0)
    spool(33, 5.0)
    await start(server)
    check("Not enough filament is sent",
          sent(log) == [("🧵 U1 not enough filament",
                         "Benchy\nTurtle_1 lane 2 (X PLA, spool #32): not "
                         "enough filament. Needs ~50 g, 20 g left.")],
          sent(log))
    await end(server, c)

    # T1 and T2 from lane2: enough for each, not for both
    server, c, log = plain(Sm(31), **listed(["T0"], ["T1", "T2"], []))
    tp.META["filament_weights"] = [10.0, 150.0, 140.0]
    spool(31, 900.0)
    spool(32, 200.0)
    await start(server)
    check("two tools on one lane: what they need together, said once",
          sent(log) == [("🧵 U1 not enough filament",
                         "Benchy\nTurtle_1 lane 2 (X PLA, spool #32): not "
                         "enough filament. Needs ~290 g, 200 g left.")],
          sent(log))
    log.clear()
    await c._on_status_update({"AFC_lane lane2": {"map": ["T2"]}}, 0)
    await asyncio.sleep(POLL * 2.5)
    check("...not again when one of them is taken off it", sent(log) == [],
          sent(log))
    await end(server, c)

    # An extruder AFC has its own name for
    st = listed(["T0"], ["T1"], ["T2"])
    st.update({"AFC_extruder extruder": {"extruder_name": "extruder"},
               "AFC_extruder e1": {"extruder_name": "extruder1"},
               "extruder": {"temperature": 20.},
               "extruder1": {"temperature": 20.}})
    st["AFC_lane lane2"]["extruder"] = "e1"
    server, c, log = plain(Sm(31), **st)
    tp.META["filament_weights"] = [10.0, 50.0]
    spool(31, 900.0)
    spool(32, 20.0)
    await start(server)
    check("two toolheads, one named by its owner: its lane's spool is "
          "watched, for that toolhead",
          [t for t, _b in sent(log)] == ["🧵 U1 not enough filament"]
          and "spool #32" in sent(log)[0][1]
          and c._mmu_spools()[1]["ch"] == 1
          and c._afc_ch("AFC_lane lane2") == 1
          and c._afc_ch("AFC_lane lane1") == 0,
          (sent(log), c.printer.extruders, c._mmu_spools()))
    await end(server, c)


def hh_state():
    return {"mmu": {"gate": 1, "tool": 1, "num_gates": 4,
                    "ttg_map": [0, 1, 2, 3],
                    "gate_status": [1, 2, 1, 0],
                    "gate_material": ["PETG", "PETG", "TPU", ""],
                    "gate_color": ["000000", "ffffff", "ffffff", ""],
                    "gate_vendor": ["", "", "", ""],
                    "gate_filament_name": ["PETG", "PETG", "TPU", ""],
                    "gate_spool_id": [22, 20, 24, -1],
                    "gate_remaining_weight": [327, 949, 450, -1]},
            "mmu_machine": {"num_units": 1, "unit_0": {
                "name": "unit0", "display_name": "QIDI-0", "vendor": "QIDI",
                "num_gates": 4, "first_gate": 0}}}


async def test_happy_hare():
    print("Happy Hare: each gate's spool")
    hh = tp._ext("happy_hare")
    st = hh_state()
    check("the plugin says which spool is behind each tool",
          [(r["tool"], r["spool_id"], r["unit"], r["slot"], r["active"])
           for r in hh.tool_spools(st, list(st))]
          == [(0, 22, "unit0", 1, False), (1, 20, "unit0", 2, True),
              (2, 24, "unit0", 3, False), (3, None, "unit0", 4, False)],
          hh.tool_spools(st, list(st)))

    server, c, log = plain(Sm(20), **hh_state())
    tp.META["filament_weights"] = [40.0, 10.0]
    spool(22, 45.0)
    spool(20, 900.0)
    spool(24, 1.0)
    await start(server)
    check("a gate's spool that is only just enough, by its gate",
          sent(log) == [("🧵 U1 filament may be insufficient",
                         "Benchy\nQIDI-0 gate 0 (X PLA, spool #22): "
                         "remaining filament may be insufficient. Needs "
                         "~40 g, 45 g left.")], sent(log))
    log.clear()
    # EndlessSpool: gate 0 ran out, its tool prints from gate 2
    spool(24, 30.0)
    await c._on_status_update({"mmu": {"ttg_map": [2, 1, 2, 3]}}, 0)
    await asyncio.sleep(POLL * 2.5)
    check("a tool Happy Hare moved to another gate: that gate's spool",
          [t for t, _b in sent(log)] == ["🧵 U1 not enough filament"]
          and "QIDI-0 gate 2 (X PLA, spool #24)" in sent(log)[0][1],
          sent(log))
    await end(server, c)


async def test_u1_unchanged():
    print("The Snapmaker U1: as before")
    tp.reset_world()
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make({"spoolman_url": "http://spoolman:7912",
                         "filament_low_percent": "10",
                         "filament_low_grams": "50"},
                        {"filament_short": [("ntfy", ntfy, False)],
                         "filament_low": [("ntfy", ntfy, False)]})
    # Moonraker's active spool is another one: the U1's own map decides
    server.extra_components = {"spoolman": Sm(99)}
    tp.META["filament_weight"] = [50.0, 20.0]
    spool(10, 5.0)
    spool(20, 80.0)
    spool(99, 1.0)
    tp.STATE["print_task_config"] = {
        "extruder_map_table": [0, 1], "filament_spool_id": [10, 20],
        "extruders_used": [True, True], "filament_exist": [True, True],
        "filament_vendor": ["X", "X"], "filament_type": ["PLA", "PLA"],
        "filament_sub_type": ["", ""], "filament_color_rgba": ["FF0000FF"] * 2}
    await start(server)
    check("its toolheads' own spools, named by toolhead, in its words",
          c.printer.toolhead_map and sent(log) == [
              ("🧵 U1 not enough filament",
               "Benchy\nToolhead 1 (X PLA, spool #10): not enough "
               "filament. Needs ~50 g, 5 g left."),
              ("🧵 U1 spool running low",
               "Toolhead 2 (X PLA, spool #20): 80 of 1000 g left.\n"
               "This print needs ~20 g: enough is left for it.")],
          sent(log))
    await end(server, c)


async def test_u1_afc():
    print("A Snapmaker U1 with AFC: a backup lane that takes over")
    tp.reset_world()
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make({}, {k: [("ntfy", ntfy, False)] for k in (
        "spool_switch", "filament_change")})
    tp.STATE["print_task_config"] = {
        "extruder_map_table": [0, 1], "filament_spool_id": [0, 0],
        "filament_exist": [True, True]}
    tp.STATE.update(afc_state())
    await start(server)
    check("the U1's own map, and AFC's lanes",
          c.printer.toolhead_map and len(c._afc_lanes) == 3, c._afc_lanes)
    await c._on_status_update({"AFC_lane lane2": {
        "status": "Infinite Runout"}}, 0)
    await c._on_status_update({"AFC": {"current_load": "lane2"}}, 0)
    await asyncio.sleep(.3)
    check("one Switched to backup spool, naming both lanes",
          len(sent(log)) == 1 and "lane1" in sent(log)[0][1]
          and "lane2" in sent(log)[0][1], sent(log))
    log.clear()
    await end(server, c)
    await asyncio.sleep(.2)
    log.clear()
    await c._on_status_update({"AFC": {"current_load": None}}, 0)
    await asyncio.sleep(.3)
    check("loads and unloads: its own feeders say them, not AFC too",
          sent(log) == [], sent(log))


async def u1_offline(used, weights=(50.0, 20.0)):
    """A U1 whose Spoolman is offline when the print starts and back
    after `used` of the print's filament."""
    tp.reset_world()
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make({"spoolman_url": "http://spoolman:7912",
                         "filament_low_percent": "10",
                         "filament_low_grams": "50"},
                        {"filament_short": [("ntfy", ntfy, False)],
                         "filament_low": [("ntfy", ntfy, False)]})
    tp.META["filament_weight"] = list(weights)
    tp.META["filament_total"] = 1000.
    tp.STATE["print_task_config"] = {
        "extruder_map_table": [0, 1], "filament_spool_id": [10, 20],
        "extruders_used": [True, True], "filament_exist": [True, True],
        "filament_vendor": ["X", "X"], "filament_type": ["PLA", "PLA"],
        "filament_sub_type": ["", ""], "filament_color_rgba": ["FF0000FF"] * 2}
    await start(server)
    offline = sent(log)
    c._status["print_stats"]["filament_used"] = 1000. * used
    spool(10, 5.0)
    spool(20, 120.0)
    await asyncio.sleep(POLL * 2.5)
    return server, c, log, offline


async def test_u1_offline():
    print("The Snapmaker U1: Spoolman offline when the print starts")
    server, c, log, offline = await u1_offline(.1)
    check("nothing, and no error", offline == [], offline)
    check("back a moment later: said as at the start, for what is still "
          "needed", sent(log) == [
              ("🧵 U1 not enough filament",
               "Benchy\nToolhead 1 (X PLA, spool #10): not enough "
               "filament. Needs ~43 g, 5 g left.")],
          sent(log))
    n = len(log)
    await asyncio.sleep(POLL * 2.5)
    check("...once", len(log) == n, sent(log))
    # (watched from then on)
    spool(20, 95.0)
    await asyncio.sleep(POLL * 2.5)
    check("...and watched from then on",
          [t for t, _b in sent(log)[n:]] == ["🧵 U1 spool running low"],
          sent(log))
    await end(server, c)
    server, c, log, _ = await u1_offline(.8)
    check("back late in the print: no false Not enough filament",
          [t for t, _b in sent(log)] == ["🧵 U1 spool running low"],
          sent(log))
    await end(server, c)


async def run():
    pn.FILAMENT_POLL = POLL
    for t in (test_active_spool, test_changes_mid_print, test_not_known,
              test_standalone, test_afc, test_afc_lists, test_happy_hare, test_u1_unchanged,
              test_u1_afc, test_u1_offline):
        if sys.argv[1:] and t.__name__ not in sys.argv[1:]:
            continue
        await t()


def main():
    print("Testing the filament checks without a toolhead map")
    asyncio.run(run())
    shutil.rmtree(tp.WORK, ignore_errors=True)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
