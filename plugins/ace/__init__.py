# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""multiACE (the Snapmaker U1 extended firmware's Anycubic ACE support):
its ACE units and their slots as MMUs (pushraker.mmu), and what the ACE
says about them: which slot feeds which toolhead, a slot's identity, and
the slots Quad Replenish would reload a toolhead from. The component sends
the notifications (it has Spoolman and the settings), as with AFC.

The ace object lists the units (aces: idx, slots: index, status, material,
brand, color) and which slot feeds each toolhead (head_source). An ACE is
known by its number as the firmware shows it (ACE 1: id "1"), its slots
from 1."""

from __future__ import annotations

import re
from functools import partial
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pushraker import mmu

try:
    from pushraker.i18n import extension
    T = extension("ace")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

MMU_TYPE = "ace"
# Its web panel, for the MMU button in Buttons/links: where it answers,
# tried in order (paxx's extended firmware serves it on the printer's web
# page at /multiace/; multiACE's own server is on port 7126)
MMU_UI = [{"name": "multiACE", "path": "/multiace/"},
          {"name": "multiACE", "port": 7126, "path": "/"}]
OBJECT = "ace"


FIELDS = ["head_source", "aces", "mode", "head_ace", "quad_replenish",
          "quad_first", "swap_in_progress"]

Status = Dict[str, Any]     # the ace object's status


def mmu_fields(objects: Sequence[str]) -> Dict[str, Any]:
    return {OBJECT: list(FIELDS)} if OBJECT in objects else {}


def sources(st: Status) -> Dict[str, Tuple[int, int]]:
    """head_source as {head: (ace, slot)} for the heads an ACE feeds."""
    out: Dict[str, Tuple[int, int]] = {}
    for h, src in (st.get("head_source") or {}).items():
        if isinstance(src, dict) and src.get("ace_index") is not None \
                and src.get("slot") is not None:
            out[str(h)] = (int(src["ace_index"]), int(src["slot"]))
    return out


def slot_of(st: Status, a: int, s: int) -> Dict[str, Any]:
    for i, u in enumerate(st.get("aces") or []):
        if int(u.get("idx", i)) == a:
            slots = list(u.get("slots") or [])
            return slots[s] if 0 <= s < len(slots) else {}
    return {}


def _hex(col: Any) -> Any:
    """A colour reported as [r, g, b] as 6 hex digits (as the other MMUs'
    colours are); anything else as it came."""
    if isinstance(col, (list, tuple)) and len(col) == 3:
        try:
            return "%02X%02X%02X" % tuple(int(c) for c in col)
        except (TypeError, ValueError):
            return ""
    return col


def ident(st: Status, a: int, s: int) -> Optional[Tuple[str, str]]:
    """A slot's declared identity, (material, colour): material in lower
    case, colour as 6 hex digits or "" when not declared; None when the
    slot declares no material."""
    slot = slot_of(st, a, s)
    mat = str(slot.get("material") or "").strip().lower()
    if not mat:
        return None
    col = slot.get("color")
    if isinstance(col, (list, tuple)) and len(col) == 3:
        try:
            hexcol = "%02X%02X%02X" % tuple(int(c) for c in col)
        except (TypeError, ValueError):
            hexcol = ""
    else:
        hexcol = str(col or "").strip().lstrip("#").upper()[:6]
    return mat, hexcol


def _lanes(st: Status, ch: int) -> List[Tuple[int, int]]:
    """The slots Quad Replenish looks at for head `ch`, in its order: those
    with filament at the gate."""
    if not st.get("quad_replenish"):
        return []
    src = (st.get("head_source") or {}).get(str(ch))
    if not isinstance(src, dict) or src.get("ace_index") is None \
            or src.get("slot") is None:
        return []
    sa, ss = int(src["ace_index"]), int(src["slot"])
    if st.get("mode") == "head":
        try:
            wired = int((st.get("head_ace") or {}).get(str(ch), ch))
        except (TypeError, ValueError):
            wired = ch
        lanes = [(wired, s) for s in range(4)
                 if not (wired == sa and s == ss)]
    else:
        idxs = sorted(int(u.get("idx", i)) for i, u in
                      enumerate(st.get("aces") or []))
        lanes = [(a, ch) for a in idxs if a != sa]
    # (not: gate empty, or busy)
    return [(a, s) for a, s in lanes
            if slot_of(st, a, s).get("status") == "ready"]


def _wanted(st: Status, ch: int) -> Optional[Tuple[str, str]]:
    """What the spool that replaces head `ch`'s has to be (as ident)."""
    src = (st.get("head_source") or {}).get(str(ch)) or {}
    kind = str(src.get("type") or "").strip().lower()
    if not kind:
        return ident(st, int(src["ace_index"]), int(src["slot"]))
    return kind, str(src.get("color") or "").strip().lstrip("#").upper()[:6]


def candidates(st: Status, ch: int) -> List[Tuple[int, int]]:
    """The slots Quad Replenish would reload head `ch` from, in the order
    it tries them (ace.py _quad_replenish_candidate)."""
    lanes = _lanes(st, ch)
    want = _wanted(st, ch) if lanes else None
    if want is None:
        return []
    want_t, want_c = want
    out = []
    for a, s in lanes:
        got = ident(st, a, s)
        if got is None:
            continue
        mat, col = got
        if mat != want_t or (want_c and col and col != want_c):
            continue
        out.append((a, s))
    return out


