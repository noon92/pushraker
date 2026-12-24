# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""BMCU (an open-source AMS-style feeder) through BMCU-Klipper
(https://github.com/jarczakpawel/BMCU-Klipper): each BMCU and its channels
for notifications' texts (mmu.bmcu.<device>, pushraker.mmu).
Channels are numbered from 1 in anything a person reads.

BMCU-Klipper's `bmcu` object has `devices`: one per BMCU (name "bmcu0",
connected, ready, firmware, last_error), each with `channels`: channel
(0-3), virtual_tool (the printer's tool number it stands for, T4 and up
on a Snapmaker U1), endpoint (the toolhead it feeds, "u1_head0"),
material, color, vendor, spool_id, present (filament in it), loaded (fed
into the toolhead), state ("ready", "empty", ...), encoder_status.
Read only; nothing is sent to it."""

from __future__ import annotations

import re
from functools import partial
from typing import Any, Dict, List, Optional, Sequence

from pushraker import mmu

try:
    from pushraker.i18n import extension
    T = extension("bmcu")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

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


# BMCU-Klipper's errors in plain words, with what to do: every error it
# records (last_error's code) and the coded reasons inside a load or
# unload that failed, from its code (branch
# feature/direct-stop-webhook-20261130, the one with the U1's codes).
# Checked in order: the first whose pattern is in "code: details" wins.
# A tool change or auto feed that failed says why in these words too.
PLAIN = (
    (r"ENDPOINT_NOT_REACHED: \w+ after (?P<mm>[\d.]+) mm",
     partial(T, "bmcu.error.not_reached_mm",
             "{where}: the filament didn't reach the toolhead after {mm}"
             " mm. Check the tube, the spool and the filament tip.")),
    (r"ENDPOINT_NOT_REACHED",
     partial(T, "bmcu.error.not_reached",
             "{where}: the filament didn't reach the toolhead. Check the"
             " tube, the spool and the filament tip.")),
    (r"(?:BACKGROUND_)?PRESTAGE_FAILED: \w+ after (?P<mm>[\d.]+) mm",
     partial(T, "bmcu.error.prestage_mm",
             "{where}: couldn't bring the filament up to the toolhead"
             " before the tool change (stopped after {mm} mm).")),
    (r"PRESTAGE_NOT_CLEARED",
     partial(T, "bmcu.error.prestage_not_cleared",
             "{where}: unloading didn't clear the toolhead's filament"
             " sensor. Check for filament left in the toolhead or the tube.")),
    (r"(?:BACKGROUND_)?PRESTAGE_FAILED",
     partial(T, "bmcu.error.prestage",
             "{where}: couldn't bring the filament up to the toolhead"
             " before the tool change.")),
    (r"RESIDUAL_FILAMENT|ENTRY_SENSOR_NOT_CLEAR",
     partial(T, "bmcu.error.residual",
             "{where}: there's already filament at the toolhead's entry, so"
             " it won't load. Clear it first.")),
    (r"U1_TOOLHEAD_NOT_LOADED: Head (?P<head>\d+)",
     partial(T, "bmcu.error.not_loaded",
             "Toolhead {head}: the filament didn't seem to arrive at the"
             " toolhead.")),
    (r"TOOLHEAD_LOAD_FAILED",
     partial(T, "bmcu.error.sensor_after_load",
             "{where}: the toolhead's sensor didn't see filament after"
             " loading.")),
    (r"BITE_FAILED",
     partial(T, "bmcu.error.bite",
             "{where}: the toolhead's gears didn't grab the filament.")),
    (r"CAPTURE_FAILED|U1_LOAD_PRESSURE_NOT_READY",
     partial(T, "bmcu.error.capture",
             "{where}: couldn't confirm the filament reached the toolhead.")),
    (r"INCOMPLETE_LOAD_ROLLBACK_SHORT: (?P<mm>[\d.]+) mm of "
     r"(?P<of_mm>[\d.]+) mm",
     partial(T, "bmcu.error.load_rolled_back",
             "{where}: a load stopped part way and only {mm} of {of_mm} mm"
             " came back. Check for filament left in the tube.")),
    (r"CHANNEL_AUTOLOAD_FAILED",
     partial(T, "bmcu.error.autoload",
             "{where}: loading the filament you just put in failed.")),
    (r"encoder failed",
     partial(T, "bmcu.error.encoder",
             "{where}: the encoder saw no filament moving. Check that the"
             " filament is in the feeder and not tangled.")),
    (r"ENDPOINT_NOT_CLEARED",
     partial(T, "bmcu.error.not_cleared",
             "{where}: unloading didn't clear the toolhead's filament"
             " sensor. Check for filament left in the toolhead or the tube.")),
    (r"PARK_JAM",
     partial(T, "bmcu.error.jam",
             "{where}: the filament jammed while being pulled back; the"
             " motors stopped.")),
    (r"PARK_TIMEOUT|PARK_FAILED|UNLOAD_BUFFER_NOT_READY",
     partial(T, "bmcu.error.park",
             "{where}: pulling the filament back didn't finish.")),
    (r"CHANNEL_RETRACT_FAILED",
     partial(T, "bmcu.error.retract",
             "{where}: couldn't pull the filament back out of the channel.")),
    (r"HEAD_STATE_FAILED",
     partial(T, "bmcu.error.head_changed",
             "{where}: the toolhead changed while filament was being pulled"
             " back.")),
    (r"PRINT_END_(?:UNLOAD|BACKGROUND|CLEANUP)_FAILED",
     partial(T, "bmcu.error.end_unload",
             "Unloading at the end of the print failed. Check the channels"
             " in the BMCU panel.")),
    (r"U1_CANCEL_(?:UNLOAD|BACKGROUND)_FAILED",
     partial(T, "bmcu.error.cancel_unload",
             "Unloading after the cancel failed. Check the channels in the"
             " BMCU panel.")),
    (r"DEVICE_OFFLINE",
     partial(T, "bmcu.error.offline",
             "The BMCU went offline during an unload. Check the BMCU's USB"
             " cable.")),
    (r"T(?P<tool>\d+) cannot use native U1 Head (?P<head>\d+): owner is "
     r"bmcu",
     partial(T, "bmcu.error.native_bmcu",
             "T{tool} is set to print from the U1's own feeder on toolhead"
             " {head}, but the BMCU feeds toolhead {head}. Change the"
             " print's filament mapping, or confirm Empty for toolhead"
             " {head} in the BMCU panel.")),
    (r"T(?P<tool>\d+) cannot use native U1 Head (?P<head>\d+): owner is "
     r"(?P<owner>\w+)",
     partial(T, "bmcu.error.native_other",
             "T{tool} can't use the U1's own feeder on toolhead {head}"
             " right now ({owner}).")),
    (r"T(?P<tool>\d+) native U1 Head (?P<head>\d+) endpoint is "
     r"unavailable",
     partial(T, "bmcu.error.native_missing",
             "T{tool}: toolhead {head} isn't available to the print.")),
    (r"U1_ENTRY_SENSOR_MISMATCH",
     partial(T, "bmcu.error.sensor_mismatch",
             "{where}: the toolhead's filament sensor disagrees with the"
             " BMCU about whether filament is there.")),
    (r"U1_ENTRY_SENSOR_(?:STATE_)?UNAVAILABLE|filament sensor (?:is|"
     r"became) unavailable",
     partial(T, "bmcu.error.sensor_silent",
             "{where}: the toolhead's filament sensor isn't answering.")),
    (r"U1_ENTRY_SENSOR_REQUIRED",
     partial(T, "bmcu.error.sensor_required",
             "The toolhead's entry sensor isn't set up in BMCU-Klipper.")),
    (r"ROUTE_UNCERTAIN: Power was lost",
     partial(T, "bmcu.error.power_lost",
             "{where}: power was lost or a load stopped part way, so the"
             " BMCU doesn't know whether this channel is loaded. Confirm"
             " Empty or Loaded in the BMCU panel.")),
    (r"route is UNCERTAIN|UNCERTAIN BMCU route|ROUTE_UNCERTAIN",
     partial(T, "bmcu.error.uncertain",
             "{where}: the BMCU doesn't know whether this channel is"
             " loaded. Confirm Empty or Loaded in the BMCU panel.")),
    (r"ROUTE_RECONCILE_REQUIRED",
     partial(T, "bmcu.error.uncertain_some",
             "The BMCU doesn't know whether some channels are loaded."
             " Confirm Empty or Loaded for each in the BMCU panel.")),
    (r"ROUTE_RECOVERY_FAILED",
     partial(T, "bmcu.error.recovery",
             "{where}: recovering the channel failed. Confirm Empty or"
             " Loaded in the BMCU panel.")),
    (r"ENDPOINT_MULTIPLE_CHANNELS",
     partial(T, "bmcu.error.two_channels",
             "More than one channel is routed to the same toolhead. Fix it"
             " in the BMCU panel.")),
    (r"LOADED_CHANNEL_UNROUTED",
     partial(T, "bmcu.error.unrouted",
             "{where} is loaded but not assigned to a toolhead.")),
    (r"LOADED_CHANNEL_UNMAPPED",
     partial(T, "bmcu.error.unmapped",
             "{where} is loaded but has no tool assigned. Assign one in the"
             " BMCU panel before resuming.")),
    (r"TAIL_CHANNEL_UNROUTED",
     partial(T, "bmcu.error.tail_unrouted",
             "{where}: a leftover piece of filament is still in the tube,"
             " and its toolhead is no longer assigned.")),
    (r"TAIL_REINSERT_CONFLICT",
     partial(T, "bmcu.error.tail_conflict",
             "{where}: new filament went in before the old piece was"
             " cleared from the tube.")),
    (r"U1_PATH_OCCUPIED",
     partial(T, "bmcu.error.occupied",
             "{where}: filament was found in its path before the BMCU took"
             " it over. Clear it.")),
    (r"U1_NATIVE_RESTORE_BLOCKED",
     partial(T, "bmcu.error.restore",
             "{where}: the U1's own feeder can't take it back until its"
             " path is confirmed empty.")),
    (r"U1_PERSISTENT_HOLD",
     partial(T, "bmcu.error.hold",
             "{where}: the U1's own feeder stays off until you confirm"
             " Empty in the BMCU panel.")),
    (r"serial EOF",
     partial(T, "bmcu.error.serial",
             "Lost the connection to the BMCU; feeding is held until it's"
             " back. Check the BMCU's USB cable.")),
    (r"U1_FEEDER_SAFETY_HOLD: (?:BMCU path safety hold: )?(?P<why>.+)",
     partial(T, "bmcu.error.feeding_held",
             "{where}: feeding is held ({why}).")),
    (r"U1_FEEDER_LEASE_FAILED",
     partial(T, "bmcu.error.lease",
             "{where}: the BMCU couldn't take over the U1's feeder.")),
    (r"FILAMENT_RUNOUT: no compatible automatic replacement",
     partial(T, "bmcu.error.runout_no_backup",
             "{where} ran out and no backup spool is ready. Put filament"
             " into the same channel and press Resume.")),
    (r"FILAMENT_RUNOUT",
     partial(T, "bmcu.error.runout",
             "{where} ran out; the print is paused.")),
    (r"AUTO_REFILL_(?:FAILED|PAUSE_FAILED|RESUME_FAILED)|"
     r"U1_MIXED_AUTO_REFILL_FAILED",
     partial(T, "bmcu.error.refill",
             "{where}: switching to the backup spool failed.")),
    (r"MANUAL_REFILL_LOAD_FAILED",
     partial(T, "bmcu.error.manual_refill",
             "{where}: loading the refilled channel on Resume failed.")),
    (r"MANUAL_REFILL_PAUSE_FAILED",
     partial(T, "bmcu.error.manual_pause",
             "{where}: couldn't pause for the refill.")),
    (r"CROSS_REFILL_RECOVERY_REQUIRED",
     partial(T, "bmcu.error.cross_refill",
             "A refill from another toolhead stopped part way. Tool changes"
             " are blocked until it's recovered in the BMCU panel.")),
    (r"DEVICE_RESET",
     partial(T, "bmcu.error.reset",
             "The BMCU restarted during a load. Check the channels in the"
             " BMCU panel before printing.")),
    (r"DEVICE_FAULT",
     partial(T, "bmcu.error.fault",
             "The BMCU reported a hardware fault (its controller or"
             " memory). Turn it off and on.")),
    (r"CALIBRATION_FAILED",
     partial(T, "bmcu.error.calibration",
             "{where}: automatic calibration failed.")),
    (r"FOLLOW_NOT_RESUMED",
     partial(T, "bmcu.error.follow",
             "{where}: feeding didn't restart after the recovery.")),
    (r"SIDECAR_IPC_UNAVAILABLE",
     partial(T, "bmcu.error.sidecar",
             "Lost contact with BMCU-Klipper's helper process.")),
    (r"STATUS_RECONCILIATION_FAILED",
     partial(T, "bmcu.error.status",
             "BMCU-Klipper couldn't make sense of the BMCU's status.")),
    (r"PRINT_STARTED_DURING_FIRMWARE_ACCESS",
     partial(T, "bmcu.error.firmware",
             "A print started while the BMCU's firmware was being updated.")),
)

# BMCU-Klipper's own problems: nothing to fix by hand; one wording
INTERNAL = re.compile(
    r"_HOOK_UNAVAILABLE|U1_NATIVE_FEEDER_RESTORE_FAILED|"
    r"U1_METADATA_REPAIR_FAILED|DEFERRED_TASK_|PRINT_STOP_FOLLOW_FAILED|"
    r"U1_MAP_|U1_PRINT_TRANSACTION_INVALID|"
    r"SNAPMAKER_BACKGROUND_CLEANUP_FAILED|U1_PREEXTRUDE_PERSIST_FAILED|"
    r"PULLBACK_METER_INVALID|U1_ARRIVAL_BOUNDARY_INVALID|"
    r"U1_TOOLHEAD_PROOF_GEOMETRY_INVALID|"
    r"U1_TOOLHEAD_RECOVERY_EVIDENCE_MISSING")

# Stopped by a cancel: not sent
CANCELLED = re.compile(
    r"PULLBACK_CANCELLED|UNLOAD_BUFFER_CANCELLED|U1_BACKGROUND_WAIT_CANCELLED")

# What failed, and what failed with why
_CHANGE = (partial(T, "bmcu.change.failed", "Tool change failed."),
           partial(T, "bmcu.change.failed_why", "Tool change failed: {why}"))
TOOL_CHANGE = {
    "SNAPMAKER_TOOL_CHANGE_FAILED": _CHANGE,
    "GENERIC_TOOL_CHANGE_FAILED": _CHANGE,
    "SNAPMAKER_AUTO_FEED_FAILED": (
        partial(T, "bmcu.load.failed", "Loading the toolhead failed."),
        partial(T, "bmcu.load.failed_why",
                "Loading the toolhead failed: {why}"))}


def plain(code: str, details: str, where: str) -> str:
    """BMCU-Klipper's error in plain words, or its own text."""
    if code in TOOL_CHANGE:
        why = plain("", details, where) if details else ""
        failed, failed_why = TOOL_CHANGE[code]
        return failed_why(why=why) if why else failed()
    text = f"{code}: {details}" if code else details
    for pattern, words in PLAIN:
        m = re.search(pattern, text)
        if m:
            return words(**m.groupdict(), where=where)
    if INTERNAL.search(text):
        return T("bmcu.internal", "BMCU-Klipper had an internal problem "
                 "({code}): {details}. Download diagnostics has its logs.",
                 code=code or T("bmcu.internal.error", "error"),
                 details=details)
    return f"{where}: {details or code}"


