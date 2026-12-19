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


# BMCU-Klipper's errors in plain words, with what to do: every error it
# records (last_error's code) and the coded reasons inside a load or
# unload that failed, from its code (branch
# feature/direct-stop-webhook-20261130, the one with the U1's codes).
# Checked in order: the first whose pattern is in "code: details" wins.
# A tool change or auto feed that failed says why in these words too.
CHECK = " Check the channels in the BMCU panel."
CONFIRM = " Confirm Empty or Loaded in the BMCU panel."
PLAIN = (
    # Loading and tool changes
    (r"ENDPOINT_NOT_REACHED: \w+ after ([\d.]+) mm",
     "{where}: the filament didn't reach the toolhead after {0} mm. Check"
     " the tube, the spool and the filament tip."),
    (r"ENDPOINT_NOT_REACHED",
     "{where}: the filament didn't reach the toolhead. Check the tube, the"
     " spool and the filament tip."),
    (r"(?:BACKGROUND_)?PRESTAGE_FAILED: \w+ after ([\d.]+) mm",
     "{where}: couldn't bring the filament up to the toolhead before the"
     " tool change (stopped after {0} mm)."),
    (r"PRESTAGE_NOT_CLEARED",
     "{where}: unloading didn't clear the toolhead's filament sensor. Check"
     " for filament left in the toolhead or the tube."),
    (r"(?:BACKGROUND_)?PRESTAGE_FAILED",
     "{where}: couldn't bring the filament up to the toolhead before the"
     " tool change."),
    (r"RESIDUAL_FILAMENT|ENTRY_SENSOR_NOT_CLEAR",
     "{where}: there's already filament at the toolhead's entry, so it"
     " won't load. Clear it first."),
    (r"U1_TOOLHEAD_NOT_LOADED: Head (\d+)",
     "Toolhead {0}: the filament didn't seem to arrive at the toolhead."),
    (r"TOOLHEAD_LOAD_FAILED",
     "{where}: the toolhead's sensor didn't see filament after loading."),
    (r"BITE_FAILED",
     "{where}: the toolhead's gears didn't grab the filament."),
    (r"CAPTURE_FAILED|U1_LOAD_PRESSURE_NOT_READY",
     "{where}: couldn't confirm the filament reached the toolhead."),
    (r"INCOMPLETE_LOAD_ROLLBACK_SHORT: ([\d.]+) mm of ([\d.]+) mm",
     "{where}: a load stopped part way and only {0} of {1} mm came back."
     " Check for filament left in the tube."),
    (r"CHANNEL_AUTOLOAD_FAILED",
     "{where}: loading the filament you just put in failed."),
    (r"encoder failed",
     "{where}: the encoder saw no filament moving. Check that the filament"
     " is in the feeder and not tangled."),
    # Unloading
    (r"ENDPOINT_NOT_CLEARED",
     "{where}: unloading didn't clear the toolhead's filament sensor. Check"
     " for filament left in the toolhead or the tube."),
    (r"PARK_JAM",
     "{where}: the filament jammed while being pulled back; the motors"
     " stopped."),
    (r"PARK_TIMEOUT|PARK_FAILED|UNLOAD_BUFFER_NOT_READY",
     "{where}: pulling the filament back didn't finish."),
    (r"CHANNEL_RETRACT_FAILED",
     "{where}: couldn't pull the filament back out of the channel."),
    (r"HEAD_STATE_FAILED",
     "{where}: the toolhead changed while filament was being pulled back."),
    (r"PRINT_END_(?:UNLOAD|BACKGROUND|CLEANUP)_FAILED",
     "Unloading at the end of the print failed." + CHECK),
    (r"U1_CANCEL_(?:UNLOAD|BACKGROUND)_FAILED",
     "Unloading after the cancel failed." + CHECK),
    (r"DEVICE_OFFLINE",
     "The BMCU went offline during an unload. Check the BMCU's USB"
     " cable."),
    # A print's tools against what feeds each toolhead
    (r"T(\d+) cannot use native U1 Head (\d+): owner is bmcu",
     "T{0} is set to print from the U1's own feeder on toolhead {1}, but"
     " the BMCU feeds toolhead {1}. Change the print's filament mapping, or"
     " confirm Empty for toolhead {1} in the BMCU panel."),
    (r"T(\d+) cannot use native U1 Head (\d+): owner is (\w+)",
     "T{0} can't use the U1's own feeder on toolhead {1} right now"
     " ({2})."),
    (r"T(\d+) native U1 Head (\d+) endpoint is unavailable",
     "T{0}: toolhead {1} isn't available to the print."),
    # Toolhead sensors
    (r"U1_ENTRY_SENSOR_MISMATCH",
     "{where}: the toolhead's filament sensor disagrees with the BMCU about"
     " whether filament is there."),
    (r"U1_ENTRY_SENSOR_(?:STATE_)?UNAVAILABLE|filament sensor (?:is|became)"
     r" unavailable",
     "{where}: the toolhead's filament sensor isn't answering."),
    (r"U1_ENTRY_SENSOR_REQUIRED",
     "The toolhead's entry sensor isn't set up in BMCU-Klipper."),
    # Which channel feeds which toolhead
    (r"ROUTE_UNCERTAIN: Power was lost",
     "{where}: power was lost or a load stopped part way, so the BMCU"
     " doesn't know whether this channel is loaded." + CONFIRM),
    (r"route is UNCERTAIN|UNCERTAIN BMCU route|ROUTE_UNCERTAIN",
     "{where}: the BMCU doesn't know whether this channel is loaded."
     + CONFIRM),
    (r"ROUTE_RECONCILE_REQUIRED",
     "The BMCU doesn't know whether some channels are loaded. Confirm"
     " Empty or Loaded for each in the BMCU panel."),
    (r"ROUTE_RECOVERY_FAILED",
     "{where}: recovering the channel failed." + CONFIRM),
    (r"ENDPOINT_MULTIPLE_CHANNELS",
     "More than one channel is routed to the same toolhead. Fix it in the"
     " BMCU panel."),
    (r"LOADED_CHANNEL_UNROUTED",
     "{where} is loaded but not assigned to a toolhead."),
    (r"LOADED_CHANNEL_UNMAPPED",
     "{where} is loaded but has no tool assigned. Assign one in the BMCU"
     " panel before resuming."),
    (r"TAIL_CHANNEL_UNROUTED",
     "{where}: a leftover piece of filament is still in the tube, and its"
     " toolhead is no longer assigned."),
    (r"TAIL_REINSERT_CONFLICT",
     "{where}: new filament went in before the old piece was cleared from"
     " the tube."),
    (r"U1_PATH_OCCUPIED",
     "{where}: filament was found in its path before the BMCU took it"
     " over. Clear it."),
    (r"U1_NATIVE_RESTORE_BLOCKED",
     "{where}: the U1's own feeder can't take it back until its path is"
     " confirmed empty."),
    (r"U1_PERSISTENT_HOLD",
     "{where}: the U1's own feeder stays off until you confirm Empty in the"
     " BMCU panel."),
    (r"serial EOF",
     "Lost the connection to the BMCU; feeding is held until it's back."
     " Check the BMCU's USB cable."),
    (r"U1_FEEDER_SAFETY_HOLD: (?:BMCU path safety hold: )?(.+)",
     "{where}: feeding is held ({0})."),
    (r"U1_FEEDER_LEASE_FAILED",
     "{where}: the BMCU couldn't take over the U1's feeder."),
    # Runout and backup spools
    (r"FILAMENT_RUNOUT: no compatible automatic replacement",
     "{where} ran out and no backup spool is ready. Put filament into the"
     " same channel and press Resume."),
    (r"FILAMENT_RUNOUT",
     "{where} ran out; the print is paused."),
    (r"AUTO_REFILL_(?:FAILED|PAUSE_FAILED|RESUME_FAILED)|"
     r"U1_MIXED_AUTO_REFILL_FAILED",
     "{where}: switching to the backup spool failed."),
    (r"MANUAL_REFILL_LOAD_FAILED",
     "{where}: loading the refilled channel on Resume failed."),
    (r"MANUAL_REFILL_PAUSE_FAILED",
     "{where}: couldn't pause for the refill."),
    (r"CROSS_REFILL_RECOVERY_REQUIRED",
     "A refill from another toolhead stopped part way. Tool changes are"
     " blocked until it's recovered in the BMCU panel."),
    # The BMCU itself
    (r"DEVICE_RESET",
     "The BMCU restarted during a load." + CHECK[:-1] +
     " before printing."),
    (r"DEVICE_FAULT",
     "The BMCU reported a hardware fault (its controller or memory). Turn"
     " it off and on."),
    (r"CALIBRATION_FAILED",
     "{where}: automatic calibration failed."),
    (r"FOLLOW_NOT_RESUMED",
     "{where}: feeding didn't restart after the recovery."),
    (r"SIDECAR_IPC_UNAVAILABLE",
     "Lost contact with BMCU-Klipper's helper process."),
    (r"STATUS_RECONCILIATION_FAILED",
     "BMCU-Klipper couldn't make sense of the BMCU's status."),
    (r"PRINT_STARTED_DURING_FIRMWARE_ACCESS",
     "A print started while the BMCU's firmware was being updated."),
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

TOOL_CHANGE = {"SNAPMAKER_TOOL_CHANGE_FAILED": "Tool change failed",
               "GENERIC_TOOL_CHANGE_FAILED": "Tool change failed",
               "SNAPMAKER_AUTO_FEED_FAILED": "Loading the toolhead failed"}


def plain(code: str, details: str, where: str) -> str:
    """BMCU-Klipper's error in plain words, or its own text."""
    if code in TOOL_CHANGE:
        why = plain("", details, where) if details else ""
        return f"{TOOL_CHANGE[code]}: {why}" if why else \
            f"{TOOL_CHANGE[code]}."
    text = f"{code}: {details}" if code else details
    for pattern, words in PLAIN:
        m = re.search(pattern, text)
        if m:
            return words.format(*m.groups(), where=where)
    if INTERNAL.search(text):
        return (f"BMCU-Klipper had an internal problem ({code or 'error'}):"
                f" {details}. Download diagnostics has its logs.")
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
            return words.format(*m.groups(), where=where)
    return None


def _where(e: Dict[str, Any], details: str) -> str:
    """bmcu0 channel 3; Toolhead 2 when it names a toolhead and no
    channel; BMCU."""
    dev = str(e.get("device") or "")
    ch = e.get("channel")
    if dev and isinstance(ch, int) and 0 <= ch < 0xff:
        return f"{dev} channel {ch + 1}"
    m = re.search(r"\b(bmcu\d+) Channel (\d+)", details)
    if m:
        return f"{m.group(1)} channel {m.group(2)}"
    m = re.search(r"\bu1_head(\d+)\b", str(e.get("endpoint") or "") + " " +
                  details)
    if m:
        return f"Toolhead {int(m.group(1)) + 1}"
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

