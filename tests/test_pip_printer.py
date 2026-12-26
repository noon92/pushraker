#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An update by pip on a printer works, or leaves the version that worked
(selfupdate.py, putback.py, start.py and Moonraker's file for Pushraker,
__main__.SHIM): with versions that can't be installed, loaded or run, the
power gone at every step, and a full disk. A stand-in for Moonraker in a
virtual environment of its own, stand-ins for Pushraker's wheels that hold
the real files named above, real pip where it matters. No network.

  python3 tests/test_pip_printer.py

TEST_PYTHON=<path>: another Python to test with.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src", "pushraker")

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}", flush=True)
    else:
        _failures += 1
        print(f"  FAIL  {name}: {str(detail)[-2500:]}", flush=True)


# ---- Moonraker's stand-in: run by the printer's own Python ------------------

def cut_at(n):
    """The power goes at the n-th change to the disk from here on."""
    left = [n]

    def cuts(real):
        def f(*a, **k):
            left[0] -= 1
            if left[0] <= 0:
                os.killpg(0, signal.SIGKILL)
            return real(*a, **k)
        return f
    for mod, name in ((os, "rename"), (os, "replace"), (os, "remove"),
                      (os, "makedirs"), (os, "link"), (shutil, "rmtree"),
                      (shutil, "copy2")):
        setattr(mod, name, cuts(getattr(mod, name)))


def note_synced(root):
    """What is on the disk for sure (os.fsync): Printer.lose()."""
    real = os.fsync

    def fsync(fd):
        real(fd)
        with open(os.path.join(root, "synced"), "a") as f:
            f.write("%d\n" % os.fstat(fd).st_ino)
    os.fsync = fsync


def disk_full(*why):
    why = why or (28, "No space left on device")
    import builtins
    real = builtins.open

    def full(path, mode="r", *a, **k):
        if ("w" in mode or "+" in mode and why[0] == 30) and \
                not isinstance(path, int):
            raise OSError(*why)
        return real(path, mode, *a, **k)
    builtins.open = full

    def none(*a, **k):
        raise OSError(*why)
    os.makedirs = os.mkdir = none


def moonraker(root, data):
    """Loads its component as Moonraker does; a line on its input says what
    to do next: restart (in the same process), stop, update <version>."""
    import asyncio
    import importlib
    sys.path.insert(0, root)
    note_synced(root)
    if os.environ.get("CUT"):
        cut_at(int(os.environ["CUT"]))
    if os.environ.get("FULL"):
        disk_full()
    if os.environ.get("READ_ONLY"):
        disk_full(30, "Read-only file system")
        for name in ("rename", "replace", "remove", "link"):
            setattr(os, name, os.mkdir)
    if os.environ.get("NO_LINKS"):
        def no_link(*a, **k):
            raise PermissionError(1, "Operation not permitted")
        os.link = no_link

    def say(**kw):
        print("@" + json.dumps(kw), flush=True)
    again = asyncio.Event() if sys.version_info >= (3, 10) else None

    class Server:
        def get_app_args(self):
            return {"data_path": data}

        def lookup_component(self, name):
            return self

        async def query_objects(self, _q):
            busy = os.path.exists(os.path.join(root, "printing"))
            return {"print_stats": {"state":
                                    "printing" if busy else "standby"}}

        def restart(self):
            say(asked="restart")
            again.set()

    class Config:
        def get_server(self):
            return Server()

    async def run():
        nonlocal again
        again = asyncio.Event()
        loop = asyncio.get_event_loop()
        while True:
            part = None
            try:
                mod = importlib.import_module(
                    "moonraker.components.pushraker")
                part = mod.load_component(Config())
                try:
                    if hasattr(part, "component_init"):
                        await part.component_init()
                except Exception as e:
                    say(runs="", error=f"{type(e).__name__}: {e}")
                    raise asyncio.TimeoutError()
                su = sys.modules["pushraker.selfupdate"]
                say(runs=part.version, failed=su.status()["failed"],
                    says=" | ".join(su.taken_back()))
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                say(runs="", error=f"{type(e).__name__}: {e}")
            while True:
                line = loop.run_in_executor(None, sys.stdin.readline)
                asked = asyncio.ensure_future(again.wait())
                await asyncio.wait([line, asked],
                                   return_when=asyncio.FIRST_COMPLETED)
                if again.is_set():
                    again.clear()
                    print("@" + json.dumps({"ready": 1}), flush=True)
                asked.cancel()
                what = (await line).split()
                if what[:1] != ["update"]:
                    break
                if os.environ.get("CUT_UPDATE"):
                    cut_at(int(os.environ["CUT_UPDATE"]))
                su = sys.modules["pushraker.selfupdate"]
                doing = loop.run_in_executor(None, su._pip, what[1])
                if what[2:] == ["beside"]:
                    await asyncio.sleep(1.)
                    say(updated="at work")
                    continue
                try:
                    await doing
                    say(updated=what[1])
                except Exception as e:
                    say(updated="", error=str(e))
            if part is not None:
                await part.close()
            if what != ["restart"]:
                break
        say(stopped=True)
        os._exit(0)
    asyncio.run(run())