def plain_text(text: str) -> Optional[str]:
    """BMCU-Klipper's words for a text it raised on the printer's screen
    without recording it (a print refused at its start); None for a text
    that isn't one of its own."""
    if not text:
        return None
    where = _where({}, text)
    for pattern, words in PLAIN:
        m = re.search(pattern, text)
        if m:
            return words(**m.groupdict(), where=where)
    return None


def _where(e: Dict[str, Any], details: str) -> str:
    """bmcu0 channel 3; Toolhead 2 when it names a toolhead and no
    channel; BMCU."""
    dev = str(e.get("device") or "")
    ch = e.get("channel")
    if dev and isinstance(ch, int) and 0 <= ch < 0xff:
        return T("bmcu.where.channel", "{device} channel {number}",
                 device=dev, number=ch + 1)
    m = re.search(r"\b(bmcu\d+) Channel (\d+)", details)
    if m:
        return T("bmcu.where.channel", "{device} channel {number}",
                 device=m.group(1), number=m.group(2))
    m = re.search(r"\bu1_head(\d+)\b", str(e.get("endpoint") or "") + " " +
                  details)
    if m:
        return T("bmcu.where.toolhead", "Toolhead {number}",
                 number=int(m.group(1)) + 1)
    return dev or "BMCU"


def mmu_error(status: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """BMCU-Klipper's last error, for the Error notification: {key (the
    same error, the same key), kind, code, where, details (BMCU-Klipper's
    own text, the same as the fault it raises on the screen), message (in
    plain words)}; None without one, or for one a cancel caused."""
    e = (status.get(OBJECT) or {}).get("last_error")
    if not isinstance(e, dict) or not e.get("code"):
        return None
    code = str(e["code"])
    details = str(e.get("details") or "")
    if CANCELLED.search(f"{code}: {details}"):
        return None
    where = _where(e, details)
    key = "|".join(str(e.get(k) or "") for k in
                   ("code", "device", "channel", "phase", "details"))
    return {"key": key, "kind": "BMCU", "code": code, "where": where,
            "details": details, "message": plain(code, details, where)}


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
    return mmu.slot(unit_name, number, state,
                    word=T("bmcu.channel", "channel"),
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

