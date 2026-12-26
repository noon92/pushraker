#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Where a maker's own Klipper behaves unlike Klipper itself: what each one
sends is taken from its published source (named at each test). On
test_pushraker.py's stand-in Moonraker.

  python3 tests/test_forks.py [test_name ...]
"""

import asyncio
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_review_core as rc  # noqa: E402

tp, pn, check = rc.tp, rc.pn, rc.tp.check


def say(server, *lines):
    for line in lines:
        server.handlers["server:gcode_response"](line)


def bodies(log):
    return [e["body"] for e in log if e["ok"]]


async def printing(server, c):
    await rc.job(server, tp.JobEvent.STARTED, "printing")
    await rc.status(c, print_stats=tp.ps("printing"))


async def test_restarts_itself():
    print("FLSUN T1 and S1: Klipper restarts by itself as it shuts down")
    # (Flsun3D/T1 and Flsun3D/S1, klippy/klippy.py invoke_shutdown and
    # extras/rotate_logger.py)
    said = ("error_info:00-00-004  Lost communication with MCU 'mcu'",
            "// Klipper state: Shutdown")
    server, c, log = rc.mk(["shutdown"])
    c.settle_time = .2
    await printing(server, c)
    say(server, *said)
    say(server, "// Klipper state: Disconnect")
    tp.STATE["webhooks"] = {"state": "startup", "state_message": "..."}
    await parts.pause(3.6)
    check("told all the same, with its reason and the print's name",
          bodies(log) == ["Benchy\nLost communication with MCU 'mcu' "
                          "(00-00-004)"], log)

    server, c, log = rc.mk(["shutdown"])
    c.settle_time = .2
    say(server, "// Klipper state: Shutdown")
    tp.STATE["webhooks"] = {"state": "ready", "state_message": "ready"}
    await parts.pause(3.6)
    check("no print, no reason", bodies(log) == ["Klipper shutdown"], log)

    # Klipper itself: it stays shut down, and Moonraker says so
    server, c, log = rc.mk(["shutdown"])
    c.settle_time = .2
    await printing(server, c)
    tp.STATE["webhooks"] = {"state": "shutdown",
                            "state_message": "Timer too close\nOnce the"}
    say(server, "// Klipper state: Shutdown")
    await server.handlers["server:klippy_shutdown"]()
    await parts.pause(3.8)
    check("a Klipper that stays shut down: once",
          bodies(log) == ["Benchy\nTimer too close"], log)

    # Told with its error code (the U1), then restarted at once
    server, c, log = rc.mk(["shutdown", "error"])
    c.settle_time = .2
    say(server, "// Klipper state: Shutdown")
    c._last_fault_send = time.monotonic() + .01
    tp.STATE["webhooks"] = {"state": "ready"}
    await parts.pause(3.6)
    check("told already with its error code: not again", not log, log)

    server, c, log = rc.mk(["error"])
    c.settle_time = .2
    say(server, *said)
    await parts.pause(3.6)
    check("Klipper shutdown turned off: nothing", not log, log)


async def test_error_words():
    print("Creality's Klipper, on a printer without a harness (K1, Ender-3 "
          "V3 KE): its errors in words")
    # (CrealityOfficial/K1_Series_Klipper, klippy/configfile.py, klippy.py)
    server, c, log = rc.mk(["error"])
    check("(the generic printer)", type(c.printer).__name__ == "Printer")
    await printing(server, c)
    await rc.job(server, tp.JobEvent.ERROR, "error", message=(
        '{"code":"key22", "msg":"No trigger on y after full movement", '
        '"values":["y"]}'))
    await parts.pause(.5)
    check("a print's error", bodies(log) == [
        "Benchy\nNo trigger on y after full movement (key22)"], log)
    words = c.printer.error_words
    for text in ("Move out of range: 0 0 999", "", "{not json",
                 '{"code": 7}', '{"code":"key1", "msg":""}'):
        check(f"left as it is: {text!r}", words(text) == text, words(text))


async def test_cancel_that_pauses():
    print("Zmod: Cancel stops the print like a pause first")
    # (ghzserg/klipper, klippy/gcode.py request_cancel, _finish_cancel and
    # extras/virtual_sdcard.py work_handler)
    ff = tp._ext("flashforge")
    for hook in (False, True):
        server, c, log = rc.mk(["paused", "cancelled", "resumed"])
        c.printer = ff.Flashforge(["zmod_color"])
        await printing(server, c)
        say(server, "!! Operation cancelled")
        await rc.job(server, tp.JobEvent.PAUSED, "paused")
        # (CANCEL_PRINT cuts the filament and parks: longer than a pause
        # is waited for)
        if hook:
            say(server, "pushraker_hook cancelled")
        await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .5)
        await rc.job(server, tp.JobEvent.CANCELLED, "cancelled")
        await parts.pause(.6)
        got = rc.titles(log)
        check("one notification: Print canceled"
              + (", by the hook" if hook else ""),
              len(got) == 1 and "ancel" in got[0], got)
    server, c, log = rc.mk(["paused"])
    c.printer = ff.Flashforge(["zmod_color"])
    await printing(server, c)
    say(server, "!! Lane 2 ran out")
    await rc.job(server, tp.JobEvent.PAUSED, "paused")
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + .6)
    check("a real pause is told", bodies(log)
          == ["Benchy\nWhy: Lane 2 ran out."], log)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            try:
                await asyncio.wait_for(t(), 90)
            except Exception as e:
                import traceback
                traceback.print_exc()
                check(name, False, repr(e))


if __name__ == "__main__":
    asyncio.run(main())
    print(f"{tp._passes} passed, {tp._failures} failed")
    sys.exit(1 if tp._failures else 0)
