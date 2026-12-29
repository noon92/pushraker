#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Plugins' errors, missing values in templates, custom notifications while
the printer doesn't answer, what services answer, installs.

  python3 tests/test_plugin_fixes.py
"""

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
os.environ.pop("PUSHRAKER_PARITY", None)
import test_pushraker as tp  # noqa: E402
os.environ.pop("PUSHRAKER_PARITY", None)
from pushraker import engine, extensions, lowprio, selfupdate  # noqa: E402

pn = tp.pn
STATE = tp.STATE
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:500]}")


def world(row="error", conf=None):
    tp.reset_world()
    log = []
    server, c = tp.make(conf or {}, {
        row: [("ntfy", tp.FakeService(log, "ntfy"), False)]})
    c.settle_time = 0.05
    return log, server, c


def done(c):
    for t in list(c._tasks):
        t.cancel()


HUB = "Hub is not clearing, filament may be stuck in hub"
LOAD = ("lane3 FAILED TO LOAD, CHECK FILAMENT AT TRIGGER\n||==>--||----||\n"
        "TRG   LOAD   HUB    TOOL")


class AFC:
    """AFC's messages as AFC keeps them: the status shows the oldest until
    it's cleared; an error goes to the console too."""

    def __init__(self, server, c):
        self.server, self.c = server, c
        self.queue, self.error_state = [], False

    async def show(self):
        text, kind = self.queue[0] if self.queue else ("", "")
        STATE["AFC"] = {"message": {"message": text, "type": kind},
                        "error_state": self.error_state}
        self.c._status["AFC"] = STATE["AFC"]
        await self.c._on_status_update({"AFC": STATE["AFC"]}, 0)

    async def warn(self, text):
        self.queue.append((text, "warning"))
        await self.show()

    async def fail(self, text):
        self.server.handlers["server:gcode_response"]("!! " + text)
        self.queue.append((text, "error"))
        self.error_state = True
        await self.show()

    async def clear(self):
        self.queue.pop(0)
        await self.show()


async def test_afc():
    print("AFC: an error behind a message nobody cleared")
    log, server, c = world()
    c.printer.mmu_mods = [tp._ext("afc")]
    afc = AFC(server, c)
    await afc.show()
    await afc.warn("Something to look at")
    await afc.fail(HUB)
    await parts.pause(2.4)
    check("an error behind a warning: sent, in plain words",
          len(log) == 1 and "The hub isn't clearing" in log[0]["body"], log)
    await afc.fail(LOAD)
    await parts.pause(2.4)
    check("...and one behind that error",
          len(log) == 2 and "lane3: the filament didn't load"
          in log[-1]["body"], log)
    c.repeat_interval = 0.      # (however much later they're cleared)
    await afc.clear()
    await afc.clear()
    await parts.pause(2.4)
    check("...neither again when the messages before it are cleared",
          len(log) == 2, [e["body"] for e in log])
    await afc.clear()
    await afc.fail(HUB)
    await parts.pause(2.4)
    check("...the same error later: its own notification, once",
          len(log) == 3, [e["body"] for e in log])
    server.handlers["server:gcode_response"](
        "!! Cannot eject lane while printer is printing")
    await parts.pause(2.4)
    check("...an answer to a command typed wrong: not sent", len(log) == 3)

    # What the pause says, and that the error isn't sent beside it
    log.clear()
    c._afc_on = True
    c._faults_sent.clear()
    c._console_errors.clear()
    getattr(c, "_mmu_console", []).clear()
    afc.queue = []
    await afc.show()
    await afc.warn("Something to look at")
    await afc.fail(LOAD)
    why = await c._pause_reason()
    check("a pause gives the error as its reason, not the old warning",
          why["reason"].startswith("lane3: the filament didn't load")
          and why["reason_source"] == "afc", why)
    await parts.pause(2.4)
    check("...and the error isn't sent a second time", not log, log)
    c._console_errors.clear()
    getattr(c, "_mmu_console", []).clear()
    why = await c._pause_reason()
    check("a warning is never the reason", why["reason"] == "", why)
    afc.queue, afc.error_state = [(HUB, "error")], False
    await afc.show()
    why = await c._pause_reason()
    check("nor an old error, once AFC is over it", why["reason"] == "", why)
    done(c)


