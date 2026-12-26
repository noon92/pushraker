#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The calibrations a print will run, read from the printer's start macro
(pushraker/startmacro.py), with the makers' and mods' real macros
(tests/fixtures/start-macros.json, from their public repositories).

A list that says something false is worse than none, so the reading is also
held against the real thing: the same macros rendered by Jinja and run line
by line in made-up printers. What was listed must have run in every one.

  python3 tests/test_start_macros.py
"""

import json
import os
import random
import re
import sys
import tempfile

import jinja2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import startmacro as sm  # noqa: E402

_passes = 0
_failures = 0
MESH, TILT, GANTRY = "Bed mesh", "Z tilt", "Gantry level"
ORCA = "START_PRINT EXTRUDER_TEMP=220 BED_TEMP=60"
QIDI = "PRINT_START BED=60 HOTEND=220 CHAMBER=0"
ALWAYS = ("configfile", "toolhead", "extruder", "heater_bed",
          "save_variables", "gcode_move", "idle_timeout")

with open(os.path.join(HERE, "fixtures", "start-macros.json"),
          encoding="utf-8") as _f:
    REAL = {k: v["config"] for k, v in json.load(_f).items()}
# (Mainsail's and Simple AF's other files: what its start macro looks at)
REAL["simple-af"].update({
    "gcode_macro _CLIENT_VARIABLE": {
        "variable_runout_sensor": '"filament_switch_sensor x"', "gcode": ""},
    "gcode_macro CANCEL_PRINT": {
        "rename_existing": "CANCEL_PRINT_BASE",
        "gcode": "CANCEL_PRINT_BASE"}})
REAL["kamp"]["gcode_macro _KAMP_Settings"] = {
    "variable_verbose_enable": "True", "variable_mesh_margin": "0",
    "variable_fuzz_amount": "0", "gcode": ""}


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


def variables(config, key):
    return {k[9:]: sm._literal(v) for k, v in config[key].items()
            if k.startswith("variable_")}


def ahead(config, start, objs=("bed_mesh",), status=None, known=None,
          fresh=False):
    config = dict({o: {} for o in objs}, **config)
    m = sm.Macros(config, [*objs, *ALWAYS, *[
        k for k in config if k.startswith("gcode_macro ")]])
    now = {k: variables(config, k) for k in m.needs
           if k.startswith("gcode_macro ")}
    for k, v in (status or {}).items():
        now.setdefault(k, {}).update(v)
    return m.ahead(start, now, known, fresh)


def one(gcode, start="START_PRINT", more=None, **kw):
    kw.setdefault("objs", ("bed_mesh", "z_tilt"))
    return ahead(dict({"gcode_macro START_PRINT": {"gcode": gcode}},
                      **(more or {})), start, **kw)


def test_real():
    print("Real start macros")

    def is_(name, got, want):
        check(name, got == want, got)

    def prepare(v):
        return {"gcode_macro START_PRINT": {"prepare": v}}
    zt = ("bed_mesh", "z_tilt")
    for name, listed in (("creality-hi", [MESH]), ("creality-k2-plus", []),
                         ("creality-k2-older", [TILT]),
                         ("creality-k1-max", [])):
        is_(f"{name}, from Fluidd: {listed or 'nothing'}",
            ahead(REAL[name], ORCA, zt, known=prepare(0)), listed)
        is_(f"{name}, prepared by Creality's program: nothing",
            ahead(REAL[name], ORCA, zt, known=prepare(1)), [])
        is_(f"{name}, not known which: nothing",
            ahead(REAL[name], ORCA, zt), [])
    pins = ("bed_mesh", "output_pin ADAPTIVE_BED_MESH",
            "output_pin FULL_BED_MESH", "output_pin ADAPTIVE_PURGE_LINE")
    for on in (0, 1):
        is_(f"the K1's KAMP switch at {on}",
            ahead(REAL["k1-helper-script"], ORCA, pins,
                  {pins[1]: {"value": on}, pins[2]: {"value": 1}},
                  prepare(0)), [MESH] if on else [])
    saf = ("bed_mesh", "filament_switch_sensor x")
    for more, want in (("", [MESH]), (" BED_MESH_ADAPTIVE=0", [MESH]),
                       (" BED_MESH_PROFILE=default", [])):
        is_(f"Simple AF{more}", ahead(REAL["simple-af"], ORCA + more, saf),
            want)
    for name, tilt in (("qidi-q1-pro", []), ("qidi-plus4", [TILT]),
                       ("qidi-q2", [TILT])):
        for k, saved, mesh in ((1, {}, True), (1, {"default": {}}, True),
                               (0, {"default": {}}, False),
                               (0, {}, name == "qidi-q2")):
            is_(f"{name}, its bed levelling switch {k}, "
                f"{'a' if saved else 'no'} saved mesh",
                ahead(REAL[name], QIDI, zt,
                      {"gcode_macro G29": {"k": k},
                       "bed_mesh": {"profiles": saved}}),
                tilt + ([MESH] if mesh else []))
    qgl = ("bed_mesh", "quad_gantry_level")
    for fresh in (False, True):
        for applied in (False, True):
            is_(f"SV08, levelled {applied}, "
                f"{'before' if fresh else 'perhaps after'} its macro began",
                ahead(REAL["sovol-sv08"], "G28\nSTART_PRINT", qgl,
                      {qgl[1]: {"applied": applied}}, fresh=fresh),
                [] if not fresh else [MESH] if applied else [GANTRY, MESH])
    is_("SV08 Max", ahead(REAL["sovol-sv08-max"], "START_PRINT", qgl),
        [GANTRY, MESH])

    def zmod(line, fresh=True, **saved):
        return ahead(REAL["zmod-ad5m"], ORCA + line, ("bed_mesh",), {
            "save_variables": {"variables": saved},
            "bed_mesh": {"profiles": {}, "profile_name": "auto"}},
            fresh=fresh)
    is_("Zmod, a mesh before each print",
        zmod("", print_leveling=1, use_kamp=0), [MESH])
    is_("Zmod, not", zmod("", print_leveling=0, use_kamp=0), [])
    is_("Zmod, its macro perhaps running already: its variables hold the "
        "last print's values",
        zmod("", False, print_leveling=1, use_kamp=0), [])
    for line, mesh, want in (("", "", [MESH]), ("", "default", []),
                             (" FORCE_LEVELING=1", "default", [MESH])):
        is_(f"Klipper Mod{line}, mesh loaded: {mesh or 'none'}",
            ahead(REAL["klipper-mod-ad5m"], ORCA + line, ("bed_mesh",),
                  {"bed_mesh": {"profile_name": mesh}}, fresh=True), want)
    is_("a mesh in the file itself, by KAMP's macro",
        ahead(REAL["kamp"], "G28\nBED_MESH_CALIBRATE\nG1 X0",
              ("bed_mesh", "exclude_object")), [MESH])
    is_("Klippain: its list of steps isn't followed",
        ahead(REAL["klippain"], ORCA, zt), [])


OPENNEPT4UNE = """
{% set BED_MESH = params.BED_MESH|default('adaptive')|string %}
BED_MESH_CLEAR
{% if BED_MESH == 'full' %}
BED_MESH_CALIBRATE
{% elif BED_MESH == 'adaptive' %}
BED_MESH_CALIBRATE ADAPTIVE=1
{% elif BED_MESH != 'none' %}
BED_MESH_PROFILE LOAD={BED_MESH}
{% endif %}
"""


def test_reading():
    print("What a start macro certainly runs")
    for more, want in (("", True), (" BED_MESH=full", True),
                       (" bed_mesh=adaptive ; so", True),
                       (" BED_MESH=none", False), (" BED_MESH=day", False)):
        got = one(OPENNEPT4UNE, "START_PRINT BED=60" + more)
        check(f"OpenNept4une's{more or ', nothing said'}",
              got == ([MESH] if want else []), got)
    hot = "{% if printer.heater_bed.temperature > 50 %}\n"
    cases = (
        ("a condition that hangs on the printer",
         hot + "BED_MESH_CALIBRATE\n{% endif %}", []),
        ("...with a mesh on both sides", hot + "BED_MESH_CALIBRATE\n"
         "{% else %}\nBED_MESH_CALIBRATE ADAPTIVE=1\n{% endif %}", [MESH]),
        ("...the other side ends the print", hot + "BED_MESH_CALIBRATE\n"
         "{% else %}\n{action_raise_error('cold')}\n{% endif %}", [MESH]),
        ("...before it on the line", "{% if printer.x.y %};{% endif %}"
         "BED_MESH_CALIBRATE\nZ_TILT_ADJUST", [TILT]),
        ("...in its parameters", "BED_MESH_CALIBRATE {% if printer.toolhead"
         ".x %}PROFILE=a{% endif %}\n", [MESH]),
        ("...glued to the command", "BED_MESH{% if printer.toolhead.x %}"
         "_CLEAR{% else %}_CALIBRATE{% endif %}\nZ_TILT_ADJUST", [TILT]),
        ("commented out", "# BED_MESH_CALIBRATE\n; Z_TILT_ADJUST\n"
         "M117 BED_MESH_CALIBRATE", []),
        ("in a loop that runs", "{% for x in ['Z_TILT_ADJUST'] %}\n{x}\n"
         "{% endfor %}", [TILT]),
        ("in a loop that may not", "{% for x in printer.toolhead.x %}\n"
         "Z_TILT_ADJUST\n{% endfor %}", []),
        ("what a loop leaves behind", "{% set n = namespace(on=1) %}"
         "{% for x in printer.toolhead.x %}{% set n.on = 0 %}{% endfor %}"
         "{% if n.on %}\nZ_TILT_ADJUST\n{% endif %}", []),
        ("in turn", "Z_TILT_ADJUST\nBED_MESH_CALIBRATE\nZ_TILT_ADJUST",
         [TILT, MESH]),
        ("a block Klipper's macros don't use", "{% macro x() %}{% endmacro %}"
         "BED_MESH_CALIBRATE", []),
        ("a broken macro", "{% if %}\nBED_MESH_CALIBRATE", []),
        ("one without an end", "START_PRINT\nBED_MESH_CALIBRATE", []),
        ("one far too long", "{% for a in range(99) %}{% for b in range(99)"
         " %}{% for c in range(99) %}{a*b*c}{% endfor %}{% endfor %}"
         "{% endfor %}\nBED_MESH_CALIBRATE", []),
    )
    for name, text, want in cases:
        got = one(text)
        check(name, got == want, got)
    check("a printer without bed_mesh", one(
        "BED_MESH_CALIBRATE", objs=("z_tilt",)) == [])
    check("the maker's own command", sm.Macros(
        {}, [], {"g29.0": MESH}).ahead("G29.0", {}) == [MESH])
    homing = {"gcode_macro G28": {
        "rename_existing": "G28.1", "gcode": "G28.1\nZ_TILT_ADJUST"}}
    check("part of homing: no calibration",
          one("G28\nBED_MESH_CALIBRATE", more=homing) == [MESH])
    gate = "{% if printer['gcode_macro V'].on %}\nBED_MESH_CALIBRATE\n" \
        "{% endif %}"
    for name, before, after, fresh, want in (
            ("a switch nothing changes", "", "", False, [MESH]),
            ("...one the macro sets itself", "", "SET_GCODE_VARIABLE "
             "MACRO=V VARIABLE=on VALUE=0", False, []),
            ("...which hadn't begun", "", "SET_GCODE_VARIABLE "
             "MACRO=V VARIABLE=on VALUE=0", True, [MESH]),
            ("...one of a name worked out", "", "SET_GCODE_VARIABLE "
             "MACRO={printer.x.y} VARIABLE=on VALUE=0", False, []),
            ("...another one", "", "SET_GCODE_VARIABLE "
             "MACRO=W VARIABLE=on VALUE=0", False, [MESH])):
        got = one(before + gate + "\n" + after, more={
            "gcode_macro V": {"variable_on": "1", "gcode": ""}}, fresh=fresh)
        check(name, got == want, got)
    follows = "SET_GCODE_VARIABLE MACRO=V VARIABLE=on VALUE={v}\nMESH"
    for v in (0, 1):
        got = one(follows.replace("{v}", str(v)), more={
            "gcode_macro V": {"variable_on": str(1 - v), "gcode": ""},
            "gcode_macro mesh": {"gcode": gate}})
        check(f"...set to {v} on the way", got == ([MESH] if v else []), got)
    got = one("UPDATE_DELAYED_GCODE ID=late DURATION=1\nG28\nMESH", more={
        "gcode_macro V": {"variable_on": "1", "gcode": ""},
        "delayed_gcode late": {"gcode": "SET_GCODE_VARIABLE MACRO=V "
                               "VARIABLE=on VALUE=0"},
        "gcode_macro mesh": {"gcode": gate}}, fresh=True)
    check("...set by something that runs beside it", got == [], got)
    # The owner's own homing ([homing_override]) is G-code like any other
    none = "{% if not printer.bed_mesh.profile_name %}\n" \
        "BED_MESH_CALIBRATE\n{% endif %}"
    for name, home, more, want in (
            ("homing that loads the saved mesh through a macro",
             "G28 X\nAFTER_HOME", {"gcode_macro after_home": {
                 "gcode": "BED_MESH_PROFILE LOAD=default"}}, []),
            ("homing that does nothing of the kind",
             "G28 X\nAFTER_HOME", {"gcode_macro after_home": {
                 "gcode": "G1 Z10"}}, [MESH])):
        got = one("G28\nMESH", more=dict(more, **{
            "homing_override": {"gcode": home},
            "gcode_macro mesh": {"gcode": none}}), fresh=True,
            status={"bed_mesh": {"profile_name": ""}})
        check(name, got == want, got)
    for fresh in (True, False):
        got = one("G28\nMESH", more={
            "gcode_macro V": {"variable_on": "1", "gcode": ""},
            "homing_override": {"gcode": "G28 X\nSET_GCODE_VARIABLE "
                                "MACRO=V VARIABLE=on VALUE=0"},
            "gcode_macro mesh": {"gcode": gate}}, fresh=fresh)
        check("homing that sets the switch" + ("" if fresh else
              ", perhaps begun already"), got == [], got)
    # A macro run again and again is taken apart once
    was, parsed = sm._ENV.parse, []
    sm._ENV.parse = lambda text, *a, **k: (parsed.append(1),
                                           was(text, *a, **k))[1]
    try:
        got = one("{% for i in range(30) %}\nMESH\n{% endfor %}", more={
            "gcode_macro mesh": {"gcode": "BED_MESH_CALIBRATE"}})
    finally:
        sm._ENV.parse = was
    check("a macro run 30 times: read once", got == [MESH] and
          len(parsed) == 2, (got, len(parsed)))


class Loose(float):
    """A number that can be asked for more."""

    def __getitem__(self, key):
        return Loose(self + len(str(key)) % 3)

    def __contains__(self, key):
        return self > 1

    def __iter__(self):
        return iter(())

    def get(self, key, default=None):
        return self[key]


class Anything:
    """What a printer could say: made up, the same each time it's asked."""

    def __init__(self, rng, name, fixed):
        self._rng, self._name, self._fixed = rng, name, dict(fixed or {})

    def __getitem__(self, key):
        key = str(key)
        if key not in self._fixed:
            if key == "objects" or self._name == "bed_mesh" and key in (
                    "mesh_min", "mesh_max", "probe_count"):
                v = [Loose(1), Loose(2)] if key != "objects" else []
            elif key == "homed_axes":
                v = self._rng.choice(("", "xy", "xyz"))
            else:
                v = Loose(self._rng.choice((0, 0, 1, 1, 2, 60, 250)))
            self._fixed[key] = v
        return self._fixed[key]

    def __contains__(self, key):
        return True


