#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An update by install.py works, or leaves the version that worked,
running: with a version that doesn't load, one that hangs, a full disk, a
print that starts meanwhile, and a power cut between any two steps. A
stand-in for Moonraker (this file with --moonraker), and stand-ins for
Pushraker's wheels. No printer, no network.

  python3 tests/test_install_update.py
"""

import contextlib
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import types
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "install"))
import install as inst  # noqa: E402

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}: {str(detail)[:1500]}")


def cut_at(n):
    """The power goes at the n-th change to the disk from here on."""
    left = [n]

    def cuts(real):
        def f(*a, **k):
            left[0] -= 1
            if left[0] <= 0:
                os._exit(9)
            return real(*a, **k)
        return f
    for mod, name in ((os, "rename"), (os, "replace"), (os, "remove"),
                      (shutil, "rmtree")):
        setattr(mod, name, cuts(getattr(mod, name)))


# ---- the stand-in for Moonraker --------------------------------------------

def moonraker(comps, port):
    """Loads components/pushraker.py as Moonraker does, then answers."""
    import asyncio
    import builtins
    import importlib.util
    if os.environ.get("CUT"):
        cut_at(int(os.environ["CUT"]))
    if os.environ.get("FULL"):
        real_open = builtins.open

        def full(path, mode="r", *a, **k):
            if "w" in mode:
                raise OSError(28, "No space left on device")
            return real_open(path, mode, *a, **k)
        builtins.open = full
    now = {"loaded": None, "module": None}

    def load():
        now["loaded"] = None
        try:
            if now["module"] is None:
                spec = importlib.util.spec_from_file_location(
                    "moonraker.components.pushraker",
                    os.path.join(comps, "pushraker.py"))
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                now["module"] = mod
            now["loaded"] = now["module"].load_component(None)
        except Exception as e:
            print("not loaded:", repr(e), flush=True)

    async def answer(reader, writer):
        line = (await reader.readline()).decode()
        while (await reader.readline()).strip():
            pass
        path = line.split()[1]
        if path == "/server/restart":
            load()
        up = now["loaded"] is not None
        state = "standby"
        if os.path.exists(os.path.join(comps, "printing")):
            state = "printing"
        out = {"/server/info": {
            "klippy_connected": True, "klippy_state": "ready",
            "components": ["pushraker"] if up else [],
            "failed_components": [] if up else ["pushraker"]},
            "/which": now["loaded"]}.get(path, {"status": {
                "print_stats": {"state": state},
                "idle_timeout": {"state": "Idle"}}})
        body = json.dumps({"result": out}).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n"
                     b"Content-Length: %d\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    async def run():
        load()
        srv = await asyncio.start_server(answer, "127.0.0.1", port)
        async with srv:
            await srv.serve_forever()
    asyncio.run(run())


# ---- the stand-ins for Pushraker's wheels ----------------------------------

CLI = '''import sys
a = sys.argv
comps, conf = a[a.index("--components-dir") + 1], \\
    a[a.index("--moonraker-conf") + 1]
lib = a[a.index("--site-packages") + 1]
import os
shim = os.path.join(comps, "pushraker.py")
if a[1] == "install":
    open(shim, "w").write("import sys\\nsys.path.append(%r)\\n"
        "from pushraker.component import load_component\\n" % lib)
else:
    os.remove(shim)
'''
IN_MOONRAKER = "import os, time\nif os.environ.get('MOONRAKER'):\n    "
WORKS = "def load_component(config):\n    return '@V@'\n"
# As pushraker/start.py does: new files are loaded, in the same process too
AGAIN = """import importlib, os, sys
from . import start
def load_component(config):
    init = os.path.join(os.path.dirname(__file__), "__init__.py")
    if "@V@" not in open(init).read():
        for n in [n for n in sys.modules if n.split(".")[0] == "pushraker"]:
            del sys.modules[n]
        return importlib.import_module(
            "pushraker.component").load_component(config)
    return "@V@"
