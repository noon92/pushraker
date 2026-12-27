# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the prints of the last 7 days cost: machine.cost.week and the
values beside it, for a notification that sums a week up (examples.py).

One line for each print that ended, in costs.json: when, which file, and
its cost (cost.py), None where a price or the filament used wasn't known.
Only written while a notification uses a cost, and only the last 7 days
are kept. Losing the file loses nothing but the sum."""

from __future__ import annotations
import json
import os
import time
from typing import Any, Dict, List, Optional

from . import cost as costmod

WEEK = 7 * 86400.
MOST = 1000             # prints kept
SAME = 120.             # s: an end told twice (a hook, a reconnect)


class CostLog:
    def __init__(self, path: str) -> None:
        self.path = path
        self._rows: Optional[List[List[Any]]] = None    # [ended, file, cost]
        self.currency = ""

    def rows(self) -> List[List[Any]]:
        if self._rows is None:
            self._rows = []
            try:
                with open(self.path, encoding="utf-8") as f:
                    data = json.load(f)
                self.currency = str(data.get("currency") or "")[:8]
                self._rows = [
                    [float(at), str(file),
                     None if cost is None else float(cost)]
                    for at, file, cost in data["prints"]][-MOST:]
            except (OSError, ValueError, TypeError, KeyError,
                    AttributeError, OverflowError, RecursionError):
                pass
        return self._rows

    def add(self, file: str, cost: Optional[float], currency: str = "",
            now: Optional[float] = None, ago: float = 0.) -> bool:
        """A print ended, `ago` seconds before now. False: it was here
        already."""
        now = time.time() if now is None else now
        ended, rows = now - ago, self.rows()
        if any(r[1] == file and abs(ended - r[0]) < SAME for r in rows):
            return False
        rows.append([round(ended, 1), file, cost])
        # (one from after now stays: it may be now that the clock is wrong.
        # values() leaves it out)
        rows[:] = [r for r in rows if now - WEEK <= r[0]][-MOST:]
        self.currency = currency or self.currency
        return True

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"currency": self.currency, "prints": self.rows()}, f)
        os.replace(tmp, self.path)

    def values(self, currency: str = "", now: Optional[float] = None
               ) -> Dict[str, Any]:
        now = time.time() if now is None else now
        costs = [r[2] for r in self.rows() if now - WEEK <= r[0] <= now + SAME]
        return shown(sum(c for c in costs if c is not None), len(costs),
                     sum(c is None for c in costs), currency or self.currency)


def shown(total: float, prints: int, unknown: int, currency: str
          ) -> Dict[str, Any]:
    return {"week": round(total, 2),
            "week_text": costmod.shown(total, currency),
            "week_prints": prints, "week_unknown": unknown}
