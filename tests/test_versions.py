#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Which version is newer (versions.py), and what goes by it: Pushraker's
own update, a plugin's that needs a certain Pushraker, a backup's origin.

  python3 tests/test_versions.py
"""

import itertools
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
from pushraker import __version__, extensions, selfupdate, settings  # noqa: E402
from pushraker import versions as v  # noqa: E402

_passes = _failures = 0

# Oldest first; the versions in one line are the same one
IN_ORDER = [
    ["0.4.4.1"], ["0.4.8", "v0.4.8"], ["0.5.0.dev3"], ["0.5.0.dev10"],
    ["0.5.0a1", "0.5.0-alpha.1"], ["0.5.0b1", "0.5b1"],
    ["0.5.0b2.dev1"],
    ["0.5.0b2", "0.5.0b2+architecture.12", "0.5.0-beta.2"], ["0.5.0b10"],
    ["0.5.0rc1"], ["0.5.0", "0.5", "0.5.0+test1", "0.5.0+9.9.9"],
    ["0.5.0.post1"], ["0.5.0.1"], ["0.5.1.dev1"], ["0.5.1"], ["0.5.10"],
    ["0.10.0"], ["1"], ["1.0.0.0.1"]]
ODD = ["", "x", "latest", "1.x", "0.5.0-3-gabcdef", None, "1..2", "+1"]


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def main():
    flat = [(n, x) for n, same in enumerate(IN_ORDER) for x in same]
    wrong = [(a, b) for (i, a), (j, b) in itertools.product(flat, flat)
             if v.newer(a, b) != (i > j)]
    check("betas, dev, local and released versions, each against each",
          not wrong, wrong)
    check("what isn't a version is never newer, nor older, and comes first "
          "in a list", not any(v.newer(o, "0.5.0") or v.newer("0.5.0", o)
                               for o in ODD)
          and sorted(["0.5.0", "x", "0.0"], key=v.order)[0] == "x")
    check("Pushraker's own update and the plugins' go by it",
          extensions.newer is v.newer
          and selfupdate.newer("0.5.0", "0.5.0b2+architecture.1")
          and not selfupdate.newer("0.5.0", "0.5.0+test1"))

    def fits(ours, need):
        return extensions.Registry(None, version=ours, dev=False).compatible(
            {"requires_pushraker": need})
    got = {(o, n): fits(o, n) for o in (
        "0.4.8", "0.5.0b1", "0.5.0b2", "0.5.0b2+architecture.12", "0.5.0b3",
        "0.5.0", "0.5.0+test1", "0.5.1") for n in ("0.5.0b2", "0.5.0")}
    check("a plugin that needs 0.5.0b2: from b2 on, 0.5.0 too",
          [o for (o, n), ok in got.items() if n == "0.5.0b2" and not ok]
          == ["0.4.8", "0.5.0b1"], got)
    check("...one that needs 0.5.0: not in its betas",
          [o for (o, n), ok in got.items() if n == "0.5.0" and ok]
          == ["0.5.0", "0.5.0+test1", "0.5.1"], got)
    check("...one that asks for nothing: always; for something unreadable: "
          "no", fits("0.5.0", "") and not fits("0.5.0", "soon"))
    released = re.match(r"[\d.]+\d", __version__).group(0)
    reg = extensions.Registry(None, version=released, dev=False)
    late = [e["id"] for e in extensions.load_catalog().values()
            if not reg.compatible(e)]
    check(f"everything offered with {__version__} fits {released} too",
          not late, late)

    def notes(theirs, ours):
        return settings.import_notes(
            {"from": {"pushraker": theirs}}, ours, "")
    check("a file from a beta, in the release: older; from the same: "
          "nothing said",
          notes("0.5.0b2", "0.5.0") == ["From Pushraker 0.5.0b2 (older)."]
          and notes("0.5.0", "0.5.0b2") == ["From Pushraker 0.5.0 (newer)."]
          and notes("0.5.0+test1", "0.5.0") == [],
          (notes("0.5.0b2", "0.5.0"), notes("0.5.0", "0.5.0b2")))
    check("a backup of a 0.5.0 beta knows 0.5's settings",
          "limit" in settings.backup_knows({}, "0.5.0b1")
          and "limit" not in settings.backup_knows({}, "0.4.8"))
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
