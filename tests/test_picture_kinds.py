#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A camera that answers with a PNG or WebP picture: the picture itself,
converted, not a piece of the file that happens to start as a JPEG does.

  python3 tests/test_picture_kinds.py"""

import io
import os
import random
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402
from PIL import Image  # noqa: E402

pn, check = tp.pn, tp.check
SIZE = (640, 480)


def camera_like(kind, **how):
    """A picture with a camera's noise: its file holds nearly every pair
    of bytes, a JPEG's first two and last two among them."""
    for seed in range(50):
        rnd = random.Random(seed)
        img = Image.new("RGB", SIZE)
        img.putdata([((x * 255 // SIZE[0] + n) % 256,
                      (y * 255 // SIZE[1] + n) % 256, (x + y + n) % 256)
                     for y in range(SIZE[1]) for x in range(SIZE[0])
                     for n in (rnd.randint(-12, 12),)])
        out = io.BytesIO()
        img.save(out, kind, **how)
        data = out.getvalue()
        if b"\xff\xd9" in data[data.find(b"\xff\xd8") + 2:] and \
                b"\xff\xd8" in data:
            return data
    raise AssertionError("no such picture made")


def test_other_kinds():
    print("A PNG or WebP camera picture is converted whole")
    served = {"cam.png": camera_like("PNG"),
              "cam.webp": camera_like("WEBP", lossless=True)}

    class Cam(BaseHTTPRequestHandler):
        def do_GET(self):
            data = served[self.path.strip("/")]
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Cam)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        for name, data in served.items():
            check(f"{name} holds a JPEG's first bytes (the test's own)",
                  b"\xff\xd8" in data and b"\xff\xd9" in data)
            got, why = pn.PushNotifications._read_picture(
                f"http://127.0.0.1:{httpd.server_address[1]}/{name}")
            try:
                with Image.open(io.BytesIO(got or b"")) as img:
                    img.load()
                    seen = (img.format, img.size)
            except Exception as e:
                seen = (type(e).__name__, str(e))
            check(f"{name}: the whole picture, as a JPEG",
                  seen == ("JPEG", SIZE), (seen, why))
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    test_other_kinds()
    print(f"\n{tp._passes} passed, {tp._failures} failed")
    sys.exit(1 if tp._failures else 0)
