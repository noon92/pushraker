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
from typing import Any, Iterator, List, Optional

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
    raise RuntimeError(_why(done.stderr, secret))


# The live view (the camera bridge): this many pictures a second
LIVE_FPS = 1


def _why(stderr: bytes, secret: str) -> str:
    """FFmpeg's last line, `secret` taken out."""
    why = stderr.decode("utf-8", "replace")
    if secret:
        why = why.replace(secret, "…")
    lines = [ln.strip() for ln in why.splitlines() if ln.strip()]
    return (lines or ["no picture"])[-1][:200]


def frames(url: str, stop: Any, timeout: float = TIMEOUT,
           secret: str = "") -> Iterator[bytes]:
    """An RTSP or RTSPS camera's pictures as they come, LIVE_FPS a
    second, each a JPEG, until stop() is true (looked at as each picture
    arrives). Blocking: in a thread. One FFmpeg for as long as it's
    watched, beside the pictures notifications take (not their turn: a
    live view doesn't hold them up). Raises with the reason when the
    camera sends nothing for `timeout` seconds, or FFmpeg ends."""
    ff = program()
    if not ff:
        raise RuntimeError("the FFmpeg plugin's program is missing: "
                           "install the plugin again")
    threads = [] if _all_cores() else ["-threads", "1"]
    try:
        proc = subprocess.Popen(
            [ff, "-hide_banner", "-loglevel", "error"] + threads
            + ["-rtsp_transport", "tcp", "-i", url, "-an",
               "-r", str(LIVE_FPS), "-f", "image2pipe", "-c:v", "mjpeg",
               "-q:v", "5", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL)
    except OSError as e:
        if e.errno in (errno.ENOEXEC, errno.EACCES, errno.ENOENT):
            raise RuntimeError(WRONG_BUILD)
        raise RuntimeError(f"FFmpeg couldn't start ({e.strerror or e})")
    # FFmpeg's own words, read as they come (a full pipe would stop it)
    said: List[bytes] = []

    def listen() -> None:
        try:
            for line in proc.stderr or ():
                said.append(line)
                del said[:-20]
        except (OSError, ValueError):
            pass
    threading.Thread(target=listen, daemon=True).start()
    # Watched from beside the read below, which waits on the camera:
    # nothing for `timeout` seconds, or nobody watching any more, ends
    # FFmpeg (and with it the read)
    late = [False]
    last = [time.monotonic()]

    def watch() -> None:
        while proc.poll() is None:
            time.sleep(.5)
            if time.monotonic() - last[0] > timeout:
                late[0] = True
            elif not stop():
                continue
            proc.kill()
            return
    threading.Thread(target=watch, daemon=True).start()
    buf = b""
    try:
        while not stop():
            chunk = proc.stdout.read1(65536) if proc.stdout else b""
            if not chunk:
                break
            buf += chunk
            while True:
                # (a JPEG from FFmpeg: FF D8 … FF D9, and no FF D9 inside)
                start = buf.find(b"\xff\xd8")
                end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                if end < 0:
                    if start > 0:
                        buf = buf[start:]
                    if len(buf) > 16 * 1024 * 1024:
                        raise RuntimeError("not a camera picture")
                    break
                jpg, buf = buf[start:end + 2], buf[end + 2:]
                last[0] = time.monotonic()
                yield jpg
                if stop():
                    return
        else:
            return
        if stop() and not late[0]:
            return
        if late[0]:
            raise RuntimeError(
                f"the camera sent no picture in {timeout:.0f} s")
        code = proc.wait()
        if code in (-signal.SIGILL, 126, 127):
            raise RuntimeError(WRONG_BUILD)
        if code == -signal.SIGKILL:
            raise RuntimeError("the system stopped FFmpeg, most likely "
                               "for lack of memory")
        raise RuntimeError(_why(b"".join(said), secret))
    finally:
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(5)
        except Exception:
            pass
        for f in (proc.stdout, proc.stderr):
            try:
                if f:
                    f.close()
            except Exception:
                pass
