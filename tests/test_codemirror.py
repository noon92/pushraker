#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The CodeMirror plugin (plugins/codemirror, pushraker.codemirror): what
the editor asks for, and an upgrade from when it was a part of Pushraker.
On test_pushraker.py's stand-in Moonraker, nothing downloaded.

  python3 tests/test_codemirror.py
"""

import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import codemirror_files as files  # noqa: E402
import test_pushraker as tp  # noqa: E402

pn = tp.pn
ex = pn.extensions
cm = pn.codemirror
Request = tp.WebRequest
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:500]}")


def registry(root, **kw):
    """As on a user's machine: nothing from the checkout. A new one is a
    restart."""
    asked = []
    reg = ex.Registry(dev=False, opener=files.github(asked=asked, **kw))
    reg.configure(os.path.join(root, "extensions"))
    return reg, asked


def script():
    with open(os.path.join(files.FILES, files.SCRIPT), encoding="utf-8") as f:
        return f.read()


def test_upgrade():
    print("An upgrade from when it was a part of Pushraker")
    root = tempfile.mkdtemp()
    old = os.path.join(root, "codemirror")
    files.before(old, b"an earlier build")
    reg, asked = registry(root, offline=lambda: True)
    cm.take_over(reg, old)
    st = cm.status(reg)
    check("installed and on at once, with nothing downloaded",
          st["installed"] and not st["off"] and not asked, (st, asked))
    check("...the file on disk", cm.read(reg) == "an earlier build")
    row = next(x for x in reg.overview([]) if x["id"] == cm.ID)
    check("...in the list of plugins, with its switch", row["installed"]
          and row["enabled"] is True and not row["error"], row)
    check("the plugin's own files are still to come",
          reg.missing([]) == [cm.ID], reg.missing([]))
    reg.ensure([])
    check("no network: tried, and the file on disk goes on",
          asked and cm.read(reg) == "an earlier build"
          and cm.ID in reg.missing([]), asked)
    # The next start, still offline
    reg, asked = registry(root, offline=lambda: True)
    cm.take_over(reg, old)
    check("...after a restart too", cm.read(reg) == "an earlier build")
    # Turned off: stays off through the plugin's own arriving
    reg.set_enabled(cm.ID, False)
    reg.opener = files.github()
    reg._dl_failed.clear()
    check("the network is back: the plugin's own", reg.ensure([]) == [cm.ID]
          and not reg.missing([]), reg.missing([]))
    check("...turned off meanwhile, it stays so", cm.read(reg) is None
          and cm.status(reg)["off"])
    reg.set_enabled(cm.ID, True)
    check("...on again", cm.read(reg) == script())
    check("the old folder stays for a downgrade", os.path.isfile(
        os.path.join(old, files.SCRIPT)))
    reg, asked = registry(root)
    cm.take_over(reg, old)
    check("a later start leaves the plugin alone", cm.read(reg) == script()
          and not asked)
    reg.remove(cm.ID)
    check("uninstalled: the old folder goes too", not os.path.exists(old)
          and not cm.status(reg)["installed"])
    reg, asked = registry(root)
    cm.take_over(reg, old)
    check("...and the next start doesn't bring it back",
          not cm.status(reg)["installed"] and not reg.missing([])
          and not reg.ensure([]) and not asked)
    # A downgrade, installed there, and up again
    files.before(old)
    reg, _asked = registry(root)
    cm.take_over(reg, old)
    check("installed again by an earlier version, then upgraded: installed",
          cm.status(reg)["installed"] and cm.ID not in reg.declined())
    shutil.rmtree(root)


def test_none():
    print("Whoever hadn't it")
    root = tempfile.mkdtemp()
    old = os.path.join(root, "codemirror")
    reg, asked = registry(root)
    cm.take_over(reg, old)
    os.makedirs(old)        # (a download that never finished)
    with open(os.path.join(old, files.SCRIPT + ".part"), "wb") as f:
        f.write(b"half")
    cm.take_over(reg, old)
    reg.ensure([])
    check("doesn't get it", not cm.status(reg)["installed"] and not asked
          and not reg.user_installed(cm.ID), asked)
    check("...nor is it suggested", cm.ID not in [
        x["id"] for x in reg.suggestions([]) + reg.suggested([])])
    shutil.rmtree(root)


def test_two_printers():
    print("Standalone: a folder in each printer's")
    root = tempfile.mkdtemp()
    a, b, none = (os.path.join(root, "printers", x, "pushraker",
                               "codemirror") for x in "abc")
    files.before(a)
    files.before(b)
    reg, _asked = registry(root)
    for d in (none, a, b):
        cm.take_over(reg, d)
    check("one plugin for all", cm.status(reg)["installed"])
    reg.remove(cm.ID)
    check("uninstalled: gone from each", not os.path.exists(a)
          and not os.path.exists(b))
    shutil.rmtree(root)


def test_download():
    print("Installed: its checksum, how far it is")
    root = tempfile.mkdtemp()
    reg, asked = registry(root)
    seen, plain = [], files.Slow.read

    def read(self, n=-1):
        seen.append(cm.status(reg)["downloading"])
        return plain(self, n)
    files.Slow.read = read
    try:
        reg.install(cm.ID)
    finally:
        files.Slow.read = plain
    going = [x for x in seen if x is not None]
    check("how much of it is here, rising", len(going) > 10
          and max(going) > .9 and all(0 < x <= 1 for x in going)
          and cm.status(reg)["downloading"] is None, going)
    check("its licence is with it", os.path.isfile(os.path.join(
        root, "extensions", cm.ID, "LICENSE.txt")))
    path = os.path.join(root, "extensions", cm.ID, files.SCRIPT)
    with open(path, "ab") as f:
        f.write(b"//changed")
    check("changed since: not given to the page", cm.read(reg) is None)
    reg.opener = lambda url, timeout=None: files.Slow(b"something else")
    reg.remove(cm.ID)
    try:
        reg.install(cm.ID)
        said = ""
    except RuntimeError as e:
        said = str(e)
    check("another file than expected: refused", said
          and not cm.status(reg)["installed"], said)
    shutil.rmtree(root)


async def test_endpoints():
    print("What the page asks for, on a printer")
    tp.reset_world()
    old = os.path.join(tp.WORK, "data", "pushraker", "codemirror")
    shutil.rmtree(old, ignore_errors=True)
    asked = []
    undo = files.apart(ex.REGISTRY, files.github(asked=asked))
    try:
        server, c = tp.make({}, {})
        tp.STATE["print_stats"] = tp.ps("standby")
        await server.handlers["server:klippy_ready"]()
        st = await c._ep_codemirror(Request("GET"))
        check("not installed: its size, its licence", not st["installed"]
              and not st["off"] and st["size_text"].endswith(" KB")
              and st["licence_url"].endswith(
                  "/plugins/codemirror/LICENSE.txt"), st)
        js = await c._ep_codemirror_js(Request("GET"))
        check("...and nothing to load", js == {"js": None})
        c._status["print_stats"]["state"] = "printing"
        got = await c._ep_extensions(Request("POST", {
            "action": "install", "id": cm.ID}))
        check("never under a print, and nothing is downloaded",
              got["error"] == "Not while printing" and not asked,
              (got["error"], asked))
        st = await c._ep_codemirror(Request("POST", {"action": "install"}))
        check("...asked the old way neither", st["error"]
              == "Not while printing" and not asked, st)
        c._status["print_stats"]["state"] = "standby"
        got = await c._ep_extensions(Request("POST", {
            "action": "install", "id": cm.ID}))
        js = await c._ep_codemirror_js(Request("GET"))
        check("installed: the page loads it", not got["error"]
              and "PushrakerCM" in js["js"], got["error"])
        await c._ep_extensions(Request("POST", {
            "action": "enable", "id": cm.ID, "on": False}))
        st = await c._ep_codemirror(Request("GET"))
        js = await c._ep_codemirror_js(Request("GET"))
        check("turned off: plain boxes, and it can be turned on",
              not st["installed"] and st["off"] and js["js"] is None, st)
        print("...and a page from before it was a plugin, still open")
        st = await c._ep_codemirror(Request("GET", {"action": "remove"}))
        check("an action on a GET is ignored", st["off"]
              and not st.get("error"), st)
        st = await c._ep_codemirror(Request("POST", {"action": "install"}))
        check("its Install: on again", st["installed"]
              and st["up_to_date"] and not st.get("error"), st)
        st = await c._ep_codemirror(Request("POST", {"action": "update"}))
        check("its Check for updates: nothing to do", st["installed"]
              and not st.get("error"), st)
        st = await c._ep_codemirror(Request("POST", {"action": "remove"}))
        check("its Remove: uninstalled", not st["installed"]
              and not st["off"], st)
        st = await c._ep_codemirror(Request("POST", {"action": "nope"}))
        check("anything else: refused", bool(st.get("error")), st)
        await c.close()
        # The printer's own start takes the old one over
        files.before(old)
        _server, c = tp.make({}, {})
        check("a start with the old one there: installed",
              (await c._ep_codemirror(Request("GET")))["installed"])
        await c.close()
        ex.REGISTRY.remove(cm.ID)
    finally:
        undo()


def test_old_address():
    print("The address that released versions download it from")
    with open(os.path.join(HERE, "..", "codemirror", files.SCRIPT),
              "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    check("codemirror/ on main still has the file 0.5.0b2 expects",
          got == "dc239946479e8a3d28ee9cb914e4c0d2f7ae77f501414a232cdaa373"
          "795aad45", got)
    with open(os.path.join(files.FILES, "plugin.json"),
              encoding="utf-8") as f:
        man = json.load(f)
    with open(os.path.join(HERE, "..", "codemirror", "package.json"),
              encoding="utf-8") as f:
        view = json.load(f)["dependencies"]["@codemirror/view"]
    with open(os.path.join(HERE, "..", "docs", "plugins.md"),
              encoding="utf-8") as f:
        docs = f.read()
    check("the list says shortly that it's a stripped-down one, and the "
          "guide which CodeMirror it is", "stripped-down" in
          man["description"] and len(man["description"]) < 120
          and view in docs, (man["description"], view in docs))


async def main():
    test_upgrade()
    test_none()
    test_two_printers()
    test_download()
    await test_endpoints()
    test_old_address()


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
