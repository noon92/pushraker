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
import json
import os
import sys
import tempfile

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


async def test_uninstalled_rows():
    print("Uninstalled: its own notifications go with it")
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
    await test_uninstalled_rows()


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
