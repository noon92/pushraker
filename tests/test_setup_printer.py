#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Setting Pushraker up again over itself, and updating it and its macros,
on a printer: what the second review of 25 Dec 2026 found.

  python3 tests/test_setup_printer.py
"""

import asyncio
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_review_core as rc  # noqa: E402
sys.path.insert(0, os.path.join(HERE, "..", "install"))
import install as inst  # noqa: E402

tp, pn, check = rc.tp, rc.pn, rc.tp.check
from pushraker import __main__ as cli  # noqa: E402
from pushraker import extensions, macros, selfupdate  # noqa: E402


@contextlib.contextmanager
def patched(obj, **kw):
    old = {k: getattr(obj, k) for k in kw}
    for k, v in kw.items():
        setattr(obj, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(obj, k, v)


# ---- python -m pushraker install, again ------------------------------------

def run_again():
    print("python -m pushraker install, over the macros that are there")
    d = tempfile.mkdtemp(prefix="pushraker_again_")
    os.makedirs(f"{d}/mr/moonraker/components")
    os.makedirs(f"{d}/pd/config")
    for name in ("moonraker.conf", "printer.cfg"):
        with open(f"{d}/pd/config/{name}", "w") as f:
            f.write("[printer]\n")
    path = f"{d}/pd/config/pushraker.cfg"

    def install(command="install"):
        a = cli.parse([command, "--moonraker-dir", f"{d}/mr",
                       "--data-dir", f"{d}/pd"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            {"install": cli.cmd_install,
             "uninstall": cli.cmd_uninstall}[command](a)
        return out.getvalue()

    def read():
        with open(path) as f:
            return f.read()

    def write(text):
        with open(path, "w") as f:
            f.write(text)
    install()
    ours = read()
    check("the first time: the macros are there",
          macros.MACRO_OBJECT in ours)
    edited = ours.replace("variable_lift_mm: 15", "variable_lift_mm: 3")
    old = "# pushraker macros version: 2\n[gcode_macro _NTFY_HOOKS]\n"
    known = macros.KNOWN | {macros.hashlib.sha256(
        macros._body(old).encode()).hexdigest()}
    headed = macros.MACRO_HEAD + " 0.5 on 2026-12-25 10:00.\n" + ours
    with patched(macros, KNOWN=known):
        for what, text, left in (
                ("macros the owner edited", edited, True),
                ("removed on the page", macros.STUB, True),
                ("added from the page (its first line)", headed, True),
                ("an older version, not edited", old, False)):
            assert text != ours
            write(text)
            said = install()
            check(f"{what}: " + ("left as they are" if left else "replaced"),
                  read() == (text if left else ours)
                  and (f"Updated: {path}" in said) != left, said)
        with open(f"{d}/pd/config/pushraker.conf", "w") as f:
            f.write("[pushraker]\nformat: 3\nmacros_update: false\n")
        write(old)
        said = install()
        check("...with Keep macros up to date off: left to the user",
              read() == old and "Keep macros up to date is off" in said, said)
        write(macros.STUB)
        os.environ["PUSHRAKER_INSTALLER"] = "1"
        try:
            install()
        finally:
            del os.environ["PUSHRAKER_INSTALLER"]
        check("removed ones, and install.py --klipper: there again",
              read() == ours)
        install("uninstall")
        gone = macros.is_stub(read())
        install()
        check("Pushraker uninstalled, then installed again: there again",
              gone and read() == ours)


# ---- Update, with the installer --------------------------------------------

async def test_installer_stops():
    print("Update: the installer stops before it restarts Moonraker")
    _server, c, _log = rc.mk([])
    c._on_printer = True
    d = tempfile.mkdtemp(prefix="pushraker_inst_")
    script = [b""]

    async def newest(*a):
        return {"latest": "99.0.0"}

    async def press():
        try:
            await c._ep_selfupdate(tp.WebRequest(
                "POST", {"action": "update"}))
            return 200
        except Exception as e:
            return getattr(e, "status_code", 0)

    async def ended():
        for _ in range(200):
            if not selfupdate.installer_running():
                return
            await asyncio.sleep(.05)
    start = selfupdate._start_installer
    with patched(selfupdate, method=lambda *a: "installer", check=newest,
                 newer=lambda v: True, installer_dir=lambda pkg=None: d,
                 _start_installer=lambda v, o=None: start(
                     v, lambda url, timeout=None: io.BytesIO(script[0]))), \
            patched(pn.PushNotifications, _updating=False):
        script[0] = b"import time; time.sleep(1.5)"
        got = [await press(), await press()]
        check("while it runs: a second press is refused",
              got == [200, 409], got)
        await ended()
        script[0] = (
            "import sys\nprint(sys.argv[1:])\n"
            "print('⚠️  PyPI gave no sha256.\\nNothing changed: the one that "
            "was installed is still in use.')\nsys.exit(1)").encode()
        got = await press()
        await ended()
        said = selfupdate.status()["failed"]
        check("once it has ended: Update can be pressed again", got == 200,
              got)
        check("...and the page says why it stopped", said == "Not updated "
              "to 99.0.0: PyPI gave no sha256. Nothing changed: the one that "
              "was installed is still in use.", said)
        with open(os.path.join(d, "update.log")) as f:
            args = f.readline()
        check("it is told the folder Pushraker is in",
              f"'--install-dir', '{d}'" in args, args)
        got = await press()
        check("...again", got == 200, got)
        await ended()
    selfupdate._installer = None


async def test_taken_back():
    print("An update that was taken back: a Pushraker error says so")
    d = tempfile.mkdtemp()
    data = os.path.join(d, "data")
    os.makedirs(data)
    kept = {n: getattr(selfupdate, n) for n in (
        "auto_file", "notified_file", "closed_file", "tried_file", "tried",
        "failed", "_undone", "auto", "closed")}

    def state(word):
        with open(os.path.join(d, "update-state"), "w") as f:
            f.write(word)

    async def started(version="0.5.0", error_on=True):
        """What a start of this version sends."""
        _server, c, log = rc.mk(["pushraker_error"] if error_on
                                else ["complete"])
        c._ready_once = True    # (its settings are read)
        pn._ERRORS_SEEN.clear()
        with patched(selfupdate, __version__=version, AUTO_FIRST=0.,
                     installer_dir=lambda pkg=None: d, _installer=None), \
                patched(pn, __version__=version):
            selfupdate.load_auto(data)
            selfupdate.auto = False
            loop = asyncio.ensure_future(c._update_loop())
            await parts.pause(.3)
            loop.cancel()
        return [e["body"] for e in log]
    script = b"print('\xe2\x9a\xa0\xef\xb8\x8f  Pushraker 0.5.1 didn\\'t "\
        b"work. The version before is back, and running.')"
    try:
        with patched(selfupdate, installer_dir=lambda pkg=None: d,
                     last={"latest": "0.5.1", "security": True},
                     _installer=None):
            selfupdate.load_auto(data)
            selfupdate._start_installer(
                "0.5.1", lambda url, timeout=None: io.BytesIO(script))
            selfupdate._installer.wait()
        state("trying")
        got = await started("0.5.1")
        check("the new version, starting: nothing said", got == [], got)
        state("failed")
        got = await started()
        check("the version before, back: says that the security update "
              "didn't work, and why", len(got) == 1 and
              "The security update to 0.5.1 didn't work, so 0.5.0 is back: "
              "Pushraker 0.5.1 didn't work." in got[0]
              and "running.." not in got[0], got)
        got = await started()
        check("...once: not at the next start", got == [], got)
        # As the loader itself writes it: the version and why on lines of
        # their own
        with open(os.path.join(data, "update_tried"), "w") as f:
            f.write("0.5.1 security\n")
        state("failed\n0.5.1\nImportError: no module named 'x'\n")
        got = await started()
        check("...with the loader's own reason", len(got) == 1 and
              "so 0.5.0 is back: ImportError: no module named 'x'"
              in got[0], got)
        # One that never got as far as a start (its download failed)
        state("")
        with open(os.path.join(data, "update_tried"), "w") as f:
            f.write("0.5.2\n")
        got = await started()
        check("an update that changed nothing: nothing said, then or later",
              got == [] and not os.path.exists(
                  os.path.join(data, "update_tried")), got)
        # Standalone: by the first printer that has Pushraker errors on
        from pushraker.standalone import host as hostmod
        said = []

        def printer(name, on):
            return types.SimpleNamespace(
                display_name=lambda: name, component=types.SimpleNamespace(
                    update_taken_back=lambda: on and not said.append(name)))
        me = types.SimpleNamespace(printers={
            "c": printer("C", True), "b": printer("b", True),
            "a": printer("A", False)})
        with patched(hostmod, TAKEN_BACK_AFTER=0.):
            loop = asyncio.ensure_future(
                hostmod.Host._update_loop(me))
            await parts.pause(.1)
            loop.cancel()
        check("standalone: one printer says it", said == ["b"], said)
    finally:
        for n, v in kept.items():
            setattr(selfupdate, n, v)


async def test_restart_fails():
    print("Updated by pip, and Moonraker couldn't be restarted")
    _server, c, _log = rc.mk([])

    class Client:
        async def call(self, *a, **k):
            raise RuntimeError("no")
    with patched(pn.PushNotifications, _updating=True):
        await c._restart_moonraker(Client())
        check("Update can be pressed again",
              pn.PushNotifications._updating is False)


# ---- the macros brought up to date -----------------------------------------

OLD = "# the older macros\n"


class Klipper:
    """A printer whose Klipper can't start with the new macros."""

    def __init__(self):
        self.file, self.state = OLD, "ready"
        self.drops = self.lost = False
        self.beside = ""        # (wholefile.py's, before it is renamed)

    async def fetch_text(self, path):
        return None if self.lost else self.beside if path.endswith(
            ".part") else self.file

    async def upload(self, root, name, data, path=""):
        if name.endswith(".part"):
            self.beside = data.decode()
        else:
            self.file = data.decode()

    async def call(self, method, params=None):
        if method == "server.files.move":
            self.file = self.beside
        if method == "printer.restart":
            self.state = "ready" if self.file == OLD else "error"
        if method == "printer.info":
            return {"state": self.state, "state_message":
                    "Error in gcode_macro _PUSHRAKER_PRINT_END"}
        return {"status": {}}


