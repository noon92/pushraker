#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The print-end macros, run by a stand-in for Klipper (its own Jinja
settings): every mix of old and new names, macros of earlier releases
(fixtures/macros), the stand-ins left by Remove macros, older Pushrakers
and firmware that call the older names. No printer.

  python3 tests/test_macros.py
"""

import ast
import configparser
import glob
import hashlib
import os
import re
import shlex
import sys

import jinja2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

from pushraker import macros  # noqa: E402

_passes = 0
_failures = 0

END, CANCEL, PAUSE = ("_PUSHRAKER_PRINT_END", "_PUSHRAKER_CANCEL_PRINT",
                      "_PUSHRAKER_PAUSE_REASON")
OLD_END, OLD_CANCEL, OLD_PAUSE = ("_PRINT_END_NTFY", "_CANCEL_PRINT_NTFY",
                                  "_NTFY_PAUSE_REASON")
MACRO = "gcode_macro "


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok   {name}")
    else:
        _failures += 1
        print(f"  FAIL {name}  {detail}")


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


NEW = read(ROOT, "harnesses", "moonraker", "pushraker.cfg")
RELEASES = {os.path.basename(p)[:-4]: read(p) for p in sorted(
    glob.glob(os.path.join(HERE, "fixtures", "macros", "*.cfg")))}


class Unknown(Exception):
    """A command Klipper doesn't have."""


class OutOfRange(Exception):
    """A move Klipper refuses."""


class Klipper:
    """The macros of some config files, and a print job. An unknown
    command stops everything, the worst a Klipper could do."""

    env = jinja2.Environment("{%", "%}", "{", "}")
    BUILTIN = {"M400", "HEATERS_OFF", "PARK"}

    def __init__(self, *texts, **objects):
        ini = configparser.RawConfigParser(
            strict=False, delimiters=(":",), inline_comment_prefixes=("#",),
            comment_prefixes=("#", ";"))
        for text in texts:
            ini.read_string(text)
        self.bodies, self.vars = {}, {}
        for sec in ini.sections():
            if not sec.startswith(MACRO):
                continue
            name = sec[len(MACRO):]
            self.bodies[name] = self.env.from_string(ini[sec]["gcode"])
            self.vars[name] = {
                k[len("variable_"):]: ast.literal_eval(v)
                for k, v in ini[sec].items() if k.startswith("variable_")}
        self.now, self.position = 5000., 900000
        self.started, self.state = 100., "printing"
        self.objects = objects
        self.respond = True     # a [respond] section
        # The toolhead's height, how far the G-code's Z is shifted from it
        # (G92, an offset), relative moves, and a delta's cone
        self.z, self.shift, self.relative = 20., 0., False
        self.top, self.cone, self.saved = 270., None, None
        # (a Klipper from before August 2022, or FLSUN's: a delta's cone is
        # there, and not said)
        self.cone_said = True
        self.lines, self.ran = [], []

    def printer(self):
        out = {MACRO + n: v for n, v in self.vars.items()}
        out["configfile"] = {"config": {
            **({"respond": {}} if self.respond else {}),
            **({"stepper_a": {}} if self.cone else {})}}
        out.update({
            "print_stats": {"state": self.state, "total_duration":
                            self.now - self.started},
            "toolhead": {"homed_axes": "xyz",
                         "axis_maximum": {"z": self.top},
                         "position": {"z": self.z},
                         **({"cone_start_z": self.cone} if self.cone
                            and self.cone_said else {}),
                         "estimated_print_time": self.now * 1.00001 - 40.},
            "virtual_sdcard": {"file_position": self.position},
            "gcode_move": {"gcode_position": {"z": self.z - self.shift}}})
        out.update(self.objects)
        return {k: v for k, v in out.items() if v is not None}

    def info(self, text):
        self.lines.append("// " + text)
        return ""

    def remote(self, _method, event):
        self.lines.append("pushraker_hook " + event)
        return ""

    def run(self, script):
        for line in script.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            cmd, _, rest = line.partition(" ")
            self.ran.append(cmd)
            if cmd in self.BUILTIN:
                continue
            if cmd in ("G90", "G91"):
                self.relative = cmd == "G91"
                continue
            if cmd == "SAVE_GCODE_STATE":
                self.saved = self.relative
                continue
            if cmd == "RESTORE_GCODE_STATE":
                self.relative = self.saved
                continue
            if cmd == "G1":
                z = float(re.search(r"Z(-?[\d.]+)", rest)[1])
                z = self.z + z if self.relative else z + self.shift
                if z > (self.cone or self.top):
                    raise OutOfRange(z)
                self.z = z
                continue
            args = {k.upper(): v for k, _, v in (
                part.partition("=") for part in shlex.split(rest))}
            if cmd == "RESPOND":
                if not self.respond:
                    raise Unknown(cmd)
                self.lines.append(
                    (args.get("PREFIX", "echo:") + " " + args["MSG"]))
            elif cmd == "WAIT":
                self.now += float(args["S"])
            elif cmd == "SET_GCODE_VARIABLE":
                have = self.vars[args["MACRO"]]
                assert args["VARIABLE"] in have, line
                self.vars[args["MACRO"]] = dict(
                    have, **{args["VARIABLE"]: ast.literal_eval(
                        args["VALUE"])})
            elif cmd in self.bodies:
                self.run(self.bodies[cmd].render(
                    params=args, printer=self.printer(),
                    action_respond_info=self.info,
                    action_call_remote_method=self.remote))
            else:
                raise Unknown(cmd)

    def next_job(self, seconds=3600.):
        """The same file printed again."""
        self.started = self.now + 30.
        self.now = self.started + seconds
        self.lines, self.ran = [], []


