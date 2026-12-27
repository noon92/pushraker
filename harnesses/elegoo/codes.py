# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What Elegoo's numbers mean: a print's states, why it paused or failed,
the Centauri Carbon 2's error codes. Where each is from: NOTICE.md. A
number that isn't here is told as a number, never guessed."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .words import T

# ---- Centauri Carbon (SDCP): PrintInfo.Status ------------------------------
IDLE, HOMING, PAUSING, PAUSED, STOPPING, STOPPED, COMPLETE = 0, 1, 5, 6, 7, 8, 9
RESUMING, PRINTING, ERROR = 12, 13, 14
ENDS = {COMPLETE: "completed", STOPPED: "cancelled"}
# CurrentStatus (a list): 0 nothing going on, 1 a print
MACHINE_IDLE, MACHINE_PRINTING = 0, 1
# A print of the printer's own list (Cmd 321): how it ended
TASK_STATUS = {1: "completed", 2: "error", 3: "cancelled"}
STATE_NAMES = {
    0: "idle", 1: "homing", 5: "pausing", 6: "paused", 7: "stopping",
    8: "stopped", 9: "complete", 10: "checking the file",
    11: "checking the printer", 12: "resuming", 13: "printing", 14: "error",
    15: "bed levelling", 16: "preheating", 17: "vibration compensation",
    18: "starting", 19: "bed levelling done", 20: "preheating done",
    21: "homing done", 22: "vibration compensation done"}

# ErrorStatusReason. Each: whether it's a runout, how bad (2 stops a print,
# 1 a warning)
RUNOUT_REASONS = (3, 45)
WARNING_REASONS = (25, 26, 27, 28)


def reason_text(n: int) -> str:
    """Why a Centauri Carbon paused or stopped a print; "" for 0."""
    if not n:
        return ""
    if n in RUNOUT_REASONS:
        return runout()
    known = {
        1: lambda: T("elegoo.reason.temperature",
                     "The nozzle or the bed got too hot"),
        6: lambda: T("elegoo.reason.jam", "Filament jam or clog"),
        7: lambda: T("elegoo.reason.level", "Bed levelling failed"),
        12: lambda: T("elegoo.reason.usb", "The USB drive was removed"),
        13: lambda: T("elegoo.reason.home_x", "Homing failed on the X axis"),
        23: lambda: T("elegoo.reason.home_y", "Homing failed on the Y axis"),
        14: lambda: T("elegoo.reason.home_z", "Homing failed on the Z axis"),
        17: lambda: T("elegoo.reason.home", "Homing failed"),
        18: lambda: T("elegoo.reason.adhesion",
                      "The print came off the bed"),
        20: lambda: T("elegoo.reason.motor",
                      "A motor didn't move as it should"),
        24: lambda: T("elegoo.reason.file", "The print file can't be read"),
        25: lambda: T("elegoo.reason.camera", "The camera isn't connected"),
        26: lambda: T("elegoo.reason.network",
                      "The printer lost its network connection"),
        27: lambda: T("elegoo.reason.server",
                      "The printer can't reach Elegoo's server"),
        28: lambda: T("elegoo.reason.app",
                      "The app that ran the print disconnected"),
        33: lambda: T("elegoo.reason.nozzle_sensor",
                      "The nozzle's temperature sensor isn't connected"),
        34: lambda: T("elegoo.reason.bed_sensor",
                      "The bed's temperature sensor isn't connected"),
    }.get(n)
    return known() if known else T(
        "elegoo.reason.other", "The printer reports a printing error "
        "(reason {n})", n=n)


def runout() -> str:
    return T("elegoo.reason.runout", "Filament ran out")


