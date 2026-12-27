#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Every file Pushraker puts on a printer says how to remove Pushraker by
hand. Here those steps are done, as written, on a printer that has
everything: afterwards nothing of Pushraker is left, and Klipper starts.

  python3 tests/test_remove_by_hand.py
"""

import asyncio
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "install"))
import install  # noqa: E402
import test_wrappers as W  # noqa: E402
from pushraker import __main__ as cli  # noqa: E402
from pushraker import bootguard, macros, settings, sidebar, webpage  # noqa: E402

FAILED = []
GUIDE = "docs/guide.md#removing-by-hand"


def check(name, ok, got=None):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (
        "" if ok else f"  ({got})"))
    if not ok:
        FAILED.append(name)


MINE = ("[printer]\nkinematics: corexy\n\n[gcode_macro PRINT_END]\ngcode:\n"
        "    PARK\n\n[gcode_macro CANCEL_PRINT]\n"
        "rename_existing: BASE_CANCEL\ngcode:\n    BASE_CANCEL\n")
SAVED = macros.SAVE_CONFIG + "\n#*# [bltouch]\n#*# z_offset = 1.2\n"


def without(text):
    """Step 3: the two include lines and the comments right above them."""
    lines = text.split("\n")
    while True:
        at = next((i for i, ln in enumerate(lines) if ln.startswith(
            ("[include pushraker.c", "[include pushraker_wrap.c"))), None)
        if at is None:
            return "\n".join(lines)
        first = at
        while first and lines[first - 1].startswith("#"):
            first -= 1
        del lines[first:at + 1]


async def test_macros(plain):
    print("The macros" + (", a printer that needs plain names"
                          if plain else ""))
    p = W.Printer(**{"printer.cfg": MINE + "\n" + SAVED})
    p.plain_include = plain
    await macros.install(p)
    top = p.files["pushraker.cfg"]
    top = top.decode() if isinstance(top, bytes) else top
    check("pushraker.cfg says how, before its first section",
          "To remove Pushraker from this printer" in top.split("\n[")[0]
          and GUIDE in top and all(name in top for name in p.files
                                   if name != "printer.cfg"
                                   and "printer.cfg." not in name),
          list(p.files))
    wrap = p.files[macros.WRAP_FILE]
    wrap = wrap.decode() if isinstance(wrap, bytes) else wrap
    check("the wrappers' file says how", "To remove them" in wrap)
    cfg = p.files["printer.cfg"].decode()
    check("...and both lines in printer.cfg point there",
          cfg.count("the top of pushraker.cfg says how") == 2, cfg)
    p.files["printer.cfg"] = without(cfg).encode()
    left = p.files["printer.cfg"].decode()
    check("the lines deleted: printer.cfg is what it was", re.sub(
        r"\n+", "\n", left) == re.sub(r"\n+", "\n", MINE + "\n" + SAVED)
        and "ushraker" not in left, left)
    for name in list(p.files):
        if name.startswith(("pushraker", "printer.cfg.pushraker-")):
            del p.files[name]
    check("the files deleted: nothing is left", list(p.files) == [
        "printer.cfg"], list(p.files))
    p.start()
    check("Klipper starts, and PRINT_END is the printer's own",
          p.klipper is not None and p.ends() is not None, p.error)
    # Taken off with the button first: its stand-ins say it as well
    p = W.Printer(**{"printer.cfg": MINE + "\n" + SAVED})
    p.plain_include = plain
    await macros.install(p)
    await macros.remove(p)
    text = p.files["pushraker.cfg"]
    text = text.decode() if isinstance(text, bytes) else text
    check("Remove macros' stand-ins say how to remove them as well",
          GUIDE in text and macros.is_stub(text)
          and "ushraker" not in without(p.files["printer.cfg"].decode()))


def test_installed():
    print("Pushraker on the printer")
    with tempfile.TemporaryDirectory() as home:
        moon = os.path.join(home, "moonraker")
        os.makedirs(os.path.join(moon, "moonraker", "components"))
        data = os.path.join(home, "printer_data")
        config = os.path.join(data, "config")
        nginx = os.path.join(home, "nginx")
        for d in (config, os.path.join(data, "logs"), nginx):
            os.makedirs(d)
        conf = os.path.join(config, "moonraker.conf")
        before = "[server]\nport: 7125\n\n[history]\n"
        for name, text in (("moonraker.conf", before),
                           ("printer.cfg", MINE)):
            with open(os.path.join(config, name), "w") as f:
                f.write(text)
        args = ["--moonraker-dir", moon, "--data-dir", data,
                "--backup", ".bak-pushraker", "--no-klipper"]
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["install", *args])
        store = settings.Store(config, data, name="X")
        # What it writes while it runs
        for path in (store.settings_path, store.secrets_path,
                     store.settings_path + ".before-upgrade",
                     os.path.join(data, webpage.RECORD),
                     os.path.join(data, "logs", "pushraker.log.1"),
                     os.path.join(data, "pushraker", "history", "x.json")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a") as f:
                f.write("pushraker\n")
        page = os.path.join(nginx, webpage.SERVER_FILE)
        with open(page, "w") as f:
            f.write(webpage.server_text(8080))
        check("the page's own nginx file says how, and is still known as "
              "Pushraker's", webpage.ours(page)
              and "remove it by hand" in open(page).read())
        with open(conf) as f:
            text = f.read()
        shim = os.path.join(moon, "moonraker", "components", "pushraker.py")
        check("[pushraker] in moonraker.conf says how, and Moonraker's file "
              "says where", "To remove Pushraker from this printer" in text
              and GUIDE in text
              and "To remove Pushraker" in open(shim).read(), text)
        check("pushraker.conf says where", "To remove Pushraker" in "\n".join(
            settings.section_lines(settings.defaults("U1"))))
        # The steps
        out, skip = [], False
        for line in text.split("\n"):
            if line.startswith("["):
                skip = line.startswith("[pushraker]")
            if not skip:
                out.append(line)
        with open(conf, "w") as f:
            f.write("\n".join(out))
        os.remove(shim)
        for folder in (config, data, os.path.join(data, "logs")):
            for name in os.listdir(folder):
                p = os.path.join(folder, name)
                if name.startswith("pushraker") or \
                        folder == config and name.endswith(".bak-pushraker"):
                    shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        os.remove(page)
        left = []
        for folder, dirs, names in os.walk(home):
            for name in dirs + names:
                p = os.path.join(folder, name)
                if "pushraker" in name or os.path.isfile(p) and \
                        "ushraker" in open(p, errors="replace").read():
                    left.append(p)
        check("the steps done: nothing is left", not left, left)
        check("moonraker.conf is what it was",
              open(conf).read().strip() == before.strip(), open(conf).read())


def test_in_order():
    print("The steps in moonraker.conf, in their order, as on a Creality Hi")
    # (its moonraker.conf isn't in printer_data; Pushraker runs until
    # Moonraker is restarted, and writes that it was stopped)
    with tempfile.TemporaryDirectory() as home:
        moon, data = f"{home}/share/moonraker", f"{home}/printer_data"
        for d in (f"{moon}/components", f"{data}/config", f"{data}/logs"):
            os.makedirs(d)
        conf = f"{moon}/moonraker.conf"
        with open(conf, "w") as f:
            f.write("[server]\nport: 7125\n")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["install", "--moonraker-dir", moon, "--data-dir", data,
                      "--moonraker-conf", conf, "--no-klipper",
                      "--backup", ".bak-pushraker"])
        guard = bootguard.BootGuard(data)
        guard.starting()
        for path in (f"{data}/config/pushraker.conf",
                     f"{data}/pushraker.secrets",
                     f"{data}/logs/pushraker.log"):
            with open(path, "w") as f:
                f.write("pushraker\n")
        with open(conf) as f:
            said = f.read()
        steps = re.findall(r"^#   \d\. (.*?)(?=^#   \d\.|^# More)", said,
                           re.S | re.M)

        def wipe(folder):
            for name in os.listdir(folder):
                p = os.path.join(folder, name)
                if name.startswith("pushraker") or \
                        name.endswith(".bak-pushraker"):
                    shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        for step in steps:
            step = " ".join(step.replace("#", " ").split())
            if "Delete this section" in step:
                with open(conf, "w") as f:
                    f.write(said.split("[pushraker]")[0])
            if "Delete pushraker.py" in step:
                os.remove(f"{moon}/components/pushraker.py")
            if "Restart Moonraker" in step:
                guard.stopped()
            if "Beside this file" in step:
                wipe(moon)
                if "the folder config of printer_data" in step:
                    wipe(f"{data}/config")
            if "the folder logs" in step or "its folder logs" in step:
                wipe(data)
                wipe(f"{data}/logs")
        left = [os.path.join(t, n) for t, ds, ns in os.walk(home)
                for n in ds + ns if "pushraker" in n]
        check("nothing is left", len(steps) == 8 and not left, left)


def test_upgraded():
    print("An upgrade: [pushraker] is as an older version wrote it")
    with tempfile.TemporaryDirectory() as home:
        comps = f"{home}/moonraker/moonraker/components"
        config = f"{home}/printer_data/config"
        for d in (comps, config):
            os.makedirs(d)
        with open(f"{config}/moonraker.conf", "w") as f:
            f.write("[pushraker]\nname: U1\n")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["install", "--moonraker-dir", f"{home}/moonraker",
                      "--data-dir", f"{home}/printer_data", "--no-klipper"])
        with open(f"{comps}/pushraker.py") as f:
            shim = f.read()
        for what, text in (
                ("Moonraker's file", shim),
                ("install.py's", install.LOADER),
                ("pushraker.conf", "\n".join(
                    settings.section_lines(settings.defaults("U1")))),
                ("the page's nginx file", webpage.server_text(81))):
            check(f"{what} gives the guide's address, not a section that "
                  "says nothing", GUIDE in text, text[:400])


def test_older_section():
    print("A section from before 0.5.0b3 gets the steps at an update")
    old = ("[server]\nport: 7125\n\n[pushraker]\n" + cli.OURS
           + "\nname: Martha # 2\nharness: x\n\n[authorization]\n# mine\n")
    for end in ("\n", "\r\n"):
        with tempfile.TemporaryDirectory() as home:
            conf = f"{home}/moonraker.conf"
            with open(conf, "w", newline="") as f:
                f.write(old.replace("\n", end))
            first = cli.add_by_hand(conf, "")
            with open(conf, newline="") as f:
                got = f.read()
            again = cli.add_by_hand(conf, "")
            rest = got.replace(end.join(cli.by_hand()) + end, "")
            check("added once, below its first line, and nothing else changed",
                  first and not again and rest == old.replace("\n", end)
                  and cli.OURS + end + "#" + end + "# To remove Pushraker"
                  in got, got)
            check("...the file from before is kept beside it",
                  len(os.listdir(home)) == 2, os.listdir(home))
    for text in ("[pushraker]\nname: X\n", "[server]\n" + cli.OURS + "\n"):
        with tempfile.TemporaryDirectory() as home:
            conf = f"{home}/moonraker.conf"
            with open(conf, "w") as f:
                f.write(text)
            check("one that Pushraker didn't write stays as it is",
                  not cli.add_by_hand(conf, "")
                  and open(conf).read() == text)


def test_two_printers():
    print("pip, two printers with one Moonraker folder")
    with tempfile.TemporaryDirectory() as home:
        comps = f"{home}/moonraker/moonraker/components"
        os.makedirs(comps)
        args = []
        for n in (1, 2):
            os.makedirs(f"{home}/printer_{n}_data/config")
            with open(f"{home}/printer_{n}_data/config/moonraker.conf",
                      "w") as f:
                f.write("[server]\n")
            args.append(["--moonraker-dir", f"{home}/moonraker", "--data-dir",
                         f"{home}/printer_{n}_data", "--no-klipper"])
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            for a in args:
                cli.main(["install", *a])
            cli.main(["uninstall", *args[0]])
        check("out of the first: the file the second loads stays, and it is "
              "said", os.path.isfile(f"{comps}/pushraker.py")
              and "Kept" in said.getvalue(), said.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["uninstall", *args[1]])
        check("out of the last: it goes", not os.listdir(comps),
              os.listdir(comps))


def test_creality():
    print("Uninstalled on a Creality: no pattern stays included")
    hi = "[include box.cfg]\n[printer]\n"
    was = hi + f"{macros.INCLUDE}\n{macros.WRAP_INCLUDE}\n"
    for wrap in (True, False):
        want = hi + macros.INCLUDE_PLAIN + "\n" + (
            macros.WRAP_INCLUDE_PLAIN + "\n" if wrap else "")
        for how in ("python -m pushraker", "install.py"):
            with tempfile.TemporaryDirectory() as home:
                config = f"{home}/printer_data/config"
                os.makedirs(config)
                # (0.5.0b2 wrote this one)
                mine = was.replace("cf?", "cf[g]") \
                    if how == "install.py" else was
                for name, text in (("printer.cfg", mine),
                                   ("pushraker.cfg", "[gcode_macro X]\n"),
                                   ("moonraker.conf", ""),
                                   (macros.WRAP_FILE, "#\n")):
                    if wrap or name != macros.WRAP_FILE:
                        with open(f"{config}/{name}", "w") as f:
                            f.write(text)
                if how == "install.py":
                    # (after a 0.5.0b2's own uninstall, which leaves them)
                    install.plain_includes({"data_path": os.path.dirname(
                        config)})
                else:
                    with contextlib.redirect_stdout(io.StringIO()):
                        cli.main(["uninstall", "--moonraker-dir", home,
                                  "--data-dir", os.path.dirname(config)])
                with open(f"{config}/printer.cfg") as f:
                    got = f.read()
                check(f"{how}, {'with' if wrap else 'without'} the wrappers' "
                      "file", got == want, got)


def test_others():
    print("What another program brings")
    root = os.path.dirname(HERE)
    for path in ("install/plugin/zmod/pushraker.cfg",
                 "install/plugin/kiln/plugin.cfg",
                 "install/plugin/flsun/pushraker-plugin.conf",
                 "install/bespok3d/files/cfg/moonraker/pushraker.cfg",
                 "install/bespok3d/files/cfg/klipper/pushraker.cfg",
                 "plugins/helixscreen/screen/main.lua"):
        with open(os.path.join(root, path)) as f:
            text = f.read()
        check(f"{path}: says how", "To remove" in text)
    assert sidebar.HREF         # (JSON has no comments: the others name it)


async def run():
    await test_macros(False)
    await test_macros(True)


if __name__ == "__main__":
    asyncio.run(run())
    test_installed()
    test_in_order()
    test_upgraded()
    test_older_section()
    test_two_printers()
    test_creality()
    test_others()
    print(f"{len(FAILED)} failed")
    sys.exit(1 if FAILED else 0)
