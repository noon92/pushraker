# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker never keeps a printer from starting.

On a printer, Pushraker runs inside Moonraker. An error in its code can't
stop Moonraker (Moonraker starts without a component that fails), but
load can: memory, CPU, a blocked loop. So every start is counted, before
anything heavy is imported (start.py), and the count cleared once
Moonraker has run STABLE seconds with Pushraker, or when Moonraker shuts
down on purpose (a restart, a shutdown). If Moonraker went down while Pushraker was starting TRIPS times in a row (a
crash, a kill, a power cut forced because the printer wouldn't answer),
the next start loads Pushraker inert: nothing connected, downloaded or
run. Moonraker and the printer start as if Pushraker weren't there, and
Pushraker's page offers to turn it back on. No SSH needed.

A Moonraker that crashes later in a run is not counted: an unstable
Moonraker happens and corrects itself, and a start that runs STABLE
seconds proved Pushraker doesn't keep the printer from starting.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
import time
from typing import Any, Dict

# Seconds of Moonraker running with Pushraker: a good start. A printer
# boots in under 20, so a start that Pushraker breaks dies well inside
# this; 5 minutes also counted a printer switched off at the wall after
# a quick job (three of those in a row paused Pushraker)
STABLE = 90.
TRIPS = 3           # starts in a row that didn't get there: the next is paused


class BootGuard:
    def __init__(self, data_path: str) -> None:
        self.path = os.path.join(data_path, "pushraker", "starts.json")
        # Where the record goes while the data folder can't be written to
        # (a full disk): it outlasts a Moonraker that goes down, if not
        # always the printer being switched off
        self.spare = os.path.join(
            tempfile.gettempdir(), "pushraker-starts-%s.json" % hashlib.md5(
                os.path.abspath(data_path).encode(
                    "utf-8", "surrogateescape"),
                **({"usedforsecurity": False} if sys.version_info >= (3, 9)
                   else {})).hexdigest()[:12])

    def _spare_ours(self) -> bool:
        """The spare record is there, and nobody else's: anyone can write
        to the temporary folder."""
        try:
            st = os.lstat(self.spare)
            return stat.S_ISREG(st.st_mode) and (
                not hasattr(os, "getuid") or st.st_uid == os.getuid())
        except OSError:
            return False

    def _read(self) -> Dict[str, Any]:
        # (the spare is only there when it is the newer one)
        for path in ([self.spare] if self._spare_ours() else []) + [
                self.path]:
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    return d
            except Exception:   # (a garbled file, however garbled)
                pass
        return {}

    @staticmethod
    def _count(d: Dict[str, Any]) -> int:
        """The starts in a row that didn't get there, in the record."""
        n = d.get("unfinished")
        return n if isinstance(n, int) and n > 0 else 0

    def _write(self, d: Dict[str, Any]) -> bool:
        """Whether it was kept; never a reason not to start."""
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self._put(self.path, d)
        except Exception:
            try:
                self._put(self.spare, d)
                return True
            except Exception:
                return False
        if self._spare_ours():
            try:
                os.remove(self.spare)
            except OSError:
                pass
        return True

    @staticmethod
    def _put(path: str, d: Dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".starts-",
                                   dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    def why(self) -> str:
        """Why Pushraker is paused ("" when it isn't)."""
        d = self._read()
        if d.get("paused"):
            return str(d.get("why") or "Paused after failed starts.")
        # The start in progress is counted too: TRIPS before it failed
        if self._count(d) > TRIPS:
            return (f"Moonraker stopped while Pushraker was starting, "
                    f"{TRIPS} times in a row, so Pushraker paused itself "
                    "to keep your printer starting.")
        return ""

    def paused(self) -> bool:
        return bool(self.why())

    def starting(self) -> None:
        """A start: counted until it proves good."""
        d = self._read()
        d.pop("crashes", None)      # the old crash count, no longer used
        d["unfinished"] = self._count(d) + 1
        d["running"] = True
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

    def resume(self) -> bool:
        """Turned back on from the page: the next start runs normally.
        Whether that could be kept."""
        return self._write({})

    def info(self) -> Dict[str, Any]:
        return self._read()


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
            from . import i18n      # (not at a start: nothing to fail)
            raise TooHeavy(i18n.t("srv.cmp.diag.stopped_grown",
                                  used=now - self.start))
