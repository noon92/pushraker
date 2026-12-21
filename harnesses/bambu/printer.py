# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What every Bambu Lab printer has, on this connector: the base class of
the Bambu harnesses (harnesses/bambu_a1/...), and the printer pushraker
uses for a Bambu model that has no harness yet (FALLBACK). No Klipper
(macros, console, Mainsail, HelixScreen), the AMS as mmu.ams ("AMS" on the
page), why it paused, an AMS spool taken over as Switched to backup spool,
the printer's own time left, the camera (the A1/P1's on port 6000, the
X1/H2/P2's RTSP on 322 through the FFmpeg plugin), two nozzles named as Bambu names
them, the chamber's temperature."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from pushraker.printers import Printer

from . import protocol
from .client import CLIENTS


class BambuPrinter(Printer):
    name = "Bambu Lab printer"
    model_name = "Bambu Lab printer"
    klipper = False
    # No touchscreen calibrations, toolhead map, power-loss record or
    # per-toolhead preprint flags pushraker reads (yet); coded warnings
    # do exist (HMS)
    # The HMS code list; a fault with an HMS code links its own page
    error_index_url = "https://wiki.bambulab.com/en/hms/home"

    def error_page(self, code: str) -> str:
        return protocol.wiki_url(code) if code.startswith("HMS_") else ""

    # Bambu Handy as the UI link (Fill in), and a new printer's default:
    # opens the app on Android (its home screen) and iPhone (which asks
    # first, then Handy says the link is unsupported: Handy's, not ours)
    app_urls = (
        {"menu": "Bambu Handy", "button": "Handy app",
         "url": "bambulab://bbl/home", "default": True},)
    rows_unavailable = ("filament_change", "slot_empty",
                        "power_loss", "preprint_done")
    # Calibrations from the printer's menu (Settings › Calibration), as the
    # client reports them in machine_state_manager (protocol.CAL_STAGES)
    calibrations = {1: "Bed levelling", 2: "Vibration compensation",
                    3: "Motor noise calibration"}
    msm_idle = 0
    msm_abnormal = 7
    hidden_objects = tuple(sorted({"bambu_model " + k for k, _n in
                                   list(protocol.MODELS.values())
                                   + list(protocol.PRODUCTS.values())})) \
        + ("bambu_model unknown", "rtsp_camera")
    # What its AMS is called on this model
    ams_name = "AMS"
    time_methods = {
        "bambu": ("Printer's estimate",
                  "The time left the printer itself shows (Bambu's "
                  "estimate, in whole minutes)")}
    time_default = "bambu"
    frame_note = ""
    # The connector's "bambu" object: what the printer reports itself
    status_fields = dict(Printer.status_fields, bambu=[
        "stg_cur", "print_error", "hms", "mc_remaining_time",
        "gcode_state", "stage", "ams", "vt_tray", "home_flag"])
    # What Bambu's own people call it
    mmu_word = "AMS"

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
        self._last_status: Dict[str, Any] = {}
        for key, label in protocol.MODELS.values():
            if "bambu_model " + key in self.objects:
                self.model_name = self.name = label
        for key, label in protocol.PRODUCTS.values():
            if "bambu_model " + key in self.objects:
                self.model_name = self.name = label
                # Two nozzles: named as Bambu names them (nozzle 0 is the
                # right one)
                if key in protocol.DUAL_NOZZLE:
                    self.toolhead_labels = protocol.NOZZLE_LABELS
        # The chamber's temperature, where the printer reports one
        if protocol.CHAMBER_OBJECT in self.objects:
            self.chamber_sensor = protocol.CHAMBER_OBJECT

    @classmethod
    def matches(cls, objects: Any) -> bool:
        """Any Bambu printer (the connector's object): for a model with no
        harness of its own."""
        return "bambu" in objects

    def model(self, hostname: str = "") -> str:
        return self.model_name

    def cameras(self) -> Dict[str, Dict[str, str]]:
        return {"Camera": {"snapshot": "printer:camera", "stream": ""}}

    def snapshot(self, name: str, ctx: Dict[str, Any]
                 ) -> Tuple[Optional[bytes], str]:
        c = CLIENTS.get(self.remote_host or "")
        if c is None:
            return None, "not connected to printer"
        try:
            return c.snapshot(), ""
        except Exception as e:
            if str(e) in (protocol.LIVEVIEW_OFF, protocol.NO_FFMPEG):
                return None, str(e)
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
        try:
            # The printer's "AMS auto refill" setting (home_flag bit 10)
            refill = bool(int(b.get("home_flag")) & 0x400)
        except (TypeError, ValueError):
            refill = None
        out = []
        for u in ams.get("ams") or []:
            try:
                uid = int(u.get("id"))
            except (TypeError, ValueError):
                continue
            name = self.ams_name if len(ams.get("ams") or []) == 1 \
                else f"{self.ams_name} {uid + 1}"
            slots = []
            for t in u.get("tray") or []:
                try:
                    tid = int(t.get("id"))
                except (TypeError, ValueError):
                    continue
                slots.append(self._slot(mmu, name, tid + 1, t,
                                        now == uid * 4 + tid))
            out.append(dict(mmu.unit("ams", str(uid), name, self.ams_name,
                                     slots), auto_refill=refill))
        # The spool on the printer's own holder: printer.external_spool
        return out

    @staticmethod
    def _slot(mmu: Any, unit_name: str, number: int, t: Dict[str, Any],
              active: bool) -> Dict[str, Any]:
        """One tray. Grams left only for Bambu's own (RFID) spools: the
        printer says 100% for any other."""
        material = t.get("tray_type") or ""
        try:
            remain = float(t.get("remain"))
            weight = float(t.get("tray_weight") or 0)
        except (TypeError, ValueError):
            remain, weight = -1., 0.
        grams = remain / 100. * weight if 0 <= remain <= 100 and \
            weight > 0 and str(t.get("tag_uid") or "").strip("0") else None
        return mmu.slot(
            unit_name, number,
            "loaded" if active else "ready" if material else "empty",
            material, str(t.get("tray_color") or "")[:6],
            t.get("tray_sub_brands") or "", "", None, grams, active)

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
            "from": {"label": f"{self.ams_name} slot {n}" if n else "a slot"},
            "to": to or {"label": "the slot with the same filament"}}

    def pause_reason(self, status: Dict[str, Dict[str, Any]]
                     ) -> Optional[Tuple[str, str]]:
        b = status.get("bambu") or {}
        if b.get("gcode_state") not in ("PAUSE", "FAILED"):
            return None
        bp = protocol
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


FALLBACK = BambuPrinter
