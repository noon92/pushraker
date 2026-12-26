#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The chamber wait in a print job whose slicer reports no layers, and a
chamber heater's target taken away during the wait. On
test_pushraker.py's stand-in Moonraker.

  python3 tests/test_chamber_wait.py
"""

import asyncio
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402

pn = tp.pn
_passes = _failures = 0
HEATER = "heater_generic chamber"


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


async def chamber_printer():
    """A Klipper printer with a chamber heater set to 60 °C, at 30 °C."""
    tp.reset_world()
    del tp.STATE["print_task_config"]
    tp.STATE[HEATER] = {"temperature": 30., "target": 60.}
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    server, c = tp.make({}, {r: [("ntfy", ntfy, False)] for r in (
        "chamber_waiting", "chamber_reached", "chamber_fault")})
    tp.STATE["print_stats"] = tp.ps("printing", print_duration=0.)
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["server:klippy_ready"]()
    await server.handlers["job_state:state_changed"](
        tp.JobEvent.STARTED, {}, tp.STATE["print_stats"])
    return c, log


def sent(log):
    return [(e["title"], e["body"]) for e in log if e["ok"]]


async def close(c):
    for t in list(c._tasks):
        t.cancel()
    await asyncio.sleep(0)


async def printing(c, temp, steps, pos, duration=60., info=None):
    """The file read on, filament coming out, for steps × 0.1 s."""
    for i in range(steps):
        pos += 500
        await c._on_status_update({
            HEATER: {"temperature": temp},
            "virtual_sdcard": {"file_position": pos},
            "print_stats": dict({"print_duration": duration + i,
                                 "filament_used": 10. + i},
                                **({"info": info} if info else {}))}, None)
        await parts.pause(0.1)
    return pos


async def test_no_layers():
    print("Chamber: a print job whose slicer reports no layers")
    # The start macro sets the target without waiting for it; the chamber
    # settles at 52 °C while the print runs
    c, log = await chamber_printer()
    await printing(c, 52., 25, 1000)
    await parts.pause(0.3)
    check("printing from the start, the chamber below its target: no "
          "\"waiting\", no \"not heating\"",
          sent(log) == [] and c._ch["phase"] == "done",
          (c._ch["phase"], sent(log)))
    await close(c)

    # A wait (the file held where it is), then the print, at 52 °C
    c, log = await chamber_printer()
    for temp in (31., 40., 52.):
        await c._on_status_update({HEATER: {"temperature": temp}}, None)
        await parts.pause(0.25)
    await tp.came(lambda: sent(log), 5.)
    check("a wait is said as before",
          [t for t, _b in sent(log)]
          == ["🌡️ U1 waiting for chamber temperature"], sent(log))
    log.clear()
    await printing(c, 52., 25, 1000)
    await parts.pause(0.3)
    check("...and ends once printing has begun, below target: said once, "
          "no \"not heating\" during the print",
          sent(log) == [("⚠️ U1 timed out waiting for chamber temperature, "
                         "printing anyway",
                         "Benchy\nChamber 52 °C, target 60 °C.\nPrinting "
                         "below target chamber temperature…")]
          and c._ch["phase"] == "done", (c._ch["phase"], sent(log)))
    await close(c)

    # A purge, then a real wait that stalls: the file isn't read on
    c, log = await chamber_printer()
    await printing(c, 30., 2, 1000)
    for _ in range(32):
        await c._on_status_update({
            HEATER: {"temperature": 31.},
            "print_stats": {"print_duration": 90.}}, None)
        await parts.pause(0.1)
    check("a purge before the wait isn't printing: \"waiting\" and \"not "
          "heating\" still come",
          [t for t, _b in sent(log)]
          == ["🌡️ U1 waiting for chamber temperature",
              "⚠️ U1 chamber not heating"] and c._ch["phase"] == "waiting",
          (c._ch["phase"], sent(log)))
    await close(c)

    # A slicer that reports layers: only the first layer ends the wait
    c, log = await chamber_printer()
    await printing(c, 40., 14, 1000,
                   info={"current_layer": 0, "total_layer": 50})
    check("with a layer count, the wait lasts to the first layer",
          c._ch["phase"] == "waiting"
          and [t for t, _b in sent(log)]
          == ["🌡️ U1 waiting for chamber temperature"],
          (c._ch["phase"], sent(log)))
    await close(c)


async def test_target_off():
    print("Chamber: the heater's target taken away during the wait")

    async def run(off_after):
        c, log = await chamber_printer()
        await c._on_status_update({HEATER: {"temperature": 31.}}, None)
        await asyncio.sleep(off_after)
        await c._on_status_update(
            {HEATER: {"target": 0., "temperature": 32.}}, None)
        await parts.pause(0.6)
        for layer in (1, 2):
            await c._on_status_update({"print_stats": {"info": {
                "current_layer": layer, "total_layer": 50}}}, None)
        await parts.pause(0.3)
        got = (c._ch["phase"], sent(log))
        await close(c)
        return got
    phase, got = await run(0.1)
    check("before the wait was said: nothing is said",
          phase == "done" and got == [], (phase, got))
    phase, got = await run(1.2)
    check("after it was said: the wait ends, said once",
          phase == "done"
          and [t for t, _b in got]
          == ["🌡️ U1 waiting for chamber temperature",
              "⚠️ U1 chamber heating turned off"]
          and got[1][1] == "Benchy\nChamber 32 °C, target was 60 °C.",
          (phase, got))


async def run():
    # (far enough apart for a busy computer: seen to be printing after .3 s,
    # a wait told after .8)
    pn.CHAMBER_WAIT_MIN = 0.8
    pn.CHAMBER_STALL_TIME = 2.4
    pn.CHAMBER_MOVING = 0.3
    pn.CHAMBER_STILL = 0.5
    for t in (test_no_layers, test_target_off):
        await t()


def main():
    print("Testing the chamber wait")
    asyncio.run(run())
    shutil.rmtree(tp.WORK, ignore_errors=True)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
