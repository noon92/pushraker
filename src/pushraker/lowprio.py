# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker never competes with Klipper for the CPU.

Its heavy work (pictures, thumbnails, JPEG encoding, templates, files,
sending) runs in its own worker threads, each at the lowest CPU priority
(nice 19), not in Moonraker's shared ones; Linux sets priority per
thread, so Moonraker itself is untouched. Every program pushraker starts
(Creality's capture, ffmpeg, git) starts at nice 19 too. Disk access
follows: with no I/O class set, Linux gives a thread the best-effort
level its nice value maps to, the lowest for nice 19.

Klipper's steps are timed by the printer's boards from a queue the host
fills ahead; a starved host shows as "Timer too close" or a lost board,
which this keeps pushraker from ever causing.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional

NICE = 19
WORKERS = 8


def lower_this_thread() -> None:
    """The calling thread to nice NICE (Linux: per thread; elsewhere the
    best the platform offers, or nothing)."""
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), NICE)
    except (AttributeError, OSError):
        pass


def thread_nice() -> Optional[int]:
    try:
        return os.getpriority(os.PRIO_PROCESS, threading.get_native_id())
    except (AttributeError, OSError):
        return None


def preexec() -> None:
    """A started program's first step (subprocess preexec_fn)."""
    try:
        os.setpriority(os.PRIO_PROCESS, 0, NICE)
    except (AttributeError, OSError):
        pass


def started() -> Dict[str, Any]:
    """subprocess's arguments for a program started at the lowest CPU
    priority (Windows takes no preexec_fn, and refuses to start it)."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess,
                                         "IDLE_PRIORITY_CLASS", 0x40)}
    return {"preexec_fn": preexec}


# False: run_in_thread as the wrapped loop does it (the main test suite's
# stand-in runs work in place, so notifications come out in a set order)
USE_POOL = True

POOL = ThreadPoolExecutor(max_workers=WORKERS,
                          thread_name_prefix="pushraker",
                          initializer=lower_this_thread)


# Cameras have threads of their own: one that hangs, or a few, must not
# hold up what sends the notifications
PICTURES = ThreadPoolExecutor(max_workers=WORKERS,
                              thread_name_prefix="pushraker-picture",
                              initializer=lower_this_thread)


# i18n.py puts its own here: the language a request asked for goes along
# into the thread it waits for
carry: Callable[[Any], Any] = lambda fn: fn


class Loop:
    """Moonraker's event loop, with run_in_thread on pushraker's own
    low-priority threads; everything else as Moonraker's."""

    def __init__(self, loop: Any) -> None:
        self._loop = loop

    def __getattr__(self, name: str) -> Any:
        return getattr(self._loop, name)

    async def run_in_thread(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await self._run(POOL, fn, *args)

    async def take_picture(self, fn: Callable[..., Any], *args: Any) -> Any:
        """run_in_thread, for what waits for a camera."""
        return await self._run(PICTURES, fn, *args)

    async def _run(self, pool: ThreadPoolExecutor, fn: Callable[..., Any],
                   *args: Any) -> Any:
        fn = carry(fn)
        if not USE_POOL:
            return await self._loop.run_in_thread(fn, *args)
        return await asyncio.get_event_loop().run_in_executor(pool, fn,
                                                              *args)


async def run(fn: Callable[..., Any], *args: Any) -> Any:
    """fn(*args) on one of pushraker's low-priority threads."""
    return await asyncio.get_event_loop().run_in_executor(POOL, carry(fn),
                                                          *args)