async def test_ace_labels():
    print("multiACE: a slot whose filament only its owner entered")
    brown = [0x7A, 0x4A, 0x1E]
    bare = ("ready", "", [0, 0, 0])
    slots = [("ready", "PETG", brown), bare, ("empty", "", [0, 0, 0]),
             ("ready", "PLA", brown)]
    ace = tp._ext("ace")

    def unsure(st, ch=3):
        return ace.quad_replenish(st, ch)["unsure"]
    check("it could match: not known", unsure(tp.ace_state(slots))
          and ace.candidates(tp.ace_state(slots), 3) == [])
    check("...not when Quad Replenish is off, or every slot is known or "
          "empty", not unsure(tp.ace_state(slots, quad=False))
          and not unsure(tp.ace_state([slots[0], slots[2], slots[2],
                                       slots[3]])))
    other = tp.ace_state([bare] + [slots[0]] * 3, head=1, src_slot=1,
                         mode="multi", units=2)
    check("...nor by a slot Quad Replenish doesn't look at",
          not unsure(other, 1))
    for row, bodies in (("slot_empty", ("feeding Toolhead 4, has run out",)),
                        ("spool_switch", ("To ACE 1 slot",))):
        log, server, c = world(row)
        STATE["print_task_config"] = dict(tp.ACE_PTC)
        STATE["ace"] = tp.ace_state(slots)
        await tp.start_job(server)
        await parts.pause(0.2)
        if row == "slot_empty":
            STATE["ace"]["aces"][0]["slots"][3]["status"] = "empty"
            await c._on_status_update(
                {"ace": {"aces": STATE["ace"]["aces"]}}, 0)
        else:
            await c._ace_switch_alert(3, (0, 2), (0, 3))
        await parts.pause(0.4)
        body = log[0]["body"] if log else ""
        check(f"{row}: Quad Replenish is on, no word of no match or of a "
              "pause", bodies[0] in body and body.endswith(
                  "Quad Replenish is on.") and "No matching" not in body
              and "pause" not in body, body)
        event = c._qr_event(3)
        check("...and for a template", event == {"on": True, "where": None}
              and c._ace_none_lines(3) == ["Quad Replenish is on."]
              and c._ace_next_lines(3, "it pauses.")
              == ["Quad Replenish is on."], event)
        done(c)


async def test_dryer_names():
    print("Happy Hare: a dryer by the names its owner chose")
    rows = ("dryer_done", "dryer_humid")
    for unit, heater, sensor, chip, on in (
            # Happy Hare's own example, a sensor and its chip
            ("unit0", "heater_generic MMU_heater",
             "temperature_sensor MMU_enclosure", "aht10 MMU_enclosure", True),
            ("vvd", "heater_generic vvd_heater", "bme280 box", "bme280 box",
             True),
            # The Qidi Box, on a Happy Hare that names only the heater
            ("unit0", "heater_generic unit0_heater", "", "aht10 unit0_Env",
             True),
            # No dryer: a heater that is something else's
            ("unit0", "", "", "aht10 room", False)):
        tp.reset_world()
        STATE.update({
            "mmu": {"drying": [None], "drying_state": ["", ""], "gate": -1,
                    "num_gates": 2},
            "mmu_machine": {"num_units": 1, "unit_0": {
                "name": unit, "num_gates": 2, "first_gate": 0,
                "filament_heater": heater, "environment_sensor": sensor}},
            heater or "heater_generic other": {"temperature": 25.,
                                               "target": 0.},
            chip: {"temperature": 25., "humidity": 20.}})
        if sensor and sensor != chip:
            STATE[sensor] = {"temperature": 25.}
        log = []
        server, c = tp.make({"dryer_humidity": "40"}, {
            r: [("ntfy", tp.FakeService(log, "ntfy"), False)] for r in rows})
        await server.handlers["server:klippy_ready"]()
        offered = not set(rows) & set(c.printer.rows_unavailable)
        check(f"{unit}, {heater or 'no heater'}: "
              + ("watched, its notifications offered" if on else "nothing"),
              len(c._dryers) == int(on) and offered == on
              and [w.adapter.env for w in c._dryers] == [chip] * on,
              (c._dryers and vars(c._dryers[0].adapter), offered))
        if on:
            await c._on_status_update({"mmu": {
                "drying": [{"temp": 50.}], "drying_state": ["active"] * 2}},
                0.)
            await c._on_status_update({"mmu": {
                "drying": [None], "drying_state": ["complete"] * 2}}, 0.)
            await c._on_status_update({chip: {"humidity": 70.}}, 0.)
            for _ in range(50):
                await parts.pause(0.1)
                if len(log) == 2:
                    break
            check("...drying done and humidity high are sent", sorted(
                "done" in e["title"] for e in log) == [False, True],
                [e["title"] for e in log])
        done(c)
    tp.reset_world()


