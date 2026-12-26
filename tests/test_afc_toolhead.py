# SPDX-License-Identifier: GPL-3.0-or-later
"""AFC: Filament loaded / unloaded only for a lane that was loaded or
unloaded. AFC's current_load is the lane in the active toolhead, and None
while Klipper isn't ready (AFC_functions.get_current_lane)."""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
spec = importlib.util.spec_from_file_location(
    "afc_t", os.path.join(HERE, "..", "plugins", "afc", "__init__.py"))
afc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(afc)

FAILED = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {got}"))
    if not ok:
        FAILED.append(name)


L1, L5 = "AFC_lane lane1", "AFC_lane lane5"


def st(load, one, five):
    return {"AFC": {"current_load": load},
            L1: {"status": "Tooled" if one else "Loaded", "tool_loaded": one},
            L5: {"status": "Tooled" if five else "Loaded",
                 "tool_loaded": five}}


assert "tool_loaded" in afc.status_fields([L1])[L1]
t = afc.Tracker([L1, L5])
t.seed(st("lane1", True, True))
check("Klipper shut down (current_load None, the lane still in its "
      "toolhead): not unloaded", t.changes(st(None, True, True)) == [],
      None)
t.seed(st("lane1", True, True))
check("the other toolhead chosen: nothing was loaded",
      t.changes(st("lane5", True, True)) == [])
check("really unloaded: said",
      t.changes(st(None, True, False)) == [("unloaded", L5, "")])
check("really loaded: said",
      t.changes(st("lane5", True, True)) == [("loaded", L5, "")])
old = afc.Tracker([L1])
old.seed({"AFC": {"current_load": "lane1"}, L1: {"status": "Tooled"}})
check("an AFC that doesn't say tool_loaded: as before",
      old.changes({"AFC": {"current_load": None}, L1: {"status": "Loaded"}})
      == [("unloaded", L1, "")])
sys.exit(1 if FAILED else 0)
