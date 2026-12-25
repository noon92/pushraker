# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What Marlin writes on its serial port, line by line, as OctoPrint's
terminal shows it (octoprint.py). No connection, nothing sent.

  Firmware   what the lines said so far: M115 (name, machine, Cap:),
             temperatures (M105, M155), why it waits (host actions,
             prompts, "busy: paused for user"), its last error
  error()    whether a line is an error that matters, and its text
  explain()  Marlin's error in words for people

From Marlin's own source (language.h, host_actions.cpp, temperature.cpp;
1.1.9, 2.0.9.7, 2.1), and from what a Marlin compiled for Linux sent
(porting guide, Marlin). A line is untrusted: its length is limited, and a
text of it is only ever shown as text."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from .words import T

LINE_MAX = 512              # a longer line is cut (Marlin's are under 200)
TEXT_MAX = 160              # a text of the printer's shown to people
CAPS_MAX = 100              # Cap: lines kept

_NUM = r"-?\d+(?:\.\d+)?"
# " T:201.31 /200.00 B:60.02 /60.00 T0:... C:... @:0". A temperature
# without a target is a sensor without a heater
RX_TEMP = re.compile(
    rf"(?:^|\s)(T\d?|B|C)\d*:\s*({_NUM})(?:\s*/\s*({_NUM}))?(?![\d:])")
RX_HAS_TEMP = re.compile(rf"(?:^|\s|ok )(?:T\d?|B):\s*{_NUM}\s*(?:/|\s|$)")
RX_CAP = re.compile(r"^\s*Cap:([A-Z0-9_]{1,40}):\s*([01])", re.I)
RX_ACTION = re.compile(r"^//\s*action:\s*(.{1,300})$", re.I)
RX_ERROR = re.compile(r"^(?:Error:|!!)\s*(.*)$", re.I)
RX_M115_KEY = re.compile(r"(?:^|\s)([A-Z][A-Z0-9_]{2,40}):")

# Errors that are part of ordinary traffic: the line is sent again, or a
# command that doesn't exist here is passed over
NOISE = ("line number", "linenumber", "checksum", "format error",
         "expected line", "unknown command", "no line number")
# A prompt's text that says nothing about why ("Pause", "Nozzle Parked")
PLAIN = re.compile(
    r"^(paused?|nozzle parked|resum\w*|resuming sd|reheat\w*|"
    r"heater timeout|purge.*|load filament.*|filament ?change.*|"
    r"click to .*|press .*|m0 stop|m1 stop|print done|print paused|"
    r"heating.*|print aborted|ui aborted|head cannot be parked)$", re.I)
_USER = re.compile(r"^(ui pause|pause sd)$", re.I)
_RUNOUT = re.compile(r"filament[ _]?run\s?out|out_of_filament|"
                     r"runout detected", re.I)


def clean(text: Any, most: int = TEXT_MAX) -> str:
    """A text of the printer's, as one line that can be shown."""
    out = "".join(c if c.isprintable() else " " for c in str(text))
    out = " ".join(out.split())
    return out if len(out) <= most else out[:most - 1].rstrip() + "…"


def temperatures(line: str) -> Dict[str, Tuple[float, Optional[float]]]:
    """{"T0": (now, target), "B": ..., "C": ...}; {} for a line that isn't
    a report. "T" alone is the active nozzle: T0 where nothing better is
    said."""
    if not RX_HAS_TEMP.search(line):
        return {}
    out: Dict[str, Tuple[float, Optional[float]]] = {}
    for key, now, target in RX_TEMP.findall(line):
        value = (float(now), float(target) if target else None)
        # (a thermistor that isn't there: -14 and lower; no printer is
        # over 1000 degrees)
        if -60. <= value[0] <= 1000.:
            out.setdefault(key, value)
    if "T" in out:
        first = out.pop("T")
        if not any(k.startswith("T") for k in out):
            out["T0"] = first
    return out


def error(line: str) -> str:
    """The text of an error that matters, "" for any other line."""
    m = RX_ERROR.match(line.strip())
    if not m:
        return ""
    text = clean(m.group(1))
    low = text.lower()
    return "" if not text or any(x in low for x in NOISE) else text