async def test_dryer_gates():
    print("Happy Hare: a heater for each gate; AFC's dryer")
    hs = [f"heater_generic MMU_heater_{i}" for i in range(4)]
    es = [f"temperature_sensor MMU_env_{i}" for i in range(4)]
    chips = [f"aht10 MMU_env_{i}" for i in range(4)]
    rows = ("chamber_waiting", "chamber_reached", "chamber_fault",
            "dryer_done", "dryer_humid")
    tp.reset_world()
    STATE.update({
        "mmu": {"drying": [None], "drying_state": [""] * 4, "gate": -1,
                "num_gates": 4, "gate_status": [1] * 4,
                "gate_color": ["lightblue", "FF0000", "", "#00ff00"],
                "gate_color_rgb": [[.678, .847, .902], [1., 0., 0.],
                                   [0., 0., 0.], [0., 1., 0.]]},
        "mmu_machine": {"num_units": 1, "unit_0": {
            "name": "EMU", "num_gates": 4, "first_gate": 0,
            "filament_heaters": hs, "environment_sensors": es}},
        **{h: {"temperature": 25., "target": 0.} for h in hs},
        **{e: {"temperature": 25.} for e in es},
        **{e: {"temperature": 25., "humidity": 20. + i}
           for i, e in enumerate(chips)}})
    log = []
    server, c = tp.make({"dryer_humidity": "40"}, {
        r: [("ntfy", tp.FakeService(log, "ntfy"), False)] for r in rows})
    await server.handlers["server:klippy_ready"]()
    check("no chamber heater; one dryer, its notifications offered",
          c.printer.chamber_heaters() == [] and len(c._dryers) == 1
          and not {"dryer_done", "dryer_humid"}
          & set(c.printer.rows_unavailable), c.printer.chamber_heaters())
    await c._on_status_update({"mmu": {
        "drying": [{"temp": 50.}],
        "drying_state": ["", "active", "active", ""]}}, 0.)
    await c._on_status_update({hs[2]: {"temperature": 51.}}, 0.)
    w = c._dryers[0]
    now = w.adapter.chambers(w.adapter.view(c._status))[""]
    check("the gates that dry: the hottest, the most humid", now["drying"]
          and (now["temperature"], now["humidity"]) == (51., 22.), now)
    await c._on_status_update({"mmu": {
        "drying": [None], "drying_state": ["", "complete", "canceled", ""]}},
        0.)
    await parts.pause(1.)
    check("done, one of them canceled: told once",
          ["done" in e["title"] for e in log] == [True],
          [e["title"] for e in log])
    out = await c._render_template(
        "{% for s in mmu.happy_hare.EMU.slots %}{{ s.color }};{% endfor %}")
    check("a colour by its name is its RRGGBB",
          out == "add8e6;ff0000;;00ff00;", out)
    done(c)
    tp.reset_world()
    from pushraker import printers
    p = printers.Printer(["heater_generic Vivid_1_dryer",
                          "heater_generic chamber",
                          "heater_generic chamber_dryer"])
    check("AFC's Vivid_1_dryer isn't the chamber's heater",
          p.chamber_heaters() == ["heater_generic chamber",
                                  "heater_generic chamber_dryer"],
          p.chamber_heaters())


# Every name docs/writing-plugins.md has a plugin define, each raising
RAISES = {
    "mmu_fields": "def mmu_fields(objects): return objects['mybox']",
    "mmu_units": "def mmu_units(status, objects): raise KeyError('u')",
    "mmu_error": "def mmu_error(status): raise KeyError('e')",
    "tool_spools": "def tool_spools(status, objects): raise KeyError('s')",
    "plain_text": "def plain_text(text): raise KeyError('p')",
    "pause_text": "def pause_text(text): raise KeyError('a')",
    "console_error": "def console_error(response): raise KeyError('c')",
    "dryer_adapters": "def dryer_adapters(objects): raise KeyError('d')",
    "chambers": """
class Dryer:
    object, name, fields = "mybox", "Box", ["x"]
    def chambers(self, st): raise KeyError("h")
    connected = error = chambers
def dryer_adapters(objects): return [Dryer()]""",
}
WHOLE = """
MMU_TYPE = "mybox"
def mmu_fields(objects): return {"mybox": ["x"]}
def mmu_units(status, objects): return []
"""