def macro(name, *lines):
    return f"\n[gcode_macro {name}]\ngcode:\n" + "".join(
        f"    {line}\n" for line in lines)


# What the U1's extended firmware does with its stock macros
FIRMWARE = "".join(macro(
    cmd, "{% for s in config if s.startswith('gcode_macro " + prefix
    + "') %}", "{s.split()[1]}", "{% endfor %}", "PARK", "HEATERS_OFF")
    for cmd, prefix in (("PRINT_END", "_PRINT_END_"),
                        ("CANCEL_PRINT", "_CANCEL_PRINT_")))


def ended(k, command="PRINT_END"):
    """(what was reported, lifts, whether the macro ran to its end)"""
    k.lines, k.ran = [], []
    try:
        k.run(command)
    except Unknown as e:
        return k.lines, k.ran.count("M400"), f"unknown {e}"
    return k.lines, k.ran.count("M400"), k.ran[-1] == "HEATERS_OFF"


def on(k, mode=2):
    k.run(f"_NTFY_HOOKS_SET COMPLETE={mode} CANCELLED={mode} FAULT={mode}")
    return k


def run_names():
    once = {"PRINT_END": (["pushraker_hook complete"], 1, True),
            "CANCEL_PRINT": (["pushraker_hook cancelled"], 1, True)}
    for cmd, new, old in (("PRINT_END", END, OLD_END),
                          ("CANCEL_PRINT", CANCEL, OLD_CANCEL)):
        for what, calls in (
                ("the new name", [new]), ("the old name", [old]),
                ("both", [old, new]), ("both, the other way round",
                                       [new, old]),
                ("both, half an hour apart", [old, "WAIT S=1800", new])):
            k = on(Klipper(NEW, macro(cmd, *calls, "PARK", "HEATERS_OFF")))
            got = [ended(k, cmd)]
            k.next_job()
            got.append(ended(k, cmd))
            k.next_job(7300.)
            got.append(ended(k, cmd))
            check(f"{cmd} calls {what}: reported once, lifted once, and "
                  "again for the next print jobs", got == [once[cmd]] * 3,
                  got)
    k = on(Klipper(NEW, macro("PRINT_END", OLD_END, END, "HEATERS_OFF")))
    got = ended(k)
    k.position += 200000
    k.now += 600
    check("called in the middle of a print that goes on: its end is "
          "reported too", got == ended(k) == once["PRINT_END"], got)
    k = on(Klipper(NEW, macro("PRINT_END", OLD_END, END, "HEATERS_OFF")), 0)
    check("nothing to report: nothing done", ended(k) == ([], 0, True))
    k = on(Klipper(NEW, macro("PRINT_END", OLD_END, END, "HEATERS_OFF")), 1)
    check("reported without a lift: once",
          ended(k) == (["pushraker_hook complete"], 0, True))
    k.state = "complete"
    k.next_job()
    check("not printing: nothing", ended(k) == ([], 0, True))
    k = on(Klipper(NEW, macro("PRINT_END", OLD_END, END, "HEATERS_OFF"),
                   virtual_sdcard=None,
                   toolhead={"homed_axes": "", "axis_maximum": {"z": 1.}}))
    check("a Klipper that doesn't say where it is: reported, once",
          ended(k) == once["PRINT_END"])
    k = on(Klipper(NEW, macro("CANCEL_PRINT", CANCEL, OLD_CANCEL,
                              "HEATERS_OFF")))
    k.state = "paused"
    check("canceled while paused: once",
          ended(k, "CANCEL_PRINT") == once["CANCEL_PRINT"])
    said = []
    for name in (PAUSE, OLD_PAUSE):
        k = Klipper(NEW)
        k.run(name + " MSG=\"Lane #2 'A' ran out; reload\"")
        k.run(name)
        said.append(k.lines)
    check("why a print pauses: the same by both names",
          said == [["notify_pause Lane #2 'A' ran out; reload"]] * 2, said)


