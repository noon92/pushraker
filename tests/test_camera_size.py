#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How wide and high each camera's picture is (the notification editor
keeps its room).

  python3 tests/test_camera_size.py"""

import asyncio
import io
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pushraker as tp  # noqa: E402
from PIL import Image  # noqa: E402

pn = tp.pn
check = tp.check


def jpeg(wide, high, **how):
    out = io.BytesIO()
    Image.new("RGB", (wide, high)).save(out, "JPEG", **how)
    return out.getvalue()


def test_header():
    print("A JPEG's size, from its header")
    for size, how in (((1280, 720), {}), ((640, 480), {"progressive": True}),
                      ((1920, 1080), {"exif": b"Exif\0\0" + b"x" * 900}),
                      ((1, 3), {"comment": b"\xff\xc0 not this"})):
        got = pn.jpeg_size(jpeg(*size, **how))
        check(f"{size[0]} x {size[1]}", got == size, got)
    whole = jpeg(320, 240)
    odd = [b"", b"\xff\xd8", b"GIF89a", b"\xff\xd8" + b"\xff" * 5000,
           b"\xff\xd8\xff\xe0\0\0" * 400, whole[:9]]
    check("cut off, or no JPEG: not told", [pn.jpeg_size(x) for x in odd]
          == [None] * len(odd), [pn.jpeg_size(x) for x in odd])


async def test_kept():
    print("Each camera's: from one picture, kept")
    tp.reset_world()
    _server, c = tp.make({}, {})
    path = c._cam_sizes_path
    if os.path.exists(path):
        os.remove(path)
    asked = []
    door = "http://user:secret@10.0.0.9/door.jpg"

    def camera(url):
        asked.append(url)
        return (None, "no answer") if "dead" in url else (
            jpeg(800, 600), "")
    c._camera_picture = camera
    c.env = pn.cfgmod.Env(cameras={
        "door": {"snapshot": door}, "dead": {"snapshot": "http://dead/"},
        "none": {"stream": "x"}})
    c._learn_cams()
    c._learn_cams()
    await asyncio.sleep(.3)
    check("a new camera: one picture taken for it, one that gives none "
          "isn't asked again", sorted(asked) == sorted([door, "http://dead/"]),
          asked)
    with open(path) as f:
        kept = f.read()
    check("kept, without its address", list(json.loads(kept).values())
          == [[800, 600]] and "secret" not in kept and "door" not in kept,
          kept)
    _server, again = tp.make({}, {})
    again._camera_picture = camera
    again.env = c.env
    check("known after a restart", again._cam_size(door) == [800, 600])
    again._camera_picture = lambda url: (jpeg(720, 1280), "")
    again._picture(door)
    check("turned round: as its last picture", again._cam_size(door)
          == [720, 1280])
    for text in ("{", "[]", '{"a": 1}', '{"a": [0, -5]}'):
        with open(path, "w") as f:
            f.write(text)
        again._cam_sizes = None
        check(f"a damaged file ({text}): none, and no error",
              again._cam_size(door) is None)


async def main():
    for t in (test_header, test_kept):
        r = t()
        if asyncio.iscoroutine(r):
            await asyncio.wait_for(r, 60)
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{tp._passes} passed, {tp._failures} failed")
    sys.exit(1 if tp._failures else 0)
