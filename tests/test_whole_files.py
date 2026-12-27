#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The files Pushraker writes on a printer are whole, or as they were
(wholefile.py): a full disk, a power cut after every single step, a
Moonraker that writes only part of a file. printer.cfg ends with Klipper's
saved calibration, so a part of it is worse than none.

A small disk of its own (a tmpfs, in a mount namespace) where that is
allowed; without it, those cases are left out, and said. No printer.

  python3 tests/test_whole_files.py
"""

import asyncio
import errno
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import test_wrappers as tw  # noqa: E402
from test_macros import check  # noqa: E402
from pushraker import __main__ as cli, macros, wholefile  # noqa: E402
from pushraker import settings as st  # noqa: E402

wholefile.LOOK_EVERY = .01
CFG = tw.PRINTER_CFG
TAIL = CFG[CFG.index("#*#"):]


def printer(cls=tw.Printer, **files):
    wholefile._wrote.clear()
    return cls(**{"printer.cfg": CFG, "macros.cfg": tw.OWN, **files})


def copies(names):
    return sorted(n for n in names if wholefile.RX_COPY.search(n))


async def said(coro):
    try:
        await coro
    except wholefile.NotWritten as e:
        return e.kind, str(e)
    return "", ""


class PowerCut(Exception):
    pass


class Cut(tw.Printer):
    """The power goes at step `at` of what is written: an upload to a file
    leaves half of it, a rename did or didn't happen."""
    at, steps, down, renames = 0, 0, False, True

    def step(self):
        if self.down:
            raise PowerCut()
        self.steps += 1
        self.down = self.steps == self.at
        return self.down

    def up(self):
        if self.down:
            raise ConnectionError("no answer")

    async def fetch(self, path):
        self.up()
        return (200, "") if path.rsplit("/", 1)[1] in self.files else (404,
                                                                       "")

    async def fetch_bytes(self, path):
        return None if self.down else await super().fetch_bytes(path)

    async def fetch_text(self, path):
        return None if self.down else await super().fetch_text(path)

    async def upload(self, root, name, data, path=""):
        if self.step():
            self.files[name] = data[:len(data) // 2]
            raise PowerCut()
        await super().upload(root, name, data, path)

    async def delete_file(self, path):
        if self.step():
            raise PowerCut()
        await super().delete_file(path)

    async def call(self, method, params=None):
        if method == "server.files.move":
            if not self.renames:
                raise RuntimeError("Method not found")
            if self.step():
                if self.at % 2:
                    await super().call(method, params)
                raise PowerCut()
        self.up()
        return await super().call(method, params)


async def run_power():
    print("The power goes after each step")
    for what, prepare, change in (
            ("Add macros", None, macros.install),
            ("the wrappers' line moved to the end", "moved",
             lambda p: macros.wrap_sync(p, p.klipper.config)),
            ("Remove macros", "installed", macros.remove)):
        bad, n, over = [], 0, False
        while not over:
            n += 1
            p = printer(Cut)
            if prepare:
                await macros.install(p)
                p.start()
            if prepare == "moved":
                p.files["printer.cfg"] = p.files["printer.cfg"].replace(
                    b"#*# <---", b"[gcode_macro MINE]\ngcode:\n    M117 x\n"
                    b"\n#*# <---", 1)
                p.start()
            was = dict(p.files)
            p.at, p.steps = n, 0
            wholefile._wrote.clear()
            try:
                await change(p)
                over = not p.down
            except Exception:
                pass
            # Klipper starts with what is there, calibration and all
            now = p.files["printer.cfg"].decode()
            p.down, p.at = False, 0
            p.start()
            if p.error or not now.endswith(TAIL) or \
                    b"gcode_macro PRINT_END" not in was["macros.cfg"]:
                bad.append((n, p.error, now[-80:]))
            # ...and once more, the power staying on
            await change(p)
            p.start()
            left = [f for f in p.files if f.endswith(".part")]
            if p.error or left or not p.files["printer.cfg"].decode(
                    ).endswith(TAIL):
                bad.append((n, "again", p.error, left))
        check(f"{what}: {n - 1} cuts, printer.cfg whole after each, Klipper "
              "starts, and it can be done again with nothing left over",
              n > 3 and not bad, bad[:3])


class Part(tw.Printer):
    """A Moonraker that can't rename, and writes only part of printer.cfg
    `times` times."""
    times, link = 1, False

    async def upload(self, root, name, data, path=""):
        if name == "printer.cfg" and self.times:
            self.times -= 1
            self.files[name] = data[:40]
            raise RuntimeError("Unable to save file")
        await super().upload(root, name, data, path)

    async def call(self, method, params=None):
        if method == "server.files.move" and not self.link:
            raise RuntimeError("Method not found")
        got = await super().call(method, params)
        if self.link and method == "server.files.get_directory":
            for f in got["files"]:
                f["permissions"] = "r"
        return got


async def run_part():
    print("Written over in place, and only partly")
    for link in (False, True):
        p = printer(Part)
        p.link = link
        kind, text = await said(macros.install(p))
        check(("a link: " if link else "") + "the text from before is back, "
              "and that is said", kind == "back"
              and p.files["printer.cfg"] == CFG.encode()
              and "put back" in text, (kind, text))
        await macros.install(p)
        check("...the next time it works",
              macros.INCLUDE.encode() in p.files["printer.cfg"]
              and p.files["printer.cfg"].decode().endswith(TAIL))
    p = printer(Part)
    p.times = 99
    kind, text = await said(macros.install(p))
    copy = copies(p.files)
    check("it can't be put back either: said, with the copy's name, and the "
          "copy is the text from before", kind == "damaged_copy" and
          len(copy) == 1 and copy[0] in text
          and p.files[copy[0]] == CFG.encode(), (kind, text, copy))


class Full(tw.Printer):
    free = 1000

    async def call(self, method, params=None):
        got = await super().call(method, params)
        if method == "server.files.get_directory":
            got["disk_usage"]["free"] = self.free
        return got


async def run_room():
    print("Room first")
    p = printer(Full)
    was = dict(p.files)
    kind, text = await said(macros.install(p))
    check("a full disk: nothing is written, and what to do is said",
          kind == "room" and p.files == was and "Delete old" in text, text)
    p.free = wholefile.ROOM + len(CFG) + 50
    await macros._write_cfg(p, CFG + "# x\n", CFG)
    check("room for the change but not for a copy: changed, no copy",
          p.files["printer.cfg"].endswith(b"# x\n")
          and not copies(p.files), list(p.files))
    # A wrapper that keeps Klipper from starting is taken out all the same
    p = printer(Full, **{
        "printer.cfg": f"{macros.INCLUDE}\n{macros.WRAP_INCLUDE}\n",
        "pushraker.cfg": tw.NEW, "pushraker_wrap.conf": tw.BOTH})
    check("(Klipper doesn't start)", "PRINT_END" in p.error, p.error)
    gone = await macros.heal(p, await p.call("printer.info"))
    p.start()
    check("...unless Klipper can't start without the change",
          gone == "PRINT_END" and not p.error, (gone, p.error))


async def run_unasked():
    print("What Pushraker does by itself, on a full disk")
    import test_review_core as rc
    p = printer(Full)
    p.free = 4 << 30
    await macros.install(p)
    p.files["printer.cfg"] = p.files["printer.cfg"].replace(
        macros.WRAP_INCLUDE.encode(), b"")
    p.start()
    p.free = 1000
    was = dict(p.files)
    _server, c, _log = rc.mk(["pushraker_error"])
    c.server.client, c._on_printer = p, False
    sent = []
    c._pushraker_error = lambda what, cause, **k: sent.append((what, cause))
    await c._wraps_follow()
    check("the wrappers' line isn't put back, and a notification says why",
          p.files == was and len(sent) == 1
          and "macros" in sent[0][0] and "printer.cfg" in sent[0][1]
          and "almost full" in sent[0][1], sent)
    p.free = 4 << 30
    await c._wraps_follow()
    check("...with room again: it is, and nothing more is said",
          macros.WRAP_INCLUDE.encode() in p.files["printer.cfg"]
          and len(sent) == 1, sent)


async def run_others():
    print("Somebody else changes printer.cfg at the same moment")

    class Other(tw.Printer):
        async def upload(self, root, name, data, path=""):
            await super().upload(root, name, data, path)
            if name.startswith("printer.cfg") and name.endswith(".part"):
                self.files["printer.cfg"] = b"# saved in Mainsail\n"
    p = printer(Other)
    kind, text = await said(macros.install(p))
    check("their text stays", kind == "changed" and p.files["printer.cfg"]
          == b"# saved in Mainsail\n"
          and not [n for n in p.files if n.endswith(".part")], (kind, text))


async def run_copies():
    print("The copies of printer.cfg")
    p = printer()
    await macros.install(p)
    names = copies(p.files)
    check("Add macros changes it twice: one copy, from before both",
          len(names) == 1 and p.files[names[0]] == CFG.encode(), names)
    n = [0]

    real = wholefile.time
    wholefile.time = type("T", (), {
        "strftime": staticmethod(lambda _form: f"20270101-0000{n[0]:02}"),
        "monotonic": staticmethod(lambda: 1e9 + n[0] * 1000.)})
    try:
        for i in range(6):
            n[0] = i + 1
            text = p.files["printer.cfg"].decode()
            await macros._write_cfg(p, f"# {i}\n" + text, text)
    finally:
        wholefile.time = real
    names = copies(p.files)
    check("never more than three, the newest ones", names == [
        f"printer.cfg.pushraker-20270101-0000{i:02}" for i in (4, 5, 6)],
        names)
    check("Klipper reads none of them ([include *.cfg])",
          not [x for x in names if x.endswith(".cfg")])


# ---- on a small disk of its own --------------------------------------------

class Moonraker:
    """Moonraker's own steps, on real files: an upload goes to a file in
    /tmp, then over the file (shutil.move to another file system: emptied,
    then copied); files are renamed by server.files.move."""

    def __init__(self, folder, usage=True):
        self.folder, self.usage = folder, usage

    def at(self, path):
        return os.path.join(self.folder, path.split("config/", 1)[1])

    async def fetch_bytes(self, path):
        try:
            with open(self.at(path), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None

    async def fetch(self, path):
        return (200 if os.path.exists(self.at(path)) else 404), ""

    async def fetch_text(self, path):
        raw = await self.fetch_bytes(path)
        return None if raw is None else raw.decode()

    async def upload(self, root, name, data, path=""):
        try:
            with open(os.path.join(self.folder, path, name), "wb") as f:
                for i in range(0, len(data), 4096):
                    f.write(data[i:i + 4096])
                    f.flush()
        except OSError:
            raise RuntimeError("Unable to save file")

    async def delete_file(self, path):
        os.remove(self.at(path))

    async def call(self, method, params=None):
        if method == "server.files.get_directory" and self.usage:
            return {"disk_usage": shutil.disk_usage(self.folder)._asdict(),
                    "files": [{"filename": n, "permissions": "rw"}
                              for n in os.listdir(self.folder)]}
        if method == "server.files.move":
            os.rename(self.at(params["source"]), self.at(params["dest"]))
            return {}
        raise RuntimeError("Method not found")


def fill(folder):
    with open(os.path.join(folder, "timelapse.mp4"), "wb", 0) as f:
        try:
            while True:
                f.write(b"x" * 4096)
                f.flush()
        except OSError as e:
            assert e.errno == errno.ENOSPC


def full_disk(disk):
    """printer.cfg of exactly two pages, and not one page free."""
    for n in os.listdir(disk):
        path = os.path.join(disk, n)
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    pad = 8192 - len(CFG)
    text = CFG.replace("\n\n#*#", "\n#" + "p" * (pad - 2) + "\n\n#*#", 1)
    assert len(text) == 8192 and text.endswith(TAIL)
    with open(os.path.join(disk, "printer.cfg"), "w") as f:
        f.write(text)
    fill(disk)
    return text


async def run_full_disk(disk):
    print("A disk that really is full")

    def now(name="printer.cfg"):
        with open(os.path.join(disk, name)) as f:
            return f.read()
    config = {"gcode_macro PRINT_END": {"gcode": "M104 S0"}}
    text = macros.wrap_text([("print_end", "PRINT_END")])
    for usage in (True, False):
        for rename in (True, False):
            was = full_disk(disk)
            os.remove(os.path.join(disk, "timelapse.mp4"))
            with open(os.path.join(disk, macros.WRAP_FILE), "w") as f:
                f.write(text)
            fill(disk)
            m = Moonraker(disk, usage)
            if not rename:
                async def call(method, params=None, m=m):
                    if method == "server.files.move":
                        raise RuntimeError("Method not found")
                    return await Moonraker.call(m, method, params)
                m.call = call
            kind, why = await said(macros.wrap_sync(m, config))
            check("through Moonraker"
                  + ("" if usage else ", which doesn't say how full it is")
                  + ("" if rename else ", and can't rename")
                  + ": printer.cfg is as it was, nothing left beside it",
                  kind in ("room", "unchanged") and now() == was
                  and sorted(os.listdir(disk)) == sorted((
                      "printer.cfg", macros.WRAP_FILE, "timelapse.mp4")),
                  (kind, why, os.listdir(disk)))
    # The upload over the file itself, as before
    was = full_disk(disk)
    m = Moonraker(disk)
    kind, why = await said(wholefile._upload_over(
        m, "printer.cfg", was.encode(), b"#\n" + was.encode(),
        lambda kind, **v: wholefile.NotWritten(kind, str(v)), ""))
    check("written over in place: cut off, seen, and put back",
          kind == "back" and now() == was, (kind, why))
    print("...by the installer, on the printer")
    was = full_disk(disk)
    path = os.path.join(disk, "printer.cfg")
    try:
        cli.ensure_section(path, "include x.cfg", "[include x.cfg]\n", "")
        why = ""
    except wholefile.NotWritten as e:
        why = str(e)
    check("printer.cfg is as it was, and that is said", now() == was
          and "printer.cfg wasn't saved" in why
          and len(os.listdir(disk)) == 2, (why, os.listdir(disk)))
    r = subprocess.run([sys.executable, "-c", (
        "import os, sys\nsys.path[:0] = [%r, %r]\nimport install as i\n"
        "p = %r\ntry:\n    i.put_whole(p, 'x' * 9000, os.stat(p))\n"
        "except i.Stop as e:\n    print(e)") % (
            os.path.join(HERE, "..", "install"), "", path)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True)
    check("install.py's own way: the same", now() == was
          and "left as it was" in r.stdout and len(os.listdir(disk)) == 2,
          r.stdout)
    try:
        st.Store._write(path, "y" * 9000, 0o644)
        why = ""
    except OSError as e:
        why = str(e)
    check("a settings file: the same, in words", now() == was
          and "disk is full" in why and len(os.listdir(disk)) == 2, why)


def run_shell(disk):
    print("The plugins' install scripts, which add a line of their own")
    for name, begin, end in (
            ("flsun", "    # Beside it", "\n    fi\n"),
            ("zmod", "if ! grep -qF \"$INC\"", "\nfi\n")):
        with open(os.path.join(HERE, "..", "install", "plugin", name,
                               "install.sh")) as f:
            part = f.read()
        part = part[part.index(begin):]
        part = part[:part.index(end) + len(end)]
        for full in (True, False):
            was = full_disk(disk)
            path = os.path.join(disk, "printer.cfg")
            if not full:
                os.remove(os.path.join(disk, "timelapse.mp4"))
            r = subprocess.run(["bash", "-euc", (
                'die() { echo "$*"; exit 1; }\nNAME=p CONF=c.conf\n'
                'INC="[include c.conf]"\nMOONRAKER_CONF=%s\nFILE=%s\n'
                % (path, path)) + part], stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, universal_newlines=True)
            with open(path) as f:
                now = f.read()
            left = [n for n in os.listdir(disk) if "new" in n]
            check(f"{name}, " + ("a full disk: the file is as it was"
                                 if full else "room: the line is added"),
                  (r.returncode == 1 and now == was
                   and "left as it was" in r.stdout) if full else
                  (r.returncode == 0 and now.startswith(was)
                   and now.endswith("\n[include c.conf]\n")) and not left,
                  (r.returncode, r.stdout[-200:], now[-60:], left))


def run_here():
    print("The installer's changes of printer.cfg")
    d = tempfile.mkdtemp(prefix="whole_")
    try:
        wholefile._wrote.clear()
        path, link = (os.path.join(d, n) for n in ("real", "printer.cfg"))
        with open(path, "w") as f:
            f.write(CFG)
        os.symlink(path, link)
        cli.ensure_section(link, "include a.cfg", "[include a.cfg]\n", "",
                           copy=True)
        cli.ensure_section(link, "include b.cfg", "[include b.cfg]\n", "",
                           copy=True)
        names = copies(os.listdir(d))
        with open(path) as f:
            now = f.read()
        kept = open(os.path.join(d, names[0])).read() if names else ""
        check("a copy from before both, a link stays a link, SAVE_CONFIG's "
              "block last", len(names) == 1 and kept == CFG
              and os.path.islink(link) and "[include b.cfg]" in now
              and now.endswith(TAIL), (names, now))
        real = os.fsync

        def fsync(fd):
            raise OSError(errno.ENOSPC, "No space left on device")
        os.fsync = fsync
        try:
            cli.write(path, "short")
            why = ""
        except wholefile.NotWritten as e:
            why = str(e)
        finally:
            os.fsync = real
        check("a disk that turns out full only when the text goes onto it: "
              "the file from before stays", open(path).read() == now
              and "No space left" in why, why)
    finally:
        shutil.rmtree(d)


def main():
    if "--disk" in sys.argv:
        disk = sys.argv[-1]
        subprocess.run(["mount", "-t", "tmpfs", "-o", "size=64k", "tmpfs",
                        disk], check=True)
        asyncio.run(run_full_disk(disk))
        run_shell(disk)
    else:
        for run in (run_power, run_part, run_room, run_unasked, run_others,
                    run_copies):
            asyncio.run(run())
        run_here()
        disk = tempfile.mkdtemp(prefix="disk_")
        try:
            can = subprocess.run(
                ["unshare", "-m", "mount", "-t", "tmpfs", "tmpfs", disk],
                stderr=subprocess.DEVNULL).returncode == 0
        except OSError:
            can = False
        if can:
            code = subprocess.run(["unshare", "-m", sys.executable,
                                   os.path.abspath(__file__), "--disk",
                                   disk]).returncode
            check("(the small disk's cases, above)", code == 0)
        else:
            print("  not run: a small disk of its own isn't allowed here")
        os.rmdir(disk)
    import test_macros as tm
    print(f"\n{tm._passes} passed, {tm._failures} failed")
    sys.exit(1 if tm._failures else 0)


if __name__ == "__main__":
    main()