ENV = jinja2.Environment("{%", "%}", "{", "}", extensions=["jinja2.ext.do"])
TEMPLATES = {}


def template(text):
    if text not in TEMPLATES:
        TEMPLATES[text] = ENV.from_string(text)
    return TEMPLATES[text]


class World:
    """A made-up printer that runs its macros as Klipper does."""

    def __init__(self, rng, config, objs, status):
        self.rng, self.config = rng, config
        self.said, self.steps = [], 0
        self.objs = {o: Anything(rng, o, status.get(o)) for o in objs}
        self.vars = {k: dict(variables(config, k), **(status.get(k) or {}))
                     for k in config if k.startswith("gcode_macro ")}
        class Settings(dict):
            def __missing__(self, key):
                if key.startswith("gcode_macro"):
                    raise KeyError(key)
                return Anything(rng, key, {})

            def get(self, key, default=None):
                return self[key] if key in self else default
        self.objs["configfile"] = {"config": config, "settings": Settings({
            k.lower(): Anything(rng, k, v) for k, v in config.items()})}
        self.is_ = {}
        late = []
        for k, o in config.items():
            if k.startswith("gcode_macro "):
                name, was = k.split()[1].upper(), o.get("rename_existing")
                if was:
                    late.append((name, was.upper(), k))
                else:
                    self.is_[name] = k
        for name, was, k in late:
            self.is_[was] = self.is_.get(name, name)
            self.is_[name] = k

    def __getitem__(self, name):
        name = str(name).strip()
        if name in self.vars:
            return self.vars[name]
        return self.objs[name]

    def __contains__(self, name):
        return name in self.vars or name in self.objs

    def run(self, text, homing=False, depth=0):
        if depth > 15:
            raise RecursionError
        for line in text.split("\n"):
            self.steps += 1
            if self.steps > 5000:
                raise RecursionError
            line = line.split(";")[0].strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"\S+", line)
            word, rest = m.group(0).upper(), line[m.end():]
            key = self.is_.get(word, word)
            if word in sm.ENDS or key in sm.ENDS:
                raise InterruptedError
            params = {k.upper(): v.strip("\"'") for k, v in (
                sm.RX_LETTER if re.fullmatch(r"[A-Z]\d+", word)
                else sm.RX_PARAM).findall(rest)}
            if key in self.config:
                scope = dict(self.vars[key], printer=self, params=params,
                             rawparams=rest.strip())

                def stop(*a):
                    raise InterruptedError
                scope.update(action_raise_error=stop,
                             action_emergency_stop=stop,
                             action_respond_info=lambda *a: "",
                             action_call_remote_method=lambda *a, **k: "")
                self.run(template(
                    self.config[key].get("gcode", "")).render(scope),
                    homing or word == "G28", depth + 1)
            elif key in sm.COMMANDS and not homing:
                self.said.append(sm.COMMANDS[key][0])
            elif key == "SET_GCODE_VARIABLE":
                self.vars["gcode_macro " + params["MACRO"]][
                    params["VARIABLE"]] = sm._literal(params["VALUE"])


