#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A camera flipped or rotated in Fluidd, Mainsail or OctoPrint: its
pictures in notifications too (turn.py).

  python3 tests/test_turn.py"""

import asyncio
import base64
import importlib
import io
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
from PIL import Image, ImageChops, ImageOps, ImageStat  # noqa: E402

pn, check = tp.pn, tp.check
turn = pn.turn
CORNERS = ((220, 30, 30), (30, 200, 30), (40, 40, 230), (230, 220, 40))
ALL = [(h, v, r) for r in (0, 90, 180, 270) for h in (0, 1) for v in (0, 1)]


def scene(wide=320, high=240):
    """A picture with another colour in each corner."""
    img = Image.new("RGB", (wide, high))
    for k, c in enumerate(CORNERS):
        img.paste(c, (k % 2 * wide // 2, k // 2 * high // 2,
                      wide // 2 * (1 + k % 2), high // 2 * (1 + k // 2)))
    return img


def jpeg(img, **how):
    out = io.BytesIO()
    img.save(out, "JPEG", **dict({"quality": 90}, **how))
    return out.getvalue()


def shown(data):
    """As a browser shows it: by its note too."""
    return ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert(
        "RGB")


def in_fluidd(img, h, v, r):
    """scaleX(-1) scaleY(-1) rotate(r): CSS does the last one first."""
    img = img.rotate(-r, expand=True)
    img = ImageOps.mirror(img) if h else img
    return ImageOps.flip(img) if v else img


def alike(a, b):
    return a.size == b.size and max(ImageStat.Stat(
        ImageChops.difference(a, b)).mean) < 3


def without(*names):
    """turn.py with these ways of turning taken away; call it to undo."""
    kept = {n: getattr(turn, n) for n in names}
    for n in names:
        setattr(turn, n, lambda *_a: None)
    return lambda: [setattr(turn, n, f) for n, f in kept.items()]


def test_ways():
    print("Every flip and rotation, as Fluidd and Mainsail show it")
    img = scene()
    data = jpeg(img)
    ways = [("Pillow", ("_by_jpegtran",)),
            ("a note, without both", ("_by_jpegtran", "_by_pillow"))]
    if shutil.which("jpegtran"):
        ways.append(("jpegtran", ("_by_pillow",)))
    else:
        print("  (jpegtran isn't installed here: not tried)")
    for name, off in ways:
        back = without(*off)
        wrong = [w for w in ALL if not alike(shown(turn.turned(
            data, turn.way(*w))), in_fluidd(img, *w))]
        noted = [w for w in ALL if turn.noted(turn.turned(
            data, turn.way(*w))) != 1]
        back()
        check(f"with {name}", not wrong, wrong)
        check("...and only then a note in the file",
              bool(noted) == (len(off) == 2 and name != "jpegtran"), noted)
    check("not flipped: the same file", turn.turned(data, 1) is data)
    odd = [turn.way(*w) for w in ((0, 0, "x"), (None, None, None),
                                  (0, 0, 45), (0, 0, 360))]
    check("a rotation that isn't one: none", odd == [1] * 4, odd)


def test_note_first():
    print("A picture with a note of its own (a phone used as a camera)")
    img = scene()
    for own in range(2, 9):
        exif = Image.Exif()
        exif[0x0112] = own
        data = jpeg(img, exif=exif)
        for off in (("_by_jpegtran",), ("_by_jpegtran", "_by_pillow")):
            back = without(*off)
            wrong = [w for w in ALL if not alike(
                shown(turn.turned(data, turn.way(*w))),
                in_fluidd(shown(data), *w))]
            back()
            check(f"note {own}, " + ("Pillow" if len(off) == 1 else "note"),
                  not wrong, wrong)
    exif = Image.Exif()
    exif[0x0112] = 3
    data = jpeg(img, exif=exif)
    got = turn.turned(data, 3)
    check("upside down twice: only the note goes, nothing is lost",
          turn.noted(got) == 1 and ImageChops.difference(
              Image.open(io.BytesIO(got)),
              Image.open(io.BytesIO(data))).getbbox() is None)


def test_loss():
    print("What is lost")
    noise = Image.effect_noise((640, 480), 40).convert("RGB")
    data = jpeg(noise, quality=80, subsampling=1)
    plain = Image.open(io.BytesIO(data)).convert("RGB")
    if shutil.which("jpegtran"):
        got = turn._by_jpegtran(data, 3)
        check("jpegtran: nothing", got is not None and alike(
            Image.open(io.BytesIO(got)).convert("RGB"), ImageOps.flip(
                ImageOps.mirror(plain))) and turn._by_jpegtran(got, 3)
            and ImageChops.difference(Image.open(io.BytesIO(
                turn._by_jpegtran(got, 3))).convert("RGB"),
                plain).getbbox() is None)
    got = turn._by_pillow(data, 3)
    check("Pillow: about the same size, the same quality",
          abs(len(got) - len(data)) < len(data) / 20
          and Image.open(io.BytesIO(got)).quantization
          == Image.open(io.BytesIO(data)).quantization, (len(got), len(data)))
    whole = [(turn._lossless(jpeg(Image.new("RGB", (w, h)), subsampling=s), t))
             for w, h, s, t in ((1920, 1080, 2, 4), (1920, 1080, 1, 4),
                                (1920, 1080, 2, 2), (1920, 1080, 2, 8),
                                (1920, 1080, 2, 6))]
    check("a size jpegtran can't turn without a rest isn't given to it",
          whole == [False, True, True, True, False], whole)
    print("What it may cost")
    said = [turn.noted(turn.turned(data, 3, *x)) for x in (
        (10 ** 8, -1), (1000, -1), (10 ** 8, 5), (10 ** 8, 500))]
    check("too many pixels, or too little memory: only the note",
          said == [1, 3, 3, 1], said)
    back = without("_by_jpegtran")
    junk = data[:20] + b"\0\0" + data[20:]        # (Pillow reads over it)
    check("...also where only Pillow can tell its size",
          turn._frame(junk)[:2] == (0, 0)
          and turn.turned(junk, 3) != junk
          and turn.turned(junk, 3, 1000) == junk
          and turn.turned(junk, 3, 10 ** 8, 9) == junk)
    back()
    odd = (b"\xff\xd8", b"\xff\xd8\xff", data[:300], data[:-900],
           b"\xff\xd8\xff\xe1\0\x02" * 9, b"\xff\xd8\xff\xc0\0\x04ab",
           b"\xff\xd8" + b"\xff" * 99, b"GIF89a", b"")
    check("a damaged picture: something is always sent",
          all(isinstance(turn.turned(x, w), bytes) and (turn.turned(x, w)
              or not x) for x in odd for w in range(1, 9)))


class Cam(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(jpeg(scene()))

    def log_message(self, *a):
        pass


def webcam(name, snapshot, stream, h=False, v=False, r=0):
    c = tp.Webcam(name, snapshot, stream)
    c.flip_horizontal, c.flip_vertical, c.rotation = h, v, r
    c.service = "mjpegstreamer"
    return c


async def test_changed():
    print("Two cameras with one address; a camera changed later")
    tp.reset_world()
    cams = [webcam("plain", "http://cam/a", "http://cam/s"),
            webcam("turned", "http://cam/a", "http://cam/s", r=180),
            webcam("adaptive", "http://cam/q", "http://10.9.8.7/live",
                   r=180)]
    cams[2].service = "mjpegstreamer-adaptive"
    os.makedirs(os.path.join(tp.WORK, "data", "config"), exist_ok=True)
    server = tp.Server()
    server.extra_components = {"webcam": tp.Webcams(cams)}
    probe, pn.PROBE_IMAGE = pn.PROBE_IMAGE, lambda url: True
    c = pn.PushNotifications(tp.Config(server, dict(name="U1")))
    c._read_picture = lambda url: (jpeg(scene()), "")
    tp.STATE["print_stats"] = tp.ps("standby")
    try:
        await server.handlers["server:klippy_ready"]()
        await parts.pause(.3)
        used = []
        for name in ("plain", "turned"):
            c.settings["camera"] = name
            used.append(c._turn_of("http://cam/a"))
        check("each as it is turned itself, by the one in use",
              used == [1, 3], used)
        check("adaptive: its video is the snapshot, whatever the stream",
              c._turn_of("http://cam/q") == 3)
        # In Fluidd, during a print, with Pushraker's page closed
        cams[2].rotation = 90
        server.extra_components["webcam"] = tp.Webcams(cams)
        await server.handlers["webcam:webcams_changed"]({"webcams": []})
        check("turned another way in Fluidd: known at once",
              c._turn_of("http://cam/q") == 6)
    finally:
        pn.PROBE_IMAGE = probe


async def test_printer():
    print("On a printer")
    tp.reset_world()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Cam)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/"
    cams = [webcam("plain", base + "a", base + "s"),
            webcam("down", base + "b", base + "s", r=180),
            webcam("side", base + "c", "/webcam/webrtc", h=True, r=90),
            webcam("elsewhere", base + "d", "http://10.9.8.7/live", r=180),
            webcam("asks", base + "e?rotate=180", base + "live", r=180)]
    os.makedirs(os.path.join(tp.WORK, "data", "config"), exist_ok=True)
    server = tp.Server()
    server.extra_components = {"webcam": tp.Webcams(cams)}
    c = pn.PushNotifications(tp.Config(server, dict(name="U1")))
    if os.path.exists(c._cam_sizes_path):
        os.remove(c._cam_sizes_path)
    tp.STATE["print_stats"] = tp.ps("standby")
    await server.handlers["server:klippy_ready"]()
    await parts.pause(.3)
    plain_lookup = server.lookup_component
    img = scene()
    try:
        def right(name, how, turning=""):
            data, why = c._picture(c.env.cameras[name]["snapshot"], turning)
            return alike(shown(data), in_fluidd(img, *how))
        up = (0, 0, 0)
        check("not flipped or rotated: as it was", right("plain", up)
              and "turn" not in c.env.cameras["plain"])
        check("upside down: turned", right("down", (0, 0, 180)))
        check("on its side and flipped", right("side", (1, 0, 90)))
        check("its video from another device: not by itself",
              right("elsewhere", up))
        check("...nor where the address asks for a turned picture",
              right("asks", up))
        c.settings["picture_turn"] = "no"
        check("No: none", right("down", up) and right("side", up))
        c.settings["picture_turn"] = "yes"
        check("Yes: each one", right("elsewhere", (0, 0, 180))
              and right("plain", up))
        c.settings["picture_turn"] = "Yes"
        check("...written by hand with a capital too",
              right("elsewhere", (0, 0, 180)))
        check("the page's choice, not saved yet", right("down", up, "no"))
        c.settings["picture_turn"] = "auto"
        path = c._fetch_snapshot_sync(url=c.env.cameras["down"]["snapshot"])
        with open(path, "rb") as f:
            check("a notification's file", alike(shown(f.read()), in_fluidd(
                img, 0, 0, 180)))
        got = await c._ep_preview_image(tp.WebRequest("POST", {
            "key": "complete", "image": "camera", "camera": "side"}))
        data = base64.b64decode(str(got["image"]).split(",")[-1])
        check("the notification editor's", alike(shown(data), in_fluidd(
            img, 1, 0, 90)))
        got = await c._ep_preview_image(tp.WebRequest("POST", {
            "key": "complete", "image": "camera", "camera": "side",
            "turn": "no"}))
        check("...with No chosen on the page", alike(shown(base64.b64decode(
            str(got["image"]).split(",")[-1])), img))
        config = server.endpoints["/server/pushraker/config"]
        saved = [(await config(tp.WebRequest("POST", {
            "picture_turn": x})))["picture_turn"] for x in (
                "no", "yes", "auto")]
        check("saved", saved == ["no", "yes", "auto"], saved)
        try:
            await config(tp.WebRequest("POST", {"picture_turn": "left"}))
            why = ""
        except Exception as e:
            why = str(e)
        check("anything else is refused, and says what it may be",
              "auto, yes or no" in why, why)
        view = {n: dict(x) for n, x in (await c._view())["meta"][
            "cameras"].items()}
        check("the room for it: the camera's size, and that it is on its "
              "side", view["side"].get("size") == [320, 240]
              and view["side"].get("turn") == {"auto": True, "side": True}
              and view["elsewhere"]["turn"]["auto"] is False
              and "turn" not in view["plain"], view)
        c._camera_picture = lambda url: (jpeg(img), "")
        data, _why = c._picture("printer:camera", "yes")
        check("the printer's own camera: never", data == jpeg(img))
        del c._camera_picture

        def gone(n, d=None):
            if n == "webcam":
                raise RuntimeError("not connected")
            return plain_lookup(n, d)
        url = c.env.cameras["down"]["snapshot"]
        server.lookup_component = gone
        c.env = await c._env()
        data, _why = c._picture(url)
        check("the printer can't be asked at the moment: as before",
              "down" not in c.env.cameras and alike(
                  shown(data), in_fluidd(img, 0, 0, 180)))
    finally:
        httpd.shutdown()


def test_same_source():
    print("A picture that surely comes as the video does")
    yes = [("http://127.0.0.1/webcam/?action=snapshot",
            "http://127.0.0.1/webcam/?action=stream"),
           ("http://127.0.0.1:8080/snapshot", "http://127.0.0.1/webcam/x"),
           ("http://h:1984/api/frame.jpeg?src=a&rotate=90",
            "http://h:1984/api/stream.mjpeg?src=a&rotate=90")]
    no = [("http://a/1", "http://b/1"), ("http://a/1?flip=h", "http://a/1"),
          ("http://h/f?rotate=90", "http://h/s?rotate=180"),
          ("http://[", "http://a")]
    got = [turn.same_source(*x) for x in yes + no]
    check("the same device, turned the same", got == [True] * 3
          + [False] * 4, got)


async def test_standalone():
    print("Standalone: what the printer's Moonraker and OctoPrint say")
    shim, octo = (importlib.import_module(
        pn.extensions.REGISTRY.module(h).__name__ + "." + name)
        for h, name in (("moonraker", "shim"), ("marlin", "octoprint")))
    cam = shim.Webcam(None, {"name": "x", "flip_vertical": True,
                             "rotation": 270})
    check("Moonraker's", turn.of_camera(cam) == turn.way(0, 1, 270)
          and turn.of_camera(shim.Webcam(None, {"name": "x"})) == 1)
    told = []
    fake = importlib.import_module("types").SimpleNamespace(
        handlers={"webcam:webcams_changed": [told.append]})
    fake.send_event = lambda n, *a: shim.Shim.send_event(fake, n, *a)
    await shim.Shim._on_webcams(fake, {"webcams": []})
    check("a camera changed there is passed on", told == [{"webcams": []}])
    cams = octo.cameras({"webcams": [{
        "name": "cam", "flipH": True, "flipV": False, "rotate90": True,
        "compat": {"snapshot": "/s.jpg", "stream": "/v"}}]}, "http://o")
    old = octo.cameras({"snapshotUrl": "/s.jpg", "flipV": True}, "http://o")
    check("OctoPrint's, each webcam's own; an older one's",
          [c["turn"] for c in cams + old] == [
              {"flip_horizontal": True, "flip_vertical": False,
               "rotation": 90}, {"flip_horizontal": False,
                                 "flip_vertical": True, "rotation": 0}],
          (cams, old))
    img, wrong = scene(), []
    for h in (False, True):
        for v in (False, True):
            for r in (False, True):
                t = octo.turning({"flipH": h, "flipV": v, "rotate90": r})
                want = in_fluidd(img, h, v, 0)
                want = want.rotate(90, expand=True) if r else want
                got = in_fluidd(img, t["flip_horizontal"],
                                t["flip_vertical"], t["rotation"])
                if not alike(got, want):
                    wrong.append((h, v, r))
    check("OctoPrint's: flipped, then a quarter anticlockwise", not wrong,
          wrong)


async def main():
    for t in (test_ways, test_note_first, test_loss, test_same_source,
              test_changed, test_printer, test_standalone):
        r = t()
        if asyncio.iscoroutine(r):
            await asyncio.wait_for(r, 60)
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{tp._passes} passed, {tp._failures} failed")
    sys.exit(1 if tp._failures else 0)
