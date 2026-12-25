# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What only a whole G-code file says: the slicer's time-left markers
(M73) and the pauses in it.

One pass whichever of the two is asked for, a piece at a time: a file can
be hundreds of MB, and on a printer it is read while the print starts.
Compiled searches find the few lines that matter; Python never sees the
others.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Collection, Dict, List, Optional, Tuple

M73 = "m73"
PAUSES = "pauses"

PIECE = 256 * 1024      # read and searched this much at a time
RX_M73 = re.compile(rb"^M73\s+(?:[^;\r\n]*?\s)?R(\d+(?:\.\d+)?)", re.I)
# Pauses the print job itself asks for, put there by the slicer ("add
# pause", "change filament") or by hand: PAUSE, M601, M226, M0, M1, M600,
# M25 (Klipper pauses on it too), Bambu Lab's M400 U1, and Orca's
# ;PAUSE_PRINT marker (followed by the printer's pause G-code).
# A marker and a command within PAUSE_MERGE bytes are one pause.
RX_PAUSE_CMD = re.compile(rb"^(PAUSE|M601|M226|M0|M1|M600|M25|M400(?=[ \t]+U1\b))"
                          rb"\b[ \t]*([^;\r\n]*)"
                          rb"(?:;[ \t]*([^\r\n]*))?", re.I)
RX_PAUSE_MARK = re.compile(rb"^;[ \t]*PAUSE_PRINT\b", re.I)
# (not "; layer_change_gcode = ...", in the settings Bambu Studio writes at
# the top of the file: with it every pause was at layer 1)
RX_LAYER = re.compile(rb"^;[ \t]*(LAYER_CHANGE\b|LAYER:[ \t]*(\d+))", re.I)
# Bambu's (Bambu Studio's and Orca's for Bambu printers): counted only in
# a file without the usual marker. Bambu's pause is M400 U1 (above).
RX_BBL_LAYER = re.compile(rb"^;[ \t]*CHANGE_LAYER\b")
RX_M117 = re.compile(rb"^M117[ \t]+([^\r\n]*)", re.I)
PAUSE_MERGE = 400

# The lines that may be one of the above, each from the line end before it:
# a search that starts with one fixed byte skips the moves in between fast.
# (upper and lower case written out: ignoring case would lose that)
_FIND = {
    M73: rb"[Mm]73[ \t]",
    PAUSES: rb";[ \t]*(?:[Ll][Aa][Yy][Ee][Rr][:_]|CHANGE_LAYER"
            rb"|[Pp][Aa][Uu][Ss][Ee]_)"
            rb"|[Pp][Aa][Uu][Ss][Ee](?![A-Za-z0-9_])"
            rb"|[Mm](?:0|1|25|117|226|400|600|601)(?![A-Za-z0-9_])",
}


def finder(want: Collection[str]) -> "re.Pattern[bytes]":
    return re.compile(rb"\n(?:" + b"|".join(
        _FIND[w] for w in sorted(want)) + rb")")


def scan(path: str, want: Collection[str],
         stop: Optional[Callable[[], bool]] = None
         ) -> Tuple[List[Tuple[int, float]], List[Dict[str, Any]]]:
    """([(byte offset, minutes left)], [{offset, layer, message, kind}]),
    in file order; what isn't in `want` stays empty. Runs in a thread.
    `stop` is asked between pieces: true ends it."""
    marks: List[Tuple[int, float]] = []
    pauses: List[Dict[str, Any]] = []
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
                if times:
                    m = RX_M73.match(line)
                    if m:
                        marks.append((pos, float(m.group(1))))
                        continue
                if not breaks:
                    continue
                m = RX_LAYER.match(line)
                if m:
                    layer = int(m.group(2)) + 1 if m.group(2) else layer + 1
                    klipper_layers = True
                    continue
                if RX_BBL_LAYER.match(line):
                    if not klipper_layers:
                        layer += 1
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
