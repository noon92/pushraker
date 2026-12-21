# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""FFmpeg: pictures from cameras that only offer RTSP or RTSPS (the Bambu
Lab X1, H2 and P2 families; a webcam with only an rtsp:// stream). The
program is a small static FFmpeg built for this kind of computer
(tools/ffmpeg/build.sh), downloaded with the plugin as bin/ffmpeg. One
for the whole install: any printer's camera can use it."""

from __future__ import annotations

import os
import subprocess
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.join(HERE, "bin", "ffmpeg")
# Nothing for the notification rows: a tool, not hardware
ROWS = ()
# A picture is one frame; a camera that sends none in this long is
# reported as not answering
TIMEOUT = 20.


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
        # One decoding thread (-threads 1 before -i): by default FFmpeg
        # decodes with a thread per core, each holding its own frames.
        # Measured on a Snapmaker U1 (4 cores, 1080p H.264): 39 MB at its
        # peak by default, 23 MB with one thread, and faster (1.7 s, not
        # 2.8 s)
        done = subprocess.run(
            [ff, "-hide_banner", "-loglevel", "error", "-threads", "1",
             "-rtsp_transport", "tcp", "-i", url, "-frames:v", "1",
             "-f", "image2", "-c:v", "mjpeg", "-"],
            capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"the camera sent no picture in {timeout:.0f} s")
    jpg = done.stdout
    if done.returncode == 0 and jpg[:2] == b"\xff\xd8":
        return jpg
    why = done.stderr.decode("utf-8", "replace")
    if secret:
        why = why.replace(secret, "…")
    lines = [ln.strip() for ln in why.splitlines() if ln.strip()]
    raise RuntimeError((lines or ["no picture"])[-1][:200])
