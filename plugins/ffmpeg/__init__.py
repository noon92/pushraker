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
import re
import signal
import subprocess
import threading
import time
from typing import Any, Iterator, List, Optional, Set

try:
    from pushraker.i18n import extension
    T = extension("ffmpeg")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

HERE = os.path.dirname(os.path.abspath(__file__))
# (ffmpeg.exe on Windows)
PROGRAM = os.path.join(HERE, "bin", "ffmpeg.exe" if os.name == "nt"
                       else "ffmpeg")
# Nothing for the notification rows: a tool, not hardware
ROWS = ()
# A picture is one frame; a camera that sends none in this long is
# reported as not answering
TIMEOUT = 20.


def _wrong_build() -> str:
    return T("ffmpeg.wrong_build", "the FFmpeg plugin's program doesn't run "
             "on this computer: install the plugin again, and report it if "
             "that doesn't help")


def _missing() -> str:
    return T("ffmpeg.missing", "the FFmpeg plugin's program is missing: "
             "install the plugin again")


def _not_started(e: OSError) -> str:
    return T("ffmpeg.not_started", "FFmpeg couldn't start ({why})",
             why=e.strerror or e)


def _no_picture(seconds: float) -> str:
    return T("ffmpeg.no_picture", "the camera sent no picture in {seconds} s",
             seconds=f"{seconds:.0f}")


def _stopped() -> str:
    return T("ffmpeg.stopped", "the system stopped FFmpeg, most likely for "
             "lack of memory")


def _not_video() -> str:
    return T("ffmpeg.not_video", "not a video a browser can play")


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


def _low() -> dict:
    """How FFmpeg is started: at the lowest CPU priority, whichever
    thread starts it (a printer's own processor may be the one running
    this: never in a print's way)."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess,
                                         "IDLE_PRIORITY_CLASS", 0x40)}
    try:
        from pushraker import lowprio
        return {"preexec_fn": lowprio.preexec}
    except Exception:
        return {"preexec_fn": lambda: os.nice(19)}


def program() -> Optional[str]:
    """The FFmpeg program, or None when its download isn't there."""
    return PROGRAM if os.path.isfile(PROGRAM) and \
        os.access(PROGRAM, os.X_OK) else None


# FFmpeg's words for a frame that didn't decode whole. (Not its others: it
# also complains of what comes before the first whole frame, each time a
# camera is joined in the middle of its stream)
RX_DAMAGED = re.compile(rb"error while decoding MB", re.I)
# Another one is waited for this long (the printer's light may be on)
AGAIN = 3.


def snapshot(url: str, timeout: float = TIMEOUT, secret: str = "") -> bytes:
    """One JPEG from an RTSP or RTSPS camera. Raises with the reason
    (FFmpeg's last line, `secret` taken out) when there's none."""
    ff = program()
    if not ff:
        raise RuntimeError(_missing())
    try:
        # One decoding thread (-threads 1 before -i) unless this computer
        # has memory to spare (_all_cores): by default FFmpeg decodes with a thread
        # per core, each holding its own frames. Measured on a Snapmaker
        # U1 (4 cores, 1080p H.264): 39 MB at its peak with every core,
        # 23 MB with one thread
        threads = [] if _all_cores() else ["-threads", "1"]
        start = time.monotonic()
        if not _ONE.acquire(timeout=timeout):
            raise RuntimeError(T("ffmpeg.busy",
                                 "another camera picture took too long"))

        def grab(*extra: str, most: float = timeout
                 ) -> "subprocess.CompletedProcess[bytes]":
            left = min(most, max(1., timeout - (time.monotonic() - start)))
            return subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error"] + threads
                + list(extra)
                + ["-rtsp_transport", "tcp", "-i", url, "-frames:v", "1",
                   "-f", "image2", "-c:v", "mjpeg", "-"],
                capture_output=True, timeout=left, **_low())
        try:
            done = grab()
            if done.returncode == 0 and RX_DAMAGED.search(done.stderr):
                # The first frame came in damaged (its lower part smeared),
                # which FFmpeg fills in and calls a success. Once more: the
                # first whole frame that needs no other one
                try:
                    again = grab("-err_detect", "explode",
                                 "-skip_frame", "nokey", most=AGAIN)
                    if again.returncode == 0 and \
                            again.stdout[:2] == b"\xff\xd8":
                        done = again
                except (OSError, subprocess.TimeoutExpired):
                    pass            # (the damaged one, then)
        finally:
            _ONE.release()
    except OSError as e:
        if e.errno in (errno.ENOEXEC, errno.EACCES, errno.ENOENT):
            # (not a program this computer can start at all)
            raise RuntimeError(_wrong_build())
        raise RuntimeError(_not_started(e))
    except subprocess.TimeoutExpired:
        raise RuntimeError(_no_picture(timeout))
    jpg = done.stdout
    if done.returncode == 0 and jpg[:2] == b"\xff\xd8":
        return jpg
    if done.returncode in (-_SIGILL, 126, 127):
        # An illegal instruction, or not a program for this processor:
        # the wrong build
        raise RuntimeError(_wrong_build())
    if done.returncode == -_SIGKILL:
        # (Linux ends a program this way when memory runs out)
        raise RuntimeError(_stopped())
    raise RuntimeError(_why(done.stderr, secret, [url]))