# ---- Pushraker's stand-ins --------------------------------------------------

COMPONENT = '''from . import __version__, selfupdate
from .start import load_component
import os, sys, time
@IMPORT@
class Part:
    version = __version__
    async def component_init(self):
        @INIT@
    async def close(self):
        self.guard.stopped()
def _load(config, server, app_args, data_path, guard):
    selfupdate.load_auto(os.path.join(data_path, "pushraker"))
    @LOAD@
    part = Part()
    part.guard = guard
    return part
'''
# (not where selfupdate.py tries it first)
IN_MOONRAKER = "if 'moonraker' in sys.modules: "
KINDS = {   # what it does when it is imported, and when it is loaded
    "works": ("", ""),
    "can't be imported": ("import nothing_like_it", ""),
    "is for another Python": ("print 'hello'", ""),
    "can't be imported in Moonraker":
        (IN_MOONRAKER + "raise ImportError('no')", ""),
    "fails to load": ("", "raise ValueError('no such setting')"),
    "ends Moonraker": ("", "os._exit(1)"),
    "ends Moonraker while it's imported": (IN_MOONRAKER + "os._exit(1)", ""),
    "hangs Moonraker": ("", "time.sleep(600)"),
}
# ...and when Moonraker has loaded everything
INITS = {"fails when Moonraker is up": "raise ValueError('not today')"}
OURS = ("start.py", "selfupdate.py", "putback.py", "bootguard.py", "i18n.py",
        "lowprio.py", "compat.py", "door.py", "versions.py",
        "diskroom.py",
        os.path.join("locales", "pushraker.pot"))
# (seconds for minutes)
FASTER = (("PROVEN_PRINTER = 180.", "PROVEN_PRINTER = 3."),
          ("HANGS = 60.", "HANGS = 1."), ("RESTART = 20.", "RESTART = .5"))
# The real one's text of Moonraker's file, and its way of writing it
MAIN = '''import os
from . import putback
@SHIM@
def write(path, text):
    with open(path + ".tmp", "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)
'''
PLAIN = '''# pushraker: Moonraker loads components from this folder; this file hands
# over to the installed package. Written by `python -m pushraker install`.
import sys
for _p in []:
    if _p and _p not in sys.path:
        sys.path.append(_p)
from pushraker.component import load_component  # noqa: E402,F401
'''
# pip's steps, one file after the other: each can be the last (PIP_CUT)
FAKE_PIP = '''import os, shutil, signal, sys, zipfile
name, version = sys.argv[-1].split("==")
site = os.environ["SITE"]
left = [int(os.environ.get("PIP_CUT") or 0)]
def step():
    left[0] -= 1
    if left[0] == 0:
        os.kill(os.getppid(), signal.SIGKILL)
        os._exit(9)
def main():
    old = [n for n in os.listdir(site) if n == name or n.startswith(
        name + "-")]
    for n in old:
        step(); os.rename(os.path.join(site, n),
                          os.path.join(site, "~" + n[1:]))
    if os.environ.get("PIP_SLOW"):
        import time; time.sleep(30)
    with zipfile.ZipFile(os.path.join(os.environ["WHEELS"],
            f"{name}-{version}-py3-none-any.whl")) as z:
        for n in z.namelist():
            step(); z.extract(n, site)
    for n in old:
        step(); shutil.rmtree(os.path.join(site, "~" + n[1:]))
    step()
main()
'''


