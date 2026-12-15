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
        check("debug lines are in the file", "debug line" in text, text)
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
              '<ip> <mac> http://<removed>@h/ '
              '{"access_code": "<removed>"} Bearer <removed>')

        # Rotation: two files at most, each about 5 MB
        big = "x" * 1000
        for _ in range(11 * 1024):
            logging.info(big)
        for h in root.handlers:
            h.flush()
        names = sorted(os.listdir(d))
        check("rotation: pushraker.log and pushraker.log.1 only",
              names == ["pushraker.log", "pushraker.log.1"], names)
        check("rotation: each at most 5 MB",
              all(os.path.getsize(os.path.join(d, n)) <= hostlog.MAX_BYTES
                  for n in names))
        check("files(): older first",
              [os.path.basename(p) for p in hostlog.files()] ==
              ["pushraker.log.1", "pushraker.log"])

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
    return _failures


if __name__ == "__main__":
    run_hostlog_tests()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
