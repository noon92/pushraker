#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How much filament a print used, in Print complete and Print cancelled.

  python3 tests/test_filament_used.py [test_name ...]
"""

import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402
import test_review_core as rc  # noqa: E402

pn, JobEvent = tp.pn, tp.JobEvent
_passes = _failures = 0
E = "extruder"


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


async def printed(steps, end="complete", grams=(30.,), mm=(10000.,),
                  one_head=False, world=None, excluded=(), slicer=None,
                  start=0.):
    """A print whose filament_used goes through steps [(toolhead or None,
    mm)], and what its last notification says."""
    server, c, log = rc.mk(["complete", "cancelled"])
    if one_head:
        for k in ("extruder1", "extruder2", "extruder3",
                  "print_task_config"):
            tp.STATE.pop(k, None)
    tp.STATE.update({k: dict(v) for k, v in (world or {}).items()})
    tp.META.update(filament_weight=list(grams), filament_total=sum(mm))
    tp.STATE["toolhead"] = {"extruder": E}
    tp.STATE["exclude_object"] = {"excluded_objects": list(excluded)}
    st = tp.ps("printing", filament_used=start)
    tp.STATE["print_stats"] = st
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["server:klippy_ready"]()
    await server.handlers["job_state:state_changed"](JobEvent.STARTED, {}, st)
    await tp.came(lambda: c._job_active)
    c._job_slicer = dict({
        "filament used [mm]": ",".join(map(str, mm)),
        "filament used [g]": ",".join(map(str, grams)),
        "filament_settings_id": ";".join(
            f"Acme {m} @U1" for m in ("PLA", "PETG", "TPU", "ABS")[
                :len(mm)])}, **(slicer or {}))
    if not one_head:
        c._job_ptc = {"extruder_map_table": [0, 1, 2, 3]}
        c._status["print_task_config"].clear()
    used = 0.
    for what, used in steps:
        data = {"print_stats": {"filament_used": used}}
        if isinstance(what, str):
            data["toolhead"] = {"extruder": what}
        elif what:
            data.update(what)
        await rc.status(c, **data)
    await rc.job(server, JobEvent.COMPLETE if end == "complete"
                 else JobEvent.CANCELLED, end, filament_used=used)
    await tp.came(lambda: any(e["ok"] for e in log), 5.)
    body = log[-1]["body"] if log else ""
    for t in list(c._tasks):
        t.cancel()
    return [x for x in body.split("\n") if " g" in x], body


async def test_one():
    print("One filament")
    got, body = await printed([(None, 5000.), (None, 8000.)], one_head=True)
    check("what was extruded, not what was planned, after the print time",
          got == ["Filament used: 24 g"] and body.split("\n")[1:3] == [
              "Print time: 10m", "Filament used: 24 g"], body)
    got, body = await printed([(None, 5000.)], "cancelled", one_head=True)
    check("cancelled: as far as it came", got == ["Filament used: 15 g"],
          body)
    got, body = await printed([(None, 0.)], one_head=True)
    check("nothing counted: what the slicer planned",
          got == ["Filament used: 30 g"], body)
    got, body = await printed([(None, 0.)], "cancelled", one_head=True)
    check("...not when cancelled", not got, body)
    got, body = await printed([(None, 100.)], "cancelled", one_head=True)
    check("under half a gram: no line", not got, body)
    got, body = await printed([(None, 9000.)], grams=(), one_head=True)
    check("no weight in the file: no line", not got, body)
    got, body = await printed([(None, 2000.)], one_head=True,
                              excluded=["A"])
    check("objects excluded: only what was printed",
          got == ["Filament used: 6 g"], body)


async def test_several():
    print("Several filaments, a toolhead each")
    two = dict(grams=(30., 12.), mm=(10000., 4000.))
    steps = [(None, 6000.), ("extruder1", 6000.), (None, 8000.),
             (E, 8000.), (None, 9000.)]
    got, body = await printed(steps, **two)
    check("each its own line and the sum", got == [
        "Filament used: 27 g", "Toolhead 1 (Acme PLA): 21 g",
        "Toolhead 2 (Acme PETG): 6 g"], body)
    got, body = await printed(steps, "cancelled", **two)
    check("cancelled: the same", got == [
        "Filament used: 27 g", "Toolhead 1 (Acme PLA): 21 g",
        "Toolhead 2 (Acme PETG): 6 g"], body)
    got, body = await printed([(None, 5000.)], "cancelled", **two)
    check("cancelled before the second one: only the first",
          got == ["Filament used: 15 g"], body)
    got, body = await printed([(None, 14000.)], start=7000., **two)
    check("joined halfway: the slicer's shares", got == [
        "Filament used: 42 g", "Toolhead 1 (Acme PLA): 30 g",
        "Toolhead 2 (Acme PETG): 12 g"], body)
    got, body = await printed([(None, 9000.)], "cancelled", start=7000.,
                              **two)
    check("...cancelled: the sum alone", got == ["Filament used: 27 g"], body)
    got, body = await printed([(None, 9000.)], "cancelled", start=7000.,
                              grams=(30., 8.), mm=(10000., 4000.))
    check("...and no line for filaments that weigh differently", not got,
          body)


async def test_mmu():
    print("Several filaments on one toolhead: the MMU's tool")
    import test_spool as ts
    st = ts.afc_state()
    first = dict(st["AFC"], current_load="lane1")
    second = dict(st["AFC"], current_load="lane2")
    st["AFC"] = first
    two = dict(grams=(30., 12.), mm=(10000., 4000.), one_head=True,
               world=st)
    got, body = await printed([({"AFC": first}, 100.), (None, 6000.),
                               ({"AFC": second}, 6000.), (None, 8000.)],
                              "cancelled", **two)
    check("by the lane that was loaded", got == [
        "Filament used: 24 g", "Acme PLA: 18 g", "Acme PETG: 6 g"], body)
    got, body = await printed(
        [({"AFC": first}, 100.), (None, 6000.), ({"AFC": second}, 6000.),
         (None, 8000.)], "cancelled", **dict(two, slicer={
             "filament_settings_id": "Acme PLA;Acme PLA"}))
    check("two of the same name: the slicer's numbers with them",
          got[1:] == ["Filament 1 (Acme PLA): 18 g",
                      "Filament 2 (Acme PLA): 6 g"], body)


async def main():
    only = sys.argv[1:]
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            await fn()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
