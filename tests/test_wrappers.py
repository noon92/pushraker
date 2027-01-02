#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The wrappers (macros.py: pushraker_wrap.conf), which run Pushraker's
hooks before a printer's own PRINT_END, END_PRINT and CANCEL_PRINT without
changing those macros. A stand-in for Klipper that registers commands the
way Klipper was found to (tests/klipper/prove.py runs the same cases on
Klipper itself: mainline of 2022 to 2026 and Kalico in klippy's batch mode,
Creality's and Snapmaker's gcode.py and gcode_macro.py in a small harness):

- a section's name is as written; its command is the name in capitals;
- a macro without rename_existing takes its command when it is read (a
  second one for the same command: Klipper refuses to start);
- one with rename_existing takes it over when Klipper connects, in the
  order the sections were read; with nothing to take over, Klipper refuses
  to start ("Existing command 'X' not found in gcode_macro rename");
- a macro's text is rendered before any of its commands run;
- an unknown command is said and the macro goes on;
- SET_GCODE_VARIABLE and printer["gcode_macro X"] go by the section's name.

No printer.

  python3 tests/test_wrappers.py
"""

import ast
import asyncio
import configparser
import fnmatch
import os
import re
import shlex
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402

import test_macros as tm  # noqa: E402
from test_macros import (  # noqa: E402
    FIRMWARE, MACRO, NEW, RELEASES, check, macro)

OLD = RELEASES["v0.5.0b4"]
from pushraker import extensions, macros  # noqa: E402

RX_INCLUDE = re.compile(r"^\[include ([^\]]+)\]\s*$")


def _const(value):
    """An async bed-cool stand-in that always answers `value`."""
    async def cool():
        return value
    return cool


async def _boom():
    """A bed-cool stand-in that must never be called (the history decided)."""
    raise AssertionError("the cool check was consulted when it shouldn't be")
SAVE_CONFIG = ("#*# <---------------------- SAVE_CONFIG "
               "---------------------->\n#*# DO NOT EDIT THIS BLOCK OR "
               "BELOW. The contents are auto-generated.\n#*#\n"
               "#*# [extruder]\n#*# control = pid\n")


class Refused(Exception):
    """Klipper can't start with this configuration."""


class Klippy(tm.Klipper):
    """tm.Klipper, with commands registered as Klipper does."""

    def __init__(self, *texts, builtin=("CANCEL_PRINT",), **objects):
        super().__init__(*texts, **objects)
        ini = configparser.RawConfigParser(
            strict=False, delimiters=(":",), inline_comment_prefixes=("#",),
            comment_prefixes=("#", ";"))
        for text in texts:
            ini.read_string(text)
        # Every section as written (configfile's "config")
        self.config = {sec: dict(ini[sec]) for sec in ini.sections()}
        self.commands = {b: (b,) for b in builtin}
        later = []
        for sec in ini.sections():
            if not sec.startswith(MACRO):
                continue
            name = sec[len(MACRO):]
            rename = ini[sec].get("rename_existing")
            if rename:
                later.append((name, rename))
            elif name.upper() in self.commands:
                raise Refused(f"gcode command {name.upper()} already "
                              "registered")
            else:
                self.commands[name.upper()] = name
        for name, rename in later:
            if name.upper() not in self.commands:
                raise Refused(f"Existing command '{name.upper()}' not found "
                              "in gcode_macro rename")
            self.commands[rename.upper()] = self.commands.pop(name.upper())
            self.commands[name.upper()] = name
        self.running = set()

    def printer(self):
        out = super().printer()
        # (each macro's variables by its section's name, as written)
        return out

    def run(self, script):
        for line in script.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            cmd, _, rest = line.partition(" ")
            cmd = cmd.upper()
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
                    raise tm.OutOfRange(z)
                self.z = z
                continue
            if cmd == "RESPOND":
                args = {k.upper(): v for k, _, v in (
                    part.partition("=") for part in shlex.split(rest))}
                self.lines.append(
                    (args.get("PREFIX", "echo:") + " " + args["MSG"]))
            elif cmd == "SET_GCODE_VARIABLE":
                args = {k.upper(): v for k, _, v in (
                    part.partition("=") for part in shlex.split(rest))}
                have = self.vars[args["MACRO"]]     # (as written)
                assert args["VARIABLE"] in have, line
                self.vars[args["MACRO"]] = dict(
                    have, **{args["VARIABLE"]: ast.literal_eval(
                        args["VALUE"])})
            elif cmd in self.commands:
                name = self.commands[cmd]
                if isinstance(name, tuple):
                    # (Klipper's own, under whatever name it has now)
                    self.lines.append("KLIPPER " + name[0])
                    if name[0] == "CANCEL_PRINT":
                        self.state = "cancelled"
                    continue
                assert name not in self.running, f"{name} called recursively"
                args = {k.upper(): v for k, _, v in (
                    part.partition("=") for part in shlex.split(rest))}
                # (the whole text first, then its commands)
                text = self.bodies[name].render(
                    params=args, rawparams=rest.strip(),
                    printer=self.printer(),
                    action_respond_info=self.info,
                    action_call_remote_method=self.remote,
                    **self.vars[name])
                self.running.add(name)
                try:
                    self.run(text)
                finally:
                    self.running.discard(name)
            else:
                self.lines.append(f'Unknown command:"{cmd}"')


END = macro("PRINT_END", "RESPOND MSG=\"end [{rawparams|replace('\"', \"'\")}] "
            "{count}\"",
            "SET_GCODE_VARIABLE MACRO=PRINT_END VARIABLE=count "
            "VALUE={count + 1}", "PARK", "HEATERS_OFF").replace(
    "gcode:", "variable_count: 0\ngcode:")
CANCEL = macro("CANCEL_PRINT", "RESPOND MSG=\"cancel [{rawparams}]\"",
               "%s", "PARK", "HEATERS_OFF", "BASE_CANCEL_PRINT").replace(
    "gcode:", "rename_existing: BASE_CANCEL_PRINT\ngcode:")
HOOKS_ON = "_PUSHRAKER_HOOKS_SET COMPLETE=2 CANCELLED=2 FAULT=2"


def wraps(*pairs):
    return macros.wrap_text(list(pairs))


BOTH = wraps(("print_end", "PRINT_END"), ("cancel_print", "CANCEL_PRINT"))


def on(*texts, **kw):
    k = Klippy(*texts, **kw)
    if "_PUSHRAKER_HOOKS_SET" in k.bodies:
        k.run(HOOKS_ON)
    k.lines, k.ran = [], []
    return k


