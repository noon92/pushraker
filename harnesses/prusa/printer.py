# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What every Prusa printer has, on this connector: the base class of the
Prusa harnesses, and the printer pushraker uses when none of them fits
(FALLBACK). No Klipper, no camera and no layers; the time left and the time
to the next pause are the printer's. What is particular to a model goes in a
harness of that model."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from pushraker.printers import Printer

from .protocol import MODELS
from .words import T, Words


class PrusaPrinter(Printer):
    name = "Prusa printer"
    model_name = "Prusa printer"
    klipper = False
    # (PrusaLink has no camera, lib/WUI/link_content/prusa_link_api_v1.cpp;
    # the Live Camera button can open an address the owner types)
    finds_cameras = False
    # (its page is known, web_page: nothing is asked that isn't in NOTICE.md)
    web_ports = ()
    # What PrusaLink doesn't say: layers, calibrations (BUSY, as anything
    # else), loads and unloads, an MMU's slots, spools. A power cut is told
    # by the pause or the warning after it, not from a record. No Klipper to
    # shut down
    rows_unavailable = ("calibration", "filament_change", "spool_switch",
                        "slot_empty", "power_loss", "preprint_done",
                        "layer_started", "first_layer", "filament_short",
                        "filament_low", "shutdown")
    hidden_objects = tuple("prusa_model " + k for k in dict.fromkeys(
        k for k, _n in MODELS.values())) + ("prusa_model unknown",)
    status_fields = dict(Printer.status_fields, prusa=[
        "state", "time_left", "filament_change_in", "why", "print_ids",
        "web"])
    time_default = "prusa"
    time_methods = Words(lambda: {
        "prusa": (T("prusa.time", "Printer's estimate"),
                  T("prusa.time.tip", "The time left the printer itself "
                    "shows."))})
    # Upcoming pause goes by time, not by layers: pause_ahead()
    pause_by_time = True
    web_page_name = "PrusaLink"

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
        self.web_page = "http://{host}/"
        for key, label in MODELS.values():
            if "prusa_model " + key in self.objects:
                self.model_name = self.name = label

    @classmethod
    def matches(cls, objects: Any) -> bool:
        """Any Prusa printer on this connector."""
        return "prusa" in objects

    def model(self, hostname: str = "") -> str:
        return self.model_name

    def pause_reason(self, status: Dict[str, Dict[str, Any]]
                     ) -> Optional[Tuple[str, str]]:
        """PAUSED is all the printer says, whoever paused it: only that it
        was restarted just before is known."""
        if (status.get("prusa") or {}).get("why") == "restart":
            return T("prusa.pause.restart", "The printer was restarted "
                     "during the print (a power cut, for example)"), \
                "printer"
        return None

    def pause_ahead(self, status: Dict[str, Dict[str, Any]]
                    ) -> Optional[float]:
        v = (status.get("prusa") or {}).get("filament_change_in")
        return None if v is None else float(v)

    def print_ids(self, status: Dict[str, Dict[str, Any]]
                  ) -> Dict[str, str]:
        ids = (status.get("prusa") or {}).get("print_ids") or {}
        return {str(k): str(v) for k, v in ids.items()}

    def fault_there(self, fault: Dict[str, Any],
                    status: Dict[str, Dict[str, Any]]) -> bool:
        return (status.get("prusa") or {}).get("state") in (
            "ATTENTION", "ERROR")

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        super().adjust_status(data, status)
        prusa = status.get("prusa") or {}
        self.web_page = str(prusa.get("web") or "") or self.web_page
        left = prusa.get("time_left")
        self._left = None if left is None else float(left)

    def left_seconds(self, method: str, ctx: Dict[str, Any]
                     ) -> Optional[float]:
        return self._left if method == "prusa" else None


FALLBACK = PrusaPrinter
