"""Pushraker › About: the memory Pushraker uses (standalone only: on a
printer it runs inside Moonraker, and its own share can't be told
apart) and the storage its files take. Read when asked; nothing runs
in between."""

from __future__ import annotations

import gc
import os
from typing import Dict, Optional

_libc = None


def rss() -> Optional[int]:
    """The process's resident memory in bytes, now (Linux; None
    elsewhere)."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def status() -> Dict[str, int]:
    """The process's memory from /proc/self/status, in kB: VmRSS (now),
    VmHWM (its peak), RssAnon (its own, not files mapped), VmSwap, and
    Threads. {} when it can't be read (not Linux)."""
    out: Dict[str, int] = {}
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                k, _, v = line.partition(":")
                if k in ("VmRSS", "VmHWM", "RssAnon", "VmSwap", "Threads"):
                    out[k] = int(v.split()[0])
    except (OSError, ValueError, IndexError):
        return {}
    return out


def trim() -> None:
    """Hand memory freed after a big job (diagnostics: logs read and
    scrubbed, zips built, tens of MB each) back to the system. Python
    frees it, but glibc keeps the pages: standalone sat at 545 MB after
    two downloads (21 Dec). Linux with glibc only; nothing elsewhere.
    Blocking for a moment: call it off the event loop."""
    global _libc
    gc.collect()
    try:
        if _libc is None:
            import ctypes
            import ctypes.util
            _libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
        _libc.malloc_trim(0)
    except (OSError, AttributeError):
        # Not glibc (musl, macOS): no malloc_trim
        _libc = False if _libc is None else _libc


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
