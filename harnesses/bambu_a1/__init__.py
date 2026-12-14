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

from typing import Any, Dict, Optional, Tuple

from pushraker import extensions
from pushraker.printers import Printer

MODELS = {"bambu_model a1_mini": "Bambu Lab A1 mini",
          "bambu_model a1": "Bambu Lab A1"}


class BambuA1(Printer):
    name = "Bambu Lab A1"
    model_name = "Bambu Lab A1"
    prep_minutes = 6
    # No touchscreen calibrations, toolhead map, power-loss record or
    # per-toolhead preprint flags pushraker reads (yet); coded warnings
    # do exist (HMS)
    rows_unavailable = ("calibration", "filament_change", "spool_switch",
                        "slot_empty", "power_loss", "preprint_done")
    hidden_objects = tuple(MODELS)
    time_methods = {
        "bambu": ("Printer's estimate",
                  "The time left the printer itself shows (Bambu's "
                  "estimate, in whole minutes)")}
    time_default = "bambu"
    frame_note = ""

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        self._left: Optional[float] = None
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

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        super().adjust_status(data, status)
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


PRINTER = BambuA1
