# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""AFC (https://github.com/AFCProject/AFC-Klipper-Add-On), on a printer
without a toolhead map of its own: what changed on its Klipper objects.

AFC exposes an `AFC` object (current_load: the lane loaded into the
toolhead, or None) and one object per lane (AFC_lane, AFC_stepper in older
releases: status, map: the tools it stands for, extruder, material, color,
spool_id, weight: grams left). What its lanes do is read from its objects,
never its messages: a backup lane taking over (infinite spool) shows as
that lane's status, Infinite Runout, while AFC swaps.

Tracker.changes() says what changed since the last look; the component
sends the notifications (it has Spoolman and the settings)."""

from __future__ import annotations

import re
from functools import partial
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pushraker import mmu

try:
    from pushraker.i18n import extension
    T = extension("afc")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

OBJECT = "AFC"
LANE_PREFIXES = ("AFC_lane ", "AFC_stepper ")
# A lane's extruder is the name of one of these; which of the printer's
# toolheads that is, it says itself (extruder_name)
EXTRUDER_PREFIX = "AFC_extruder "
FIELDS = ["current_load", "message", "error_state"]
LANE_FIELDS = ["status", "map", "current_map", "extruder", "material", "color",
               "spool_id", "weight", "unit", "load", "prep", "tool_loaded"]
INFINITE = "Infinite Runout"
# The rows AFC makes available
ROWS = ("filament_change", "spool_switch")

Status = Dict[str, Dict[str, Any]]
# ("loaded", lane, ""), ("unloaded", lane, ""), ("switch", from, to):
# lanes as their object names ("" when not known)
Change = Tuple[str, str, str]


def lanes(objects: Sequence[str]) -> List[str]:
    """The AFC lane objects, or [] without AFC."""
    if OBJECT not in objects:
        return []
    return [o for o in objects if o.startswith(LANE_PREFIXES)]


def status_fields(lane_objects: Sequence[str]) -> Dict[str, List[str]]:
    """What to subscribe to."""
    return {OBJECT: list(FIELDS),
            **{o: list(LANE_FIELDS) for o in lane_objects}}


def short(obj: str) -> str:
    """A lane's name as AFC gives it: "AFC_lane lane1" -> "lane1"."""
    return obj.split(" ", 1)[-1] if obj else ""


def lane_object(lane_objects: Sequence[str], name: Any) -> str:
    """A lane's object from its short name (lane1) or object name; ""
    when there is none."""
    for obj in lane_objects:
        if name and (obj == name or short(obj) == name):
            return obj
    return ""


def label(status: Status, obj: str, name: Optional[str] = None) -> str:
    """A lane as AFC names it, with the tool it stands for: "lane2
    (T1)"."""
    text = short(obj) if obj else str(name or T("afc.lane.unknown", "a lane"))
    tool = ", ".join(mapped((status.get(obj) or {}).get("map"))) \
        if obj else ""
    return f"{text} ({tool})" if tool else text


def mapped(value: Any) -> List[str]:
    """A lane's map as the tools it stands for (["T1", "T2"]): a list since
    AFC's release of 15 August 2026, one name before it; AFC's own file
    joins several with commas, and "NONE" is none."""
    names = value if isinstance(value, (list, tuple)) \
        else str(value or "").split(",")
    out = [str(x or "").strip() for x in names]
    return list(dict.fromkeys(x for x in out if x and x.upper() != "NONE"))


def extruder(status: Status, obj: str) -> str:
    """The printer's extruder the lane feeds, "" when not known. AFC can
    have its own name for one (e1), and says which it is."""
    name = str((status.get(obj) or {}).get("extruder") or "")
    own = status.get(EXTRUDER_PREFIX + name) or {}
    return str(own.get("extruder_name") or name)


