# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""FFmpeg: pictures from cameras that only offer RTSP or RTSPS (the Bambu
Lab X1, H2 and P2 families; a webcam with only an rtsp:// stream). The
program is a small static FFmpeg built for this kind of computer
(tools/ffmpeg/build.sh), downloaded with the plugin as bin/ffmpeg. One
for the whole install: any printer's camera can use it."""

from __future__ import annotations

import errno
import os
import signal
import subprocess
import threading
import time
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
# (ffmpeg.exe on Windows)
PROGRAM = os.path.join(HERE, "bin", "ffmpeg.exe" if os.name == "nt"
                       else "ffmpeg")
# Nothing for the notification rows: a tool, not hardware
ROWS = ()
# A picture is one frame; a camera that sends none in this long is
# reported as not answering
TIMEOUT = 20.
WRONG_BUILD = ("the FFmpeg plugin's program doesn't run on this computer: "
               "install the plugin again, and report it if that doesn't "
               "help")
# One picture at a time, for the whole install: two notifications at once
# (or the editor's camera thumbnails) wait their turn instead of running
# FFmpeg side by side, each taking its memory
_ONE = threading.Lock()


# Every processor core (faster, about twice the memory) only on a
# computer with this much memory in all; one core on anything smaller (a
# printer, a Raspberry Pi)
ALL_CORES_MB = 2048


def _limit_mb() -> Optional[int]:
    """The memory this container may use, when it has a limit (Docker's
    --memory): /proc/meminfo shows the whole computer's there."""
    for path in ("/sys/fs/cgroup/memory.max",
                 "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            with open(path, encoding="ascii") as f:
                text = f.read().strip()
            if text.isdigit() and int(text) < (1 << 50):
                return int(text) >> 20
        except OSError:
            continue
    return None


def _all_cores() -> bool:
    """Whether this computer has memory to spare for decoding on every
    core: worked out from its total memory (a container's limit, when
    it has one), nothing to set."""
    limit = _limit_mb()
    if limit is not None and limit < ALL_CORES_MB:
        return False
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024 >= ALL_CORES_MB
    except (OSError, ValueError, IndexError):
        pass
    try:
        total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        return total // (1 << 20) >= ALL_CORES_MB
    except (ValueError, OSError, AttributeError):
        # (Windows: a PC, with memory to spare)
        return os.name == "nt"


def program() -> Optional[str]:
    """The FFmpeg program, or None when its download isn't there."""
    return PROGRAM if os.path.isfile(PROGRAM) and \
        os.access(PROGRAM, os.X_OK) else None


def snapshot(url: str, timeout: float = TIMEOUT, secret: str = "") -> bytes:
    """One JPEG from an RTSP or RTSPS camera. Raises with the reason
    (FFmpeg's last line, `secret` taken out) when there's none."""
    ff = program()
    if not ff:
        raise RuntimeError("the FFmpeg plugin's program is missing: "
                           "install the plugin again")
    try:
        # One decoding thread (-threads 1 before -i) unless this computer
        # has memory to spare (_all_cores): by default FFmpeg decodes with a thread
        # per core, each holding its own frames. Measured on a Snapmaker
        # U1 (4 cores, 1080p H.264): 39 MB at its peak with every core,
        # 23 MB with one thread
        threads = [] if _all_cores() else ["-threads", "1"]
        start = time.monotonic()
        if not _ONE.acquire(timeout=timeout):
            raise RuntimeError("another camera picture took too long")
        try:
            left = max(1., timeout - (time.monotonic() - start))
            done = subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error"] + threads
                + ["-rtsp_transport", "tcp", "-i", url, "-frames:v", "1",
                   "-f", "image2", "-c:v", "mjpeg", "-"],
                capture_output=True, timeout=left)
        finally:
            _ONE.release()
    except OSError as e:
        if e.errno in (errno.ENOEXEC, errno.EACCES, errno.ENOENT):
            # (not a program this computer can start at all)
            raise RuntimeError(WRONG_BUILD)
        raise RuntimeError(f"FFmpeg couldn't start ({e.strerror or e})")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"the camera sent no picture in {timeout:.0f} s")
    jpg = done.stdout
    if done.returncode == 0 and jpg[:2] == b"\xff\xd8":
        return jpg
    if done.returncode in (-signal.SIGILL, 126, 127):
        # An illegal instruction, or not a program for this processor:
        # the wrong build
        raise RuntimeError(WRONG_BUILD)
    if done.returncode == -signal.SIGKILL:
        # (Linux ends a program this way when memory runs out)
        raise RuntimeError("the system stopped FFmpeg, most likely for "
                           "lack of memory")
    why = done.stderr.decode("utf-8", "replace")
    if secret:
        why = why.replace(secret, "…")
    lines = [ln.strip() for ln in why.splitlines() if ln.strip()]
    raise RuntimeError((lines or ["no picture"])[-1][:200])