def held(rng, config, start, objs, status, listed, worlds):
    """(worlds it held in, one it didn't hold in)"""
    ran = 0
    for _ in range(worlds):
        w = World(random.Random(rng.random()), config, objs, status)
        try:
            w.run(start)
        except (InterruptedError, RecursionError, KeyError, TypeError,
                ValueError, IndexError, ZeroDivisionError,
                jinja2.TemplateError):
            continue            # (Klipper ends the print)
        ran += 1
        if not set(listed) <= set(w.said):
            return ran, w.said
    return ran, None


def test_against_jinja():
    print("Held against the same macros, run")
    rng = random.Random(7)
    zt = ("bed_mesh", "z_tilt", "quad_gantry_level")
    total = 0
    for name, start in [(n, QIDI if n.startswith("qidi") else
                         "BED_MESH_CALIBRATE" if n == "kamp" else ORCA)
                        for n in sorted(REAL)]:
        config = dict({o: {} for o in zt}, **REAL[name])
        texts = " ".join(str(v.get("gcode")) for v in config.values())
        objs = sorted({*zt, *ALWAYS, "filament_switch_sensor x", *(
            o for pair in re.findall(r"printer\.(\w+)|"
                                     r"printer\[[\"']([^\"']+)[\"']\]", texts)
            for o in pair if o and not o.startswith("gcode_macro "))})
        bad, seen, some = None, 0, 0
        for _ in range(12):
            status = {k: {v: rng.choice((0, 1, old)) if isinstance(
                old, (int, float)) else old for v, old in variables(
                    config, k).items()} for k in config
                if k.startswith("gcode_macro ")}
            listed = ahead(config, start, objs, status, fresh=True)
            some += bool(listed)
            ran, bad = held(rng, config, start, objs, status, listed, 25)
            seen += ran
            if bad is not None:
                break
        total += seen
        check(f"{name}: what is listed ran ({some} lists, {seen} prints)", bad is None,
              (listed, bad))
    check("enough prints ran to the end", total > 300, total)