class Tracker:
    """What was last seen of AFC's objects; changes() compares."""

    def __init__(self, lane_objects: Sequence[str]) -> None:
        self.lanes = list(lane_objects)
        self._seen: Status = {}
        self._load: Optional[str] = None

    def seed(self, status: Status) -> None:
        """The starting point (at Klippy ready): nothing is reported for
        what is already there."""
        self._load = (status.get(OBJECT) or {}).get("current_load") or None
        self._seen = {o: dict(status.get(o) or {}) for o in self.lanes}

    def changes(self, status: Status) -> List[Change]:
        """What changed since the last look: a backup lane taking over
        (its status becomes Infinite Runout; AFC's current_load is still
        the lane that ran out), and the loaded lane changing."""
        out: List[Change] = []
        load = (status.get(OBJECT) or {}).get("current_load") or None
        before = dict(self._seen)
        for obj in self.lanes:
            now = status.get(obj) or {}
            was = self._seen.get(obj) or {}
            self._seen[obj] = dict(now)
            if now.get("status") == INFINITE and \
                    was.get("status") != INFINITE:
                out.append(("switch", lane_object(self.lanes, load), obj))
        old, self._load = self._load, load
        if load != old:
            # current_load is the lane in the active toolhead, and None
            # while Klipper isn't ready (a shutdown): a lane that was in
            # its toolhead before, or still is, wasn't loaded or unloaded
            # (tool_loaded; not known: as current_load says)
            obj = lane_object(self.lanes, load if load is not None else old)
            if load is not None:
                if (before.get(obj) or {}).get("tool_loaded") is not True:
                    out.append(("loaded", obj, ""))
            elif (status.get(obj) or {}).get("tool_loaded") is not True:
                out.append(("unloaded", obj, ""))
        return out


# ---- as MMUs (pushraker.mmu): each AFC unit, its lanes as slots ----------
MMU_TYPE = "afc"


def mmu_fields(objects: Sequence[str]) -> Dict[str, List[str]]:
    lane_objs = lanes(objects)
    if not lane_objs:
        return {}
    return {**status_fields(lane_objs),
            **{o: ["extruder_name"] for o in objects
               if o.startswith(EXTRUDER_PREFIX)}}


def mmu_units(status: Status, objects: Sequence[str]
              ) -> List[Dict[str, Any]]:
    """Each unit AFC names (a lane's unit; "AFC" when it doesn't say),
    its lanes as slots, numbered by their own names (lane1, black)."""
    load = (status.get(OBJECT) or {}).get("current_load") or None
    by_unit: Dict[str, List[Dict[str, Any]]] = {}
    for obj in lanes(objects):
        st = status.get(obj) or {}
        name = short(obj)
        unit_name = str(st.get("unit") or "AFC").split(":")[0]
        on = load is not None and load in (obj, name)
        raw = str(st.get("status") or "").lower()
        # Whether there is filament, its two sensors say: AFC's status is
        # "None" after each unload from the toolhead too
        there = [st.get("load"), st.get("prep")]
        state = "loaded" if on else "ready" if True in there else \
            "empty" if False in there or raw in ("none", "empty") else \
            "ready" if raw else "unknown"
        by_unit.setdefault(unit_name, []).append(mmu.slot(
            unit_name, name, state, word=T("afc.lane", "lane"),
            material=st.get("material"),
            color=st.get("color"), spool_id=st.get("spool_id"),
            grams_left=st.get("weight"), active=on))
    return [mmu.unit(MMU_TYPE, u, u, "AFC", slots, word="lane")
            for u, slots in by_unit.items()]


def tool_spools(status: Status, objects: Sequence[str]
                ) -> List[Dict[str, Any]]:
    """For Not enough filament and Spool running low: the Spoolman spool
    behind each of the slicer's tools, as AFC has it now. A lane's map
    (T1, or several) is what it stands for, and its spool_id the spool on
    it (None: no spool chosen). Of a loaded lane's several tools, the one
    printing is its current_map. unit and slot are mmu_units' own. A tool
    two lanes claim is left out: which spool it prints from isn't
    known."""
    load = (status.get(OBJECT) or {}).get("current_load") or None
    out: Dict[int, Optional[Dict[str, Any]]] = {}
    for obj in lanes(objects):
        st = status.get(obj) or {}
        name, tools = short(obj), mapped(st.get("map"))
        now = str(st.get("current_map") or "").strip()
        try:
            sid: Optional[int] = int(st.get("spool_id"))
        except (TypeError, ValueError):
            sid = None
        for t in tools:
            m = re.fullmatch(r"T(\d+)", t)
            if not m:
                continue
            tool = int(m.group(1))
            if tool in out:
                out[tool] = None
                continue
            out[tool] = {
                "tool": tool, "spool_id": sid if sid and sid > 0 else None,
                "extruder": extruder(status, obj),
                "unit": str(st.get("unit") or "AFC").split(":")[0],
                "slot": name,
                "active": load is not None and load in (obj, name)
                and (now not in tools or t == now)}
    return [row for _tool, row in sorted(out.items()) if row]


