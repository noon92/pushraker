# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""BMCU (an open-source AMS-style feeder) through BMCU-Klipper
(https://github.com/jarczakpawel/BMCU-Klipper): each BMCU and its channels
for notifications' texts (mmu.bmcu.<device>, pushraker.mmu).

BMCU-Klipper's `bmcu` object has `devices`: one per BMCU (name "bmcu0",
connected, ready, firmware, last_error), each with `channels`: channel
(0-3), virtual_tool (the printer's tool number it stands for, T4 and up
on a Snapmaker U1), endpoint (the toolhead it feeds, "u1_head0"),
material, color, vendor, spool_id, present (filament in it), loaded (fed
into the toolhead), state ("ready", "empty", ...), encoder_status.
Read only; nothing is sent to it."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from pushraker import mmu

OBJECT = "bmcu"
FIELDS = ["devices", "loaded_tool", "loaded_tools", "active_tool",
          "last_error"]
# A channel's own state (BMCU-Klipper 1.1.2): loaded and active are fed
# into the toolhead; fault and uncertain aren't known to be usable
STATES = {"loaded": "loaded", "active": "loaded", "ready": "ready",
          "empty": "empty", "fault": "unknown", "uncertain": "unknown"}
MMU_TYPE = "bmcu"
# Its web panel (BMCU-Klipper's bmcu_panel, on the printer): the MMU
# button in Buttons/links
MMU_UI = [{"name": "BMCU", "port": 8291, "path": "/"}]


def mmu_error(status: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """BMCU-Klipper's last error, for the Error notification: {key (the
    same error, the same key), kind, message}; None without one. Seen in
    the U1's recordings: "encoder failed", a serial disconnect (safety
    hold), the BMCU restarting mid-route, an unload that didn't clear."""
    e = (status.get(OBJECT) or {}).get("last_error")
    if not isinstance(e, dict) or not e.get("code"):
        return None
    dev = str(e.get("device") or "")
    ch = e.get("channel")
    where = f"{dev} channel {ch + 1}" if dev and isinstance(ch, int) \
        and ch >= 0 else dev or "BMCU"
    details = str(e.get("details") or e.get("code"))
    key = "|".join(str(e.get(k) or "") for k in
                   ("code", "device", "channel", "phase", "details"))
    return {"key": key, "kind": "BMCU", "code": str(e["code"]),
            "where": where, "message": f"{where}: {details}"}


def mmu_fields(objects: Sequence[str]) -> Dict[str, List[str]]:
    return {OBJECT: list(FIELDS)} if OBJECT in objects else {}


def _slot(unit_name: str, ch: Dict[str, Any],
          fed: bool = False) -> Dict[str, Any]:
    """fed: loaded_tools names this channel ("bmcu0:2"), the surest sign
    it's fed into the toolhead (a channel's own loaded flag can lag)."""
    state = STATES.get(str(ch.get("state") or "").lower())
    if fed or ch.get("loaded"):
        state = "loaded"
    elif state is None:
        state = "ready" if ch.get("present") else "empty" \
            if ch.get("present") is False else "unknown"
    loaded = state == "loaded"
    tool = ch.get("virtual_tool")
    try:
        number = int(ch.get("channel")) + 1
    except (TypeError, ValueError):
        number = ch.get("channel")
    return mmu.slot(unit_name, number, state, word="channel",
                    material=ch.get("material"), color=ch.get("color"),
                    vendor=ch.get("vendor"),
                    name=f"T{tool}" if isinstance(tool, int) else "",
                    spool_id=ch.get("spool_id"), active=loaded)


def mmu_units(status: Dict[str, Any], objects: Sequence[str]
              ) -> List[Dict[str, Any]]:
    """Each BMCU, its channels as slots numbered 1 to 4 (BMCU-Klipper's
    channels 0 to 3), each named after the tool it stands for (T4)."""
    st = status.get(OBJECT) or {}
    out = []
    for i, dev in enumerate(st.get("devices") or []):
        if not isinstance(dev, dict):
            continue
        name = str(dev.get("name") or f"bmcu{i}")
        fed = set(str(k) for k in (st.get("loaded_tools") or {}))
        slots = [_slot(name, ch, f"{name}:{ch.get('channel')}" in fed)
                 for ch in dev.get("channels") or []
                 if isinstance(ch, dict)]
        out.append(mmu.unit(MMU_TYPE, name, name, "BMCU", slots,
                            word="channel"))
    return out

