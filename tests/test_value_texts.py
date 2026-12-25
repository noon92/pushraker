#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The ? of every value a template can use (value_texts.py): each one the
Objects list has, on three kinds of printer and for every notification,
and each one Set preview conditions can list, is explained, and the way
docs/design.md says.

  python3 tests/test_value_texts.py
"""

import asyncio
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
import gen_values as G  # noqa: E402

_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


# Words of the program, or that say nothing: not in an explanation
NOT_SAID = re.compile(r"\b(job\.|duration\b|None\b|null|boolean|True|False|"
                      r"harness's|parsed|etc)|\(s\)|and/or|n/a")


async def main():
    vals, _rows, _examples, cfg, _values = await G.collect()
    from pushraker import conditions, defaults, examples, i18n
    from pushraker import value_texts as V
    seen, bare, short = {}, [], []
    for expr, v in vals.items():
        for note in sorted(v["events"]) or [""]:
            text = V.about(expr, note, "Slicer")
            seen[V.key_of(expr, note)] = text
            if not text:
                bare.append((note, expr))
        if v["node"].get("info") != V.about(
                expr, sorted(v["events"])[0] if v["events"] else "",
                v["node"].get("info", "").partition("(now: ")[2]
                .partition(")")[0]) and len(v["events"]) < 2:
            short.append((expr, v["node"].get("info")))
        for item in v["node"].get("item") or []:
            for note in v["events"]:
                if not V.key_of(f"{expr}[].{item}", note):
                    bare.append((note, f"{expr}[].{item}"))
    check(f"every value of the Objects list has one ({len(vals)})",
          not bare, bare)
    check("...and shows it", not short, short[:6])
    texts = [(k, defaults.default(k)) for k in cfg.TEMPLATE] + [
        ("custom", (cfg.when_template(e["set"]["when"]), e["set"]["title"],
                    e["set"]["contents"]))
        for e in examples.examples("temperature_sensor cavity", True)]
    bare = [(key, conditions.text_of(f.path)) for key, t in texts
            for f in conditions.values(list(t))
            if not V.key_of(conditions.text_of(f.path), key)]
    check("every value the stock texts and examples use has one", not bare,
          bare)
    for expr, note, starts in (
            ("job.pauses.next.eta", "", "Estimated time of the next planned "
             "pause. Empty when no more pauses are planned."),
            ("event.unseen", "started", "Yes when this happened while "),
            ("event.kind", "bed_cooled", "How the print ended"),
            ("event.kind", "reconnected", "Whether the connection"),
            ("job.filament12.material", "", "The filament's material"),
            ('printer["temperature_sensor cavity"].temperature', "",
             "The temperature at this moment"),
            ("extruders.current.filament.material", "", "The material"),
            ("mmu.ams['0'].slots", "", "The unit's slots")):
        got = V.about(expr, note)
        check(f"{expr}: its own", got.startswith(starts), got)
    check("the remaining time of the queue says so", "remaining" in V.about(
        "job.queue.time"))
    # As docs/design.md has it
    keys = sorted(set(V.ABOUT.values()))
    said = {k: i18n.t(k, code="", method="Slicer") for k in keys}
    odd = {k: t for k, t in said.items() if k == t or not re.match(
        r"[A-Z].*[.!]( For example: )?$", t) or NOT_SAID.search(t)}
    check("each is whole sentences, without the program's own words",
          not odd, odd)
    two = {k: s for k, t in said.items() for s in re.split(r"(?<=\.) ", t)
           if re.match("(Also )?[Ee]mpty", s) and (
               s.count(" and ") or s.count(" or ") or s.count(","))
           and not s.startswith("Empty when that isn't known: ")}
    check("when it is empty: one cause in a sentence", not two, two)
    check("none is long", not [k for k, t in said.items() if len(t) > 290],
          [(k, len(t)) for k, t in said.items() if len(t) > 290])
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    code = asyncio.run(main())
    sys.stdout.flush()
    os._exit(code)
