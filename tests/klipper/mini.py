#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""For Klipper trees that don't run in batch mode here (the makers' own:
Creality's, Snapmaker's): their real gcode.py, configfile.py,
extras/gcode_macro.py and extras/respond.py, on a stand-in printer that
only loads sections and sends events as klippy.py does. No toolhead: the
hook's Jinja isn't run here (pushraker.cfg isn't loaded), only the
wrapping itself.

    python3 tests/klipper/mini.py <maker's klipper tree> <mainline tree>
"""
import importlib
import os
import sys
import tempfile

tree = sys.argv[1]
# The reactor (timers, greenlets: not what is looked at) is mainline's:
# the makers' needs their own compiled C helper, built for their boards
MAIN = os.path.join(sys.argv[2] if len(sys.argv) > 2 else tree, "klippy")
sys.path.insert(0, MAIN)
import chelper  # noqa: E402,F401
import reactor  # noqa: E402
sys.path.remove(MAIN)
sys.path.insert(0, os.path.join(tree, "klippy"))
import configparser  # noqa: E402
if not hasattr(configparser.RawConfigParser, "readfp"):
    configparser.RawConfigParser.readfp = \
        lambda self, fp, filename=None: self.read_file(fp, filename)
import configfile  # noqa: E402
import gcode  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(
    __file__)), "..", "..", "src"))
from pushraker import macros  # noqa: E402


class Printer:
    config_error = configfile.error
    command_error = gcode.CommandError

    def __init__(self, path):
        self.args = {"config_file": path}
        self.reactor = reactor.Reactor()
        self.handlers, self.objects = {}, {}
        self.said = []
        self.objects["gcode"] = gcode.GCodeDispatch(self)
        self.objects["gcode"].respond_raw = lambda m: self.said.append(m)

    def get_start_args(self):
        return self.args

    def get_reactor(self):
        return self.reactor

    def is_shutdown(self):
        return False

    def get_state_message(self):
        return "ready", "ready"

    def set_rollover_info(self, *a, **k):
        pass

    def extract_coded_message_field(self, text, *a, **k):
        # (Snapmaker's gcode.py asks its printer for this, for errors)
        return text

    def register_event_handler(self, event, cb):
        self.handlers.setdefault(event, []).append(cb)

    def send_event(self, event, *params):
        return [cb(*params) for cb in self.handlers.get(event, [])]

    def lookup_object(self, name, default=configfile.sentinel):
        if name in self.objects:
            return self.objects[name]
        if default is configfile.sentinel:
            raise self.config_error("Unknown config object '%s'" % (name,))
        return default

    def lookup_objects(self, module=None):
        return list(self.objects.items())

    def add_object(self, name, obj):
        self.objects[name] = obj

    def load_object(self, config, section, default=None):
        if section in self.objects:
            return self.objects[section]
        parts = section.split()
        mod = importlib.import_module("extras." + parts[0])
        init = getattr(mod, "load_config_prefix" if len(parts) > 1
                       else "load_config", None)
        if init is None:
            return default
        self.objects[section] = init(config.getsection(section))
        return self.objects[section]

    def start(self):
        pconfig = configfile.PrinterConfig(self)
        self.objects["configfile"] = pconfig
        config = pconfig.read_main_config()
        for s in config.get_prefix_sections(""):
            self.load_object(config, s.get_name(), None)
        self.send_event("klippy:connect")
        self.send_event("klippy:ready")
        return self.objects["gcode"]


USER = """
[respond]
[gcode_macro {end}]
variable_count: 0
gcode:
    M118 USER_END raw=[{{rawparams}}] count={{count}}
    SET_GCODE_VARIABLE MACRO={end} VARIABLE=count VALUE={{count + 1}}
    M118 USER_END done
[gcode_macro CANCEL_PRINT]
rename_existing: CANCEL_PRINT_BASE
variable_inside_cancel: 0
gcode:
    SET_GCODE_VARIABLE MACRO=CANCEL_PRINT VARIABLE=inside_cancel VALUE=1
    M118 USER_CANCEL raw=[{{rawparams}}] inside={{printer['gcode_macro CANCEL_PRINT'].inside_cancel}}
    {end}
    CANCEL_PRINT_BASE
[gcode_macro _PUSHRAKER_PRINT_END]
gcode:
    M118 HOOK end
[gcode_macro _PUSHRAKER_CANCEL_PRINT]
gcode:
    M118 HOOK cancel
"""

failed = 0


def check(what, ok, got):
    global failed
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    if not ok:
        failed += 1
        print("       |", got)


def lines(p):
    return [m.replace("echo: ", "") for m in p.said
            if m != "ok" and "Klipper state" not in m]


for end in ("PRINT_END", "END_PRINT"):
    wraps = macros.wrap_text([(end.lower(), end),
                              ("cancel_print", "CANCEL_PRINT")])
    # Klipper's own CANCEL_PRINT (pause_resume registers it before any
    # macro): here a plain command saying so
    p = Printer.__new__(Printer)
    f = tempfile.NamedTemporaryFile("w", suffix=".cfg", delete=False)
    f.write(USER.format(end=end) + wraps)
    f.close()
    p.__init__(f.name)
    p.objects["gcode"].register_command(
        "CANCEL_PRINT", lambda gcmd: p.said.append("KLIPPER_CANCEL"))
    g = p.start()
    g.run_script(f'{end} A=1 B="two words"')
    g.run_script("CANCEL_PRINT X=1")
    got = lines(p)
    check(f"{end}: hook, then the printer's macro with its parameters; "
          "CANCEL_PRINT: hook, the printer's (its own variable set and "
          "read: 0, as Klipper reads it before the macro's commands "
          "run), Klipper's own",
          got == ["HOOK end", 'USER_END raw=[A=1 B="two words"] count=0',
                  "USER_END done", "HOOK cancel",
                  "USER_CANCEL raw=[X=1] inside=0", "HOOK end",
                  "USER_END raw=[] count=1", "USER_END done",
                  "KLIPPER_CANCEL"], got)
    # The wrapped macro gone
    f = tempfile.NamedTemporaryFile("w", suffix=".cfg", delete=False)
    f.write("[respond]\n" + macros.wrap_text([(end.lower(), end)]))
    f.close()
    p = Printer(f.name)
    try:
        p.start()
        said = "started"
    except Exception as e:
        said = str(e)
    m = macros.RX_GONE.search(said)
    check(f"{end} gone: Klipper refuses to start, in words Pushraker "
          "reads the command from", bool(m) and m.group(1) == end, said)
    # No hook (pushraker.cfg gone): an unknown command is only said
    f = tempfile.NamedTemporaryFile("w", suffix=".cfg", delete=False)
    f.write("[respond]\n[gcode_macro _TRY]\ngcode:\n    _NOT_THERE\n"
            "    M118 after\n")
    f.close()
    p = Printer(f.name)
    g = p.start()
    g.run_script("_TRY")
    got = lines(p)
    check("an unknown command inside a macro is said, the macro goes on",
          len(got) == 2 and "Unknown command" in got[0]
          and got[1] == "after", got)
print("FAILED" if failed else "ALL OK")
sys.exit(1 if failed else 0)
