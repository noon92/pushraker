#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone's own log (standalone/hostlog.py): the file, each line's
printer, rotation at 5 MB into two files, and the scrubbed copy that
diagnostics add.

  python3 tests/test_hostlog.py
"""

import asyncio
import io
import logging
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker.standalone import hostlog  # noqa: E402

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


def run_hostlog_tests():
    root = logging.getLogger()
    before = list(root.handlers), root.level
    d = tempfile.mkdtemp(prefix="hostlog_")
    try:
        hostlog.setup(d)
        log = os.path.join(d, "pushraker.log")
        check("setup: pushraker.log in the data folder",
              hostlog.path == log and os.path.isfile(log))

        from pushraker import debuglog
        check("standard by default", debuglog.debug is False)
        logging.debug("[pushraker] debug line (standard)")
        debuglog.set_debug(True)
        check("debug logging kept (a file in the data folder)",
              os.path.isfile(os.path.join(d, "debug_log")))
        logging.debug("[pushraker] debug line")

        async def printer_task():
            # A task started while a printer's name is set keeps it
            logging.info("[pushraker] sent to ntfy")

        async def main():
            hostlog.PRINTER.set("Neptune")
            t = asyncio.ensure_future(printer_task())
            hostlog.PRINTER.set("")
            await t
        asyncio.run(main())
        for h in root.handlers:
            h.flush()
        text = open(log, encoding="utf-8").read()
        check("debug logging: debug lines are in the file; standard: not",
              "debug line\n" in text and "(standard)" not in text, text)
        check("a line names its printer, inherited by its tasks",
              "[Neptune] root: [pushraker] sent to ntfy" in text, text)
        check("a line with no printer says -", "[-] root: [pushraker] "
              "debug line" in text, text)

        check("scrub: webhook key, IP, MAC, URL login, JSON secret, Bearer",
              hostlog.scrub(
                  'GET /p/x/server/pushraker/hook?key=abc123 from '
                  '10.6.9.107 aa:bb:cc:dd:ee:ff http://u:pw@h/ '
                  '{"access_code": "73404123"} Bearer tk_secret') ==
              'GET /p/x/server/pushraker/hook?key=<removed> from '
              '<ip> <mac> http://<removed>@<host>/ '
              '{"access_code": "<removed>"} Bearer <removed>')

        # The recording (debug logging): a printer's changes, throttled
        rec = debuglog.Recorder("neptune")
        rec.notification("notify_status_update", [{
            "mmu": {"operation": "toolchange"},
            "toolhead": {"position": [1, 2, 3]},
            "motion_report": {"live_position": [1, 2]}}, 1.0])
        # A sensor's group of readings, four times a second: one kept
        for n in range(4):
            rec.notification("notify_status_update", [{
                "remote_temp": {"chamber": {"temp": 24.1, "age": n / 4}},
                "print_stats": {"info": {"current_layer": n}}}, 1.0])
        rec.notification("notify_gcode_response", ["// Tool change requested"])
        rec.notification("notify_proc_stat_update", [{}])
        for h in root.handlers + debuglog.recording_log.handlers:
            h.flush()
        text = open(log, encoding="utf-8").read()
        check("debug logging records a printer's changes and console "
              "lines (positions and proc stats left out)",
              '"status", {"mmu": {"operation": "toolchange"}}' in text
              and '"console", "// Tool change requested"' in text
              and "live_position" not in text and "position" not in
              text.split("REC [neptune]")[-1].split("console")[0]
              and "proc_stat" not in text, text[-600:])
        check("a group of readings arriving many times a second is "
              "recorded once in a few seconds; whole-number states at once",
              text.count('"remote_temp"') == 1
              and text.count('"current_layer"') == 4, text[-900:])

        # The maximum size: 150 MB by default (two files of half), set
        # by the page, kept, and never over half the free space
        check("debug log: 150 MB by default, half in each file",
              debuglog.debug_mb == 150 and debuglog._debug_bytes()
              <= 75 * 1024 * 1024, debuglog._debug_bytes())
        debuglog.set_mb("40")
        try:
            debuglog.set_mb("3")
            small = False
        except ValueError:
            small = True
        _free, debuglog.free_mb = debuglog.free_mb, lambda: 30
        tight = debuglog._debug_bytes()
        debuglog.free_mb = _free
        check("...set to 40: 20 MB a file, applied at once; 3 refused; "
              "with 30 MB free, half of that",
              debuglog.debug_mb == 40 and small
              and debuglog.handler.maxBytes == 20 * 1024 * 1024
              and tight == 15 * 1024 * 1024 // 2,
              (debuglog.debug_mb, debuglog.handler.maxBytes, tight))
        # Debug: back to standard with the file over
        # 5 MB: rotated at once, then 5 MB a file
        big = "x" * 1000
        for _ in range(8 * 1024):
            logging.info(big)
        for h in root.handlers:
            h.flush()
        check("debug logging: one file past 5 MB (20 MB a file here)",
              os.path.getsize(log) > 5 * 1024 * 1024
              and not os.path.isfile(log + ".1"),
              os.path.getsize(log))
        debuglog.set_debug(False)
        check("back to standard over 5 MB: rotated at once",
              os.path.isfile(log + ".1") and os.path.getsize(log) < 1024 * 1024,
              (os.path.getsize(log), os.path.isfile(log + ".1")))
        check("...and the choice no longer kept",
              not os.path.isfile(os.path.join(d, "debug_log")))
        for _ in range(11 * 1024):
            logging.info(big)
        for h in root.handlers:
            h.flush()
        # (debug_log_mb: the kept maximum size, beside the data here)
        names = sorted(n for n in os.listdir(d) if n != "debug_log_mb")
        check("rotation: pushraker.log and pushraker.log.1 only",
              names == ["pushraker.log", "pushraker.log.1"], names)
        check("rotation: each at most 5 MB",
              all(os.path.getsize(os.path.join(d, n)) <= hostlog.MAX_BYTES
                  for n in names))
        check("files(): older first",
              [os.path.basename(p) for p in hostlog.files()] ==
              ["pushraker.log.1", "pushraker.log"])

        # A request's line (aiohttp's access log) never holds an incoming
        # webhook's key
        logging.getLogger("aiohttp.access").info(
            '%s "%s" 200', "10.0.0.7",
            "POST /p/u1/server/pushraker/hook?key=SECRETKEY123&x=1 HTTP/1.1")
        for h in root.handlers:
            h.flush()
        with open(log, encoding="utf-8") as f:
            text = f.read()
        check("a request's line: the incoming webhook's key left out",
              "SECRETKEY123" not in text
              and "hook?key=<removed>&x=1" in text, text[-300:])

        # ...nor the key of a Mute this print link, nor the page's own
        for line in ("GET /p/u1/server/pushraker/mute_print?k=MUTEKEY12345 "
                     "HTTP/1.1",
                     "POST /p/u1/server/pushraker/mute_press?x=1&k="
                     "MUTEKEY12345 HTTP/1.1",
                     "POST /p/u1/server/pushraker/test?pk=PAGEKEY12345&a=1 "
                     "HTTP/1.1"):
            logging.getLogger("aiohttp.access").info(
                '%s "%s" 200', "10.0.0.7", line)
        for h in root.handlers:
            h.flush()
        with open(log, encoding="utf-8") as f:
            text = f.read()
        check("a request's line: a mute link's key and the page's key left "
              "out, the rest as it was",
              "MUTEKEY12345" not in text and "PAGEKEY12345" not in text
              and "mute_print?k=<removed> HTTP" in text
              and "mute_press?x=1&k=<removed>" in text
              and "test?pk=<removed>&a=1" in text, text[-500:])

        # A printer's diagnostics .zip with the logs added, scrubbed
        logging.info("[pushraker] from 192.168.0.5 key=zzz")
        for h in root.handlers:
            h.flush()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("README.txt", "printer's own")
        out = hostlog.add_to(buf.getvalue())
        with zipfile.ZipFile(io.BytesIO(out)) as z:
            names = z.namelist()
            last = z.read("standalone-logs/pushraker.log").decode()
        check("add_to: the printer's files kept, both logs added",
              names == ["README.txt", "standalone-logs/pushraker.log.1",
                        "standalone-logs/pushraker.log"], names)
        check("add_to: scrubbed", "192.168.0.5" not in last
              and "key=<removed>" in last)
    finally:
        for h in list(root.handlers):
            if h not in before[0]:
                root.removeHandler(h)
                h.close()
        root.setLevel(before[1])
        hostlog.path = None
        from pushraker import debuglog
        debuglog.set_debug(False)
        debuglog.state_file = ""
        for h in list(debuglog.recording_log.handlers):
            debuglog.recording_log.removeHandler(h)
        debuglog.handler = None
    return _failures


def run_held_change_tests():
    """A change the thinning held back is written later, not lost."""
    from pushraker import debuglog
    was = debuglog.debug
    debuglog.debug = True
    try:
        out = []
        r = debuglog.Recorder()
        r.write = lambda kind, data: out.append((kind, data))
        r.status({"extruder": {"target": 150.0}})
        r.status({"extruder": {"target": 220.0}})
        check("a second change inside the window: held, not written yet",
              out == [("status", {"extruder": {"target": 150.0}})], out)
        r.last[("extruder", "target")] -= 1000
        r.status({"fan": {"on": True}})
        check("...and written with the next update once its time is up",
              out[-1] == ("status", {"extruder": {"target": 220.0},
                                     "fan": {"on": True}})
              and not r.pending, (out[-1], r.pending))
    finally:
        debuglog.debug = was


def run_write_progress_tests():
    """write_to's moved(done, total): called as the log goes in, and a
    way to stop (a cancelled download): raising from it ends the write
    and leaves the .zip closable."""
    print("the log into a download: progress and stopping")
    was = hostlog.path
    with tempfile.TemporaryDirectory() as tmp:
        hostlog.path = os.path.join(tmp, "pushraker.log")
        with open(hostlog.path, "w") as f:
            f.write("a line of the log\n" * 40000)
        try:
            seen = []
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                n = hostlog.write_to(z, moved=lambda d, t: seen.append((d, t)))
            check("progress reported piece by piece, up to the whole",
                  n == 1 and len(seen) > 2 and seen[-1][0] == seen[-1][1]
                  and seen[0][0] < seen[-1][0], seen[:2] + seen[-1:])

            class Stop(Exception):
                pass

            def stop(d, t):
                raise Stop()
            buf = io.BytesIO()
            stopped = False
            try:
                with zipfile.ZipFile(buf, "w") as z:
                    try:
                        hostlog.write_to(z, moved=stop)
                    except Stop:
                        stopped = True
            except Exception as e:
                stopped = repr(e)
            check("stopped from moved(): the write ends, the .zip closes",
                  stopped is True, stopped)
        finally:
            hostlog.path = was


if __name__ == "__main__":
    run_hostlog_tests()
    run_held_change_tests()
    run_write_progress_tests()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
