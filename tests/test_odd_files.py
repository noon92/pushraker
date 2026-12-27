#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A G-code file whose name or comments make no sense: every notification
of its print is sent all the same.

  python3 tests/test_odd_files.py
"""

import asyncio
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402

ROWS = ("started", "layer_started", "first_layer", "progress_25",
        "progress_50", "complete", "cancelled", "paused", "error",
        "filament_low")
USUAL = "Benchy.gcode"


async def printed(name=USUAL, **meta):
    """The titles sent for one print of this file, and what went wrong."""
    tp.reset_world()
    log = []
    to = [("ntfy", tp.FakeService(log, "ntfy"), False)]
    server, c = tp.make({}, {r: to for r in ROWS})
    c.tz = datetime.timezone.utc
    tp.META.update(meta)
    with open(os.path.join(tp.GCODES, name), "wb") as f:
        f.write(b"G1 X1\n" * 2000)
    wrong = []

    async def do(co):
        try:
            await co
        except Exception as e:
            wrong.append(repr(e)[:120])
    await do(tp.start_job(server, name))
    await parts.pause(.06)
    for layer, pos in ((1, 1500), (2, 2000), (4, 4000), (6, 6500)):
        card = {"file_position": pos, "progress": (pos - 1000) / 1e4}
        tp.STATE["virtual_sdcard"] = card
        await do(c._on_status_update({
            "virtual_sdcard": card, "print_stats": {
                "print_duration": 60. * layer, "total_duration": 60. * layer,
                "info": {"current_layer": layer, "total_layer": 10}}}, 0.))
    await parts.pause(.06)
    await do(server.handlers["job_state:state_changed"](
        tp.JobEvent.COMPLETE, {}, tp.ps("complete", name)))
    await parts.pause(.15)
    return [e["title"] for e in log], wrong, log


async def main():
    want, wrong, _ = await printed()
    tp.check("an ordinary file", len(want) == 6 and not wrong, (want, wrong))
    for what, meta in (
            ("a print of a million years", {"estimated_time": 8640000003661}),
            ("...of 4000 years", {"estimated_time": 1.3e11}),
            ("an infinite weight", {"filament_weight_total": float("inf")}),
            ("no number at all", {"filament_total": float("nan")}),
            ("a number of 400 digits", {"filament_total": 10 ** 400}),
            ("...in a list", {"filament_weight": [1., float("inf")]}),
            ("a text for a number", {"gcode_start_byte": "x"})):
        got, wrong, _ = await printed(**meta)
        tp.check(f"{what}: every notification is sent",
                 got == want and not wrong, (got, wrong))
    got, wrong, log = await printed("caf\udce9.gcode")
    tp.check("a name in another encoding (from an old .zip): the same",
             got == want and not wrong and "caf?" in log[-1]["body"],
             (got, wrong, log[-1:]))


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{tp._passes} passed, {tp._failures} failed")
    sys.stdout.flush()
    os._exit(1 if tp._failures else 0)