def program(rng, depth=0):
    """A made-up macro: conditions, loops and lines cut in pieces."""
    known = ("a", "b", "params.P|default(0)|int", "a == 1", "'x' in 'xyz'",
             "not b", "params.Q is defined", "[a, b]|max > 0")
    unsure = ("printer.toolhead.k%d" % rng.randrange(4),
              "printer.toolhead.k1 == 1", "u", "not u",
              "a and printer.toolhead.k2", "b or printer.toolhead.k3")
    out = []
    for _ in range(rng.randrange(1, 5)):
        r = rng.random()
        test = rng.choice(known + unsure)
        if r < .3:
            out.append(rng.choice((
                "BED_MESH_CALIBRATE", "Z_TILT_ADJUST", "G28", "M117 x",
                "BED_MESH_CALIBRATE ", "OTHER P={a}", "OTHER P={u}",
                "OTHER {% if u %}P=1{% endif %}", "{c}", ";", "# ",
                "SET_GCODE_VARIABLE MACRO=V VARIABLE=on VALUE={b}",
                "SET_GCODE_VARIABLE MACRO=V VARIABLE=on VALUE={u}"))
                + rng.choice(("\n", "\n", "\n", " ", "")))
        elif r < .5 and depth < 3:
            out.append("{% if " + test + " %}" + rng.choice(("\n", ""))
                       + program(rng, depth + 1)
                       + ("{% else %}" + rng.choice(("\n", "")) + program(
                           rng, depth + 1) if rng.random() < .6 else "")
                       + "{% endif %}" + rng.choice(("\n", "", " ")))
        elif r < .6 and depth < 2:
            over = rng.choice(("range(a)", "[1, 2]", "range(3 if u else 0)",
                               "[]"))
            out.append("{% for i in " + over + " %}\n" + program(
                rng, depth + 1) + "{% endfor %}\n")
        elif r < .85:
            name = rng.choice("abu")
            out.append("{% set " + name + " = " + rng.choice((
                "0", "1", "a", "b", "u", "1 - a", "a if b else u",
                "printer['gcode_macro V'].on", "n.x")) + " %}")
        else:
            out.append("{% set n.x = " + rng.choice(("0", "1", "a", "u"))
                       + " %}")
    return "".join(out)