# AFC's error texts (AFC-Klipper-Add-On, Dec 2026) in plain words: the
# failures a print can meet. Its diagrams (||==>--||) and HTML are left
# out; anything else is AFC's own text, tidied.
PLAIN = (
    (r"(?P<lane>\S+)? ?FAILED TO LOAD, CHECK FILAMENT AT TRIGGER",
     partial(T, "afc.error.not_loaded",
             "{lane}: the filament didn't load. Check it at the lane's"
             " trigger.")),
    (r"LOAD TRIGGER NOT TRIGGERED",
     partial(T, "afc.error.trigger",
             "The lane's load sensor didn't trigger. Check the filament.")),
    (r"did not trigger hub sensor",
     partial(T, "afc.error.hub_not_reached",
             "The filament didn't reach the hub. Check the filament path.")),
    (r"(?:failed to|did not) trigger pre extruder gear toolhead sensor",
     partial(T, "afc.error.toolhead_not_reached",
             "The filament didn't reach the toolhead sensor. Check the"
             " filament path.")),
    (r"Hub not clear when trying to load",
     partial(T, "afc.error.hub_not_clear",
             "The hub isn't clear, so it won't load. Check for broken"
             " filament in the hub.")),
    (r"Hub is not clearing|HUB NOT CLEARING",
     partial(T, "afc.error.hub_not_clearing",
             "The hub isn't clearing; filament may be stuck in it.")),
    (r"Failed to unload filament from toolhead",
     partial(T, "afc.error.unload_stuck",
             "Unloading failed: filament is stuck in the toolhead.")),
    (r"Buffer did not become compressed after (?P<n>\d+) short moves",
     partial(T, "afc.error.buffer",
             "The buffer didn't compress after {n} short moves. Check the"
             " filament at the toolhead.",
             "The buffer didn't compress after {n} short moves. Check the"
             " filament at the toolhead.")),
    (r"Buffer toolhead loaded check failed for (?P<lane>\S+?)\.",
     partial(T, "afc.error.unconfirmed",
             "{lane}: couldn't confirm it's loaded into the toolhead.")),
    (r"for lane (?P<lane>\S+) and runout lane is not setup",
     partial(T, "afc.error.no_backup",
             "{lane} ran out and has no backup lane set up.")),
    (r"Filament Sensor (?P<lane>\S+?): filament not detected",
     partial(T, "afc.error.no_filament",
             "{lane}: no filament detected.")),
    (r"Cannot load (?P<lane>\S+) load sensor is triggered",
     partial(T, "afc.error.already",
             "Can't load {lane}: its load sensor is already triggered.")),
    (r"Error occurred when trying to home to (?P<place>\S+?),",
     partial(T, "afc.error.homing",
             "Homing to {place} failed.")),
    (r"Toolhead runout detected by (?P<sensor>\S+) sensor in bypass",
     partial(T, "afc.error.bypass",
             "The toolhead ran out of filament ({sensor} sensor), in bypass"
             " mode.")),
    (r"Lane identified as loaded\s*but not identified as loaded in "
     r"extruder",
     partial(T, "afc.error.disagree",
             "A lane shows as loaded but the toolhead doesn't see it.")),
    (r"'?(?P<lane>\S+?)'? failed to reset to hub",
     partial(T, "afc.error.hub_reset",
             "{lane} couldn't go back to the hub.")),
    (r"AFC NOT FEEDING",
     partial(T, "afc.error.not_feeding",
             "AFC isn't feeding.")),
    # A BMCU run by AFC (its unit AFC_BMCU, 26 Dec 2026): each begins with
    # the lane's name
    (r"^(?P<lane>\S+) BMCU not connected",
     partial(T, "afc.error.bmcu.offline",
             "{lane}: the BMCU isn't connected. Check its USB cable and its"
             " power.")),
    (r"^(?P<lane>\S+) BMCU channel (?P<channel>\d+) buffer is not "
     r"calibrated",
     partial(T, "afc.error.bmcu.uncalibrated",
             "{lane}: the buffer of BMCU channel {channel} isn't calibrated."
             " Run AFC_BMCU_CALIBRATE_BUFFER.")),
    (r"^(?P<lane>\S+) no filament in BMCU channel (?P<channel>\d+)",
     partial(T, "afc.error.bmcu.empty",
             "{lane}: there is no filament in BMCU channel {channel}.")),
    (r"BMCU \S+: (?P<lane>\S+) does not get its filament to",
     partial(T, "afc.error.bmcu.jam",
             "{lane}: the filament isn't moving to the toolhead. It ran out,"
             " is held at the spool or is jammed in the BMCU. Free or replace"
             " it, then resume the print.")),
    (r"BMCU feed for (?P<lane>\S+) met resistance after",
     partial(T, "afc.error.bmcu.resistance",
             "{lane}: the filament met resistance before it reached the"
             " toolhead. Check the tube between the BMCU and the"
             " toolhead.")),
    (r"Filament did not reach the toolhead sensor after \S+ for "
     r"(?P<lane>\S+)",
     partial(T, "afc.error.bmcu.not_reached",
             "{lane}: the filament didn't reach the toolhead. Check the"
             " filament path.")),
    (r"is already occupied by (?P<lane>\S+) \(BMCU channel",
     partial(T, "afc.error.bmcu.occupied",
             "The filament of {lane} may still be in the tube to the"
             " toolhead. Unload {lane} first.")),
    (r"tip past the merger of (?P<lane>.+?), retract before loading",
     partial(T, "afc.error.bmcu.in_the_way",
             "The filament of {lane} is in the way. Pull it back first.")),
    (r"filament of (?P<lane>\S+) did not return to BMCU channel",
     partial(T, "afc.error.bmcu.no_return",
             "{lane}: the filament didn't come back to the BMCU. Check"
             " whether it is stuck in the tube.")),
    (r"filament of (?P<lane>\S+) is still detected at the toolhead sensor",
     partial(T, "afc.error.bmcu.stuck",
             "{lane}: unloading failed, the filament is still in the"
             " toolhead. Check the toolhead for a jam before you"
             " resume.")),
)
# The BMCU unit's other failures say themselves what is wrong: told in its
# own words. (Not every line that names it: a command typed wrong is no
# failure.)
OWN_WORDS = re.compile(
    r"\bBMCU (?:feed|channel|could not|pull-back|[^\s:]+:)"
    r"|^Lane \S+ (?:load|runout) handling failed")


