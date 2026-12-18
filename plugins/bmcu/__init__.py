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

import re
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


# BMCU-Klipper's errors in plain words (the codes and details seen in a
# U1's logs, Dec 2026), with what to do. Checked in order: the first
# whose pattern is in "code: details" wins.
PLAIN = (
    (r"ENDPOINT_NOT_REACHED: (?:timeout|entry_sensor_not_triggered) after"
     r" ([\d.]+) mm",
     "{where}: the filament didn't reach the toolhead after {0} mm. Check"
     " the tube, the spool and the filament tip."),
    (r"ENDPOINT_NOT_CLEARED",
     "{where}: unloading didn't clear the toolhead's filament sensor. Check"
     " for filament left in the toolhead or the tube."),
    (r"encoder failed",
     "{where}: the encoder saw no filament moving. Check that the filament"
     " is in the feeder and not tangled."),
    (r"route is UNCERTAIN|UNCERTAIN BMCU route",
     "{where}: the BMCU doesn't know whether this channel is loaded."
     " Confirm Empty or Loaded in the BMCU panel."),
    (r"ROUTE_RECONCILE_REQUIRED",
     "The BMCU doesn't know whether some channels are loaded. Confirm"
     " Empty or Loaded for each in the BMCU panel."),
    (r"ROUTE_UNCERTAIN",
     "{where}: power was lost or a load stopped part way, so the BMCU"
     " doesn't know whether this channel is loaded. Confirm Empty or Loaded"
     " in the BMCU panel."),
    (r"serial EOF|U1_FEEDER_SAFETY_HOLD",
     "Lost the connection to the BMCU; feeding is held until it's back."
     " Check the BMCU's USB cable."),
    (r"DEVICE_RESET",
     "The BMCU restarted during a load. Check the channels in the BMCU"
     " panel before printing."),
    (r"U1_PERSISTENT_HOLD",
     "The U1's own feeder stays off until you confirm Empty in the BMCU"
     " panel."),
    (r"U1_TOOLHEAD_NOT_LOADED",
     "{where}: the filament didn't seem to arrive at the toolhead."),
    (r"filament sensor (?:is|became) unavailable",
     "{where}: the toolhead's filament sensor stopped answering during an"
     " unload."),
)


def plain(code: str, details: str, where: str) -> str:
    """BMCU-Klipper's error in plain words, or its own text."""
    text = f"{code}: {details}"
    for pattern, words in PLAIN:
        m = re.search(pattern, text)
        if m:
            return words.format(*m.groups(), where=where)
    return f"{where}: {details or code}"


def mmu_error(status: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """BMCU-Klipper's last error, for the Error notification: {key (the
    same error, the same key), kind, code, where, details (BMCU-Klipper's
    own text, the same as the fault it raises on the screen), message (in
    plain words)}; None without one."""
    e = (status.get(OBJECT) or {}).get("last_error")
    if not isinstance(e, dict) or not e.get("code"):
        return None
    dev = str(e.get("device") or "")
    ch = e.get("channel")
    details = str(e.get("details") or "")
    if dev and isinstance(ch, int) and ch >= 0:
        where = f"{dev} channel {ch + 1}"
    else:
        m = re.search(r"\bbmcu\d+ Channel \d+", details)
        where = m.group(0).replace("Channel", "channel") if m else "BMCU"
    key = "|".join(str(e.get(k) or "") for k in
                   ("code", "device", "channel", "phase", "details"))
    return {"key": key, "kind": "BMCU", "code": str(e["code"]),
            "where": where, "details": details,
            "message": plain(str(e["code"]), details, where)}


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

