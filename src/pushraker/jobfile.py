# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What only a whole G-code file says: the slicer's time-left markers
(M73) and the pauses in it, with when each comes by the slicer's clock.

One pass whichever of the two is asked for, a piece at a time: a file can
be hundreds of MB, and on a printer it is read while the print starts.
Compiled searches find the few lines that matter; Python never sees the
others.
"""

from __future__ import annotations

import array
import bisect
import re
from typing import Any, Callable, Collection, Dict, List, Optional, Tuple

M73 = "m73"
PAUSES = "pauses"

PIECE = 256 * 1024      # read and searched this much at a time
RX_M73 = re.compile(rb"^M73\s+(?:[^;\r\n]*?\s)?R(\d+(?:\.\d+)?)", re.I)
RX_M73_DONE = re.compile(rb"[ \t]P(\d+(?:\.\d+)?)", re.I)
# Pauses the print job itself asks for, put there by the slicer ("add
# pause", "change filament") or by hand: PAUSE, M601, M226, M0, M1, M600,
# M25 (Klipper pauses on it too), Bambu Lab's M400 U1, and Orca's
# ;PAUSE_PRINT marker (followed by the printer's pause G-code).
# A marker and a command within PAUSE_MERGE bytes are one pause.
RX_PAUSE_CMD = re.compile(rb"^(PAUSE|M601|M226|M0|M1|M600|M25|M400(?=[ \t]+U1\b))"
                          rb"\b[ \t]*([^;\r\n]*)"
                          rb"(?:;[ \t]*([^\r\n]*))?", re.I)
RX_M0_TIME = re.compile(rb"^(?:[SP]\d+(?:\.\d+)?(?:[ \t]+|$))+", re.I)
RX_PAUSE_MARK = re.compile(rb"^;[ \t]*PAUSE_PRINT\b", re.I)
# (not "; layer_change_gcode = ...", in the settings Bambu Studio writes at
# the top of the file: with it every pause was at layer 1)
RX_LAYER = re.compile(rb"^;[ \t]*(LAYER_CHANGE\b|LAYER:[ \t]*(\d+))", re.I)
# Bambu's (Bambu Studio's and Orca's for Bambu printers): counted only in
# a file without the usual marker. Bambu's pause is M400 U1 (above).
RX_BBL_LAYER = re.compile(rb"^;[ \t]*CHANGE_LAYER\b")
RX_M117 = re.compile(rb"^M117[ \t]+([^\r\n]*)", re.I)
PAUSE_MERGE = 400
# Cura's clock: the seconds printed so far, at each layer's end
RX_ELAPSED = re.compile(rb"^;[ \t]*TIME_ELAPSED:[ \t]*(\d+(?:\.\d+)?)", re.I)

# The lines that may be one of the above, each from the line end before it:
# a search that starts with one fixed byte skips the moves in between fast.
# (upper and lower case written out: ignoring case would lose that)
_FIND = {
    M73: rb"[Mm]73[ \t]",
    # (M73 too: when each pause comes)
    PAUSES: rb"[Mm]73[ \t]"
            rb"|;[ \t]*(?:[Ll][Aa][Yy][Ee][Rr][:_]|CHANGE_LAYER|TIME_ELAPSED:"
            rb"|[Pp][Aa][Uu][Ss][Ee]_)"
            rb"|[Pp][Aa][Uu][Ss][Ee](?![A-Za-z0-9_])"
            rb"|[Mm](?:0|1|25|117|226|400|600|601)(?![A-Za-z0-9_])",
}


def finder(want: Collection[str]) -> "re.Pattern[bytes]":
    return re.compile(rb"\n(?:" + b"|".join(
        _FIND[w] for w in sorted(want)) + rb")")


class Clock:
    """The slicer's own time at any place in the file, from its markers:
    M73 P (percent done) and R (minutes left), or Cura's ;TIME_ELAPSED.
    Between two of them, by the bytes."""

    def __init__(self) -> None:
        # (8 bytes each: a long print has thousands of layers)
        self._at = array.array("q")         # byte offsets...
        self._left = array.array("d")       # ...the minutes left there
        self._done = array.array("d")       # ...and percent (or seconds) done
        self._cura = False
        self.layers = array.array("q")      # where layer 1, 2, 3... begins

    def m73(self, offset: int, left: float, done: float) -> None:
        if self._at:
            if left > self._left[-1] or done < self._done[-1] or \
                    (left, done) == (self._left[-1], self._done[-1]):
                return                      # (one set back: not followed)
        self._add(offset, left, done)

    def elapsed(self, offset: int, secs: float) -> None:
        if not self._at:
            self._cura = True
            self._add(min(offset - 1, self.layers[0] if self.layers else 0),
                      0., 0.)
        # (M73 says it already)
        if self._cura and offset > self._at[-1] and secs >= self._done[-1]:
            self._add(offset, 0., secs)

    def _add(self, offset: int, left: float, done: float) -> None:
        self._at.append(offset)
        self._left.append(left)
        self._done.append(done)

    def layer(self, number: int, offset: int) -> None:
        if number == len(self.layers) + 1:
            self.layers.append(offset)

    def total(self, estimate: float = 0.) -> float:
        """Seconds for the whole print. `estimate`: the slicer's, to the
        second; the first M73 has it in whole minutes only."""
        if len(self._at) < 2:
            return 0.
        if self._cura:
            return self._done[-1]
        # (rounded down: 11 is anything up to 12)
        first = self._left[0] * 60.
        return estimate if 0. <= estimate - first < 60. else first + 30.

    def _secs(self, i: int, total: float) -> float:
        """Printed at marker i. Both numbers are rounded down, and a marker
        is written where one of them changes: exact there."""
        if self._cura:
            return self._done[i]
        by_left = total - (self._left[i] + 1.) * 60.
        by_done = total * self._done[i] / 100.
        if by_done > by_left + 60.:
            by_done = 0.                    # (the percent isn't of the time)
        return min(total, max(0., by_left, by_done))

    def at(self, offset: int, estimate: float = 0.) -> Optional[float]:
        """Seconds of printing before this place; None when the markers
        don't say."""
        total = self.total(estimate)
        if total <= 0. or offset > self._at[-1] and not self._cura \
                and self._left[-1] >= 1.:
            return None
        i = bisect.bisect_right(self._at, offset)
        if i == 0:
            return 0.
        secs = self._secs(i - 1, total)
        if i < len(self._at):
            secs += (self._secs(i, total) - secs) * (
                offset - self._at[i - 1]) / (self._at[i] - self._at[i - 1])
        return secs


