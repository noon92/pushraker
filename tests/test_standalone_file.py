#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""standalone.json read and written (standalone/host.py): the printers are
never lost to a damaged file.

  python3 tests/test_standalone_file.py
"""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker.standalone import host as H  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  PASS  {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


def made(d):
    """A Pushraker with one printer, saved twice (so there is a copy with
    the printer in it)."""
    h = H.Host(d)
    h.conf["printers"] = [{"id": "a", "name": "One"}]
    h.save()
    h.conf["language"] = "en"
    h.save()
    return os.path.join(d, H.CONFIG)


def test_damaged_file_keeps_the_good_copy():
    print("a damaged file, then a save stopped before its end")
    with tempfile.TemporaryDirectory() as d:
        path = made(d)
        with open(path, "wb") as f:
            f.write(b"\0" * 300)                # (a power cut)
        h = H.Host(d)
        check("started from the copy", len(h.conf["printers"]) == 1)
        real = os.replace

        def stopped(*_a):
            raise OSError("stopped")
        os.replace = stopped
        try:
            h.save()
        except OSError:
            pass
        finally:
            os.replace = real
        try:
            again = len(H.Host(d).conf["printers"])
        except SystemExit as e:
            again = str(e)
        check("it still starts, with its printer", again == 1, again)
        h.save()
        with open(path, encoding="utf-8") as f:
            check("and the next save is whole",
                  len(json.load(f)["printers"]) == 1)


def test_saved_by_notepad():
    print("standalone.json saved by an editor that puts a mark in front")
    with tempfile.TemporaryDirectory() as d:
        h = H.Host(d)
        h.conf["printers"] = [{"id": "a", "name": "One"}]
        h.save()
        path = os.path.join(d, H.CONFIG)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8-sig") as f:
            f.write(text)
        check("is read, not taken for damage",
              len(H.Host(d).conf["printers"]) == 1)


if __name__ == "__main__":
    test_damaged_file_keeps_the_good_copy()
    test_saved_by_notepad()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
