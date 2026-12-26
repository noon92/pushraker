# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The camera: MJPEG over plain HTTP, without a login. Port 3031 on the
Centauri Carbon, 8080 on the Centauri Carbon 2 (NOTICE.md). The printer
has very few connections for it and lets go of them slowly, so a picture
is one connection, closed properly, and the live view is one connection
however many watch. A Centauri Carbon's camera can be off: it answers then
and sends no picture until the printer is asked to switch it on (`wake`)."""

from __future__ import annotations

import http.client
import socket
import threading
import time
from typing import Any, Callable, Iterator, Optional

from .words import T

FRAME_MAX = 8 * 1024 * 1024
TIMEOUT = 8.
# One that is on sends about ten pictures a second
WAKE_AFTER = 2.5
_START, _END = b"\xff\xd8\xff", b"\xff\xd9"


class CameraOff(RuntimeError):
    """No picture, and why, in words."""


def _hang_up(sock: Any) -> None:
    """Ends a connection that another thread may be reading from."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def frames(host: str, port: int, stop: Callable[[], bool],
           timeout: float = TIMEOUT,
           wake: Optional[Callable[[], None]] = None) -> Iterator[bytes]:
    """Each JPEG as the printer sends it (blocking). `wake`: called once,
    when none comes; the pictures then come on this same connection."""
    c = http.client.HTTPConnection(host, port, timeout=timeout)
    sock: Any = None
    try:
        try:
            c.request("GET", "/video", headers={"Connection": "close"})
            # (kept: getresponse() gives the connection up to its answer)
            sock = c.sock
            # (a limit for the whole answer: the socket's is for each read)
            late = threading.Timer(2 * timeout, _hang_up, (sock,))
            late.daemon = True
            late.start()
            try:
                r = c.getresponse()
            finally:
                late.cancel()
        except (OSError, http.client.HTTPException):
            raise CameraOff(T("elegoo.camera.no_answer",
                              "the camera doesn't answer")) from None
        if r.status != 200:
            raise CameraOff(T("elegoo.camera.refused",
                              "the camera refused (HTTP {status})",
                              status=r.status))
        buf, got = b"", False
        last = time.monotonic()
        if wake is not None and _silent(sock, min(WAKE_AFTER, timeout)):
            wake()
            sock.settimeout(max(1., last + timeout - time.monotonic()))
        while not stop():
            try:
                part = r.read1(65536)
            except (OSError, http.client.HTTPException):
                part = b""
            if not part:
                if got:
                    return
                raise CameraOff(T(
                    "elegoo.camera.none", "the camera sent no picture: "
                    "another program may be using it"))
            buf += part
            while True:
                i = buf.find(_START)
                if i < 0:
                    buf = buf[-2:]
                    break
                j = buf.find(_END, i + 3)
                if j < 0:
                    buf = buf[i:]
                    break
                got, last = True, time.monotonic()
                yield buf[i:j + 2]
                buf = buf[j + 2:]
            if len(buf) > FRAME_MAX or time.monotonic() - last > 3 * timeout:
                raise CameraOff(T("elegoo.camera.bad",
                                  "the camera sent something that isn't a "
                                  "picture"))
    finally:
        if sock is not None:
            _hang_up(sock)
            sock.close()
        c.close()


def _silent(sock: Any, seconds: float) -> bool:
    """Whether nothing more comes for so long. (Only looked at: a read that
    timed out would spoil the connection.)"""
    before = sock.gettimeout()
    sock.settimeout(seconds)
    try:
        sock.recv(1, socket.MSG_PEEK)
        return False
    except socket.timeout:
        return True
    except OSError:
        return False
    finally:
        sock.settimeout(before)


def snapshot(host: str, port: int,
             wake: Optional[Callable[[], None]] = None) -> bytes:
    """One picture (blocking)."""
    end = time.monotonic() + TIMEOUT * 2
    pictures = frames(host, port, lambda: time.monotonic() > end,
                      wake=wake)
    try:
        for jpg in pictures:
            return jpg
    finally:
        pictures.close()        # type: ignore[attr-defined]
    raise CameraOff(T("elegoo.camera.no_answer", "the camera doesn't answer"))