class Pauses(List[Dict[str, Any]]):
    """The file's pauses, and the slicer's clock over it."""

    def __init__(self, *a: Any) -> None:
        super().__init__(*a)
        self.clock = Clock()


def scan(path: str, want: Collection[str],
         stop: Optional[Callable[[], bool]] = None
         ) -> Tuple[List[Tuple[int, float]], List[Dict[str, Any]]]:
    """([(byte offset, minutes left)], [{offset, layer, message, kind}]),
    in file order; what isn't in `want` stays empty. Runs in a thread.
    The pauses (Pauses) come with the slicer's clock.
    `stop` is asked between pieces: true ends it."""
    marks: List[Tuple[int, float]] = []
    pauses = Pauses()
    clock = pauses.clock
    if not want:
        return marks, pauses
    times, breaks = M73 in want, PAUSES in want
    find = finder(want).finditer
    layer = 0
    klipper_layers = False
    m117 = (b"", -10 ** 9)      # last M117 text and where
    at = 0                      # where the piece begins in the file
    starts = True               # ...and whether a line begins there
    with open(path, "rb") as f:
        while not (stop is not None and stop()):
            data = f.read(PIECE)
            if not data:
                break
            # ...up to a line's end (its limit: a file with no line ends
            # isn't read whole into memory)
            data += f.readline(PIECE)
            size = len(data)
            ended = data.endswith(b"\n")
            shift = at
            if starts:
                data, shift = b"\n" + data, at - 1
            for hit in find(data):
                begin = hit.start() + 1
                if begin >= len(data):
                    continue
                end = data.find(b"\n", begin)
                line = data[begin:end if end >= 0 else len(data)]
                pos = shift + begin
                m = RX_M73.match(line)
                if m:
                    if times:
                        marks.append((pos, float(m.group(1))))
                    if breaks:
                        done = RX_M73_DONE.search(line, 3, m.end())
                        clock.m73(pos, float(m.group(1)),
                                  float(done.group(1)) if done else 0.)
                    continue
                if not breaks:
                    continue
                m = RX_LAYER.match(line)
                if m:
                    layer = int(m.group(2)) + 1 if m.group(2) else layer + 1
                    if not klipper_layers:
                        clock.layers = array.array("q")
                    klipper_layers = True
                    clock.layer(layer, pos)
                    continue
                if RX_BBL_LAYER.match(line):
                    if not klipper_layers:
                        layer += 1
                        clock.layer(layer, pos)
                    continue
                m = RX_ELAPSED.match(line)
                if m:
                    clock.elapsed(pos, float(m.group(1)))
                    continue
                m = RX_M117.match(line)
                if m:
                    m117 = (m.group(1).strip(), pos)
                    continue
                if RX_PAUSE_MARK.match(line):
                    if not pauses or \
                            pos - pauses[-1]["offset"] > PAUSE_MERGE:
                        pauses.append(dict(offset=pos, layer=layer,
                                           message="", kind=""))
                    continue
                m = RX_PAUSE_CMD.match(line)
                if not m:
                    continue
                kind = ("filament change"
                        if m.group(1).upper() == b"M600" else "")
                msg = (m.group(3) or b"").strip()
                if not msg and m.group(1).upper() in (b"M0", b"M1"):
                    # (Marlin's "M0 S30 Insert the magnets")
                    msg = RX_M0_TIME.sub(b"", m.group(2)).strip()
                if not msg and pos - m117[1] <= PAUSE_MERGE:
                    msg = m117[0]
                text = msg.decode("utf-8", "replace")
                if pauses and pos - pauses[-1]["offset"] <= PAUSE_MERGE \
                        and not pauses[-1]["kind"]:
                    pauses[-1].update(message=pauses[-1]["message"] or text,
                                      kind=kind)
                    continue
                pauses.append(dict(offset=pos, layer=layer, kind=kind,
                                   message=text))
            at += size
            starts = ended
    return marks, pauses
