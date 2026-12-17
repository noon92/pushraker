# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""MMUs (multi-material units: an ACE, an AFC unit, a Happy Hare unit...),
one shape for all of them, for templates (mmu.*, event.mmu).

Each MMU is read by its plugin (plugins/ace, plugins/afc,
plugins/happy_hare): a plugin that knows one has

    MMU_TYPE = "happy_hare"                      # mmu.happy_hare.*
    def mmu_fields(objects) -> {object: [fields]}  # what to subscribe to
    def mmu_units(status, objects) -> [unit]     # each unit, as below

A unit is identified by its type and the identifier it has itself (Happy
Hare's unit name, AFC's unit name, the ACE's number), never by its place
in a list here:

    {"type": "happy_hare", "id": "unit0", "name": "QIDI-0",
     "model": "QIDI", "slot_count": 4, "active_slot": 1 or None,
     "slots": [slot, ...]}

and a slot:

    {"number": 1 (or AFC's lane name), "label": "QIDI-0 slot 1",
     "status": "loaded" / "ready" / "empty" / "unknown",
     "material": "PETG", "color": "ffffff" or "", "vendor": "Deeplee",
     "name": "Deeplee PETG", "spool_id": 22 or None,
     "grams_left": 327 or None, "active": True / False}
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

STATUSES = ("loaded", "ready", "empty", "unknown")


def slot(unit_name: str, number: Any, status: str = "unknown",
         material: Any = "", color: Any = "", vendor: Any = "",
         name: Any = "", spool_id: Any = None, grams_left: Any = None,
         active: bool = False, word: str = "slot",
         shown: Any = None) -> Dict[str, Any]:
    """One slot in the shared shape (empty strings and unknown numbers
    tidied up). word: what the system itself calls one ("channel" for a
    BMCU, "lane" for AFC, "gate" for Happy Hare); shown: the number as
    the system shows it, when that isn't `number` (Happy Hare's gates
    count from 0)."""
    material = str(material or "").strip()
    vendor = str(vendor or "").strip()
    color = str(color or "").strip().lstrip("#").lower()[:6]
    try:
        sid: Optional[int] = int(spool_id)
        if sid is not None and sid <= 0:
            sid = None
    except (TypeError, ValueError):
        sid = None
    try:
        grams: Optional[float] = float(grams_left)
        if grams is not None and grams < 0:
            grams = None
    except (TypeError, ValueError):
        grams = None
    name = str(name or "").strip() or " ".join(
        x for x in (vendor, material) if x)
    n = number if shown is None else shown
    # AFC names its lanes ("lane1"): not "lane lane1"
    label = f"{unit_name} {n}" if str(n).lower().startswith(word.lower()) \
        else f"{unit_name} {word} {n}"
    return {"number": number, "label": label,
            # As the system shows it (Happy Hare's gate 0)
            "shown": n,
            "status": status if status in STATUSES else "unknown",
            "material": material, "color": color, "vendor": vendor,
            "name": name, "spool_id": sid,
            "grams_left": None if grams is None else round(grams, 1),
            "active": bool(active)}


def unit(type_: str, id_: str, name: str, model: str,
         slots: List[Dict[str, Any]], word: str = "slot") -> Dict[str, Any]:
    active = next((s["number"] for s in slots if s["active"]), None)
    return {"type": type_, "id": str(id_), "name": name, "model": model,
            # What this system calls a slot: "channel" (BMCU), "lane"
            # (AFC), "gate" (Happy Hare), "slot" (AMS, ACE)
            "slot_word": word,
            "slot_count": len(slots), "active_slot": active,
            "slots": slots}


def values(units: List[Dict[str, Any]]) -> Dict[str, Any]:
    """mmu.*: every MMU by type and its own identifier
    (mmu.happy_hare.unit0), all of them as a list (mmu.list), and how
    many (mmu.count)."""
    out: Dict[str, Any] = {"count": len(units), "list": units}
    for u in units:
        out.setdefault(u["type"], {})[u["id"]] = u
    return out


def find(units: List[Dict[str, Any]], type_: str, id_: Any,
         number: Any = None) -> Optional[Dict[str, Any]]:
    """event.mmu: one unit, with the slot the event is about as "slot"
    (None when not known)."""
    for u in units:
        if u["type"] == type_ and u["id"] == str(id_):
            out = dict(u)
            out["slot"] = next((s for s in u["slots"]
                                if str(s["number"]) == str(number)), None) \
                if number is not None else None
            return out
    return None
