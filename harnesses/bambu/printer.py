# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What every Bambu Lab printer has, on this connector: the base class of
the Bambu harnesses (harnesses/bambu_a1/...), and the printer pushraker
uses for a Bambu model that has no harness yet (FALLBACK). No Klipper
(macros, console, Mainsail, HelixScreen), the AMS as mmu.ams ("AMS" on the
page), why it paused, an AMS spool taken over as Switched to backup spool,
the printer's own time left, the camera (port 6000, or RTSP on 322
through the FFmpeg plugin, as the printer reports it). What's particular
to a model (its name, its nozzles' names, whether it has a real chamber
sensor) is in that model's harness."""

from __future__ import annotations

import re
from functools import partial
from typing import Any, Dict, List, Optional, Tuple

from pushraker.printers import Printer

from . import protocol, spools
from .client import CLIENTS
from .words import T, Words, words

# Why a print is paused, by the printer's stage (protocol.PAUSE_STAGES)
# The stage of a pause somebody made (ha-bambulab: paused_user)
USER_STAGE = 16
PAUSES = {
    17: partial(T, "bambu.pause.cover", "Front cover falling"),
    20: partial(T, "bambu.pause.nozzle_temp",
                "Nozzle temperature malfunction"),
    21: partial(T, "bambu.pause.bed_temp", "Heatbed temperature malfunction"),
    23: partial(T, "bambu.pause.step", "Skipped step"),
    26: partial(T, "bambu.pause.ams", "Ams lost"),
    27: partial(T, "bambu.pause.fan", "Heatbreak fan speed low"),
    28: partial(T, "bambu.pause.chamber",
                "Chamber temperature control error"),
    protocol.GCODE_STAGE: partial(T, "bambu.pause.gcode",
                                  "Paused by g-code"),
    32: partial(T, "bambu.pause.covered",
                "Nozzle filament covered detected"),
    33: partial(T, "bambu.pause.cutter", "Cutter error"),
    34: partial(T, "bambu.pause.first_layer", "First layer error"),
    35: partial(T, "bambu.pause.clog", "Nozzle clog"),
}


# An AMS spool that ran out, another taken over: the module (07 an AMS, 12 an
# AMS Lite, 18 an AMS HT), its unit, the slot
SWITCHED = re.compile(r"HMS_(07|12|18)0([0-7])_2([0-3])00_0003_0002")