async def test_broken_plugin():
    print("A third-party plugin that fails: every notification still sent")
    reg = extensions.REGISTRY
    home = tempfile.mkdtemp()
    folder = os.path.join(home, "third_party", "mybox")
    os.makedirs(folder)
    with open(os.path.join(folder, "plugin.json"), "w") as f:
        json.dump({"id": "mybox", "name": "My box", "version": "1",
                   "match": {"objects_all": ["mybox"]}}, f)
    was = reg.install_dir
    try:
        for hook, code in list(RAISES.items()) + [
                ("all of them", "\n".join(RAISES.values()))]:
            with open(os.path.join(folder, "__init__.py"), "w") as f:
                f.write(WHOLE + code + "\n")
            reg.forget("mybox")
            log, server, c = world("complete")
            reg.install_dir = home
            STATE["mybox"] = {"x": 1}
            why = ""
            try:
                await tp.start_job(server)
                here = reg.module("mybox") is not None
                server.handlers["server:gcode_response"]("!! x")
                await c._on_status_update({"mybox": {"x": 2}}, 0)
                STATE["print_stats"] = tp.ps("complete")
                await server.handlers["job_state:state_changed"](
                    tp.JobEvent.COMPLETE, {}, STATE["print_stats"])
                for _ in range(50):
                    await parts.pause(0.1)
                    if log:
                        break
            except Exception as e:
                here, why = True, repr(e)
            check(f"{hook}: the plugin is loaded, Print complete is sent",
                  here and not why and len(log) == 1,
                  (here, why, [e["title"] for e in log]))
            done(c)
    finally:
        reg.install_dir = was
        reg.forget("mybox")
        STATE.pop("mybox", None)


async def test_loose_cable():
    print("A BMCU run by AFC: a USB connection that comes and goes")
    log, _server, c = world()
    c.printer.mmu_mods = [tp._ext("afc")]
    lost = {"message": "lane1 BMCU not connected (/dev/serial/x)",
            "type": "error"}

    async def link(err):
        now = {"message": err or {"message": "", "type": ""}}
        c._status["AFC"] = now
        await c._on_status_update({"AFC": now}, 0)
    await link(None)
    for _ in range(5):
        await link(lost)
        await link(None)
    await parts.pause(2.4)
    check("lost five times within a second: one Error", len(log) == 1, log)
    log.clear()
    for key in list(c._faults_sent):
        c._faults_sent[key] -= c.repeat_interval + 1
    await link(lost)
    await parts.pause(2.4)
    check("...again once the repeat interval is over", len(log) == 1, log)
    done(c)


def test_missing():
    print("Templates: a value that isn't there")
    view = engine.View(lambda p: None, lambda p: False, lambda p: None, [],
                       "job")

    def shows(text):
        try:
            return engine.render(text, {"job": view, "printer": {}})
        except engine.TemplateError as e:
            return f"ERROR {e}"
    formats = ["|int", "|float", "|abs"] + [
        pn.tp.jinja_filter(v, f) for v, f in (
            (60.2, "0"), (60.2, "1"), (60.2, "2"), (0.4, "pct"),
            (pn.tp.Duration(60), "H:MM"),
            (pn.tp.ToolName("extruder1", 2), "T#"), ([1.5], "0"),
            ([1.5], "line"))]
    for f in formats:
        got = [shows("{{ job.a%s }}" % f),
               shows("{{ printer.heater_bed.temperature%s }}" % f)]
        check(f"{f}: n/a", got == ["n/a", "n/a"], got)
    check("...a default given to int or float is used",
          [shows("{{ job.a|int(3) }}"), shows("{{ job.a|float(default=2.5)"
                                              " }}")] == ["3", "2.5"])
    check("...a value there is worked out as before",
          [shows(t) for t in ("{{ '7.9'|float|int }}", "{{ 'x'|int }}",
                              "{{ 'x'|int(4) }}", "{{ '1f'|int(0, 16) }}")]
          == ["7", "0", "4", "31"])
    check("...and is false in an if",
          shows("{% if job.a|int > 5 %}a{% else %}b{% endif %}") == "b")


