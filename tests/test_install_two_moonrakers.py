#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""install.py --uninstall with two Moonrakers on one host that share a
Moonraker checkout (one components folder) and so one install folder:
taking Pushraker out of one leaves the other's component file and code.

  python3 tests/test_install_two_moonrakers.py
"""

import contextlib
import io
import json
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


def host(both_recorded=True):
    """Two running Moonrakers (pids 900, 901) from one checkout, with
    Pushraker in both."""
    work = tempfile.mkdtemp(prefix="pushraker-two-")
    proc = os.path.join(work, "proc")
    comps = os.path.join(work, "moonraker", "moonraker", "components")
    os.makedirs(comps)
    shim = os.path.join(comps, "pushraker.py")
    with open(shim, "w") as f:
        f.write("# pushraker\n")
    confs = []
    for pid, n in ((900, 1), (901, 2)):
        data = os.path.join(work, f"printer_{n}_data")
        os.makedirs(os.path.join(data, "config"))
        confs.append(os.path.join(data, "config", "moonraker.conf"))
        with open(confs[-1], "w") as f:
            f.write("[server]\nport: 7125\n\n[pushraker]\n")
        d = os.path.join(proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"\0".join(x.encode() for x in [
                "/usr/bin/python3",
                os.path.join(work, "moonraker", "moonraker", "moonraker.py"),
                "-d", data]))
        with open(os.path.join(d, "environ"), "wb") as f:
            f.write(b"HOME=" + work.encode() + b"\0")
    idir = os.path.join(work, inst.DEFAULT_DIR)
    os.makedirs(os.path.join(idir, "lib"))
    for pid in (900, 901) if both_recorded else (901,):
        m = inst.find(inst.parse(["--pid", str(pid)]), proc)
        inst.write_marker(m, "1.0")
    return work, proc, shim, confs, idir


def uninstall(proc, pid):
    a = inst.parse(["--uninstall", "--pid", str(pid)])
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = inst.choose_uninstall(a, proc)
    return rc, out.getvalue()


def run():
    saved = {k: getattr(inst, k) for k in (
        "SEARCH", "restart_method", "pushraker_loaded", "restart",
        "klippy_connected", "printing_state", "wait_healthy", "sys")}
    inst.restart_method = lambda m, proc="/proc": ("api", "")
    inst.pushraker_loaded = lambda port: False
    inst.restart = lambda *a: None
    inst.klippy_connected = lambda port: False
    inst.printing_state = lambda port: "standby"
    inst.wait_healthy = lambda *a, **k: (True, "")
    try:
        work, proc, shim, confs, idir = host()
        inst.SEARCH = (work,)
        rec = json.load(open(inst.marker(idir)))
        check("the marker records both Moonrakers",
              rec["conf"] == confs[1]
              and [r["conf"] for r in rec.get("also", [])] == [confs[0]],
              str(rec))
        rc, said = uninstall(proc, 900)
        check("out of the first Moonraker's moonraker.conf",
              rc == 0 and not inst.has_section(confs[0]), said)
        check("the second one's is untouched", inst.has_section(confs[1]))
        check("the component file both load stays", os.path.isfile(shim),
              said)
        check("Pushraker's code stays", os.path.isdir(
            os.path.join(idir, "lib")), said)
        check("and it says so, with the other moonraker.conf",
              "Kept" in said and confs[1] in said, said)
        rec = json.load(open(inst.marker(idir)))
        check("the marker is the second one's alone",
              rec["conf"] == confs[1] and "also" not in rec, str(rec))
        rc, said = uninstall(proc, 900)
        check("again on the first: nothing to take out, nothing removed",
              rc == 0 and "nothing to take out" in said
              and os.path.isfile(shim) and os.path.isdir(idir), said)
        rc, said = uninstall(proc, 901)
        check("out of the last one: component file and folder go",
              rc == 0 and not os.path.exists(shim)
              and not os.path.exists(idir)
              and not inst.has_section(confs[1]), said)

        # The one recorded first is taken out first
        work, proc, shim, confs, idir = host()
        inst.SEARCH = (work,)
        rc, said = uninstall(proc, 901)
        rec = json.load(open(inst.marker(idir)))
        check("the recorded one first: the marker becomes the other's",
              rc == 0 and os.path.isfile(shim) and rec["conf"] == confs[0]
              and "also" not in rec and not inst.has_section(confs[1])
              and inst.has_section(confs[0]), said + str(rec))

        # A marker from before (it knows the last install only)
        work, proc, shim, confs, idir = host(both_recorded=False)
        inst.SEARCH = (work,)
        rc, said = uninstall(proc, 900)
        check("an older marker: the other running Moonraker is seen",
              rc == 0 and os.path.isfile(shim) and os.path.isdir(idir)
              and not inst.has_section(confs[0]), said)

        # Installed for the second, which doesn't come back with it: taken
        # out of that one only
        work, proc, shim, confs, idir = host()
        a = inst.parse(["--pid", "901"])
        m = inst.find(a, proc)
        keep = {k: getattr(inst, k) for k in (
            "check_floor", "prepare", "back_to_before", "restart_idle")}
        inst.check_floor = lambda m: {"python": [3, 11]}
        inst.prepare = lambda *a: ("2.0", True)
        inst.back_to_before = lambda *a: None
        inst.restart_idle = lambda *a, **k: True
        inst.wait_healthy = lambda *a, **k: (False, None)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                inst.install(a, m)
            said = "no Stop"
        except inst.Stop as e:
            said = str(e)
        for k, v in keep.items():
            setattr(inst, k, v)
        inst.wait_healthy = lambda *a, **k: (True, "")
        check("an install that fails on one leaves the other's file",
              "removed again" in said and os.path.isfile(shim)
              and inst.has_section(confs[0])
              and not inst.has_section(confs[1]), said + out.getvalue())

        # One Moonraker: as before
        work, proc, shim, confs, idir = host(both_recorded=False)
        inst.SEARCH = (work,)
        import shutil
        shutil.rmtree(os.path.join(proc, "900"))
        with open(confs[0], "w") as f:
            f.write("[server]\n")
        rec = json.load(open(inst.marker(idir)))
        check("one Moonraker: the marker as it was", "also" not in rec)
        rc, said = uninstall(proc, 901)
        check("one Moonraker: everything goes",
              rc == 0 and not os.path.exists(shim)
              and not os.path.exists(idir) and "Kept" not in said, said)
    finally:
        for k, v in saved.items():
            setattr(inst, k, v)
    return _failures


if __name__ == "__main__":
    sys.exit(1 if run() else 0)