def run_no_respond():
    """A printer without a [respond] section (the Creality Hi): RESPOND is
    an unknown command there."""
    for cmd, call, event in (("PRINT_END", END, "complete"),
                             ("CANCEL_PRINT", CANCEL, "cancelled")):
        k = Klipper(NEW, macro(cmd, call, "PARK", "HEATERS_OFF"))
        k.respond = False
        got = ended(on(k), cmd)
        check(f"no [respond]: {cmd} is reported all the same",
              got == ([f"// pushraker_hook {event}"], 1, True), got)
    k.lines = []
    k.run('_PUSHRAKER_PAUSE_REASON MSG="Lane 2 ran out"')
    k.run("_NTFY_HOOKS")
    check("...and why it pauses",
          k.lines[0] == "// notify_pause Lane 2 ran out" and
          k.lines[1].startswith("// pushraker hooks: complete=2"), k.lines)


def run_lift():
    """A hook never fails: the lift stays where Klipper lets it go."""
    end = macro("PRINT_END", END, "PARK", "HEATERS_OFF")
    for what, set_up, to in (
            ("in the middle", {}, 35.),
            ("near the top: no room taken from the printer's own macro",
             {"z": 215.}, 215.),
            ("lower, only as far as leaves that room", {"z": 200.}, 210.),
            ("at the top", {"z": 268.}, 268.),
            ("a delta, under its cone", {"cone": 200., "z": 100.}, 115.),
            ("a delta, 60 mm under its cone", {"cone": 200., "z": 130.}, 140.),
            ("a delta, near its cone", {"cone": 200., "z": 190.}, 190.),
            ("a delta, in its cone", {"cone": 200., "z": 200.}, 200.),
            ("a delta that doesn't say where its cone is, 60 mm under it",
             {"cone": 212., "cone_said": False, "z": 145.}, 150.),
            ("...near its cone",
             {"cone": 212., "cone_said": False, "z": 185.}, 185.),
            ("...low", {"cone": 212., "cone_said": False, "z": 50.}, 65.),
            ("after G92 Z0 near the top", {"z": 200., "shift": 200.}, 210.),
            ("with a Z offset", {"z": 100., "shift": -2.5}, 115.),
            ("in relative mode", {"relative": True}, 35.)):
        k = on(Klipper(NEW, end))
        for name, value in set_up.items():
            setattr(k, name, value)
        try:
            got = ended(k)
        except OutOfRange as e:
            got = f"refused: {e}"
        check(f"the lift, {what}: to {to:g}, the print's end reported",
              got == (["pushraker_hook complete"], 1, True)
              and abs(k.z - to) < .01
              and k.relative == set_up.get("relative", False), (got, k.z))
    # A move Klipper refuses all the same: what follows isn't relative
    k = on(Klipper(NEW, end))
    k.top, k.objects = 21., {"toolhead": dict(
        k.printer()["toolhead"], axis_maximum={"z": 400.})}
    try:
        ended(k)
        refused = False
    except OutOfRange:
        refused = True
    check("a lift that is refused doesn't leave relative moves on",
          refused and not k.relative)


def run_cancel_ends():
    # A CANCEL_PRINT that runs PRINT_END
    for new in (True, False):
        k = on(Klipper(NEW, macro("CANCEL_PRINT", CANCEL if new else
                                  OLD_CANCEL, "PRINT_END"),
                       macro("PRINT_END", END if new else OLD_END, "PARK",
                             "HEATERS_OFF")))
        got = ended(k, "CANCEL_PRINT")
        k.next_job()
        again = ended(k)
        check("CANCEL_PRINT that runs PRINT_END ("
              + ("new" if new else "old") + " names): canceled, once; the "
              "next print's end is complete",
              got == (["pushraker_hook cancelled"], 1, True)
              and again == (["pushraker_hook complete"], 1, True),
              (got, again))
    k = Klipper(NEW, macro("CANCEL_PRINT", CANCEL, "PRINT_END"),
                macro("PRINT_END", END, "HEATERS_OFF"))
    k.run("_NTFY_HOOKS_SET COMPLETE=2 CANCELLED=0 FAULT=0")
    check("...canceled turned off: not reported as complete either",
          ended(k, "CANCEL_PRINT") == ([], 0, True))