def custom(c, when, contents="x"):
    c.settings = dict(c.settings or pn.cfgmod.defaults("U1"),
                      custom=pn.cfgmod.clean_custom([
                          {"name": "x", "when": when, "title": "T",
                           "contents": contents}]))
    return c.settings["custom"][0]


async def test_no_answer():
    print("Custom notifications: a look the printer doesn't answer")
    log, server, c = world("custom_x")
    STATE["heater_bed"] = {"temperature": 25., "target": 0.}
    await server.handlers["server:klippy_ready"]()
    real = tp.Klippy.query_objects

    async def nothing(*_a, **_k):
        return {}

    async def look(answers=True):
        tp.Klippy.query_objects = real if answers else nothing
        try:
            await c._custom_check()
        finally:
            tp.Klippy.query_objects = real
        await parts.pause(0.1)
    custom(c, "printer.heater_bed.temperature < 40 and "
              "not printer.heater_bed.target")
    await look()
    await look(False)
    await look()
    check("true before and after: not sent", not log, log)
    # One answer that is late, the next one quick
    limit, pn.DATA_QUERY_TIMEOUT = pn.DATA_QUERY_TIMEOUT, .2
    left = [1]

    async def late_once(self, *a, **k):
        if left:
            left.pop()
            await parts.pause(1.)
        return await real(self, *a, **k)
    tp.Klippy.query_objects = late_once
    try:
        await c._custom_check()
    finally:
        tp.Klippy.query_objects = real
    check("...one answer late: that look says nothing", not left
          and c._custom_was.get("x") is True, c._custom_was)
    await look()
    check("...and nothing is sent after it", not log, log)
    # The toolhead in use, asked for late: the last one known
    c._status["toolhead"]["extruder"] = "extruder2"
    left.append(1)
    tp.Klippy.query_objects = late_once
    try:
        got = await c._current_extruder()
    finally:
        tp.Klippy.query_objects = real
        pn.DATA_QUERY_TIMEOUT = limit
    check("...extruders.current: still the same toolhead",
          got == "extruder2", got)
    log.clear()
    c._custom_sent.clear()
    STATE["heater_bed"] = {"temperature": 60., "target": 60.}
    await look()
    await look(False)
    STATE["heater_bed"] = {"temperature": 30., "target": 0.}
    await look()
    check("...what turned true meanwhile is sent at the next look",
          len(log) == 1, log)
    log.clear()
    c._custom_was.clear()
    c._custom_sent.clear()
    STATE["heater_bed"] = {"temperature": 60., "target": 60.}
    custom(c, "not printer.heater_bed.target")
    await look()
    await look(False)
    check("a condition with not: not sent during the gap", not log, log)
    log.clear()
    c._custom_was.clear()
    c._custom_sent.clear()
    custom(c, "not extruders[0].target")
    STATE["extruder"] = {"temperature": 200., "target": 200.}
    await look()
    await look(False)
    check("...nor one that reads a toolhead", not log, log)
    c._custom_was.clear()
    custom(c, "not printer.nothing_like_it.target")
    await look()
    check("an object this printer hasn't got: looked at all the same",
          c._custom_was.get("x") is True, c._custom_was)
    # Klipper starting: every temperature reads 0, so only conditions that
    # don't read the printer are looked at (alone)
    looks = []

    async def note(alone=False):
        looks.append(alone)
    c._custom_check = note
    c._ready_once = True
    turns = []
    # (never more often than every 0.2 s by itself)
    with mock.patch.object(c, "_custom_sleep",
                           lambda: turns.append(1) or 0.01):
        for state in ("startup", "ready"):
            looks.clear()
            turns.clear()
            with mock.patch.object(pn.compat, "klippy_state",
                                   lambda _s, state=state: state):
                task = asyncio.ensure_future(c._custom_watch())
                await tp.came(lambda: len(turns) > 5)
                task.cancel()
            check(f"Klipper {state}: " + (
                "looked at" if state == "ready" else
                "only those that don't read the printer"),
                  len(turns) > 5 and set(looks) == {state != "ready"},
                  (looks, turns))
    done(c)


