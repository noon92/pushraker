# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A camera's picture flipped and rotated as Fluidd and Mainsail show the
camera. They get the picture as the camera sends it and turn it in the
browser (Moonraker's flip_horizontal, flip_vertical and rotation); a
snapshot's address gives it unturned.

A way is one of EXIF's eight: 1 as it is, 2 flipped left to right, 3 half
round, 4 flipped top to bottom, 5 flipped along the diagonal from the top
left, 6 a quarter clockwise, 7 flipped along the other diagonal, 8 a
quarter anticlockwise.

Turned, in this order: without loss by jpegtran, where it's installed and
the picture's size allows it; anew by Pillow, with the picture's own
quality; and where there is no Pillow, or no memory for it, by a note in
the file (EXIF) that says which way up it is. Browsers and most apps follow
that note, some don't."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import urllib.parse
from typing import Any, Iterator, Optional, Tuple

from . import lowprio, photo

# Where a point (x to the right, y down) goes: (xx, xy, yx, yy)
_WAYS = {1: (1, 0, 0, 1), 2: (-1, 0, 0, 1), 3: (-1, 0, 0, -1),
         4: (1, 0, 0, -1), 5: (0, 1, 1, 0), 6: (0, -1, 1, 0),
         7: (0, -1, -1, 0), 8: (0, 1, -1, 0)}
_WAY_OF = {v: k for k, v in _WAYS.items()}
SIDEWAYS = (5, 6, 7, 8)
_TRAN = {2: ("-flip", "horizontal"), 3: ("-rotate", "180"),
         4: ("-flip", "vertical"), 5: ("-transpose",),
         6: ("-rotate", "90"), 7: ("-transverse",), 8: ("-rotate", "270")}
# (Image.Transpose, by its numbers: Pillow before 9.1 has no such name)
_PILLOW = {2: 0, 3: 3, 4: 1, 5: 5, 6: 4, 7: 6, 8: 2}
TRAN_WAIT = 5.
# Pillow holds the picture twice, 4 bytes for each pixel (18 MB more
# measured for 1920 x 1080); jpegtran needs about as much
PIXEL_BYTES = 8
SPARE_MB = 8
# A snapshot address that asks for a turned picture itself (go2rtc's
# frame.jpeg?rotate=90)
_ASKS = re.compile(r"(?:rotat|flip|mirror|transpose|orientation)[^&/?]*", re.I)
# One at a time: several printers' pictures need the memory of one
_ONE = threading.Lock()


def then(first: int, second: int) -> int:
    """Both, one after the other, as one way."""
    a, b, c, d = _WAYS[second]
    e, f, g, h = _WAYS[first]
    return _WAY_OF[(a * e + b * g, a * f + b * h,
                    c * e + d * g, c * f + d * h)]


def way(flip_h: Any, flip_v: Any, rotation: Any) -> int:
    """Moonraker's settings as one way. Rotated first, then flipped: what
    Fluidd's and Mainsail's "scaleX(-1) scaleY(-1) rotate(90deg)" does."""
    try:
        out = {90: 6, 180: 3, 270: 8}.get(int(rotation or 0) % 360, 1)
    except (TypeError, ValueError, OverflowError):
        out = 1
    if flip_h:
        out = then(out, 2)
    if flip_v:
        out = then(out, 4)
    return out


def of_camera(cam: Any) -> int:
    """A Moonraker webcam's way."""
    return way(getattr(cam, "flip_horizontal", False),
               getattr(cam, "flip_vertical", False),
               getattr(cam, "rotation", 0))


def same_source(snapshot: str, stream: str) -> bool:
    """Whether a camera's pictures surely come as its video does, which is
    what was set right by eye: both from one machine, and the picture's
    address doesn't ask for a turned one."""
    try:
        a, b = urllib.parse.urlsplit(snapshot), urllib.parse.urlsplit(stream)
        if (a.hostname or "").lower() != (b.hostname or "").lower():
            return False
    except ValueError:
        return False

    def asks(u: Any) -> Any:
        return sorted(x.lower() for x in _ASKS.findall(f"{u.path}?{u.query}"))
    return asks(a) == asks(b)


def _parts(data: bytes) -> Iterator[Tuple[int, int, int]]:
    """A JPEG's parts before the picture itself: (kind, start, end)."""
    i, n = 2, len(data)
    while data[:2] == b"\xff\xd8" and i + 4 <= n and data[i] == 0xFF:
        kind = data[i + 1]
        if kind == 0xFF:
            i += 1
            continue
        if kind == 0x01 or 0xD0 <= kind <= 0xD7:
            i += 2
            continue
        end = i + 2 + int.from_bytes(data[i + 2:i + 4], "big")
        if kind in (0xD8, 0xD9, 0xDA) or end > n or end < i + 4:
            return
        yield kind, i, end
        i = end


def _is_exif(data: bytes, kind: int, start: int) -> bool:
    return kind == 0xE1 and data[start + 4:start + 10] == b"Exif\0\0"


def noted(data: bytes) -> int:
    """The way a JPEG's own note says it is to be shown (1: none)."""
    for kind, start, end in _parts(data):
        if _is_exif(data, kind, start):
            return photo._turned(data[start + 10:end]) or 1
    return 1


def _with_note(data: bytes, to: int) -> bytes:
    """The same picture, with this note only."""
    out, at, put = [data[:2]], 2, to == 1
    for kind, start, end in _parts(data):
        if not put and kind != 0xE0:        # (JFIF's part is the first)
            out += [data[at:start], photo._turned_part(to)]
            at, put = start, True
        if _is_exif(data, kind, start):
            out.append(data[at:start])
            at = end
    if not put:
        return data
    return b"".join(out + [data[at:]])


def _frame(data: bytes) -> Tuple[int, int, int, int]:
    """A JPEG's width and height, and those of its blocks; all 0: not
    told."""
    for kind, start, end in _parts(data):
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            head = data[start + 5:end]
            took = head[6::3] if len(head) > 6 else b"\x11"
            if len(took) == 1:          # (grey: blocks of 8)
                took = b"\x11"
            return (int.from_bytes(head[2:4], "big"),
                    int.from_bytes(head[:2], "big"),
                    8 * max(1, *(t >> 4 for t in took)),
                    8 * max(1, *(t & 15 for t in took)))
    return 0, 0, 0, 0


def _lossless(data: bytes, to: int) -> bool:
    """Whether the picture's blocks can be moved as they are: the edge that
    becomes the first one has whole blocks."""
    wide, high, across, down = _frame(data)
    return bool(wide and high) and not (
        to in (2, 3, 7, 8) and wide % across
        or to in (3, 4, 6, 7) and high % down)


def _by_jpegtran(data: bytes, to: int) -> Optional[bytes]:
    tool = shutil.which("jpegtran")
    if tool is None or not _lossless(data, to):
        return None
    try:
        got = subprocess.run(
            [tool, "-perfect", "-copy", "all", *_TRAN[to]], input=data,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=TRAN_WAIT, **lowprio.started())
    except (OSError, subprocess.SubprocessError) as e:
        logging.info("[pushraker] jpegtran: %s", e)
        return None
    out = got.stdout
    return out if got.returncode == 0 and out[:2] == b"\xff\xd8" \
        and out[-2:] == b"\xff\xd9" else None


def _by_pillow(data: bytes, to: int,
               most: float = float("inf")) -> Optional[bytes]:
    try:
        import io

        from PIL import Image, JpegImagePlugin
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as img:
            if img.width * img.height > most:
                # (a file whose size _frame couldn't tell)
                raise ValueError(f"{img.width} x {img.height}: too large")
            how = {"qtables": img.quantization,
                   "subsampling": JpegImagePlugin.get_sampling(img)}
            if img.info.get("icc_profile"):
                how["icc_profile"] = img.info["icc_profile"]
            if img.mode not in ("L", "RGB"):
                how, img = {"quality": 90}, img.convert("RGB")
            out = io.BytesIO()
            img.transpose(_PILLOW[to]).save(out, "JPEG", **how)
            return out.getvalue()
    except Exception as e:      # (no Pillow; a picture it can't read)
        logging.info("[pushraker] a camera picture isn't turned anew: %s", e)
        return None


def turned(data: bytes, to: int, pixels: int = 20_000_000,
           free_mb: int = -1) -> bytes:
    """A JPEG turned. One that has a note of its own (a phone used as a
    camera) is shown by browsers as the note says, and then turned: the same
    here. free_mb: what may be used of the memory (-1: enough). Never fails:
    the worst is the picture as it was. Blocking."""
    if to == 1 or data[:2] != b"\xff\xd8":
        return data
    try:
        to = then(noted(data), to)
        plain = _with_note(data, 1)
        if to == 1:
            return plain
        wide, high, *_blocks = _frame(plain)
        most = pixels if free_mb < 0 else min(
            pixels, (free_mb - SPARE_MB) * 1e6 / PIXEL_BYTES)
        if wide * high > most:
            logging.info("[pushraker] a camera picture of %d x %d gets a "
                         "note which way up it is: too large to turn with "
                         "the memory there is", wide, high)
            return _with_note(plain, to)
        with _ONE:
            return _by_jpegtran(plain, to) or _by_pillow(plain, to, most) or \
                _with_note(plain, to)
    except Exception as e:
        logging.warning("[pushraker] a camera picture isn't turned: %s", e)
        return data
