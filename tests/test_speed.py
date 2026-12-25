#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Work pushraker doesn't do twice: what is on the printer's small
computer costs it as little as it can.

  python3 tests/test_speed.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import engine  # noqa: E402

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


def test_template_kept():
    print("A template is read once")
    when = "{% if printer.extruder.temperature > 200 %}1{% endif %}"
    made = []
    real = engine.ENV.from_string

    def from_string(*a, **k):
        made.append(a)
        return real(*a, **k)
    engine.ENV.from_string = from_string
    try:
        out = [engine.render(when, {"printer": {"extruder": {
            "temperature": t}}}) for t in (150, 250, 150, 250)]
        check("a condition looked at four times: read once",
              len(made) == 1, len(made))
        check("...each look by the values of its moment",
              out == ["", "1", "", "1"], out)
        made.clear()
        for _ in range(2):
            try:
                engine.render("{% if %}", {})
                check("a text with a mistake: refused", False)
            except engine.TemplateError:
                pass
        check("...and read again each time", len(made) == 2, len(made))
        made.clear()
        for n in range(200):
            engine.render("{{ %d }}" % n, {})
        kept = engine.compile_template.cache_info()
        check("no more than 64 kept", kept.currsize <= 64 == kept.maxsize,
              kept)
    finally:
        engine.ENV.from_string = real


if __name__ == "__main__":
    test_template_kept()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
