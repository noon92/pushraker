#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pictures are made by a program of their own, which ends with them:
nothing of Pillow is ever in the process Pushraker runs in (images.py,
drawing.py).

  python3 tests/test_images.py"""

import asyncio
import base64
import glob
import io
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

# Run in a Python of its own (test_never_here): the tests' has Pillow for
# their own use
ALONE = r"""
import asyncio, base64, os, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
here, png, jpeg = sys.argv[1:4]
png, jpeg = (open(p, "rb").read() for p in (png, jpeg))


class Never:
    # (find_spec still finds it: only its being loaded is an error)
    def find_spec(self, name, path=None, target=None):
        if name.startswith("PIL."):
            raise AssertionError(name + " imported")


sys.meta_path.insert(0, Never())
sys.path.insert(0, os.path.join(here, "..", "src"))
from pushraker import component as pn, i18n, images, turn


class Cam(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(png)))
        self.end_headers()
        self.wfile.write(png)

    def log_message(self, *a):
        pass


httpd = HTTPServer(("127.0.0.1", 0), Cam)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
P = pn.PushNotifications
turn._by_jpegtran = lambda *_a: None
c = P.__new__(P)
c.name, c._on_printer = "X", False
row = {"toolhead": "T1", "status": "red", "remaining": 5., "full": 1000.,
       "colour": (1, 2, 3), "name": "PLA"}
made = {
    "camera, PNG": P._read_picture(
        "http://127.0.0.1:%d/x" % httpd.server_address[1])[0],
    "turned": turn.turned(jpeg, 3),
    "spools": open(c._render_rows([row]), "rb").read(),
    "no picture": open(P._problem_picture("why"), "rb").read(),
    "sent": open(P._api_picture(base64.b64encode(png).decode()),
                 "rb").read()}
bad = [k for k, v in made.items() if not (v or b"").startswith(b"\xff\xd8")]
if made["turned"] == jpeg or turn.noted(made["turned"]) != 1:
    bad.append("not turned")
loaded = [m for m in sys.modules if m.split(".")[0] == "PIL"
          or m == "pushraker.drawing"]
