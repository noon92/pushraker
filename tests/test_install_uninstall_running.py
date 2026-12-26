#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""install.py --uninstall --no-restart (what it suggests during a print):
Pushraker's code is never deleted under the Moonraker that still runs it.

  python3 tests/test_install_uninstall_running.py
"""

import contextlib
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "install"))
import install as inst  # noqa: E402

_failures = 0


def check(name, ok, detail=""):
    global _failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or not detail else f": {detail}"))
    _failures += not ok


def run():
    work = tempfile.mkdtemp(prefix="pushraker-uninst-")
    idir = os.path.join(work, inst.DEFAULT_DIR)
    comps = os.path.join(work, "components")
    os.makedirs(os.path.join(idir, "lib", "pushraker"))
    os.makedirs(comps)
    conf = os.path.join(work, "moonraker.conf")
    m = {"python": sys.executable, "components": comps, "conf": conf,
         "data_path": os.path.join(work, "printer_data"), "log": "/no.log",
         "port": 1, "restart": ("api", ""), "install_dir": idir,
         "lib": os.path.join(idir, "lib"), "pid": 1}
    inst.write_marker(m, "1.0")
    loaded = [True]
    saved = inst.pushraker_loaded, inst.restart
    inst.pushraker_loaded = lambda port: loaded[0]
    inst.restart = lambda *a: loaded.__setitem__(0, False)

    def uninstall(no_restart=True):
        a = type("A", (), {"no_restart": no_restart, "purge": False,
                           "name": "", "klipper": False})()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = inst.uninstall(a, m)
        return rc, out.getvalue()
    try:
        open(os.path.join(comps, "pushraker.py"), "w").write("# pushraker\n")
        open(conf, "w").write("[server]\n\n[pushraker]\n")
        rc, said = uninstall()
        check("--no-restart: taken out of Moonraker, the code it still "
              "runs left in place",
              rc == 0 and "[pushraker]" not in open(conf).read()
              and os.path.isdir(m["lib"]) and "still runs" in said, said)
        rc, said = uninstall()
        check("run again before the restart: still left",
              rc == 0 and os.path.isdir(m["lib"]), said)
        loaded[0] = False
        rc, said = uninstall()
        check("run again after the restart: removed",
              rc == 0 and not os.path.exists(idir), said)
    finally:
        inst.pushraker_loaded, inst.restart = saved
    return _failures


if __name__ == "__main__":
    run()
    print(f"\n{_failures} failed")
    sys.exit(1 if _failures else 0)
