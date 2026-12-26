# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What every Anycubic Kobra in LAN mode has, on this connector: the base
class of the Anycubic harnesses, and the printer pushraker uses for a
model that has none (FALLBACK). No Klipper that can be reached (macros,
console, Mainsail, HelixScreen); the ACE as mmu.ace; why it paused; the
printer's own time left; the camera (camera.py). What is particular to a
model is in its harness."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from pushraker.printers import Printer

from . import protocol
from .camera import CameraOff
from .client import CLIENTS
from .words import T, Words, words


class AnycubicPrinter(Printer):
    name = "Anycubic printer"
    model_name = "Anycubic printer"
    klipper = False
    # (its camera is known, and sends to one program at a time; no source
    # says that it has a web page. Nothing is asked that isn't in NOTICE.md)
    finds_cameras = False
    web_ports = ()
    error_index_url = "https://wiki.anycubic.com/en/error-codes"
    # Mute error codes: 11518
    fault_code_example = "11518"
    fault_code_pattern = r"1[0-9]{4}"
    rows_unavailable = ("calibration", "filament_change", "spool_switch",
                        "slot_empty", "power_loss", "warning",
                        # (its G-code can't be had: client.download)
                        "upcoming_pause",
                        "preprint_done", "filament_short", "filament_low",
                        # (no Klipper that says so)
                        "shutdown")
    hidden_objects = tuple(sorted(
        "anycubic_model " + k for k, _n in protocol.MODELS.values())) + (
        "anycubic_model unknown", "rtsp_camera", "ace_humidity",
        "anycubic_chamber")
    time_methods = Words(lambda: {
        "anycubic": (T("anycubic.time", "Printer's estimate"),
                     T("anycubic.time.tip", "The time left the printer "
                       "itself shows, in whole minutes"))})
    time_default = "anycubic"
    status_fields = dict(
        Printer.status_fields,
        anycubic=["state", "phase", "time_left", "code", "user_paused",
                  "units", "print_ids", "print_time_known"],
        ace_humidity=["units"])
    humidity_object = "ace_humidity"
    mmu_word = "ACE"
    # The light for pictures: set by the client (set_light). Which of its
    # lights a model's harness says, by the printer's own number (NOTICE.md):
    # 2 the chamber's, 3 the camera's. 0: none that is known
    light_by_client = True
    light_type = 0

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
        for key, label in protocol.MODELS.values():
            if "anycubic_model " + key in self.objects:
                self.model_name = self.name = label

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return "anycubic" in objects

    def light(self) -> str:
        # (in no object: it's asked for before a picture, and only then)
        return f"anycubic_light {self.light_type}" if self.light_type and \
            hasattr(Printer, "light_by_harness") else ""

    def model(self, hostname: str = "") -> str:
        # (a model that isn't known here: as the printer names itself)
        c = CLIENTS.get(self.remote_host or "")
        return c.model_name if c is not None and \
            self.model_name == AnycubicPrinter.model_name \
            else self.model_name

    def cameras(self) -> Dict[str, Dict[str, str]]:
        return {"Camera": {"snapshot": "printer:camera", "stream": ""}} \
            if "rtsp_camera" in self.objects else {}

    def snapshot(self, name: str, ctx: Dict[str, Any]
                 ) -> Tuple[Optional[bytes], str]:
        c = CLIENTS.get(self.remote_host or "")
        if c is None:
            return None, T("anycubic.camera.offline",
                           "not connected to printer")
        try:
            return c.snapshot(), ""
        except CameraOff as e:
            return None, words(e)
        except Exception as e:
            return None, T("anycubic.camera.no_answer",
                           "the camera didn't answer ({why})", why=words(e))

    def _name(self, u: Dict[str, Any], count: int) -> str:
        kind = protocol.ACE_MODELS.get(str(u.get("model") or ""), "ACE")
        return kind if count == 1 else f"{kind} {u['id'] + 1}"

    def mmu_units(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Each ACE, its slots numbered 1 to 4. Grams left: not known."""
        from pushraker import mmu
        units = (status.get("anycubic") or {}).get("units") or []
        out = []
        for u in units:
            name = self._name(u, len(units))
            slots = [mmu.slot(
                name, s["index"] + 1,
                "loaded" if s["index"] == u.get("loaded") else
                "ready" if s.get("material") else "empty",
                s.get("material"), s.get("color"),
                # (a tag's product number: only Anycubic's spools have one)
                "Anycubic" if s.get("sku") and s.get("material") else "",
                active=s["index"] == u.get("loaded"),
                word=T("anycubic.slot", "slot"))
                for s in u.get("slots") or []]
            out.append(dict(mmu.unit("ace", str(u["id"]), name, name, slots),
                            auto_refill=None if u.get("refill") is None
                            else u["refill"] == 1))
        return out

    def mmu_humidity(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        names = {u["id"]: u["name"] for u in self.mmu_units(status)}
        return [{"id": str(u["id"]), "name": names.get(str(u["id"]), "ACE"),
                 "humidity": u["percent"], "level": "", "damp": None,
                 "drying": u["drying"]}
                for u in (status.get("ace_humidity") or {}).get("units")
                or []]

    def pause_reason(self, status: Dict[str, Dict[str, Any]]
                     ) -> Optional[Tuple[str, str]]:
        a = status.get("anycubic") or {}
        code = a.get("code") or 0
        if code in protocol.RUNOUT_CODES:
            return T("anycubic.pause.runout", "Filament ran out"), "printer"
        why = (status.get("print_stats") or {}).get("message")
        if code and why:
            return str(why), "print_error"
        if a.get("user_paused"):
            return T("anycubic.pause.user", "Paused on the printer or in "
                     "Anycubic's slicer"), "user"
        return None

    def print_ids(self, status: Dict[str, Dict[str, Any]]
                  ) -> Dict[str, str]:
        return {k: str(v) for k, v in ((status.get("anycubic") or {}).get(
            "print_ids") or {}).items()}

    def print_time_known(self, status: Dict[str, Dict[str, Any]]) -> bool:
        return (status.get("anycubic") or {}).get(
            "print_time_known") is not False

    def fault_there(self, fault: Dict[str, Any],
                    status: Dict[str, Dict[str, Any]]) -> bool:
        return str((status.get("anycubic") or {}).get("code") or "") == \
            str(fault.get("code"))

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        super().adjust_status(data, status)
        self._left = protocol.num(
            (status.get("anycubic") or {}).get("time_left")) \
            if (status.get("print_stats") or {}).get("state") in (
                "printing", "paused") else None

    def left_seconds(self, method: str, ctx: Dict[str, Any]
                     ) -> Optional[float]:
        return self._left if method == "anycubic" else None


FALLBACK = AnycubicPrinter
