# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker never keeps a printer from starting.

On a printer, Pushraker runs inside Moonraker. An error in its code can't
stop Moonraker (Moonraker starts without a component that fails), but
load can: memory, CPU, a blocked loop. So every start is counted, and
the count cleared once Moonraker has run STABLE seconds with Pushraker,
or when Moonraker shuts down on purpose (a restart, a shutdown). If
Moonraker went down while Pushraker was starting TRIPS times in a row (a
crash, a kill, a power cut forced because the printer wouldn't answer),
the next start loads Pushraker inert: nothing connected, downloaded or
run. Moonraker and the printer start as if Pushraker weren't there, and
Pushraker's page offers to turn it back on. No SSH needed.

Later in a run as well: Pushraker notes that it's running, with the
computer's boot id, and clears that when Moonraker stops on purpose. A
run that ended without that, with the same boot id at the next start
(the computer kept running), was Moonraker crashing or being killed, not
a power cut. CRASHES of those within a day: paused the same way. (The
boot id, not the clock: many printers have no clock until they're
online.)
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict

STABLE = 300.       # seconds of Moonraker running with Pushraker: a good start
TRIPS = 3           # starts in a row that didn't get there: the next is paused
CRASHES = 2         # Moonraker crashes within a day: paused
DAY = 86400.


class BootGuard:
    def __init__(self, data_path: str) -> None:
        self.path = os.path.join(data_path, "pushraker", "starts.json")

    def _read(self) -> Dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, d: Dict[str, Any]) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except OSError:
            pass        # never a reason not to start

    def why(self) -> str:
        """Why Pushraker is paused ("" when it isn't)."""
        d = self._read()
        if d.get("paused"):
            return str(d.get("why") or "Paused after failed starts.")
        # The start in progress is counted too: TRIPS before it failed
        if int(d.get("unfinished") or 0) > TRIPS:
            return (f"Moonraker stopped while Pushraker was starting, "
                    f"{TRIPS} times in a row, so Pushraker paused itself "
                    "to keep your printer starting.")
        if len(self._recent(d)) >= CRASHES:
            return (f"Moonraker crashed {CRASHES} times in a day while "
                    "Pushraker was running, so Pushraker paused itself to "
                    "keep your printer running.")
        return ""

    def paused(self) -> bool:
        return bool(self.why())

    @staticmethod
    def _recent(d: Dict[str, Any]) -> list:
        # Within a day either way: a time far ahead of the clock is from
        # another setting of it (a printer with no clock until it's
        # online), not from today
        now = time.time()
        return [t for t in d.get("crashes") or []
                if isinstance(t, (int, float)) and abs(now - t) < DAY]

    def starting(self) -> None:
        """A start: counted until it proves good. The last run, if it
        ended without Moonraker stopping on purpose while the computer
        stayed up: a crash."""
        d = self._read()
        boot = boot_id()
        if d.get("running") and boot and d.get("boot") == boot:
            d["crashes"] = self._recent(d) + [time.time()]
        d["unfinished"] = int(d.get("unfinished") or 0) + 1
        d["running"] = True
        d["boot"] = boot
        d["last_start"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._write(d)

    def stopped(self) -> None:
        """Moonraker stopping on purpose (a restart, a shutdown)."""
        d = self._read()
        d["running"] = False
        d["unfinished"] = 0
        self._write(d)

    def good(self) -> None:
        """Ran STABLE seconds: not a failed start."""
        d = self._read()
        if d.get("unfinished"):
            d["unfinished"] = 0
            self._write(d)

    def pause(self) -> None:
        """Recorded as paused (the page says so until turned back on)."""
        d = self._read()
        d["why"] = self.why()
        d["paused"] = True
        d["running"] = False
        d["paused_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._write(d)

    def resume(self) -> None:
        """Turned back on from the page: the next start runs normally."""
        self._write({})

    def info(self) -> Dict[str, Any]:
        return self._read()


def boot_id() -> str:
    """This computer's boot, as Linux names it (new at every start), or
    "" when unknown."""
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return ""


# Heavy work on a printer (diagnostics): never when memory is short, and
# stopped if Moonraker's own memory grows past a budget while it runs
MIN_FREE_MB = 120
GROWTH_MB = 120


def _meminfo(path: str, key: str) -> int:
    """A /proc value in MB, or -1 when unknown (not Linux)."""
    try:
        with open(path, encoding="ascii") as f:
            for line in f:
                if line.startswith(key + ":"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return -1


def free_mb() -> int:
    return _meminfo("/proc/meminfo", "MemAvailable")


def rss_mb() -> int:
    return _meminfo("/proc/self/status", "VmRSS")


class TooHeavy(Exception):
    pass


class Budget:
    """Checked as heavy work goes: TooHeavy once this process has grown
    GROWTH_MB since it started."""

    def __init__(self) -> None:
        self.start = rss_mb()

    def check(self) -> None:
        now = rss_mb()
        if self.start >= 0 and now >= 0 and now - self.start > GROWTH_MB:
            raise TooHeavy(f"stopped: it was using too much of the "
                           f"printer's memory ({now - self.start} MB)")