async def macros_replaced(**how):
    """_macros_replace on such a printer: (component, printer, error)."""
    server, c, _log = rc.mk([])
    k = Klipper()
    server.client = k

    async def install(client, *a, **kw):
        if how.get("before"):
            raise RuntimeError("the printer went away")
        await client.upload("config", macros.MACRO_FILE, b"# new")
        if how.get("after"):
            client.lost = True
            raise RuntimeError("the printer went away")

    async def none(*a, **kw):
        return False

    async def runs(client):
        return 0

    async def yes(client, cool=None):
        return True
    c.macros_update = none
    with patched(macros, install=install, running=runs,
                 nothing_to_lose=yes), \
            patched(pn, MACROS_START=(.01, .3), MACROS_WATCH=.05):
        try:
            await c._macros_replace(k, {"printer_version": 2, "version": 3,
                                        "macros": "# new"})
            err = ""
        except RuntimeError as e:
            err = str(e)
        if how.get("after"):
            # (the printer is back, and Klipper started with them)
            k.lost, k.state = False, "error"
            for _ in range(60):
                if k.file == OLD:
                    break
                await asyncio.sleep(.05)
        kept = await c._macros_noted("kept")
    c._closed = True
    await parts.pause(.1)
    return k, err, kept


async def test_macros_way_back():
    print("New macros that Klipper can't start with")
    reg = extensions.REGISTRY
    with patched(reg, install_dir=tempfile.mkdtemp(prefix="pushraker_m_")):
        k, err, kept = await macros_replaced()
        check("the older ones are put back", (k.file, k.state, kept)
              == (OLD, "ready", None), (k.file, k.state, kept, err))
        k, err, kept = await macros_replaced(after=True)
        check("also when the connection went right after they were written",
              (k.file, k.state) == (OLD, "ready") and err,
              (k.file, k.state, kept, err))
        k, err, kept = await macros_replaced(before=True)
        check("nothing written: nothing is kept", (k.file, kept)
              == (OLD, None) and err, (k.file, kept, err))
        with patched(reg, _write_json=lambda *a: None):
            k, err, kept = await macros_replaced()
        check("a full disk, no copy to be kept: the older ones stay, "
              "untouched", (k.file, k.state) == (OLD, "ready") and err,
              (k.file, k.state, err))