"""
KINDS = {
    "works": WORKS,
    "loads new files": AGAIN,
    "can't be imported": "import nothing_like_it\n" + WORKS,
    "hangs when imported": "import time\ntime.sleep(60)\n" + WORKS,
    "can't be imported in Moonraker":
        IN_MOONRAKER + "raise ImportError('no')\n" + WORKS,
    "fails to load": "def load_component(config):\n    raise ValueError(1)\n",
    "raises an odd error":
        "class Odd(Exception):\n    def __str__(self):\n"
        "        raise ValueError(2)\n"
        "def load_component(config):\n    raise Odd()\n",
    "hangs Moonraker": "import time\ndef load_component(config):\n"
                       "    time.sleep(600)\n",
    "ends Moonraker": "import os\ndef load_component(config):\n"
                      "    os._exit(1)\n",
}


def wheel(folder, version, kind="works"):
    path = os.path.join(folder, f"pushraker-{version}-py3-none-any.whl")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("pushraker/__init__.py", f'__version__ = "{version}"\n')
        z.writestr("pushraker/__main__.py", CLI)
        z.writestr("pushraker/compat.py", "")
        if kind == "loads new files":
            z.writestr("pushraker/start.py", "")
        z.writestr("pushraker/component.py",
                   KINDS[kind].replace("@V@", version))
    return path


class Printer:
    """A printer with a Moonraker and Pushraker 1.0 installed."""

    def __init__(self, how="initd"):
        self.dir = tempfile.mkdtemp(prefix="pushraker_update_")
        self.comps = os.path.join(self.dir, "components")
        os.makedirs(self.comps)
        with open(os.path.join(self.dir, "moonraker.conf"), "w") as f:
            f.write("[server]\n")
        self.pidfile = os.path.join(self.dir, "pid")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        idir = os.path.join(self.dir, inst.DEFAULT_DIR)
        self.m = {"python": sys.executable, "components": self.comps,
                  "conf": os.path.join(self.dir, "moonraker.conf"),
                  "data_path": os.path.join(self.dir, "printer_data"),
                  "log": os.path.join(self.dir, "log"), "port": self.port,
                  "restart": (how, ""), "install_dir": idir,
                  "lib": os.path.join(idir, "lib"), "pid": 1}
        self.env = {}
        self.boot()
        code, said = self.install("1.0")
        assert code == 0 and self.which() == "1.0", said

    def off(self):
        try:
            with open(self.pidfile) as f:
                pid = int(f.read())
            os.kill(pid, signal.SIGKILL)
            with contextlib.suppress(ChildProcessError):
                os.waitpid(pid, 0)
            os.remove(self.pidfile)
        except (OSError, ValueError):
            pass

    def boot(self, wait=True):
        """Moonraker started afresh. What is loaded then."""
        self.off()
        with open(self.m["log"], "a") as log:
            p = subprocess.Popen(
                # (-S: not a Pushraker of this computer's)
                [sys.executable, "-S", os.path.abspath(__file__),
                 "--moonraker",
                 self.comps, str(self.port)], stdout=log, stderr=log,
                env=dict(os.environ, MOONRAKER="1", **self.env))
        with open(self.pidfile, "w") as f:
            f.write(str(p.pid))
        p.returncode = 0        # (waited for in off())
        return self.which() if wait else None

    def which(self):
        for _ in range(100):
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{self.port}/which",
                        timeout=2) as r:
                    return json.loads(r.read())["result"]
            except OSError:
                time.sleep(.05)
                try:
                    with open(self.pidfile) as f:
                        if os.waitpid(int(f.read()), os.WNOHANG)[0]:
                            return "down"
                except (OSError, ValueError):
                    pass
        return "no answer"

    def install(self, version, kind="works", **opts):
        """install.py run: its exit code and what it said."""
        a = inst.parse(["--wheel", wheel(self.dir, version, kind)]
                       + opts.get("args", []))
        out = io.StringIO()
        saved = {k: getattr(inst, k) for k in (
            "check_floor", "restart", "time", "HEALTHY_WAIT", "IMPORT_WAIT",
            "page_answers", "free_mb")}
        inst.check_floor = lambda m: {"python": [3, 9, 12]}
        inst.page_answers = lambda *a_: True
        inst.free_mb = lambda: -1
        inst.HEALTHY_WAIT, inst.IMPORT_WAIT = 4., 2.
        inst.time = types.SimpleNamespace(
            sleep=lambda s: time.sleep(.1), monotonic=time.monotonic,
            strftime=time.strftime)
        if self.m["restart"][0] != "api":
            inst.restart = lambda m, port: self.boot(wait=False)
        try:
            with contextlib.redirect_stdout(out):
                try:
                    code = inst.install(a, self.m)
                except inst.Stop as e:
                    print(e)
                    code = 1
        finally:
            for k, v in saved.items():
                setattr(inst, k, v)
        return code, out.getvalue()

    def proven(self):
        """The update has run for PROVEN seconds: what the timer does then."""
        inst.loader(self.m)[1]["confirm"]()

    def left(self):
        """What is in Pushraker's folder besides lib and the marker."""
        return sorted(set(os.listdir(self.m["install_dir"]))
                      - {"lib", inst.MARKER, "update-state"})

    def gone(self):
        self.off()
        shutil.rmtree(self.dir, ignore_errors=True)


@contextlib.contextmanager
def printer(*a):
    p = Printer(*a)
    try:
        yield p
    finally:
        p.gone()


