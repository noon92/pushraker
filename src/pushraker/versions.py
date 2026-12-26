# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Which of two versions is newer: Pushraker's own, its harnesses' and
plugins', a backup's. The one place that compares them.

As Python's packages order them: 0.5.0.dev3, 0.5.0a1, 0.5.0b1, 0.5.0b2,
0.5.0rc1, 0.5.0, 0.5.0.post1, 0.5.1. What stands after a + (a test
build's name: 0.5.0+test1) doesn't count, and 1.2 is 1.2.0."""

from __future__ import annotations

import re
from typing import Any, Tuple

_RX = re.compile(
    r"v?(?P<numbers>\d+(?:\.\d+)*)"
    r"(?:[-_.]?(?P<stage>alpha|beta|preview|pre|a|b|c|rc)[-_.]?(?P<nth>\d*))?"
    r"(?:[-_.]?post[-_.]?(?P<post>\d*))?"
    r"(?:[-_.]?dev[-_.]?(?P<dev>\d*))?", re.I)
_STAGES = {"alpha": 0, "a": 0, "beta": 1, "b": 1}   # (the others: 2)

Key = Tuple[Tuple[int, ...], Tuple[int, int, int, int, int]]
# Older than any version there is
NONE: Key = ((), (0, 0, 0, 0, 0))


def key(version: Any) -> Key:
    """A version for comparing. ValueError when it isn't one."""
    m = _RX.fullmatch(str(version).strip().split("+")[0])
    if not m:
        raise ValueError(f"not a version: {version!r}")
    numbers = [int(x) for x in m["numbers"].split(".")]
    while numbers and not numbers[-1]:
        numbers.pop()
    dev = (0, int(m["dev"] or 0)) if m["dev"] is not None else (1, 0)
    if m["stage"]:
        stage = (_STAGES.get(m["stage"].lower(), 2), int(m["nth"] or 0))
    elif m["dev"] is not None and m["post"] is None:
        stage = (-1, 0)     # (before its first alpha)
    else:
        stage = (3, 0)
    post = int(m["post"] or 0) + 1 if m["post"] is not None else 0
    return tuple(numbers), stage + (post,) + dev


def order(version: Any) -> Key:
    """key(), for a list: what isn't a version comes before all others."""
    try:
        return key(version)
    except ValueError:
        return NONE


def newer(a: Any, b: Any) -> bool:
    """Version a is newer than b. False when either isn't a version."""
    try:
        return key(a) > key(b)
    except ValueError:
        return False
