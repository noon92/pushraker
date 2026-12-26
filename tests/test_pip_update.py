#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An update by pip works, or leaves the version that worked, running
(selfupdate.py, putback.py): with a version that can't be loaded, one that
can't start, one that needs another package, and a pip that is cut off.
Real pip in a virtual environment of its own, with stand-ins for
Pushraker's wheels that hold the real selfupdate.py and putback.py. No
network.

  python3 tests/test_pip_update.py
"""

import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src", "pushraker")

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}: {str(detail)[-1800:]}")


# python -m pushraker standalone <version>...: says what runs, updates to
# the next version given and starts again, as the host does
MAIN = '''import sys
if sys.argv[1:2] == ["standalone"]:
    from pushraker.standalone import host
    sys.exit(host.run(sys.argv[2:]))
'''
HOST = '''import os, sys
from pushraker import __version__, selfupdate
@LOAD@
def run(todo):
    selfupdate.load_auto(os.environ["DATA"])
    print("RUNS", __version__, todo, "|", selfupdate.status()["failed"],
          "|", sys.path[0], flush=True)
    print("SAYS", *selfupdate.taken_back(), flush=True)
    selfupdate.last.update(latest=todo[0] if todo else "",
                           security="SECURITY" in os.environ)
    @START@
    done = os.path.join(os.environ["DATA"], "done")
    if todo and not os.path.exists(done):
        open(done, "w").close()
        try:
            selfupdate._pip(todo[0], True)
        except Exception as e:
            print("REFUSED", e, flush=True)
            return 0
        selfupdate.restart_self()
    return 0
'''
KINDS = {   # what it does when loaded, and when started
    "works": ("", ""),
    "can't be loaded": ("import nothing_like_it", ""),
    "needs another package": ("import newly_needed", ""),
    "raises when it starts": ("", "raise ValueError('no such setting')"),
    "gives up when it starts": ("", "sys.exit('its settings: damaged')"),
    "ends with an error code": ("", "return 3"),
}


def wheel(folder, name, version, files, needs=()):
    path = os.path.join(folder, f"{name}-{version}-py3-none-any.whl")
    info = f"{name}-{version}.dist-info/"
    meta = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    if needs:
        meta += "Provides-Extra: standalone\n" + "".join(
            f'Requires-Dist: {n}; extra == "standalone"\n' for n in needs)
    files = dict(files, **{
        info + "METADATA": meta,
        info + "WHEEL": "Wheel-Version: 1.0\nGenerator: test\n"
                        "Root-Is-Purelib: true\nTag: py3-none-any\n"})
    record = ""
    with zipfile.ZipFile(path, "w") as z:
        for n, text in files.items():
            data = text.encode()
            z.writestr(n, data)
            got = base64.urlsafe_b64encode(
                hashlib.sha256(data).digest()).rstrip(b"=").decode()
            record += f"{n},sha256={got},{len(data)}\n"
        z.writestr(info + "RECORD", record + info + "RECORD,,\n")
    return path


def pushraker(folder, version, kind="works"):
    load, start = KINDS[kind]
    files = {"pushraker/__init__.py": f'__version__ = "{version}"\n',
             "pushraker/__main__.py": MAIN,
             "pushraker/standalone/__init__.py": "",
             "pushraker/standalone/host.py":
                 HOST.replace("@LOAD@", load).replace("@START@", start)}
    for n in ("selfupdate.py", "putback.py", "i18n.py", "lowprio.py",
              "bootguard.py", "versions.py", "diskroom.py",
              os.path.join("locales", "pushraker.pot")):
        with open(os.path.join(SRC, n), encoding="utf-8") as f:
            files["pushraker/" + n.replace(os.sep, "/")] = f.read()
    return wheel(folder, "pushraker", version, files,
                 ["newly-needed"] if kind == "needs another package" else ())


class Computer:
    """A virtual environment with Pushraker 1.0, and a folder of wheels
    that stands in for PyPI."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="pushraker_pip_")
        self.wheels = os.path.join(self.dir, "wheels")
        self.data = os.path.join(self.dir, "data")
        os.makedirs(self.wheels)
        os.makedirs(self.data)
        venv = os.path.join(self.dir, "venv")
        subprocess.run([sys.executable, "-m", "venv", venv], check=True)
        self.python = os.path.join(venv, "bin", "python")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("PIP_", "PUSHRAKER", "PYTHON"))}
        self.env.update(PIP_NO_INDEX="1", PIP_FIND_LINKS=self.wheels,
                        PUSHRAKER_INSTALLED_BY="pip", DATA=self.data)
        first = pushraker(self.wheels, "1.0")
        subprocess.run([self.python, "-m", "pip", "install", "-q", first],
                       check=True, env=self.env)
        self.site = subprocess.run(
            [self.python, "-c", "import pushraker, os; print(os.path.dirname("
             "os.path.dirname(pushraker.__file__)))"], check=True,
            stdout=subprocess.PIPE, text=True,
            env=self.env).stdout.strip()

    def update(self, version, kind="works", **env):
        """Pushraker started, updated from its page and started again: what
        ran, one after the other, and everything said."""
        pushraker(self.wheels, version, kind)
        done = os.path.join(self.data, "done")
        if os.path.exists(done):
            os.remove(done)
        r = subprocess.run(
            [self.python, "-m", "pushraker", "standalone", version],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            cwd=self.data, env=dict(self.env, **env), timeout=300)
        return [ln.split()[1] for ln in r.stdout.splitlines()
                if ln.startswith("RUNS")], r.stdout, r.returncode

    def there(self):
        """The version that starts next, what pip says is installed, and
        what is left over."""
        v = subprocess.run(
            [self.python, "-c", "import pushraker; "
             "print(pushraker.__version__)"], stdout=subprocess.PIPE,
            text=True, env=self.env).stdout.strip()
        pip = subprocess.run(
            [self.python, "-m", "pip", "list", "--format=freeze"],
            stdout=subprocess.PIPE, text=True, env=self.env).stdout
        return v, "pushraker==" + v in pip.split(), [
            n for n in os.listdir(self.site) if "ushraker" in n
            and n != "pushraker" and not n.endswith(".dist-info")]


