# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Happy Hare (https://github.com/moggieuk/Happy-Hare): its units and
gates as MMUs (pushraker.mmu).

mmu_machine says what the units are (unit_0: name unit0, display_name
QIDI-0, vendor, num_gates, first_gate); the mmu object has one list per
gate across every unit (gate_status: -1 unknown, 0 empty, 1 available, 2
from the buffer; gate_material, gate_color, gate_vendor,
gate_filament_name, gate_spool_id, gate_remaining_weight) and the gate
loaded now (gate; -1 none, -2 unknown). Slots are numbered from 1 here, as
users count them (Happy Hare's own gate 0 is slot 1)."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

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
