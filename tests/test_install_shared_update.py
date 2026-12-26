#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An update with two Moonrakers on one host that share the install
folder: the start of the second is not a restart of the first, and each
takes back its own settings.

  python3 tests/test_install_shared_update.py
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "install"))
import install as inst  # noqa: E402

_failures = 0


def check(name, ok, detail=""):
    global _failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or not detail else f": {detail}"))
    _failures += not ok


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def text(path):
    with open(path) as f:
        return f.read()


def host():
    d = tempfile.mkdtemp(prefix="pushraker-shared-")
    ms = []
    for n in (1, 2):
        data = f"{d}/printer_{n}_data"
        put(f"{data}/config/moonraker.conf", "")
        put(f"{data}/config/pushraker.conf", f"old {n}")
        put(f"{data}/pushraker.secrets", f"old secrets {n}")
        ms.append({"install_dir": f"{d}/i", "data_path": data,
                   "conf": f"{data}/config/moonraker.conf"})
    for lib in ("lib", "lib.new"):
        put(f"{d}/i/{lib}/pushraker/__init__.py", f'__version__ = "{lib}"\n')
        put(f"{d}/i/{lib}/pushraker/component.py",
            "def load_component(config):\n    return object()\n")
    return d, ms


OTHER = """
import sys
sys.path.insert(0, sys.argv[1])
import install
names = install.loader({"install_dir": sys.argv[2], "data_path": sys.argv[3],
                        "conf": sys.argv[3] + "/config/moonraker.conf"})[1]
print(names["settle"](), flush=True)
sys.stdin.read()
"""


class Config:
    def __init__(self, m):
        self.m = m

    def get_server(self):
        return self

    def get_app_args(self):
        return {"data_path": self.m["data_path"],
                "config_file": self.m["conf"]}


def run():
    print("the second Moonraker starts while the first tries the update")
    d, ms = host()
    names = inst.loader(ms[1])[1]
    names["put_state"]("staged\n2.0")
    first = subprocess.Popen(
        [sys.executable, "-c", OTHER, os.path.join(HERE, "..", "install"),
         f"{d}/i", ms[0]["data_path"]], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, universal_newlines=True)
    try:
        check("the first puts it in place",
              first.stdout.readline().strip() == "True")
        check("the second doesn't take it back",
              names["settle"]() is False and names["state"]() == "trying"
              and "lib.new" in text(f"{d}/i/lib/pushraker/__init__.py"),
              (names["state"](), os.listdir(f"{d}/i")))
    finally:
        first.kill()
        first.wait()
    names["settle"]()
    check("the first gone before it was proven: the next start takes it "
          "back", names["state"]() == "failed"
          and '"lib"' in text(f"{d}/i/lib/pushraker/__init__.py"),
          names["state"]())

    print("one component file for both: each Moonraker's own settings")
    d, ms = host()
    names = inst.loader(ms[1])[1]       # (install.py ran for the second)
    names["put_state"]("staged\n2.0")
    # (before a Pushraker installed for this Python)
    sys.path.insert(0, f"{d}/i/lib")
    try:
        names["load_component"](Config(ms[0]))
    finally:
        sys.path.remove(f"{d}/i/lib")
    data = ms[0]["data_path"]
    for path, new in ((f"{data}/config/pushraker.conf", "new 1"),
                      (f"{data}/pushraker.secrets", "new secrets 1")):
        os.rename(path, path + ".before-upgrade")
        put(path, new)
    names["undo"]()
    check("the first Moonraker's update taken back: its settings too",
          text(f"{data}/config/pushraker.conf") == "old 1"
          and text(f"{data}/pushraker.secrets") == "old secrets 1",
          text(f"{data}/config/pushraker.conf"))
    for name in [n for n in sys.modules if n.split(".")[0] == "pushraker"]:
        del sys.modules[name]


if __name__ == "__main__":
    run()
    print("FAILED" if _failures else "ok")
    sys.exit(1 if _failures else 0)