def run_wrapped():
    print("A printer's own macros, wrapped")
    k = on(END, CANCEL % "", NEW, BOTH)
    k.run('PRINT_END A=1 B="two words"')
    check("PRINT_END: the hook (lift, report), then the printer's macro, "
          "once, with what it was called with, to its end",
          k.lines == ["pushraker_hook complete",
                      "echo: end [A=1 B='two words'] 0"]
          and k.ran.index("M400") < k.ran.index("PARK")
          and k.ran[-1] == "HEATERS_OFF" and k.ran.count("PARK") == 1,
          (k.lines, k.ran))
    check("its variable is its own still (SET_GCODE_VARIABLE "
          "MACRO=PRINT_END, printer[\"gcode_macro PRINT_END\"])",
          k.vars["PRINT_END"] == {"count": 1}
          and "count" not in k.vars["print_end"], k.vars)
    k = on(END, CANCEL % "PRINT_END", NEW, BOTH)
    k.run("CANCEL_PRINT")
    check("CANCEL_PRINT with a rename_existing of its own, which runs "
          "PRINT_END: hook, the printer's macro, PRINT_END, Klipper's own "
          "CANCEL_PRINT; cancelled reported once, complete not",
          k.lines == ["pushraker_hook cancelled", "echo: cancel []",
                      "echo: end [] 0", "KLIPPER CANCEL_PRINT"]
          and k.ran.count("HEATERS_OFF") == 2, (k.lines, k.ran))
    # The wrappers read before the printer's macros
    k = on(NEW, BOTH, END, CANCEL % "")
    k.run("CANCEL_PRINT")
    late = list(k.lines)
    k.next_job()
    k.state = "printing"
    k.run("PRINT_END")
    check("the wrappers read first: everything still runs once; a macro "
          "with rename_existing has the hook after it (why their include "
          "is kept last), one without has it first all the same",
          late == ["echo: cancel []", "pushraker_hook cancelled",
                   "KLIPPER CANCEL_PRINT"]
          and k.lines == ["pushraker_hook complete", "echo: end [] 0"],
          (late, k.lines))
    # Pushraker's hook in the macro by hand as well
    k = on(macro("PRINT_END", "_PUSHRAKER_PRINT_END", "PARK",
                 "HEATERS_OFF"), NEW, wraps(("print_end", "PRINT_END")))
    k.run("PRINT_END")
    check("the hook in PRINT_END by hand as well: reported once",
          k.lines == ["pushraker_hook complete"]
          and k.ran[-1] == "HEATERS_OFF", k.lines)
    # pushraker.cfg deleted by hand, the wrappers left
    k = on(END, CANCEL % "", BOTH)
    k.run("PRINT_END X=1")
    k.run("CANCEL_PRINT")
    check("pushraker.cfg gone, the wrappers left: the printer's macros "
          "run as ever, no unknown command",
          k.lines == ["echo: end [X=1] 0", "echo: cancel []",
                      "KLIPPER CANCEL_PRINT"], k.lines)
    # Removed: the stand-ins, and no wrappers
    k = on(END, CANCEL % "", macros.STUB, macros.WRAP_NONE)
    k.run("PRINT_END")
    check("Remove macros: PRINT_END is the printer's own command again",
          k.commands["PRINT_END"] == "PRINT_END"
          and k.lines == ["echo: end [] 0"], (k.commands, k.lines))
    # END_PRINT, and a macro written in lower case
    k = on(END.replace("PRINT_END", "END_PRINT"), NEW,
           wraps(("end_print", "END_PRINT")))
    k.run("END_PRINT")
    check("END_PRINT: the same", k.lines == ["pushraker_hook complete",
                                             "echo: end [] 0"], k.lines)
    k = on(macro("print_end", "PARK", "HEATERS_OFF"), NEW,
           wraps(("PRINT_END", "PRINT_END")))
    k.run("print_end")
    check("a macro written in lower case, wrapped by the section in "
          "capitals", k.lines == ["pushraker_hook complete"]
          and k.ran[-1] == "HEATERS_OFF", k.lines)


def run_room():
    print("A tall print: the printer's own macro lifts too, without looking")
    lifts = (macro("PRINT_END", "G91", "G1 Z50", "G90", "HEATERS_OFF")
             + macro("CANCEL_PRINT", "PRINT_END").replace(
                 "gcode:", "rename_existing: BASE_CANCEL_PRINT\ngcode:"))
    for what, cone in (("", None), ("a delta, ", 200.)):
        bad, lifted = [], 0
        for command, state in (("PRINT_END", "printing"),
                               ("CANCEL_PRINT", "printing"),
                               ("CANCEL_PRINT", "paused")):
            for z in range(20, 271 if cone is None else 201, 5):
                ends = []
                for texts in ((lifts,), (lifts, NEW, BOTH)):
                    k = on(*texts)
                    k.z, k.cone, k.state = float(z), cone, state
                    try:
                        k.run(command)
                    except tm.OutOfRange:
                        pass
                    ends.append("HEATERS_OFF" in k.ran)
                lifted += k.z > z + 50
                if ends[0] != ends[1]:
                    bad.append((command, state, z))
        check(what + "it ends with Pushraker's lift before it wherever it "
              "ends without, printing or paused", not bad and lifted > 50,
              (bad, lifted))


def run_refused():
    print("What Klipper refuses, and what the wrappers' file is")
    try:
        Klippy(NEW, wraps(("print_end", "PRINT_END")))
        said = ""
    except Refused as e:
        said = str(e)
    m = macros.RX_GONE.search(said)
    check("a wrapper whose macro is gone: Klipper refuses to start, and "
          "names the command", bool(m) and m.group(1) == "PRINT_END", said)
    m = macros.RX_GONE.search(
        '{"code":"key169", "msg": "Existing command \'END_PRINT\' not '
        'found in gcode_macro rename", "values": ["END_PRINT"]}')
    check("...in Creality's words too", bool(m)
          and m.group(1) == "END_PRINT")
    k = Klippy(NEW, wraps(("cancel_print", "CANCEL_PRINT")))
    check("a wrapper for CANCEL_PRINT whose macro is gone wraps "
          "Klipper's own", k.commands["CANCEL_PRINT"] == "cancel_print")
    pairs = [("print_end", "PRINT_END"), ("cancel_print", "CANCEL_PRINT")]
    check("the file as Pushraker wrote it is read back",
          macros.wrapped_in(BOTH) == pairs
          and macros.wrapped_in(macros.WRAP_NONE) == []
          and macros.wrapped_in(None) == [])
    check("...with other comments too; one its owner changed is theirs",
          macros.wrapped_in("# mine\n" + BOTH) == pairs
          and macros.wrapped_in(BOTH.replace("{rawparams}", "")) is None
          and macros.wrapped_in(BOTH + macro("X", "PARK")) is None)
    check("a wrapper reads nothing of the printer but whether the hook "
          "is there, and hands on exactly what it was called with",
          re.findall(r"\{[^}]*\}", macros.wrapper("print_end", "PRINT_END"))
          == ['{% if "gcode_macro _PUSHRAKER_PRINT_END" in printer %}',
              "{% endif %}", "{rawparams}"])


def run_wants():
    print("Which macros get a wrapper")

    def cfg(*texts):
        return Klippy(*texts).config

    def wanted(*texts):
        return macros.wants(cfg(*texts))
    check("PRINT_END and CANCEL_PRINT: both, by the name in lower case",
          wanted(END, CANCEL % "", NEW) == [
              ("print_end", "PRINT_END"), ("cancel_print", "CANCEL_PRINT")])
    check("END_PRINT (Creality)", wanted(
        END.replace("PRINT_END", "END_PRINT"), NEW) == [
            ("end_print", "END_PRINT")])
    check("a macro in lower case: the section in capitals", wanted(
        macro("print_end", "PARK"), NEW) == [("PRINT_END", "PRINT_END")])
    check("no such macro (Klipper's own CANCEL_PRINT only): none",
          wanted(NEW, macro("START_PRINT", "G28")) == [])
    check("a macro that runs the hook itself, by either of its names: none "
          "for it", wanted(
              macro("PRINT_END", "  _PUSHRAKER_PRINT_END", "PARK"),
              macro("CANCEL_PRINT", "_CANCEL_PRINT_PUSHRAKER",
                    "PARK").replace(
                  "gcode:", "rename_existing: CANCEL_PRINT_BASE\ngcode:"),
              NEW)
          == [])
    by_old = macro("PRINT_END", "_PRINT_END_NTFY", "PARK")
    check("...by a name from before version 8: none while the printer "
          "keeps those macros; one once it has, or is getting, these",
          macros.wants(cfg(by_old, OLD)) == []
          and macros.wants(cfg(by_old, OLD), True)
          == macros.wants(cfg(by_old, NEW)) == [("print_end", "PRINT_END")])
    check("...the end's hook in CANCEL_PRINT doesn't count for it",
          wanted(macro("CANCEL_PRINT", "_PUSHRAKER_PRINT_END").replace(
              "gcode:", "rename_existing: CANCEL_PRINT_BASE\ngcode:"), NEW)
          == [("cancel_print", "CANCEL_PRINT")])
    check("with the wrappers loaded: the same ones, not wrappers of "
          "wrappers", wanted(END, CANCEL % "", NEW, BOTH) == [
              ("print_end", "PRINT_END"), ("cancel_print", "CANCEL_PRINT")]
          and macros.wrapping(cfg(END, CANCEL % "", NEW, BOTH)) == [
              "PRINT_END", "CANCEL_PRINT"])
    check("the macro gone, its wrapper still loaded: none",
          macros.wants({"gcode_macro print_end": {
              "rename_existing": "_PUSHRAKER_WRAPPED_PRINT_END",
              "gcode": "x"}}) == [])
    un = macros.uncovered
    check("left to the owner: only the end of a print, on a printer with "
          "no PRINT_END or END_PRINT macro",
          un(cfg(NEW, CANCEL % ""), [("cancel_print", "CANCEL_PRINT")])
          == ["end"] and un(cfg(NEW), []) == ["end"]
          and un(cfg(NEW, END), [("print_end", "PRINT_END")]) == []
          and un(cfg(OLD, macro("MY_END", "_PRINT_END_NTFY")), []) == []
          and un(cfg(OLD, macro("MY_END", "_PRINT_END_NTFY")), [], True)
          == un(cfg(NEW, macro("MY_END", "_PRINT_END_NTFY")), []) == ["end"]
          and un(cfg(NEW, macro("MY_END", "_PUSHRAKER_PRINT_END")), [])
          == [])


