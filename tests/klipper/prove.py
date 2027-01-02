#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The wrappers (pushraker_wrap.conf, src/pushraker/macros.py), run by
Klipper itself: klippy in its batch mode (run_klippy.py) from a source tree
of Klipper or Kalico. Each case is a configuration and console input; what
Klipper said is compared with what must hold. Not part of the test suite
(it needs Klipper's source and a C compiler); tests/test_wrappers.py holds
what was found here, on a stand-in.

    git clone https://github.com/Klipper3d/klipper
    cd klipper && echo CONFIG_MACH_LINUX=y > .config \\
        && make olddefconfig && make        (out/klipper.dict)
    pip install cffi greenlet jinja2 pyserial
    python3 tests/klipper/prove.py <klipper tree> [case] [dictionary]

A tree whose own MCU code no longer builds (2022) takes the dictionary of
a later one as the third argument. The makers' trees (Creality, Snapmaker),
which don't run in batch mode off their boards: mini.py."""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
RUNS = tempfile.mkdtemp(prefix="pushraker-klipper-")
TREE = sys.argv[1]
ONLY = sys.argv[2] if len(sys.argv) > 2 else ""
# (a tree whose own MCU code no longer builds here: another's dictionary)
DICT = sys.argv[3] if len(sys.argv) > 3 else ""
OURS = open(os.path.join(REPO, "harnesses/moonraker/pushraker.cfg")).read()

USER_END = """
[gcode_macro {name}]
variable_count: 0
gcode:
    M118 USER_{upper} raw=[{{rawparams}}] A={{params.A|default("-")}} count={{count}} z={{printer.toolhead.position.z|round(1)}}
    SET_GCODE_VARIABLE MACRO={name} VARIABLE=count VALUE={{count + 1}}
    G91
    G1 Z5 F600
    G90
    TURN_OFF_HEATERS
    M84
    M118 USER_{upper} done
"""
USER_CANCEL = """
[gcode_macro CANCEL_PRINT]
rename_existing: BASE_CANCEL_PRINT
gcode:
    M118 USER_CANCEL raw=[{rawparams}] z={printer.toolhead.position.z|round(1)}
    TURN_OFF_HEATERS
    %s
    BASE_CANCEL_PRINT
    M118 USER_CANCEL done
"""
HAND = """
[gcode_macro PRINT_END]
gcode:
    _PUSHRAKER_PRINT_END
    M118 USER_PRINT_END raw=[{rawparams}]
    TURN_OFF_HEATERS
    M84
    M118 USER_PRINT_END done
"""
ON = "_PUSHRAKER_HOOKS_SET COMPLETE=2 CANCELLED=2 FAULT=2\n"
START = "G28\nM104 S200\nM140 S60\nG1 Z10 F600\n_TEST_STATE STATE=printing\n"


sys.path.insert(0, os.path.join(REPO, "src"))
from pushraker import macros  # noqa: E402


def wrap(name, section):
    return macros.wrapper(section, name.upper())


def run(case, cfg, gcode, files=("pushraker.cfg",), sd="", extra=None):
    d = os.path.join(RUNS, case)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    base = open(os.path.join(HERE, "base.cfg")).read()
    open(os.path.join(d, "base.cfg"), "w").write(
        base.replace("path: /tmp", "path: " + sd) if sd else base)
    if "pushraker.cfg" in files:
        open(os.path.join(d, "pushraker.cfg"), "w").write(OURS)
    open(os.path.join(d, "printer.cfg"), "w").write(
        "[include base.cfg]\n" + cfg)
    for name, text in (extra or {}).items():
        open(os.path.join(d, name), "w").write(text)
    open(os.path.join(d, "in.gcode"), "w").write(gcode)
    subprocess.run([sys.executable, os.path.join(HERE, "run_klippy.py"),
                    TREE, os.path.join(d, "printer.cfg"),
                    os.path.join(d, "in.gcode"), os.path.join(d, "trace")]
                   + ([DICT] if DICT else []),
                   capture_output=True, timeout=120)
    lines = [l.rstrip("\n") for l in open(os.path.join(d, "trace"))]
    return [re.sub(r"^SAID (echo: |// )?", "", l) for l in lines
            if l != "SAID ok" and "Klipper state" not in l]


FAILED = []


def check(case, what, ok, got=None):
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    if not ok:
        FAILED.append((case, what))
        for l in got or ():
            print("       |", l)


def order(got, *wanted):
    """The lines holding each of `wanted`, in that order, each once."""
    at = []
    for w in wanted:
        hits = [i for i, l in enumerate(got) if w in l]
        if len(hits) != 1:
            return False
        at.append(hits[0])
    return at == sorted(at)


def count(got, text):
    return sum(text in l for l in got)


CASES = {}


def case(f):
    CASES[f.__name__] = f
    return f


INC = "[include pushraker.cf?]\n"


def W_END():
    return wrap("PRINT_END", "print_end")


def W_CANCEL():
    return wrap("CANCEL_PRINT", "cancel_print")


SHOW = "_SHOW\n"
PRINT_END = USER_END.format(name="PRINT_END", upper="PRINT_END")


@case
def a_wrapped_end(c):
    got = run(c, PRINT_END + USER_CANCEL % "" + INC + W_END() + W_CANCEL(),
              ON + START + 'PRINT_END A=1 B="two words" C=x;y\n' + SHOW
              + "SET_GCODE_VARIABLE MACRO=PRINT_END VARIABLE=count VALUE=7\n"
              + "_TEST_STATE STATE=complete\nPRINT_END\n")
    check(c, "Klipper starts", "STATE ready" in got, got)
    check(c, "hook first (lift, report), then the printer's PRINT_END, "
          "once, with its parameters as typed",
          order(got, "pushraker_hook complete",
                'USER_PRINT_END raw=[A=1 B="two words" C=x;y] A=1 count=0 '
                'z=25.0', "USER_PRINT_END done", "SHOW nozzle"), got)
    check(c, "heaters and motors off after it",
          any("SHOW nozzle=0.0 bed=0.0 homed=none" in l for l in got), got)
    check(c, "SET_GCODE_VARIABLE MACRO=PRINT_END and its variable still "
          "the printer's own", any("USER_PRINT_END raw=[] A=- count=7" in l
                                   for l in got), got)
    check(c, "nothing reported outside a print (second PRINT_END)",
          count(got, "pushraker_hook") == 1, got)


@case
def b_wrapped_cancel(c):
    got = run(c, PRINT_END + USER_CANCEL % "PRINT_END X=1"
              + INC + W_END() + W_CANCEL(),
              ON + START + "CANCEL_PRINT REASON=test\n" + SHOW)
    check(c, "hook first, then the printer's CANCEL_PRINT (which runs "
          "PRINT_END and BASE_CANCEL_PRINT), each once",
          order(got, "pushraker_hook cancelled",
                "USER_CANCEL raw=[REASON=test] z=25.0",
                "USER_PRINT_END raw=[X=1]", "USER_PRINT_END done",
                "USER_CANCEL done", "SHOW nozzle=0.0 bed=0.0 homed=none"),
          got)
    check(c, "one report, cancelled, none of complete",
          count(got, "pushraker_hook") == 1, got)
    check(c, "Klipper's own CANCEL_PRINT ran, once (no print from the "
          "card here, so it says action:cancel)",
          count(got, "action:cancel") == 1, got)


@case
def c_wrappers_first(c):
    got = run(c, INC + W_END() + W_CANCEL() + PRINT_END + USER_CANCEL % "",
              ON + START + "CANCEL_PRINT\n" + SHOW)
    end = run(c + "_end", INC + W_END() + W_CANCEL() + PRINT_END
              + USER_CANCEL % "", ON + START + "PRINT_END\n")
    check(c, "Klipper starts with the wrappers loaded before the "
          "printer's macros", "STATE ready" in got, got)
    check(c, "CANCEL_PRINT: the printer's runs once, heaters off, one "
          "report (the hook after it here: this order is the one to avoid)",
          order(got, "USER_CANCEL raw", "pushraker_hook cancelled",
                "USER_CANCEL done", "SHOW nozzle=0.0 bed=0.0"), got)
    check(c, "PRINT_END (no rename_existing of its own): hook first "
          "whatever the order", order(end, "pushraker_hook complete",
                                      "USER_PRINT_END raw"), end)


@case
def d_original_gone(c):
    got = run(c, INC + W_END(), "_SHOW\n")
    check(c, "Klipper does NOT start when the wrapped macro is gone",
          any("Existing command 'PRINT_END' not found in gcode_macro rename"
              in l for l in got if l.startswith("STATE")), got)
    got = run(c + "_cancel", INC + W_CANCEL(), ON + START + "CANCEL_PRINT\n"
              + SHOW)
    check(c, "the printer's CANCEL_PRINT gone: Klipper's own is wrapped, "
          "Klipper starts", "STATE ready" in got
          and order(got, "pushraker_hook cancelled", "action:cancel"), got)


@case
def e_calls_by_hand_too(c):
    got = run(c, HAND + INC + W_END(), ON + START + "PRINT_END\n" + SHOW)
    check(c, "with _PUSHRAKER_PRINT_END also in PRINT_END by hand: one "
          "report, PRINT_END once",
          count(got, "pushraker_hook complete") == 1
          and order(got, "pushraker_hook complete", "USER_PRINT_END raw",
                    "USER_PRINT_END done", "SHOW nozzle=0.0"), got)


@case
def f_our_file_gone(c):
    got = run(c, PRINT_END + USER_CANCEL % "" + INC + W_END() + W_CANCEL(),
              START + "PRINT_END A=1\n" + SHOW + START + "CANCEL_PRINT\n"
              + SHOW, files=())
    check(c, "pushraker.cfg deleted by hand, wrappers left: Klipper starts",
          "STATE ready" in got, got)
    check(c, "the printer's macros still run, heaters off, no error",
          order(got, "USER_PRINT_END raw=[A=1]", "USER_PRINT_END done",
                "USER_CANCEL raw", "USER_CANCEL done")
          and count(got, "SHOW nozzle=0.0 bed=0.0") == 2
          and not any(l.startswith("ERROR") or "Unknown command" in l
                      for l in got), got)


@case
def g_end_print_name(c):
    end = USER_END.format(name="END_PRINT", upper="END_PRINT")
    got = run(c, end + USER_CANCEL % "END_PRINT" + INC
              + wrap("END_PRINT", "end_print") + W_CANCEL(),
              ON + START + "END_PRINT\n" + SHOW)
    check(c, "END_PRINT (Creality's name): hook, then the macro",
          order(got, "pushraker_hook complete", "USER_END_PRINT raw=[] A=- "
                "count=0", "SHOW nozzle=0.0 bed=0.0 homed=none"), got)
    got = run(c + "_cancel", end + USER_CANCEL % "END_PRINT" + INC
              + wrap("END_PRINT", "end_print") + W_CANCEL(),
              ON + START + "CANCEL_PRINT\n" + SHOW)
    check(c, "a CANCEL_PRINT that runs END_PRINT: cancelled only, each "
          "macro once", count(got, "pushraker_hook") == 1 and order(
              got, "pushraker_hook cancelled", "USER_CANCEL raw",
              "USER_END_PRINT raw=[] A=- count=0", "action:cancel",
              "USER_CANCEL done"), got)


@case
def h_lowercase_original(c):
    end = USER_END.format(name="print_end", upper="PRINT_END")
    got = run(c, end + INC + wrap("print_end", "PRINT_END"),
              ON + START + "print_end a=1\n" + SHOW)
    check(c, "a printer's macro written in lower case, wrapped by the "
          "upper-case section", order(
              got, "pushraker_hook complete", "USER_PRINT_END raw=[a=1] A=1",
              "SHOW nozzle=0.0"), got)


@case
def i_same_with_and_without(c):
    lines = ['PRINT_END', 'PRINT_END A=1', 'PRINT_END A=1 B="two words"',
             'print_end a=b', 'PRINT_END S1', 'PRINT_END MSG="a=b c" A=2',
             'PRINT_END  A=1   B=2 ; comment', 'PRINT_END A=1*55',
             'PRINT_END A="{x}" B=%d', "PRINT_END A='q' B=#1"]
    body = "G28\n" + "".join(l + "\nG28 Z\nG1 Z10\n" for l in lines)
    plain = run(c + "_plain", PRINT_END, body)
    wrapped = run(c, PRINT_END + INC + W_END(), body)
    check(c, f"{len(lines)} ways of writing parameters: the printer's "
          "macro sees the same with the wrapper as without",
          plain == wrapped and count(plain, "USER_PRINT_END done") >= 8,
          ["plain:"] + plain + ["wrapped:"] + wrapped)
    for l in plain:
        print("       :", l)


@case
def j_included_twice(c):
    got = run(c, PRINT_END + INC + W_END() + W_END() + INC,
              ON + START + "PRINT_END\n" + SHOW)
    check(c, "the wrapper and pushraker.cfg read twice: one wrapper, "
          "Klipper starts", "STATE ready" in got and order(
              got, "pushraker_hook complete", "USER_PRINT_END raw",
              "SHOW nozzle=0.0"), got)


@case
def k_hooks_off(c):
    got = run(c, PRINT_END + USER_CANCEL % "" + INC + W_END() + W_CANCEL(),
              START + "PRINT_END\n" + SHOW)
    check(c, "pictures not wanted (hooks at 0): the printer's macro runs "
          "as ever, nothing reported, no lift",
          count(got, "pushraker_hook") == 0 and order(
              got, "USER_PRINT_END raw=[] A=- count=0 z=10.0",
              "SHOW nozzle=0.0"), got)


@case
def l_print_from_card(c):
    """A print job run by virtual_sdcard itself, its last line PRINT_END."""
    card = os.path.join(RUNS, "card")
    os.makedirs(card, exist_ok=True)
    open(os.path.join(card, "part.gcode"), "w").write(
        "G28\nM104 S200\nG1 Z0.2 F600\nG1 X50 Y50 F3000\n" * 1
        + "_SHOW\nPRINT_END A=1\n")
    cfg = (PRINT_END + USER_CANCEL % "" + INC + W_END() + W_CANCEL()
           ).replace("USER_PRINT_END done",
                     "USER_PRINT_END done state={printer.print_stats.state}")
    got = run(c, cfg, ON + "SDCARD_PRINT_FILE FILENAME=part.gcode\n"
              + "G4 P1\n" * 5, sd=card)
    check(c, "a print from the card that ends with PRINT_END: hook first "
          "(state printing), the printer's macro once, with A=1",
          order(got, "SHOW nozzle=200.0", "pushraker_hook complete",
                "USER_PRINT_END raw=[A=1] A=1 count=0 z=15.2",
                "USER_PRINT_END done state=printing"), got)


@case
def m_as_installed(c):
    """The files and lines as Add macros writes them (macros.wrap_text,
    macros._wrap_last), SAVE_CONFIG's block after them."""
    config = {"gcode_macro PRINT_END": {"gcode": "x"},
              "gcode_macro CANCEL_PRINT": {
                  "gcode": "x", "rename_existing": "BASE_CANCEL_PRINT"}}
    want = macros.wants(config)
    save = ("#*# <---------------------- SAVE_CONFIG ----------------------"
            ">\n#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are "
            "auto-generated.\n#*#\n#*# [extruder]\n#*# control = pid\n"
            "#*# pid_kp = 22\n#*# pid_ki = 1\n#*# pid_kd = 114\n")
    cfg = macros._wrap_last(PRINT_END + USER_CANCEL % "PRINT_END"
                            + macros.INCLUDE + "\n\n" + save)
    files = {macros.WRAP_FILE: macros.wrap_text(want)}
    got = run(c, cfg, ON + START + "CANCEL_PRINT\n" + SHOW, extra=files)
    check(c, "as Add macros writes them, with SAVE_CONFIG's block: "
          "Klipper starts; CANCEL_PRINT: hook, the printer's, PRINT_END, "
          "Klipper's own, each once", "STATE ready" in got and order(
              got, "pushraker_hook cancelled", "USER_CANCEL raw",
              "USER_PRINT_END raw", "action:cancel", "USER_CANCEL done",
              "SHOW nozzle=0.0 bed=0.0") and count(got, "pushraker_hook")
          == 1, got)
    got = run(c + "_removed", cfg, START + "PRINT_END\n" + SHOW,
              extra={macros.WRAP_FILE: macros.WRAP_NONE,
                     "pushraker.cfg": macros.STUB})
    check(c, "after Remove macros (stand-ins, no wrappers): Klipper "
          "starts, PRINT_END is the printer's own",
          "STATE ready" in got and order(
              got, "USER_PRINT_END raw", "SHOW nozzle=0.0 bed=0.0")
          and count(got, "pushraker_hook") == 0, got)
    got = run(c + "_no_files", cfg, START + "PRINT_END\n" + SHOW, files=())
    check(c, "both files deleted by hand, both include lines left: "
          "Klipper starts, PRINT_END is the printer's own",
          "STATE ready" in got and order(
              got, "USER_PRINT_END raw", "SHOW nozzle=0.0 bed=0.0"), got)
    got = run(c + "_gone", cfg.replace("[gcode_macro PRINT_END]",
                                       "[gcode_macro OTHER_END]"),
              "_SHOW\n", extra=files)
    said = " ".join(l for l in got if l.startswith("STATE"))
    m = macros.RX_GONE.search(said)
    check(c, "PRINT_END renamed away by its owner: Klipper refuses to "
          "start, in the words Pushraker mends it by",
          bool(m) and m.group(1) == "PRINT_END", got)
    left = [p for p in want if p[1] != "PRINT_END"]
    got = run(c + "_mended", cfg.replace("[gcode_macro PRINT_END]",
                                         "[gcode_macro OTHER_END]"),
              "_SHOW\n", extra={macros.WRAP_FILE: macros.wrap_text(left)})
    check(c, "...with that wrapper out (what Pushraker writes then), "
          "Klipper starts", "STATE ready" in got, got)


@case
def n_config_as_klipper_says(c):
    """configfile's "config", which Pushraker chooses the wrappers by:
    section names as written, in the order read."""
    show = """
[gcode_macro _SECTIONS]
gcode:
    {% for s in printer.configfile.config %}
    {% if s.lower().startswith("gcode_macro ") and "end" in s.lower() %}
    M118 SECTION {s} rename={printer.configfile.config[s].rename_existing|default("-")}
    {% endif %}
    {% endfor %}
"""
    got = run(c, PRINT_END + show + INC + W_END(), "_SECTIONS\n")
    names = [l for l in got if l.startswith("SECTION")]
    check(c, "Klipper says its sections as written, the wrapper's "
          "rename_existing with it", names == [
              "SECTION gcode_macro PRINT_END rename=-",
              "SECTION gcode_macro _PUSHRAKER_SEND rename=-",
              "SECTION gcode_macro _PUSHRAKER_PRINT_END rename=-",
              "SECTION gcode_macro _PRINT_END_PUSHRAKER rename=-",
              "SECTION gcode_macro print_end "
              "rename=_PUSHRAKER_WRAPPED_PRINT_END"], got)


for name, f in CASES.items():
    if ONLY and ONLY not in name:
        continue
    print(name)
    try:
        f(name)
    except Exception as e:
        check(name, f"ran ({e!r})", False)
print("FAILED:" if FAILED else "ALL OK", FAILED or "")
sys.exit(1 if FAILED else 0)
