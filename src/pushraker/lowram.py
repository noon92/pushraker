# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Low RAM mode: on a printer, little of its memory (RAM) is free. The one
place that knows the limits and whether it is short.

A thermostat with two limits: short under ENTER of the printer's memory,
until LEAVE is free, so that it doesn't flip back and forth. Free is
MemAvailable: what programs can still have, files kept in memory counted
as free.

While it is short, nothing heavy is begun that can wait (diagnostics, the
editor's pictures, updates, downloads, live video). During a print, only
faults, Print paused and Print complete are sent too, and only Print
complete (PICTURE_KEY) with its picture; component.py does that and says so once.

Never a reason for trouble of its own: memory that can't be read counts as
enough. It is one small read, remembered for a few seconds: fine on the
event loop.

To try it out (_pretend()): the file <data>/pushraker/pretend_free_ram
holding exactly "pretend 8% free". It counts for an hour after it was
written, and as if a print were running."""

from __future__ import annotations

import os
import re
import threading
import time
from typing import NamedTuple, Optional

from . import i18n

# Parts of the printer's memory
ENTER, LEAVE = 0.10, 0.15
KEEP_SECONDS = 5.
# The one notification that keeps its picture
PICTURE_KEY = "complete"
# (a print that has just ended: Print cancelled is still about it)
END_SECONDS = 60.
PRETEND_FILE = "pretend_free_ram"
PRETEND_SECONDS = 3600.
RX_PRETEND = re.compile(r"pretend (\d{1,2}(?:\.\d+)?)% free")


class Memory(NamedTuple):
    """In MB."""
    free: float
    total: float
    pretended: bool = False

    @property
    def part(self) -> float:
        return self.free / self.total


_lock = threading.Lock()
_home = ""          # "": not on a printer, so never short
_low = False
_seen: Optional[Memory] = None
_at = -1e9


def home(folder: str) -> None:
    """Pushraker's data folder on a printer: from now on it is watched."""
    global _home, _low, _at
    _home, _low, _at = folder, False, -1e9


def _pretend() -> Optional[float]:
    """The part of the memory to pretend is free (a trial), or None."""
    path = os.path.join(_home, PRETEND_FILE)
    try:
        if not 0 <= time.time() - os.stat(path).st_mtime < PRETEND_SECONDS:
            return None
        with open(path, encoding="ascii") as f:
            m = RX_PRETEND.fullmatch(f.read(40).strip())
    except (OSError, ValueError):
        return None
    return float(m.group(1)) / 100. if m else None


def read() -> Optional[Memory]:
    """The printer's memory now; None when it can't be told."""
    got = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    got[key] = int(rest.split()[0]) / 1024.
    except (OSError, ValueError, IndexError):
        return None
    total, free = got.get("MemTotal", 0.), got.get("MemAvailable")
    if free is None or total <= 0:
        return None
    part = _pretend()
    return Memory(free, total) if part is None else \
        Memory(total * part, total, True)


def is_low(m: Optional[Memory], was: bool) -> bool:
    return m is not None and m.part < (LEAVE if was else ENTER)


def low() -> bool:
    """Whether the printer is short of memory, looked at every
    KEEP_SECONDS at most."""
    global _low, _seen, _at
    if not _home:
        return False
    with _lock:
        now = time.monotonic()
        if now - _at >= KEEP_SECONDS:
            _at = now
            try:
                _seen = read()
                _low = is_low(_seen, _low)
            except Exception:
                _seen, _low = None, False
        return _low


def need() -> None:
    """Before something big that can wait (a download, an update)."""
    if low():
        raise RuntimeError(i18n.t("srv.ram.wait"))


def pretended() -> bool:
    return _seen is not None and _seen.pretended


def shown() -> str:
    """What was last seen, for the log."""
    m = _seen
    return "unknown" if m is None else \
        f"{m.free:.0f} of {m.total:.0f} MB ({m.part:.0%})" + (
            ", pretended" if m.pretended else "")
