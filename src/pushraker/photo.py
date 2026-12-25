# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A photo's file without what it says besides the picture: where it was
taken (a phone used as a camera writes its position), the camera, its
owner, a comment, a small copy of an earlier version. For a photo going
into a diagnostics file. The picture itself isn't touched or made anew:
the file's other parts are left out as it's copied, a piece at a time.

What stays of them: the colours (JFIF, Adobe's marker, a color profile in
a PNG or WebP) and which way up a JPEG is."""

from __future__ import annotations

import mmap
import re
from typing import Any, Callable, Iterator, Tuple

PIECE = 1 << 16
# In a file whose parts can't be told apart, a sign that it holds more
# than a picture
_SIGNS = re.compile(rb"Exif|ns\.adobe\.com|photoshop|xmpmeta|GPS", re.I)
_PNG_KEEP = (b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM",
             b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"pHYs", b"acTL", b"fcTL",
             b"fdAT")
_WEBP_KEEP = (b"VP8 ", b"VP8L", b"VP8X", b"ANIM", b"ANMF", b"ALPH", b"ICCP")

Span = Tuple[int, int]


class Unreadable(ValueError):
    """Not a picture whose parts can be told apart."""


def copy(path: str, start: Callable[[], Any]) -> bool:
    """The picture at `path` written without its hidden details to what
    start() opens. False, and start() never called, when it isn't one that
    can be read and may hold some."""
    with open(path, "rb") as f:
        try:
            data: Any = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:
            return False        # (empty)
        with data:
            try:
                parts = list(_parts(data))
            except (Unreadable, IndexError):
                if _SIGNS.search(data):
                    return False
                parts = [(0, len(data))]
            with start() as out:
                for part in parts:
                    if isinstance(part, bytes):
                        out.write(part)
                        continue
                    for i in range(part[0], part[1], PIECE):
                        out.write(data[i:min(part[1], i + PIECE)])
    return True


def _parts(data: Any) -> Iterator[Any]:
    """What to keep of a picture: (start, end) in it, or bytes to write
    instead."""
    if data[:2] == b"\xff\xd8":
        return _jpeg(data)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return _png(data)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp(data)
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return _gif(data)
    raise Unreadable()


def _jpeg(data: Any) -> Iterator[Any]:
    n, i, turned = len(data), 2, 0
    yield 0, 2
    while True:
        if i + 4 > n and data[i:i + 2] != b"\xff\xd9":
            raise Unreadable()
        if data[i] != 0xFF:
            raise Unreadable()
        kind = data[i + 1]
        if kind == 0xFF:
            i += 1
            continue
        if kind == 0xD9:
            # (what comes after it isn't this picture: a phone's film, a
            # second picture with details of its own)
            yield i, i + 2
            return
        if kind == 0x01 or 0xD0 <= kind <= 0xD8:
            i += 2
            continue
        end = i + 2 + int.from_bytes(data[i + 2:i + 4], "big")
        if end > n or end < i + 4:
            raise Unreadable()
        body = data[i + 4:min(end, i + 18)]
        if kind == 0xE1 and body[:6] == b"Exif\0\0" and not turned:
            turned = _turned(data[i + 10:end])
            if turned > 1:
                yield _turned_part(turned)
        elif kind == 0xE0 and body[:5] == b"JFIF\0" and end - i >= 18:
            # (without the small picture it can hold)
            yield b"\xff\xe0\x00\x10" + body[:12] + b"\0\0"
        elif kind == 0xEE and body[:5] == b"Adobe" and end - i <= 18:
            yield i, end
        elif not (0xE0 <= kind <= 0xEF or kind == 0xFE):
            yield i, end
        i = end
        if kind == 0xDA:            # the picture's data, to the next part
            start = i
            while True:
                i = data.find(b"\xff", i)
                if i < 0 or i + 1 >= n:
                    # Cut short (a camera that stopped): what there is
                    yield start, n
                    return
                if data[i + 1] == 0 or 0xD0 <= data[i + 1] <= 0xD7:
                    i += 2
                else:
                    break
            yield start, i


def _turned(tiff: bytes) -> int:
    """Which way up an EXIF part says the picture is (1 to 8; 0 none)."""
    order: Any = {b"II": "little", b"MM": "big"}.get(tiff[:2])
    if order is None:
        return 0
    at = int.from_bytes(tiff[4:8], order)
    for k in range(min(200, int.from_bytes(tiff[at:at + 2], order))):
        row = tiff[at + 2 + 12 * k:at + 14 + 12 * k]
        if len(row) == 12 and int.from_bytes(row[:2], order) == 0x0112:
            way = int.from_bytes(row[8:10], order)
            return way if 1 <= way <= 8 else 0
    return 0


def _turned_part(way: int) -> bytes:
    tiff = (b"Exif\0\0MM\0*\0\0\0\x08" + b"\0\x01"
            + b"\x01\x12\0\x03\0\0\0\x01" + bytes((0, way)) + b"\0\0"
            + b"\0\0\0\0")
    return b"\xff\xe1" + (len(tiff) + 2).to_bytes(2, "big") + tiff


def _png(data: Any) -> Iterator[Any]:
    i, n = 8, len(data)
    yield 0, 8
    while i + 12 <= n:
        end = i + 12 + int.from_bytes(data[i:i + 4], "big")
        if end > n:
            raise Unreadable()
        kind = data[i + 4:i + 8]
        if kind in _PNG_KEEP:
            yield i, end
        i = end
        if kind == b"IEND":
            return
    raise Unreadable()


def _webp(data: Any) -> Iterator[Any]:
    kept, i, n = [], 12, len(data)
    while i + 8 <= n:
        size = int.from_bytes(data[i + 4:i + 8], "little")
        end = i + 8 + size + size % 2
        if i + 8 + size > n:
            raise Unreadable()
        if data[i:i + 4] in _WEBP_KEEP:
            kept.append((i, min(end, n)))
        i = end
    yield b"RIFF" + (4 + sum(b - a for a, b in kept)).to_bytes(
        4, "little") + b"WEBP"
    for a, b in kept:
        if data[a:a + 4] == b"VP8X" and b - a >= 18:
            # (its list of what's in the file, without EXIF and XMP)
            yield a, a + 8
            yield bytes((data[a + 8] & ~0x0C,))
            yield a + 9, b
        else:
            yield a, b


def _gif(data: Any) -> Iterator[Any]:
    def blocks(i: int) -> int:
        while data[i]:
            i += data[i] + 1
        return i + 1
    flags = data[10]
    i = 13 + (3 << ((flags & 7) + 1) if flags & 0x80 else 0)
    yield 0, i
    while True:
        start, kind = i, data[i]
        if kind == 0x3B:
            yield i, i + 1
            return
        if kind == 0x2C:
            flags = data[i + 9]
            i = blocks(i + 11 + (3 << ((flags & 7) + 1)
                                 if flags & 0x80 else 0))
            yield start, i
        elif kind == 0x21:
            what = data[i + 1]
            i = blocks(i + 2)
            if what == 0xF9 or what == 0xFF and \
                    data[start + 3:start + 14] == b"NETSCAPE2.0":
                yield start, i
        else:
            raise Unreadable()
