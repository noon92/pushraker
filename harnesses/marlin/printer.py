# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What every Marlin printer has, on this connector: the base class of the
Marlin harnesses (harnesses/marlin_generic/), and the printer pushraker
uses when none of them is there (FALLBACK). No Klipper (macros, console,
Mainsail, HelixScreen), why it paused, OctoPrint's time left and its web
page. What is particular to a model goes in a harness of that model."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from pushraker.printers import Printer

from . import lines
from .words import T, Words


class MarlinPrinter(Printer):
    name = "Marlin printer"
    model_name = "Marlin printer"
    klipper = False
    # (Marlin has no touchscreen calibrations, toolhead map or coded
    # warnings that anybody can read; its power-loss recovery asks on the
    # printer's own screen and isn't announced;
    # nothing says which spool is in it: Spoolman goes through Moonraker;
    # it has no Klipper that could shut down: what stops it is an error)
    rows_unavailable = ("calibration", "filament_change", "spool_switch",
                        "slot_empty", "power_loss", "warning",
                        "preprint_done", "filament_short", "filament_low",
                        "shutdown")
    hidden_objects = ()
    status_fields = dict(Printer.status_fields, marlin=[
        "why", "time_left", "print_ids", "print_time_known", "firmware",
        "machine", "web"])
    time_default = "octoprint"
    time_methods = Words(lambda: {
        "octoprint": (T("marlin.time", "OctoPrint's estimate"),
                      T("marlin.time.tip", "The time left OctoPrint itself "
                        "shows. While OctoPrint has none, the slicer's "
                        "estimate for the whole print, less the time so "
                        "far. For a print from the printer's own SD card, "
                        "by how far the print is."))})
    # OctoPrint is this printer's web page
    web_page_name = "OctoPrint"

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
        self.web_page = ""      # (OctoPrint's address: adjust_status)

    @classmethod
    def matches(cls, objects: Any) -> bool:
        """Any Marlin printer (the connector's object)."""
        return "marlin" in objects

    def pause_reason(self, status: Dict[str, Dict[str, Any]]
                     ) -> Optional[Tuple[str, str]]:
        said = (status.get("marlin") or {}).get("why")
        return lines.reason((str(said[0]), str(said[1]))) if said else None

    def print_ids(self, status: Dict[str, Dict[str, Any]]
                  ) -> Dict[str, str]:
        ids = (status.get("marlin") or {}).get("print_ids") or {}
        return {str(k): str(v) for k, v in ids.items()}

    def print_time_known(self, status: Dict[str, Dict[str, Any]]) -> bool:
        return (status.get("marlin") or {}).get(
            "print_time_known") is not False

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        super().adjust_status(data, status)
        marlin = status.get("marlin") or {}
        self.web_page = str(marlin.get("web") or "")
        # As its maker named it in the firmware (M115's MACHINE_TYPE)
        self.model_name = str(marlin.get("machine") or "") or \
            type(self).model_name
        left = marlin.get("time_left")
        self._left = None if left is None else float(left)

    def left_seconds(self, method: str, ctx: Dict[str, Any]
                     ) -> Optional[float]:
        if method != "octoprint":
            return None
        if self._left is not None:
            return self._left
        est, done = ctx.get("estimated") or 0., ctx.get(
            "print_duration") or 0.
        if est > 0.:
            return est - done if est > done else None
        # (a print from the SD card: by how far it is, once that says
        # something)
        share = ctx.get("progress") or 0.
        return done / share - done if share >= .05 and done >= 60. else None


FALLBACK = MarlinPrinter