# ---- Moonraker's file for Pushraker (install.py) ---------------------------

LOADS = '''import asyncio, importlib.util, os, sys
spec = importlib.util.spec_from_file_location("x", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
async def main():
    part = mod.load_component(None)
    print(part.version, mod.state() or "-")
    if sys.argv[2] == "stops":
        await part.close()
        print("closed", part.closed)
asyncio.run(main())
'''


def run_loader():
    print("an update nobody watches, and Moonraker started twice within 3 "
          "minutes")
    for how, want in (("stops", "2.0 -"), ("crashes", "1.0 failed")):
        d = tempfile.mkdtemp(prefix="pushraker_load_")
        text, names = inst.loader({"install_dir": d, "data_path": d,
                                    "conf": os.path.join(d, "moonraker.conf")})
        for lib, v in (("lib", "1.0"), ("lib.new", "2.0")):
            os.makedirs(f"{d}/{lib}/pushraker")
            open(f"{d}/{lib}/pushraker/__init__.py", "w").close()
            with open(f"{d}/{lib}/pushraker/component.py", "w") as f:
                f.write("class Part:\n    closed = False\n"
                        f"    version = '{v}'\n"
                        "    async def close(self):\n"
                        "        self.closed = True\n"
                        "def load_component(config):\n    return Part()\n")
        names["put_state"]("staged")
        with open(f"{d}/file.py", "w") as f:
            f.write(text)

        def start():
            return subprocess.run(
                [sys.executable, "-S", "-c", LOADS, f"{d}/file.py", how],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                cwd="/").stdout.splitlines()
        one, two = start(), start()
        check(f"Moonraker {how} in between: " + (
            "the update stays" if how == "stops"
            else "the version before is back"),
            one[:1] == ["2.0 trying"] and two[:1] == [want]
            and (how != "stops" or one[1:] == ["closed True"]), (one, two))