# ---- Centauri Carbon 2: machine_status -------------------------------------
M_STARTING, M_IDLE, M_PRINTING, M_STOPPED = 0, 1, 2, 14
M_POWER_LOSS = 15
SUB_COMPLETE, SUB_STOPPING, SUB_STOPPED = 2077, 2503, 2504
SUB_PAUSED = (2502, 2505)
SUB_NAMES = {
    1045: "nozzle heating", 1096: "nozzle heating", 1405: "bed heating",
    1906: "bed heating", 2075: "printing", 2077: "complete",
    2401: "resuming", 2402: "resumed", 2501: "pausing", 2502: "paused",
    2503: "stopping", 2504: "stopped", 2505: "paused", 2801: "homing",
    2802: "homing done", 2901: "bed levelling", 2902: "bed levelling done"}
# The printer's own list (method 1036). 2 is what a print stopped on the
# screen has; elegoo-link calls it an exception as well
HISTORY = {1: "completed", 2: "cancelled", 3: "cancelled"}

RUNOUT_CODES = (109, 1211, 1260)
WARNING_CODES = (904, 1301, 1302, 2002, 2003)
# Only elegoo-web has these; the others are in Elegoo's wiki too
ONE_SOURCE = (105, 106, 107, 108, 401, 705, 706, 707, 803, 901, 902, 903,
              904, 905, 906, 1103, 1104, 1105, 1106, 1210, 1232, 1244, 1260,
              1261, 1262, 1264, 1300, 1301, 1302)


def error_text(n: int) -> str:
    """A Centauri Carbon 2's error code in words ("" when it isn't known)."""
    if n in RUNOUT_CODES:
        return runout()
    known: Dict[Tuple[int, ...], Any] = {
        (101,): lambda: T("elegoo.error.bed_heat", "The bed doesn't heat"),
        (102,): lambda: T("elegoo.reason.bed_sensor",
                          "The bed's temperature sensor isn't connected"),
        (103,): lambda: T("elegoo.error.nozzle_heat",
                          "The nozzle doesn't heat"),
        (104,): lambda: T("elegoo.reason.nozzle_sensor",
                          "The nozzle's temperature sensor isn't connected"),
        (105,): lambda: T("elegoo.error.nozzle_short",
                          "The nozzle's temperature sensor has a short "
                          "circuit"),
        (106,): lambda: T("elegoo.error.bed_short",
                          "The bed's temperature sensor has a short circuit"),
        (107,): lambda: T("elegoo.error.nozzle_hot",
                          "The print head got too hot"),
        (108,): lambda: T("elegoo.error.bed_hot", "The bed got too hot"),
        (205, 206): lambda: T("elegoo.error.chamber_sensor",
                              "The chamber's temperature sensor doesn't "
                              "work"),
        (304,): lambda: T("elegoo.reason.home_z",
                          "Homing failed on the Z axis"),
        (401,): lambda: T("elegoo.error.accelerometer",
                          "The vibration sensor doesn't work"),
        (605,): lambda: T("elegoo.error.pressure",
                          "The levelling sensor's readings are wrong"),
        (701,): lambda: T("elegoo.error.fan_board",
                          "The mainboard's fan doesn't work"),
        (702,): lambda: T("elegoo.error.fan_nozzle",
                          "The heatbreak's fan doesn't work"),
        (703,): lambda: T("elegoo.error.fan_model",
                          "The fan that cools the print doesn't work"),
        (704,): lambda: T("elegoo.reason.level", "Bed levelling failed"),
        (705,): lambda: T("elegoo.error.fan_aux",
                          "The auxiliary fan doesn't work"),
        (706,): lambda: T("elegoo.error.fan_case",
                          "The chamber's fan doesn't work"),
        (707,): lambda: T("elegoo.error.fan_cover",
                          "The print head's fan cover is off"),
        (1261,): lambda: T("elegoo.error.cover",
                           "The print head's front cover is off"),
        (801,): lambda: T("elegoo.error.head_link",
                          "The print head and the mainboard lost contact"),
        (802,): lambda: T("elegoo.error.level_link",
                          "The levelling sensor and the mainboard lost "
                          "contact"),
        (803,): lambda: T("elegoo.error.system", "Critical system error"),
        (901, 902): lambda: T("elegoo.error.chamber_hot",
                              "The chamber got too hot"),
        (903,): lambda: T("elegoo.error.drivers_hot",
                          "The motor drivers got too hot"),
        (904,): lambda: T("elegoo.error.usb_full",
                          "The USB drive has too little space"),
        (905,): lambda: T("elegoo.error.usb_read",
                          "The USB drive can't be read"),
        (906,): lambda: T("elegoo.error.update",
                          "The firmware update failed"),
        (1101,): lambda: T("elegoo.error.vent_open",
                           "The exhaust vent didn't open"),
        (1102, 1103): lambda: T("elegoo.error.vent_close",
                                "The exhaust vent didn't close"),
        (1104,): lambda: T("elegoo.error.motor_y",
                           "The Y motor's driver reports an error"),
        (1105,): lambda: T("elegoo.error.motor_z",
                           "The Z motor's driver reports an error"),
        (1106,): lambda: T("elegoo.error.motor_e",
                           "The extruder motor's driver reports an error"),
        (1210,): lambda: T("elegoo.error.canvas_link",
                           "The Canvas and the printer lost contact"),
        (1220,): lambda: T("elegoo.error.canvas_extra",
                           "Filament that shouldn't be there is in the "
                           "extruder"),
        (1231, 1232, 1262): lambda: T("elegoo.error.cutter",
                                      "The filament cutter doesn't work"),
        (1241, 1242): lambda: T("elegoo.error.canvas_feed",
                                "The Canvas couldn't feed the filament to "
                                "the print head"),
        (1243, 1244): lambda: T("elegoo.error.clog",
                                "No filament comes out of the nozzle: it "
                                "may be clogged"),
        (1251, 1252): lambda: T("elegoo.error.canvas_retract",
                                "The Canvas couldn't pull the filament "
                                "back"),
        (1263,): lambda: T("elegoo.error.tangle",
                           "The filament is tangled or stuck"),
        (1264,): lambda: T("elegoo.error.spool_stuck",
                           "The filament from the spool holder is stuck"),
        (1265,): lambda: T("elegoo.error.head_jam",
                           "The filament didn't reach the print head: it "
                           "may be jammed"),
        (1266, 1267): lambda: T("elegoo.error.head_sensor",
                                "The print head's filament sensor reports "
                                "filament when there should be none"),
        (1300,): lambda: T("elegoo.reason.file",
                           "The print file can't be read"),
        (1301,): lambda: T("elegoo.error.spaghetti",
                           "The camera sees loose filament (spaghetti)"),
        (1302,): lambda: T("elegoo.error.defect",
                           "The camera sees a fault in the print"),
        (2002, 2003): lambda: T("elegoo.reason.server",
                                "The printer can't reach Elegoo's server"),
    }
    said = next((f() for ns, f in known.items() if n in ns), "")
    return str(said)