# ---- a printer: its files, Klipper as it starts with them, Moonraker ------

class Printer:
    """A printer's config folder and its Klipper, through what Pushraker
    uses of Moonraker."""

    def __init__(self, **files):
        self.files = {n: t.encode() for n, t in files.items()}
        self.klipper, self.error, self.state = None, "", "standby"
        self.restarts, self.homed, self.uploads = 0, "", []
        self.unsaved, self.jobs, self.screws = False, [], False
        self.no_history, self.no_uptime = False, False
        self.bed = None         # heater_bed temperature (None: no such object)
        self.bed_null = False   # a heater_bed object that reports a null temp
        self.start()

    def text(self, name="printer.cfg", seen=()):
        """A file with its includes in place (a pattern that matches
        nothing is skipped; a plain name that isn't there is refused)."""
        out = []
        for line in self.files[name].decode().splitlines():
            if line.startswith("#*#"):
                break
            m = RX_INCLUDE.match(line.strip())
            if not m:
                out.append(line)
                continue
            found = sorted(n for n in self.files
                           if fnmatch.fnmatchcase(n, m.group(1)))
            if not found and not re.search(r"[*?\[]", m.group(1)):
                raise Refused(f"Include file '{m.group(1)}' does not exist")
            out += [self.text(n) for n in found if n not in seen]
        return "\n".join(out) + "\n"

    def start(self):
        self.restarts += 1
        try:
            self.klipper, self.error = Klippy(self.text()), ""
        except Refused as e:
            self.klipper, self.error = None, str(e)

    async def fetch_bytes(self, path):
        return self.files.get(path.rsplit("/", 1)[1])

    async def fetch_text(self, path):
        raw = self.files.get(path.rsplit("/", 1)[1])
        return None if raw is None else raw.decode("utf-8", "replace")

    async def upload(self, root, name, data, path=""):
        self.files[name] = data
        if ".pushraker-" not in name:
            self.uploads.append(name)

    async def delete_file(self, path):
        del self.files[path.rsplit("/", 1)[1]]

    async def call(self, method, params=None):
        if method == "server.files.get_directory":
            return {"files": [{"filename": n, "permissions": "rw"}
                              for n in self.files],
                    "disk_usage": {"total": 8 << 30, "free": 4 << 30}}
        if method == "server.files.move":
            name = params["dest"].rsplit("/", 1)[1]
            self.files[name] = self.files.pop(
                params["source"].rsplit("/", 1)[1])
            self.uploads.append(name)
            return {}
        if method == "printer.restart":
            self.start()
            return "ok"
        if method == "printer.info":
            return {"state": "error" if self.error else "ready",
                    "state_message": self.error + "\n\nOnce the underlying "
                    "issue is corrected, use the \"RESTART\"\ncommand"
                    if self.error else "Printer is ready"}
        if self.klipper is None:
            raise RuntimeError("Klippy Host not connected")
        k = self.klipper
        if method == "printer.objects.list":
            return {"objects": ["configfile", "print_stats"] + [
                MACRO + n for n in k.bodies]}
        if method == "server.history.list":
            if self.no_history:
                raise RuntimeError("no [history] component")
            return {"jobs": self.jobs}
        asked = (params or {}).get("objects") or {}
        have = {"configfile": {"config": k.config,
                               "save_config_pending": self.unsaved},
                "print_stats": {"state": self.state},
                "idle_timeout": {"state": "Idle"},
                "toolhead": dict(
                    {"homed_axes": self.homed},
                    **({} if self.no_uptime
                       else {"estimated_print_time": 5000.})),
                "bed_screws": {"is_active": self.screws},
                "heaters": {"available_heaters": []},
                "manual_probe": {"is_active": False},
                **({"heater_bed": {"temperature":
                    None if self.bed_null else self.bed}}
                   if (self.bed is not None or self.bed_null) else {})}
        have.update({MACRO + n: v for n, v in k.vars.items()})
        return {"status": {o: have[o] for o in asked if o in have}}

    def ends(self, command="PRINT_END"):
        k = self.klipper
        k.next_job()                # (each a print job of its own)
        k.state = "printing"
        k.run(HOOKS_ON)
        k.lines, k.ran = [], []
        k.run(command)
        return k.lines


OWN = END + CANCEL % ""
PRINTER_CFG = ("[include macros.cfg]\n[printer]\nkinematics: corexy\n\n"
               + SAVE_CONFIG)


