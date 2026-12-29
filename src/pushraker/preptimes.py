# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How long this printer really takes to prepare a print (heating, homing,
calibrations), measured from the print's start to its first layer, for the
ETA before printing begins. One print like the one that starts is used as
it is, two by their average, more by the middle one (one odd print doesn't
move it: of only one or two, one over ODD times the harness's own is left
out). From three on, whenever they would have been further off than
the harness's own prep_minutes, those are used.

Which prints are alike: the same printer, the same calibrations (`what`),
and a bed that had about as far to heat, to about the same temperature.

One small file a printer (prep.json), written once a print. No file names
in it: nothing says what was printed."""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, NamedTuple, Optional

KEEP = 80               # measurements a printer, the newest
USE = 5                 # ...of those alike: the newest
ENOUGH = 3              # fewer alike can't agree: never told by itself
BED_NEAR = 12.          # °C, how far the beds had to heat
TARGET_NEAR = 10.       # °C, the beds' temperatures for the print
SHORTEST, LONGEST = 5., 3 * 3600.       # s: anything else isn't a preparation
CLEARLY = .7            # this much of the harness's own error, at most
ODD = 3.                # times the harness's own: not taken from so few prints
AGREE, AGREE_PART = 60., .15    # s, share: this close is the same time


class Expected(NamedTuple):
    secs: float                 # from the print's start to its first layer
    rest: Optional[float]       # ...from the end of its calibrations
    sure: bool                  # they agree: good enough to tell by itself


def number(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if -1e6 < v < 1e6 else None


def _near(a: Optional[float], b: Optional[float], most: float) -> bool:
    return a is b or (a is not None and b is not None and abs(a - b) <= most)


def alike(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    if a["what"] != b["what"] or \
            not _near(a["target"], b["target"], TARGET_NEAR):
        return False

    def to_heat(x: Dict[str, Any]) -> Optional[float]:
        # (no temperature known for the print: how warm the bed was)
        if x["bed"] is None or x["target"] is None:
            return x["bed"]
        return max(0., x["target"] - x["bed"])
    return _near(to_heat(a), to_heat(b), BED_NEAR)


# (not Python's statistics: it brings fractions and decimal along, 0.3 MB of
# a small printer's memory for this)
def _middle(times: List[float]) -> float:
    """The one in the middle; the lower of two."""
    return sorted(times)[(len(times) - 1) // 2]


def _median(times: List[float]) -> float:
    """...or their average."""
    return (_middle(times) + sorted(times)[len(times) // 2]) / 2


def _off(times: List[float], told: List[float], without: int = -1) -> float:
    return sum(abs(a - b) for i, (a, b) in enumerate(zip(times, told))
               if i != without)


def _others(times: List[float]) -> List[float]:
    """What each one would have been told as, going by the others."""
    return [_middle(times[:i] + times[i + 1:])
            for i in range(len(times))]


def clearly_better(times: List[float], usual: float) -> bool:
    """Whether going by the others would have been clearly closer than the
    usual: else they vary by something not known here, or it is right."""
    mid = _median(times)
    # (one odd one out, where that can be told, says nothing)
    odd = max(range(len(times)), key=lambda i: abs(times[i] - mid)) \
        if len(times) > ENOUGH else -1
    return _off(times, _others(times), odd) <= \
        CLEARLY * _off(times, [usual] * len(times), odd)


class PrepTimes:
    def __init__(self, path: str) -> None:
        self.path = path
        self.took: List[Dict[str, Any]] = []        # the newest last
        # The print followed last, for templates (over a restart too):
        # "print" (its id), "took", "usual" (seconds, None: not known)
        self.last: Dict[str, Any] = {}
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            took, last = data["took"], data.get("last")
            if isinstance(last, dict):
                self.last = {"print": str(last.get("print") or ""),
                             **{k: number(last.get(k))
                                for k in ("took", "usual")}}
            for t in took[-KEEP:]:
                secs = number(t["secs"])
                if secs is not None and SHORTEST <= secs <= LONGEST:
                    self.took.append(dict(
                        what=str(t["what"]), secs=secs,
                        **{k: number(t.get(k))
                           for k in ("bed", "target", "rest")}))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, AttributeError,
                RecursionError) as e:
            # (measured again, a few prints from now)
            self.took, self.last = [], {}
            logging.info("[pushraker] %s can't be used: %s", path, e)

    def add(self, like: Dict[str, Any], secs: float,
            rest: Optional[float] = None) -> bool:
        if not SHORTEST <= secs <= LONGEST:
            return False
        self.took = self.took[-(KEEP - 1):] + [dict(
            what=like["what"], bed=like["bed"], target=like["target"],
            secs=round(secs, 1), rest=None if rest is None
            else round(max(0., rest), 1))]
        return True

    def text(self) -> str:
        return json.dumps({"took": self.took, "last": self.last})

    def save(self, text: str) -> None:
        """(in a thread) A power cut can leave it empty: measured again."""
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".part"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, self.path)
        except OSError as e:
            logging.warning("[pushraker] can't write %s: %s", self.path, e)

    def known(self, printer: str) -> bool:
        """Whether this printer (the start of `what`) has been measured."""
        return any(t["what"].split("|")[0] == printer for t in self.took)

    def usual(self, like: Dict[str, Any]) -> Optional[float]:
        """How long the prints like this one usually took, whatever the
        harness says; None: there was none yet."""
        times = [t["secs"] for t in self.took if alike(t, like)][-USE:]
        return _median(times) if times else None

    def expect(self, like: Dict[str, Any],
               usual: float) -> Optional[Expected]:
        """How long the print `like` should take to prepare; None: go by
        `usual`, the harness's own seconds (0: it has none)."""
        near = [t for t in self.took if alike(t, like)][-USE:]
        if usual and len(near) < ENOUGH:
            # (the printer waited for somebody, once: the next prints' ETA
            # would be hours off)
            near = [t for t in near if t["secs"] <= ODD * usual]
        times = [t["secs"] for t in near]
        if not times:
            return None
        secs = _median(times)     # (of two: their average)
        close = max(AGREE, secs * AGREE_PART)
        agree = sum(abs(t - secs) <= close for t in times)
        sure = agree >= ENOUGH
        # (over the harness's own only when all but one of them agree)
        if usual and len(times) >= ENOUGH and (
                agree < max(ENOUGH, len(times) - 1)
                or not clearly_better(times, usual)):
            return None
        rests = [t["rest"] for t in near if t["rest"] is not None]
        return Expected(secs, _median(rests)
                        if len(rests) >= min(ENOUGH, len(times)) else None,
                        sure)
