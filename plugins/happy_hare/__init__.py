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
from typing import Any, Dict, List, Optional, Sequence

from pushraker import mmu

MMU_TYPE = "happy_hare"
GATE_FIELDS = ["gate", "num_gates", "gate_status", "gate_material",
               "gate_color", "gate_vendor", "gate_filament_name",
               "gate_spool_id", "gate_remaining_weight"]
STATUS = {-1: "unknown", 0: "empty", 1: "ready", 2: "ready"}


def mmu_fields(objects: Sequence[str]) -> Dict[str, Any]:
    if "mmu" not in objects:
        return {}
    return {"mmu": list(GATE_FIELDS), "mmu_machine": None}


def _at(values: Any, i: int) -> Any:
    try:
        return values[i]
    except (TypeError, IndexError, KeyError):
        return None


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
                name, n + 1, state,
                material=_at(st.get("gate_material"), g),
                color=_at(st.get("gate_color"), g),
                vendor=_at(st.get("gate_vendor"), g),
                name=_at(st.get("gate_filament_name"), g),
                spool_id=_at(st.get("gate_spool_id"), g),
                grams_left=_at(st.get("gate_remaining_weight"), g),
                active=g == loaded))
        out.append(mmu.unit(MMU_TYPE, str(u.get("name") or key[5:]), name,
                            str(u.get("vendor") or ""), slots))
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

    def __init__(self, index: int, unit: str, heater: str, env: str) -> None:
        self.index, self.unit, self.heater, self.env = index, unit, heater, env
        self.name = unit
        self.objects: Dict[str, Any] = {"mmu": list(self.fields),
                                        "mmu_machine": None,
                                        heater: ["temperature", "target"]}
        if env:
            self.objects[env] = ["temperature", "humidity"]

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
                     "finished": bool(states)
                     and all(x == "complete" for x in states)}}

    def connected(self, st: Dict[str, Any]) -> Optional[bool]:
        return True

    def error(self, st: Dict[str, Any]) -> str:
        return ""


def dryer_adapters(objects: Sequence[str]) -> List[Any]:
    """A dryer per unit with a heater of its own (heater_generic
    unitN_heater; the Qidi Box's), with its humidity sensor (…unitN_Env)."""
    if "mmu" not in objects:
        return []
    out = []
    for o in objects:
        m = re.fullmatch(r"heater_generic ((unit(\d+))_heater)", o)
        if not m:
            continue
        unit, idx = m.group(2), int(m.group(3))
        env = next((x for x in objects if x.startswith(HUMIDITY)
                    and x.split(" ", 1)[1].lower() == f"{unit}_env"), "")
        out.append(Dryer(idx, unit, o, env))
    return sorted(out, key=lambda d: d.index)
