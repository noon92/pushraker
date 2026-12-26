# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What every Elegoo printer on this connector has: the base class of its
harnesses (harnesses/elegoo_centauri/, elegoo_centauri2/), and the printer
pushraker uses for a model without one (FALLBACK). No Klipper (macros,
console, Mainsail, HelixScreen), why it paused, the printer's own time left,
the camera, the Canvas. What is particular to a model goes in its harness."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from pushraker.printers import Printer

from . import codes
from .base import CHAMBER, CLIENTS, LIGHT, MODELS
from .camera import CameraOff
from .words import T, Words, words


class ElegooPrinter(Printer):
    name = "Elegoo printer"
    model_name = "Elegoo printer"
    klipper = False
    # (its camera is known, and has very few places: on a Centauri Carbon 2
    # it is on 8080, where a camera server would be looked for)
    finds_cameras = False
    # (which model has a web page is known, and nothing is asked that isn't
    # in NOTICE.md)
    web_ports = ()
    # (its own calibrations, loads and unloads, and the question after a
    # power cut aren't told apart yet: nobody recorded them. A pause in the
    # file can't be announced: the printer doesn't give the file away while
    # it prints. It says of no spool how much is left on it. No Klipper to
    # shut down)
    rows_unavailable = ("calibration", "filament_change", "spool_switch",
                        "slot_empty", "power_loss", "preprint_done",
                        "upcoming_pause", "filament_short", "filament_low",
                        "shutdown")
    hidden_objects = tuple("elegoo_model " + k for k, _n in
                           MODELS.values()) + (
        "elegoo_model unknown", "elegoo_canvas", CHAMBER, LIGHT)
    # The light for pictures: set by the client (set_light). That a model has
    # one, its harness says: picture_light = LIGHT
    light_by_client = True
    status_fields = dict(
        Printer.status_fields,
        elegoo=["reason", "faults", "failed", "time_left", "print_ids",
                "print_time_known", "state", "codes"],
        elegoo_canvas=["units", "unit", "tray", "auto_refill"])
    time_default = "elegoo"
    time_methods = Words(lambda: {
        "elegoo": (T("elegoo.time", "Printer's estimate"),
                   T("elegoo.time.tip", "The time left the printer itself "
                     "shows."))})
    mmu_word = "Canvas"
    error_index_url = codes.WIKI_CC

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
        for key, label in MODELS.values():
            if "elegoo_model " + key in self.objects:
                self.model_name = self.name = label

    @classmethod
    def matches(cls, objects: Any) -> bool:
        """Any Elegoo printer on this connector."""
        return "elegoo" in objects

    def model(self, hostname: str = "") -> str:
        return self.model_name

    def cameras(self) -> Dict[str, Dict[str, str]]:
        return {"Camera": {"snapshot": "printer:camera", "stream": ""}}

    def snapshot(self, name: str, ctx: Dict[str, Any]
                 ) -> Tuple[Optional[bytes], str]:
        c = CLIENTS.get(self.remote_host or "")
        if c is None:
            return None, T("elegoo.camera.offline",
                           "not connected to printer")
        try:
            return c.snapshot(), ""
        except CameraOff as e:
            return None, words(e)
        except Exception as e:
            return None, T("elegoo.camera.failed",
                           "the camera didn't answer ({why})", why=words(e))

    def mmu_units(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The Canvas: mmu.canvas, its trays numbered from 1."""
        from pushraker import mmu
        c = status.get("elegoo_canvas") or {}
        units = c.get("units") or []
        out = []
        for u in units:
            name = "Canvas" if len(units) == 1 else f"Canvas {u['id'] + 1}"
            slots = []
            for t in u.get("trays") or []:
                active = c.get("unit") == u["id"] and c.get("tray") == t["id"]
                there = bool(t.get("there"))
                slots.append(mmu.slot(
                    name, t["id"] + 1, "loaded" if active and there else
                    "ready" if there else "empty",
                    t.get("material") if there else "",
                    t.get("color") if there else "",
                    t.get("brand") if there else "",
                    t.get("name") if there else "", None, None,
                    active and there, word=T("elegoo.slot", "slot")))
            out.append(dict(mmu.unit("canvas", str(u["id"]), name, "Canvas",
                                     slots),
                            auto_refill=c.get("auto_refill")))
        return out

    def pause_reason(self, status: Dict[str, Dict[str, Any]]
                     ) -> Optional[Tuple[str, str]]:
        e = status.get("elegoo") or {}
        reason = codes.numbers(e.get("reason") or 0)
        faults = codes.numbers(e.get("faults") or [])
        if any(n in codes.RUNOUT_REASONS for n in reason) or any(
                n in codes.RUNOUT_CODES for n in faults):
            return codes.runout(), "printer"
        for n in faults:
            said = codes.error_text(n)
            return said or T("elegoo.pause.code", "Error {code}",
                             code=n), "printer"
        if reason and reason[0]:
            return codes.reason_text(reason[0]), "printer"
        if e.get("failed"):
            return T("elegoo.pause.failed",
                     "The printer stopped because of an error"), "printer"
        return None

    def print_ids(self, status: Dict[str, Dict[str, Any]]
                  ) -> Dict[str, str]:
        ids = (status.get("elegoo") or {}).get("print_ids") or {}
        return {str(k): str(v) for k, v in ids.items()}

    def print_time_known(self, status: Dict[str, Dict[str, Any]]) -> bool:
        return (status.get("elegoo") or {}).get(
            "print_time_known") is not False

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        super().adjust_status(data, status)
        left = (status.get("elegoo") or {}).get("time_left")
        self._left = None if left is None else float(left)

    def left_seconds(self, method: str, ctx: Dict[str, Any]
                     ) -> Optional[float]:
        return self._left if method == "elegoo" else None


FALLBACK = ElegooPrinter