print("bad", bad, "loaded", loaded)
"""


def png_jpeg():
    from PIL import Image
    out = []
    for kind in ("PNG", "JPEG"):
        b = io.BytesIO()
        Image.linear_gradient("L").resize((320, 240)).convert("RGB").save(
            b, kind)
        out.append(b.getvalue())
    return out


def test_never_here(check):
    print("Pillow is never in Pushraker's own process")
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for name, data in zip(("a.png", "a.jpg"), png_jpeg()):
            files.append(os.path.join(tmp, name))
            with open(files[-1], "wb") as f:
                f.write(data)
        r = subprocess.run([sys.executable, "-c", ALONE, HERE] + files,
                           capture_output=True, text=True,
                           env=dict(os.environ, TMPDIR=tmp))
        check("every kind of picture made, and nothing of it loaded",
              r.stdout.strip().endswith("bad [] loaded []"),
              r.stdout + r.stderr[-1500:])
    # (wherever else it would be loaded: by name, or by a library that has
    # a way of its own to make a picture)
    named = re.compile(r"^\s*(?:from|import)\s+PIL\b|import_module\(.PIL"
                       r"|\.to_image\(|\.from_image\("
                       r"|^\s*(?:from \.|from pushraker|import).*\bdrawing\b",
                       re.M)
    found = [os.path.relpath(p, ROOT) for top in (
        "src", "harnesses", "plugins") for p in glob.glob(
            os.path.join(ROOT, top, "**", "*.py"), recursive=True)
        if named.search(open(p, encoding="utf-8").read())]
    check("no code but the program's loads it",
          found == [os.path.join("src", "pushraker", "drawing.py")], found)


def rows(name="PLA"):
    return [dict(toolhead="Toolhead 1", status="red", remaining=12.,
                 full=1000., colour=[(200, 30, 30), (20, 20, 220)], name=name,
                 needs="Needs 40 g", mmu={"slot": object()},
                 refills=[dict(toolhead="Toolhead 2", remaining=800.,
                               full=None, colour=(1, 2, 3), name="PETG",
                               status="green", match="Exact", inexact=True)])]


class Counted:
    """subprocess.Popen as images.py sees it."""

    def __init__(self, error=None):
        self.error, self.made = error, []
        self.PIPE, self.TimeoutExpired = -1, subprocess.TimeoutExpired
        self.SubprocessError = subprocess.SubprocessError

    def Popen(self, *a, **kw):
        if self.error:
            raise self.error
        self.made.append(subprocess.Popen(*a, **kw))
        return self.made[-1]


class With:
    """images.py with these of its names changed for a while."""

    def __init__(self, images, **names):
        self.images, self.names = images, names

    def __enter__(self):
        self.had = {n: getattr(self.images, n) for n in self.names}
        for n, v in self.names.items():
            setattr(self.images, n, v)
        return self.names.get("subprocess")

    def __exit__(self, *_a):
        for n, v in self.had.items():
            setattr(self.images, n, v)


def failure(images, jobs=None, data=b""):
    began = time.monotonic()
    try:
        images.work(jobs or [images.rows_job(rows())], data)
        return None, "", time.monotonic() - began
    except images.Failed as e:
        return type(e).__name__, str(e), time.monotonic() - began


def test_program(tp, images):
    from PIL import Image
    check = tp.check
    print("The program that makes them")
    with With(images, subprocess=Counted()) as counted:
        got = images.work([images.rows_job(rows()),
                           images.rows_job(rows("Another, longer name"))])
        sizes = [Image.open(io.BytesIO(x)).size for x in got]
        check("two pictures of one notification: one program",
              len(counted.made) == 1 and len(got) == 2
              and got[0] != got[1] and sizes[0][0] == 600, sizes)
        check("...gone once they are made",
              counted.made[0].returncode == 0)
        cmd = counted.made[0].args
        check("...started with nothing of the user's surroundings",
              "-I" in cmd and "-S" in cmd, cmd)
    png, jpeg = png_jpeg()
    check("a picture it can't read: said as that",
          failure(images, [{"what": "convert", "kinds": ["PNG"], "most": 1e9,
                            "room": 1e9}], b"<html>")[0] == "Unreadable")
    kinds = [failure(images, [{"what": "convert", "kinds": ["PNG"],
                               "most": m, "room": r}], png)[0]
             for m, r in ((1000, 1e9), (1e9, 1000), (1e9, -5), (1e9, 1e9))]
    check("too many pixels, or too many for the memory that is left",
          kinds == ["TooLarge", "Failed", "Failed", None], kinds)
    linux = sys.platform.startswith("linux")
    if linux:
        see = ("import sys; sys.path.append(sys.argv[1]); import drawing, os;"
               "drawing._modest(9); import signal; "
               "sys.exit('%s %s %s' % (os.getpriority(0, 0), "
               "open('/proc/self/oom_score_adj').read().strip(), "
               "signal.alarm(0)))")
        with With(images, _CODE=see):
            said = failure(images)[1]
        check("the lowest priority, the first to go when memory runs out, "
              "and a time limit of its own", said == "19 1000 9", said)


def test_trouble(tp, images):
    pn, check = tp.pn, tp.check
    print("What keeps it from making one")
    png, jpeg = png_jpeg()
    tp.reset_world()
    _server, c = tp.make({}, {})
    before = set(glob.glob(os.path.join(tempfile.gettempdir(),
                                        "pushraker_*")))
    full = OSError(12, "Cannot allocate memory")
    with With(images, subprocess=Counted(full)):
        kind, why, _s = failure(images)
        check("it can't be started: the reason",
              kind == "Failed" and "Cannot allocate memory" in why, why)
        check("...no spool picture, and the notification's text goes",
              c._render_rows(rows()) is None
              and c._render_all([rows()] * 2) == [None, None])
        path = c._api_picture(base64.b64encode(jpeg).decode())
        with open(path, "rb") as f:
            check("...a JPEG another program sent: as it came",
                  f.read() == jpeg)
        os.remove(path)
        os.rmdir(os.path.dirname(path))
        try:
            why = c._api_picture(base64.b64encode(png).decode())
        except ValueError as e:
            why = str(e)
        check("...another kind of picture: why not",
              why == "only JPEG on this printer", why)
        had, pn.turn._by_jpegtran = pn.turn._by_jpegtran, lambda *_a: None
        try:
            check("...a camera that is upside down: a note in the picture",
                  pn.turn.noted(pn.turn.turned(jpeg, 3)) == 3)
        finally:
            pn.turn._by_jpegtran = had
    check("nothing left in the temp folder", before == set(glob.glob(
        os.path.join(tempfile.gettempdir(), "pushraker_*"))))
    kill = "import os; os.kill(os.getpid(), 9)"
    if os.name != "nt":
        with With(images, _CODE=kill):
            kind, why, _s = failure(images)
        check("ended by the system: said", kind == "Failed"
              and "signal 9" in why, why)
    with With(images, _CODE="import sys; sys.exit('broken')"):
        kind, why, _s = failure(images)
    check("one that can't run: its last line", (kind, why) == (
        "Failed", "broken"), (kind, why))
    sleep = "import time; time.sleep(60)"
    with With(images, _CODE=sleep, WAIT=1., subprocess=Counted()) as n:
        kind, why, took = failure(images)
        check("one that hangs: ended after its time",
              kind == "Failed" and "1 s" in why and took < 10
              and n.made[0].returncode is not None, (why, took))
    with With(images, _CODE=sleep, subprocess=Counted()) as n:
        threading.Timer(.5, images.within.soon, (.2,)).start()
        try:
            kind, why, took = failure(images)
            check("Pushraker (or Moonraker) stopping: ended with it",
                  kind == "Failed" and "stopping" in why and took < 10
                  and n.made[0].returncode is not None, (why, took))
        finally:
            images.within.on_again()
    check("the next picture is made", failure(images)[0] is None)


def test_memory(tp, images):
    pn, check = tp.pn, tp.check
    print("Memory: enough for it, or it isn't started; and never more")
    big = [dict(rows()[0], refills=rows()[0]["refills"] * 8)] * 16
    jobs = {"why there is no picture": {"what": "problem", "title": "T",
                                        "reason": "r"},
            "one spool": images.rows_job([dict(rows()[0], refills=[])]),
            "8 toolheads with 3 refills each": images.rows_job(
                [dict(rows()[0], refills=rows()[0]["refills"] * 3)] * 8),
            "16 with 8": images.rows_job(big)}
    real = images.bootguard.free_mb
    try:
        for name, job in jobs.items():
            takes = images.need(job) + images.SPARE
            with With(images, subprocess=Counted()) as n:
                images.bootguard.free_mb = lambda: takes - 1
                kind, why, _s = failure(images, [job])
                check(f"{name}, 1 MB too little: not started, and why",
                      kind == "Failed" and "MB of memory free" in why
                      and not n.made, why)
                images.bootguard.free_mb = lambda: takes
                kind, why, _s = failure(images, [job])
                check(f"...with {takes} MB: made", kind is None, why)
        if sys.platform.startswith("linux"):
            images.bootguard.free_mb = lambda: 60
            with With(images, need=lambda _j: 0):
                kind, why, _s = failure(images, [jobs["16 with 8"]])
            check("one that takes more than there is ends by itself",
                  kind == "Failed" and "signal" not in why, (kind, why))
            with With(images, need=lambda _j: 0):
                kind, why, _s = failure(images, [
                    {"what": "convert", "kinds": ["PNG"], "most": 1e9,
                     "room": 1e9}], bytes(200 << 20))
            check("...also for what it is given", kind == "Failed"
                  and "signal" not in why, (kind, why))
        images.bootguard.free_mb = lambda: 5
        with With(images, subprocess=Counted()) as n:
            got = (pn.PushNotifications._problem_picture("no answer"),
                   failure(images, [{"what": "convert", "kinds": ["PNG"],
                                     "most": 1e9, "room": 1e9}],
                           png_jpeg()[0])[0])
            check("a camera without a picture, or with a PNG, while 5 MB are "
                  "free: no program", got == (None, "Failed")
                  and not n.made, got)
    finally:
        images.bootguard.free_mb = real


def test_stuck(tp, images):
    check = tp.check
    print("One that waits for a disk and can't be ended")

    class Stuck(subprocess.Popen):
        gone = False

        def wait(self, timeout=None):
            if self.gone:
                return super().wait(timeout)
            if timeout is None:
                raise AssertionError("waited for without an end")
            raise subprocess.TimeoutExpired("x", timeout)

        def poll(self):
            return super().poll() if self.gone else None
    counted = Counted()
    made = counted.made
    counted.Popen = lambda *a, **kw: made.append(Stuck(*a, **kw)) or made[-1]
    with With(images, _CODE="import time; time.sleep(60)", WAIT=1.,
              subprocess=counted):
        kind, why, took = failure(images)
        check("given up all the same", kind == "Failed" and "1 s" in why
              and took < 5, (why, took))
        kind, why, took = failure(images)
        check("...no other beside it", kind == "Failed" and "last one" in why
              and len(made) == 1 and took < 1, (why, took, len(made)))
        Stuck.gone = True
        made[0].wait(5)
    check("...until it has ended", failure(images)[0] is None)


def test_python(tp, images):
    check = tp.check
    print("Which Python runs it")
    real = sys.executable
    other = [None, "", "/opt/moonraker/moonraker", "/gone/python3"]
    try:
        got = []
        for x in other:
            sys.executable = x
            got.append(images.python())
        check("never a program that only has Python in it",
              not set(got) & set(other) and all(
                  g is None or os.path.basename(g).startswith("python")
                  for g in got), got)
        sys.executable, sys.frozen = real, True
        kind, why, _s = failure(images)
        check("none there: no picture, and why", kind == "Failed"
              and "Python" in why, why)
    finally:
        sys.executable = real
        if hasattr(sys, "frozen"):
            del sys.frozen
    had = os.environ.get("PYTHONPATH")
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "json.py"), "w") as f:
            f.write("raise SystemExit('taken')")
        os.environ["PYTHONPATH"] = tmp
        try:
            check("a PYTHONPATH meant for something else isn't followed",
                  failure(images)[0] is None)
        finally:
            os.environ.pop("PYTHONPATH")
            if had is not None:
                os.environ["PYTHONPATH"] = had


async def test_nothing_to_draw(tp, images):
    pn, check = tp.pn, tp.check
    print("A picture that is sent as it is")
    _png, jpeg = png_jpeg()
    tp.reset_world()
    _server, c = tp.make({}, {})
    c._camera_picture = lambda url: (jpeg, "")
    with With(images, subprocess=Counted()) as counted:
        path = c._fetch_snapshot_sync(url="http://cam/shot")
        with open(path, "rb") as f:
            check("a camera's JPEG starts no program",
                  f.read() == jpeg and not counted.made)
        c._turns = {"http://cam/down": [("down", 3, True)]}
        jpegtran, pn.turn._by_jpegtran = pn.turn._by_jpegtran, \
            lambda *_a: None
        try:
            c.env = types.SimpleNamespace(cameras={
                "down": {"snapshot": "http://cam/down"}})
            c._cam_sizes, c._cams_tried = {}, set()
            c._learn_cams()
            for _ in range(200):
                if c._cam_sizes:
                    break
                await asyncio.sleep(.02)
            await asyncio.sleep(.2)
            check("nor does one taken only to see how large it is, of a "
                  "camera that is upside down", c._cam_sizes
                  and not counted.made, (c._cam_sizes, counted.made))
            c._picture("http://cam/down")
            check("...whose pictures for a notification do",
                  len(counted.made) == 1)
        finally:
            pn.turn._by_jpegtran = jpegtran


if __name__ == "__main__":
    failed = []

    def alone(name, ok, detail=""):
        print(f"  {'ok   ' if ok else 'FAIL '} {name}"
              + ("" if ok else f": {detail}"))
        if not ok:
            failed.append(name)
    test_never_here(alone)
    import test_pushraker as tp
    test_program(tp, tp.pn.images)
    test_trouble(tp, tp.pn.images)
    test_memory(tp, tp.pn.images)
    test_stuck(tp, tp.pn.images)
    test_python(tp, tp.pn.images)
    asyncio.run(test_nothing_to_draw(tp, tp.pn.images))
    print(f"\n{tp._passes} passed, {tp._failures + len(failed)} failed")
    sys.exit(1 if tp._failures or failed else 0)
