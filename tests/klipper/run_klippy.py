#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Klippy in its batch mode (klippy.py -i -o -d), from the given source
tree, with every console line and every command it runs written to a
trace file. Nothing of Klipper's is replaced but where a console line
goes; _TEST_STATE puts print_stats into "printing" (print_stats' own
note_start), as SDCARD_PRINT_FILE would.

run_klippy.py <klipper tree> <config> <gcode> <trace> [dict]"""
import os
import sys

tree, cfg, gcode_file, trace_path = sys.argv[1:5]
# Klipper of 2022 and 2023 was written for Python up to 3.11: what Python
# 3.12 took away is given back here (nothing of Klipper's own is changed)
import configparser  # noqa: E402
if not hasattr(configparser.RawConfigParser, "readfp"):
    configparser.RawConfigParser.readfp = \
        lambda self, fp, filename=None: self.read_file(fp, filename)
# (the MCU's dictionary: the tree's own linux-process build)
dictionary = sys.argv[5] if len(sys.argv) > 5 else os.path.join(
    tree, "out", "klipper.dict")
if os.path.exists(os.path.join(tree, "klippy", "printer.py")):
    # Kalico: klippy is a package there
    sys.path.insert(0, tree)
    from klippy import gcode, toolhead  # noqa: E402
    from klippy import printer as klippy  # noqa: E402
else:
    sys.path.insert(0, os.path.join(tree, "klippy"))
    import gcode  # noqa: E402
    import klippy  # noqa: E402
    import toolhead  # noqa: E402

trace = open(trace_path, "w")


def say(kind, text):
    trace.write(f"{kind} {text}\n")
    trace.flush()


def respond_raw(self, msg):
    for line in msg.splitlines():
        say("SAID", line)


gcode.GCodeDispatch.respond_raw = respond_raw
gcode.GCodeDispatch._respond_error = lambda self, msg: say(
    "ERROR", msg.replace("\n", " | "))
_init = gcode.GCodeDispatch.__init__


def init(self, printer):
    _init(self, printer)

    def state(gcmd):
        ps = printer.lookup_object("print_stats")
        want = gcmd.get("STATE")
        if want == "printing":
            ps.set_current_file("part.gcode")
            ps.note_start()
        elif want == "paused":
            ps.note_pause()
        elif want == "complete":
            ps.note_complete()
        elif want == "cancelled":
            ps.note_cancel()
    self.register_command("_TEST_STATE", state)


gcode.GCodeDispatch.__init__ = init
# Batch mode has no MCU clock: toolhead's estimated_print_time is 0 for
# ever there. On a printer it runs with the host's clock; the hooks tell
# one print job from the next by it, so here it is the host's clock too
_status = toolhead.ToolHead.get_status


def status(self, eventtime):
    out = dict(_status(self, eventtime))
    out["estimated_print_time"] = eventtime
    return out


toolhead.ToolHead.get_status = status
_connect = klippy.Printer._connect


def connect(self, eventtime):
    out = _connect(self, eventtime)
    say("STATE", self.state_message.strip().replace("\n", " | ")
        if self.state_message != klippy.message_ready else "ready")
    return out


klippy.Printer._connect = connect
sys.argv = ["klippy.py", cfg, "-i", gcode_file, "-o", "/dev/null",
            "-d", dictionary, "-l", trace_path + ".log"]
klippy.main()