def test_made_up():
    print("Made-up macros, read and run")
    rng = random.Random(11)
    top = "{% set a = 1 %}{% set b = 0 %}{% set u = printer.toolhead.k0 %}" \
        "{% set c = 'Z_TILT_ADJUST' %}{% set n = namespace(x=0) %}\n"
    said = seen = 0
    bad = None
    for _ in range(600):
        config = {
            "bed_mesh": {}, "z_tilt": {},
            "gcode_macro V": {"variable_on": rng.choice("01"), "gcode": ""},
            "gcode_macro OTHER": {"gcode": top + program(rng, 1)},
            "gcode_macro START_PRINT": {"gcode": top + program(rng)}}
        start = "START_PRINT" + rng.choice(("", " P=1", " Q=1 P=0"))
        fresh = rng.random() < .5
        listed = ahead(config, start, ("bed_mesh", "z_tilt"), fresh=fresh)
        ran, wrong = held(rng, config, start, ["bed_mesh", "z_tilt", *ALWAYS],
                          {}, listed, 12)
        TEMPLATES.clear()
        said += bool(listed)
        seen += ran
        if wrong is not None:
            bad = (config, start, listed, wrong)
            break
    check(f"nothing listed that didn't run ({said} lists, {seen} prints)",
          bad is None, bad)
    check("...and not by listing nothing", said > 100 and seen > 2000,
          (said, seen))


