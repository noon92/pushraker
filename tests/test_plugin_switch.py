#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Enable plugin (extensions.Registry.set_enabled): a plugin that is turned
off is as if it weren't there, and loses nothing. On test_pushraker.py's
stand-in Moonraker.

  python3 tests/test_plugin_switch.py
"""

import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
REG = pn.extensions.REGISTRY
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


async def post(c, **what):
    return await c._ep_extensions(Request("POST", what))


async def test_switch():
    print("A plugin turned off and on")
    tp.reset_world()
    tp.STATE["mmu"] = {"num_gates": 2, "gate": 0, "tool": 0,
                       "gate_status": [1, 0], "gate_material": ["PLA", ""],
                       "gate_color": ["ff0000", ""], "is_paused": False,
                       "enabled": True, "ttg_map": [0, 1]}
    tp.STATE["mmu_machine"] = {}
    server, c = tp.make({}, {})
    tp.STATE["print_stats"] = tp.ps("standby")
    await server.handlers["server:klippy_ready"]()
    text = "{{ mmu.count or 0 }}|{% if mmu.happy_hare.gate1.loaded %}x" \
        "{% endif %}"

    def mods():
        return [getattr(m, "MMU_TYPE", "") for m in c.printer.mmu_mods]
    before = await c._render_template(text)
    check("(here, with its MMU)", mods() == ["happy_hare"]
          and before[0] == "1", (mods(), before))
    got = await post(c, action="enable", id="happy_hare", on=False)
    row = next(x for x in got["extensions"] if x["id"] == "happy_hare")
    check("off: said, and as if it weren't there", not got["error"]
          and got["log"] == ["Happy Hare: disabled"] and mods() == []
          and row["installed"] and row["enabled"] is False
          and REG.module("happy_hare") is None, (got["log"], got["error"],
                                                  mods()))
    after = await c._render_template(text)
    check("a template that reads it: nothing there, no error",
          after[0] == "0", after)
    check("no one is asked to install it", "happy_hare" not in [
        x["id"] for x in REG.suggested(["mmu", "mmu_machine"])
        + REG.suggestions(["mmu", "mmu_machine"])])
    with open(os.path.join(REG.install_dir, "_updates.json")) as f:
        check("kept on disk", json.load(f)["disabled"] == ["happy_hare"])
    fresh = pn.extensions.Registry(REG.install_dir)
    check("...and after a restart", fresh.disabled("happy_hare")
          and not fresh.disabled("afc"))
    c._status["print_stats"]["state"] = "printing"
    got = await post(c, action="enable", id="happy_hare", on=True)
    check("never under a print", got["error"] and REG.disabled("happy_hare"),
          got["error"])
    c._status["print_stats"]["state"] = "standby"
    got = await post(c, action="enable", id="happy_hare", on=True)
    check("...offered again", "happy_hare" in [
        x["id"] for x in REG.suggestions(["mmu", "mmu_machine"])])
    check("on again: as before", mods() == ["happy_hare"]
          and await c._render_template(text) == before
          and got["log"] == ["Happy Hare: enabled"], (mods(), got["log"]))
    REG.set_enabled("happy_hare", False)
    REG._forget_versions("happy_hare")
    check("uninstalled: forgotten, so an install starts enabled",
          not REG.disabled("happy_hare"))
    await c.close()


def test_which():
    print("Which ones have the switch")
    rows = {x["id"]: x for x in REG.overview([])}
    has = sorted(i for i, x in rows.items() if x["enabled"] is not None)
    want = sorted(i for i, x in rows.items() if x["kind"] == "plugin"
                  and i != "helixscreen")
    check("every plugin but HelixScreen, no harness", has == want
          and "ffmpeg" in has and "obico" in has, has)
    check("...all on", all(rows[i]["enabled"] for i in has))
    for i in ("helixscreen", "moonraker", "nope"):
        try:
            REG.set_enabled(i, False)
            check(f"{i}: refused", False)
        except RuntimeError as e:
            check(f"{i}: refused", "Enable plugin" in str(e), e)


def test_ffmpeg():
    print("FFmpeg")
    mod = REG.module("ffmpeg")
    REG.set_enabled("ffmpeg", False)
    check("what it runs ends", mod._OFF == [True])
    data, why = pn.PushNotifications._read_picture("rtsp://127.0.0.1/x")
    check("no picture, and why", data is None and "FFmpeg plugin" in why, why)
    REG.set_enabled("ffmpeg", True)
    check("on again: loaded afresh", REG.module("ffmpeg")._OFF == [False])


def test_ffmpeg_ends():
    print("FFmpeg's live video, while the plugin changes")
    here = os.path.dirname(HERE)
    if os.name == "nt":
        print("  skip  a stand-in program (a shell script)")
        return
    for what in ("uninstalled", "updated", "an update that fails",
                 "turned off"):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "ffmpeg")
            shutil.copytree(os.path.join(here, "plugins", "ffmpeg"), home)
            os.makedirs(os.path.join(home, "bin"))
            prog = os.path.join(home, "bin", "ffmpeg")
            with open(prog, "w") as f:
                f.write("#!/bin/sh\nwhile :; do echo x; sleep 0.1; done\n")
            os.chmod(prog, 0o755)
            reg = pn.extensions.Registry(tmp, dev=False)
            reg.configure(tmp)
            entry = dict(reg.catalog["ffmpeg"], files={}, builds=None)
            reg.catalog["ffmpeg"] = entry
            for n, _d, names in os.walk(home):
                for x in names:
                    with open(os.path.join(n, x), "rb") as f:
                        data = f.read()
                    entry["files"][os.path.relpath(os.path.join(n, x), home)
                                   ] = hashlib.sha256(data).hexdigest()
            mod, alive, got = reg.module("ffmpeg"), [0.], []

            def watch():
                for piece in mod._stream([], lambda: False, 20., "", alive):
                    got.append(piece)
                    alive[0] = time.monotonic()
                got.append(None)
            t = threading.Thread(target=watch, daemon=True)
            t.start()
            end = time.monotonic() + 10
            while not got and time.monotonic() < end:
                time.sleep(0.05)
            running = list(mod._RUNNING)
            if what == "uninstalled":
                reg.remove("ffmpeg")
            elif what == "turned off":
                reg.set_enabled("ffmpeg", False)
            elif what == "updated":
                reg.put("ffmpeg", {"__init__.py": b"NEW = 1\n"})
            else:
                with mock.patch.object(reg, "_write",
                                       side_effect=OSError("disk full")):
                    try:
                        reg.put("ffmpeg", {})
                    except OSError:
                        pass
            ended = [p.poll() is not None for p in running]
            t.join(5)
            check(f"{what}: the program has ended by then, and the video",
                  bool(got) and ended == [True] and got[-1] is None,
                  (len(got), ended))
            if what == "an update that fails":
                now = reg.module("ffmpeg")
                check("...and the version that stays works", now is not None
                      and now is not mod and now._OFF == [False], now)


async def test_changed_rows():
    print("Uninstalled: what was changed in its own notifications stays")
    cfg = pn.cfgmod
    s = cfg.defaults("U1")
    s["destinations"] = [
        dict(cfg.DEST_DEFAULTS, id="a", type="ntfy", name="Phone"),
        dict(cfg.DEST_DEFAULTS, id="m", type="email", name="Mail")]

    def changed(ext="obico"):
        return cfg.changed_plugin_rows(s, ext)
    check("as it comes: none", changed() == [], changed())
    s["rows"]["print_failure"]["to"] = ["m", "a"]
    s["rows"]["obico_unwatched"]["to"] = cfg.row_to(s, dict(
        cfg.row_default("obico_unwatched"), to=None), "obico_unwatched")
    check("the default's destinations, chosen by hand: none",
          changed() == [], changed())
    s["rows"]["print_failure"]["to"] = ["a"]
    check("another destination", changed() == ["print_failure"], changed())
    s["rows"]["print_failure"]["to"] = None
    s["rows"]["obico_unwatched"]["priority"] = "min"
    check("another priority", changed() == ["obico_unwatched"], changed())
    s["rows"]["obico_unwatched"]["priority"] = cfg.row_default(
        "obico_unwatched")["priority"]
    s["templates"]["print_failure"] = {"title": "Mine"}
    s["templates"]["error"] = {"title": "Mine too"}
    check("another text; no other notification's", changed()
          == ["print_failure"] and changed("afc") == [], changed())

    class Request(dict):
        def get_args(self):
            return dict(self)

        def get_action(self):
            return "POST"
    reg = pn.extensions.REGISTRY
    with tempfile.TemporaryDirectory() as d:
        _, c = tp.make({}, {})
        c.settings, asked, removed = s, [], []

        async def forget(ext_id):
            asked.append(ext_id)
        c.forget_plugin_rows = forget
        was, reg.remove = reg.remove, removed.append
        try:
            got = await c._ep_extensions(Request(action="remove", id="obico"))
            check("uninstalled: nothing is deleted", removed == ["obico"]
                  and asked == [] and not got.get("error"), got.get("error"))
            for no in ("true", 1, "false"):
                await c._ep_extensions(Request(action="remove", id="obico",
                                               delete_notes=no))
            check("...nor by anything but a plain yes", asked == [], asked)
            await c._ep_extensions(Request(action="remove", id="obico",
                                           delete_notes=True))
            check("asked to: they go", asked == ["obico"], asked)
            row = next(x for x in got["extensions"] if x["id"] == "obico")
            check("the page is told which", [n["name"] for n in
                                             row["changed_notes"]]
                  == ["🕵️ Possible print failure"], row["changed_notes"])
        finally:
            reg.remove = was
        await c.close()
        # Kept through saves and restarts while it isn't installed
        store = cfg.Store(d, d, "Printer")
        s["destinations"], s["rows"]["obico_unwatched"]["to"] = [], None
        env = cfg.Env(rows_missing=set(cfg.PLUGIN_ROWS))
        store.save(cfg.validate({}, s, env))
        again = cfg.Store(d, d, "Printer").load()
        store.save(cfg.validate({"rows": {"error": {"priority": "max"}}},
                                again, env))
        last = cfg.Store(d, d, "Printer").load()
        check("kept through saves without the plugin", last["templates"].get(
            "print_failure", {}).get("title") == "Mine", last["templates"])


async def test_uninstalled_rows():
    print("Deleted when asked to: its own notifications, no others")
    with tempfile.TemporaryDirectory() as d:
        store = pn.cfgmod.Store(d, d, "Printer")
        s = pn.cfgmod.defaults("U1")
        s["rows"]["print_failure"]["priority"] = "min"
        s["rows"]["error"]["priority"] = "min"
        s["templates"]["print_failure"] = {"title": "Mine"}
        _, c = tp.make({}, {})
        c.store, c.settings, c.env = store, s, pn.cfgmod.Env()
        store.save(s)
        saved = {}

        async def keep(data, own_only=False):
            saved.update(data(s))
        c._save = keep

        async def same():
            pass
        c._refresh = same
        await c.forget_plugin_rows("obico")
        check("Obico's two, at their defaults, no others", sorted(
            saved["rows"]) == ["obico_unwatched", "print_failure"]
            and saved["rows"]["print_failure"]["priority"] == "high"
            and saved["templates"] == {"print_failure": None,
                                       "obico_unwatched": None}, saved)
        now = pn.cfgmod.validate(saved, s, c.env)
        check("...as they are then kept", "print_failure"
              not in now["templates"] and now["rows"]["print_failure"][
                  "priority"] == "high" and now["rows"]["error"][
                  "priority"] == "min", now["templates"])
        saved.clear()
        await c.forget_plugin_rows("afc")
        check("a plugin without any: nothing is saved", saved == {})
        await c.close()


async def main():
    await tp.make({}, {})[1].close()
    test_which()
    await test_switch()
    test_ffmpeg()
    test_ffmpeg_ends()
    await test_changed_rows()
    await test_uninstalled_rows()


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