def main():
    c = Computer()
    try:
        r = subprocess.run(
            [c.python, "-m", "pushraker.putback", "1.0", "standalone"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            cwd=c.data, env=c.env, timeout=60)
        check("putback.py by itself, not an update's copy: ends at once, "
              "and Python's packages are still there",
              r.returncode == 1 and "RUNS" not in r.stdout
              and os.path.isdir(c.site)
              and os.path.isdir(os.path.join(c.site, "pip"))
              and c.there() == ("1.0", True, []), r.stdout)
        ran, said, code = c.update("1.1")
        check("an update that works: running, with its arguments, nothing "
              "left over", ran == ["1.0", "1.1"] and code == 0
              and said.count("['1.1'] |  |") == 2
              and c.there() == ("1.1", True, []), (said, c.there()))
        check("...with the folder first on Python's path that it had before",
              len({ln.rsplit("|", 1)[1].strip() for ln in said.splitlines()
                   if ln.startswith("RUNS")}) == 1, said)
        ran, said, code = c.update("2.0", "can't be loaded")
        check("a version that can't be loaded: refused, with why; the one "
              "before stays", ran == ["1.1"]
              and "REFUSED Not updated to 2.0: ModuleNotFoundError" in said
              and c.there() == ("1.1", True, []), (said, c.there()))
        for i, (kind, why) in enumerate((
                ("raises when it starts", "ValueError: no such setting"),
                ("gives up when it starts", "its settings: damaged"),
                ("ends with an error code", "3"))):
            v = f"3.{i}"
            ran, said, code = c.update(v, kind)
            check(f"a version that {kind}: the one before is back and "
                  "running, and says why", ran == ["1.1", v, "1.1"]
                  and code == 0 and f"| Not updated to {v}: {why} |" in said
                  and c.there() == ("1.1", True, []), (said, c.there()))
            check("...in a Pushraker error, once: not the version tried, "
                  "nor the start before", [
                      ln for ln in said.splitlines()
                      if ln.startswith("SAYS")] == ["SAYS  ", "SAYS  ",
                      f"SAYS The update to {v} didn't work, so 1.1 is back "
                      + why], said)
        ran, said, code = c.update("3.9", "raises when it starts",
                                   SECURITY="1")
        check("...a security update: it says that it was one",
              "SAYS The security update to 3.9 didn't work, so 1.1 is back "
              "ValueError: no such setting" in said, said)
        wheel(c.wheels, "newly_needed", "1.0", {"newly_needed.py": ""})
        ran, said, code = c.update("4.0", "needs another package")
        check("a version that needs another package: it comes too",
              ran == ["1.1", "4.0"] and c.there() == ("4.0", True, []),
              (said, c.there()))
        # A pip stopped half-way: the package gone, the new one not there
        fake = os.path.join(c.dir, "fake")
        os.makedirs(os.path.join(fake, "pip"))
        with open(os.path.join(fake, "pip", "__main__.py"), "w") as f:
            f.write("import shutil, sys\n"
                    f"shutil.rmtree({os.path.join(c.site, 'pushraker')!r})\n"
                    "sys.exit('Killed')\n")
        open(os.path.join(fake, "pip", "__init__.py"), "w").close()
        ran, said, code = c.update("5.0", PYTHONPATH=fake)
        check("a pip that stops half-way: what it took is put back",
              "REFUSED pip couldn't install 5.0: Killed" in said
              and c.there() == ("4.0", True, []), (said, c.there()))
        # The power gone while pip had both versions half there: the
        # command in the docs, as it is written
        with open(os.path.join(HERE, "..", "docs", "install-standalone.md"),
                  encoding="utf-8") as f:
            block = [b for b in f.read().split("```sh\n")
                     if "pushraker.before" in b.split("```")[0]]
        command = block[0].split("```")[0] if block else "false"
        os.symlink(os.path.join(c.dir, "venv"),
                   os.path.join(c.dir, "pushraker-env"))
        keep = [c.python, "-c", "from pushraker import selfupdate; "
                "print(selfupdate._keep())"]
        for shell in filter(shutil.which, ("sh", "bash", "zsh")):
            for gone in (("pushraker", "dist-info"), ("dist-info",), ()):
                subprocess.run(keep, check=True, env=c.env,
                               stdout=subprocess.DEVNULL)
                for n in os.listdir(c.site):
                    if n == "pushraker" and n in gone or n.startswith(
                            "pushraker-") and "dist-info" in gone:
                        shutil.rmtree(os.path.join(c.site, n))
                if not gone:
                    os.remove(os.path.join(c.site, "pushraker",
                                           "__main__.py"))
                r = subprocess.run([shell, "-c", command], env=dict(
                    c.env, HOME=c.dir), stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True)
                check(f"a power cut during pip ({' and '.join(gone) or 'half'}"
                      f" gone): the docs' command puts it back ({shell})",
                      r.returncode == 0 and c.there() == ("4.0", True, []),
                      (r.stdout, c.there()))
        r = subprocess.run(["sh", "-c", command], env=dict(
            c.env, HOME=c.dir), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True)
        check("...with nothing to put back: it changes nothing, and says so",
              r.returncode != 0 and "No such file or directory" in r.stdout
              and c.there() == ("4.0", True, []), (r.stdout, c.there()))
    finally:
        shutil.rmtree(c.dir, ignore_errors=True)


if __name__ == "__main__":
    main()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
