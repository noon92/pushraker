"""Pushraker › About: the memory in use (averaged over the last five
minutes) and the storage Pushraker's files take.

Memory: the process's resident memory, read from /proc every 30 seconds
(a file read; nothing else runs). On a printer that's Moonraker's
process, with Pushraker inside it: Pushraker's own share can't be told
apart. Standalone it's Pushraker alone.
"""

from __future__ import annotations

import asyncio
import collections
import os
import time
from typing import Any, Deque, Dict, Optional, Tuple

EVERY = 30.
WINDOW = 300.
_samples: Deque[Tuple[float, int]] = collections.deque(maxlen=64)
_task: Optional["asyncio.Task[None]"] = None


def rss() -> Optional[int]:
    """The process's resident memory in bytes (Linux; None elsewhere)."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _sample() -> None:
    got = rss()
    if got is not None:
        _samples.append((time.monotonic(), got))


async def _loop() -> None:
    while True:
        _sample()
        await asyncio.sleep(EVERY)


def start() -> None:
    """Sampling, once per process (every printer's component calls it)."""
    global _task
    if _task is None or _task.done():
        _sample()
        try:
            _task = asyncio.ensure_future(_loop())
        except RuntimeError:
            _task = None


def memory() -> Dict[str, Any]:
    """{"now": bytes, "average": bytes over the last five minutes (or
    since start), "minutes": how many minutes the average covers}."""
    now = rss()
    cut = time.monotonic() - WINDOW
    recent = [b for t, b in _samples if t >= cut]
    if now is not None:
        recent.append(now)
    span = 0.
    if _samples:
        first = next((t for t, _b in _samples if t >= cut), None)
        if first is not None:
            span = time.monotonic() - first
    return {"now": now,
            "average": int(sum(recent) / len(recent)) if recent else None,
            "minutes": round(span / 60, 1)}


def folder_size(*paths: str) -> int:
    """Bytes in these files and folders (what can't be read: left out)."""
    total = 0
    for path in paths:
        if not path:
            continue
        if os.path.isfile(path):
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
            continue
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
    return total


def free(path: str) -> Optional[int]:
    """Free bytes on the disk holding path."""
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except (OSError, AttributeError):
        return None