def pushraker(folder, version, kind="works", needs_python=""):
    from test_pip_update import wheel
    on_import, on_load = KINDS.get(kind, ("", ""))
    with open(os.path.join(SRC, "__main__.py"), encoding="utf-8") as f:
        text = f.read()
    shim = text[text.index("SHIM = '''"):text.index("def home(")].replace(
        "List[str]", "list")
    with open(os.path.join(SRC, "__init__.py"), encoding="utf-8") as f:
        init = f.read()
    was = init.split('__version__ = "')[1].split('"')[0]
    files = {"pushraker/__init__.py": init.replace(f'"{was}"',
                                                   f'"{version}"'),
             "pushraker/__main__.py": MAIN.replace("@SHIM@", shim),
             "pushraker/component.py": COMPONENT.replace(
                 "@IMPORT@", on_import).replace("@LOAD@", on_load).replace(
                 "@INIT@", INITS.get(kind, "pass"))}
    for n in OURS:
        with open(os.path.join(SRC, n), encoding="utf-8") as f:
            files["pushraker/" + n.replace(os.sep, "/")] = f.read()
    for a, b in FASTER:
        assert a in files["pushraker/putback.py"], a
        files["pushraker/putback.py"] = files[
            "pushraker/putback.py"].replace(a, b)
    path = wheel(folder, "pushraker", version, files)
    if needs_python:
        import zipfile
        with zipfile.ZipFile(path) as z:
            had = {n: z.read(n).decode() for n in z.namelist()
                   if ".dist-info" not in n}
        os.remove(path)
        info = f"pushraker-{version}.dist-info/"
        with zipfile.ZipFile(path, "w") as z:
            for n, t in had.items():
                z.writestr(n, t)
            z.writestr(info + "METADATA", "Metadata-Version: 2.1\nName: "
                       f"pushraker\nVersion: {version}\nRequires-Python: "
                       f"{needs_python}\n")
            z.writestr(info + "WHEEL", "Wheel-Version: 1.0\nGenerator: t\n"
                       "Root-Is-Purelib: true\nTag: py3-none-any\n")
            z.writestr(info + "RECORD", "")
    return path