def run_undo_full_disk():
    print("install.py takes an update back on a full disk")
    d = tempfile.mkdtemp(prefix="pushraker_undo_")
    names = inst.loader({"install_dir": d, "data_path": d,
                         "conf": os.path.join(d, "moonraker.conf")})[1]
    names["put_state"]("trying")

    def full(word):
        raise OSError(28, "No space left on device")
    seen = []

    def restart(m, rescue=False):
        seen.append(names["state"]())
        return False
    with patched(inst, restart_idle=restart):
        try:
            inst.back_to_before({}, dict(names, put_state=full), "2.0", True,
                                True)
        except inst.Stop:
            pass
    check("Moonraker stopping doesn't make it one that works",
          seen == ["undo"], seen)


# ---- a printer plugin that brings the macros (Zmod, Kiln OS, Bespok3d) ------

def plugin_at(where):
    """The printer plugin's folders; its package's."""
    for d in ("python/pushraker", "python/pushraker_extensions/moonraker",
              ".git"):
        os.makedirs(os.path.join(where, d))
    open(os.path.join(where, "python/pushraker_extensions/moonraker/"
                      "pushraker.cfg"), "w").close()
    return os.path.join(where, "python/pushraker")


def run_brought():
    print("Which installs bring the macros themselves")
    d = tempfile.mkdtemp(prefix="pushraker_p_")
    pkg = plugin_at(os.path.join(d, "plugin"))

    def brings(pkg, flsun="none", env=None):
        return selfupdate.brings_macros(pkg, env or {}, (),
                                        os.path.join(d, flsun))
    check("Zmod's and Kiln OS's printer plugin", brings(pkg))
    check("Bespok3d", brings(d, env={"PUSHRAKER_INSTALLED_BY": "bespok3d"}))
    check("a firmware", brings(d, env={"PUSHRAKER_INSTALLED_BY":
                                       "firmware"}))
    open(os.path.join(d, "stamp"), "w").close()
    check("not FLSUN's, which adds them as the page does",
          not brings(pkg, "stamp"))
    site = os.path.join(d, "site-packages", "pushraker")
    os.makedirs(site)
    check("not pip", not brings(site))


async def test_onboarding_asks():
    """The page's own pfOnboardInfo, run by node with stand-in answers."""
    import json
    import shutil
    if not shutil.which("node"):
        print("no node: the first-launch question isn't tested")
        return
    print("The first launch on a printer: the question about the macros")
    with open(os.path.join(HERE, "..", "src", "pushraker", "web",
                           "index.html"), encoding="utf-8") as f:
        page = f.read()
    i = page.index("    async function pfOnboardInfo(")
    fn = page[i:page.index("\n    }\n", i) + 7]
    for what, answer, asked in (
            ("a printer plugin brings them", {"elsewhere": True}, False),
            ("they are added already", {"file": True, "included": True},
             False),
            ("none there", {"elsewhere": False, "file": False,
                            "included": False}, True),
            ("no answer", None, True)):
        out = subprocess.run(["node", "-e", f"""
            const api = async () => ({{}});
            const mxCall = async () => {{ const m = {json.dumps(answer)};
                if (!m) throw new Error('x'); return m; }};
            {fn}
            pfOnboardInfo('M', '', true).then(r => console.log(r.macros));
        """], capture_output=True, text=True, timeout=30)
        check(f"{what}: " + ("asked" if asked else "not asked"),
              out.stdout.strip() == ("true" if asked else "false"),
              out.stdout + out.stderr[-300:])