class AmsDryer:
    """An AMS that dries filament (AMS 2 Pro, AMS HT), as pushraker.dryers
    has a dryer: one chamber, and only when it is done. (How damp it is:
    AMS humidity high, for every AMS; its faults are the printer's.)"""
    rows = ("dryer_done",)

    def __init__(self, printer: "BambuPrinter", uid: int) -> None:
        self.printer, self.id = printer, str(uid)
        self.object = spools.dryer_object(uid)
        self.fields = ["minutes", "temperature", "humidity"]
        self.name = printer.ams_name

    def view(self, status: Dict[str, Any]) -> Dict[str, Any]:
        # (named as everywhere else: "AMS 2", "AMS HT")
        self.name = next((u["name"] for u in self.printer.mmu_units(status)
                          if u["id"] == self.id), self.name)
        return status.get(self.object) or {}

    def chambers(self, st: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        if st.get("minutes") is None:
            return {}
        return {"": {"drying": st["minutes"] > 0, "paused": False,
                     "minutes": st["minutes"],
                     "temperature": st.get("temperature"),
                     "humidity": st.get("humidity"), "faults": []}}

    def connected(self, st: Dict[str, Any]) -> Optional[bool]:
        return None

    def error(self, st: Dict[str, Any]) -> str:
        return ""


class BambuPrinter(Printer):
    name = "Bambu Lab printer"
    model_name = "Bambu Lab printer"
    klipper = False
    web_ports = ()          # (it has no web page to look for)
    # No touchscreen calibrations, toolhead map, power-loss record or
    # per-toolhead preprint flags pushraker reads (yet); coded warnings
    # do exist (HMS). No Klipper to shut down: what stops it is an error
    # The HMS code list; a fault with an HMS code links its own page
    error_index_url = "https://wiki.bambulab.com/en/hms/home"

    def error_page(self, code: str) -> str:
        return protocol.wiki_url(code) if code.startswith("HMS_") else ""

    # Mute error codes: an HMS code (16 digits, as HMS_0300_0100_0001_0007
    # or 0300-0100-0001-0007) or a print error's (8: 0300_400C)
    fault_code_example = "HMS_0300_0100_0001_0007"
    fault_code_pattern = r"[0-9A-F]{16}|[0-9A-F]{8}"

    # Bambu Handy as the UI link (Fill in), and a new printer's default:
    # opens the app on Android (its home screen) and iPhone (which asks
    # first, then Handy says the link is unsupported: Handy's, not ours)
    app_urls = (
        {"menu": "Bambu Handy", "button": "Handy app",
         "url": "bambulab://bbl/home", "default": True},)
    rows_unavailable = ("filament_change", "slot_empty",
                        "power_loss", "preprint_done", "shutdown")
    # Calibrations from the printer's menu (Settings › Calibration), as the
    # client reports them in machine_state_manager (protocol.CAL_STAGES)
    calibrations = Words(lambda: {
        1: T("bambu.cal.bed", "Bed levelling"),
        2: T("bambu.cal.vibration", "Vibration compensation"),
        3: T("bambu.cal.motor", "Motor noise calibration")})
    msm_idle = 0
    msm_abnormal = 7
    # The calibrations a print begins with (protocol.preprint): the printer
    # announces them a few seconds after the print began
    preprint_follow = True

    def preprint_ahead(self, status: Dict[str, Dict[str, Any]]
                       ) -> List[str]:
        words = {
            "bed": T("bambu.cal.bed", "Bed levelling"),
            "vibration": T("bambu.cal.vibration", "Vibration compensation"),
            "motor": T("bambu.cal.motor", "Motor noise calibration"),
            "flow": T("bambu.cal.flow", "Flow dynamics calibration"),
            "nozzle_offset": T("bambu.cal.nozzle_offset",
                               "Nozzle offset calibration")}
        return [words[x] for x in (status.get("bambu") or {}).get(
            "preprint") or [] if x in words]
    # (the chamber temperature too: only a harness whose model has a
    # real chamber sensor shows it)
    hidden_objects = tuple(sorted({"bambu_model " + k for k, _n in
                                   list(protocol.MODELS.values())
                                   + list(protocol.PRODUCTS.values())})) \
        + ("bambu_model unknown", "rtsp_camera", "ams_humidity",
           protocol.CHAMBER_OBJECT) + protocol.LIGHTS_OBJECTS \
        + tuple(spools.dryer_object(n) for n in spools.DRYERS)
    # Who paused it, by the print_error that says only that
    # (protocol.PAUSE_ERRORS): "user", or "file" for a pause in the file
    pause_errors = {0x03008001: "user", 0x03008013: "file"}
    # The model (protocol.MODELS), for its own error texts
    family = ""
    # What its AMS is called on this model
    ams_name = "AMS"
    time_methods = Words(lambda: {
        "bambu": (T("bambu.time", "Printer's estimate"),
                  T("bambu.time.tip", "The time left the printer itself "
                    "shows (Bambu's estimate, in whole minutes)"))})
    time_default = "bambu"
    frame_note = ""
    # The connector's "bambu" object: what the printer reports itself
    status_fields = dict(Printer.status_fields, bambu=[
        "stg_cur", "print_error", "hms", "mc_remaining_time",
        "gcode_state", "stage", "ams", "vt_tray", "home_flag", "pause_hms",
        "cfg", "slot_now", "job_slots", "print_ids", "print_time_known",
        "preprint"],
        ams_humidity=["units"])
    humidity_object = "ams_humidity"
    # What Bambu's own people call it
    mmu_word = "AMS"

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
        self._last_status: Dict[str, Any] = {}
        for key, label in protocol.MODELS.values():
            if "bambu_model " + key in self.objects:
                self.model_name = self.name = label
                self.family = key
        for key, label in protocol.PRODUCTS.values():
            if "bambu_model " + key in self.objects:
                self.model_name = self.name = label
                self.family = key

    @classmethod
    def matches(cls, objects: Any) -> bool:
        """Any Bambu printer (the connector's object): for a model with no
        harness of its own."""
        return "bambu" in objects

    # The light for pictures: set by the client (client.set_light). Which
    # the model has (protocol.LIGHTS), its harness says
    light_by_client = True
    light_nodes: Tuple[str, ...] = ()

    def light(self) -> str:
        # (a Pushraker from before it could be asked of the client: none)
        if not hasattr(Printer, "light_by_client"):
            return ""
        # (one that doesn't report its second light: the first)
        return next((o for o in (
            protocol.lights_object(self.light_nodes[:n])
            for n in range(len(self.light_nodes), 0, -1))
            if o in self.objects), "")

    def model(self, hostname: str = "") -> str:
        return self.model_name

    def cameras(self) -> Dict[str, Dict[str, str]]:
        return {"Camera": {"snapshot": "printer:camera", "stream": ""}}

    def snapshot(self, name: str, ctx: Dict[str, Any]
                 ) -> Tuple[Optional[bytes], str]:
        c = CLIENTS.get(self.remote_host or "")
        if c is None:
            return None, T("bambu.camera.offline", "not connected to printer")
        try:
            return c.snapshot(), ""
        except protocol.CameraOff as e:
            return None, words(e)
        except Exception as e:
            return None, T("bambu.camera.no_answer",
                           "the camera didn't answer ({why})", why=words(e))

    def mmu_units(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The AMS Lite (or a BMCU, which reports itself as one): mmu.ams,
        its slots numbered 1-4 as on the printer."""
        from pushraker import mmu
        b = status.get("bambu") or {}
        ams = b.get("ams") or {}
        now = spools.in_use(b)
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
            # An AMS HT: one spool, its unit 128 to 135
            ht = 128 <= uid <= 135
            kind, n = ("AMS HT", uid - 127) if ht else \
                (self.ams_name, uid + 1)
            name = kind if len(ams.get("ams") or []) == 1 else f"{kind} {n}"
            slots = []
            for t in u.get("tray") or []:
                try:
                    tid = int(t.get("id"))
                except (TypeError, ValueError):
                    continue
                slots.append(self._slot(mmu, name, tid + 1, t,
                                        now == (uid, 0 if ht else tid)))
            out.append(dict(mmu.unit("ams", str(uid), name, kind,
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
            t.get("tray_sub_brands") or "", "", None, grams, active,
            word=T("bambu.slot", "slot"))

    def mmu_humidity(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Each AMS that measures it (spools.humidity). Without a
        percentage it is the level's letter: C and up is damp (Bambu Lab's
        wiki: "relatively humid"), as 40 % is for Bambu Studio."""
        names = {u["id"]: u["name"] for u in self.mmu_units(status)}
        return [{"id": u["id"], "name": names.get(u["id"], self.ams_name),
                 "humidity": u["percent"], "level": u["level"],
                 "damp": u["level"] in ("C", "D", "E")
                 if u["level"] else None,
                 "drying": u["drying"]}
                for u in (status.get("ams_humidity") or {}).get("units")
                or []]

    def own_dryers(self) -> List[Any]:
        return [AmsDryer(self, n) for n in spools.DRYERS
                if spools.dryer_object(n) in self.objects]

    def own_spools(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        """What the AMS says is left on its spools (spools.py)."""
        info = (status.get("print_stats") or {}).get("info") or {}
        try:
            printing = int(info.get("current_layer") or 0) >= 1
        except (TypeError, ValueError):
            printing = False
        two = getattr(self, "two_nozzles", False) or \
            "extruder1" in self.objects
        return spools.rows(status.get("bambu") or {}, 2 if two else 1,
                           printing)

    def spool_notes(self, status: Dict[str, Any]) -> Dict[str, str]:
        if not ((status.get("bambu") or {}).get("ams") or {}).get("ams"):
            return {}
        return {
            "mmu_humid.tip": T(
                "bambu.humid.tip",
                "An AMS that shows a letter and no percentage: from "
                "level C (A is dry, E is damp). The AMS Lite doesn't "
                "measure humidity."),
            "filament_short": T("bambu.spool.short",
                                "Bambu Lab spools, in an AMS that measures "
                                "accurately"),
            "filament_short.tip": T(
                "bambu.spool.short.tip",
                "Only for Bambu Lab's own spools, which the AMS knows by "
                "their tag. An AMS that reports its amounts as a rough "
                "estimate can't be compared with what a print needs: "
                "nothing is sent for it."),
            "filament_low": T("bambu.spool.low",
                              "Bambu Lab spools in the AMS"),
            "filament_low.tip": T(
                "bambu.spool.low.tip",
                "Only for Bambu Lab's own spools, which the AMS knows by "
                "their tag. Update remaining capacity must be on in the AMS "
                "settings, in Bambu Studio or Bambu Handy. The amounts are "
                "the AMS's estimate.")}

    def fault_row(self, excep: Dict[str, Any]
                  ) -> Optional[Tuple[str, Dict[str, Any]]]:
        # AMS: "AMS Lite A Slot4 filament has run out and automatically
        # switched to the slot with the same filament"
        # (HMS_1200_2300_0003_0002)
        m = SWITCHED.fullmatch(str(excep.get("display") or ""))
        if not m:
            return None
        ht, uid, n = m[1] == "18", int(m[2]), int(m[3]) + 1
        units = self.mmu_units(self._last_status)
        name = next((u["name"] for u in units
                     if u["id"] == str(uid + 128 if ht else uid)),
                    "AMS HT" if ht else self.ams_name)
        to = next((s for u in units for s in u["slots"] if s["active"]),
                  None)
        return "spool_switch", {
            "from": {"label": f"{name} {T('bambu.slot', 'slot')} {n}"},
            "to": to or {"label": T("bambu.slot.same", "the slot with the "
                                    "same filament")}}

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
            return T("bambu.pause.runout", "Filament ran out"), "printer"
        try:
            err = int(b.get("print_error") or 0)
        except (TypeError, ValueError):
            err = 0
        if err and err not in bp.NO_FAULT:
            return bp.error_text(err, self.family) or bp.error_code(err), \
                "print_error"
        who = self.pause_errors.get(err)
        if stg == bp.GCODE_STAGE or (
                who == "file" and stg not in bp.PAUSE_STAGES):
            return PAUSES[bp.GCODE_STAGE](), "file"
        if stg in bp.PAUSE_STAGES:
            return PAUSES[stg](), "printer"
        # (only what came with the pause: an AMS can say for days that its
        # humidity sensor failed)
        for h in (b.get("pause_hms") or []) if who != "user" else []:
            try:
                text = bp.hms_text(int(h["attr"]), int(h["code"]),
                                   self.family)
            except (KeyError, TypeError, ValueError):
                text = ""
            if text:
                return text, "hms"
        # Someone paused it (the screen, Bambu's app or slicer); a pause the
        # file asked for is told apart before this. In any other stage the
        # printer doesn't say why (an A1 mini, for a moment, as filament is
        # loaded again after a failed load)
        if stg == USER_STAGE or who == "user":
            return T("bambu.pause.user",
                     "Paused on the printer or in Bambu's app"), "user"
        return None

    def print_ids(self, status: Dict[str, Dict[str, Any]]
                  ) -> Dict[str, str]:
        ids = dict((status.get("bambu") or {}).get("print_ids") or {})
        # (the same start can be said of two prints: only a later one says
        # something)
        start = ids.pop("gcode_start_time", None)
        ids.pop("name", None)
        try:
            ids["start"] = str(float(start))
        except (TypeError, ValueError):
            pass
        return ids

    def print_time_known(self, status: Dict[str, Dict[str, Any]]) -> bool:
        return (status.get("bambu") or {}).get(
            "print_time_known") is not False

    def fault_there(self, fault: Dict[str, Any],
                    status: Dict[str, Dict[str, Any]]) -> bool:
        b, code, now = status.get("bambu") or {}, fault.get("code"), set()
        for h in b.get("hms") or []:
            try:
                now.add(protocol.hms_code(int(h["attr"]), int(h["code"])))
            except (KeyError, TypeError, ValueError):
                pass
        try:
            err = int(b.get("print_error") or 0)
        except (TypeError, ValueError):
            err = 0
        if err:
            now.add(protocol.error_code(err))
        return code in now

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