class Printer:
    def __init__(self, python=sys.executable):
        self.dir = tempfile.mkdtemp(prefix="pushraker_pipback_")
        self.wheels = os.path.join(self.dir, "wheels")
        self.root = os.path.join(self.dir, "mr")
        self.data = os.path.join(self.dir, "printer_data")
        self.comps = os.path.join(self.root, "moonraker", "components")
        os.makedirs(self.wheels)
        os.makedirs(self.comps)
        for d in (self.comps, os.path.dirname(self.comps)):
            open(os.path.join(d, "__init__.py"), "w").close()
        self.shim = os.path.join(self.comps, "pushraker.py")
        venv = os.path.join(self.dir, "venv")
        subprocess.run([python, "-m", "venv", venv], check=True)
        self.python = os.path.join(venv, "bin", "python")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("PIP_", "PUSHRAKER", "PYTHON"))}
        self.env.update(PIP_NO_INDEX="1", PIP_FIND_LINKS=self.wheels,
                        PUSHRAKER_INSTALLED_BY="pip", WHEELS=self.wheels)
        self.site = subprocess.run(
            [self.python, "-c", "import sysconfig; "
             "print(sysconfig.get_paths()['purelib'])"], check=True,
            stdout=subprocess.PIPE, universal_newlines=True,
            env=self.env).stdout.strip()
        self.env["SITE"] = self.site
        # (a pip whose steps can be counted, asked for by PYTHONPATH)
        self.fake = os.path.join(self.dir, "fake")
        os.makedirs(os.path.join(self.fake, "pip"))
        for n, t in (("__init__.py", ""), ("__main__.py", FAKE_PIP)):
            with open(os.path.join(self.fake, "pip", n), "w") as f:
                f.write(t)
        self.p = None
        self.fresh()

    def fresh(self):
        """1.0, as pip and an earlier `python -m pushraker install` left
        it."""
        self.off()
        for n in os.listdir(self.site):
            if "ushraker" in n:
                shutil.rmtree(os.path.join(self.site, n))
        shutil.rmtree(self.data, ignore_errors=True)
        os.makedirs(self.data)
        shutil.rmtree(os.path.join(self.comps, "__pycache__"),
                      ignore_errors=True)
        import zipfile
        with zipfile.ZipFile(pushraker(self.wheels, "1.0")) as z:
            z.extractall(self.site)
        with open(self.shim, "w") as f:
            f.write(PLAIN)

    def boot(self, wait=True, **env):
        """Moonraker started afresh: what it says."""
        self.off()
        # (each ran long enough for bootguard.py)
        starts = os.path.join(self.data, "pushraker", "starts.json")
        if os.path.exists(starts):
            os.remove(starts)
        self.log = open(os.path.join(self.dir, "log"), "ab")
        self.was = {(st.st_ino, st.st_mtime_ns) for _p, st in self.files()}
        self.p = subprocess.Popen(
            [self.python, os.path.abspath(__file__), "--moonraker",
             self.root, self.data], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self.log, cwd=self.dir,
            start_new_session=True, universal_newlines=True,
            env=dict(self.env, **env))
        return self.says() if wait else None

    def says(self):
        # (never answering: ended, and "down")
        late = threading.Timer(120., os.killpg, (self.p.pid, 9))
        late.daemon = True
        late.start()
        try:
            return self._says()
        finally:
            late.cancel()

    def _says(self):
        for line in self.p.stdout:
            if line.startswith("@"):
                return json.loads(line[1:])
        return {"down": self.p.wait()}

    def tell(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        return self.says()

    def stop(self):
        """Switched off in the menu."""
        said = self.tell("stop")
        self.off()
        return said

    def off(self):
        """The power gone."""
        if self.p is None:
            return
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except OSError:
            pass
        self.p.wait()
        self.p.stdin.close()
        self.p.stdout.close()
        self.log.close()
        self.p = None

    def files(self):
        for folder in (self.site, self.root, self.data):
            for top, _dirs, names in os.walk(folder):
                for n in names:
                    path = os.path.join(top, n)
                    yield path, os.stat(path)

    def lose(self):
        """The power gone: what was written since the start and wasn't on
        the disk for sure is there, and empty."""
        self.off()
        path, synced = os.path.join(self.root, "synced"), set()
        if os.path.exists(path):
            with open(path) as f:
                synced = set(map(int, f.read().split()))
        for n, st in list(self.files()):
            if (st.st_ino, st.st_mtime_ns) not in self.was and \
                    st.st_ino not in synced and n != path:
                os.truncate(n, 0)

    def update(self, version, kind="works", **more):
        pushraker(self.wheels, version, kind, **more)
        return self.tell("update " + version)

    def there(self):
        """The version on the disk, whether pip agrees, what is left."""
        with open(os.path.join(self.site, "pushraker", "__init__.py")) as f:
            v = f.read().split('__version__ = "')[1].split('"')[0]
        info = [n for n in os.listdir(self.site)
                if n.startswith("pushraker-")]
        return v, info == [f"pushraker-{v}.dist-info"], [
            n for n in os.listdir(self.site) if "ushraker" in n
            and n != "pushraker" and n not in info]

    def logged(self):
        with open(os.path.join(self.dir, "log"), errors="replace") as f:
            return f.read()[-2000:]


def run_works(p):
    print("an update that works")
    p.boot()
    said = p.update("2.0")
    check("installed by pip", said == {"updated": "2.0"}, said)
    with open(p.shim) as f:
        text = f.read()
    check("Moonraker's file for Pushraker knows the way back now",
          "pushraker.before" in text and "putback.py" in text, text)
    kept = os.path.join(p.site, "pushraker.before", "pushraker", "start.py")
    check("the version before is kept, and takes no space",
          os.path.isfile(kept) and os.stat(kept).st_nlink == 1
          and "1.0" in open(os.path.join(os.path.dirname(kept),
                                         "__init__.py")).read())
    said = p.tell("restart")
    check("Moonraker restarted within its process: the new one runs",
          said == {"runs": "2.0", "failed": "", "says": " | "}, said)
    check("...the one before still there", p.there()
          == ("2.0", True, ["pushraker.before"]), p.there())
    time.sleep(4)
    check("...until the new one has run for a while", p.there()
          == ("2.0", True, []), p.there())
    p.update("2.1")
    p.off()
    said = p.boot()
    check("the next one, by a new process: it runs", said.get("runs")
          == "2.1", said)
    p.stop()
    check("...and stopped on purpose it stays", p.there()
          == ("2.1", True, []) and p.boot().get("runs") == "2.1", p.there())
    p.update("2.2")
    p.off()
    p.boot()
    p.off()     # before it had run for long
    said = p.boot()
    check("the power gone soon after its start: the one before, and why",
          said == {"runs": "2.1", "failed": "Not updated to 2.2: The printer "
                   "stopped or was switched off before the new version had "
                   "run for 3 minutes", "says": "The update to 2.2 didn't "
                   "work, so 2.1 is back | The printer stopped or was "
                   "switched off before the new version had run for 3 "
                   "minutes"} and p.there() == ("2.1", True, []),
          (said, p.there()))
    said = p.boot()
    check("...said until it was heard", said["says"] != " | ", said)
    said = p.update("2.2")
    check("...and the same update again works", said == {"updated": "2.2"}
          and p.tell("restart") == {"runs": "2.2", "failed": "",
                                    "says": " | "}, said)
    p.stop()


def run_broken(p):
    print("versions that don't work")
    p.fresh()
    p.boot()
    major = sys.version_info[0]
    for kind, more, why in (
            ("works", {"needs_python": f"<{major}"}, "pip couldn't install"),
            ("can't be imported", {}, "ModuleNotFoundError"),
            ("is for another Python", {}, "SyntaxError")):
        said = p.update("3.0", kind, **more)
        check(f"one that {kind}{' for another Python' if more else ''}: "
              "refused, with why; nothing changed",
              said["updated"] == "" and why in said["error"]
              and p.there() == ("1.0", True, []), (said, p.there()))
    with open(os.path.join(p.wheels, "pushraker-3.0-py3-none-any.whl"),
              "wb") as f:
        f.write(b"PK\3\4 cut short")
    said = p.tell("update 3.0")
    check("a wheel cut short: the same", said["updated"] == ""
          and p.there() == ("1.0", True, []), (said, p.there()))
    p.off()
    for how in ("in the same process", "in a new one"):
        for kind, why in (("can't be imported in Moonraker", "no"),
                          ("fails to load", "ValueError: no such setting")):
            p.fresh()
            p.boot()
            p.update("3.1", kind)
            if how == "in a new one":
                p.off()
                said = p.boot()
            else:
                said = p.tell("restart")
            if kind == "fails to load":
                check(f"one that {kind}, {how}: Moonraker runs without it",
                      said.get("runs") == "" and p.there()
                      == ("1.0", True, []), (said, p.there(), p.logged()))
                said = p.says()
                check("...and is restarted once", said
                      == {"asked": "restart"}, said)
                p.says()
                said = p.tell("restart")
            check(f"one that {kind}, {how}: the one before runs, and says "
                  "why", said.get("runs") == "1.0" and why in said["failed"]
                  and said["says"].startswith("The update to 3.1 didn't")
                  and p.there() == ("1.0", True, []),
                  (said, p.there(), p.logged()))
            p.stop()
    p.fresh()
    p.boot()
    p.update("3.5", "fails when Moonraker is up")
    said = p.tell("restart")
    asked = p.says()
    p.says()
    check("one that fails when Moonraker is up: Moonraker restarted once",
          said.get("runs") == "" and asked == {"asked": "restart"}
          and p.there() == ("1.0", True, []), (said, asked, p.there()))
    said = p.tell("restart")
    check("...with the one before, and says why", said.get("runs") == "1.0"
          and "not today" in said["failed"], said)
    p.stop()
    p.fresh()
    p.boot()
    p.update("3.2", "fails to load")
    open(os.path.join(p.root, "printing"), "w").close()
    p.tell("restart")
    time.sleep(2)
    os.remove(os.path.join(p.root, "printing"))
    at = time.monotonic()
    said = p.says()
    check("...never while it prints", said == {"asked": "restart"}
          and time.monotonic() - at < 5, said)
    p.off()
    for kind in ("ends Moonraker", "ends Moonraker while it's imported"):
        p.fresh()
        p.boot()
        said = p.update("3.3", kind)
        if said["updated"]:
            said = p.tell("restart")
        check(f"one that {kind}: down", "down" in said, said)
        said = p.boot()
        check("...its next start is with the one before", said.get("runs")
              == "1.0" and "3.3" in said["failed"]
              and p.there() == ("1.0", True, []), (said, p.there()))
        p.stop()
    p.fresh()
    p.boot()
    p.update("3.4", "hangs Moonraker")
    pid = p.p.pid
    said = p.tell("restart")
    check("one that hangs Moonraker: started again by itself, in the same "
          "process, with the one before", said.get("runs") == "1.0"
          and "stopped answering" in said["failed"] and p.p.pid == pid
          and p.p.poll() is None and p.there() == ("1.0", True, []),
          (said, p.there(), p.logged()))
    p.stop()


def run_power(p):
    print("the power gone at every step")
    p.env["PYTHONPATH"] = p.fake

    def after(what, n, ends):
        """What the printer is like at its next starts."""
        first = p.boot()
        p.stop()
        second = p.boot()
        until = time.monotonic() + 3
        while p.there()[2] and time.monotonic() < until:
            time.sleep(.05)
        p.stop()
        v = first.get("runs")
        ok = v in ("1.0", "4.0") and second.get("runs") == v and \
            p.there() == (v, True, [])
        if not ok:
            check(f"{what}, step {n}: a version that works",
                  False, (first, second, p.there(), p.logged()))
        ends.append(v)
        return ok
    pushraker(p.wheels, "4.0")
    for what, name in (("while the version is kept", "CUT_UPDATE"),
                       ("while pip works", "PIP_CUT")):
        if not parts.wanted("power gone " + what):
            continue
        ends, good = [], True
        for n in range(1, 60):
            p.fresh()
            p.boot(**{name: str(n)})
            said = p.tell("update 4.0")
            if "down" not in said:
                break
            p.lose()
            good = after(what, n, ends) and good
        check(f"{what}: {len(ends)} steps, each with a version that works "
              "afterwards", good and len(ends) > 4 and n < 59
              and "1.0" in ends, (n, ends))
    for what, kind in (("while the new one is started", "works"),
                       ("while the one before is put back",
                        "can't be imported in Moonraker")):
        if not parts.wanted("power gone " + what):
            continue
        ends, good = [], True
        pushraker(p.wheels, "4.0", kind)
        for n in range(1, 60):
            p.fresh()
            p.boot()
            p.tell("update 4.0")
            p.off()
            said = p.boot(CUT=str(n))
            if "down" not in said and kind == "works":
                said = p.tell("stop")
            if "down" not in said:
                break
            p.lose()
            good = after(what, n, ends) and good
        check(f"{what}: {len(ends)} steps, the same", good and n < 59
              and len(ends) > (5 if kind == "works" else 12), (n, ends))
    if parts.wanted("power gone right after"):
        right_after(p)
    del p.env["PYTHONPATH"]


def right_after(p):
    pushraker(p.wheels, "4.0")
    p.fresh()
    p.boot()
    p.tell("update 4.0")
    p.lose()
    said = p.boot()
    check("...right after the update: nothing of it was lost",
          said.get("runs") == "4.0", (said, p.logged()))
    p.stop()
    p.fresh()
    p.boot(PIP_SLOW="1")
    p.p.stdin.write("update 4.0\n")
    p.p.stdin.flush()
    time.sleep(2)
    # (Moonraker alone, without systemd: pip goes on)
    os.kill(p.p.pid, signal.SIGKILL)
    said = p.boot()
    time.sleep(1)
    alive = subprocess.run(["pgrep", "-f", p.python + " -m pip"],
                           stdout=subprocess.PIPE).stdout
    check("Moonraker killed under a pip that goes on: pip is ended, and the "
          "one before runs", said.get("runs") == "1.0" and not alive
          and p.there() == ("1.0", True, []), (said, alive, p.there()))
    p.off()
    p.fresh()
    p.boot(PIP_SLOW="1")
    p.tell("update 4.0 beside")
    said = p.tell("restart")
    check("Moonraker restarted beside pip: what ran goes on",
          said.get("runs") == "1.0", (said, p.logged()))
    said = p.tell("update 4.0")
    check("...a second update beside it is refused",
          # (its text's file is half-way through pip here: its key)
          "upd.running" in said.get("error", "")
          or "already running" in said["error"], said)
    p.off()
    said = p.boot()
    check("...and the next start puts it back", said.get("runs") == "1.0"
          and p.there() == ("1.0", True, []), (said, p.there()))
    p.stop()


def run_copies(p):
    print("a disk without hard links")
    p.fresh()
    p.boot(NO_LINKS="1")
    p.update("7.0", "can't be imported in Moonraker")
    kept = os.path.join(p.site, "pushraker.before", "pushraker")
    there = sorted(os.listdir(kept))
    p.off()
    said = p.boot()
    check("the version before is copied, and put back", said.get("runs")
          == "1.0" and "component.py" in there and "__pycache__" not in
          [n for n in there if os.path.isdir(os.path.join(kept, n))
           and os.listdir(os.path.join(kept, n))]
          and p.there() == ("1.0", True, []), (said, there, p.there()))
    p.stop()


def run_twice(p):
    print("two updates in a row")
    p.fresh()
    p.boot()
    p.update("8.0")
    p.tell("restart")
    p.update("8.1", "can't be imported in Moonraker")
    time.sleep(4)
    check("the next one while the last is still tried: it has a way back of "
          "its own", p.there() == ("8.1", True, ["pushraker.before"]),
          p.there())
    said = p.tell("restart")
    check("...and takes it", said.get("runs") == "8.0"
          and p.there() == ("8.0", True, []), (said, p.there()))
    p.update("8.1", "can't be imported in Moonraker")
    p.tell("update 8.1")
    said = p.tell("restart")
    check("one updated again before it ever ran: the one before is one that "
          "ran", said.get("runs") == "8.0" and p.there()
          == ("8.0", True, []), (said, p.there()))
    p.stop()


def run_read_only(p):
    print("a disk that can't be written to any more")
    p.fresh()
    p.boot()
    p.update("9.0", "hangs Moonraker")
    p.off()
    said = p.boot(READ_ONLY="1")
    check("an update that never ran isn't tried: Moonraker runs, without "
          "Pushraker", said.get("runs") == "" and "Read-only" in
          said["error"], said)
    p.off()
    p.fresh()
    said = p.boot(READ_ONLY="1")
    check("without an update Pushraker runs", said.get("runs") == "1.0", said)
    said = p.update("9.1")
    check("...and refuses one", "Read-only" in said.get("error", "")
          and p.there() == ("1.0", True, []), (said, p.there()))
    p.off()


def run_full(p):
    print("a full disk")
    p.fresh()
    p.boot()
    p.update("5.0", "can't be imported in Moonraker")
    p.off()
    said = p.boot(FULL="1")
    check("the one before is put back, and says why", said.get("runs")
          == "1.0" and "5.0" in said["failed"]
          and p.there() == ("1.0", True, []), (said, p.there()))
    p.stop()
    p.fresh()
    p.boot(FULL="1")
    said = p.update("5.1")
    check("no room for the update: refused, nothing changed",
          said["updated"] == "" and "No space left" in said["error"]
          and p.there() == ("1.0", True, []), (said, p.there()))
    p.off()


def run_others(p):
    print("what isn't touched")
    p.fresh()
    theirs = "from pushraker.component import load_component\n# a firmware's\n"
    with open(p.shim, "w") as f:
        f.write(theirs)
    p.boot()
    said = p.update("6.0")
    with open(p.shim) as f:
        text = f.read()
    p.off()
    p.fresh()
    changed = PLAIN.replace("import sys", "import sys  # mine")
    with open(p.shim, "w") as f:
        f.write(changed)
    p.boot()
    p.update("6.0")
    with open(p.shim) as f:
        check("one that its owner changed stays too", f.read() == changed
              and p.there() == ("6.0", True, []), p.there())
    check("a file for Moonraker that isn't ours stays; the update works as "
          "before", said == {"updated": "6.0"} and text == theirs
          and p.there() == ("6.0", True, []), (said, text, p.there()))
    p.off()
    p.fresh()
    p.boot()
    p.update("6.1", "ends Moonraker")
    p.off()
    subprocess.run([p.python, "-m", "pip", "install", "-q",
                    pushraker(p.wheels, "6.2")], env=p.env, check=True)
    said = p.boot()
    check("another version installed by hand since: that one runs",
          said.get("runs") == "6.2" and p.there() == ("6.2", True, []),
          (said, p.there()))
    p.stop()


def main(python):
    p = Printer(python)
    try:
        for part in (run_works, run_broken, run_power, run_copies,
                     run_full, run_twice, run_read_only,
                     run_others):
            if part is run_power or parts.wanted(part.__name__):
                part(p)
    finally:
        p.off()
        shutil.rmtree(p.dir, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--moonraker"]:
        # (this folder has files named like modules)
        sys.path[:] = [d for d in sys.path if os.path.abspath(d) != HERE]
        moonraker(sys.argv[2], sys.argv[3])
        sys.exit(0)
    sys.path.insert(0, HERE)
    import parts
    main(os.environ.get("TEST_PYTHON") or sys.executable)
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
