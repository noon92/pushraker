# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Whether this computer's clock can be right yet. Most printers have no
battery for it: after a start it goes on from when the power went, or from an
old date, until the network sets it. After a power cut the router is often
slower than the printer."""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Optional

BOOT = 600.             # s since the computer started: set by then, or never
WAIT = 180.             # s since Pushraker started: not waited for longer
JUMP = 60.              # s: it was set meanwhile
TIME_ERROR = 5          # adjtimex(2): the clock isn't synchronized


def synchronized() -> Optional[bool]:
    """What Linux knows of it (asked only, nothing is set); None: not
    known."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        # (struct timex, 208 bytes at most: all 0 asks)
        got = ctypes.CDLL(None).adjtimex(ctypes.create_string_buffer(512))
    except Exception:
        return None
    return None if got < 0 else got != TIME_ERROR


class Clock:
    def __init__(self) -> None:
        self._began = time.monotonic()
        self._ahead = time.time() - self._began
        self._known = False

    def known(self) -> bool:
        """Its time can be gone by (once so, always)."""
        if not self._known:
            now = time.monotonic()
            self._known = now >= BOOT or now - self._began >= WAIT or \
                abs(time.time() - now - self._ahead) > JUMP or \
                synchronized() is not False
        return self._known