async def test_macros_brought():
    print("A printer plugin's macros, and the page's Add and Remove macros")
    import test_wrappers as tw
    from test_macros import NEW, macro

    def zmod(**files):
        # Zmod's END_PRINT calls the plugin's hook by itself
        return tw.Printer(**dict({
            "printer.cfg": "[include plugin.cfg]\n[include macros.cfg]\n"
            + tw.SAVE_CONFIG, "plugin.cfg": "[include zmod_macros.cf?]\n"
            + macro("_NOTIFY", "_PUSHRAKER_PRINT_END"), "zmod_macros.cfg":
            NEW, "macros.cfg": macro("END_PRINT", "_NOTIFY", "PARK")},
            **files))

    async def ep(p, act, brought=True):
        server, c, _log = rc.mk([])
        server.client, c._on_printer = p, True
        c.printer.objects = set((await p.call("printer.objects.list"))[
            "objects"])
        req = types.SimpleNamespace(
            get_action=lambda: "POST" if act else "GET",
            get_args=lambda: {"action": act, "restart": False})
        with patched(selfupdate, brings_macros=lambda *a: brought):
            try:
                return await c._ep_macros(req)
            finally:
                c._closed = True
    hook = ["pushraker_hook complete"]
    p = zmod()
    check("the plugin's own work", p.ends("END_PRINT") == hook)
    st = await ep(p, "")
    check("the page: they are there already, so nothing to add or remove",
          st["elsewhere"] and not st["file"], st)
    st = await ep(p, "", brought=False)
    check("(an install by pip: Klipper's are this Pushraker's own)",
          not st["elsewhere"], st)

    # Added all the same, by an earlier version
    await ep(p, "add", brought=False)
    await p.call("printer.restart")
    check("added again by an earlier version: once",
          p.ends("END_PRINT") == hook, p.klipper.lines)
    st = await ep(p, "")
    check("...they can be removed", not st["elsewhere"] and st["file"], st)
    await ep(p, "remove")
    await p.call("printer.restart")
    check("Remove macros: the plugin's go on working",
          not p.error and p.ends("END_PRINT") == hook,
          (p.error, p.files["pushraker.cfg"]))
    st = await ep(p, "")
    check("...and the page is as before they were added", st["elsewhere"]
          and not st["file"], st)

    # Removed by an earlier version: the stand-ins replaced the plugin's
    p = zmod(**{"pushraker.cfg": macros.STUB})
    p.files["printer.cfg"] = p.files["printer.cfg"].replace(
        b"[include macros.cfg]\n", b"[include macros.cfg]\n"
        + macros.INCLUDE.encode() + b"\n")
    await p.call("printer.restart")
    check("(removed by an earlier version: no report of the end)",
          p.ends("END_PRINT") == [])
    for brought, want in ((False, []), (True, hook)):
        server, c, _log = rc.mk([])
        server.client, c._on_printer = p, True
        with patched(selfupdate, brings_macros=lambda *a: brought):
            await c._macros_keep_up()
        c._closed = True
        await p.call("printer.restart")
        check("...mended when Klipper is ready" if brought else
              "...only where a plugin brings them", not p.error
              and p.ends("END_PRINT") == want, p.klipper.lines)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            try:
                await asyncio.wait_for(t(), 60)
            except Exception as e:
                import traceback
                traceback.print_exc()
                check(name, False, repr(e))


if __name__ == "__main__":
    t0 = time.monotonic()
    run_again()
    run_loader()
    run_undo_full_disk()
    run_brought()
    asyncio.run(main())
    print(f"{tp._passes} passed, {tp._failures} failed "
          f"({time.monotonic() - t0:.0f} s)")
    sys.exit(1 if tp._failures else 0)