def page_says(p):
    """What About shows of the last update, in the Moonraker that runs now
    (a new process: it didn't start the installer itself)."""
    # (not for the whole file: the stand-in Moonraker loads its own)
    src = os.path.join(HERE, "..", "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from pushraker import selfupdate
    selfupdate._installer, selfupdate.failed = None, ("", "")
    return selfupdate.status(pkg=os.path.join(p.m["lib"], "pushraker"))[
        "failed"]


def run_page():
    print("what the page says of an update, after Moonraker has restarted")
    with printer() as p:
        p.install("2.0")
        p.proven()
        check("one that works: nothing", page_says(p) == "", page_says(p))
        p.install("3.0", "fails to load")
        check("one that doesn't load: its version, and why",
              page_says(p) == "Not updated to 3.0: ValueError: 1",
              page_says(p))
        p.install("3.1", "hangs Moonraker")
        check("one with which Moonraker doesn't answer", page_says(p) ==
              "Not updated to 3.1: Moonraker, the printer's server, didn't "
              "start with it.", page_says(p))
        p.install("3.2", args=["--no-restart"])
        said = page_says(p)
        check("one that waits for the next start", said.startswith(
            "3.2 is downloaded. It starts when "), said)
        p.boot()
        check("...and is being tried: nothing", page_says(p) == "",
              page_says(p))
        p.boot()        # (switched off before it had proven itself)
        said = page_says(p)
        check("the printer switched off too soon after it", said ==
              "Not updated to 3.2: The printer restarted before the update "
              "had run for 3 minutes." and p.which() == "2.0", said)
        p.install("4.0")
        check("the next one that works: nothing", page_says(p) == ""
              and p.which() == "4.0", page_says(p))
    # What was raised can be anything: the way back never stops at it
    with printer() as p:
        p.install("2.0", "raises an odd error")
        said = page_says(p)
        check("an error that can't be written down: still taken back",
              p.which() == p.boot() == "1.0"
              and said.startswith("Not updated to 2.0"), said)


def run_updates():
    print("an update: the new version, or the one that worked")
    with printer() as p:
        code, said = p.install("2.0")
        check("an update that starts: running, the version before kept, and "
              "it says for how long",
              (code, p.which(), p.left()) == (0, "2.0", ["lib.old"])
              and "3 minutes" in said, (said, p.left()))
        # (Moonraker crashes, and is started again)
        check("...Moonraker goes down before the 3 minutes are over: the "
              "version before runs again", p.boot() == p.boot() == "1.0"
              and p.left() == [], p.left())
        code, said = p.install("2.0")
        p.proven()
        check("...and once they are over: it stays, nothing left over",
              (code, p.which(), p.left()) == (0, "2.0", [])
              and p.boot() == p.boot() == "2.0", (said, p.left()))
        for i, kind in enumerate(list(KINDS)[2:]):
            code, said = p.install(f"3.{i}", kind)
            got = p.which()
            check(f"a version that {kind}: the "
                  "one before is running again, and it says so",
                  code == 1 and got == "2.0" and p.left() == []
                  and ("still " in said or "is back, and running" in said)
                  and p.boot() == "2.0", (code, got, p.left(), said))
        code, said = p.install("4.0")
        p.proven()
        check("...and a later update that works is taken",
              (code, p.which(), p.left()) == (0, "4.0", []), said)
    with printer("api") as p:
        # (Moonraker's file from this install.py in place)
        p.boot()
        code, said = p.install("2.0", "loads new files")
        first = p.which()
        check("Moonraker restarted in the same process, over a version that "
              "can't take new files: the update runs from the next start",
              (code, first) == (0, "1.0") and "next starts" in said
              and p.boot() == "2.0", (first, said))
        p.proven()
        code, said = p.install("3.0", "loads new files")
        p.proven()
        check("...over one that can: at once",
              (code, p.which()) == (0, "3.0") and p.boot() == "3.0", said)
        code, said = p.install("4.0", "can't be imported in Moonraker")
        first = p.which()
        check("...and one that doesn't load: the version before stays",
              (code, first) == (1, "3.0") and p.boot() == "3.0",
              (first, said))
    with printer() as p:
        # Another printer of this computer tries it: its Moonraker has the
        # folder's lock
        p.install("2.0")
        real = inst.pushraker_loaded
        inst.pushraker_loaded = lambda port: False
        try:
            code, said = p.install("3.0")
        finally:
            inst.pushraker_loaded = real
        check("an update that another Moonraker is trying isn't taken back",
              code == 1 and "in 3 minutes" in said and p.which() == "2.0"
              and p.left() == ["lib.old"], (code, said, p.left()))
    # A first install that doesn't work is taken out, as before
    with printer() as p:
        p.off()
        shutil.rmtree(p.m["install_dir"])
        os.remove(os.path.join(p.comps, "pushraker.py"))
        p.boot()
        code, said = p.install("2.0", "hangs Moonraker")
        check("a first install that doesn't work: taken out again, "
              "Moonraker runs", code == 1 and p.which() is None
              and not os.path.exists(os.path.join(p.comps, "pushraker.py")),
              said)


def run_prints():
    print("a print that starts during the update")
    for kind, then in (("works", ["2.0", "2.0"]),
                       ("fails to load", [None, "1.0"]),
                       ("can't be imported in Moonraker", ["1.0", "1.0"])):
        with printer() as p:
            flag = os.path.join(p.comps, "printing")
            real = inst.check_import

            def starts(*a):
                open(flag, "w").close()
                return real(*a)
            inst.check_import = starts
            try:
                code, said = p.install("2.0", kind)
            finally:
                inst.check_import = real
            before = (code, p.which(), os.path.exists(os.path.join(
                p.m["install_dir"], "lib.new")))
            os.remove(flag)
            check(f"(a version that {kind}) Moonraker isn't restarted, the "
                  "version that runs keeps its files; the update comes at "
                  "the next start, and stays only if it works",
                  before == (0, "1.0", True)
                  and "when the print is over" in said
                  and [p.boot(), p.boot()][0] == then[0]
                  and p.boot() == ("1.0" if then[1] == "1.0" else p.which()),
                  (before, said))
    with printer() as p:
        code, said = p.install("2.0", args=["--no-restart"])
        first = p.which()
        p.boot()
        p.proven()
        check("--no-restart: taken at the next start, kept once it has "
              "proven itself", (code, first) == (0, "1.0")
              and p.which() == p.boot() == "2.0" and p.left() == [], said)


def run_full_disk():
    print("a full disk")
    with printer() as p:
        real = zipfile.ZipFile.extractall

        def full(self, path):
            real(self, path)
            raise OSError(28, "No space left on device")
        zipfile.ZipFile.extractall = full
        try:
            code, said = p.install("2.0")
        finally:
            zipfile.ZipFile.extractall = real
        check("while it is unpacked: nothing changed, the space given back",
              code == 1 and "No space left" in said
              and "Nothing changed" in said and p.left() == []
              and p.which() == p.boot() == "1.0", (said, p.left()))
        p.env = {"FULL": "1"}
        code, said = p.install("2.0")
        got = p.which()
        p.env = {}
        check("when Moonraker starts: the version before runs, and it is "
              "said", code == 1 and got == p.boot() == "1.0"
              and "still running" in said and p.left() == [],
              (got, said, p.left()))


def run_power_cuts():
    """The power goes at each change to the disk, install.py's and those of
    Moonraker's file, one after the other, for an update that works and
    one that doesn't."""
    print("a power cut between any two steps")
    for kind, fine in (("works", ("1.0", "2.0")), ("fails to load",
                                                   ("1.0",))):
        for where in ("install.py", "Moonraker"):
            if not parts.wanted(f"power cut, {kind}, {where}".replace(
                    ", ", "/")):
                continue
            bad, n = [], 0
            while n < 60:
                n += 1
                with printer() as p:
                    pid = os.fork()
                    if not pid:
                        try:
                            if where == "install.py":
                                cut_at(n)
                            else:
                                p.env = {"CUT": str(n)}
                                # (the power is gone for install.py too)
                                real = p.boot

                                def boot(wait=False):
                                    real(wait=False)
                                    if p.which() == "down":
                                        os._exit(9)
                                p.boot = boot
                            p.install("2.0", kind)
                            os._exit(0)
                        except BaseException as e:
                            print(repr(e))
                            os._exit(1)
                    code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
                    # (the one start that tries a staged update may be
                    # without Pushraker; the one after it never is)
                    first = p.boot()
                    got = [p.boot(), p.boot()]
                    again = p.install("3.0")
                    p.proven()
                    if first not in fine + (None,) or first is None and \
                            kind == "works" or got[0] not in fine or \
                            got[1] not in fine or p.which() != "3.0" or \
                            p.left() or code not in (0, 9):
                        bad.append((n, code, first, got, p.which(),
                                    p.left(), again))
                    if code == 0:
                        break
            check(f"in {where}, an update that {kind}: {n - 1} places, "
                  f"{' or '.join(fine)} runs after each, and the next "
                  "update works", not bad and 3 < n < 60, (n, bad[:3]))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--moonraker"]:
        moonraker(sys.argv[2], int(sys.argv[3]))
    sys.path.insert(0, HERE)
    import parts
    for part in (run_page, run_updates, run_prints, run_full_disk):
        if parts.wanted(part.__name__):
            part()
    run_power_cuts()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