async def test_preview_zone():
    print("Preview: a time zone the template sets")
    log, server, c = world("custom_x", {"timezone": "UTC"})
    await server.handlers["server:klippy_ready"]()
    zone = '{% set timezone = "Asia/Tokyo" %}'
    show = "{{ event.time.timezone }}"
    for what, title, contents in (
            ("contents", "a " + show, zone + show),
            ("title", zone + "a " + show, show)):
        log.clear()
        x = dict(custom(c, "", contents), title=title)
        c.settings["custom"] = [x]
        got = await c._ep_preview(tp.WebRequest("POST", {
            "key": "custom_x", "title": title, "contents": contents}))
        await c._send_custom(x, "gcode")
        await parts.pause(0.2)
        check(f"set in the {what}: both as they're sent",
              log and (got["title"], got["text"], got["error"])
              == (log[0]["title"], log[0]["body"], None)
              and got["text"] == "Asia/Tokyo"
              and got["title"] == "a Asia/Tokyo", (got, log))
    got = await c._ep_preview(tp.WebRequest("POST", {
        "key": "custom_x", "title": "{{", "contents": zone + show}))
    check("...a mistake in the title is still said",
          (got["error"] or {}).get("field") == "title", got)
    done(c)


class Answer:
    def __init__(self, code, data):
        self.status_code, self._data = code, data
        self.text = json.dumps(data)
        self.content = self.text.encode()
        self.headers, self.ok = {}, code < 400

    def json(self):
        return self._data


async def test_refusals():
    print("What each service answers when it refuses")
    import requests
    _log, _server, c = world()
    calls, answer = [], [None]

    def fake(*a, **k):
        calls.append(a)
        return answer[0]
    hook = "discordwh://123456789012345678/abcdefghijklmnopqrstuvwxyz"
    dm = "discorddm://%s.bbbbbb.%s@123456789012345678" % ("a" * 24, "c" * 30)
    pover = "pover://%s@%s" % ("u" * 30, "a" * 30)
    tgram = "tgram://123456789:%s/12345?format=html&image=no" % ("a" * 35)
    image = os.path.join(tempfile.mkdtemp(prefix="plugfix_"), "p.jpg")
    with open(image, "wb") as f:
        f.write(b"\xff\xd8\xff\xe0" + b"0" * 64)
    with mock.patch.object(requests, "post", fake), \
            mock.patch.object(requests, "get", fake), \
            mock.patch.object(requests, "request", fake), \
            mock.patch.object(pn, "SEND_RETRY_DELAYS", (0, 0, 0, 0)):
        for ch, url, code, data, picture, tries, cause in (
                ("discord", hook, 401, {"code": 50027}, None, 1,
                 "401 Unauthorized"),
                ("discord", hook, 404, {"code": 10015}, None, 1,
                 "404 Not Found"),
                ("discord", hook, 429, {"message": "slower"}, None, 5,
                 "429 Too Many Requests"),
                ("discord", hook, 500, {}, None, 5,
                 "500 Internal Server Error"),
                ("discord", dm, 401, {"code": 0}, None, 1,
                 "401 Unauthorized"),
                ("discord", dm, 403, {"code": 50007}, None, 1,
                 "403 Forbidden"),
                ("pushover", pover, 400, {"status": 0}, None, 1,
                 "400 Bad Request"),
                # (the second without the picture)
                ("pushover", pover, 400, {"status": 0}, image, 2,
                 "400 Bad Request"),
                ("pushover", pover, 429, {}, None, 5,
                 "429 Too Many Requests"),
                ("telegram", tgram, 401, {"ok": False}, None, 1,
                 "401 Unauthorized")):
            ap = pn.sending.Services()
            assert ap.add(url), url
            for service in ap:
                service.request_rate_per_sec = 0
            calls.clear()
            pn.discord._dm_channels.clear()
            answer[0] = Answer(code, data)
            told, result = [], {}
            c._pushraker_error = lambda *a, _t=told, **k: _t.append(a[1])
            dest = pn.Destination(ch, ap, False, ch)
            t = c._reserve(ch, "error")
            ok = await c._attempts("error", dest, t, "t", "b", {}, picture,
                                   result)
            await t.gate.done(t.ticket)
            check(f"{url[:9]} {code}{' with a picture' if picture else ''}: "
                  f"{tries} tr{'y' if tries == 1 else 'ies'}, says why",
                  not ok and result["attempts"] == tries
                  and told == [cause], (result, told, len(calls)))
    done(c)