# The live view (the camera bridge): this many pictures a second, where
# the pictures are made here (video() passes the camera's own on)
LIVE_FPS = 1
# The most one piece of a camera's stream is let to be
PIECE_MAX = 24 * 1024 * 1024


# (not there on Windows, where a program isn't ended by a signal)
_SIGKILL = getattr(signal, "SIGKILL", 9)
_SIGILL = getattr(signal, "SIGILL", 4)


def _shown(url: str) -> str:
    """A camera's address as it may be written: where it is, nothing of
    its login, path or query (any of them can hold its password)."""
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*://)(.*)", url, re.S)
    if not m:
        return "the camera"
    rest = m.group(2)
    head = re.match(r"[^/?#\s]*", rest).group(0)
    if "@" in rest[len(head):]:
        # An @ further on: a login whose password holds a /, or an @ in
        # the path or query (a password there). They can't be told
        # apart: nothing of the address is written
        return "the camera"
    host = head.rsplit("@", 1)[-1]
    if not re.fullmatch(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(:\d{1,5})?",
                        host):
        return "the camera"
    return m.group(1) + host + "/…"


def _hide(text: str, secret: str, args: Any = ()) -> str:
    """FFmpeg's words with the camera's address (FFmpeg writes it whole,
    its login, path and query with it) and `secret` taken out."""
    for a in args:
        if isinstance(a, str) and "://" in a:
            text = text.replace(a, _shown(a))
    if secret:
        text = text.replace(secret, "…")
    return text


