#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Notification history of what was on its way when Pushraker ended: said
once, for the right ones, and never of one that arrived (each was found by
breaking it on purpose).

  python3 tests/test_unnoticed_history.py"""

import json
import os
import shutil
import sys
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import diskroom, history  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok else f": {detail!r}"))


def begun(h, title, *waiting):
    e = h.start("complete", "complete", "Print complete", title, "", [])
    for n in waiting:
        e.waiting[n] = {"dest": n, "name": n, "type": "ntfy", "title": title,
                        "body": ""}
    return e


def has_it(e, name):
    e.waiting.pop(name, None)
    e.add({"dest": name, "name": name, "ok": True, "tries": 1, "cause": "",
           "at": 1., "log": [], "picture": "", "card": None})


def is_open(e):
    return os.path.exists(os.path.join(e.folder, "open.json"))


def said(h, title):
    return [(s["name"], s["ok"], s["cause"]) for e in h.entries()
            if e["title"] == title for s in e["sends"]]


def main():
    folder = tempfile.mkdtemp()
    h = history.History(folder)
    e = begun(h, "slow", "A", "B")
    h.keep_open(e)
    check("one that is on its way for long is kept for the next start",
          is_open(e))
    has_it(e, "A")
    h.finish(e, False)
    with open(os.path.join(e.folder, "open.json"), encoding="utf-8") as f:
        waits = [x["name"] for x in json.load(f)["waiting"]]
    check("one has it: only the other is kept as on its way", waits == ["B"],
          waits)
    has_it(e, "B")
    h.finish(e)
    check("all have it: nothing is left to say", not is_open(e))
    h.keep_open(e)              # (its thread was only now at it)
    check("...nor put there again by a thread that comes late",
          not is_open(e))
    e = begun(h, "through", "A")
    h.keep_open(e)
    has_it(e, "A")
    h.keep_open(e)
    check("nobody waits any more: not kept", not is_open(e))
    h.finish(e)
    e = begun(h, "stopped", "A")
    e.stopped()
    e.stopped()
    h.finish(e, False)
    check("stopped twice: said once", said(h, "stopped") == [
        ("A", False, history.STOPPED)], said(h, "stopped"))
    h.finish(e)

    killed = begun(h, "killed", "A", "B")
    has_it(killed, "A")
    h.keep_open(killed)
    again = history.History(folder)     # (the next start)
    mine = begun(again, "mine", "A")
    again.keep_open(mine)
    listed = again.index()
    check("after a kill: who has it, and who was cut off", sorted(said(
        again, "killed")) == [("A", True, ""), ("B", False, history.STOPPED)],
        said(again, "killed"))
    check("...listed as the notification it is",
          (killed.id, "complete") in listed and "rid.complete" in
          os.listdir(killed.folder), (listed, os.listdir(killed.folder)))
    check("one of this start that is still on its way isn't said to be cut "
          "off", said(again, "mine") == [] and is_open(mine),
          said(again, "mine"))
    with mock.patch.object(diskroom, "low", lambda *_a: True):
        full = history.Entry(again, "complete", "complete", "x", "full", "",
                             [])
        with again._lock:
            again._open.add(full)
        full.waiting["A"] = {"dest": "A", "name": "A"}
        again.keep_open(full)
        check("a disk that is almost full: nothing written for it",
              not os.path.exists(full.folder))
    shutil.rmtree(folder, ignore_errors=True)
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
