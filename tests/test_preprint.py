#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The generic pre-print watch (pushraker/preprint.py), fed the way the
Creality Hi did it on 2026-11-21 and the way stock Klipper reports Z tilt
and quad gantry levelling.

  python3 tests/test_preprint.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import preprint as pp  # noqa: E402

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


def t(hms):
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 3600 + m * 60 + s


def run_preprint_tests():
    print("Pre-print calibrations from stock Klipper")
    check("durations read naturally",
          [pp.duration_text(x) for x in (0, 45, 200, 600, 754)]
          == ["0 s", "45 s", "3 min 20 s", "10 min", "12 min"])
    check("available with bed_mesh, z_tilt or QGL only",
          pp.available(["bed_mesh"]) and pp.available(["quad_gantry_level"])
          and not pp.available(["extruder", "probe"]))

    # The Hi (Klipper's log, 2026-11-21): START_PRINT at 02:08:47, the
    # mesh cleared and reloaded around the nozzle clean and Z align, the
    # last clear at 02:15:37, the mesh done at 02:19:13
    w = pp.PreprintWatch(["bed_mesh", "z_tilt", "probe"])
    w.status({"bed_mesh": {"profile_name": ""}}, t("2:09:04"))
    w.status({"bed_mesh": {"profile_name": "default"}}, t("2:09:10"))
    w.console("// probe at 99.000,266.000 is z=0.137500", t("2:10:04"))
    w.status({"bed_mesh": {"profile_name": ""}}, t("2:15:37"))
    w.console("// probe at 130.000,130.000 is z=0.05", t("2:15:57"))
    w.console("// Mesh Bed Leveling Complete", t("2:19:13"))
    w.status({"bed_mesh": {"profile_name": "default"}}, t("2:19:13"))
    w.first_layer(t("2:20:23"))
    check("the Hi: a bed mesh from its last clear to Klipper's line",
          w.ran() == ["Bed mesh (3 min 36 s)"], w.ran())

    # Z tilt with retries, then a mesh; `applied` updates
    w = pp.PreprintWatch(["bed_mesh", "z_tilt"])
    w.status({"z_tilt": {"applied": False}}, 10)
    w.console("// Making the following Z adjustments:", 30)
    w.console("// Retries: 0/5 Probed points range: 0.120000 tolerance: "
              "0.007500", 31)
    w.console("// Making the following Z adjustments:", 50)
    w.console("// Retries: 1/5 Probed points range: 0.004000 tolerance: "
              "0.007500", 51)
    w.status({"z_tilt": {"applied": True}}, 51)
    w.status({"bed_mesh": {"profile_name": ""}}, 60)
    w.console("// Mesh Bed Leveling Complete", 160)
    w.first_layer(200)
    check("Z tilt (retries until within tolerance), then the mesh",
          w.ran() == ["Z tilt (41 s)", "Bed mesh (1 min 40 s)"], w.ran())

    # Quad gantry level, no object updates, no retries configured: the
    # adjustment line alone, counted at the first layer. When it began isn't
    # known: not the print's start, which has the heating too
    w = pp.PreprintWatch(["quad_gantry_level"])
    w.console("// Making the following Z adjustments:", 25)
    check("not done before the first layer", w.ran() == [])
    w.first_layer(90)
    check("gantry level: done when its adjustment was made",
          w.ran() == ["Gantry level"], w.ran())

    # A Voron Trident's print start: the motors were off, so `applied` is
    # False already and doesn't change as Z_TILT_ADJUST begins; ten minutes
    # of heating before it, a mesh right after it
    for off in (None, 20):
        w = pp.PreprintWatch(["bed_mesh", "z_tilt"])
        if off is not None:             # (the motors go off in the macro)
            w.status({"z_tilt": {"applied": False}}, off)
        for i in range(8):
            w.console("// probe at 30.000,30.000 is z=1.9", 620 + 4 * i)
        w.console("// Making the following Z adjustments:", 650)
        w.console("// Retries: 0/5 Probed points range: 0.1 tolerance: 0.01",
                  650)
        for i in range(8):
            w.console("// probe at 30.000,30.000 is z=1.9", 655 + 4 * i)
        w.console("// Making the following Z adjustments:", 685)
        w.console("// Retries: 1/5 Probed points range: 0.0 tolerance: 0.01",
                  685)
        w.status({"z_tilt": {"applied": True}}, 685)
        for i in range(25):
            w.console("// probe at 9.000,9.000 is z=0.1", 700 + 4 * i)
        w.console("// Mesh Bed Leveling Complete", 800)
        check("Z tilt: from its first point, not the heating before it, nor "
              "in the mesh's time" + (" (motors off earlier)" if off else ""),
              w.ran() == ["Z tilt (1 min 5 s)", "Bed mesh (1 min 40 s)"],
              w.ran())

    # A Creality Hi's console, 26 Dec 2026 (seconds from the print's start):
    # homing lines its Z motors up and says so as Klipper's Z tilt does
    def hi(homing, mesh=True):
        w = pp.PreprintWatch(["bed_mesh", "z_tilt"], homing=homing)
        for at in (85, 87, 90, 125):
            w.console("// probe at 97.000,268.000 is z=0.0125", at)
        w.console("// send query_z_align cur_retries:0 oid=5 enable=1", 191)
        w.console("// ZDOWN end", 216)
        w.console("// Making the following Z adjustments:\n"
                  "// stepper_z = 0.000000\n// stepper_z1 = 0.000240", 217)
        if mesh:
            w.status({"bed_mesh": {"profile_name": ""}}, 406)
            for i in range(80):
                w.console("// probe at 9.0,9.0 is z=0.1", 424 + 2.45 * i)
            w.console("// Mesh Bed Leveling Complete", 621)
        w.first_layer(700)
        return w.ran()
    check("the Hi: its Z alignment is homing, the mesh is told",
          hi(("Z tilt",)) == ["Bed mesh (3 min 35 s)"], hi(("Z tilt",)))
    check("...only that ran: nothing", hi(("Z tilt",), False) == [])
    check("...elsewhere it is told, without the time since the start",
          hi(())[1:] == ["Bed mesh (3 min 35 s)"] or
          hi(()) == ["Bed mesh (3 min 35 s)", "Z tilt"], hi(()))

    # Already applied from an earlier print, nothing run: nothing listed
    w = pp.PreprintWatch(["z_tilt", "bed_mesh"])
    w.status({"z_tilt": {"applied": True},
              "bed_mesh": {"profile_name": "default"}}, 1)
    w.console("// probe at 1,1 is z=0.1", 2)
    w.first_layer(50)
    check("nothing ran: nothing listed", w.ran() == [], w.ran())

    # Run twice (a macro meshes again): one entry, both times
    w = pp.PreprintWatch(["bed_mesh"])
    w.status({"bed_mesh": {"profile_name": ""}}, 0)
    w.console("// Mesh Bed Leveling Complete", 30)
    w.status({"bed_mesh": {"profile_name": ""}}, 40)
    w.console("Mesh Bed Leveling Complete", 70)
    check("twice: one entry, the times added",
          w.ran() == ["Bed mesh (1 min 0 s)"] or
          w.ran() == ["Bed mesh (1 min)"], w.ran())

    # A start macro clears the mesh first, then heats the bed for 12
    # minutes; Klipper's adaptive mesh (bed_mesh.py)
    w = pp.PreprintWatch(["bed_mesh"])
    w.status({"bed_mesh": {"profile_name": ""}}, 5)
    w.console("// Found 2 objects", 725)
    w.console("// Original mesh bounds: (10.0,10.0)", 725)
    w.console("// Adapted mesh bounds: (90.0, 90.0)", 725)
    w.console("// probe at 90.000,90.000 is z=0.1", 731)
    w.console("// Mesh Bed Leveling Complete", 770)
    check("an adaptive mesh: not the heating before it",
          w.ran() == ["Bed mesh (45 s)"], w.ran())

    # The same with a whole mesh: from its first point
    w = pp.PreprintWatch(["bed_mesh"])
    w.status({"bed_mesh": {"profile_name": ""}}, 5)
    w.console("// probe at 5.000,5.000 is z=0.1", 300)      # (homing)
    for i in range(30):
        w.console("// probe at 9.000,9.000 is z=0.1", 725 + 4 * i)
    w.console("// Mesh Bed Leveling Complete", 845)
    check("a whole mesh: from its first point",
          w.ran() == ["Bed mesh (2 min)"], w.ran())

    # Beacon and Cartographer measure in one sweep and say it their way
    w = pp.PreprintWatch(["bed_mesh", "z_tilt"])
    w.console("// Mesh calibration complete", 400)
    check("Beacon's: it ran, how long isn't known",
          w.ran() == ["Bed mesh"], w.ran())
    w = pp.PreprintWatch(["bed_mesh"])
    w.status({"bed_mesh": {"profile_name": ""}}, 380)
    w.console("// Mesh calibration complete", 400)
    w.console("// Mesh Bed Leveling Complete", 400.5)
    check("...known from the clear before it; one mesh, said twice",
          w.ran() == ["Bed mesh (20 s)"], w.ran())


if __name__ == "__main__":
    run_preprint_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