def _heater(text: str) -> str:
    """Which heater an error is about ("Heater_ID: E0", "bed")."""
    m = re.search(r"Heater_ID:\s*([A-Za-z0-9 ]{1,20})", text)
    who = (m.group(1) if m else "").strip().lower()
    if not who:
        # (1.1.9: ": 0" for the first nozzle, "bed" or ": bed")
        who = "bed" if re.search(r"\bbed\b", text, re.I) else \
            "chamber" if re.search(r"\bchamber\b", text, re.I) else ""
    if who.startswith("bed"):
        return T("marlin.heater.bed", "the bed")
    if who.startswith("chamber"):
        return T("marlin.heater.chamber", "the chamber")
    if who.startswith("probe"):
        return T("marlin.heater.probe", "the probe")
    m = re.fullmatch(r"e?(\d)", who)
    if m and int(m.group(1)) > 0:
        return T("marlin.heater.nozzle_n", "nozzle {n}",
                 n=int(m.group(1)) + 1)
    return T("marlin.heater.nozzle", "the nozzle")


# (every key written out for tools/locales.py)
_EXPLAINED: List[Tuple[str, Callable[[str], str]]] = [
    ("thermal runaway", lambda t: T(
        "marlin.err.runaway", "Thermal runaway at {heater}: its temperature "
        "didn't follow its heater. The printer switched its heaters off and "
        "stopped.", heater=_heater(t))),
    ("heating failed", lambda t: T(
        "marlin.err.heating", "Heating failed at {heater}: it didn't warm "
        "up. The printer switched its heaters off and stopped.",
        heater=_heater(t))),
    ("maxtemp", lambda t: T(
        "marlin.err.maxtemp", "{heater} got too hot (MAXTEMP), or its "
        "temperature sensor failed. The printer switched its heaters off "
        "and stopped.", heater=_cap(_heater(t)))),
    ("mintemp", lambda t: T(
        "marlin.err.mintemp", "The temperature sensor of {heater} reads far "
        "too low (MINTEMP): its cable or the sensor. The printer switched "
        "its heaters off and stopped.", heater=_heater(t))),
    ("thermal malfunction", lambda t: T(
        "marlin.err.malfunction", "The temperature sensor of {heater} isn't "
        "changing (thermal malfunction). The printer switched its heaters "
        "off and stopped.", heater=_heater(t))),
    ("heater stuck", lambda t: T(
        "marlin.err.stuck", "The heater of {heater} doesn't switch off. "
        "Switch the printer off.", heater=_heater(t))),
    ("temp sensors is too high", lambda t: T(
        "marlin.err.redundant", "The two temperature sensors of the nozzle "
        "disagree. The printer switched its heaters off.")),
    ("probing failed", lambda t: T(
        "marlin.err.probing", "Bed probing failed.")),
    ("homing failed", lambda t: T(
        "marlin.err.homing", "Homing failed.")),
    ("watchdog", lambda t: T(
        "marlin.err.watchdog", "The printer's firmware stopped responding "
        "(watchdog). The printer has to be switched off and on.")),
    ("printer halted", lambda t: T(
        "marlin.err.halted", "The printer stopped itself (Printer halted). "
        "It has to be reset, or switched off and on.")),
    ("kill() called", lambda t: T(
        "marlin.err.halted", "The printer stopped itself (Printer halted). "
        "It has to be reset, or switched off and on.")),
    ("printer stopped", lambda t: T(
        "marlin.err.stopped", "The printer stopped because of an error.")),
    ("sd read error", lambda t: T(
        "marlin.err.sd", "The printer couldn't read its SD card.")),
    ("sd card gone", lambda t: T(
        "marlin.err.sd_gone", "The SD card was removed.")),
]


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def explain(text: str) -> str:
    """Marlin's error in words for people; one it doesn't know, as the
    printer wrote it."""
    low = text.lower()
    for part, words in _EXPLAINED:
        if part in low:
            return words(text)
    # (OctoPrint joins the line after the error to it)
    return clean(re.split(r" - (?:echo|Error):", text)[0])