def unsure(st: Status, ch: int) -> bool:
    """Whether Quad Replenish could go on from a slot that isn't among the
    candidates: one with filament whose material isn't in the status. A
    spool without a tag has what its owner entered on the screen or in
    multiACE's web page, which multiACE goes by and doesn't report; the
    same for the spool that runs out."""
    lanes = _lanes(st, ch)
    return bool(lanes) and (_wanted(st, ch) is None or any(
        ident(st, a, s) is None for a, s in lanes))


def label(a: int, s: int) -> str:
    return f"ACE {a + 1} {_slot_word()} {s + 1}"


def _slot_word() -> str:
    return T("ace.slot", "slot")


def name(st: Status, a: int, s: int, ch: int) -> str:
    """Brand and material of a slot ("Generic PLA"), falling back to what
    head `ch` captured when it loaded from it."""
    slot = slot_of(st, a, s)
    parts = [str(slot.get(k) or "").strip() for k in ("brand", "material")]
    got = " ".join(x for x in parts if x)
    if got:
        return got
    src = (st.get("head_source") or {}).get(str(ch)) or {}
    parts = [str(src.get(k) or "").strip() for k in ("brand", "type")]
    return " ".join(x for x in parts if x)


def colour_hex(st: Status, a: int, s: int, ch: int) -> str:
    """A slot's colour as hex ("" when not known): its own, else what head
    `ch` captured."""
    got = ident(st, a, s)
    if got and got[1]:
        return got[1]
    src = (st.get("head_source") or {}).get(str(ch)) or {}
    return str(src.get("color") or "")


def quad_replenish(st: Status, ch: int) -> Optional[Dict[str, Any]]:
    """For an ACE-fed head: Quad Replenish on, where it looks for a
    matching slot ("ACE 1", or "the other ACEs"), and whether there can be
    one that isn't known here (unsure); None for another head."""
    src = sources(st).get(str(ch))
    if src is None:
        return None
    return {"on": bool(st.get("quad_replenish")),
            "where": f"ACE {src[0] + 1}" if st.get("mode") == "head"
            else T("ace.others", "the other ACEs"),
            "unsure": unsure(st, ch)}


def mmu_units(status: Dict[str, Any], objects: Sequence[str]
              ) -> List[Dict[str, Any]]:
    st = status.get(OBJECT) or {}
    feeding = set()
    for src in (st.get("head_source") or {}).values():
        if isinstance(src, dict) and src.get("ace_index") is not None \
                and src.get("slot") is not None:
            feeding.add((int(src["ace_index"]), int(src["slot"])))
    # (named only when it isn't "slot": an older Pushraker's mmu.slot()
    # takes no word)
    word = {} if _slot_word() == "slot" else {"word": _slot_word()}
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
                                  color=_hex(s.get("color")),
                                  vendor=s.get("brand"), active=on, **word))
        out.append(mmu.unit(MMU_TYPE, str(a + 1), name, "Anycubic ACE",
                            slots))
    return out


# multiACE's pause texts (its i18n/en.json, Dec 2026) in plain words.
# It calls an ACE "MMU n" and a toolhead "head n".
PLAIN = (
    (r"MMU (?P<ace>\d+) slot (?P<slot>\d+): feed assist stopped "
     r"\((?P<why>.*?)\) while head (?P<head>\d+) prints",
     partial(T, "ace.error.assist_stopped",
             "ACE {ace} slot {slot}: feed assist stopped ({why}) while"
             " toolhead {head} was printing. Check the spool and its path,"
             " then Resume.")),
    (r"Feed-assist could not be armed on MMU (?P<ace>\d+) slot "
     r"(?P<slot>\d+) \((?P<n>\d+) attempts\) - head (?P<head>\d+)",
     partial(T, "ace.error.assist_failed",
             "ACE {ace} slot {slot}: feed assist couldn't start ({n} tries),"
             " so toolhead {head} would print without feeding. Fix the ACE"
             " (a jam, or the filament), then Resume.",
             "ACE {ace} slot {slot}: feed assist couldn't start ({n} tries),"
             " so toolhead {head} would print without feeding. Fix the ACE"
             " (a jam, or the filament), then Resume.")),
    (r"MMU (?P<ace>\d+) comms lost \(Head (?P<head>\d+)\)",
     partial(T, "ace.error.lost",
             "Lost the connection to ACE {ace} (toolhead {head}). Check its"
             " USB cable and power, then Resume.")),
    (r"Quad Replenish FAILED on Head (?P<head>\d+) \(backup MMU "
     r"(?P<ace>\d+) / Slot (?P<slot>\d+)\)",
     partial(T, "ace.error.backup",
             "Toolhead {head}: switching to the backup spool (ACE {ace} slot"
             " {slot}) didn't finish. Check the backup spool, reload it from"
             " the screen or the web page, then Resume.")),
    (r"Head (?P<head>\d+) is printing, but its filament \(MMU "
     r"(?P<ace>\d+) / Slot (?P<slot>\d+)\) is only staged",
     partial(T, "ace.error.staged",
             "Toolhead {head} is printing, but its filament (ACE {ace} slot"
             " {slot}) is only at the toolhead, not loaded. Unload toolhead"
             " {head}, load the slot this print expects, then Resume.")),
)


def plain_text(text: str) -> Optional[str]:
    """multiACE's error text in plain words; None for one that isn't
    multiACE's."""
    if not text:
        return None
    for pattern, words in PLAIN:
        m = re.search(pattern, text)
        if m:
            return words(**m.groupdict())
    if text.startswith("[multiACE]"):
        return text[len("[multiACE]"):].strip()
    return None