# Elegoo's wiki: the pages that are known to be there
WIKI_CC2 = "https://wiki.elegoo.com/en/centauri-carbon-2-combo"
WIKI_CC = "https://wiki.elegoo.com/Centauri-carbon"
_PAGES = {109: "109", 1266: "1266-1267", 1267: "1266-1267", 605: "605",
          1242: "1242", 1231: "1231"}


def error_page(code: str) -> str:
    try:
        page = _PAGES.get(int(code))
    except ValueError:
        page = None
    return "https://wiki.elegoo.com/centauri-carbon-2-combo/errorcode-" + \
        page if page else ""


def reason_fault(n: int) -> Dict[str, Any]:
    """A Centauri Carbon's reason as the component takes a printer's fault."""
    return {"id": 1, "index": 0, "code": n,
            "level": 1 if n in WARNING_REASONS else 2,
            "display": str(n), "message": reason_text(n)}


def error_fault(n: int) -> Dict[str, Any]:
    return {"id": 2, "index": 0, "code": n,
            "level": 1 if n in WARNING_CODES else 2, "display": str(n),
            "message": error_text(n) or T(
                "elegoo.error.unknown", "No description known")}


def numbers(v: Any) -> List[int]:
    """A list of codes, whatever the printer made of it."""
    out = []
    for x in v if isinstance(v, (list, tuple)) else [v]:
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            pass
    return out
