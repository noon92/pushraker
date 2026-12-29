"""Pushraker › About: the memory Pushraker uses (standalone only: on a
printer it runs inside Moonraker, and its own share can't be told
apart) and the storage its files take. Read when asked; nothing runs
in between."""

from __future__ import annotations

import asyncio
import gc
import os
import threading
from typing import Any, Callable, Dict, Optional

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


def _c() -> Any:
    """glibc, or False (musl, macOS: no malloc_trim or mallopt)."""
    global _libc
    if _libc is None:
        try:
            import ctypes
            # (by glibc's own name: find_library starts programs to look)
            _libc = ctypes.CDLL("libc.so.6")
            _libc.malloc_trim
        except (OSError, AttributeError):
            _libc = False
    return _libc


def trim(collect: bool = True) -> None:
    """Hand memory freed after a big job (diagnostics: logs read and
    scrubbed, zips built, tens of MB each) back to the system. Python
    frees it, but glibc keeps the pages: standalone sat at 545 MB after
    two downloads (21 Dec). Linux with glibc only; nothing elsewhere.
    Blocking for a moment: call it off the event loop. collect: Python's
    garbage first, which stops every other thread meanwhile."""
    if collect:
        gc.collect()
    libc = _c()
    if libc:
        try:
            libc.malloc_trim(0)
        except (OSError, AttributeError):
            pass


def trim_aside(collect: bool = False) -> None:
    """trim() in a thread of its own, at the priority of the event loop that
    calls this. Not in Pushraker's low-priority ones: while memory is handed
    back, who asks for some waits (3 to 12 ms measured); with the processor
    busy, a thread at nice 19 was held up in the middle of it, and the event
    loop with it, for 190 ms."""
    try:
        threading.Thread(target=trim, args=(collect,), daemon=True,
                         name="pushraker-trim").start()
    except RuntimeError:
        pass            # (no thread to be had: another time)


# Nothing sent for this long (s): what the sends used is handed back; and
# looked at again after this long while it can't be done
QUIET = 20.
AGAIN = 60.
_soon: Optional[asyncio.TimerHandle] = None


def trim_soon(busy: Callable[[], bool] = lambda: False) -> None:
    """Something was sent: once QUIET has passed without another one, the
    memory all of them used goes back to the system; not while `busy` (on a
    printer: printing). Python's garbage isn't collected for it: that stops
    every thread, for 25 to 55 ms on a computer. On the event loop."""
    global _soon
    trim_off()

    def now() -> None:
        global _soon
        _soon = loop.call_later(AGAIN, now) if busy() else None
        if _soon is None:
            trim_aside()
    loop = asyncio.get_running_loop()
    _soon = loop.call_later(QUIET, now)


def trim_off() -> None:
    """Pushraker is closing: not any more."""
    global _soon
    if _soon is not None:
        _soon.cancel()
        _soon = None


# mallopt's parameters (malloc.h)
_M_TRIM_THRESHOLD = -1
_M_MMAP_THRESHOLD = -3
_M_ARENA_MAX = -8
# A block this big or bigger is the system's own, handed back the moment
# it's freed
BIG_BLOCK = 256 * 1024


def lean_malloc() -> bool:
    """Standalone, at start, before any thread: glibc told to keep less
    freed memory. Never on a printer: there the process is Moonraker's.

    - One pool of memory instead of one per thread. Each worker thread's
      own pool keeps what a big job freed in it (malloc_trim gets little
      back): with two printers and 50 MB of logs each, 130 MB stayed
      after two diagnostics downloads, 69 MB with one pool, and the peak
      fell from 228 to about 160 MB. The same as MALLOC_ARENA_MAX=1 in
      the environment.
    - Big blocks (a settings page's text, a log being read) always the
      system's own. glibc otherwise raises that size to the biggest
      block freed so far, and from then on keeps such blocks: opening
      two printers' settings pages left 12 MB behind, 0.6 MB with this.
      The same as MALLOC_MMAP_THRESHOLD_=262144.

    Either one set in the environment is left as set."""
    libc = _c()
    if not libc:
        return False
    done = False
    try:
        if not os.environ.get("MALLOC_ARENA_MAX"):
            done = bool(libc.mallopt(_M_ARENA_MAX, 1)) or done
        if not os.environ.get("MALLOC_MMAP_THRESHOLD_"):
            done = bool(libc.mallopt(_M_MMAP_THRESHOLD, BIG_BLOCK)) or done
            # (and what's free at the end of the pool goes back past
            # this much, the default, not twice the biggest block freed)
            libc.mallopt(_M_TRIM_THRESHOLD, BIG_BLOCK // 2)
    except (OSError, AttributeError):
        pass
    return done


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
