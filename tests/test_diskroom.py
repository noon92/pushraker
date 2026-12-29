#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A disk that is almost full (pushraker.diskroom), on real small disks: a
tmpfs mounted for each test (Linux, as root; skipped where that can't be
done). On test_pushraker.py's and test_standalone.py's stand-ins.

  python3 tests/test_diskroom.py [test_name ...]
"""

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402

pn = tp.pn
st, ex, dr = pn.cfgmod, pn.extensions, pn.diskroom
Request = tp.WebRequest
MB = dr.MB
DATA = os.path.join(tp.WORK, "data")
_passes = _failures = 0


class Skip(Exception):
    pass


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


@contextlib.contextmanager
def disk(where, mb):
    """A disk of so many MB at this folder."""
    os.makedirs(where, exist_ok=True)
    r = subprocess.run(["mount", "-t", "tmpfs", "-o", f"size={mb}m", "tmpfs",
                        where], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT) \
        if sys.platform == "linux" and os.geteuid() == 0 else None
    if r is None or r.returncode:
        raise Skip("no small disk can be mounted here")
    try:
        yield where
    finally:
        subprocess.run(["umount", "-l", where], check=False)
        dr.home("")
        dr._seen.clear()


def fill(where, leave):
    """The disk filled with one file, `leave` bytes left."""
    p = os.path.join(where, "somebody's.gcode")
    n = shutil.disk_usage(where).free - leave
    with open(p, "ab") as f:
        while n > 0:
            f.write(b"x" * min(n, MB))
            n -= MB
    dr.forget()
    return p


def component(services=None, **values):
    c = tp.make(dict(values), services or {})[1]
    dr.forget()
    return c


def notified(c, n, size=100000):
    """n notifications in the history, each with a picture."""
    pic = os.path.join(tempfile.mkdtemp(dir=tp.WORK), "snapshot.jpg")
    with open(pic, "wb") as f:
        f.write(b"\xff\xd8" + b"x" * size)
    for i in range(n):
        e = c.history.start("paused", "paused", "Print paused", f"n{i}", "",
                            [])
        if e is not None:
            e.picture(pic)
            e.add({"dest": "d", "name": "ntfy", "ok": True})
            c.history.finish(e)
    return [e["title"] for e in c.history.entries()]


class Client:
    """The printer's Moonraker, as far as its disk goes."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []
        self.connected = asyncio.Event()
        self.connected.set()

    async def call(self, method, params=None, timeout=None):
        self.asked.append((method, dict(params or {})))
        got = self.answers.get((method, (params or {}).get(
            "path") or (params or {}).get("root") or ""))
        if got is None:
            raise RuntimeError("not there")
        return got