class Server(threading.Thread):
    """Answers every request with `size` bytes; sent: how many went."""

    def __init__(self, size, code=200):
        super().__init__(daemon=True)
        self.size, self.code, self.sent = size, code, 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.start()

    def run(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.sent = 0
            conn.settimeout(10)
            try:
                # (the whole request: closing with some of it unread
                # resets the connection, and the answer is lost)
                ask = b""
                while b"\r\n\r\n" not in ask:
                    ask += conn.recv(65536)
                head, _, body = ask.partition(b"\r\n\r\n")
                size = re.search(rb"(?i)content-length: *(\d+)", head)
                left = int(size.group(1)) - len(body) if size else 0
                while left > 0:
                    left -= len(conn.recv(65536))
                conn.sendall(b"HTTP/1.1 %d X\r\nContent-Type: application/"
                             b"json\r\nConnection: close\r\nContent-Length: "
                             b"%d\r\n\r\n" % (self.code, self.size))
                block = b" " * 65536
                while self.sent < self.size:
                    n = min(len(block), self.size - self.sent)
                    conn.sendall(block[:n])
                    self.sent += n
            except OSError:
                pass
            conn.close()


async def test_huge_answers():
    print("A destination that answers with 50 MB: only its start is read")
    import requests
    big = Server(50 << 20)
    kept = []
    real = requests.Session.send

    def send(self, *a, **k):
        r = real(self, *a, **k)
        kept.append(len(r.content))
        return r
    # As the component makes them, from its settings' addresses
    tp.reset_world()
    at = f"127.0.0.1:{big.port}"
    urls = {"webhook": f"json://{at}/hook",
            "ntfy": f"ntfy://{at}/topic",
            "ntfy, with a token": f"pntfy://{at}/topic?secure=no&token=x",
            "Gotify": f"gotify://{at}/tokentokentoken"}
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="U1", settings="options",
        error="\n".join(f"none, {u}" for u in urls.values()))))
    dests = c.rows["error"][1]
    check("the four destinations are there", len(dests) == 4, dests)
    with mock.patch.object(requests.Session, "send", send):
        for name, dest in zip(urls, dests):
            kept.clear()
            await dest.ap.async_notify(title="t", body="b")
            await parts.pause(0.2)
            check(f"{name}: 64 kB kept, the rest never fetched",
                  kept == [65536] and big.sent < 20 << 20,
                  (kept, big.sent))
        # Moonraker's own [notifier]: the same requests, in the same process
        few = Server(1 << 20)
        kept.clear()
        await asyncio.get_running_loop().run_in_executor(
            None, lambda: requests.post(f"http://127.0.0.1:{few.port}/hook"))
        check("whoever else sends with requests gets its answers whole",
              kept == [1 << 20], kept)
        # A short answer is as it was
        small = Server(20)
        kept.clear()
        ap = pn.sending.Services()
        ap.add(f"json://127.0.0.1:{small.port}/hook")
        ok = await ap.async_notify(title="t", body="b")
        check("a short answer: whole, and sent", ok and kept == [20],
              (ok, kept))
        no = Server(50 << 20, 500)
        ap = pn.sending.Services()
        ap.add(f"json://127.0.0.1:{no.port}/hook")
        ok = await ap.async_notify(title="t", body="b")
        check("a refusal with a huge page: not sent", not ok, ok)
    done(c)


async def test_two_versions():
    print("Two versions of Pushraker one after the other in one process")
    import types
    import requests
    from requests.adapters import HTTPAdapter
    from pushraker import answers
    source = open(answers.__file__, encoding="utf-8").read()

    def version(marks):
        """answers.py as another version has it, loaded anew."""
        m = types.ModuleType("pushraker.answers")
        m.__package__, m.__file__ = "pushraker", answers.__file__
        text = source
        if marks == "old":
            # (up to 0.5.0b4: its mark is "pushraker", and what has it is
            # taken for its own)
            text = source.replace(
                'getattr(real, "pushraker_thread", None) is _here',
                'getattr(real, "pushraker", False)').replace(
                "send.pushraker_thread = _here", "send.pushraker = True"
                ).replace("real = _own(real)", "pass").replace(
                "begin = _own(HTTPConnection.getresponse)",
                "begin = HTTPConnection.getresponse")
            assert text != source
        exec(compile(text, answers.__file__, "exec"), m.__dict__)
        return m
    big = Server(4 << 20)
    was = HTTPAdapter.send

    def kept(m):
        with m.limited():
            return len(requests.post(f"http://127.0.0.1:{big.port}/").content)
    loop = asyncio.get_running_loop()
    try:
        for order in (("old", "new", "old", "new"), ("new", "old", "new")):
            for n, which in enumerate(order):
                got = await loop.run_in_executor(None, kept, version(which))
                check(f"{' > '.join(order[:n + 1])}: 64 kB kept",
                      got == 65536, got)
    finally:
        HTTPAdapter.send = was


