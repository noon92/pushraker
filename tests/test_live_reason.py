# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The camera bridge's reason is the running video's own: once the camera
sends video again, the reason it gave no video before is no longer said
(the page asks for it when this browser can't play the video)."""

import asyncio
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from pushraker import rtsplive  # noqa: E402


async def run() -> list:
    camera_on = [False]

    def video(url, stop, secret=""):
        if not camera_on[0]:
            raise RuntimeError("Connection refused")
        yield ("start", 'video/mp4; codecs="hvc1.1.6.L93.B0"', b"head")
        while not stop():
            yield ("part", b"part")

    real = rtsplive.plugin
    rtsplive.plugin = lambda needs: SimpleNamespace(video=video)
    try:
        cam = rtsplive.RtspLive(lambda: "rtsp://camera/x")
        first = [x async for x in cam.live_video()]
        before = cam.video_error
        camera_on[0] = True
        gen = cam.live_video()
        start = await gen.__anext__()
        # (here the page finds it can't play this kind, and asks why)
        during = cam.video_error
        await gen.aclose()
        await asyncio.wait_for(cam._vtask, 10)
    finally:
        rtsplive.plugin = real
    return [
        ("the camera off: no video, and why",
         first == [] and "refused" in before, (first, before)),
        ("the camera on again: its video, and the old reason is gone "
         "while it runs", start[1] == b"head" and during == "", during),
    ]


def main() -> int:
    bad = 0
    for what, ok, got in asyncio.run(run()):
        print(f"  {'ok  ' if ok else 'FAIL'}  {what}"
              + ("" if ok else f" ({got!r})"))
        bad += not ok
    print(f"\n{2 - bad} passed, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