def test_head():
    print("The top of the job's file")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "a.gcode")

        def head(text):
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            return sm.head(path)
        top = "; thumbnail begin 300x300 9999\n" + ("; " + "A" * 76 + "\n") \
            * 5000
        text = top + "; layer_change_gcode = G1\nEXCLUDE_OBJECT_DEFINE " \
            "NAME=a\nM73 P0 R9\r\nSTART_PRINT BED=60 ; hot\n;LAYER_CHANGE\n" \
            "BED_MESH_CALIBRATE\n"
        got = head(text)
        check("past the pictures, up to the first layer",
              [g for _, g in got] == ["M73 P0 R9", "START_PRINT BED=60"], got)
        m = sm.Macros({"gcode_macro start_print": {"gcode": "G28"}}, [])
        check("where the first macro stands",
              m.first(got) == text.index("START_PRINT BED"), m.first(got))
        for mark in (";LAYER:0", "; CHANGE_LAYER", ";BEFORE_LAYER_CHANGE"):
            check(f"{mark}: the first layer", [
                g for _, g in head(f"G28\n{mark}\nG1 X1\n")] == ["G28"])
        check("a file without any mark: a part of it",
              len(head("G1 X1 E1\n" * 9000)) == sm.HEAD_LINES)


if __name__ == "__main__":
    test_real()
    test_reading()
    test_head()
    test_against_jinja()
    test_made_up()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
