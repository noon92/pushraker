# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Everything that makes or changes a picture, in a program of its own.

images.py starts it (a Python with this file and Pillow, nothing else of
Pushraker's), and it ends as soon as its pictures are made: Python can't let
go of a library, and Pillow with what it leaves behind would stay in
Moonraker's memory for good (17 MB after a few pictures). Nothing else
imports this file.

It is given one line of JSON, then the picture to change, if any:
  {"seconds": 30, "do": [{"what": "rows", ...}, ...]}
and answers with a line of JSON, then the JPEGs, one after the other:
  {"sizes": [29933, ...]}       or {"error": "...", "kind": "..."}
Files are images.py's business: this one writes none.

The spool picture: one row per toolhead: its spool, drawn in the filament's
colour (or colours: wedges and stripes for a multi-colour filament) and
filled to how much is left (10% steps of a full spool; under 10% shows a few
wraps), with arrows to the spools the printer refills from, in the order it
would use them. The toolhead's own spool has the left column to itself; a
chain longer than two backups wraps to a second line, joined by an elbow
arrow (down, left, down). Colours: red = not enough, orange = may be
insufficient / running low, green = enough. Uses Pillow only (no numpy)."""

from __future__ import annotations

import io
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

Image: Any = None
ImageDraw: Any = None
ImageFilter: Any = None
ImageFont: Any = None


def _pil() -> None:
    """Pillow's modules, imported once something is to be drawn (a picture
    that is only turned or converted needs less)."""
    global Image, ImageDraw, ImageFilter, ImageFont
    if ImageDraw is None:
        from PIL import Image as _I, ImageDraw as _D, ImageFilter as _F, \
            ImageFont as _T
        Image, ImageDraw, ImageFilter, ImageFont = _I, _D, _F, _T


RGB = Tuple[int, int, int]
RED: RGB = (176, 38, 38)
ORANGE: RGB = (196, 104, 0)
GREEN: RGB = (36, 116, 58)
INK: RGB = (32, 34, 38)
GREY: RGB = (95, 98, 105)
STATUS_COLOURS = {"red": RED, "orange": ORANGE, "green": GREEN, "ink": INK}

WIDTH = 900
ROW = 330          # one line of spools
LINE_GAP = 44      # between the lines of a wrapped chain (the elbow arrow)
NOTE_H = 30        # the "order may differ" note under a chain
COLUMN = 300       # width of each spool's column
COLUMNS = (150, 450, 750)   # centres: toolhead, then its refill spools
NOTE_X = 600       # centre of the no-refill note (the two right columns)
SPOOL = 170        # spool height in px
SQUASH = 0.5       # side view at ~60 degrees
DEPTH = 0.32       # spool width between flanges, fraction of its height
R_HUB = 0.34       # hub radius, fraction of the flange radius
R_FULL = 0.90      # radius of a full spool's windings
SS = 2             # supersampling for smooth edges
UNKNOWN_FILL = 0.5 # Spoolman says empty but it's loaded: drawn half full

FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu",
             "/usr/share/fonts/TTF", "/usr/share/fonts")
_fonts: Dict[Tuple[bool, int], Any] = {}
# The printer has no font files: Pillow's built-in font (one weight) is
# used, and bold is drawn by striking each letter twice
_fake_bold = False


def font(bold: bool, size: int) -> Any:
    _pil()
    key = (bold, size)
    if key in _fonts:
        return _fonts[key]
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    f = None
    for d in FONT_DIRS:
        try:
            f = ImageFont.truetype(os.path.join(d, name), size)
            break
        except OSError:
            continue
    if f is None:
        global _fake_bold
        _fake_bold = True
        try:
            f = ImageFont.load_default(size=size)   # Pillow >= 10.1
        except TypeError:
            f = ImageFont.load_default()
    _fonts[key] = f
    return f


def level(remaining: float, full: Optional[float]) -> float:
    """Drawn fill: 10% steps of a full spool; under 10% (not empty) shows
    a few wraps. Unknown full weight: drawn full."""
    if remaining <= 0:
        return 0.
    if not full or full <= 0:
        return 1.
    f = remaining / full
    return 0.06 if f < 0.1 else min(1., round(f * 10) / 10)


def _scale(c: Sequence[float], k: float) -> RGB:
    return tuple(max(0, min(255, int(v * k))) for v in c[:3])  # type: ignore


def _ellipse(d: ImageDraw.ImageDraw, cx: float, cy: float, rx: float,
             ry: float, **kw: Any) -> None:
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], **kw)


def _shades(colour: RGB) -> Tuple[RGB, RGB, RGB]:
    """(face, side, groove) shades of a winding colour."""
    lum = sum(colour) / 3.
    face = colour
    side = _scale(colour, 0.78)
    groove = _scale(colour, 0.9)
    if lum < 45:                     # lift black so the windings show
        face = tuple(min(255, v + 18) for v in colour)  # type: ignore
        side = tuple(min(255, v + 10) for v in colour)  # type: ignore
        groove = tuple(min(255, v + 34) for v in colour)  # type: ignore
    elif lum > 225:                  # white: keep shading visible
        side = _scale(colour, 0.84)
        groove = _scale(colour, 0.93)
    return face, side, groove


def spool(fill: float, colour: Any) -> Image.Image:
    """An angled spool, front flange on the left, smoked clear plastic.
    `colour` is one RGB, or a list of them for a multi-colour filament:
    the face is split into wedges and the barrel into stripes, one per
    colour, in the order given (coextruded or sequential alike)."""
    _pil()
    colours: List[RGB] = [tuple(c) for c in colour] \
        if colour and isinstance(colour[0], (tuple, list)) else [tuple(colour)]
    colours = colours[:8] or [(200, 200, 200)]
    h = SPOOL * SS
    r = h / 2.
    rx = r * SQUASH
    depth = int(h * DEPTH)
    w = int(2 * rx) + depth + 4 * SS
    img = Image.new("RGBA", (w, h + 4 * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cy = h / 2. + 2 * SS
    fx = rx + 2 * SS                 # front face centre
    r_fill = math.sqrt(R_HUB ** 2 + fill * (R_FULL ** 2 - R_HUB ** 2)) \
        if fill > 0 else 0.
    n = len(colours)
    shades = [_shades(c) for c in colours]
    # back flange
    _ellipse(d, fx + depth, cy, rx, r, fill=(85, 89, 96, 235))
    # barrel: hub, then windings, stacked from the back; a multi-colour
    # filament's barrel is striped along its depth
    for i in range(depth, 0, -SS):
        _ellipse(d, fx + i, cy, rx * R_HUB, r * R_HUB, fill=(96, 100, 108))
        if r_fill:
            k = min(n - 1, int((depth - i) / depth * n))
            _ellipse(d, fx + i, cy, rx * r_fill, r * r_fill,
                     fill=shades[k][1])
    if r_fill:
        box = [fx - rx * r_fill, cy - r * r_fill, fx + rx * r_fill,
               cy + r * r_fill]
        if n == 1:
            d.ellipse(box, fill=shades[0][0])
        else:
            for k in range(n):
                d.pieslice(box, -90 + 360. * k / n, -90 + 360. * (k + 1) / n,
                           fill=shades[k][0])
        # winding grooves on the front face, in each wedge's own shade
        kk = r_fill
        step = 0.035
        while kk > R_HUB + step:
            gbox = [fx - rx * kk, cy - r * kk, fx + rx * kk, cy + r * kk]
            if n == 1:
                d.ellipse(gbox, outline=shades[0][2], width=SS)
            else:
                for k in range(n):
                    d.arc(gbox, -90 + 360. * k / n, -90 + 360. * (k + 1) / n,
                          fill=shades[k][2], width=SS)
            kk -= step
    # hub and centre hole
    _ellipse(d, fx, cy, rx * R_HUB, r * R_HUB, fill=(132, 136, 145))
    _ellipse(d, fx - rx * 0.04, cy - r * 0.04, rx * R_HUB * 0.86,
             r * R_HUB * 0.86, fill=(146, 150, 159))
    _ellipse(d, fx, cy, rx * 0.12, r * 0.12, fill=(52, 54, 60))
    # front flange: smoked clear plastic, opaque rim, soft glare
    fl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fl)
    _ellipse(fd, fx, cy, rx, r, fill=(150, 158, 170, 72))
    glare = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glare)
    _ellipse(gd, fx - rx * 0.45, cy - r * 0.42, rx * 0.22, r * 0.3,
             fill=(255, 255, 255, 120))
    glare = glare.filter(ImageFilter.GaussianBlur(10 * SS))
    fl = Image.alpha_composite(fl, glare)
    fd = ImageDraw.Draw(fl)
    _ellipse(fd, fx, cy, rx, r, outline=(80, 84, 94, 245), width=4 * SS)
    img = Image.alpha_composite(img, fl)
    return img.resize((img.width // SS, img.height // SS), Image.LANCZOS)


def _text(d: ImageDraw.ImageDraw, xy: Tuple[float, float], text: str,
          bold: bool, size: int, fill: RGB, center: bool = False) -> None:
    f = font(bold, size)
    x, y = xy
    if bold and _fake_bold:
        # Outlined letters need a little more space between them
        gap = max(1., size * 0.07)
        widths = [d.textlength(c, font=f) for c in text]
        if center:
            x -= (sum(widths) + gap * (len(text) - 1)) / 2
        for c, w in zip(text, widths):
            # Struck twice, a pixel apart: bold, lighter than an outline
            d.text((x, y), c, font=f, fill=fill)
            d.text((x + 1, y), c, font=f, fill=fill)
            x += w + gap
        return
    if center:
        x -= d.textlength(text, font=f) / 2
    d.text((x, y), text, font=f, fill=fill)


def _fit(d: ImageDraw.ImageDraw, text: str, f: Any, width: float) -> str:
    if d.textlength(text, font=f) <= width:
        return text
    while text and d.textlength(text + "…", font=f) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _put(bg: Image.Image, cx: float, y: int, sp: Image.Image) -> Image.Image:
    x = int(cx - sp.width / 2)
    # (its shadow in a box of its own: one as large as the whole picture for
    # each of 16 spools took 80 MB)
    m = 30
    sh = Image.new("RGBA", (sp.width + 2 * m, 30 + 2 * m), (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse([m, m, m + sp.width, m + 30],
                               fill=(0, 0, 0, 80))
    left, top = x + 8 - m, y + SPOOL - 14 - m
    off = max(0, -left), max(0, -top)
    bg.alpha_composite(sh.filter(ImageFilter.GaussianBlur(9)),
                       (left + off[0], top + off[1]), off)
    bg.alpha_composite(sp, (x, y))
    return bg


def _background(height: int, width: int = WIDTH) -> Image.Image:
    bg = Image.new("RGB", (width, height))
    d = ImageDraw.Draw(bg)
    for y in range(height):
        g = int(238 - 18 * y / max(1, height - 1))
        d.line([(0, y), (width, y)], fill=(g, g + 1, g + 5))
    return bg


def _columns(row: Dict[str, Any]) -> int:
    """How many spool columns a row uses: its own spool, then up to two
    refills on its line; a note sits in the two right columns."""
    refills = row.get("refills") or []
    if refills:
        return 1 + min(2, len(refills))
    return 3 if row.get("note") else 1


SQUARE_MAX = 1400


def _shape(cols: int, w: int, h: int) -> Tuple[int, int]:
    """The image's size for its content: one spool square, two spools
    4:3, three in a row as wide as they are; never taller than wide, but
    for a very tall one (SQUARE_MAX: its memory)."""
    w = max(w, min(h, SQUARE_MAX))
    if cols == 1:
        return w, w
    if cols == 2:
        return w, max(h, round(w * 3 / 4))
    return w, h


def _layout(row: Dict[str, Any]) -> List[Tuple[int, int]]:
    """(line, column) of each refill spool: the first line holds up to
    two after the toolhead's own; later lines up to two, never in the
    toolhead's (left) column."""
    return [(0, 1 + k) if k < 2 else (1 + (k - 2) // 2, 1 + (k - 2) % 2)
            for k in range(len(row.get("refills") or []))]


def _row_height(row: Dict[str, Any]) -> int:
    places = _layout(row)
    lines = 1 + max((ln for ln, _c in places), default=0)
    note = NOTE_H if len(places) >= 2 else 0
    return ROW * lines + LINE_GAP * (lines - 1) + note


def _warning(d: ImageDraw.ImageDraw, x: float, y: float, size: int) -> None:
    """A warning sign (as the emoji): yellow triangle, dark "!"."""
    top = y + 1
    d.polygon([(x + size / 2, top), (x + size, top + size - 1),
               (x, top + size - 1)], fill=(242, 184, 0),
              outline=(150, 110, 0))
    cx = x + size / 2
    lw = max(2, round(size / 11))
    d.line([cx, top + size * 0.32, cx, top + size * 0.66], fill=INK, width=lw)
    r = max(1.2, lw * 0.6)
    d.ellipse([cx - r, top + size * 0.81 - r, cx + r, top + size * 0.81 + r],
              fill=INK)


def _arrow_right(d: ImageDraw.ImageDraw, x0: float, x1: float,
                 y: float) -> None:
    d.line([x0, y, x1 - 22, y], fill=(45, 48, 54), width=8)
    d.polygon([(x1, y), (x1 - 28, y - 21), (x1 - 28, y + 21)],
              fill=(45, 48, 54))


def _arrow_elbow(d: ImageDraw.ImageDraw, x0: float, y0: float, x1: float,
                 y1: float) -> None:
    """Down from (x0, y0), left to x1, down to (x1, y1)."""
    mid = y0 + (y1 - y0) * 0.45
    d.line([(x0, y0), (x0, mid), (x1, mid), (x1, y1 - 18)],
           fill=(45, 48, 54), width=6, joint="curve")
    d.polygon([(x1, y1), (x1 - 15, y1 - 22), (x1 + 15, y1 - 22)],
              fill=(45, 48, 54))


def render(rows: List[Dict[str, Any]], words: Dict[str, str]) -> bytes:
    """The rows as a JPEG. Each row:
      toolhead ("": a printer's only one), word, status, needs (str or ""), remaining (None: not
      known, drawn full with no amount line), full, colour,
      name, and optionally refills = [{toolhead, remaining, full, colour,
      name, status, match (its words), inexact (a warning sign beside
      them)}, ...] (in the order the printer uses them) or
      note = [lines].
    amount: what is left, in words (none: known drawn full).
    words: "refill" (over an arrow) and "order" (under a chain).
    Every spool is drawn as the same stack: toolhead above, amount left,
    what it needs (the toolhead's own spool only) and the filament's name
    below. `word` is not drawn: the colour and the amounts say it.
    """
    _pil()
    heights = [_row_height(r) for r in rows]
    height = sum(heights) + 12
    cols = max((_columns(r) for r in rows), default=1)
    used = COLUMN * cols
    # (no toolhead's name over the first row: no room kept for it)
    top = 0 if any(sp["toolhead"] for r in rows[:1]
                   for sp in [r] + (r.get("refills") or [])) else 30
    height -= top
    # The background is shaped to what it holds. Each row is drawn on a clear
    # canvas of its own, a little higher than it is, and placed on it: one
    # for all of them took 80 MB more with 8 toolheads
    w, h = _shape(cols, used, height)
    out = _background(h, w)
    more = 16
    bg: Any = None

    def stack(d: ImageDraw.ImageDraw, cx: float, y0: int, sp: Dict[str, Any],
              col: RGB, needs: str = "") -> None:
        _text(d, (cx, y0 + 2), sp["toolhead"], True, 24, col, center=True)
        y = y0 + SPOOL + 66
        if sp.get("remaining") is not None:
            # No Spoolman: no amount, the spool is drawn full
            _text(d, (cx, y), str(sp.get("amount") or ""), True, 20, col, center=True)
            y += 27
        if needs:
            _text(d, (cx, y), needs.rstrip("."), False, 20, INK, center=True)
            y += 27
        _text(d, (cx, y), _fit(d, sp.get("name") or "", font(False, 16),
                               COLUMN - 20), False, 16, GREY, center=True)
        if sp.get("match"):
            # A refill spool: the same colour as the toolhead's, or not
            # (with a warning sign: drawn, the printer has no emoji font)
            m = sp["match"]
            if sp.get("inexact"):
                w = d.textlength(m, font=font(False, 16))
                size = 16
                gap = 6
                x = cx - (w + size + gap) / 2
                _warning(d, x, y + 22, size)
                _text(d, (x + size + gap, y + 22), m, False, 16, GREY)
            else:
                _text(d, (cx, y + 22), m, False, 16, GREY, center=True)

    def draw(sp: Dict[str, Any], cx: float, y: int) -> None:
        nonlocal bg
        bg = _put(bg, cx, y + 40, spool(
            UNKNOWN_FILL if sp.get("unknown")
            else 1. if sp.get("remaining") is None
            else level(sp["remaining"], sp.get("full")),
            sp.get("colour") or (200, 200, 200)))

    at = (h - height) // 2 + 6 - top - more
    y0 = more
    for i, row in enumerate(rows):
        bg = Image.new("RGBA", (used, heights[i] + 2 * more), (0, 0, 0, 0))
        col = STATUS_COLOURS.get(row["status"], INK)
        refills = row.get("refills") or []
        places = _layout(row)
        line_y = lambda ln: y0 + ln * (ROW + LINE_GAP)
        draw(row, COLUMNS[0], y0)
        for sp, (ln, c) in zip(refills, places):
            draw(sp, COLUMNS[c], line_y(ln))
        d = ImageDraw.Draw(bg)
        if i:
            d.line([40, y0 - 4, used - 40, y0 - 4], fill=(190, 193, 200),
                   width=2)
        stack(d, COLUMNS[0], y0, row, col, row.get("needs") or "")
        prev = (0, 0)
        for k, (sp, (ln, c)) in enumerate(zip(refills, places)):
            if ln == prev[0]:
                ay = line_y(ln) + 40 + SPOOL // 2
                x0 = COLUMNS[prev[1]] + COLUMN / 2 - 100
                x1 = COLUMNS[c] - COLUMN / 2 + 100
                _arrow_right(d, x0, x1, ay)
                _text(d, ((x0 + x1) / 2, ay - 52), words["refill"],
                      False, 18, GREY, center=True)
            else:
                # From under the last spool of the line above, down to the
                # first of this one
                ey0, ey1 = line_y(prev[0]) + ROW - 18, line_y(ln) - 2
                _arrow_elbow(d, COLUMNS[prev[1]], ey0, COLUMNS[c], ey1)
                _text(d, ((COLUMNS[prev[1]] + COLUMNS[c]) / 2,
                          ey0 + (ey1 - ey0) * 0.45 - 25),
                      words["refill"], False, 18, GREY, center=True)
            stack(d, COLUMNS[c], line_y(ln), sp,
                  STATUS_COLOURS.get(sp.get("status"), INK))
            prev = (ln, c)
        if not refills:
            lines = row.get("note") or []
            y = y0 + 40 + SPOOL // 2 - 15 * len(lines)
            for k, line in enumerate(lines):
                _text(d, (NOTE_X, y + k * 30), line, False, 20, GREY,
                      center=True)
        elif len(refills) >= 2:
            _text(d, (WIDTH / 2, y0 + heights[i] - NOTE_H + 2),
                  words["order"],
                  False, 16, GREY, center=True)
        out.paste(bg, ((w - used) // 2, at), bg)
        at += heights[i]
    return _jpeg(out, quality=88)


def problem(title: str, reason: str) -> bytes:
    """A 4:3 picture saying why there's no picture (like a browser's
    broken image): sent in place of a camera snapshot that couldn't be
    read, so the notification says what went wrong."""
    _pil()
    w, h = 800, 600
    img = Image.new("RGB", (w, h), (34, 34, 34))
    d = ImageDraw.Draw(img)
    d.rectangle([12, 12, w - 13, h - 13], outline=(90, 90, 90), width=3)
    size = 84
    _warning(d, (w - size) / 2, 150, size)
    _text(d, (w / 2, 270), title, True, 40, (235, 235, 235), center=True)
    f = font(False, 26)
    reason = reason[:1].upper() + reason[1:]
    lines: List[str] = []
    for word in reason.split():
        if lines and d.textlength(lines[-1] + " " + word, font=f) <= w - 120:
            lines[-1] += " " + word
        else:
            lines.append(word)
    for i, line in enumerate(lines[:6]):
        _text(d, (w / 2, 340 + i * 36), _fit(d, line, f, w - 120), False, 26,
              (190, 190, 190), center=True)
    return _jpeg(img, quality=88)


def _jpeg(img: Any, **how: Any) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", **how)
    return out.getvalue()


class TooLarge(ValueError):
    """More pixels than there is memory for."""


def _open(data: bytes, kinds: Sequence[str], most: float) -> Any:
    from PIL import Image
    # (reads the header only: a few hundred kB of PNG can hold enough pixels
    # to take hundreds of MB)
    img = Image.open(io.BytesIO(data), formats=kinds)
    if img.width * img.height > most:
        raise TooLarge(f"the picture is too large ({img.width} x "
                       f"{img.height})")
    return img


def convert(data: bytes, kinds: Sequence[str], most: float,
            room: float) -> bytes:
    """A picture of another kind as a JPEG."""
    img = _open(data, kinds, most)
    if img.width * img.height > room:
        raise MemoryError(f"too little memory for {img.width} x {img.height}")
    return _jpeg(img.convert("RGB"), quality=90)


def turned(data: bytes, by: int, most: float) -> bytes:
    """A picture turned (by: Pillow's number for it, turn._PILLOW), with its
    own quality."""
    from PIL import JpegImagePlugin
    with _open(data, ("JPEG", "PNG"), most) as img:
        how = {"qtables": img.quantization,
               "subsampling": JpegImagePlugin.get_sampling(img)}
        if img.info.get("icc_profile"):
            how["icc_profile"] = img.info["icc_profile"]
        if img.mode not in ("L", "RGB"):
            how, img = {"quality": 90}, img.convert("RGB")
        return _jpeg(img.transpose(by), **how)


def _made(job: Dict[str, Any], data: bytes) -> bytes:
    what = job["what"]
    if what == "rows":
        return render(job["rows"], job["words"])
    if what == "problem":
        return problem(job["title"], job["reason"])
    if what == "convert":
        return convert(data, job["kinds"], job["most"],
                       job["room"])
    if what == "turn":
        return turned(data, job["by"], job["most"])
    raise ValueError(what)


def _modest(seconds: int) -> None:
    """The lowest priority for the processor; the first to go when the
    computer runs out of memory; and over in time even when nobody is left
    to end it.

    (The first to go: where systemd runs Moonraker, its OOMPolicy may end
    Moonraker with it, and start it again. Were it not the first, the system
    would take the biggest instead, which can be Klipper, and with it the
    print. That something else uses the memory up while a picture is made is
    all that is left of it: for what it takes itself, _fence.)"""
    try:
        os.setpriority(os.PRIO_PROCESS, 0, 19)
    except (AttributeError, OSError):
        pass
    try:
        with open("/proc/self/oom_score_adj", "w", encoding="ascii") as f:
            f.write("1000")
    except OSError:
        pass
    try:
        import signal
        signal.alarm(seconds)
    except (ImportError, AttributeError):
        pass


def _fence(room: int) -> None:
    """No more than `room` MB from now on: what is over ends in a
    MemoryError here, never in the system looking for whom to end."""
    try:
        import resource
        now = {}
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                k, _, v = line.partition(":")
                if k in ("VmSize", "VmData"):
                    now[k] = int(v.split()[0]) * 1024
        # (what it writes to. A kernel before 4.7 counts only a part of that:
        # so its addresses too, with room for the libraries' files, which
        # take addresses and hardly any memory)
        for kind, had, more in (
                (resource.RLIMIT_DATA, now["VmData"], 0),
                (resource.RLIMIT_AS, now["VmSize"], 96)):
            resource.setrlimit(kind, (had + (room + more) * 1024 * 1024,
                                      resource.getrlimit(kind)[1]))
    except (ImportError, AttributeError, OSError, ValueError, KeyError):
        pass


def main() -> None:
    _modest(60)
    given = sys.stdin.buffer
    asked = json.loads(given.readline())
    _modest(int(asked["seconds"]) + 1)
    if int(asked.get("room", -1)) >= 0:
        _fence(int(asked["room"]))
    try:
        data = given.read()
        made = [_made(job, data) for job in asked["do"]]
        said: Dict[str, Any] = {"sizes": [len(x) for x in made]}
    except Exception as e:
        made = []
        said = {"error": str(e) or type(e).__name__,
                "kind": type(e).__name__}
    out = sys.stdout.buffer
    out.write(json.dumps(said).encode() + b"\n")
    for x in made:
        out.write(x)
    out.flush()
