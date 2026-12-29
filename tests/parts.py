# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Parts of a test file, run apart from each other: tests/run.py runs the
long files in several pieces side by side.

    python3 tests/test_restarts.py test_cold_bed       # only this one
    python3 tests/test_restarts.py --but=test_cold_bed # all the others

A file takes part by asking wanted() before each of its parts, in the order
they are in. Each must then work without those before it. One that nobody
named runs with "all the others", so a new one is never left out."""

import asyncio
import atexit
import json
import os
import random
import socket
import sys
import time

_only = [a for a in sys.argv[1:] if not a.startswith("-")]
_but = [n for a in sys.argv[1:] if a.startswith("--but=")
        for n in a[len("--but="):].split(",")]
# How long each part took, for the runner (tests/times.json)
_times_to = os.environ.pop("PUSHRAKER_TEST_TIMES", "")
_took, _now = {}, [None, 0.]


def _over():
    if _now[0]:
        _took[_now[0]] = round(
            _took.get(_now[0], 0.) + time.monotonic() - _now[1], 1)
    _now[0] = None


def shots():
    """The folder a page test puts its pictures in: --shots=<folder>."""
    return next((a[len("--shots="):] for a in sys.argv[1:]
                 if a.startswith("--shots=")), "")


def named(name):
    """Whether this part is one of those to run."""
    return name not in _but and (not _only or name in _only)


def some():
    """Whether only some of the parts run."""
    return bool(_only or _but)


def wanted(name):
    """Whether this part is to run now."""
    _over()
    if not named(name):
        return False
    _now[:] = [name, time.monotonic()]
    return True


@atexit.register
def written():
    _over()
    if _times_to and _took:
        with open(_times_to, "w") as f:
            json.dump(_took, f)


async def pause(seconds):
    """asyncio.sleep() for a test: this long, and time enough for what goes
    on meanwhile. On a busy computer a picture that is drawn can hold the
    loop up for all of a short sleep, which then ends before anything else
    had its turn; in twenty steps, each gives everything a turn."""
    for _ in range(20):
        await asyncio.sleep(seconds / 20)


def free_port():
    """A port nobody listens on, nor on the one after it. Not one of those
    the system gives out by itself (32768 and up on Linux): between here
    and its use, another test running beside this one could get it."""
    while True:
        port = random.randrange(20000, 32000, 2)
        try:
            for n in (port, port + 1):
                with socket.socket() as s:
                    s.bind(("127.0.0.1", n))
            return port
        except OSError:
            pass


def stay_here():
    """Nothing a test starts reaches another computer: any name or address
    but this one's isn't found. (A stand-in's settings name servers, and a
    Pushraker error is really sent to them)"""
    for k in ("http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(k, None)
        os.environ.pop(k.upper(), None)
    if getattr(socket.getaddrinfo, "stays_here", False):
        return
    look_up = socket.getaddrinfo

    def only_here(host, *a, **kw):
        name = host.decode() if isinstance(host, bytes) else str(host or "")
        if name in ("", "localhost", "::1", "0.0.0.0", "::") \
                or name.startswith("127."):
            return look_up(host, *a, **kw)
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
    only_here.stays_here = True
    socket.getaddrinfo = only_here
