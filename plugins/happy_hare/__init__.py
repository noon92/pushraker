# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Happy Hare (https://github.com/moggieuk/Happy-Hare): its units and
gates as MMUs (pushraker.mmu), and a unit's dryer for the Dryer
notifications (pushraker.dryers; the Qidi Box has one).

mmu_machine says what the units are (unit_0: name unit0, display_name
QIDI-0, vendor, num_gates, first_gate); the mmu object has one list per
gate across every unit (gate_status: -1 unknown, 0 empty, 1 available, 2
from the buffer; gate_material, gate_color, gate_vendor,
gate_filament_name, gate_spool_id, gate_remaining_weight) and the gate
loaded now (gate; -1 none, -2 unknown). Slots are numbered from 1 here, as
users count them (Happy Hare's own gate 0 is slot 1)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pushraker import mmu

try:
    from pushraker.i18n import extension
    T = extension("happy_hare")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

MMU_TYPE = "happy_hare"
GATE_FIELDS = ["gate", "num_gates", "gate_status", "gate_material",
               "gate_color", "gate_color_rgb", "gate_vendor", "gate_filament_name",
               "gate_spool_id", "gate_remaining_weight", "gate_initial_weight"]
# A filament change and a load or unload, as a real print shows them (a
# Qidi Q2's recording, Dec 2026): operation becomes "toolchange" with
# next_tool set; tool and gate change halfway; operation back to "" with
# next_tool -1 and num_toolchanges one up (an MMU pause instead: operation
# "pause"). filament: Loaded / Unloaded / Unknown (between).
CHANGE_FIELDS = ["operation", "tool", "next_tool", "num_toolchanges",
                 "filament", "ttg_map", "slicer_tool_map", "print_state"]
# pushraker.component: this MMU reports its filament changes (Filament
# change started / complete) and its loads and unloads
FILAMENT_CHANGES = True
STATUS = {-1: "unknown", 0: "empty", 1: "ready", 2: "ready"}


def mmu_fields(objects: Sequence[str]) -> Dict[str, Any]:
    if "mmu" not in objects:
        return {}
    return {"mmu": GATE_FIELDS + CHANGE_FIELDS, "mmu_machine": None}


def _at(values: Any, i: int) -> Any:
    try:
        return values[i]
    except (TypeError, IndexError, KeyError):
        return None


def _color(st: Dict[str, Any], g: int) -> Any:
    """A gate's colour, RRGGBB: its owner can give a name (lightblue),
    which Happy Hare has as three parts of 0 to 1 beside it."""
    color, rgb = _at(st.get("gate_color"), g), _at(st.get("gate_color_rgb"), g)
    if not color or re.fullmatch(r"#?[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?",
                                 str(color)):
        return color
    try:
        return "%02x%02x%02x" % tuple(
            round(255 * min(1., max(0., float(x)))) for x in rgb[:3])
    except (TypeError, ValueError):
        return ""


def gate_slot(status: Dict[str, Any], gate: Any) -> Optional[tuple]:
    """Happy Hare's gate (numbered across every unit, from 0) as (unit
    id, slot number from 1), or None."""
    try:
        g = int(gate)
    except (TypeError, ValueError):
        return None
    if g < 0:
        return None
    machine = status.get("mmu_machine") or {}
    for key, u in sorted(machine.items()):
        if not (key.startswith("unit_") and isinstance(u, dict)):
            continue
        first, n = int(u.get("first_gate") or 0), int(u.get("num_gates") or 0)
        if first <= g < first + n:
            return str(u.get("name") or key[5:]), g - first + 1
    if not any(k.startswith("unit_") for k in machine):
        return "unit0", g + 1
    return None


def tool_gate(status: Dict[str, Any], tool: Any) -> Optional[int]:
    """The gate a slicer tool is mapped to (ttg_map), or None."""
    try:
        t = int(tool)
        if t < 0:
            return None     # (-1: not known, -2: the bypass)
        g = int((status.get("mmu") or {}).get("ttg_map")[t])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    return g if g >= 0 else None


def change_total(status: Dict[str, Any]) -> Optional[int]:
    """How many filament changes the print job's file has, when the slicer
    said (slicer_tool_map.total_toolchanges)."""
    try:
        n = int(((status.get("mmu") or {}).get("slicer_tool_map") or {})
                .get("total_toolchanges"))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def mmu_units(status: Dict[str, Any], objects: Sequence[str]
              ) -> List[Dict[str, Any]]:
    st = status.get("mmu") or {}
    machine = status.get("mmu_machine") or {}
    units = [(k, v) for k, v in sorted(machine.items())
             if k.startswith("unit_") and isinstance(v, dict)]
    if not units:
        # An older Happy Hare without mmu_machine's units: one unit
        n = int(st.get("num_gates") or 0)
        units = [("unit_0", {"name": "unit0", "num_gates": n,
                             "first_gate": 0})] if n else []
    try:
        loaded = int(st.get("gate", -1))
    except (TypeError, ValueError):
        loaded = -1
    out = []
    for key, u in units:
        name = str(u.get("display_name") or u.get("name") or "Happy Hare")
        first = int(u.get("first_gate") or 0)
        slots = []
        for n in range(int(u.get("num_gates") or 0)):
            g = first + n
            try:
                code = int(_at(st.get("gate_status"), g))
            except (TypeError, ValueError):
                code = -1
            state = "loaded" if g == loaded and code > 0 else \
                STATUS.get(code, "unknown")
            slots.append(mmu.slot(
                name, n + 1, state, word=T("happy_hare.gate", "gate"),
                label_number=g,
                material=_at(st.get("gate_material"), g),
                color=_color(st, g),
                vendor=_at(st.get("gate_vendor"), g),
                name=_at(st.get("gate_filament_name"), g),
                spool_id=_at(st.get("gate_spool_id"), g),
                grams_left=_at(st.get("gate_remaining_weight"), g),
                active=g == loaded))
        out.append(mmu.unit(MMU_TYPE, str(u.get("name") or key[5:]), name,
                            str(u.get("vendor") or ""), slots, word="gate"))
    return out


def tool_spools(status: Dict[str, Any], objects: Sequence[str]
                ) -> List[Dict[str, Any]]:
    """For Not enough filament and Spool running low: the Spoolman spool
    behind each of the slicer's tools, as Happy Hare has it now. ttg_map
    says which gate a tool prints from (EndlessSpool changes it when a
    gate runs out), gate_spool_id the spool in that gate (-1: none
    chosen; spool_id None here). unit and slot are mmu_units' own."""
    st = status.get("mmu") or {}
    try:
        loaded = int(st.get("gate", -1))
    except (TypeError, ValueError):
        loaded = -1
    out = []
    for tool in range(len(st.get("ttg_map") or [])):
        gate = tool_gate(status, tool)
        where = gate_slot(status, gate)
        if gate is None or where is None:
            continue
        try:
            sid: Optional[int] = int(_at(st.get("gate_spool_id"), gate))
        except (TypeError, ValueError):
            sid = None
        out.append({"tool": tool,
                    "spool_id": sid if sid and sid > 0 else None,
                    "extruder": "extruder", "unit": where[0],
                    "slot": where[1], "active": gate == loaded})
    return out


# ---- the unit's dryer (the Qidi Box's): the Dryer notifications ----------
# Happy Hare with filament heaters: mmu.drying (one entry per unit: its
# temp, time, humidity_target... while drying, else null) and
# mmu.drying_state (per gate: "active", then "complete" when it ended by
# itself, "" before). The unit's heater (mmu_machine's filament_heater,
# heater_generic unitN_heater) and its environment sensor (unitN_Env:
# humidity) give the readings.
HUMIDITY = ("aht10 ", "aht20 ", "bme280 ", "htu21d ", "sht3x ", "sht4x ")


class Dryer:
    """One Happy Hare unit's dryer (pushraker.dryers' adapter): one
    chamber (no chamber name), always connected (it is the MMU)."""
    object = "mmu"
    fields = ["drying", "drying_state"]

    def __init__(self, index: int, unit: str, heater: str, env: str,
                 gates: Sequence[Tuple[str, str]] = ()) -> None:
        self.index, self.unit, self.heater, self.env = index, unit, heater, env
        # With a heater for each gate: (heater, sensor) of each, in order
        self.gates = list(gates)
        self.name = unit
        self.objects: Dict[str, Any] = {"mmu": list(self.fields),
                                        "mmu_machine": None,
                                        heater: ["temperature", "target"]}
        if env:
            self.objects[env] = ["temperature", "humidity"]
        for h, e in self.gates:
            if h:
                self.objects[h] = ["temperature", "target"]
            if e:
                self.objects[e] = ["temperature", "humidity"]

    def view(self, status: Dict[str, Any]) -> Dict[str, Any]:
        m = status.get("mmu") or {}
        u = (status.get("mmu_machine") or {}).get(f"unit_{self.index}") or {}
        # Its own name once Happy Hare says it (QIDI-0)
        self.name = str(u.get("display_name") or u.get("name") or self.unit)
        first = int(u.get("first_gate") or 0)
        n = int(u.get("num_gates") or 0)
        states = list(m.get("drying_state") or [])
        states = states[first:first + n] if n else states
        dry = _at(m.get("drying"), self.index)
        if self.gates:
            # The gates that dry now (none: all of them): the hottest, and
            # the most humid
            on = [g for g, x in zip(self.gates, states) if x == "active"] \
                or self.gates
            heater, env = ({k: max(got, default=None)} for k, got in (
                (key, [v for v in ((status.get(g[at]) or {}).get(key)
                                   for g in on if g[at])
                       if v is not None])
                for at, key in ((0, "temperature"), (1, "humidity"))))
            return {"states": [str(x or "") for x in states],
                    "drying": dry if isinstance(dry, dict) else None,
                    "heater": heater, "env": env}
        return {"states": [str(x or "") for x in states],
                "drying": dry if isinstance(dry, dict) else None,
                "heater": status.get(self.heater) or {},
                "env": status.get(self.env) or {} if self.env else {}}

    def chambers(self, st: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        states = [x for x in st.get("states") or [] if x]
        drying = bool(st.get("drying")) or "active" in states
        env, heater = st.get("env") or {}, st.get("heater") or {}
        temp = heater.get("temperature")
        if temp is None:
            temp = env.get("temperature")
        hum = env.get("humidity")
        return {"": {"drying": drying, "paused": False, "minutes": None,
                     "temperature": float(temp) if temp is not None else None,
                     "humidity": float(hum) if hum is not None else None,
                     "faults": [],
                     # (gates with their own times: one canceled among
                     # them doesn't hide the end)
                     "finished": "complete" in states if self.gates
                     else bool(states)
                     and all(x == "complete" for x in states)}}

    def connected(self, st: Dict[str, Any]) -> Optional[bool]:
        return True

    def error(self, st: Dict[str, Any]) -> str:
        return ""


# pushraker.dryers: dryer_adapters also takes what mmu_machine says
DRYERS_BY_STATUS = True


def _sensor(objects: Sequence[str], name: str) -> str:
    """The object with a sensor's humidity: a [temperature_sensor box] has
    it in the object of its chip (aht10 box), as Happy Hare reads it."""
    return next((x for x in objects if x.startswith(HUMIDITY)
                 and x.split(" ", 1)[1] == name.split(" ", 1)[-1]), name)


def dryer_adapters(objects: Sequence[str],
                   status: Optional[Dict[str, Any]] = None) -> List[Any]:
    """A dryer per unit with a heater of its own, with its humidity sensor:
    as mmu_machine names them (filament_heater, environment_sensor); where
    it doesn't, by the names the Qidi Box has (heater_generic unitN_heater,
    …unitN_Env)."""
    if "mmu" not in objects:
        return []
    out = []
    for key, u in ((status or {}).get("mmu_machine") or {}).items():
        m = re.fullmatch(r"unit_(\d+)", str(key))
        heater = str(u.get("filament_heater") or "") \
            if m and isinstance(u, dict) else ""
        if m and isinstance(u, dict) and not heater:
            each = [str(x or "") for x in u.get("filament_heaters") or []]
            envs = [_sensor(objects, str(x or "")) for x in
                    u.get("environment_sensors") or []]
            gates = [(h if h in objects else "", e if e in objects else "")
                     for h, e in zip(each, envs + [""] * len(each))]
            first = next((h for h, _e in gates if h), "")
            if first:
                out.append(Dryer(int(m.group(1)), str(u.get("name") or key),
                                 first, "", gates))
            continue
        if not m or heater not in objects:
            continue
        env = _sensor(objects, str(u.get("environment_sensor") or ""))
        out.append(Dryer(int(m.group(1)), str(u.get("name") or key), heater,
                         env if env in objects else ""))
    named = {d.heater: d for d in out}
    for o in objects:
        m = re.fullmatch(r"heater_generic ((unit(\d+))_heater)", o)
        if not m:
            continue
        unit, idx = m.group(2), int(m.group(3))
        env = next((x for x in objects if x.startswith(HUMIDITY)
                    and x.split(" ", 1)[1].lower() == f"{unit}_env"), "")
        if o in named:
            # (Happy Hare before environment_sensor: by its name)
            if env and not named[o].env:
                out[out.index(named[o])] = Dryer(
                    named[o].index, named[o].unit, o, env)
            continue
        out.append(Dryer(idx, unit, o, env))
    return sorted(out, key=lambda d: d.index)


def pause_text(text: str) -> Optional[str]:
    """Happy Hare's pause reason and hint (what to do), as one text: it
    writes both for people already, so only its line breaks become
    sentences."""
    parts = [p for p in (x.strip(" .") for x in re.split(
        r"\n+", text or "")) if p]
    if not parts:
        return None
    return " ".join(p[0].upper() + p[1:] + ("" if p[-1] in "!?:" else ".")
                    for p in parts)


def console_error(response: str) -> Optional[Dict[str, Any]]:
    """An MMU problem Happy Hare reports outside a print, or while a print
    is already paused: its console's "MMU issue: <reason>" (in a print it
    pauses instead, and the pause says why). Same shape as mmu_error."""
    # (only its markup: a "<" in the reason itself stays)
    text = re.sub(r"</?[A-Za-z][^<>]*>", "", str(response or ""))
    m = re.search(r"^!! MMU issue(?:: | detected whilst printer is paused"
                  r"\s*\n?Reason:\s*)(.+)", text, re.S | re.M)
    if not m:
        return None
    reason = m.group(1).strip()
    if not reason:
        return None
    return {"key": reason, "kind": "Happy Hare", "code": "", "where": "",
            "details": reason, "message": pause_text(reason) or reason}

