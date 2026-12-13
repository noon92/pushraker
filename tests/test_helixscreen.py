#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The HelixScreen screen plugin (plugins/helixscreen/screen), offline: no
screen, no printer.

- manifest.json parses and names the plugin, its permission and its source
- every ui/*.xml parses; each table, bound subject and event the XML uses
  is defined in main.lua
- main.lua calls only pushraker methods the component registers (on the
  printer as server.pushraker.*, off it relayed through Moonraker), and
  lists the notifications from get_config's meta.rows (so new ones show up)
- main.lua compiles (when luac5.4 is on the PATH)
- plugins/helixscreen lists the screen plugin's files (what the settings
  page adds to the printer); install never adds it by itself; uninstall
  takes pushraker's copy out and leaves a hand-made folder alone

  python3 tests/test_helixscreen.py
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.dom.minidom

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
from pushraker import __main__ as cli  # noqa: E402

PLUGIN = os.path.join(ROOT, "plugins", "helixscreen", "screen")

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


def test_manifest():
    m = json.loads(read(PLUGIN, "manifest.json"))
    check("manifest: id pushraker, asks for moonraker_write",
          m["id"] == "pushraker" and "moonraker_write" in m["permissions"],
          m)
    up = m.get("updates") or {}
    check("manifest: its source is this repository's folder",
          up.get("repo") == "noon92/pushraker"
          and os.path.isdir(os.path.join(ROOT, up.get("path", "-")))
          and os.path.samefile(os.path.join(ROOT, up["path"]), PLUGIN), up)


def test_ui():
    lua = read(PLUGIN, "main.lua")
    m = json.loads(read(PLUGIN, "manifest.json"))
    tables = set(re.findall(r'helix\.ui\.table\("([a-z0-9_-]+)"', lua))
    subjects = set(re.findall(
        r'helix\.subject\.(?:string|int)\("([a-z0-9_-]+)"', lua))
    handlers = set(re.findall(r'helix\.ui\.on\("([a-z0-9_-]+)"', lua))
    handlers |= set(re.findall(r'"(tab_[a-z]+)"', lua))
    overlays = set(re.findall(r'helix\.ui\.overlay\("pushraker__([a-z0-9_-]+)"',
                              lua))
    components = set()
    problems = []
    for name in sorted(os.listdir(os.path.join(PLUGIN, "ui"))):
        text = read(PLUGIN, "ui", name)
        try:
            xml.dom.minidom.parseString(text)
        except Exception as e:
            problems.append(f"{name} doesn't parse: {e}")
        if not (name.startswith("pushraker__") and name.endswith(".xml")):
            problems.append(f"{name}: no pushraker__ prefix")
        components.add(name[len("pushraker__"):-len(".xml")])
        for t in re.findall(r'<plugin_table name="pushraker__([a-z0-9_-]+)"',
                            text):
            if t not in tables:
                problems.append(f"{name}: table {t} not in main.lua")
        for s in re.findall(r'(?:bind_text|subject)="pushraker__([a-z0-9_-]+)"',
                            text):
            if s not in subjects:
                problems.append(f"{name}: subject {s} not in main.lua")
        for h in re.findall(r'user_data="pushraker__([a-z0-9_-]+)"', text):
            if h not in handlers:
                problems.append(f"{name}: event {h} has no handler")
    for o in overlays:
        if o not in components:
            problems.append(f"overlay {o} has no ui file")
    for w in m.get("widgets", []):
        if w["component"][len("pushraker__"):] not in components:
            problems.append(f"widget {w['id']}: no component")
    for s in m.get("settings", []):
        if s["type"] == "action" and \
                s["callback"][len("pushraker__"):] not in handlers:
            problems.append(f"setting {s['key']}: no handler")
    check("ui: every file parses; tables, subjects, events and overlays "
          "match main.lua", not problems, problems)


def registered_methods():
    """The JSON-RPC names of the component's /server/pushraker endpoints:
    one with GET and POST answers as get_<name> and post_<name>."""
    comp = read(SRC, "pushraker", "component.py")
    out = set()
    for path, methods in re.findall(
            r'\("([a-z_]+)", \[([^\]]+)\], self\._ep_', comp):
        verbs = re.findall(r'"([A-Z]+)"', methods)
        if len(verbs) == 1:
            out.add(f"server.pushraker.{path}")
        else:
            out |= {f"server.pushraker.{v.lower()}_{path}" for v in verbs}
    return out


def test_methods():
    lua = read(PLUGIN, "main.lua")
    called = {f"server.pushraker.{m}" for m in
              re.findall(r'call\("([a-z_]+)"', lua)} | \
        {f"server.pushraker.{m}" for m in
         re.findall(r'save\("([a-z_]+)"', lua)}
    known = registered_methods()
    check("main.lua calls only methods the component registers",
          called and called <= known, sorted(called - known))
    check("...off the printer, through Moonraker to pushraker as an agent",
          '"server.extensions.request"' in lua and 'agent = "pushraker"'
          in lua)
    check("...get_config, post_config and test among them",
          {"server.pushraker.get_config", "server.pushraker.post_config",
           "server.pushraker.test"} <= called, sorted(called))
    text = "".join(read(d, f) for d, _, fs in os.walk(PLUGIN) for f in fs)
    check("nothing outside pushraker's own endpoints",
          not re.search(r"pushraker_(addons|updates)|diehard", text, re.I))
    check("the Notifications list comes from get_config's meta.rows "
          "(new notifications show up without a plugin change)",
          "meta.rows" in lua and "r.group" in lua and "r.available" in lua
          and "r.hidden" in lua)
    view = read(SRC, "pushraker", "settings.py")
    check("...and meta.rows has id, label, group, available, hidden",
          all(f'"{k}"' in view for k in
              ("id", "label", "group", "available", "hidden")))


def test_lua_compiles():
    luac = shutil.which("luac5.4") or shutil.which("luac")
    if not luac:
        print("  skip  main.lua compile (no luac5.4)")
        return
    r = subprocess.run([luac, "-p", "main.lua"], cwd=PLUGIN,
                       capture_output=True, text=True)
    check("main.lua compiles", r.returncode == 0, r.stderr.strip())


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.main(list(args))
    return rc, out.getvalue()


def test_install():
    sys.path.insert(0, ROOT)
    import importlib
    mod = importlib.import_module("plugins.helixscreen")
    files = mod.files()
    check("the plugin lists the screen files the page adds",
          {"main.lua", "manifest.json", "ui/pushraker__page.xml"}
          <= set(files) and mod.TARGET == "helixscreen/plugins/pushraker",
          sorted(files))
    work = tempfile.mkdtemp(prefix="helix_")
    try:
        moon = os.path.join(work, "moonraker")
        data = os.path.join(work, "printer_data")
        os.makedirs(os.path.join(moon, "moonraker", "components"))
        os.makedirs(os.path.join(data, "config", "helixscreen"))
        base = ["--moonraker-dir", moon, "--data-dir", data, "--no-klipper"]
        target = os.path.join(data, "config", "helixscreen", "plugins",
                              "pushraker")
        rc, out = run("install", *base)
        check("install never adds it by itself (that's asked for on the "
              "settings page)", rc == 0 and not os.path.exists(target), out)
        os.makedirs(target)
        for name in ("main.lua", cli.HELIX_MARKER):
            with open(os.path.join(target, name), "w") as f:
                f.write("x\n")
        rc, out = run("uninstall", *base)
        check("uninstall removes pushraker's copy",
              not os.path.exists(target) and target in out, out)
        os.makedirs(target)
        with open(os.path.join(target, "main.lua"), "w") as f:
            f.write("-- by hand\n")
        rc, out = run("uninstall", *base)
        check("...and leaves a folder put there by hand", os.path.isfile(
            os.path.join(target, "main.lua")), out)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_agent():
    """Added by a standalone pushraker: the screen talks to that one."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "hx", os.path.join(PLUGIN, "..", "__init__.py"))
    hx = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hx)
    own = hx.files()["main.lua"]
    sa = hx.files("pushraker-3fa9c1")["main.lua"]
    check("the printer's own pushraker: main.lua as it is",
          own == read(PLUGIN, "main.lua").encode()
          and hx.AGENT_LINE in own)
    check("a standalone one: its name written in, once",
          b'local AGENT = "pushraker-3fa9c1"' in sa
          and hx.AGENT_LINE not in sa and sa.count(b"pushraker-3fa9c1") == 1)


def run_helixscreen_tests():
    print("HelixScreen plugin")
    for t in (test_manifest, test_ui, test_methods, test_lua_compiles,
              test_install, test_agent):
        t()


def main():
    run_helixscreen_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
