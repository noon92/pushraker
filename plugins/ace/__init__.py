# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""multiACE (the Snapmaker U1 extended firmware's Anycubic ACE support):
its ACE units and their slots as MMUs (pushraker.mmu).

The ace object lists the units (aces: idx, slots: index, status, material,
brand, color) and which slot feeds each toolhead (head_source). An ACE is
known by its number as the firmware shows it (ACE 1: id "1"), its slots
from 1."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from pushraker import mmu

MMU_TYPE = "ace"
OBJECT = "ace"


def mmu_fields(objects: Sequence[str]) -> Dict[str, Any]:
    return {OBJECT: ["aces", "head_source"]} if OBJECT in objects else {}


def mmu_units(status: Dict[str, Any], objects: Sequence[str]
              ) -> List[Dict[str, Any]]:
    st = status.get(OBJECT) or {}
    feeding = set()
    for src in (st.get("head_source") or {}).values():
        if isinstance(src, dict) and src.get("ace_index") is not None \
                and src.get("slot") is not None:
            feeding.add((int(src["ace_index"]), int(src["slot"])))
    out = []
    for i, u in enumerate(st.get("aces") or []):
        if not isinstance(u, dict):
            continue
        a = int(u.get("idx", i))
        name = f"ACE {a + 1}"
        slots = []
        for n, s in enumerate(u.get("slots") or []):
            s = s if isinstance(s, dict) else {}
            on = (a, n) in feeding
            raw = str(s.get("status") or "")
            state = "loaded" if on else "empty" if raw == "empty" else \
                "ready" if raw else "unknown"
            slots.append(mmu.slot(name, n + 1, state,
                                  material=s.get("material"),
                                  color=s.get("color"),
                                  vendor=s.get("brand"), active=on))
        out.append(mmu.unit(MMU_TYPE, str(a + 1), name, "Anycubic ACE",
                            slots))
    return out