async def test_elsewhere():
    print("Gotify's key goes to its own server only, encrypted as it was")
    from pushraker import answers
    import types
    for at, to, there in (
            ("https://g.example/message", "/x", False),
            ("http://g.example/message", "https://g.example/message", False),
            ("https://g.example/message", "http://g.example/message", True),
            ("https://g.example/message", "https://g.example:81/x", True),
            ("https://g.example/message", "https://h.example/x", True)):
        got = answers._elsewhere(
            types.SimpleNamespace(url=at, headers={"X-Gotify-Key": "k"}),
            types.SimpleNamespace(headers={"Location": to}))
        check(f"{at} to {to}: {'not ' if there else ''}followed",
              got is there, got)


def test_windows():
    print("Off the printer on Windows: a program can be started")
    ran = []

    def run(cmd, **k):
        ran.append(k)
        if k.get("preexec_fn") is not None:
            raise ValueError("preexec_fn is not supported on Windows "
                             "platforms")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")
    tmp = tempfile.mkdtemp(prefix="plugfix_")
    reg = extensions.Registry(tmp, dev=False, catalog={"creality": {
        "id": "creality", "kind": "harness", "standalone_requires": [
            {"pip": "nothing-here", "import": "nothing_here_x"}]}})
    # (not os.name itself: tempfile and pathlib read it too)
    windows = mock.Mock(wraps=os)
    windows.name = "nt"
    # (a Pushraker of its own to update: the version before is kept beside
    # it, and this one's folder is the other tests' too)
    here = os.path.join(tmp, "site", "pushraker")
    os.makedirs(here)
    with open(os.path.join(here, "__init__.py"), "w") as f:
        f.write('__version__ = "0.0.1"\n')
    with mock.patch.object(lowprio, "os", windows), \
            mock.patch.object(selfupdate, "package_dir", lambda: here), \
            mock.patch.object(subprocess, "run", run):
        got = reg.requirements_for("creality", [], force=True)
        check("a harness's Python package is installed",
              got == ["nothing-here"], got)
        try:
            selfupdate._pip("0.0.0")
        except ValueError as e:
            check("an update", False, e)
    check("...and an update, both at the lowest priority",
          len(ran) >= 2 and all(k.get("creationflags") for k in ran), ran)
    check("elsewhere: as before", getattr(lowprio, "started", dict)()
          == {"preexec_fn": lowprio.preexec})


def test_cut_off_install():
    print("An install a power cut stopped while writing")
    tmp = tempfile.mkdtemp(prefix="plugfix_")
    old, new = os.path.join(tmp, ".part-old"), os.path.join(tmp, ".part-new")
    third = os.path.join(tmp, "third_party", ".part-x")
    for d in (old, new, third):
        os.makedirs(d)
        with open(os.path.join(d, "f"), "w") as f:
            f.write("x")
    for d in (old, third):
        os.utime(d, (time.time() - 7200,) * 2)
    extensions.Registry(tmp, dev=False, catalog={}).configure(tmp)
    check("its folder goes at a later start",
          not os.path.exists(old) and not os.path.exists(third))
    check("...one being written now stays", os.path.exists(new))


async def run_async():
    for t in (test_afc, test_ace_labels, test_broken_plugin, test_dryer_names,
              test_dryer_gates,
              test_loose_cable,
              test_no_answer, test_preview_zone, test_refusals, test_huge_answers,
              test_two_versions, test_elsewhere):
        try:
            await t()
        except Exception as e:
            check(t.__name__, False, repr(e))


if __name__ == "__main__":
    test_missing()
    asyncio.run(run_async())
    test_windows()
    test_cut_off_install()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