async def test_limit():
    """What is almost full, for disks of every size"""
    check("a printer with 7 GB: about 140 MB", 130 * MB < dr.limit(
        7 << 30) < 150 * MB, dr.limit(7 << 30) // MB)
    check("a small data partition of 128 MB: 32 MB",
          dr.limit(128 * MB) == 32 * MB)
    check("a computer with 2 TB: 500 MB", dr.limit(2 << 40) == 500 * MB)
    sp = dr.Space(150 * MB, 7 << 30)
    check("room again only a quarter above the limit: it doesn't flip",
          not dr.is_low(sp) and dr.is_low(sp, True))
    check("a size that can't be read is never full",
          not dr.is_low(None) and not dr.low("/proc/none/there"))


async def test_history_makes_room():
    """On a printer: the oldest of the history go, never a user's file"""
    with disk(DATA, 64):
        tp.reset_world()
        c = component()
        had = notified(c, 20)
        check("with room, the history is kept", len(had) == 20, had)
        mine = fill(DATA, 15 * MB + 200000)     # (under the 16 MB)
        check("the disk counts as almost full", dr.low(), dr.space())
        size = os.path.getsize(mine)
        await c._disk_look()
        left = [e["title"] for e in c.history.entries()]
        check("the oldest went, the newest five stay",
              left == ["n19", "n18", "n17", "n16", "n15"], left)
        check("the user's file is as it was", os.path.getsize(mine) == size)
        check("nothing new is kept meanwhile", notified(c, 1) == left)
        os.remove(mine)
        dr.forget()
        check("room again: kept as before", len(notified(c, 1)) == 6)


async def test_only_as_much_as_needed():
    """No more of the history goes than makes the room"""
    with disk(DATA, 64):
        tp.reset_world()
        c = component()
        c.history.keep = 100
        pn.histmod.MB = 50
        try:
            notified(c, 40, 500000)
            fill(DATA, 15 * MB)
            await c._disk_look()
            n = len(c.history.entries())
            sp = dr.read(DATA)
            check("some went, most stay, and there is room",
                  20 < n < 36 and not dr.is_low(sp, True), (n, sp))
            check("so it isn't told as almost full", c._disk is None)
        finally:
            pn.histmod.MB = pn.histmod.MB_DEFAULT


async def test_own_limit():
    """Disk almost full: a higher limit of the user's own"""
    with disk(DATA, 64):
        tp.reset_world()
        log = []
        c = component({"disk_full": [("ntfy", tp.FakeService(log, "ntfy"),
                                      False)]})
        fill(DATA, 30 * MB)
        await c._disk_look()
        check("30 of 64 MB free, automatic: nothing", not log, log)
        c.disk_limit = "40%"
        await c._disk_look()
        check("30 of 64 MB free, 40 % chosen: nothing", not log, log)
        c.disk_limit = "50"
        await c._disk_look()
        await c._disk_look()
        check("told under 50 MB: once", len(log) == 1, log)
        check("...and nothing of Pushraker's stops: the history goes on",
              log and "notification history" not in log[0]["body"]
              and not c.disk_low() and not c._disk_view(), log)


def test_room_again():
    """A limit so high that a quarter more is never there"""
    check("90 % chosen: an empty disk is room again",
          dr.under(dr.Space(80, 100), "90%", True)
          and not dr.under(dr.Space(99, 100), "90%", True))
    check("5 %: room again at 6.25 %",
          dr.under(dr.Space(62, 1000), "5%", True)
          and not dr.under(dr.Space(63, 1000), "5%", True))
    check("a disk that says nothing of its size isn't full",
          not dr.under(dr.Space(0, 0), "800"))


async def test_told_once():
    """Disk almost full: once, until there is room again"""
    with disk(DATA, 64):
        tp.reset_world()
        log = []
        rows = {"disk_full": [("ntfy", tp.FakeService(log, "ntfy"), False)]}
        c = component(rows)
        folders = {}
        for name, mb in (("gcodes", 6), ("logs", 11), ("config", 1)):
            folders[name] = os.path.join(DATA, name)
            os.makedirs(folders[name], exist_ok=True)
            with open(os.path.join(folders[name], "f"), "wb") as f:
                f.write(b"x" * (mb * MB))
        os.makedirs(os.path.join(DATA, "gcodes", "timelapse"))
        with open(os.path.join(DATA, "gcodes", "timelapse", "v.mp4"),
                  "wb") as f:
            f.write(b"x" * (14 * MB))
        c.server.client = Client({("server.files.roots", ""): [
            {"name": k, "path": v} for k, v in folders.items()]})
        await c._disk_look()
        check("with room: nothing", not log, log)
        mine = fill(DATA, 4 * MB + 4096)
        await c._disk_look()
        await c._disk_look()
        check("told once", len(log) == 1, log)
        body = log[0]["body"] if log else ""
        check("how much is left, and of how much", log and
              log[0]["title"] == "💾 U1 disk almost full"
              and "4 MB of 64 MB left." in body, log)
        check("what fills it, the largest first; a little one left out",
              "Timelapses: 14 MB\nLogs: 11 MB\nDelete" in body, body)
        check("that no history is kept", "no notification history" in body)
        c2 = component(rows)
        await c2._disk_look()
        check("not again after a restart", len(log) == 1, log)
        os.remove(mine)
        dr.forget()
        await c2._disk_look()
        fill(DATA, 4 * MB)
        await c2._disk_look()
        check("room, then full again: told again", len(log) == 2, log)
        page = c2._disk_view()
        check("the page says it", len(page) == 1 and "4 MB left" in page[0]
              or "3 MB left" in page[0], page)


async def test_nobody_reached():
    """One that reached nobody isn't counted as told"""
    with disk(DATA, 64):
        tp.reset_world()
        c = component({"disk_full": []})
        sent = []

        async def send(rid, *_a, **_k):
            sent.append(rid)
            return len(sent) > 1
        c._send = send
        fill(DATA, 4 * MB)
        await c._disk_look()
        await c._disk_look()
        check("not tried again at once", len(sent) == 1, sent)
        c._disk_next = 0.
        await c._disk_look()
        await c._disk_look()
        check("tried again later, then done", len(sent) == 2, sent)


async def test_sends_from_memory():
    """With no byte left, notifications go out, with their picture"""
    tmp = os.path.join(DATA, "tmp")
    with disk(DATA, 64):
        os.makedirs(tmp)
        was, tempfile.tempdir = tempfile.tempdir, tmp
        try:
            tp.reset_world()
            log = []
            c = component({"paused": [("ntfy", tp.FakeService(log, "ntfy"),
                                       False)]})
            fill(DATA, 0)
            c._picture = lambda *_a, **_k: (b"\xff\xd8jpeg", "")
            path = c._snapshot_why("http://cam/")[0]
            check("a camera's picture is put in memory",
                  path and path.startswith(dr.MEMORY), path)
            if path:
                shutil.rmtree(os.path.dirname(path))
            ok = await c._send("paused", "Paused", "x")
            check("the notification went out", ok and len(log) == 1, log)
            check("with its picture, by way of memory",
                  log and str(log[0]["attach"]).startswith(dr.MEMORY), log)
            left = [n for n in os.listdir(dr.MEMORY)
                    if n.startswith("pushraker")]
            await tp.came(lambda: not [n for n in os.listdir(dr.MEMORY)
                                       if n.startswith("pushraker_")], 5)
            check("which is empty again", not [
                n for n in os.listdir(dr.MEMORY)
                if n.startswith("pushraker_")], left)
            check("no history of it", not c.history.entries())
            was_memory, dr.MEMORY = dr.MEMORY, "/nowhere"
            try:
                ok = await c._send("paused", "Paused", "y")
                check("no memory to put it in: the text still goes out",
                      ok and len(log) == 2, log)
            finally:
                dr.MEMORY = was_memory
        finally:
            tempfile.tempdir = was


async def test_settings():
    """Settings on a full disk: nothing saved, nothing lost, said plainly"""
    with disk(DATA, 64):
        tp.reset_world()
        tp.printer_chosen()
        os.makedirs(os.path.join(DATA, "config"), exist_ok=True)
        server = tp.Server()
        c = pn.PushNotifications(tp.Config(server, dict(name="U1")))
        c.settings = c.store.load()
        save = server.endpoints["/server/pushraker/config"]
        await save(Request("POST", {"name": "Before"}))

        def files():
            return {n: open(os.path.join(d, n), "rb").read()
                    for d, _x, names in os.walk(os.path.join(DATA, "config"))
                    for n in names}
        was = files()
        check("(saved with room)", any(b"Before" in x for x in
                                       was.values()), was)
        fill(DATA, 5 * MB)
        await save(Request("POST", {"name": "Little left"}))
        check("almost full: settings can still be saved", any(
            b"Little left" in x for x in files().values()))
        was = files()
        fill(DATA, 100000)
        try:
            await save(Request("POST", {"name": "After"}))
            said, code = "", 0
        except Exception as e:
            said, code = str(e), getattr(e, "status_code", 0)
        check("full: refused, saying that nothing was saved",
              code == 507 and "nothing was saved" in said, (code, said))
        check("the files are as they were", files() == was)
        check("and so are the settings in use",
              c.settings["name"] == "Little left", c.settings["name"])
        got = await save(Request("GET"))
        check("the page opens, and says so", any(
            "can't be saved" in x for x in got["meta"]["disk"]),
            got["meta"]["disk"])
        # The disk filling up in the middle of a save
        real = dr.need_save
        dr.need_save = lambda *_a: None
        try:
            fill(DATA, 0)
            await save(Request("POST", {"name": "Middle" * 3000}))
            said = ""
        except Exception as e:
            said = str(e)
        finally:
            dr.need_save = real
        check("full in the middle of it: in the same plain words",
              ("Nothing was saved" in said or "characters" in said)
              and "Errno" not in said, said)
        check("...and the files are as they were", {
            k: v for k, v in files().items() if not k.endswith(".tmp")}
            == was)


async def test_read_only():
    """A disk that has become read-only: said plainly, no number, no path"""
    with disk(DATA, 64):
        tp.reset_world()
        tp.printer_chosen()
        os.makedirs(os.path.join(DATA, "config"), exist_ok=True)
        server = tp.Server()
        c = pn.PushNotifications(tp.Config(server, dict(name="U1")))
        c.settings = c.store.load()
        save = server.endpoints["/server/pushraker/config"]
        await save(Request("POST", {"name": "Before"}))
        subprocess.run(["mount", "-o", "remount,ro", DATA], check=True)
        dr.forget()

        async def tried():
            try:
                await save(Request("POST", {"name": "After"}))
                return ""
            except Exception as e:
                return str(e)
        said = await tried()
        check("settings: read-only, and nothing was saved",
              "is read-only: nothing was saved" in said
              and "Errno" not in said and DATA not in said, said)
        # (it can become so in the middle of a save)
        real = dr.need_save
        dr.need_save = lambda *_a: None
        try:
            said = await tried()
        finally:
            dr.need_save = real
        check("...in the middle of one too", "the disk is read-only" in said
              and "Nothing was saved" in said and "Errno" not in said
              and DATA not in said, said)
        check("...and the settings in use stay",
              c.settings["name"] == "Before", c.settings["name"])
        check("no permission: without its number and path", str(dr.why(
            PermissionError(13, "Permission denied", "/a/b"))) ==
            "Permission denied")


async def test_what_waits():
    """Downloads, updates, diagnostics and macros wait for room"""
    with disk(DATA, 64):
        tp.reset_world()
        c = component()
        fill(DATA, 5 * MB)
        asked = []

        def opener(*a, **_k):
            asked.append(a)
            raise OSError("asked")

        def why(fn, *a):
            try:
                fn(*a)
                return ""
            except Exception as e:
                return str(e)
        reg = ex.Registry(os.path.join(DATA, "pushraker", "extensions"))
        reg.opener = opener
        some = next(i for i, e in reg.catalog.items()
                    if e["kind"] == "plugin")
        for name, said in (
                ("a plugin", why(reg.install, some)),
                ("one from GitHub", why(reg.install_repo,
                                        "https://github.com/a/b", opener)),
                ("an update", why(pn.selfupdate._pip, "9.9.9")),
                ("diagnostics", why(c._diag_ready_check)),
                ("the macros", why(c.disk_need))):
            check(f"{name}: not now, and why",
                  said.startswith("Disk almost full: only 5 MB left")
                  or said.startswith("Disk almost full: only 4 MB left"),
                  said)
        check("nothing was asked of the internet", not asked, asked)
        log = pn.debuglog
        h = logging.handlers.RotatingFileHandler(
            os.path.join(DATA, "pushraker.log"), maxBytes=MB, backupCount=1,
            encoding="utf-8")
        old, on = log.handler, log.debug
        try:
            with open(h.baseFilename + ".1", "wb") as f:
                f.write(b"x" * MB)
            log.use_handler(h)
            h.setLevel(logging.DEBUG)
            h.handle(logging.LogRecord("x", 50, "", 1, "a line", None, None))
            check("the log isn't written to",
                  os.path.getsize(h.baseFilename) == 0)
            await c._disk_look()
            check("its older file made room",
                  not os.path.exists(h.baseFilename + ".1"))
        finally:
            log.recording_log.removeHandler(h)
            h.close()
            log.handler, log.debug = old, on


async def test_from_standalone():
    """A printer's disk seen from standalone, through its Moonraker"""
    tp.reset_world()
    log = []
    c = component({"disk_full": [("ntfy", tp.FakeService(log, "ntfy"),
                                  False)]})
    c._on_printer, c._ready_once = False, True
    c._disk_path = os.path.join(tempfile.mkdtemp(dir=tp.WORK), "told")

    def usage(free, total=7 << 30):
        return {"disk_usage": {"free": free, "used": total - free,
                               "total": total}, "files": [], "dirs": []}
    get, ls = "server.files.get_directory", "server.files.list"
    answers = {(get, "config"): usage(2 << 30), (get, "gcodes"): usage(
        2 << 30), ("server.files.roots", ""): [
            {"name": "gcodes"}, {"name": "config"}, {"name": "timelapse"},
            {"name": "logs"}],
        (ls, "gcodes"): [{"path": "a.gcode", "size": 1900 * MB},
                         {"path": "x/b.gcode", "size": 100 * MB}],
        (ls, "timelapse"): [{"path": "a.mp4", "size": 3000 * MB}],
        (ls, "logs"): [{"path": "klippy.log", "size": 2 * MB}]}
    c.server.client = Client(answers)

    async def look():
        c._disk_far_last = -1e9
        await c._disk_look()
    await look()
    check("with room: nothing", not log and c._disk is None)
    answers[(get, "config")] = answers[(get, "gcodes")] = usage(90 * MB)
    await c._disk_look()
    check("asked only every ten minutes", c._disk is None)
    await look()
    body = log[0]["body"] if log else ""
    check("almost full: told, with what fills it", len(log) == 1
          and "90 MB of 7.0 GB left." in body
          and "Timelapses: 2.9 GB\nG-code files: 2.0 GB\nDelete" in body
          and "history" not in body, log)
    n = len([a for a in c.server.client.asked
             if a[1].get("path") == "gcodes"])
    check("the long list of G-code files asked for once", n == 1, n)
    said = ""
    try:
        c.disk_need()
    except dr.Full as e:
        said = str(e)
    check("no macros are put on it meanwhile, and why", "U1" in said
          and "90 MB" in said, said)
    check("the page says it", c._disk_view() == [
        "U1: disk almost full, 90 MB left."], c._disk_view())
    answers[(get, "config")] = usage(2 << 30)
    await look()
    check("room again: gone from the page", not c._disk_view())
    c2 = component({"disk_full": []})
    c2._on_printer, c2._ready_once = False, True
    answers[(get, "gcodes")] = usage(40 * MB, 3 << 30)
    c2.server.client = Client(answers)
    await c2._disk_look()
    check("G-code files on a disk of their own: that one too",
          c2._disk is not None and c2._disk.free == 40 * MB, c2._disk)
    log3 = []
    c3 = component({"disk_full": [("ntfy", tp.FakeService(log3, "ntfy"),
                                   False)]})
    c3._on_printer, c3._ready_once = False, True
    c3._disk_path = os.path.join(tempfile.mkdtemp(dir=tp.WORK), "told")
    c3.server.client = Client(answers)

    async def look3(state="standby"):
        c3._status["print_stats"]["state"] = state
        c3._disk_far_last = -1e9
        await c3._disk_look()
    await look3()
    await look3("printing")
    check("their own disk, during a print (not asked then): still almost "
          "full", c3._disk is not None and len(log3) == 1, log3)
    await look3("complete")
    check("and not told again after each print", len(log3) == 1, log3)
    answers[(get, "gcodes")] = usage(65 * MB, 3 << 30)
    await look3()
    answers[(get, "gcodes")] = usage(60 * MB, 3 << 30)
    await look3()
    check("a little room on it (under a quarter above the limit): it "
          "doesn't flip", len(log3) == 1, log3)
    answers[(get, "gcodes")] = usage(1 << 30, 3 << 30)
    await look3()
    check("room on it again: over", c3._disk is None)
    log3.clear()
    c3.disk_limit = "2000"
    answers[(get, "config")] = usage(5 << 30)
    await look3()
    check("the user's own limit goes for their disk too",
          len(log3) == 1 and "1.0 GB of 3.0 GB" in log3[0]["body"]
          and c3._disk is None and not c3.disk_low(), log3)
    await look3("printing")
    await look3("complete")
    answers[(get, "gcodes")] = usage(2200 * MB, 3 << 30)
    await look3()
    answers[(get, "gcodes")] = usage(1900 * MB, 3 << 30)
    await look3()
    check("...not again after a print, nor for a little room",
          len(log3) == 1, log3)
    answers[(get, "gcodes")] = usage(2900 * MB, 3 << 30)
    await look3()
    answers[(get, "gcodes")] = usage(1900 * MB, 3 << 30)
    await look3()
    check("...but once there has been room", len(log3) == 2, log3)
    c.printer.klipper = False
    c.server.client.asked.clear()
    await look()
    check("a printer without Moonraker isn't asked",
          not c.server.client.asked)


async def test_the_computer():
    """Standalone's own disk: the copies go, the history stays, told once"""
    import test_gaps_standalone as gs
    import test_standalone as ts
    if ts.web is None:
        raise Skip("tornado isn't installed")
    work = tempfile.mkdtemp(dir=tp.WORK)
    was, tempfile.tempdir = tempfile.tempdir, os.path.join(work, "d")
    try:
        with disk(os.path.join(work, "d"), 64):
            async with gs.standalone() as (host, client, p):
                c, log = p.component, []
                # (its first look at the printer sets both itself)
                await tp.came(lambda: c._ready_once)
                await parts.pause(0.5)
                c.rows = {"disk_full": ("none", [pn.Destination(
                    "ntfy", tp.FakeService(log, "ntfy"), False)])}
                e = c.history.start("paused", "paused", "", "t", "", [])
                c.history.finish(e)
                files = p.shim.files
                for n in ("old.gcode", "now.gcode"):
                    with open(os.path.join(files.gcodes, n), "wb") as f:
                        f.write(b"x" * MB)
                thumbs = os.path.join(files.gcodes, ".thumbs")
                os.makedirs(thumbs, exist_ok=True)
                open(os.path.join(thumbs, "now.png"), "w").close()
                c._job_active, c._job_filename = True, "now.gcode"
                fill(host.data_dir, 9 * MB)
                again = await host._disk_look(0., 3600.)
                await host._disk_look(again, 3600.)
                check("the copy of an earlier print went, this one's stays",
                      "old.gcode" not in os.listdir(files.gcodes)
                      and "now.gcode" in os.listdir(files.gcodes)
                      and "now.png" in os.listdir(thumbs),
                      os.listdir(files.gcodes))
                check("the history stays", len(c.history.entries()) == 1)
                check("told once, as the computer's", len(log) == 1
                      and log[0]["title"] ==
                      "💾 Pushraker's computer: disk almost full", log)
                asked = []

                async def download(*a, **_k):
                    asked.append(a)
                    return True
                p._download = download
                got = await p.client.download(
                    "/server/files/gcodes/big.gcode",
                    os.path.join(files.gcodes, "big.gcode"), 10)
                check("no copy of a printed file is fetched",
                      got is False and not asked)
                j = await (await client.get("/api/printers")).json()
                check("the page says it", "10 MB left" in j["disk"]
                      or "9 MB left" in j["disk"], j["disk"])
                conf = open(host.path, "rb").read()
                fill(host.data_dir, 50000)
                r = await client.post("/api/address",
                                      json={"address": "pushraker.lan"})
                said = await r.text()
                check("full: an address isn't saved, and says so",
                      r.status == 507 and "nothing was saved" in said,
                      (r.status, said))
                r = await client.post(
                    f"/p/{p.id}/server/pushraker/config",
                    json={"name": "New"})
                said = await r.text()
                check("nor a printer's settings", r.status == 507
                      and "nothing was saved" in said, (r.status, said))
                check("the file is as it was",
                      open(host.path, "rb").read() == conf)
                r = await client.get("/api/printers")
                check("the page still opens", r.status == 200)
                r = await client.post("/api/history",
                                      json={"action": "clear"})
                check("clearing the history isn't refused",
                      r.status != 507, r.status)
    finally:
        tempfile.tempdir = was


async def test_a_big_file():
    """A printed file that would fill the computer's disk isn't fetched"""
    import test_standalone as ts
    if ts.web is None:
        raise Skip("tornado isn't installed")
    from pushraker.standalone import host as hostmod
    import types
    with disk(os.path.join(tp.WORK, "small"), 100) as d:
        p = hostmod.Printer.__new__(hostmod.Printer)
        got = []

        async def download(path, *_a, **_k):
            got.append(path)
            return True
        p._download = download
        p.shim = types.SimpleNamespace(files=types.SimpleNamespace(
            meta={"big one.gcode": {"size": 80 * MB},
                  "small.gcode": {"size": MB}}))
        base = "/server/files/gcodes/"
        big = await p._roomy_download(base + "big%20one.gcode",
                                      os.path.join(d, "x"), 1)
        small = await p._roomy_download(base + "small.gcode",
                                        os.path.join(d, "y"), 1)
        check("the big one isn't, a small one is",
              big is False and small is True and len(got) == 1, got)


def test_row():
    """The notification: on by default, max, a fault, for old settings too"""
    row = st.ROW["disk_full"]
    check("a fault, on, at max priority, everywhere",
          row[3:5] == (True, "max") and row[6] == "fault"
          and "disk_full" in st.DND_FAULT_ROWS, row)
    v = os.path.join(HERE, "fixtures", "upgrade", "v0.5.0b2")
    d = tempfile.mkdtemp(dir=tp.WORK)
    for n in ("pushraker.conf", "pushraker.secrets"):
        shutil.copy(os.path.join(v, n), d)
    r = st.Store(d, d).load()["rows"]["disk_full"]
    check("settings from before it: on", r["enabled"] and
          r["priority"] == "max", r)
    json.dumps(r)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and callable(t) and \
                (not only or name in only):
            print(t.__doc__)
            try:
                r = t()
                if asyncio.iscoroutine(r):
                    await asyncio.wait_for(r, 120)
            except Skip as e:
                print(f"  skipped: {e}")
            except BaseException as e:
                if os.environ.get("TRACE"):
                    import traceback
                    traceback.print_exc()
                check(name, False, repr(e))


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    shutil.rmtree(tp.WORK, ignore_errors=True)
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