class Firmware:
    """What the lines said so far. `line` takes each one, and answers
    whether it says that the print goes on."""

    def __init__(self) -> None:
        self.m115: Dict[str, str] = {}
        self.caps: Dict[str, bool] = {}
        self.temps: Dict[str, Tuple[float, Optional[float]]] = {}
        # Waits for somebody ("busy: paused for user"), and why it paused:
        # ("runout" | "filament_change" | "user" | "", a text to show)
        self.waiting = False
        self.why: Tuple[str, str] = ("", "")
        self.message = ""           # M117, the status line
        # The last "echo:" text and how many lines ago: M0's message, in
        # front of a prompt that only says "M0 Stop"
        self._echo = ("", 99)
        self.error = ""

    def forget_job(self) -> None:
        """Another print, or none: what was said about the last one."""
        self.waiting = False
        self.why = ("", "")

    @property
    def name(self) -> str:
        """The machine's name in its firmware ("Ender-3 V2"), "" for
        Marlin's own ("3D Printer")."""
        n = clean(self.m115.get("MACHINE_TYPE", ""), 60)
        return "" if n.lower() in ("3d printer", "") else n

    @property
    def version(self) -> str:
        return clean(self.m115.get("FIRMWARE_NAME", ""), 80)

    def _m115(self, line: str) -> None:
        keys = list(RX_M115_KEY.finditer(line))
        out: Dict[str, str] = {}
        for i, m in enumerate(keys[:20]):
            end = keys[i + 1].start() if i + 1 < len(keys) else len(line)
            out[m.group(1)] = clean(line[m.end():end])
        self.m115 = out

    def _because(self, kind: str, text: str = "") -> None:
        """Why it pauses: a runout is never replaced by what its filament
        change says afterwards."""
        if self.why[0] == "runout" and kind != "runout":
            return
        if kind or not self.why[0]:
            self.why = (kind, text)

    def _stopped(self) -> None:
        text, ago = self._echo
        if text and ago <= 3 and not PLAIN.match(text):
            self._because("prompt", text)

    def _action(self, said: str) -> bool:
        word, _, rest = said.partition(" ")
        word, rest = word.lower(), clean(rest)
        if _RUNOUT.search(said):
            self._because("runout")
        if word in ("resume", "resumed"):
            self.waiting = False
            return True
        if word == "prompt_begin":
            if _USER.match(rest):
                self._because("user", "")
            elif rest and not PLAIN.match(rest) and \
                    not _RUNOUT.search(rest):
                self._because("prompt", rest)
            elif rest.lower() in ("m0 stop", "m1 stop"):
                self._stopped()
        elif word == "notification":
            self.message = rest
        return False

    def line(self, raw: str) -> bool:
        text = raw[:LINE_MAX].rstrip("\r\n")
        low = text.lower()
        if not text.strip():
            return False
        self._echo = (self._echo[0], self._echo[1] + 1)
        if low.startswith("echo:") and not low.startswith((
                "echo:busy:", "echo:unknown", "echo:;")) and \
                "m73 progress" not in low:
            self._echo = (clean(text[5:]), 0)
        m = RX_ACTION.match(text.strip())
        if m:
            return self._action(m.group(1).strip())
        found = temperatures(text)
        if found:
            self.temps.update(found)
        if low.startswith("echo:busy:") or low.startswith("busy:"):
            # ("processing" comes for heating and long moves: no pause)
            if "paused for" in low and not self.waiting and \
                    not self.why[0]:
                self._stopped()
            self.waiting = "paused for" in low
            return False
        what = error(text)
        if what:
            self.error = what
            return False
        m = RX_CAP.match(text)
        if m:
            if len(self.caps) < CAPS_MAX:
                self.caps[m.group(1).upper()] = m.group(2) == "1"
            return False
        if "FIRMWARE_NAME:" in text:
            self._m115(text[text.index("FIRMWARE_NAME:"):])
            return False
        if low.startswith("file opened:"):
            return False        # (a file's name isn't a runout)
        if _RUNOUT.search(text):
            self._because("runout")
            return False
        if text.strip() == "start" or text.startswith("PowerUp"):
            # The board (re)started: nothing it said before holds
            self.temps, self.waiting = {}, False
        return False


def reason(why: Tuple[str, str]) -> Optional[Tuple[str, str]]:
    """Why a print is paused, as the component takes it (printers.Printer.
    pause_reason): (text, source); None when the printer didn't say.
    "user" as the source: a pause that is in the file goes first."""
    kind, text = why
    if kind == "runout":
        return T("marlin.pause.runout", "Filament ran out"), "printer"
    if kind == "filament_change":
        return T("marlin.pause.filament", "Filament change"), "user"
    if kind == "octoprint":
        return T("marlin.pause.octoprint", "Paused in OctoPrint"), "user"
    if kind == "user":
        return T("marlin.pause.screen", "Paused on the printer"), "user"
    if text:
        return clean(text), "user"
    return None
