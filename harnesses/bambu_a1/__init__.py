# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab A1 and A1 mini, on the Bambu connector (harnesses/bambu/).

The two differ only in size here; both have the AMS Lite (or a BMCU)
port, the camera on port 6000 (JPEG frames, about 1680x1080 on the A1
mini) and no chamber sensor. What this harness adds to the generic printer:
  - the model's name, from the serial number (the connector's
    "bambu_model <key>" object)
  - the camera picture
  - the printer's own time-left estimate (print.mc_remaining_time)
  - about 6 minutes of preparation before printing (heating, bed
    levelling, nozzle cleaning, the flow calibration), seen on an A1 mini
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from pushraker import extensions
from pushraker.printers import Printer

MODELS = {"bambu_model a1_mini": "Bambu Lab A1 mini",
          "bambu_model a1": "Bambu Lab A1"}


class BambuA1(Printer):
    name = "Bambu Lab A1"
    model_name = "Bambu Lab A1"
    klipper = False
    prep_minutes = 6
    # No touchscreen calibrations, toolhead map, power-loss record or
    # per-toolhead preprint flags pushraker reads (yet); coded warnings
    # do exist (HMS)
    rows_unavailable = ("calibration", "filament_change", "slot_empty",
                        "power_loss", "preprint_done")
    hidden_objects = tuple(MODELS)
    time_methods = {
        "bambu": ("Printer's estimate",
                  "The time left the printer itself shows (Bambu's "
                  "estimate, in whole minutes)")}
    time_default = "bambu"
    frame_note = ""
    # The connector's "bambu" object: what the printer reports itself
    status_fields = dict(Printer.status_fields, bambu=[
        "stg_cur", "print_error", "hms", "mc_remaining_time",
        "gcode_state", "stage", "ams", "vt_tray"])
    # What Bambu's own people call it
    mmu_word = "AMS"

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
        self._last_status: Dict[str, Any] = {}
        for obj, label in MODELS.items():
            if obj in self.objects:
                self.model_name = self.name = label

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)

    def model(self, hostname: str = "") -> str:
        return self.model_name

    def cameras(self) -> Dict[str, Dict[str, str]]:
        return {"Camera": {"snapshot": "printer:camera", "stream": ""}}

    def snapshot(self, name: str, ctx: Dict[str, Any]
                 ) -> Tuple[Optional[bytes], str]:
        bambu = extensions.module("bambu")
        if bambu is None or not self.remote_host:
            return None, "the Bambu connector isn't loaded"
        try:
            return bambu.snapshot(self.remote_host), ""
        except Exception as e:
            return None, f"the camera didn't answer ({e})"

    def mmu_units(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The AMS Lite (or a BMCU, which reports itself as one): mmu.ams,
        its slots numbered 1-4 as on the printer."""
        from pushraker import mmu
        b = status.get("bambu") or {}
        ams = b.get("ams") or {}
        try:
            now = int(ams.get("tray_now"))
        except (TypeError, ValueError):
            now = 255
        out = []
        for u in ams.get("ams") or []:
            try:
                uid = int(u.get("id"))
            except (TypeError, ValueError):
                continue
            name = "AMS Lite" if len(ams.get("ams") or []) == 1 \
                else f"AMS Lite {uid + 1}"
            slots = []
            for t in u.get("tray") or []:
                try:
                    tid = int(t.get("id"))
                except (TypeError, ValueError):
                    continue
                material = t.get("tray_type") or ""
                active = now == uid * 4 + tid
                try:
                    remain = float(t.get("remain"))
                    weight = float(t.get("tray_weight") or 0)
                except (TypeError, ValueError):
                    remain, weight = -1., 0.
                grams = remain / 100. * weight if 0 <= remain <= 100 and \
                    weight > 0 and t.get("tag_uid", "0" * 16).strip("0") \
                    else None
                slots.append(mmu.slot(
                    name, tid + 1,
                    "loaded" if active else "ready" if material else "empty",
                    material, str(t.get("tray_color") or "")[:6],
                    t.get("tray_sub_brands") or "", "", None, grams,
                    active))
            out.append(mmu.unit("ams", str(uid), name, "AMS Lite", slots))
        return out

    def fault_row(self, excep: Dict[str, Any]
                  ) -> Optional[Tuple[str, Dict[str, Any]]]:
        # AMS: "AMS Lite A Slot4 filament has run out and automatically
        # switched to the slot with the same filament"
        # (HMS_1200_2300_0003_0002: the slot is the attr's 0x0F00 + 1)
        code = str(excep.get("display") or "")
        if not (code.startswith("HMS_12") and code.endswith("_0003_0002")):
            return None
        try:
            n = ((int(excep.get("id") or 0) >> 8) & 0xF) + 1
        except (TypeError, ValueError):
            n = 0
        units = self.mmu_units(self._last_status)
        to = next((s for u in units for s in u["slots"] if s["active"]),
                  None)
        return "spool_switch", {
            "from": {"label": f"AMS Lite slot {n}" if n else "a slot"},
            "to": to or {"label": "the slot with the same filament"}}

    def pause_reason(self, status: Dict[str, Dict[str, Any]]
                     ) -> Optional[Tuple[str, str]]:
        b = status.get("bambu") or {}
        if b.get("gcode_state") not in ("PAUSE", "FAILED"):
            return None
        bp = _protocol()
        try:
            stg = int(b.get("stg_cur"))
        except (TypeError, ValueError):
            stg = -1
        if bp is not None and stg in bp.RUNOUT_STAGES:
            return "Filament ran out", "printer"
        for h in b.get("hms") or []:
            try:
                text = bp.hms_text(int(h["attr"]), int(h["code"])) \
                    if bp else ""
            except (KeyError, TypeError, ValueError):
                text = ""
            if text:
                return text, "hms"
        try:
            err = int(b.get("print_error") or 0)
        except (TypeError, ValueError):
            err = 0
        if err and bp is not None and err not in bp.CANCEL_ERRORS:
            return bp.error_text(err) or bp.error_code(err), "print_error"
        if bp is not None and stg in bp.PAUSE_STAGES:
            text = bp.STAGES.get(stg, "")
            return text.split(": ", 1)[-1].capitalize(), "printer"
        # Nothing went wrong: someone paused it (the screen, Bambu's app or
        # slicer); a pause the file asked for is told apart before this
        return "Paused on the printer or in Bambu's app", "user"

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        super().adjust_status(data, status)
        self._last_status = status
        b = status.get("bambu") or {}
        try:
            left = float(b.get("mc_remaining_time"))
        except (TypeError, ValueError):
            left = None
        st = (status.get("print_stats") or {}).get("state")
        self._left = left * 60. if left is not None and st in (
            "printing", "paused") else None

    def left_seconds(self, method: str, ctx: Dict[str, Any]
                     ) -> Optional[float]:
        if method == "bambu":
            return self._left
        return None


def _protocol() -> Any:
    """The connector's protocol module (texts, stages), or None."""
    import sys
    mod = extensions.module("bambu")
    return sys.modules.get(mod.__name__ + ".protocol") if mod else None


PRINTER = BambuA1
