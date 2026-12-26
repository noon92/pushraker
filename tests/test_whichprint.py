#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""whichprint.load: a damaged print.json is no record, never an error."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from pushraker import whichprint  # noqa: E402

BAD = ('{"id":"a","file":"f","ids":{},"total":' + "9" * 400 + "}",
       "[" * 100000, "", "[]", '{"id":"a"}')
GOOD = '{"id":"a","file":"f","ids":{"job":1},"total":5,"told":"paused"}'


def main() -> int:
    failures = 0
    with tempfile.TemporaryDirectory() as work:
        path = os.path.join(work, "print.json")
        for text in BAD:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            try:
                got = whichprint.load(path)
            except Exception as e:  # noqa: BLE001
                got = e
            if got is not None:
                failures += 1
                print("FAIL", text[:40], repr(got)[:60])
        with open(path, "w", encoding="utf-8") as f:
            f.write(GOOD)
        rec = whichprint.load(path) or {}
        if rec.get("ids") != {"job": "1"} or rec.get("told") != "paused":
            failures += 1
            print("FAIL good record", rec)
    print(f"{len(BAD) + 1 - failures} passed, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
