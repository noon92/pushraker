# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How much filament the AMS says is left on each spool, for Not enough
filament and Spool running low (printers.Printer.own_spools).

What the printer reports, and when it can be believed, is as Bambu Studio
reads it (DevFilaSystem.cpp, SelectMachine.cpp's CheckWarningFilamentRemain):

 * `remain`, 0 to 100, and `tray_weight`, a full spool's grams: only for a
   spool with Bambu Lab's RFID tag (tag_uid not all zeros). For any other
   the printer says 100, 0 or -1 whatever is on it.
 * 0 is what it says before it has measured: unknown, never empty.
 * Nothing it says counts with "Update remaining capacity" off (home_flag
   bit 7; `cfg` bit 17 and calibrate_remain_flag on newer firmware), or
   while it is still finding out (`state`, bits 5 to 7).
 * `remain_g`, on newer firmware: the grams themselves.
 * An AMS says in its `info` (bits 30 and 31) whether its amounts are
   accurate (1) or a coarse estimate (0). Bambu Studio compares only
   accurate ones with what a print needs, 5 % either way. So here: a
   coarse one is good for Spool running low, not for Not enough filament.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Tuple

# Bambu Studio's (DevAmsTray::get_fila_remain_tolerance)
TOLERANCE = .05
LOADED = 11             # a slot's `state`: spool, known, still


def _int(v: Any, base: int = 10) -> Optional[int]:
    try:
        return int(v, base) if isinstance(v, str) else int(v)
    except (TypeError, ValueError, OverflowError):
        return None


def _dicts(v: Any) -> List[Dict[str, Any]]:
    """The entries of a list the printer sent that are what they should
    be."""
    return [x for x in v if isinstance(x, dict)] \
        if isinstance(v, list) else []


def _units(b: Dict[str, Any]) -> List[Dict[str, Any]]:
    ams = b.get("ams")
    return _dicts(ams.get("ams")) if isinstance(ams, dict) else []


def spool_there(state: Any) -> bool:
    """Whether a slot's `state` says a spool is in: its other bits say
    that it is moving (4), that its tag was read (16) and how far its
    amount is known (32 and up)."""
    n = _int(state)
    return n is not None and n & LOADED == LOADED


def location(index: Any) -> Optional[Tuple[int, int]]:
    """(AMS unit, slot) for a slot in ams_mapping (ha-bambulab): four for
    each of the units 0 to 3, then one for each AMS HT (units 128 to 135;
    a print started on the touchscreen says 128 * 4), then the A2L's own
    AMS Lite (unit 16). None: not a slot of an AMS."""
    n = _int(index)
    if n is None or n < 0:
        return None
    if n < 16:
        return n // 4, n % 4
    if n < 24:
        return 128 + n - 16, 0
    if n < 28:
        return 16, n - 24
    if 128 <= n // 4 <= 135 and n % 4 == 0:
        return n // 4, 0
    return None


def job_slots(p: Dict[str, Any]) -> Optional[List[Optional[Tuple[int, int]]]]:
    """The slot of each of the slicer's filaments, from the command that
    starts a print; None when it doesn't say."""
    said = p.get("ams_mapping")
    if not isinstance(said, list) or not said or \
            str(p.get("result") or "success").lower() != "success":
        return None
    if p.get("use_ams") is False:
        return []
    return [location(x) for x in said]


def status_slots(p: Dict[str, Any]) -> Optional[List[
        Optional[Tuple[int, int]]]]:
    """The same from a status (newer firmware: `mapping`, unit * 256 +
    slot; 65535 for a filament the print doesn't use, units 254 and 255
    for the spool holder)."""
    said = p.get("mapping")
    if not isinstance(said, list) or not said:
        return None
    out: List[Optional[Tuple[int, int]]] = []
    for x in said:
        n = _int(x)
        out.append(None if n is None or n < 0 or n >> 8 >= 254
                   else (n >> 8, n & 0xFF))
    return out


# The spool holders, where an AMS unit's number would be: 255 the right
# nozzle's, 254 the left's (ha-bambulab), or the only one's (tray_now)
HOLDERS = (254, 255)


def _extruder(b: Dict[str, Any], nozzle: Optional[int]) -> Dict[str, Any]:
    """device.extruder.info's entry for this nozzle (None: of a printer
    with one)."""
    device = b.get("device")
    ex = device.get("extruder") if isinstance(device, dict) else None
    info = ex.get("info") if isinstance(ex, dict) else None
    info = [e for e in info if isinstance(e, dict)] \
        if isinstance(info, list) else []
    if nozzle is None:
        return info[0] if len(info) == 1 else {}
    return next((e for e in info if _int(e.get("id")) == nozzle), {})


def names_slot(p: Dict[str, Any]) -> bool:
    """Whether this message says which slot each nozzle prints from."""
    device = p.get("device")
    ex = device.get("extruder") if isinstance(device, dict) else None
    info = ex.get("info") if isinstance(ex, dict) else None
    return isinstance(info, list) and any(
        isinstance(e, dict) and "snow" in e for e in info)


def slot_now(b: Dict[str, Any], nozzle: Optional[int] = None,
             old: bool = False) -> Optional[Tuple[int, int]]:
    """(AMS unit, slot) in use; unit 254 or 255: a spool holder. None:
    none, or not known. nozzle: the one in use, on a printer with two.

    Newer models name it for each nozzle (device.extruder.info's `snow`:
    unit * 256 + slot), and their tray_now is only the slot, whatever the
    unit (Bambu Studio; Bambuddy on an H2D and a P2S). On the others it is
    unit * 4 + slot. old: tray_now came after the last `snow`, which then
    counts only while the two agree (Bambuddy)."""
    ams = b.get("ams") or {}
    now = _int(ams.get("tray_now"))
    snow = _int(_extruder(b, nozzle).get("snow"))
    if snow is None and names_slot(b):
        return None     # (of two nozzles, which is in use isn't said yet)
    if snow is not None:
        unit, slot = snow >> 8, snow & 0xFF
        there = snow >= 0 and slot != 0xFF
        if not old or now is None:
            return (unit, slot) if there else None
        if now not in HOLDERS:
            if there and unit not in HOLDERS and now in (
                    slot, unit if 128 <= unit <= 135 else unit * 4 + slot):
                return unit, slot
            units = [_int(u.get("id")) for u in _units(b)]
            if len(units) != 1 or units[0] is None or \
                    not 0 <= now < 4 or units[0] >= 128:
                return None
            return units[0], now
    if now is None or now < 0 or now == 255:
        return None
    if now == 254 or 128 <= now <= 135:
        return now, 0
    return now // 4, now % 4


def in_use(b: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """slot_now, as the client has worked it out."""
    if "slot_now" not in b:
        return slot_now(b)
    said = b["slot_now"]
    return (said[0], said[1]) if said else None


def holder(b: Dict[str, Any], nozzle: Optional[int]) -> Dict[str, Any]:
    """The spool holder of the nozzle in use, on a model with `vir_slot`
    for `vt_tray`."""
    there = [t for t in b.get("vir_slot") or [] if isinstance(t, dict)
             and _int(t.get("id")) in HOLDERS]
    if nozzle is None:
        return there[0] if len(there) == 1 else {}
    return next((t for t in there if _int(t.get("id")) == 255 - nozzle), {})


def measuring(b: Dict[str, Any]) -> bool:
    """Whether "Update remaining capacity" is on."""
    said = (b.get("ams") or {}).get("calibrate_remain_flag")
    if isinstance(said, bool):
        return said
    cfg = _int(b.get("cfg"), 16) if isinstance(b.get("cfg"), str) else None
    if cfg is not None:
        return bool(cfg >> 17 & 1)
    flag = _int(b.get("home_flag"))
    return flag is not None and bool(flag >> 7 & 1)


def refilling(b: Dict[str, Any]) -> Optional[bool]:
    """The printer's "AMS auto refill" setting; None: not said."""
    flag = _int(b.get("home_flag"))
    return None if flag is None else bool(flag & 0x400)


def tagged(t: Dict[str, Any]) -> bool:
    return bool(str(t.get("tag_uid") or "").strip("0"))


def amount(t: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    """(grams left, grams of a full spool); None: not known."""
    full = _int(t.get("tray_weight"))
    if not tagged(t) or not full or full <= 0 or \
            (_int(t.get("state")) or 0) >> 5 & 7:
        return None, None
    grams = _int(t.get("remain_g"))
    if grams is not None and grams >= 0:
        return (float(grams), float(max(full, grams))) if grams else (
            None, None)
    left = _int(t.get("remain"))
    if left is None or not 0 < left <= 100:
        return None, None
    return full * left / 100., float(full)


# How damp it is in an AMS. `humidity_raw`, on newer firmware, is the
# relative humidity in %. `humidity` is a level that runs the other way: 5
# is the driest, 1 the dampest (Bambu Studio, DevFilaSystem.h: "0-5, larger
# means drier"; OpenBambuAPI: "humidity:30%;humidity_idx:4"). The screen and
# Bambu Studio draw them as letters: 5 is A, 1 is E. `info` (its lowest 4
# bits) says which AMS it is: 1 the first, 2 the AMS Lite, 3 the AMS 2 Pro,
# 4 the AMS HT, 5 the A2L's AMS Lite. An AMS Lite is open and measures
# nothing (Bambu Studio shows nothing for one); it says 5 all the same.
LEVELS = {5: "A", 4: "B", 3: "C", 2: "D", 1: "E"}
LITE = (2, 5)


def humidity(b: Dict[str, Any], lite: bool) -> List[Dict[str, Any]]:
    """Every AMS that measures: {"id", "percent" (None: not said), "level"
    ("": not said), "drying"}. lite: a printer whose AMS is the Lite
    unless `info` says otherwise (an A1's)."""
    out: List[Dict[str, Any]] = []
    for u in _units(b):
        uid = _int(u.get("id"))
        if uid is None:
            continue
        kind = (_int(str(u.get("info") or ""), 16) or 0) & 0xF
        if kind in LITE or (not kind and lite and not 128 <= uid <= 135):
            continue
        percent = _int(u.get("humidity_raw"))
        level = LEVELS.get(_int(u.get("humidity")) or 0, "")
        if percent is not None and not 1 <= percent <= 100:
            percent = None      # (0: no reading)
        if percent is None and not level:
            continue
        out.append({"id": str(uid), "percent": percent, "level": level,
                    "drying": (_int(u.get("dry_time")) or 0) > 0})
    return out


# The AMS that dry filament: the AMS 2 Pro and the AMS HT (`info` as
# above; an AMS HT's number is 128 to 135). `dry_time` is the minutes left.
DRIES = (3, 4)
DRYERS = tuple(range(8)) + tuple(range(128, 136))


def dryer_object(uid: int) -> str:
    """What the client calls an AMS's dryer."""
    return f"ams_dryer {uid}"


def dryers(b: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Every AMS that dries: {its object: {"minutes" left (0: it isn't
    drying), "temperature", "humidity" (None: not said)}}."""
    out: Dict[str, Dict[str, Any]] = {}
    for u in _units(b):
        uid = _int(u.get("id"))
        if uid not in DRYERS:
            continue
        kind = (_int(str(u.get("info") or ""), 16) or 0) & 0xF
        minutes = max(0, _int(u.get("dry_time")) or 0)
        if kind not in DRIES and uid < 128 and not minutes:
            continue
        percent = _int(u.get("humidity_raw"))
        try:
            temp: Optional[float] = float(u.get("temp"))
        except (TypeError, ValueError):
            temp = None
        out[dryer_object(uid)] = {
            "minutes": minutes, "temperature": temp or None,
            "humidity": percent if percent is not None
            and 1 <= percent <= 100 else None}
    return out


def _nozzle(u: Dict[str, Any], nozzles: int) -> Optional[int]:
    """Which nozzle an AMS feeds, on a printer with two (0 the right one,
    as `extruder`); None: both, or not said."""
    if nozzles < 2:
        return 0
    info = _int(str(u.get("info") or ""), 16)
    n = None if info is None else info >> 8 & 0xF
    return n if n is not None and n < nozzles else None


def rows(b: Dict[str, Any], nozzles: int, printing: bool
         ) -> List[Dict[str, Any]]:
    """Every AMS slot with filament in it, as Printer.own_spools gives
    them. printing: past the start, so that the slot in use is this
    print's."""
    slots = [tuple(x) if x else None for x in b.get("job_slots") or []]
    now, on = in_use(b), measuring(b)
    refill = refilling(b)
    out: List[Dict[str, Any]] = []
    same: Dict[int, Tuple[Any, ...]] = {}
    for u in _units(b):
        uid = _int(u.get("id"))
        if uid is None:
            continue
        info = _int(str(u.get("info") or ""), 16) or 0
        nozzle = _nozzle(u, nozzles)
        for t in _dicts(u.get("tray")):
            tid = _int(t.get("id"))
            if tid is None or not t.get("tray_type"):
                continue
            left, full = amount(t) if on else (None, None)
            key = uid * 4 + tid
            color = str(t.get("tray_color") or "")[:6]
            brand = str(t.get("tray_sub_brands") or "").strip()
            tag = str(t.get("tray_uuid") or "").strip("0") or \
                str(t.get("tag_uid") or "").strip("0")
            same[key] = (t.get("tray_info_idx") or t["tray_type"],
                         t.get("tray_color"), nozzle)
            out.append({
                "key": key,
                # (the tag's number itself stays in the printer)
                "id": "bambu-" + hashlib.sha256(
                    tag.encode()).hexdigest()[:12] if tag else "",
                "mmu": "ams", "unit": str(uid), "slot": tid + 1,
                "nozzle": nozzle,
                "tools": [i for i, s in enumerate(slots)
                          if s == (uid, tid)],
                "active": printing and now == (
                    uid, 0 if 128 <= uid <= 135 else tid),
                "left": left, "full": full,
                "exact": info >> 30 & 3 == 1, "tolerance": TOLERANCE,
                "vendor": "Bambu Lab" if tagged(t) else "",
                "name": brand or str(t["tray_type"]),
                "color": color,
                "colors": [str(c)[:6] for c in t.get("cols") or []]
                if len(t.get("cols") or []) > 1 else [],
                "refill": refill})
    # AMS auto refill goes on with the same filament in the same colour,
    # on the same nozzle. Not said whether it's on: as if it were
    for r in out:
        mine = same[r["key"]]
        r["backups"] = [] if refill is False else [
            k for k, (kind, color, nozzle) in same.items()
            if k != r["key"] and (kind, color) == mine[:2] and (
                nozzle is None or mine[2] is None or nozzle == mine[2])]
    return out
