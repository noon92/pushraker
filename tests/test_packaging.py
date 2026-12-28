#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The printer plugin for Kiln OS, Zmod and the FLSUN T1 (install/plugin/):
built from this source tree without the dependencies (no network), then
each platform's files checked. No printer.

  python3 tests/test_packaging.py
"""

import configparser
import importlib.util
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
# By its path: "build" is also the name of pip's build package
_spec = importlib.util.spec_from_file_location(
    "pushraker_packaging_build", os.path.join(ROOT, "install", "plugin", "build.py"))
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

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


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def ini(path):
    """A Klipper or Moonraker config file's sections (multi-line gcode
    options are indented continuation lines, as configparser reads them)."""
    cp = configparser.RawConfigParser(strict=False, inline_comment_prefixes=None)
    cp.optionxform = str
    cp.read_string(read(path))
    return cp


def includes(cp):
    return [s[len("include "):].strip() for s in cp.sections()
            if s.startswith("include ")]


def optional(out, inc):
    """An include Klipper skips when nothing matches (a pattern), whose
    file is in the plugin."""
    # (no "]" in it: Klipper on Python 3.9 or older cuts the name there)
    return glob.has_magic(inc) and "]" not in inc and [
        os.path.relpath(f, out) for f in glob.glob(os.path.join(out, inc))
    ] == ["python/pushraker_extensions/moonraker/pushraker.cfg"]


def macros(cp):
    return [s[len("gcode_macro "):].strip() for s in cp.sections()
            if s.startswith("gcode_macro ")]


def shells(out):
    for root, _dirs, files in os.walk(out):
        if "/python" in root.replace(os.sep, "/"):
            continue
        for f in files:
            if f.endswith(".sh"):
                yield os.path.join(root, f)


def source_version():
    ns = {}
    exec(read(ROOT, "src", "pushraker", "__init__.py"), ns)
    return ns["__version__"]


def run_packaging_tests():
    print("packaging (Kiln OS, Zmod, FLSUN T1 plugin)")
    work = tempfile.mkdtemp(prefix="pushraker_pkg_")
    # Kiln checks that the plugin's folder is named as plugin.json says
    out = os.path.join(work, "pushraker")
    origin = "https://example.com/owner/pushraker-plugin.git"
    try:
        v = build.build(out, source=os.path.join(ROOT, "src"), deps=False,
                        origin=origin)
        check("built from the source tree, with its version",
              v == source_version() and read(out, "VERSION").strip() == v, v)
        # The bundled connector and harnesses load offline: the copy of
        # pushraker in the plugin finds them and they pass its checksums
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]);"
             "from pushraker import extensions as x;"
             "r = x.Registry(); r.configure(sys.argv[2]);"
             "print(','.join(i for i in sys.argv[3:] if r.location(i)))",
             os.path.join(out, "python"), os.path.join(work, "none"),
             *build.BUNDLED], capture_output=True, text=True)
        check("bundled extensions are found and verified offline",
              r.stdout.strip() == ",".join(build.BUNDLED),
              r.stdout + r.stderr)
        left = [f for f in os.listdir(out)]
        check("every platform's files at the top",
              all(f in left for f in (
                  "plugin.json", "plugin.cfg", "moonraker.conf",
                  "pushraker.cfg", "pushraker.moonraker.conf", "install.sh",
                  "uninstall.sh", "README.md", "LICENSE", "python",
                  "extras", "moonraker", "platform")), sorted(left))
        stray = []
        for root, dirs, files in os.walk(out):
            stray += [d for d in dirs if d == "__pycache__"]
            stray += [f for f in files if f.endswith((".pyc", ".so", ".pyd"))]
        check("no compiled files", not stray, stray)
        text = "".join(read(r, f) for r, _d, fs in os.walk(out)
                       if "python" not in r.replace(os.sep, "/").split("/")
                       for f in fs if not f.endswith((".py",)) and f != "LICENSE")
        check("@VERSION@ and @ORIGIN@ filled in",
              "@VERSION@" not in text and "@ORIGIN@" not in text)

        # ---- Kiln OS ----
        meta = json.loads(read(out, "plugin.json"))
        check("Kiln: plugin.json is valid, named as its folder, this version",
              meta["name"] == os.path.basename(out) == "pushraker"
              and meta["version"] == v and meta.get("requires_os")
              and "diehard-pushraker" in meta.get("conflicts", [])
              and "notify" in meta.get("conflicts", []), meta)
        pc = ini(os.path.join(out, "plugin.cfg"))
        inc = includes(pc)
        check("Kiln: plugin.cfg includes pushraker's macros, which exist",
              len(inc) == 1 and optional(out, inc[0]), inc)
        inc = [os.path.relpath(f, out) for f in
               glob.glob(os.path.join(out, inc[0]))]
        modules = [f[:-3] for f in os.listdir(os.path.join(out, "extras"))
                   if f.endswith(".py")]
        sections = [s.split()[0] for s in pc.sections()
                    if not s.startswith(("include ", "gcode_macro "))]
        check("Kiln: each extras module has its section in plugin.cfg",
              sorted(modules) == sorted(sections) == ["pushraker_print_hooks"],
              (modules, sections))
        check("Kiln: the print hooks module is bespok3d's",
              read(out, "extras", "pushraker_print_hooks.py")
              == read(ROOT, "install", "bespok3d", "files", "klipper",
                      "pushraker_print_hooks.py"))
        # Kiln OS reserves kiln_ and ad5x_ for its own modules, sections
        # and macros (ENABLE_PLUGIN refuses them), and wants module names
        # to start with the plugin's
        names = modules + sections + macros(pc) + macros(
            ini(os.path.join(out, inc[0])))
        check("Kiln: no reserved names (kiln_, ad5x_)",
              not [n for n in names
                   if n.lower().lstrip("_").startswith(("kiln_", "ad5x_"))],
              names)
        check("Kiln: module names start with the plugin's",
              all(m.startswith("pushraker") for m in modules), modules)
        mc = ini(os.path.join(out, "moonraker.conf"))
        um = mc["update_manager pushraker"]
        check("Kiln: moonraker.conf has [pushraker] and a stable update "
              "entry for the plugin's folder, no managed_services",
              mc.has_section("pushraker") and um["channel"] == "stable"
              and um["path"] == "/data/ad5x/plugins/pushraker"
              and um["origin"] == origin
              and "managed_services" not in um, dict(um))
        shim = read(out, "moonraker", "components", "pushraker.py")
        check("Kiln/Zmod: the component finds python/ and loads pushraker",
              '"python"' in shim and "sys.path.append" in shim
              and "from pushraker.component import load_component" in shim
              and os.path.isfile(os.path.join(out, "python", "pushraker",
                                              "component.py")))

        # ---- Zmod ----
        zc = ini(os.path.join(out, "pushraker.cfg"))
        zinc = includes(zc)
        check("Zmod: pushraker.cfg includes pushraker's macros, by a "
              "pattern Klipper skips when the file is missing",
              len(zinc) == 1 and optional(out, zinc[0]), zinc)
        check("Zmod: nothing in it needs a Klipper module (a Zmod update "
              "that replaces Klipper's folder would keep Klipper from "
              "starting)", all(x.startswith(("include ", "gcode_macro "))
                               for x in zc.sections())
              and not [f for _r, _d, fs in os.walk(os.path.join(
                  out, "platform", "zmod")) for f in fs
                  if f.endswith(".py")], zc.sections())
        # Zmod's own empty hooks, filled; calling the macros only when
        # they are there (an unknown command would end END_PRINT halfway)
        import jinja2
        hooks = {}
        for name, call in (("_NOTIFY", {"TYPE": "end"}),
                           ("_BEFORE_CANCEL_PRINT", {})):
            t = jinja2.Environment("{%", "%}", "{", "}").from_string(
                zc["gcode_macro " + name]["gcode"])
            hooks[name] = [t.render(params=call, printer=dict.fromkeys(
                "gcode_macro " + m for m in have)).split() for have in (
                    ["_PUSHRAKER_PRINT_END", "_PUSHRAKER_CANCEL_PRINT",
                     "_PRINT_END_NTFY", "_CANCEL_PRINT_NTFY"],
                    ["_PRINT_END_NTFY", "_CANCEL_PRINT_NTFY"], [])]
        check("Zmod: print end through _NOTIFY TYPE=end, cancel through "
              "_BEFORE_CANCEL_PRINT, by the older names with older macros; "
              "nothing called that isn't there",
              hooks == {"_NOTIFY": [["_PUSHRAKER_PRINT_END"],
                                    ["_PRINT_END_NTFY"], []],
                        "_BEFORE_CANCEL_PRINT":
                        [["_PUSHRAKER_CANCEL_PRINT"],
                         ["_CANCEL_PRINT_NTFY"], []]}, hooks)
        zi = read(out, "platform", "zmod", "install.sh")
        check("Zmod: install.sh links the component, includes the "
              "Moonraker part, refuses diehard's link",
              'components/$NAME.py' in zi
              and "[include plugins/$NAME/$NAME.moonraker.conf]" in zi
              and "diehard-pushraker" in zi)
        # Run on a stand-in for the printer: the module 0.5.0b2 linked
        # into Klipper is taken away, nothing is put there
        config = os.path.join(work, "zmod")
        plug = os.path.join(config, "mod_data", "plugins", "pushraker")
        shutil.copytree(out, plug)
        extras = os.path.join(work, "klipper", "klippy", "extras")
        os.makedirs(extras)
        os.makedirs(os.path.join(work, "zmod-data", "zmod", "moonraker",
                                 "components"))
        os.symlink(os.path.join(plug, "platform", "zmod",
                                "pushraker_wrap.py"),
                   os.path.join(extras, "pushraker_wrap.py"))
        with open(os.path.join(plug, "platform", "zmod", "install.sh"),
                  "r+") as f:
            text = f.read().replace("/tmp/printer",
                                    os.path.join(work, "asked"))
            f.seek(0)
            f.write(text)
            f.truncate()
        r = subprocess.run(
            ["sh", os.path.join(plug, "platform", "zmod", "install.sh")],
            capture_output=True, text=True, env=dict(
                {k: v for k, v in os.environ.items() if k != "MOD"},
                KLIPPER_DIR=os.path.join(work, "klipper"),
                DATA=os.path.join(work, "zmod-data")))
        check("Zmod: install.sh leaves nothing in Klipper's folder",
              r.returncode == 0 and os.listdir(extras) == []
              and os.path.islink(os.path.join(
                  work, "zmod-data", "zmod", "moonraker", "components",
                  "pushraker.py")), (r.stdout, r.stderr,
                                     os.listdir(extras)))
        zm = ini(os.path.join(out, "pushraker.moonraker.conf"))
        check("Zmod: the Moonraker part has [pushraker], no update entry of "
              "its own (Zmod's plugin list or user.moonraker.conf has it)",
              zm.has_section("pushraker")
              and not [s for s in zm.sections()
                       if s.startswith("update_manager")], zm.sections())

        # ---- FLSUN T1 ----
        fc = ini(os.path.join(out, "platform", "flsun",
                              "pushraker-plugin.conf"))
        fu = fc["update_manager pushraker"]
        check("FLSUN: the update entry follows releases and restarts the "
              "service that wires each one in",
              fu["channel"] == "stable" and fu["path"] == "~/pushraker"
              and fu["origin"] == origin
              and fu["managed_services"].strip() == "pushraker", dict(fu))
        unit = read(out, "platform", "flsun", "pushraker.service")
        check("FLSUN: the service runs sync.sh from ~/pushraker",
              "ExecStart=/home/pi/pushraker/platform/flsun/sync.sh" in unit)
        fi = read(out, "platform", "flsun", "install.sh")
        check("FLSUN: install.sh refuses while diehard-pushraker is on, "
              "and never takes the settings file's name",
              "diehard-pushraker" in fi
              and 'CONF="pushraker-plugin.conf"' in fi)

        # Klipper restarted only when the printer says it does nothing,
        # Moonraker only when it says it isn't printing: no answer
        # (Moonraker still starting, a printer too busy to answer in
        # time) never reads as idle. Each script's own lines, against
        # stand-ins.
        if shutil.which("bash"):
            pre = ('msg() { :; }; warn() { :; }; sleep() { :; }\n'
                   'sudo() { "$@"; }\n'
                   'wait_update_manager() { :; }\n'
                   'systemctl() { [ "$1" != is-active ] || '
                   '[ "$DOWN" != "$3" ] || return 1\n'
                   '  [ "$1" = is-active ] || echo "RESTARTED $2"; }\n'
                   'curl() { case "$*" in\n'
                   '  *server/info*) printf \'{"result": {"klippy_state": '
                   '"%s"}}\' "${KLIPPY:-ready}" ;;\n'
                   '  *available_heaters*) printf \'{"result": {"status": '
                   '{"print_stats": {"state": "%s"}, '
                   '"toolhead": {"homed_axes": "%s", '
                   '"estimated_print_time": %s}, "bed_screws": '
                   '{"is_active": \' "$STATE" "${HOMED:-}" "${UP:-5000}"; '
                   'printf \'%s}, "heaters": '
                   '{"available_heaters": ["extruder", "heater_generic '
                   'chamber"]}, "configfile": {"save_config_pending": '
                   '%s}}}}\' "${SCREWS:-false}" "${PENDING:-false}" ;;\n'
                   '  *heater_generic%20chamber=target*) printf '
                   '\'{"result": {"status": {"extruder": {"target": 0}, '
                   '"heater_generic chamber": {"target": %s}}}}\' '
                   '"${TARGET:-0}" ;;\n'
                   '  *history/list*) [ "$HIST" = fail ] && exit 1; '
                   'printf \'{"result": {"jobs": %s}}\' "${JOBS:-[]}" ;;\n'
                   '  *) [ -z "$STATE" ] || printf \'{"result": {"status": '
                   '{"print_stats": {"state": "%s"}, "idle_timeout": '
                   '{"state": "%s"}}}}\' "$STATE" "$IDLE" ;;\n'
                   '  esac; }\n'
                   'restart_klipper=1; restart_moonraker=1; sum=new\n'
                   'STAMP="$WORK/stamp"\n')
            su = read(out, "platform", "flsun", "uninstall.sh")
            sy = read(out, "platform", "flsun", "sync.sh")
            parts = {
                "uninstall.sh": su[su.index("doing() {"):
                                   su.index('msg "Done.')],
                "sync.sh": sy[sy.index("query() {"):
                              sy.index("# After an update, Moonraker")]
                + sy[sy.index('if [ "$restart_moonraker" = 1 ]'):
                     sy.index('msg "pushraker $(')],
            }
            both, neither = (True, True), (False, False)
            for name, part in parts.items():
                got, stamp, died = {}, {}, {}
                for what, env in (
                        ("no answer", {"STATE": ""}),
                        ("printing", {"STATE": "printing"}),
                        ("paused", {"STATE": "paused"}),
                        ("busy", {"STATE": "standby", "IDLE": "Printing"}),
                        ("idle", {"STATE": "standby", "IDLE": "Ready"}),
                        ("printed", {"STATE": "complete", "IDLE": "Ready"}),
                        ("heated", {"STATE": "standby", "IDLE": "Ready",
                                    "TARGET": "60"}),
                        ("homed", {"STATE": "standby", "IDLE": "Ready",
                                   "HOMED": "xyz"}),
                        ("cleared", {"STATE": "standby", "IDLE": "Ready",
                                     "JOBS": '[{"end_time": %d}]'
                                     % int(time.time() - 600)}),
                        ("running", {"STATE": "standby", "IDLE": "Ready",
                                     "JOBS": '[{"end_time": null}]'}),
                        ("no-history", {"STATE": "standby", "IDLE": "Ready",
                                        "HIST": "fail"}),
                        ("no-uptime", {"STATE": "standby", "IDLE": "Ready",
                                       "UP": "null",
                                       "JOBS": '[{"end_time": %d}]'
                                       % int(time.time() - 600)}),
                        ("clock-wrong", {"STATE": "standby", "IDLE": "Ready",
                                         "JOBS": '[{"end_time": 1.0e8}]'}),
                        ("leveled", {"STATE": "standby", "IDLE": "Ready",
                                     "SCREWS": "true"}),
                        ("calibrated", {"STATE": "standby", "IDLE": "Ready",
                                        "PENDING": "true"}),
                        ("Klipper stopped with an error",
                         {"STATE": "", "KLIPPY": "error"})):
                    r = subprocess.run(
                        ["bash", "-ec", pre + part], text=True,
                        capture_output=True, env=dict(
                            dict(os.environ, IDLE="Idle", KLIPPY="",
                                 DOWN="", WORK=work), **env))
                    if r.returncode:
                        died[what] = (r.returncode, r.stderr)
                    got[what] = ("RESTARTED moonraker" in r.stdout,
                                 "RESTARTED klipper" in r.stdout)
                    if name == "sync.sh":
                        at = os.path.join(work, "stamp")
                        if os.path.exists(at):
                            stamp[what] = read(work, "stamp").strip()
                            os.remove(at)
                want = {"no answer": neither, "printing": neither,
                        "paused": neither, "busy": (True, False),
                        "idle": both, "Klipper stopped with an error":
                        both if name == "sync.sh" else neither}
                # (sync.sh runs unasked: a restart there costs nothing)
                want["homed"] = both
                want.update(dict.fromkeys(
                    ("printed", "heated", "calibrated", "cleared", "leveled",
                     "running", "no-history", "no-uptime", "clock-wrong"),
                    (True, False) if name == "sync.sh" else both))
                check(f"FLSUN {name}: Moonraker restarted unless printing, "
                      "paused or not answering, Klipper only when idle",
                      got == want and not died, (got, died))
                if name == "sync.sh":
                    check("...and a Moonraker that wasn't restarted is at "
                          "the next run", {k: bool(v) for k, v
                                           in stamp.items()}
                          == {k: v[0] for k, v in want.items()}, stamp)
                    r = subprocess.run(
                        ["bash", "-ec", pre + part], text=True,
                        capture_output=True, env=dict(
                            os.environ, STATE="", IDLE="", KLIPPY="",
                            DOWN="klipper", WORK=work))
                    check("...nor is it kept from restarting where Klipper "
                          "isn't running", "RESTARTED moonraker" in r.stdout
                          and "RESTARTED klipper" not in r.stdout, r)

        # ---- every script ----
        bad = []
        for path in shells(out):
            shell = "bash" if read(path).startswith("#!/bin/bash") else "sh"
            if shutil.which(shell) is None:
                continue
            r = subprocess.run([shell, "-n", path], capture_output=True,
                               text=True)
            if r.returncode or not os.access(path, os.X_OK):
                bad.append((os.path.relpath(path, out), r.stderr.strip()))
        check("every script parses (sh -n / bash -n) and is executable",
              not bad, bad)
        disp = read(out, "install.sh")
        check("install.sh: Zmod and FLSUN by their folders, Kiln told to "
              "use ENABLE_PLUGIN",
              "/opt/config/mod_data" in disp and "/data/ad5x/plugins" in disp
              and "ENABLE_PLUGIN NAME=pushraker" in disp)

        # ---- from a wheel, as the workflow builds it ----
        wheel = os.path.join(work, "pushraker-%s-py3-none-any.whl" % v)
        with zipfile.ZipFile(wheel, "w") as z:
            src = os.path.join(ROOT, "src")
            for root, _d, files in os.walk(os.path.join(src, "pushraker")):
                for f in files:
                    if f.endswith(".pyc"):
                        continue
                    full = os.path.join(root, f)
                    z.write(full, os.path.relpath(full, src))
            z.writestr("pushraker-%s.dist-info/METADATA" % v,
                       "Name: pushraker\nVersion: %s\n" % v)
        out2 = os.path.join(work, "from-wheel", "pushraker")
        v2 = build.build(out2, wheel=wheel, deps=False, origin=origin)
        check("from a wheel: same files, its dist-info kept",
              v2 == v and os.path.isfile(os.path.join(
                  out2, "python", "pushraker", "component.py"))
              and os.path.isdir(os.path.join(
                  out2, "python", "pushraker-%s.dist-info" % v)))
        check("the plugin README points at the install guides, which exist",
              all(f"docs/printers/{p}.md" in read(out, "README.md")
                  and os.path.isfile(os.path.join(
                      ROOT, "docs", "printers", p + ".md"))
                  for p in ("flashforge", "flsun-t1")))
        wf = read(ROOT, ".github", "workflows", "platforms.yml")
        check("the workflow: skipped without the plugin repo, one commit "
              "and a lightweight vX.Y.Z tag per release, never a rewrite",
              "if: vars.PLUGIN_REPO != ''" in wf
              and re.search(r'git tag "\$TAG" "\$commit"\n', wf) is not None
              and "--force" not in wf and "push -f" not in wf)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return _failures


def run_plugin_repo_tests():
    """platforms.yml's steps on the plugin repo, against a local one."""
    wf = read(ROOT, ".github", "workflows", "platforms.yml")
    steps = [re.sub(r"(?m)^ {10}", "", m) for m in re.findall(
        r"        run: \|\n((?:          .*\n|\n)+)",
        wf[wf.index("- name: The plugin repo"):])]
    work = tempfile.mkdtemp(prefix="pushraker_plugin_repo_")
    bare = os.path.join(work, "bare.git")
    env = dict(os.environ, TOKEN="T", PLUGIN_REPO="o/r",
               GITHUB_REPOSITORY="o/p", GIT_CONFIG_COUNT="1",
               GIT_CONFIG_KEY_0=f"url.{bare}.insteadOf",
               GIT_CONFIG_VALUE_0="https://x-access-token:T@github.com/"
                                  "o/r.git")

    def git(*a):
        return subprocess.run(["git", "-C", bare] + list(a), text=True,
                              capture_output=True).stdout.strip()

    def release(tag):
        for d in ("plugin", "plugin-repo"):
            shutil.rmtree(os.path.join(work, d), ignore_errors=True)
        os.makedirs(os.path.join(work, "plugin"))
        for name in ("VERSION", "only-" + tag):
            with open(os.path.join(work, "plugin", name), "w") as f:
                f.write(tag[1:])
        for step in steps:
            r = subprocess.run(["bash", "-e", "-c", step], cwd=work,
                               env=dict(env, TAG=tag), text=True,
                               capture_output=True)
            if r.returncode:
                return r.stderr
        return ""

    def at(branch):
        return git("show", f"{branch}:VERSION")

    def has(old, new):
        return subprocess.run(["git", "-C", bare, "merge-base",
                               "--is-ancestor", old, new]).returncode == 0
    try:
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", bare],
                       check=True)
        # As the repo is today: one line of commits, a beta its last
        seed = os.path.join(work, "seed")
        subprocess.run(
            ["bash", "-ec", f"git init -q -b main {seed}; cd {seed}; "
             "git config user.name x; git config user.email x@example.com; "
             "for v in 0.4.8 0.5.0b2; do echo -n $v >VERSION; "
             "git add -A; git commit -qm $v; git tag v$v; done; "
             f"git push -q {bare} main --tags"], check=True)
        said = [release("v0.5.0b3")]
        check("a pre-release: on the branch beta only; a new install (the "
              "branch main) doesn't get it", said == [""]
              and at("beta") == "0.5.0b3" and at("main") == "0.5.0b2"
              and has("v0.5.0b2", "v0.5.0b3"),
              (said, at("beta"), at("main")))
        said = [release("v0.5.0"), release("v0.5.1b1"), release("v0.5.1b2"),
                release("v0.5.1b2")]
        check("a release: on both; the betas after it on beta only",
              said == [""] * 4 and at("main") == "0.5.0"
              and at("beta") == "0.5.1b2"
              and git("ls-tree", "--name-only", "main").split()
              == ["VERSION", "only-v0.5.0"],
              (said, at("main"), at("beta")))
        said = [release("v0.5.1")]
        check("...and every printer can go on to the next release, from "
              "any version, a beta too, with nothing rewritten",
              said == [""] and at("main") == at("beta") == "0.5.1"
              and all(has(v, "main") for v in (
                  "v0.4.8", "v0.5.0b2", "v0.5.0b3", "v0.5.0", "v0.5.1b2")),
              said)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_publish_tests():
    """publish.yml's first job, run on a stand-in tree."""
    wf = read(ROOT, ".github", "workflows", "publish.yml")
    m = re.search(r"- name: Refuse a test build\n        run: \|\n"
                  r"((?:          .*\n|\n)+)", wf)
    script = re.sub(r"(?m)^ {10}", "", m.group(1)) if m else "exit 9"
    work = tempfile.mkdtemp(prefix="pushraker_publish_")

    def tried(tag, ref="", version="", current=True):
        # (every file has the tag's version, but for the one given)
        own = tag[1:]
        for d in ("src/pushraker", "tools", "install/bespok3d"):
            os.makedirs(os.path.join(work, d), exist_ok=True)
        for name, text in (
                ("src/pushraker/extensions.json",
                 json.dumps({"ref": ref} if ref else {})),
                ("src/pushraker/__init__.py",
                 f'__version__ = "{version or own}"\n'),
                ("pyproject.toml", f'version = "{own}"\n'),
                ("install/bespok3d/klipper_requirements.txt",
                 f"pushraker=={own}\n"),
                ("install/bespok3d/manifest.json",
                 json.dumps({"version": own})),
                ("tools/catalog.py",
                 f"import sys; sys.exit({0 if current else 1})\n")):
            with open(os.path.join(work, name), "w") as f:
                f.write(text)
        return subprocess.run(
            ["bash", "-e", "-c", script], cwd=work,
            env=dict(os.environ, GITHUB_REF_NAME=tag),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT).returncode
    try:
        check("publishing a release: refused with a branch's catalogue, a "
              "test build's version, or a catalogue that doesn't match",
              tried("v0.5.0") == 0
              and tried("v0.5.0", ref="architecture") == 1
              and tried("v0.5.0", version="0.5.0+test2") == 1
              and tried("v0.5.0", version="0.5.0b3") == 1
              and tried("v0.5.0", current=False) == 1)
        check("...a pre-release may have a branch's catalogue (0.5.0b1 and "
              "b2 did), nothing else",
              tried("v0.5.0b3", ref="architecture") == 0
              and tried("v0.5.0rc1", ref="architecture") == 0
              and tried("v0.5.0b3", version="0.5.0b3+x") == 1
              and tried("v0.5.0b3", current=False) == 1)
        check("...before anything is built", re.search(
            r"\n  build:\n    needs: check\n", wf) is not None)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    run_publish_tests()
    run_plugin_repo_tests()
    run_packaging_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