def run_mixes():
    check("the version Klipper is asked for is the file's",
          Klipper(NEW).vars["_NTFY_HOOKS"]["version"]
          == macros.macro_version(NEW) == 8)
    old_end = macro("PRINT_END", OLD_END, "PARK", "HEATERS_OFF")
    old_cancel = macro("CANCEL_PRINT", OLD_CANCEL, "PARK", "HEATERS_OFF")
    done = (["pushraker_hook complete"], 1, True)
    stopped = (["pushraker_hook cancelled"], 1, True)
    got = []
    for name in ("_PUSHRAKER_HOOKS_SET", "_NTFY_HOOKS_SET"):
        k = Klipper(NEW)
        k.run(name + " COMPLETE=2 FAULT=1 LIFT_CEILING=265")
        v = k.vars["_NTFY_HOOKS"]
        got.append([float(v[x]) for x in ("complete", "cancelled", "fault",
                                          "lift_ceiling")])
    check("the hooks are set by either name", got == [[2, 0, 1, 265]] * 2,
          got)
    check("macros of earlier releases to try", len(RELEASES) == 4, RELEASES)
    for release, text in RELEASES.items():
        check(f"{release}'s macros are known (kept up to date)",
              hashlib.sha256(macros._body(text).encode()).hexdigest()
              in macros.KNOWN)
        # The same PRINT_END on both sides of the update: the file is
        # replaced, Klipper has the old macros until it restarts
        got = []
        for loaded in (text, NEW):
            k = Klipper(loaded, old_end, old_cancel)
            # What a Pushraker of any version sends: _NTFY_HOOKS_SET where
            # there is one, else a line for each variable
            if "_NTFY_HOOKS_SET" in k.bodies:
                on(k)
            else:
                for v in ("complete", "cancelled", "fault"):
                    k.run("SET_GCODE_VARIABLE MACRO=_NTFY_HOOKS "
                          f"VARIABLE={v} VALUE=2")
            got.append(ended(k))
            k.next_job()
            got.append(ended(k, "CANCEL_PRINT"))
        check(f"{release} to these: a PRINT_END and CANCEL_PRINT with the "
              "old names report once, before and after Klipper restarts",
              got == [done, stopped] * 2, got)
        # Everything an earlier Pushraker sets is still there
        k = Klipper(NEW)
        want = Klipper(text).vars["_NTFY_HOOKS"]
        for v in want:
            k.run(f"SET_GCODE_VARIABLE MACRO=_NTFY_HOOKS VARIABLE={v} "
                  "VALUE=1")
        check(f"...a Pushraker {release} finds and sets every variable",
              set(want) <= set(k.vars["_NTFY_HOOKS"])
              and MACRO + "_NTFY_HOOKS" == macros.MACRO_OBJECT)
        # Its macros called by the new names: they aren't there. (The
        # guide says to replace the macros first)
        k = Klipper(text)
        check("...which doesn't have the new names",
              not {END, CANCEL, PAUSE} & set(k.bodies))
    # Firmware that runs every _PRINT_END_* macro before its own
    for release, text in dict(RELEASES, these=NEW).items():
        k = Klipper(text, FIRMWARE)
        k.env.globals["config"] = [MACRO + n for n in k.bodies]
        for v in ("complete", "cancelled", "fault"):
            k.run(f"SET_GCODE_VARIABLE MACRO=_NTFY_HOOKS VARIABLE={v} "
                  "VALUE=2")
        got = [ended(k)]
        k.next_job()
        got.append(ended(k, "CANCEL_PRINT"))
        check(f"firmware that runs the hooks by their prefix, with "
              f"{release} macros: once", got == [done, stopped], got)
    # Removed: the stand-ins
    k = Klipper(macros.STUB, macro(
        "PRINT_END", OLD_END, END, PAUSE + ' MSG="x"', OLD_PAUSE
        + ' MSG="x"', "HEATERS_OFF"), macro(
        "CANCEL_PRINT", OLD_CANCEL, CANCEL, "HEATERS_OFF"))
    got = [ended(k), ended(k, "CANCEL_PRINT")]
    check("macros removed: both sets of names do nothing, PRINT_END and "
          "CANCEL_PRINT run to their end", got == [([], 0, True)] * 2, got)
    called = set(re.findall(r"^\[gcode_macro (\S+)\]", NEW, re.M))
    check("...every macro meant for owners has one", set(k.bodies) - {"_PUSHRAKER_REMOVED"}
          - {"PRINT_END", "CANCEL_PRINT"} == {
              END, CANCEL, PAUSE, OLD_END, OLD_CANCEL, OLD_PAUSE} <= called)


if __name__ == "__main__":
    run_names()
    run_no_respond()
    run_lift()
    run_cancel_ends()
    run_mixes()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