async def run_install():
    print("Add macros, Remove macros")
    p = Printer(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
    before = p.ends()
    st = await macros.page_status(p)
    check("before: the page knows which macros will be wrapped",
          st["wrap_wanted"] == ["PRINT_END", "CANCEL_PRINT"]
          and st["wraps"] == [] and not st["file"], st)
    out = await macros.install(p)
    cfg = p.files["printer.cfg"].decode()
    head = cfg[:cfg.index("#*#")]
    check("Add macros: both files, the wrappers' include the last line "
          "before SAVE_CONFIG's block, which is as it was",
          set(p.uploads) == {"pushraker.cfg", "pushraker_wrap.conf",
                             "printer.cfg"}
          and head.rstrip().endswith(macros.WRAP_INCLUDE)
          and head.count(macros.INCLUDE) == 1
          and cfg.endswith(SAVE_CONFIG)
          and cfg.startswith(PRINTER_CFG[:PRINTER_CFG.index("#*#")]
                             .rstrip()), cfg)
    check("...the printer's own macros aren't touched",
          p.files["macros.cfg"].decode() == OWN)
    check("...nothing is left for the owner to do",
          out["wraps"] == ["PRINT_END", "CANCEL_PRINT"]
          and out["missing"] == [], out)
    check("until Klipper restarts, everything is as before",
          before == ["echo: end [] 0"]
          and p.ends() == ["echo: end [] 1"])
    await p.call("printer.restart")
    check("Klipper starts with them; PRINT_END: hook, then the printer's "
          "own", not p.error and p.ends("PRINT_END A=1") == [
              "pushraker_hook complete", "echo: end [A=1] 0"],
          (p.error, p.klipper and p.klipper.lines))
    st = await macros.page_status(p)
    check("the page: nothing to say, nothing to replace",
          st["missing"] == [] and st["called"] is True
          and st["wraps"] == st["wrap_wanted"]
          == ["PRINT_END", "CANCEL_PRINT"] and st["current"], st)
    p.uploads.clear()
    await macros.install(p)
    check("Add again: only Pushraker's own file is written",
          set(p.uploads) <= {"pushraker.cfg"}, p.uploads)
    # The include not last any more
    moved = p.files["printer.cfg"].decode().replace(
        "#*# <---", "[include late.cfg]\n\n#*# <---", 1)
    p.files["printer.cfg"] = moved.encode()
    p.files["late.cfg"] = b"[respond]\n"
    await macros.wrap_sync(p, p.klipper.config)
    cfg = p.files["printer.cfg"].decode()
    check("something added after the wrappers' include: the include "
          "moves to the end again, once",
          cfg[:cfg.index("#*#")].rstrip().endswith(macros.WRAP_INCLUDE)
          and cfg.count(macros.WRAP_INCLUDE) == 1
          and cfg.count(macros.WRAP_NOTE) == 1
          and "not found in gcode_macro rename" in macros.WRAP_NOTE
          and "[include late.cfg]" in cfg, cfg)
    # Remove
    await macros.remove(p)
    check("Remove macros: the wrappers' file has none, the stand-ins are "
          "in pushraker.cfg",
          macros.wrapped_in(p.files["pushraker_wrap.conf"].decode()) == []
          and macros.is_stub(p.files["pushraker.cfg"].decode()))
    check("...until Klipper restarts it runs the ones it has",
          p.ends() == ["pushraker_hook complete", "echo: end [] 1"])
    await p.call("printer.restart")
    check("...then PRINT_END and CANCEL_PRINT are the printer's own "
          "commands", not p.error and p.ends() == ["echo: end [] 0"]
          and p.klipper.commands["CANCEL_PRINT"] == "CANCEL_PRINT",
          (p.error, p.klipper and p.klipper.commands))
    # Both files deleted by hand, the includes left
    del p.files["pushraker.cfg"], p.files["pushraker_wrap.conf"]
    await p.call("printer.restart")
    check("both files deleted by hand, their includes left: Klipper "
          "starts", not p.error and p.ends() == ["echo: end [] 0"], p.error)

    # A printer with no macro for the end of a print
    p = Printer(**{"printer.cfg": "[printer]\n" + CANCEL % ""})
    out = await macros.install(p)
    check("no PRINT_END or END_PRINT macro: CANCEL_PRINT is wrapped, and "
          "the end is left to the owner (said, with why)",
          out["wraps"] == ["CANCEL_PRINT"] and out["missing"] == ["end"],
          out)
    # None at all
    p = Printer(**{"printer.cfg": "[printer]\n"})
    await macros.install(p)
    check("no macro of its own at all: no wrappers' file, no include",
          "pushraker_wrap.conf" not in p.files
          and macros.WRAP_INCLUDE not in p.files["printer.cfg"].decode())
    await p.call("printer.restart")
    check("...Klipper starts", not p.error, p.error)
    # The hooks in by hand already
    p = Printer(**{"printer.cfg": "[printer]\n" + macro(
        "PRINT_END", "_PUSHRAKER_PRINT_END", "PARK") + macro(
        "CANCEL_PRINT", "_PUSHRAKER_CANCEL_PRINT", "PARK").replace(
        "gcode:", "rename_existing: BASE_CANCEL_PRINT\ngcode:")})
    out = await macros.install(p)
    check("the hooks in the printer's macros by hand already: no "
          "wrappers, nothing said", out["wraps"] == []
          and out["missing"] == []
          and "pushraker_wrap.conf" not in p.files, out)
    # Printing: the configuration isn't asked for, nothing is wrapped yet
    p = Printer(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
    p.state = "printing"
    out = await macros.install(p)
    check("added during a print: the wrappers wait (Klipper isn't asked "
          "for its whole configuration under a print)",
          out["wraps"] == [] and "missing" not in out
          and "pushraker_wrap.conf" not in p.files, out)
    # The wrappers' file changed by its owner
    p = Printer(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
    await macros.install(p)
    mine = p.files["pushraker_wrap.conf"].decode().replace(
        "{rawparams}", "{rawparams} MINE=1")
    p.files["pushraker_wrap.conf"] = mine.encode()
    out = await macros.install(p)
    check("a wrappers' file its owner changed is left as it is",
          p.files["pushraker_wrap.conf"].decode() == mine
          and out["wraps"] is None, out)
    await macros.remove(p)
    check("...Remove macros takes it out all the same",
          macros.wrapped_in(p.files["pushraker_wrap.conf"].decode()) == [])


async def run_renamed():
    print("Macros from before version 8, and a PRINT_END that calls them")
    own = macro("PRINT_END", "_PRINT_END_NTFY", "PARK", "HEATERS_OFF") + (
        CANCEL % "_CANCEL_PRINT_NTFY")
    for release, text in RELEASES.items():
        p = Printer(**{
            "printer.cfg": macros.INCLUDE + "\n" + PRINTER_CFG,
            "macros.cfg": own, "pushraker.cfg": text})
        st = await macros.page_status(p)
        check(f"{release}: known as Pushraker's, loaded, and called",
              st["loaded"] and st["included"] and not st["elsewhere"]
              and st["compare"] == "older" and st["outdated"]
              and st["missing"] == [], st)
        check("...a second copy is never added beside one that came with "
              "the printer", (await macros.status(Printer(**{
                  "printer.cfg": text + own})))["elsewhere"])
        # (these beside them, a firmware's: whichever Klipper read last,
        # one picture, and these count)
        for texts in ((NEW, text), (text, NEW)):
            two = Printer(**{"printer.cfg": "".join(texts) + FIRMWARE.split(
                "\n[gcode_macro CANCEL_PRINT]")[0]})
            k = two.klipper
            k.env.globals["config"] = [MACRO + n for n in k.bodies]
            for o in macros.MACRO_OBJECTS:
                for v in ("complete", "cancelled", "fault"):
                    k.run("SET_GCODE_VARIABLE MACRO=" + o.split()[1]
                          + f" VARIABLE={v} VALUE=2")
            got = two.ends()
            check("...beside these: the end is reported, the newest counts",
                  set(got) == {"pushraker_hook complete"}
                  and "HEATERS_OFF" in k.ran
                  and await macros.running(two) == 8, (got, k.ran))
        await macros.install(p)
        files = dict(p.files)
        check("...until Klipper restarts it goes on as before",
              macros.hooks_in([MACRO + n for n in p.klipper.bodies])
              == macros.OLD_MACRO_OBJECT
              and (await macros.running(p) or 0) < 8)
        await p.call("printer.restart")
        end, cancel = p.ends(), p.ends("CANCEL_PRINT")
        check("...then the picture at the end and at a cancel is taken by "
              "the wrappers, once, and the printer's macro runs on past "
              "the name that is gone",
              not p.error and await macros.running(p) == 8
              and end == ["pushraker_hook complete",
                          'Unknown command:"_PRINT_END_NTFY"']
              and cancel[0] == "pushraker_hook cancelled"
              and sum("pushraker_hook" in x for x in cancel) == 1
              and "HEATERS_OFF" in p.klipper.ran, (p.error, end, cancel))
        await macros.wrap_sync(p, await macros.klipper_config(p), new=True)
        check("...nothing changes after that", p.files == files)
        await macros.remove(p)
        await p.call("printer.restart")
        check("...Remove macros leaves no name of theirs with NTFY in it",
              not p.error and not [n for n in p.klipper.bodies
                                   if "NTFY" in n.upper()],
              list(p.klipper.bodies))
        # ...and straight from the older ones
        p = Printer(**{
            "printer.cfg": macros.INCLUDE + "\n" + PRINTER_CFG,
            "macros.cfg": own, "pushraker.cfg": text})
        await macros.remove(p)
        await p.call("printer.restart")
        check("...the same straight from that release's",
              not p.error and not [n for n in p.klipper.bodies
                                   if "NTFY" in n.upper()],
              list(p.klipper.bodies))


async def run_two_copies():
    print("An older copy of the firmware's, beside Pushraker's own")
    import test_review_core as rc
    text = RELEASES["v0.5.0b4"]
    p = Printer(**{
        "printer.cfg": text + macros.INCLUDE + "\n" + PRINTER_CFG,
        "macros.cfg": OWN, "pushraker.cfg": text})
    server, c, _log = rc.mk(["pushraker_error"])
    server.client = p
    c._on_printer = False
    notes, restarts, said = {}, [], []

    async def note(**kw):
        notes.update(kw)

    async def noted(key):
        return notes.get(key)

    async def told(was, now, ok, later=False):
        said.append((now, later))

    async def yes(client, cool=None):
        return True
    c._macros_note, c._macros_noted, c.macros_update = note, noted, told
    real, lost = macros.restart, macros.nothing_to_lose

    async def restart(client, printer):
        restarts.append(1)
        return await real(client, printer)
    macros.restart, macros.nothing_to_lose = restart, yes
    try:
        await c._macros_replace(p, await macros.status(p))
    finally:
        macros.restart, macros.nothing_to_lose = real, lost
        c._closed = True
    loaded = [o for o in macros.MACRO_OBJECTS
              if o in [MACRO + n for n in p.klipper.bodies]]
    check("updated with one restart, and done: nothing is waited for or "
          "kept, with both copies in Klipper",
          len(loaded) == 2 and not p.error and len(restarts) == 1
          and notes.get("kept") is None and said == [(8, False)],
          (loaded, p.error, restarts, notes.get("kept") is None, said))


async def run_follow():
    print("The printer's macros change later")
    import test_review_core as rc
    pn = rc.pn
    p = Printer(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
    await macros.install(p)
    await p.call("printer.restart")
    server, c, log = rc.mk(["pushraker_error"])
    server.client = p
    c._on_printer = False
    sent = []
    c._pushraker_error = lambda what, cause, **k: sent.append((what, cause))
    # PRINT_END deleted (another macro package): Klipper can't start
    p.files["macros.cfg"] = (CANCEL % "").encode()
    await p.call("printer.restart")
    check("the printer's PRINT_END deleted: Klipper refuses to start",
          "Existing command 'PRINT_END' not found" in p.error, p.error)
    got = await c._wraps_heal()
    check("...Pushraker takes that wrapper out and restarts Klipper, "
          "which starts; CANCEL_PRINT keeps its wrapper",
          got == "PRINT_END" and not p.error
          and macros.wrapped_in(p.files["pushraker_wrap.conf"].decode())
          == [("cancel_print", "CANCEL_PRINT")]
          and p.ends("CANCEL_PRINT") == [
              "pushraker_hook cancelled", "echo: cancel []",
              "KLIPPER CANCEL_PRINT"], (got, p.error))
    check("...and says so, with Klipper's own words", len(sent) == 1
          and "PRINT_END" in sent[0][0]
          and sent[0][1].startswith("Existing command 'PRINT_END'"), sent)
    check("...the printer's own files as they were",
          p.files["macros.cfg"].decode() == CANCEL % "")
    check("Klipper ready: nothing to heal",
          await c._wraps_heal() == "" and len(sent) == 1)
    # The same, by itself: Klipper went away (a restart) and came back
    # refusing to start
    was = dict(p.files)
    p.files["pushraker_wrap.conf"] = BOTH.encode()
    await p.call("printer.restart")
    refused = p.error
    real, pn.WRAPS_WATCH = pn.WRAPS_WATCH, (.01, 2.)
    try:
        await c._on_klippy_gone()
        for _ in range(100):
            if not p.error:
                break
            await asyncio.sleep(.02)
        await asyncio.sleep(.05)
    finally:
        pn.WRAPS_WATCH = real
    check("Klipper restarts and can't start: mended without anybody "
          "asking, and the watch ends", "PRINT_END" in refused
          and not p.error and len(sent) == 2
          and not c._wraps_watching, (refused, p.error, sent))
    # The macros deleted, the printer switched off for longer than the
    # quick looks, then on: Klipper reads the files only then
    p.files["pushraker_wrap.conf"] = BOTH.encode()
    p.files["macros.cfg"] = b""
    call, off = p.call, [True]

    async def away(method, params=None):
        if off[0]:
            raise ConnectionError("not connected")
        return await call(method, params)
    p.call = away
    real = pn.WRAPS_WATCH, pn.WRAPS_WATCH_SLOW
    pn.WRAPS_WATCH, pn.WRAPS_WATCH_SLOW = (.01, .1), .05
    try:
        await c._on_klippy_gone()
        await parts.pause(.4)
        await call("printer.restart")
        refused, off[0] = p.error, False
        for _ in range(100):
            if not c._wraps_watching:
                break
            await asyncio.sleep(.02)
    finally:
        pn.WRAPS_WATCH, pn.WRAPS_WATCH_SLOW = real
        del p.call
    check("switched off for long, and both macros gone when it is on "
          "again: mended all the same", "PRINT_END" in refused
          and not p.error and not c._wraps_watching,
          (refused, p.error, sent))
    del sent[1:]
    p.files = was
    await p.call("printer.restart")
    # Klipper in trouble of its own: not Pushraker's to mend
    was = dict(p.files)
    p.files["printer.cfg"] = b"[include gone.cfg]\n" + p.files["printer.cfg"]
    await p.call("printer.restart")
    check("another error of Klipper's: nothing of the wrappers' touched",
          p.error and await c._wraps_heal() == ""
          and p.files["pushraker_wrap.conf"] == was["pushraker_wrap.conf"],
          p.error)
    p.files = was
    await p.call("printer.restart")
    # A macro comes: END_PRINT
    p.files["macros.cfg"] = (CANCEL % "" + END.replace(
        "PRINT_END", "END_PRINT")).encode()
    await p.call("printer.restart")
    n = p.restarts
    await c._wraps_follow()
    check("an END_PRINT macro added later: its wrapper is written when "
          "Klipper is next ready, and Klipper restarted as nothing is "
          "homed or hot", macros.wrapped_in(
              p.files["pushraker_wrap.conf"].decode()) == [
              ("end_print", "END_PRINT"), ("cancel_print", "CANCEL_PRINT")]
          and p.restarts == n + 1 and not p.error
          and p.ends("END_PRINT") == ["pushraker_hook complete",
                                      "echo: end [] 0"],
          (p.files["pushraker_wrap.conf"], p.restarts - n, p.error))
    p.state = "complete"
    after = await macros.nothing_to_lose(p)
    p.state = "standby"
    check("a print has ended since Klipper started (a delayed G-code of its "
          "end can be waiting): not restarted unasked; nothing printed: it "
          "can be", not after and await macros.nothing_to_lose(p))
    n, p.uploads = p.restarts, []
    await c._wraps_follow()
    check("...looked at again: nothing written, no restart",
          p.restarts == n and not p.uploads, (p.restarts - n, p.uploads))
    # A macro goes, with a calibration to save: no restart
    p.files["macros.cfg"] = (CANCEL % "" + END).encode()
    await p.call("printer.restart")      # (END_PRINT gone: refused)
    await c._wraps_heal()
    p.unsaved = True
    n = p.restarts
    await c._wraps_follow()
    check("PRINT_END instead of END_PRINT, a calibration not saved: the file "
          "follows, Klipper is not restarted for it",
          macros.wrapped_in(p.files["pushraker_wrap.conf"].decode()) == [
              ("print_end", "PRINT_END"), ("cancel_print", "CANCEL_PRINT")]
          and p.restarts == n, (p.files["pushraker_wrap.conf"],
                                p.restarts - n))
    # Keep macros up to date off: the wrappers aren't followed
    p.unsaved = False
    p.homed = "xyz"
    check("homed axes are nothing to lose", await macros.nothing_to_lose(p))
    for ago, want in ((600, False), (6000, True)):
        p.jobs = [{"end_time": time.time() - ago}]
        check(f"a print ended {ago} s ago, its file cleared (standby again), "
              f"Klipper up 5000 s: {'nothing' if want else 'something'} to "
              "lose", await macros.nothing_to_lose(p) is want)
    p.jobs = []
    check("a history that answers with no jobs (never printed): can restart",
          await macros.nothing_to_lose(p))
    for ended, why in ((None, "a print still running (no end_time)"),
                       (time.time() + 7200, "the printer's clock ahead"),
                       (10_000_000, "the printer's clock wrong (near 1970)")):
        p.jobs = [{"end_time": ended}]
        check(f"{why}: something to lose",
              not await macros.nothing_to_lose(p))
    p.jobs = [{"end_time": time.time() - 600}]
    p.no_history = True
    check("no history component, or it won't answer: something to lose",
          not await macros.nothing_to_lose(p))
    # A printer with no history: the bed-cool check decides instead
    check("no history: no_history() says the cool check must decide",
          await macros.no_history(p, 5000.))
    check("no history, the bed has held steady (cool True): nothing to lose",
          await macros.nothing_to_lose(p, cool=_const(True)))
    check("no history, the bed still changing (cool False): something to "
          "lose", not await macros.nothing_to_lose(p, cool=_const(False)))
    check("no history, no heated bed at all (cool None): idle alone, so it "
          "can restart", await macros.nothing_to_lose(p, cool=_const(None)))
    p.no_history, p.jobs = False, [{"end_time": time.time() - 6000}]
    check("a history that answers (print long over): decided without the "
          "cool check, which is never called",
          await macros.no_history(p, 5000.) is False
          and await macros.nothing_to_lose(p, cool=_boom))
    p.no_history, p.jobs = False, [{"end_time": time.time() - 600}]
    p.no_uptime = True
    check("no uptime to bound the window: something to lose",
          not await macros.nothing_to_lose(p))
    p.no_uptime = False
    p.jobs, p.screws = [], True
    check("the bed being leveled by hand: not restarted",
          not await macros.nothing_to_lose(p) and not await macros.idle(p))
    p.screws = False
    p.homed = ""
    p.files["macros.cfg"] = OWN.replace("PRINT_END", "END_PRINT").encode()
    await p.call("printer.restart")
    await c._wraps_heal()
    c.settings = dict(c.settings or {}, macros_update=False)
    p.uploads = []
    await c._wraps_follow()
    check("Keep macros up to date off: nothing follows (but a Klipper "
          "that couldn't start was mended all the same)",
          not p.uploads and not p.error and macros.wrapped_in(
              p.files["pushraker_wrap.conf"].decode()) == [
              ("cancel_print", "CANCEL_PRINT")], p.uploads)
    st = await macros.page_status(p)
    check("...the page offers Replace macros for it: the wrappers aren't "
          "the ones the printer's macros ask for",
          st["current"] and st["wraps"] == ["CANCEL_PRINT"]
          and st["wrap_wanted"] == ["END_PRINT", "CANCEL_PRINT"], st)
    # The firmware's own macros: nothing, ever
    c.settings = dict(c.settings, macros_update=True)
    u1 = Printer(**{"printer.cfg": "[printer]\n" + NEW + OWN})
    server.client = u1
    await c._wraps_follow()
    check("macros that came with the firmware (no file of Pushraker's): "
          "nothing is written", not u1.uploads, u1.uploads)
    try:
        await macros.install(u1)
        said = ""
    except RuntimeError as e:
        said = str(e)
    check("...and Add macros refuses", "already has" in said
          and not u1.uploads, said)
    c._closed = True
    del pn


class Unsteady(Printer):
    """...whose next file requests fail: "none" (no answer, the websocket
    stays) or an HTTP status."""

    def __init__(self, **files):
        super().__init__(**files)
        self.fail = []

    async def fetch(self, path):
        how = self.fail.pop(0) if self.fail else None
        if how == "none":
            raise OSError("Timeout during request")
        if how:
            return how, ""
        text = await super().fetch_text(path)
        return (404, "") if text is None else (200, text)

    async def fetch_text(self, path):
        # (the connector's: None for whatever isn't the file)
        try:
            status, text = await self.fetch(path)
        except OSError:
            return None
        return text if status == 200 else None


async def said(coro):
    try:
        return await coro
    except RuntimeError as e:
        return f"error: {e}"


async def run_unsteady():
    print("A file request that fails isn't a file that isn't there")
    for how in ("none", 502):
        p = Unsteady(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
        await macros.install(p)
        await p.call("printer.restart")
        p.files["macros.cfg"] = (CANCEL % "").encode()
        await p.call("printer.restart")
        info = await p.call("printer.info")
        p.fail = [how]
        got = await said(macros.heal(p, info))
        check(f"{how}: a wrapper keeps Klipper from starting: not given up "
              "on", bool(p.error) and got.startswith("error: Couldn't read"),
              got)
        check("...asked again, it is taken out",
              await macros.heal(p, info) == "PRINT_END")
        await p.call("printer.restart")
        check("...and Klipper starts", not p.error, p.error)

        p = Unsteady(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
        await macros.install(p)
        mine = p.files[macros.WRAP_FILE].replace(
            b"    _PUSHRAKER_WRAPPED_PRINT_END", b"    M118 mine\n"
            b"    _PUSHRAKER_WRAPPED_PRINT_END")
        p.files[macros.WRAP_FILE] = mine
        p.fail = [how]
        got = await said(macros.wrap_sync(p, p.klipper.config))
        check(f"{how}: an owner's edited wrappers stay",
              p.files[macros.WRAP_FILE] == mine
              and str(got).startswith("error: Couldn't read"), got)

        old = p.files[macros.MACRO_FILE].decode()
        p.fail = [how]
        got = await said(macros.put_back(p, "the old ones", old))
        check(f"{how}: macros Klipper can't start with: the older ones "
              "aren't forgotten", str(got).startswith("error: Couldn't read")
              and await macros.put_back(p, "the old ones", old)
              and p.files[macros.MACRO_FILE] == b"the old ones", got)
    p = Unsteady(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
    await macros.install(p)
    check("no wrappers' file yet (404): written", macros.WRAP_FILE in p.files)


async def run_plain():
    """Creality's Klipper opens each include of printer.cfg by the name as
    it is written when it saves its configuration (CXSAVE_CONFIG, in the
    Hi's START_PRINT): a pattern there ends the print."""
    print("A printer whose Klipper can't save with a pattern in an include")

    def saves(p):
        """get_additional_included_config and the open after it"""
        for line in p.files["printer.cfg"].decode().splitlines():
            m = RX_INCLUDE.match(line.strip())
            if m and m.group(1) not in p.files:
                return f"can't open {m.group(1)}"
        return ""
    own = ("[printer]\n" + macro("END_PRINT", "PARK", "HEATERS_OFF")
           + "\n#*# <---------------------- SAVE_CONFIG ----\n#*# [mesh]\n")
    p = Printer(**{"printer.cfg": own})
    p.plain_include = True
    await macros.install(p)
    p.start()
    cfg = p.files["printer.cfg"].decode()
    check("Add macros: the files' plain names, and it can save",
          "[include pushraker.cfg]" in cfg and not saves(p)
          and "[include pushraker_wrap.conf]" in cfg and "?" not in cfg
          and p.klipper is not None, (saves(p), cfg, p.error))
    st = await macros.status(p, [])
    check("...seen as there", st["included"] and st["wrap_included"]
          and not st["old_include"], st)
    p.uploads.clear()
    await macros.wrap_sync(p, p.klipper.config)
    check("...and nothing written again", p.uploads == [], p.uploads)
    # As every Pushraker before this one left it
    old = Printer(**{"printer.cfg": own})
    await macros.install(old)
    old.start()
    check("a pattern there: it can't save (as on the Hi)",
          saves(old) == "can't open pushraker.cf?", saves(old))
    old.plain_include = True
    await macros.wrap_sync(old, old.klipper.config)
    cfg = old.files["printer.cfg"].decode()
    check("...put right the next time Klipper is ready",
          not saves(old) and cfg.count("[include") == 2
          and "[mesh]" in cfg, cfg)
    old.start()
    check("...and Klipper starts with it", old.klipper is not None, old.error)
    for name in (macros.MACRO_FILE, macros.WRAP_FILE):
        gone = old.files.pop(name)
        old.start()
        info = await old.call("printer.info")
        got = await macros.heal(old, info)
        old.start()
        check(f"{name} deleted by hand: put back, and Klipper starts",
              got == name and old.klipper is not None, (got, info, old.error))
        old.files[name] = gone
    # ...and one whose owner put the hook into END_PRINT by hand, as 0.5.0b2
    # asked: nothing to wrap
    hand = Printer(**{"printer.cfg": (
        "[printer]\n" + macro("END_PRINT", "_PUSHRAKER_PRINT_END", "PARK")
        + "\n[include pushraker.cf?]\n"
        + "\n#*# <---------------------- SAVE_CONFIG ----\n#*# [mesh]\n"),
        "pushraker.cfg": NEW})
    hand.plain_include = True
    check("a pattern, and the hooks put in by hand: it can't save",
          saves(hand).startswith("can't open pushraker.cf")
          and macros.wants(hand.klipper.config) == [], saves(hand))
    await macros.wrap_sync(hand, hand.klipper.config)
    cfg = hand.files["printer.cfg"].decode()
    hand.start()
    check("...put right the next time Klipper is ready, with no wrappers",
          not saves(hand) and cfg.count("[include") == 1 and "[mesh]" in cfg
          and hand.klipper is not None
          and "printer.cfg" in hand.uploads, (cfg, hand.error))
    hand.uploads.clear()
    await macros.wrap_sync(hand, hand.klipper.config)
    check("...and nothing written again", hand.uploads == [], hand.uploads)
    # ...whose wrappers' file somebody deleted, the pattern still there
    hand.files["printer.cfg"] = hand.files["printer.cfg"].replace(
        b"\n#*#", b"\n[include pushraker_wrap.con?]\n\n#*#", 1)
    hand.start()
    await macros.wrap_sync(hand, hand.klipper.config)
    hand.start()
    check("...a pattern whose file is gone: Klipper starts with what is "
          "written", not saves(hand) and hand.klipper is not None,
          (saves(hand), hand.error))
    await macros.remove(old)
    old.start()
    check("Remove macros: it can save and start",
          not saves(old) and old.klipper is not None, old.error)


async def run_plain_ready():
    """...and where the wrappers don't follow (_wraps_follow returns
    early), printer.cfg is still put right when Klipper is ready."""
    print("...whatever the macros' state, when Klipper is ready")
    import test_review_core as rc
    pn = rc.pn

    def saves(p):
        for line in p.files["printer.cfg"].decode().splitlines():
            m = RX_INCLUDE.match(line.strip())
            if m and m.group(1) not in p.files:
                return f"can't open {m.group(1)}"
        return ""
    own = ("[printer]\n" + macro("END_PRINT", "PARK", "HEATERS_OFF")
           + "\n#*# <---------------------- SAVE_CONFIG ----\n#*# [mesh]\n")

    async def before():
        """As every Pushraker before left a Hi: both includes patterns"""
        p = Printer(**{"printer.cfg": own})
        await macros.install(p)
        p.start()
        server, c, _ = rc.mk(["pushraker_error"])
        server.client = p
        c._on_printer = False
        c.printer = type("Hi", (), {"plain_include": True, "objects": (),
                                    "restart_call": ""})()
        return p, c

    async def ready(p, c):
        was = p.restarts
        await c._wraps_follow()
        cfg = p.files["printer.cfg"].decode()
        p.start()
        return (not saves(p) and "?" not in cfg and "[mesh]" in cfg
                and p.klipper is not None and p.restarts == was + 1), cfg

    p, c = await before()
    check("both includes patterns: it can't save",
          saves(p) == "can't open pushraker.cf?"
          and "[include pushraker_wrap.con?]"
          in p.files["printer.cfg"].decode(), saves(p))
    p.plain_include = True
    await macros.remove(p)
    p.start()
    ok, cfg = await ready(p, c)
    check("Remove macros: put right, the stand-ins as they were, no "
          "wrappers, Klipper not restarted", ok and cfg.count("[include") == 2
          and macros.is_stub(p.files["pushraker.cfg"].decode())
          and b"rename_existing" not in p.files["pushraker_wrap.conf"],
          (saves(p), cfg))
    p, c = await before()
    c.settings = dict(c.settings or {}, macros_update=False)
    wraps_were = p.files["pushraker_wrap.conf"]
    ok, cfg = await ready(p, c)
    check("Keep macros up to date off: put right, the files untouched",
          ok and cfg.count("[include") == 2
          and p.files["pushraker_wrap.conf"] == wraps_were
          and p.uploads[-1] == "printer.cfg", (saves(p), cfg, p.uploads))
    p, c = await before()
    theirs = p.files["pushraker_wrap.conf"] + b"\n[gcode_macro MINE]\n" \
        b"gcode:\n    M117 mine\n"
    p.files["pushraker_wrap.conf"] = theirs
    ok, cfg = await ready(p, c)
    check("wrappers their owner changed: put right, their file untouched",
          ok and p.files["pushraker_wrap.conf"] == theirs
          and "MINE" in p.klipper.bodies, (saves(p), cfg))
    p, c = await before()
    del p.files["pushraker.cfg"], p.files["pushraker_wrap.conf"]
    p.start()
    ok, cfg = await ready(p, c)
    check("both files deleted by their owner: the includes go, nothing "
          "comes back, Klipper starts", ok and "pushraker" not in cfg.lower()
          and "pushraker.cfg" not in p.files
          and "pushraker_wrap.conf" not in p.files, (saves(p), cfg, p.error))
    p.uploads.clear()
    await c._wraps_follow()
    check("...and nothing written again", p.uploads == [], p.uploads)
    p, c = await before()
    p.state = "printing"
    was = p.files["printer.cfg"]
    real, pn.INCLUDES_EVERY = pn.INCLUDES_EVERY, .02
    try:
        await c._wraps_follow()
        await parts.pause(.1)
        check("under a print: nothing written",
              p.files["printer.cfg"] == was and c._includes_waiting)
        p.state = "complete"
        await parts.pause(.2)
        check("...and put right once the print is over", not saves(p)
              and not c._includes_waiting, saves(p))
    finally:
        pn.INCLUDES_EVERY = real
    # A disk that is almost full: put right all the same (the file doesn't
    # grow); with no room for the file beside it, left whole and not told
    p, c = await before()
    c._disk = object()
    told = []
    c._pushraker_error = lambda *a, **k: told.append(a)
    await c._includes_right()
    check("disk almost full: put right all the same", c.disk_low()
          and not saves(p) and "?" not in p.files["printer.cfg"].decode()
          and told == [], (saves(p), told))
    p, c = await before()
    c._disk = object()
    c._pushraker_error = lambda *a, **k: told.append(a)
    was, call = dict(p.files), p.call

    async def full(method, params=None):
        got = await call(method, params)
        if method == "server.files.get_directory":
            got["disk_usage"]["free"] = 4096
        return got
    p.call = full
    await c._includes_right()
    check("...no room at all: nothing written, nothing left behind, "
          "nothing told", p.files == was and told == [], (p.uploads, told))
    # A printer that takes patterns: never touched
    p, c = await before()
    c.printer.plain_include = False
    was = p.files["printer.cfg"]
    await c._includes_right()
    check("a printer that saves with patterns: as it was",
          p.files["printer.cfg"] == was)
    # A Creality whose harness isn't the one running (not chosen yet, not
    # downloaded, an older one): known by what the printer has
    p, c = await before()
    c.printer.plain_include, c.printer.objects = False, ("box", "extruder",
                                                         "motor_control")
    ok, cfg = await ready(p, c)
    check("no harness, but a Creality's box: put right all the same", ok,
          (saves(p), cfg))
    await c._includes_right()
    await macros.install(p)
    check("...and a new Add macros keeps them plain", "?" not in
          p.files["printer.cfg"].decode() and not saves(p),
          p.files["printer.cfg"])
    calls, was = [], p.call

    async def call(method, params=None):
        calls.append(method)
        return {"state": "ready"} if method == "printer.info" else None
    p.call = call
    await macros.restart(p, c.printer)
    p.call = was
    check("...and is restarted the way it can home after",
          calls[0] == "printer.firmware_restart", calls)


def run_versions():
    print("The macros' version")
    import hashlib
    check("version 8, known (kept up to date from here on)",
          macros.macro_version(NEW) == 8 and hashlib.sha256(
              macros._body(NEW).encode()).hexdigest() in macros.KNOWN)
    check("the wrappers' file isn't the macros' file: what differs from "
          "printer to printer never makes pushraker.cfg look edited",
          macros.WRAP_FILE != macros.MACRO_FILE
          and not fnmatch.fnmatchcase(macros.WRAP_FILE, "pushraker.cf?")
          and not fnmatch.fnmatchcase(macros.WRAP_FILE, "*.cfg")
          and fnmatch.fnmatchcase(macros.WRAP_FILE,
                                  macros.WRAP_INCLUDE[9:-1]))


async def run_cool():
    """_bed_cool: the heated-bed-steady check behind the no-history auto
    macro-restart, with a clock we drive (COOL_WINDOW is 10 real minutes)."""
    import types as _types
    from pushraker import component
    check = tm.check
    clock = [1000.]
    real = component.time
    component.time = _types.SimpleNamespace(
        monotonic=lambda: clock[0], time=real.time, sleep=real.sleep)
    try:
        bc = component.PushNotifications._bed_cool
        me = _types.SimpleNamespace(_bed_log=[], name="p")
        p = Printer(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
        W = component.COOL_WINDOW
        p.bed = None
        me._bed_log = [(0., 1.)]
        check("bed-cool: no heater_bed object -> None, and the log is "
              "cleared", await bc(me, p) is None and me._bed_log == [])
        # Holds within 5C across the window: True, but only once a full
        # window has actually been watched
        clock[0], p.bed = 1000., 40.
        r0 = await bc(me, p)
        clock[0], p.bed = 1000. + W - 1., 42.
        r1 = await bc(me, p)
        clock[0], p.bed = 1000. + W + 1., 44.
        r2 = await bc(me, p)
        check("bed-cool: steady within 5C is True only after a full window "
              "(before then, False)",
              r0 is False and r1 is False and r2 is True, (r0, r1, r2))
        # A big drop that falls in a gap between two sparse samples is still
        # caught (the pre-window reading anchors the range)
        me._bed_log = []
        clock[0], p.bed = 2000., 80.
        await bc(me, p)
        clock[0], p.bed = 2000. + W + 1., 60.
        check("bed-cool: a >5C change across the window is False even when "
              "it falls in a gap between samples", await bc(me, p) is False)
        # An unreadable temperature is not treated as steady
        clock[0], p.bed = 3000., "warm"
        check("bed-cool: an unreadable temperature -> False",
              await bc(me, p) is False)
        # A heater_bed that IS there but reports a null temperature is not
        # "no bed" (which would let a restart through): it's not steady, and
        # the log is kept so the window isn't thrown away on a transient null
        me._bed_log = [(2999., 40.)]
        p.bed, p.bed_null = None, True
        r = await bc(me, p)
        check("bed-cool: heater_bed present but temperature null -> False, "
              "and the log is kept (not treated as 'no bed')",
              r is False and me._bed_log == [(2999., 40.)], (r, me._bed_log))
        p.bed_null = False
    finally:
        component.time = real


async def run_cool_wait():
    """_macros_cool_wait: the loop that, on a printer with no history
    component, waits for the bed to hold steady and then restarts Klipper
    for new macros. Driven with a clock that jumps a third of a window each
    reading, so a few ticks cover a full window."""
    import types as _types
    import test_review_core as rc
    from pushraker import component
    check = tm.check
    p = Printer(**{"printer.cfg": PRINTER_CFG, "macros.cfg": OWN})
    await macros.install(p)
    await p.call("printer.restart")
    server, c, log = rc.mk(["pushraker_error"])
    server.client = p
    c._on_printer = False
    p.no_history = True              # no history component: the bed decides
    p.bed = 30.0                     # a steady, cool bed
    now_v = (await macros.running(p) or 0) + 1

    tick = [0.]

    def mono():
        tick[0] += component.COOL_WINDOW / 3.
        return tick[0]

    restarts = [0]

    async def restart(client, printer=None):
        restarts[0] += 1

    real_time, real_restart = component.time, macros.restart
    real_every = component.COOL_EVERY
    component.time = _types.SimpleNamespace(
        monotonic=mono, time=real_time.time, sleep=real_time.sleep)
    macros.restart = restart
    component.COOL_EVERY = .001
    try:
        await asyncio.wait_for(
            c._macros_cool_wait(now_v), timeout=5.)
        once = restarts[0]
        # A bed that never settles: it keeps waiting, never restarts
        tick[0], restarts[0], p.bed = 0., 0, 30.

        def drift():
            tick[0] += component.COOL_WINDOW / 3.
            p.bed = 30.0 + tick[0] / component.COOL_WINDOW * 20.
            return tick[0]

        component.time.monotonic = drift
        try:
            await asyncio.wait_for(
                c._macros_cool_wait(now_v), timeout=.5)
        except asyncio.TimeoutError:
            pass
        drifted = restarts[0]
        # Klipper gone (a reconnect): the loop re-reads self.server.client
        # each pass and bails when it is None, rather than hammering a stale
        # handle
        tick[0], restarts[0], p.bed = 0., 0, 30.
        component.time.monotonic = mono
        server.client = None
        await asyncio.wait_for(c._macros_cool_wait(now_v), timeout=1.)
        gone = restarts[0]
        server.client = p
    finally:
        component.time, macros.restart = real_time, real_restart
        component.COOL_EVERY = real_every
    check("cool-wait: a no-history printer with a steady cool bed is "
          "restarted for the macros once a full window has passed",
          once == 1, once)
    check("cool-wait: a bed that keeps drifting is never restarted for "
          "(it waits)", drifted == 0, drifted)
    check("cool-wait: the client gone (reconnect) ends the loop, no restart",
          gone == 0, gone)


if __name__ == "__main__":
    extensions.REGISTRY  # (the package's macros: macros.install reads them)
    run_wrapped()
    run_room()
    run_refused()
    run_wants()
    asyncio.run(run_install())
    asyncio.run(run_renamed())
    asyncio.run(run_two_copies())
    asyncio.run(run_follow())
    asyncio.run(run_unsteady())
    asyncio.run(run_plain())
    asyncio.run(run_plain_ready())
    asyncio.run(run_cool())
    asyncio.run(run_cool_wait())
    run_versions()
    print(f"\n{tm._passes} passed, {tm._failures} failed")
    sys.exit(1 if tm._failures else 0)