def _tidy(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    lines = [ln.strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln and not re.fullmatch(r"[|=>\- ]+", ln)
             and not re.fullmatch(r"(?:TRG|LOAD|HUB|TOOL|\s)+\.?", ln)]
    return " ".join(lines).strip()


def plain_text(text: str) -> Optional[str]:
    """AFC's error text in plain words; None for a text that isn't
    AFC's."""
    if not text:
        return None
    flat = _tidy(text)
    for pattern, words in PLAIN:
        m = re.search(pattern, flat)
        if m:
            return words(**{k: v or T("afc.lane.start", "The lane")
                            for k, v in m.groupdict().items()})
    return flat if flat != text.strip() else None


def mmu_error(status: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """AFC's error message, for the Error notification, in or out of a
    print: only the failures PLAIN knows (a command typed wrong, "Cannot
    eject lane while printer is printing", isn't one)."""
    st = status.get(OBJECT) or {}
    msg = st.get("message")
    text = str((msg or {}).get("message") or "") if isinstance(msg, dict) \
        else str(msg or "")
    kind = str((msg or {}).get("type") or "") if isinstance(msg, dict) \
        else ""
    # (error_state with a warning in front: the error is behind it, and
    # console_error has it)
    if not text or not (kind == "error" or not kind and st.get("error_state")):
        return None
    return _error(text)


def console_error(response: str) -> Optional[Dict[str, Any]]:
    """An AFC failure from the console, where AFC writes each as "!! <its
    message>". Its status shows only its oldest message until that is
    cleared, so a later error isn't there. Same shape as mmu_error."""
    text = str(response or "").strip()
    return _error(text[3:].strip()) if text.startswith("!! ") else None


def _error(text: str) -> Optional[Dict[str, Any]]:
    flat = _tidy(text)
    if not any(re.search(p, flat) for p, _w in PLAIN) and \
            not OWN_WORDS.search(flat):
        return None
    return {"key": flat, "kind": "AFC", "code": "", "where": "",
            "details": text, "message": plain_text(text) or flat}

