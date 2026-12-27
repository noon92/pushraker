# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Low RAM mode (a trial): on a printer, during a print, little of its
memory is free. The one place that knows the limits and whether it is on.

A thermostat with two limits: in under ENTER of the printer's memory, out
again only over LEAVE, so that it doesn't flip back and forth. Free is
MemAvailable: what programs can still have, files kept in memory counted
as free. It goes in only during a print, and out whenever there is room
again, the print over or not.

While it is on, Pushraker sends faults and Print complete only, and takes
no pictures but Print complete's (PICTURE_KEY); component.py does that and
says so once. Reading /proc/meminfo is one small read, remembered for a
few seconds: fine on the event loop.

To try it out (pretend()): the file <data>/pushraker/pretend_free_ram
holding exactly "pretend 8% free". It counts for an hour after it was
written, and also while nothing prints."""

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
_home = ""          # "": not on a printer, so never on
_on = False
_seen: Optional[Memory] = None
_at = -1e9


def home(folder: str) -> None:
    """Pushraker's data folder on a printer: from now on it is watched."""
    global _home, _at
    _home, _at = folder, -1e9


def pretend() -> Optional[float]:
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
                    if len(got) == 2:
                        break
    except (OSError, ValueError, IndexError):
        return None
    total, free = got.get("MemTotal", 0.), got.get("MemAvailable")
    if free is None or total <= 0:
        return None
    part = pretend()
    return Memory(free, total) if part is None else \
        Memory(total * part, total, True)


def next_state(was: bool, m: Optional[Memory], printing: bool) -> bool:
    """Whether it is on after this look."""
    if m is None:
        return False
    if was:
        return m.part < LEAVE
    return m.part < ENTER and (printing or m.pretended)


def look(printing: bool) -> bool:
    """Looked at now (at most every KEEP_SECONDS): whether it is on."""
    global _on, _seen, _at
    if not _home:
        return False
    with _lock:
        now = time.monotonic()
        if now - _at >= KEEP_SECONDS:
            _at, _seen = now, read()
            _on = next_state(_on, _seen, printing)
        return _on


def on() -> bool:
    """As last looked at (look())."""
    return _on


def need() -> None:
    """Before something big that can wait (a download, an update)."""
    if _on:
        raise RuntimeError(i18n.t("srv.ram.wait"))


def seen() -> Optional[Memory]:
    return _seen
