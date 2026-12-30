#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""install.py (the one-line install over SSH) against a fake /proc: finding
Moonraker in its three layouts, the checks, the wheel. No printer, no
network.

  python3 tests/test_install.py
"""

import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "install")
sys.path.insert(0, ROOT)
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
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


def fake_process(proc, pid, argv, home="/root", cgroup="", cwd="/", **env):
    d = os.path.join(proc, str(pid))
    os.makedirs(d)
    with open(os.path.join(d, "cmdline"), "wb") as f:
        f.write(b"\0".join(a.encode() for a in argv) + b"\0")
    with open(os.path.join(d, "environ"), "wb") as f:
        f.write(("".join(f"{k}={v}\0" for k, v in env.items())
                 + f"HOME={home}\0PATH=/usr/bin\0").encode())
    with open(os.path.join(d, "cgroup"), "w") as f:
        f.write(cgroup)
    os.symlink(cwd, os.path.join(d, "cwd"))


def run_config_edit_tests():
    """What python -m pushraker install / uninstall do to printer.cfg and
    moonraker.conf: never anything that keeps Klipper or Moonraker from
    starting."""
    print("config files")
    sys.path.insert(0, os.path.join(ROOT, "..", "src"))
    from pushraker import __main__ as cli
    with tempfile.TemporaryDirectory() as d:
        cfg = os.path.join(d, "printer.cfg")
        mine = b"[printer]\nkinematics: corexy\n# bed 60\xb0C, \xb4\xf2\xd3\xa1\n" \
            b"[extruder]\nstep_pin: PA1\n"
        with open(cfg, "wb") as f:
            f.write(mine)
        cli.ensure_section(cfg, "include pushraker.cf?",
                           "[include pushraker.cf?]\n", "")
        with open(cfg, "rb") as f:
            got = f.read()
        check("a printer.cfg with bytes that aren't UTF-8: the include "
              "added, everything else kept as it was",
              got == mine + b"\n[include pushraker.cf?]\n", got)
        cli.drop_section(cfg, "include pushraker.cf?", "")
        with open(cfg, "rb") as f:
            got = f.read()
        check("...and taken out again, the rest still as it was",
              got.rstrip(b"\n") == mine.rstrip(b"\n"), got)
        os.chmod(cfg, 0)
        if os.access(cfg, os.R_OK):
            # root reads anything: a folder stands in for "can't be read"
            os.remove(cfg)
            os.mkdir(cfg)
        try:
            cli.ensure_section(cfg, "include x", "[include x]\n", "")
            refused = False
        except OSError:
            refused = True
        check("a printer.cfg that can't be read is never replaced",
              refused and not os.path.exists(cfg + ".tmp"))
        conf = os.path.join(d, "moonraker.conf")
        with open(conf, "w") as f:
            f.write("[server]\nport: 7125\n\n[pushraker]\nharness: creality\n"
                    "\n[authorization]  # who may connect\n"
                    "trusted_clients:\n  10.0.0.0/8\n\n[octoprint_compat]\n")
        cli.drop_section(conf, "pushraker", "")
        with open(conf) as f:
            got = f.read()
        check("[pushraker] removed: the section after it stays, also when "
              "its header has a comment", "[authorization]  # who may connect"
              "\ntrusted_clients:\n  10.0.0.0/8" in got
              and "pushraker" not in got and "[octoprint_compat]" in got, got)
        with open(conf, "w") as f:
            f.write("[server]\n\n[pushraker]  # notifications\nharness: x\n")
        added = cli.ensure_section(conf, "pushraker", "[pushraker]\n", "")
        with open(conf) as f:
            got = f.read()
        check("[pushraker] with a comment after it is seen: never added "
              "twice (Moonraker refuses a section twice)",
              not added and got.count("[pushraker]") == 1, got)
        m = {"components": d, "conf": conf}
        with open(conf, "wb") as f:
            f.write(b"[server]\n# 60\xb0\n[pushraker]\nharness: x\n"
                    b"[authorization] ; mine\ncors_domains:\n  *\n")
        with contextlib.redirect_stdout(io.StringIO()):
            inst.remove_by_hand(m)
        with open(conf, "rb") as f:
            got = f.read()
        check("install.py's own removal: the same (a commented header, "
              "bytes that aren't UTF-8)", got == b"[server]\n# 60\xb0\n"
              b"[authorization] ; mine\ncors_domains:\n  *\n", got)
        # A Creality Hi or K2 ends every print started from Fluidd while
        # printer.cfg includes by a pattern: Pushraker on the printer wrote
        # the plain name, and an install or update put the pattern back
        cfg = os.path.join(d, "hi.cfg")
        hi = "[include gcode_macro.cfg]\n[include box.cfg]\n[printer]\n"
        for name, was, want in (
                ("a Creality's plain include stays at an update",
                 hi + "[include pushraker.cfg]\n",
                 hi + "[include pushraker.cfg]\n"),
                ("a first install on a Creality includes by the plain name",
                 hi, hi + "\n[include pushraker.cfg]\n"),
                ("a Creality's pattern stays (the printer puts it right, at "
                 "rest)", hi + "[include pushraker.cf?]\n",
                 hi + "[include pushraker.cf?]\n"),
                ("another printer's plain include stays",
                 "[printer]\n[include pushraker.cfg]\n",
                 "[printer]\n[include pushraker.cfg]\n"),
                ("another printer's first install includes by the pattern",
                 "[printer]\n", "[printer]\n\n[include pushraker.cf?]\n"),
                ("the include Klipper skipped is replaced",
                 "[printer]\n[include pushraker.cf[g]]\n",
                 "[printer]\n\n[include pushraker.cf?]\n"),
                ("both there on a Creality: the plain one alone stays",
                 hi + "[include pushraker.cf?]\n[include pushraker.cfg]\n",
                 hi + "[include pushraker.cfg]\n")):
            with open(cfg, "w") as f:
                f.write(was)
            wrote = cli.include_macros(cfg, "")
            with open(cfg) as f:
                got = f.read()
            check(f"macros' include: {name}",
                  got == want and wrote == (was != want), got)


def run_memory_tests():
    print("A printer short of memory")

    class Args:
        low_memory = False
    was = inst.read_proc
    try:
        for text, refused in (
                ("MemAvailable:   76800 kB\nSwapFree:  0 kB\n", True),
                ("MemAvailable:   76800 kB\nSwapFree:  65536 kB\n", False),
                ("MemAvailable:  204800 kB\n", False),
                ("MemFree: 100 kB\n", False), ("", False)):
            inst.read_proc = lambda _p, text=text: text
            try:
                inst.enough_memory(Args)
                said = ""
            except inst.Stop as e:
                said = str(e)
            check(f"{text.split() or 'not Linux'}: "
                  f"{'refused' if refused else 'goes on'}",
                  bool(said) is refused and (
                      not refused or "75 MB" in said
                      and "Nothing was changed" in said), said)
        inst.read_proc = lambda _p: "MemAvailable: 76800 kB\n"
        Args.low_memory = True
        inst.enough_memory(Args)
        check("--low-memory: all the same", True)
    finally:
        inst.read_proc = was


def run_install_tests():
    run_config_edit_tests()
    print("install.py")
    src = open(os.path.join(ROOT, "install.py"), encoding="utf-8").read()
    try:
        ast.parse(src, "install.py", feature_version=(3, 7))
        ast.parse(inst.LOADER.replace("@FOLDER@", "'x'").replace(
            "@FILES@", "['x']"), "loader",
                  feature_version=(3, 7))
        ok = True
    except SyntaxError as e:
        ok = e
    check("install.py is Python 3.7 syntax", ok is True, ok)
    check("...and standard library only", not any(
        m in src for m in ("import requests", "import pip")))

    work = tempfile.mkdtemp(prefix="pushraker_inst_")
    proc = os.path.join(work, "proc")
    os.makedirs(proc)
    # The Creality Hi: flat Moonraker in the firmware, procd init script
    fake_process(proc, 3851, [
        "/usr/share/moonraker-env/bin/python",
        "/usr/share/moonraker/moonraker.py", "-c",
        "/usr/share/moonraker/moonraker.conf", "-l",
        "/mnt/UDISK/printer_data/logs/moonraker.log"], home="/mnt/UDISK")
    # Not Moonraker
    fake_process(proc, 4345, ["/usr/share/klippy-env/bin/python",
                              "/usr/share/klipper/klippy/klippy.py", "x"])
    fake_process(proc, 12, ["/usr/bin/python3", "-c", "print(1)"])
    found = inst.moonraker_processes(proc)
    check("finds Moonraker, not Klipper or other Pythons",
          [p for p, _ in found] == [3851], found)
    m = inst.describe(*found[0], proc=proc)
    check("Hi: data path from HOME (no -d), moonraker.conf from -c",
          m["data_path"] == "/mnt/UDISK/printer_data"
          and m["conf"] == "/usr/share/moonraker/moonraker.conf"
          and m["python"] == "/usr/share/moonraker-env/bin/python"
          and m["log"] == "/mnt/UDISK/printer_data/logs/moonraker.log", m)
    check("Hi: components beside moonraker.py (flat layout)",
          inst.components_dir(m) == "/usr/share/moonraker/components")
    init = os.path.join(work, "init.d")
    os.makedirs(init)
    for name in ("klipper", "nginx"):
        open(os.path.join(init, name), "w").close()
    # The Hi's /etc/init.d/moonraker (procd)
    open(os.path.join(init, "moonraker"), "w").write(
        "PROG=/usr/share/moonraker-env/bin/python\n"
        "CONF=/usr/share/moonraker/moonraker.conf\n"
        "procd_set_param command ${PROG} /usr/share/moonraker/moonraker.py "
        "-c ${CONF}\n")
    check("Hi: restarted with its init script (procd)",
          inst.restart_method(m, proc, init) ==
          ("initd", os.path.join(init, "moonraker")))
    other = dict(m, script="/mnt/UDISK/test/moonraker/moonraker.py",
                 conf="/mnt/UDISK/test/printer_data/config/moonraker.conf")
    check("...but not for another Moonraker the script doesn't start "
          "(restarted through its API)",
          inst.restart_method(other, proc, init) == ("api", ""))

    # A Raspberry Pi install: packaged layout, systemd, -d, --configfile=
    proc2 = os.path.join(work, "proc2")
    os.makedirs(proc2)
    fake_process(proc2, 900, [
        "/home/pi/moonraker-env/bin/python",
        "/home/pi/moonraker/moonraker/moonraker.py", "-d",
        "/home/pi/printer_data"], home="/home/pi",
        cgroup="0::/system.slice/moonraker.service\n")
    fake_process(proc2, 901, [
        "/home/pi/moonraker-env/bin/python", "moonraker/server.py",
        "--datapath=/home/pi/printer_2_data",
        "--configfile=/home/pi/printer_2_data/config/moonraker.conf"],
        home="/home/pi", cwd="/home/pi/moonraker")
    found = inst.moonraker_processes(proc2)
    check("two Moonrakers found", [p for p, _ in found] == [900, 901])
    m = inst.describe(*found[0], proc=proc2)
    check("packaged layout: moonraker/components",
          inst.components_dir(m) == "/home/pi/moonraker/moonraker/components"
          and m["conf"] == "/home/pi/printer_data/config/moonraker.conf", m)
    old_which = inst.shutil.which
    inst.shutil.which = lambda name: "/bin/systemctl"
    try:
        check("systemd unit from the process's cgroup",
              inst.restart_method(m, proc2, init) ==
              ("systemd", "moonraker.service"))
    finally:
        inst.shutil.which = old_which
    m = inst.describe(*found[1], proc=proc2)
    check("relative script and --opt=value forms",
          m["script"] == "/home/pi/moonraker/moonraker/server.py"
          and m["data_path"] == "/home/pi/printer_2_data"
          and m["conf"] == "/home/pi/printer_2_data/config/moonraker.conf",
          m)

    # The Update button of 0.5.0b1 and b2: install.py in the folder
    # Pushraker is in, which it doesn't name
    chosen = os.path.join(work, "chosen")
    os.makedirs(chosen)
    saved = inst.components_dir, inst.restart_method, os.getcwd()
    inst.components_dir = lambda m: "/c"
    inst.restart_method = lambda m, proc: ("api", "")
    a = inst.parse(["--version", "0.5.0", "--pid", "900"])
    usual = "/home/pi/pushraker-install"
    try:
        os.chdir(chosen)
        got = [inst.find(a, proc2)["install_dir"]]
        for conf in ("/home/pi/printer_2_data/config/moonraker.conf",
                     "/home/pi/printer_data/config/moonraker.conf"):
            with open(os.path.join(chosen, inst.MARKER), "w") as f:
                json.dump(dict({k: "" for k in inst.RECORDED}, conf=conf), f)
            got.append(inst.find(a, proc2)["install_dir"])
        a.install_dir = "/named"
        got.append(inst.find(a, proc2)["install_dir"])
    finally:
        inst.components_dir, inst.restart_method = saved[:2]
        os.chdir(saved[2])
    check("an update started in this Moonraker's own install folder stays "
          "there; not in another's, nor over --install-dir",
          got == [usual, usual, os.path.realpath(chosen), "/named"], got)

    class A:
        pid = 0
        install_dir = ""
    try:
        inst.find(A(), proc2)
        check("several Moonrakers: refused without --pid", False)
    except inst.Stop as e:
        check("several Moonrakers: refused without --pid",
              "--pid" in str(e))
    # pip-installed Moonraker: python -m moonraker
    proc3 = os.path.join(work, "proc3")
    os.makedirs(proc3)
    fake_process(proc3, 77, ["/opt/venv/bin/python3", "-m", "moonraker"],
                 home="/home/u")
    found = inst.moonraker_processes(proc3)
    m = inst.describe(*found[0], proc=proc3)
    check("python -m moonraker: components of the installed package",
          inst.components_dir(m, run=lambda py, code:
                              "/opt/venv/lib/python3.11/site-packages/"
                              "moonraker\n")
          == "/opt/venv/lib/python3.11/site-packages/moonraker/components"
          and m["data_path"] == "/home/u/printer_data")

    # ...as Moonraker's own installer sets it up (scripts/
    # install-moonraker.sh): everything else in the environment
    src = os.path.join(work, "moonraker-src")
    os.makedirs(os.path.join(src, "moonraker"))
    open(os.path.join(src, "moonraker", "__init__.py"), "w").close()
    for name, env, want in (
            ("one", {}, ("/home/u/printer_data",
                         "/home/u/printer_data/config/moonraker.conf",
                         "/home/u/printer_data/logs/moonraker.log")),
            ("a second one, by MOONRAKER_DATA_PATH",
             {"MOONRAKER_DATA_PATH": "/home/u/printer_1_data"},
             ("/home/u/printer_1_data",
              "/home/u/printer_1_data/config/moonraker.conf",
              "/home/u/printer_1_data/logs/moonraker.log")),
            ("its config and log by name",
             {"MOONRAKER_CONFIG_PATH": "/etc/m.conf",
              "MOONRAKER_LOG_PATH": "/var/log/m.log"},
             ("/home/u/printer_data", "/etc/m.conf", "/var/log/m.log"))):
        proc4 = tempfile.mkdtemp(dir=work)
        fake_process(proc4, 78, [sys.executable, "-m", "moonraker"],
                     home="/home/u", PYTHONPATH=src, **env)
        m = inst.describe(*inst.moonraker_processes(proc4)[0], proc=proc4)
        try:
            got = inst.components_dir(m)
        except inst.Stop as e:
            got = str(e)
        check(f"Moonraker's own installer, {name}: found, with its own "
              "files", got == os.path.join(src, "moonraker", "components")
              and (m["data_path"], m["conf"], m["log"]) == want, (got, m))

    # The floor, worded exactly
    m = {"python": "/x/python"}
    hi = {"python": [3, 9, 12], "jinja2": {"version": "3.1.2"},
          "certifi": None,
          "PIL": {"version": "8.2.0"}}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        problems = inst.check_python(m, hi)
    check("the Hi's packages pass, no warning", problems == []
          and not out.getvalue(), (problems, out.getvalue()))
    old = dict(hi, python=[3, 6, 9], jinja2={"version": "2.11.0"},
               PIL=None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        problems = inst.check_python(m, old)
    text = "\n".join(problems)
    check("refusals say exactly what is missing",
          "Python 3.6.9" in text and "jinja2 2.11.0" in text
          and "3.0 or newer" in text
          and len(problems) == 2, problems)
    check("no Pillow: a warning, not a refusal",
          "Pillow" in out.getvalue())
    for has, said in ((True, False), (False, True)):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            problems = inst.check_python(m, dict(hi, certificates=has))
        check(f"a list of certificates: {has}", not problems and (
            "no list of certificates" in out.getvalue()) is said,
              (problems, out.getvalue()))

    # The wheel
    meta = {"urls": [
        {"packagetype": "sdist", "filename": "pushraker-1.0.tar.gz",
         "url": "u0", "digests": {"sha256": "a"}},
        {"packagetype": "bdist_wheel",
         "filename": "pushraker-1.0-py3-none-any.whl", "url": "u1",
         "digests": {"sha256": "b"}}]}
    check("PyPI: the pure-Python wheel and its sha256",
          inst.pick_wheel(meta) == ("u1", "b",
                                    "pushraker-1.0-py3-none-any.whl"))
    whl = os.path.join(work, "pushraker-1.0-py3-none-any.whl")
    with zipfile.ZipFile(whl, "w") as z:
        z.writestr("pushraker/__init__.py", '__version__ = "1.0"\n')
        for f in ("__main__.py", "compat.py"):
            z.writestr(f"pushraker/{f}", "")
        z.writestr("pushraker/component.py", "load_component = None\n")
        z.writestr("pushraker-1.0.dist-info/METADATA", "Name: pushraker\n")
    lib = os.path.join(work, "pr", "lib.new")
    os.makedirs(lib)
    open(os.path.join(lib, "stale.txt"), "w").close()
    v = inst.unpack(whl, lib)
    check("unpacked whole, nothing left of what was in the folder",
          v == "1.0" and os.path.isfile(os.path.join(
              lib, "pushraker", "component.py"))
          and not os.path.exists(os.path.join(lib, "stale.txt")))
    bad = os.path.join(work, "bad.whl")
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../evil.py", "")
    try:
        inst.unpack(bad, lib)
        check("a wheel with ../ paths is refused", False)
    except inst.Stop:
        check("a wheel with ../ paths is refused", not os.path.exists(
            os.path.join(os.path.dirname(lib), "evil.py")))
    old = os.path.join(work, "old.whl")
    with zipfile.ZipFile(old, "w") as z:
        z.writestr("pushraker/__init__.py", '__version__ = "0.3.7.1"\n')
        z.writestr("pushraker/component.py", "")
    try:
        inst.unpack(old, lib)
        check("a pushraker without compat.py (too old) is refused", False)
    except inst.Stop as e:
        check("a pushraker without compat.py (too old) is refused",
              "too old" in str(e) and not os.path.exists(lib))

    # Uninstall without the package: the component file and the section
    comps = os.path.join(work, "components")
    os.makedirs(comps)
    open(os.path.join(comps, "pushraker.py"), "w").write(
        "# pushraker shim\n")
    conf = os.path.join(work, "moonraker.conf")
    open(conf, "w").write("[server]\nport: 7125\n\n[pushraker]\nname: Hi\n"
                          "\n[history]\n")
    with contextlib.redirect_stdout(io.StringIO()):
        inst.remove_by_hand({"components": comps, "conf": conf})
    check("uninstall by hand: component file and section gone, backup kept",
          not os.path.exists(os.path.join(comps, "pushraker.py"))
          and open(conf).read() == "[server]\nport: 7125\n\n[history]\n"
          and "[pushraker]" in open(conf + inst.BACKUP).read(),
          repr(open(conf).read()))

    # The floor on a real tree: a Moonraker without job_state
    comps2 = os.path.join(work, "old_moonraker", "components")
    os.makedirs(comps2)
    conf2 = os.path.join(work, "old_moonraker", "moonraker.conf")
    open(conf2, "w").write("[server]\n")
    try:
        inst.check_floor({"components": comps2, "conf": conf2,
                          "python": sys.executable,
                          "lib": os.path.join(work, "x", "lib")})
        check("no job_state component: refused", False)
    except inst.Stop as e:
        check("no job_state component: refused, saying what is missing",
              "job_state" in str(e) and "November 2021" in str(e)
              and "issues" in str(e), str(e))

    # Never a folder install.py didn't make
    clone = os.path.join(work, "home", "pushraker")
    os.makedirs(os.path.join(clone, ".git"))
    try:
        inst.claim_dir(clone)
        check("an existing folder without the marker is refused", False)
    except inst.Stop as e:
        check("an existing folder without the marker is refused",
              inst.MARKER in str(e) and os.path.isdir(clone))
    inst.claim_dir(os.path.join(work, "home", "new"))     # absent: fine
    with contextlib.redirect_stdout(io.StringIO()):
        inst.remove_install_dir({"install_dir": clone})
    check("...and never deleted", os.path.isdir(os.path.join(clone, ".git")))

    # Uninstall with Moonraker not running: from the marker
    idir = os.path.join(work, "UDISK", inst.DEFAULT_DIR)
    os.makedirs(os.path.join(idir, "lib"))
    comps3 = os.path.join(work, "UDISK", "moonraker", "components")
    os.makedirs(comps3)
    shim = os.path.join(comps3, "pushraker.py")
    open(shim, "w").write("# pushraker shim\n")
    conf3 = os.path.join(work, "UDISK", "moonraker", "moonraker.conf")
    open(conf3, "w").write("[server]\n\n[pushraker]\nname: Hi\n")
    m = {"python": sys.executable, "components": comps3, "conf": conf3,
         "data_path": os.path.join(work, "UDISK", "printer_data"),
         "log": "/nonexistent.log", "port": 7125,
         "restart": ("api", ""), "install_dir": idir,
         "lib": os.path.join(idir, "lib")}
    inst.write_marker(m, "1.0")
    check("the marker records the paths", inst.read_marker(idir)["conf"]
          == conf3 and inst.read_marker(idir)["restart"] == ("api", ""))
    empty = os.path.join(work, "proc_empty")
    os.makedirs(empty)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--uninstall", "--install-dir", idir], proc=empty)
    check("Moonraker down: --uninstall works from the recorded paths",
          rc == 0 and not os.path.exists(shim)
          and "[pushraker]" not in open(conf3).read()
          and not os.path.exists(idir)
          and "Start Moonraker yourself" in out.getvalue(), out.getvalue())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--install-dir", idir], proc=empty)
    check("Moonraker down: install refuses", rc == 1
          and "No running Moonraker" in out.getvalue())

    # --uninstall with another Moonraker running than the one recorded
    # (the Hi with its own Moonraker up, a second one down): never touch it
    idir2 = os.path.join(work, "UDISK2", inst.DEFAULT_DIR)
    os.makedirs(os.path.join(idir2, "lib"))
    comps4 = os.path.join(work, "UDISK2", "moonraker", "components")
    os.makedirs(comps4)
    open(os.path.join(comps4, "pushraker.py"), "w").write("# pushraker\n")
    conf4 = os.path.join(work, "UDISK2", "moonraker.conf")
    open(conf4, "w").write("[server]\n\n[pushraker]\n")
    inst.write_marker(dict(m, components=comps4, conf=conf4,
                           install_dir=idir2,
                           lib=os.path.join(idir2, "lib")), "1.0")
    restarted = []
    real_restart = inst.restart
    inst.restart = lambda *a_: restarted.append(a_)
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = inst.main(["--uninstall", "--install-dir", idir2], proc=proc)
    finally:
        inst.restart = real_restart
    check("another Moonraker running: uninstall from the record, the "
          "running one never restarted",
          rc == 0 and not restarted and "[pushraker]" not in
          open(conf4).read() and not os.path.exists(idir2), out.getvalue())
    hi_live = inst.describe(*inst.moonraker_processes(proc)[0], proc=proc)
    hi_live.update(components=comps4, install_dir=idir2,
                   lib=os.path.join(idir2, "lib"))
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = inst.uninstall(type("A", (), {"no_restart": False,
                                           "purge": False})(), hi_live)
    check("nothing installed in a Moonraker: nothing done, no restart",
          rc == 0 and "nothing restarted" in out.getvalue(), out.getvalue())

    # A first install that fails (a bad wheel), then one that works: the
    # folder is install.py's from the start
    idir5 = os.path.join(work, "UDISK5", inst.DEFAULT_DIR)
    comps5 = os.path.join(work, "UDISK5", "moonraker", "components")
    os.makedirs(comps5)
    open(os.path.join(comps5, "job_state.py"), "w").close()
    conf5 = os.path.join(work, "UDISK5", "moonraker.conf")
    open(conf5, "w").write("[server]\n")
    m5 = {"python": sys.executable, "components": comps5, "conf": conf5,
          "data_path": os.path.join(work, "UDISK5", "printer_data"),
          "log": "/nonexistent.log", "port": 7125, "restart": ("api", ""),
          "install_dir": idir5, "lib": os.path.join(idir5, "lib"), "pid": 1}

    class A5:
        wheel = bad
        no_restart = True
        version = ""
        name = ""
        klipper = False
    real_floor = inst.check_floor
    inst.check_floor = lambda m_: {"python": [3, 9, 12]}
    try:
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                inst.install(A5(), m5)
            check("a failing first install fails", False)
        except inst.Stop:
            check("a failing first install leaves its folder marked",
                  inst.read_marker(idir5) is not None
                  and inst.read_marker(idir5)["version"] == "?")
        A5.wheel = whl
        real_cli = inst.run_cli
        inst.run_cli = lambda *a_: None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = inst.install(A5(), m5)
        finally:
            inst.run_cli = real_cli
        check("...and the next run takes it and records the version",
              rc == 0 and inst.read_marker(idir5)["version"] == "1.0")
    finally:
        inst.check_floor = real_floor

    # The health check: Klipper only required when it was connected before
    answers = [{"components": ["pushraker"], "klippy_connected": False}]
    real_api, real_sleep, real_wait = inst.api, inst.time.sleep, \
        inst.HEALTHY_WAIT
    inst.api = lambda *a, **k: answers[0]
    inst.time.sleep = lambda *_: None
    inst.HEALTHY_WAIT = 0.2
    try:
        ok_down, _ = inst.wait_healthy(7125, True, need_klippy=False)
        ok_need, _ = inst.wait_healthy(7125, True, need_klippy=True)
        answers[0] = {"components": [], "failed_components": ["pushraker"],
                      "klippy_connected": True}
        ok_failed, _ = inst.wait_healthy(7125, True, need_klippy=False)
    finally:
        inst.api, inst.time.sleep = real_api, real_sleep
        inst.HEALTHY_WAIT = real_wait
    check("Klipper down before and after: a loaded pushraker is fine",
          ok_down and not ok_need)
    check("pushraker among failed components: not fine", not ok_failed)

    # Zmod's scripts ask for a reboot at their end: not while printing
    for name in ("install", "uninstall"):
        with open(os.path.join(ROOT, "plugin", "zmod", name + ".sh"),
                  encoding="utf-8") as f:
            text = f.read()
        end = text[text.index("# Not while printing"):]
        asks = {}
        for state, answer in (("printing", "echo printing"),
                              ("paused", "echo paused"),
                              ("standby", "echo standby"),
                              ("complete", "echo complete"),
                              ("something new", "echo purging"),
                              ("no answer", "exit 1")):
            py = os.path.join(work, "py")
            with open(py, "w") as f:
                f.write("#!/bin/sh\n" + answer + "\n")
            os.chmod(py, 0o755)
            ask = os.path.join(work, "printer")
            if os.path.exists(ask):
                os.remove(ask)
            r = subprocess.run(
                ["sh", "-eu", "-c", "NAME=pushraker\nPY=" + py + "\n"
                 + end.replace("/tmp/printer", ask).replace(
                     "PY=/root/moonraker-env/bin/python3\n", "").replace(
                     '[ -x "$PY" ] || PY=python3\n', "")],
                capture_output=True, universal_newlines=True)
            asks[state] = (r.returncode, os.path.exists(ask))
        check(f"Zmod, {name}.sh: a reboot asked for only when it's known "
              "that nothing prints",
              asks == {"printing": (0, False), "paused": (0, False),
                       "standby": (0, True), "complete": (0, True),
                       "something new": (0, False),
                       "no answer": (0, False)}, asks)

    # With the macros (--klipper): Klipper restarted to load them, and the
    # settings page's short address printed when it answers
    calls = []
    saved = {k: getattr(inst, k) for k in (
        "run_cli", "restart", "wait_healthy", "klippy_connected", "api",
        "page_answers", "check_floor", "installed_in", "take_out")}
    inst.run_cli = lambda *a_: None
    inst.restart = lambda *a_: None
    inst.wait_healthy = lambda *a_, **k_: (True, {})
    inst.klippy_connected = lambda port: True
    # (what the printer does as it is asked, one after the other)
    doing = ["standby"]

    def answer(port, path, method="GET", timeout=10.):
        calls.append((path, method))
        if path == "/server/info":
            return {"klippy_state": "ready", "klippy_connected": True}
        if "print_stats" in path:
            state = doing.pop(0) if len(doing) > 1 else doing[0]
            return {"status": {"print_stats": {"state": state},
                               "idle_timeout": {"state": "Idle"}}}
        return {}
    inst.api = answer
    restarts = []
    inst.restart = lambda *a_: restarts.append(1)
    inst.page_answers = lambda port, path: path == inst.PAGE_SHORT
    inst.check_floor = lambda m_: {"python": [3, 9, 12]}

    class A6(A5):
        no_restart = False
        klipper = True
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = inst.install(A6(), m5)
        text, first = out.getvalue(), list(calls)

        def again(states, what=inst.install):
            """what() run while the printer does states: what it said, how
            often it restarted Moonraker, whether Klipper."""
            doing[:] = states
            calls.clear(), restarts.clear()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(out):
                code = what(A6(), m5)
            return (code, out.getvalue(), len(restarts),
                    ("/printer/restart", "POST") in calls)
        # Idle when asked first, a print started during the download
        got = again(["standby", "printing"])
        check("a print started while it installed: neither Moonraker nor "
              "Klipper is restarted, and it says so", got[0] == 0
              and got[2:] == (0, False) and "when the print is over"
              in got[1], got)
        # ...and one started while Moonraker restarted
        got = again(["standby", "standby", "printing"])
        check("a print started while Moonraker restarted: Klipper is left "
              "alone", got[0] == 0 and got[2:] == (1, False)
              and "Klipper wasn't restarted" in got[1], got)
        # Taking it out: the files stay while the old Moonraker runs them
        inst.installed_in = lambda m_: True
        inst.take_out = lambda *a_: None
        got = again(["standby", "printing"], inst.uninstall)
        check("uninstall, a print started: Moonraker isn't restarted, its "
              "code stays for now", got[0] == 0 and got[2] == 0
              and os.path.isdir(m5["install_dir"]), got)
    finally:
        for k, v in saved.items():
            setattr(inst, k, v)
    check("with the macros: Klipper restarted to load them",
          rc == 0 and ("/printer/restart", "POST") in first
          and "Klipper restarted" in text, (first, text))
    check("the settings page's short address printed",
          ":7125/pushraker\n" in text, text)
    return _failures


if __name__ == "__main__":
    run_memory_tests()
    run_install_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
