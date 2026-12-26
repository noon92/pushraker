# SPDX-License-Identifier: GPL-3.0-or-later
"""An AMS report with something odd in it (a null unit or slot, a number
too big) must not stop the spools from being read."""
import importlib.util
import json
import os

_p = os.path.join(os.path.dirname(__file__), "..", "harnesses", "bambu",
                  "spools.py")
_s = importlib.util.spec_from_file_location("bambu_spools_odd", _p)
spools = importlib.util.module_from_spec(_s)
_s.loader.exec_module(spools)

GOOD = {"id": "1", "tray_type": "PLA", "tag_uid": "A1",
        "tray_weight": "1000", "remain": 40}
ODD = json.loads('{"id": 2, "tray_type": "PLA", "tag_uid": "A1", '
                 '"tray_weight": "1000", "remain": 1e999}')
b = {"home_flag": 128, "ams": {"tray_now": "1", "ams": [
    None, {"id": "0", "humidity": "4", "info": "1003",
           "tray": [None, GOOD, ODD]}]}}
got = spools.rows(b, 1, True)
assert [(r["key"], r["left"]) for r in got] == [(1, 400.0), (2, None)], got
assert spools.humidity(b, False)[0]["level"] == "B"
assert list(spools.dryers(b)) == ["ams_dryer 0"]
assert spools.slot_now({"ams": {"tray_now": 1, "ams": [None]}}) == (0, 1)
print("ok")