def _why(stderr: bytes, secret: str, args: Any = ()) -> str:
    """FFmpeg's last line, the camera's address and `secret` taken
    out."""
    why = _hide(stderr.decode("utf-8", "replace"), secret, args)
    # (without FFmpeg's own "[rtsp @ 0x55d0] " before each line)
    lines = [re.sub(r"^\[[^\]]*@ *[0-9a-fx]+\] *", "", ln.strip())
             for ln in why.splitlines() if ln.strip()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return T("ffmpeg.nothing", "no picture")
    last = lines[-1]
    opening = re.match(r"Error opening input(?: files?)?(?: \S+)?: *(.*)", last)
    if opening:
        # FFmpeg's summing-up: the line before it says more where there
        # is one ("Failed to resolve hostname…"), else what it sums up
        last = lines[-2] if len(lines) > 1 and not lines[-2].startswith(
            "Error opening input") else (opening.group(1) or last)
    return last[:200]


# The plugin was turned off (Settings › Enable plugin), uninstalled or is
# being replaced by another version: what runs ends
_OFF = [False]
_RUNNING: Set[Any] = set()


def turned_off() -> None:
    """Ended when this returns: Windows can't delete a program that runs."""
    _OFF[0] = True
    for proc in list(_RUNNING):
        try:
            proc.kill()
            proc.wait(5.)
        except (OSError, subprocess.SubprocessError):
            pass


def _stream(args: List[str], stop: Any, timeout: float,
            secret: str, alive: List[float],
            notes: Optional[List[str]] = None) -> Iterator[bytes]:
    """What an FFmpeg started with `args` writes, as it comes, until
    stop() is true. Blocking: in a thread. `alive`: one number the
    caller sets to the time whenever something whole arrived; nothing
    whole for `timeout` seconds ends FFmpeg. Raises with the reason
    when the camera sends nothing, or FFmpeg ends by itself."""
    ff = program()
    if not ff:
        raise RuntimeError(_missing())
    asked = stop

    def stop() -> bool:
        return _OFF[0] or asked()
    try:
        proc = subprocess.Popen(
            [ff, "-hide_banner", "-loglevel",
             "error" if notes is None else "warning"] + args,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, **_low())
    except OSError as e:
        if e.errno in (errno.ENOEXEC, errno.EACCES, errno.ENOENT):
            raise RuntimeError(_wrong_build())
        raise RuntimeError(_not_started(e))
    _RUNNING.add(proc)
    # FFmpeg's own words, read as they come (a full pipe would stop it)
    said: List[bytes] = []

    def listen() -> None:
        try:
            for line in proc.stderr or ():
                said.append(line)
                del said[:-20]
                if notes is not None:
                    # What FFmpeg warns of while it runs (packets the
                    # camera's stream lost, among them): the last few,
                    # for whoever looks into a bad picture
                    text = _hide(line.decode("utf-8", "replace"), secret,
                                 args).strip()
                    if text:
                        notes.append(time.strftime("%H:%M:%S ")
                                     + text[:200])
                        del notes[:-40]
        except (OSError, ValueError):
            pass
    heard = threading.Thread(target=listen, daemon=True)
    heard.start()
    # Watched from beside the read below, which waits on the camera:
    # nothing for `timeout` seconds, or nobody watching any more, ends
    # FFmpeg (and with it the read)
    late = [False]
    alive[0] = time.monotonic()

    def watch() -> None:
        while proc.poll() is None:
            time.sleep(.5)
            if time.monotonic() - alive[0] > timeout:
                late[0] = True
            elif not stop():
                continue
            proc.kill()
            break
        proc.wait()
        _RUNNING.discard(proc)
    threading.Thread(target=watch, daemon=True).start()
    try:
        while not stop():
            chunk = proc.stdout.read1(65536) if proc.stdout else b""
            if not chunk:
                break
            yield chunk
        else:
            return
        if stop() and not late[0]:
            return
        if late[0]:
            raise RuntimeError(_no_picture(timeout))
        code = proc.wait()
        if code in (-_SIGILL, 126, 127):
            raise RuntimeError(_wrong_build())
        if code == -_SIGKILL:
            raise RuntimeError(_stopped())
        # (FFmpeg has ended: its last words may still be on their way
        # to `said`, and they are the reason)
        heard.join(2.)
        raise RuntimeError(_why(b"".join(said), secret, args))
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


def frames(url: str, stop: Any, timeout: float = TIMEOUT,
           secret: str = "") -> Iterator[bytes]:
    """An RTSP or RTSPS camera's pictures as they come, LIVE_FPS a
    second, each a JPEG, until stop() is true (looked at as each picture
    arrives). Blocking: in a thread. One FFmpeg for as long as it's
    watched, beside the pictures notifications take (not their turn: a
    live view doesn't hold them up). Every frame is decoded for it:
    video() is the light way, where the browser can play it. Raises
    with the reason when the camera sends nothing for `timeout`
    seconds, or FFmpeg ends."""
    threads = [] if _all_cores() else ["-threads", "1"]
    alive = [0.]
    buf = bytearray()
    for chunk in _stream(
            threads + ["-rtsp_transport", "tcp", "-i", url, "-an",
                       "-r", str(LIVE_FPS), "-f", "image2pipe",
                       "-c:v", "mjpeg", "-q:v", "5", "-"],
            stop, timeout, secret, alive):
        buf += chunk
        while True:
            # (a JPEG from FFmpeg: FF D8 … FF D9, and no FF D9 inside)
            start = buf.find(b"\xff\xd8")
            end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
            if end < 0:
                if start > 0:
                    del buf[:start]
                if len(buf) > PIECE_MAX:
                    raise RuntimeError(T("ffmpeg.not_picture",
                                         "not a camera picture"))
                break
            jpg = bytes(buf[start:end + 2])
            del buf[:end + 2]
            alive[0] = time.monotonic()
            yield jpg
            if stop():
                return


def _codec(moov: bytes) -> str:
    """The codec a browser is asked whether it can play, from an MP4's
    header: "avc1.640028" (H.264), "hvc1.1.6.L120.B0" (H.265); "" for
    anything else."""
    i = moov.find(b"avcC")
    if i >= 0 and len(moov) >= i + 8:
        return "avc1.%02x%02x%02x" % tuple(moov[i + 5:i + 8])
    i = moov.find(b"hvcC")
    if i >= 0 and len(moov) >= i + 17:
        c = moov[i + 4:i + 17]          # (from its version byte)
        space = ("", "A", "B", "C")[c[1] >> 6]
        compat = int.from_bytes(c[2:6], "big")
        compat = int(format(compat, "032b")[::-1], 2)
        limits = c[6:12].rstrip(b"\0")
        return "hvc1.%s%d.%X.%s%d%s" % (
            space, c[1] & 31, compat, "H" if c[1] & 32 else "L", c[12],
            "".join(".%X" % b for b in limits))
    return ""


def video(url: str, stop: Any, timeout: float = TIMEOUT,
          secret: str = "", notes: Optional[List[str]] = None
          ) -> Iterator[Any]:
    """An RTSP or RTSPS camera's video as the camera sends it: nothing
    decoded or encoded here (next to no processor time), only repacked
    as fragmented MP4 for a browser to play. First ("start", mime,
    header): the type to ask the browser about ('video/mp4;
    codecs="avc1.640028"') and the bytes every viewer gets first; then
    ("part", bytes): each a stretch of video that starts with a whole
    picture (a viewer can start at any of them), until stop() is true.
    Blocking: in a thread. Raises with the reason when the camera sends
    nothing for `timeout` seconds, the video is of a kind MP4 can't
    carry, or FFmpeg ends. notes: a list that's given what FFmpeg warns
    of as it runs (its last 40 lines)."""
    tag: List[str] = []
    while True:
        again = False
        alive = [0.]
        buf, part = bytearray(), bytearray()
        header, started = b"", False
        for chunk in _stream(
                ["-rtsp_transport", "tcp", "-i", url, "-an",
                 "-c:v", "copy"] + tag
                + ["-f", "mp4", "-movflags",
                   "frag_keyframe+empty_moov+default_base_moof", "-"],
                lambda: again or stop(), timeout, secret, alive, notes):
            buf += chunk
            if started:
                # (video is arriving, whole stretch or not: a camera
                # with whole pictures far apart isn't one sending nothing)
                alive[0] = time.monotonic()
            while len(buf) >= 8:
                # An MP4 is boxes: 4 bytes of length, 4 of name
                size = int.from_bytes(buf[:4], "big")
                name = bytes(buf[4:8])
                if size == 1 and len(buf) >= 16:
                    size = int.from_bytes(buf[8:16], "big")
                elif size == 1:
                    break
                if size < 8 or size > PIECE_MAX:
                    raise RuntimeError(_not_video())
                if len(buf) < size:
                    break
                box = bytes(buf[:size])
                del buf[:size]
                if not started:
                    header += box
                    if name != b"moov":
                        continue
                    codec = _codec(box)
                    if not codec:
                        raise RuntimeError(T(
                            "ffmpeg.codec", "the camera's video isn't H.264 "
                            "or H.265"))
                    if b"hev1" in box and not tag:
                        # H.265 named the way Safari won't play: once
                        # more, named the way every browser takes
                        tag, again = ["-tag:v", "hvc1"], True
                        break
                    started = True
                    alive[0] = time.monotonic()
                    yield ("start", f'video/mp4; codecs="{codec}"', header)
                    continue
                part += box
                if len(part) > PIECE_MAX:
                    raise RuntimeError(_not_video())
                if name == b"mdat":
                    alive[0] = time.monotonic()
                    yield ("part", bytes(part))
                    part = bytearray()
                    if stop():
                        return
            if again:
                break
        if not again:
            return
