# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab H2D, H2D Pro, H2S and H2C, on the Bambu connector
(harnesses/bambu/, whose BambuPrinter has what every Bambu printer has).

Experimental: built from an H2D's reports (Dec 2026), not yet tested with
notifications. The H2D and H2D Pro have two nozzles on one toolhead:
nozzle 0 is the right one, nozzle 1 the left (checked on an H2D), named
as Bambu names them. A chamber sensor (the device report's ctc); the
camera sends RTSP only (the FFmpeg plugin reads it, with LAN Mode
Liveview on).
"""

from __future__ import annotations

import re
from typing import Any

from pushraker import extensions

try:
    from pushraker.i18n import extension
    T = extension("bambu_h2")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

_conn = extensions.module("bambu")
if _conn is None:
    raise ImportError("the Bambu connector isn't installed")
import importlib  # noqa: E402
BambuPrinter = importlib.import_module(_conn.__name__ + ".printer").BambuPrinter
_protocol = importlib.import_module(_conn.__name__ + ".protocol")

MODELS = {"bambu_model h2d": "Bambu Lab H2D",
          "bambu_model h2d_pro": "Bambu Lab H2D Pro",
          "bambu_model h2s": "Bambu Lab H2S",
          "bambu_model h2c": "Bambu Lab H2C"}
EXPERIMENTAL = tuple(MODELS)
# Two nozzles on one toolhead: nozzle 0 is the right one, nozzle 1 the
# left, named as Bambu names them
TWO_NOZZLES = {"bambu_model h2d", "bambu_model h2d_pro"}


class NozzleLabels:
    """toolhead_labels, looked up each time: in the language Pushraker is
    in then. None for a printer with one nozzle."""

    def __get__(self, obj: Any, owner: Any = None) -> Any:
        return (T("bambu_h2.nozzle.right", "Right nozzle"),
                T("bambu_h2.nozzle.left", "Left nozzle")) \
            if getattr(obj, "two_nozzles", False) else ()


class BambuH2(BambuPrinter):
    name = "Bambu Lab H2D / H2S"
    model_name = "Bambu Lab H2D"
    ams_name = "AMS"
    # Its lights for pictures: the two the H2 series has in
    # github.com/greghesp/ha-bambulab (CHAMBER_LIGHT_2). The heatbed's is
    # left out: the printer doesn't say whether it is on
    light_nodes = ("chamber_light", "chamber_light2")
    toolhead_labels = NozzleLabels()
    # Its chamber sensor (the connector's chamber object), shown in the
    # values
    chamber_sensor = _protocol.CHAMBER_OBJECT
    hidden_objects = tuple(o for o in BambuPrinter.hidden_objects
                           if o != _protocol.CHAMBER_OBJECT)
    # The maker's page about maintenance (Maintenance due's button)
    # The H2D Pro: the H2 series' list of guides
    maintenance_urls = {
        "Bambu Lab H2D":
            "https://wiki.bambulab.com/en/h2/maintenance/period-maintenance",
        "Bambu Lab H2D Pro":
            "https://wiki.bambulab.com/en/h2/maintenance",
        "Bambu Lab H2S":
            "https://wiki.bambulab.com/en/h2s/maintenance/period-maintenance",
        "Bambu Lab H2C":
            "https://wiki.bambulab.com/en/h2c/maintenance/period-maintenance",
    }

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        for marker, label in MODELS.items():
            if marker in self.objects:
                self.model_name = self.name = label
        # On an H2S this code's text is the file's pause (Bambuddy, from
        # Bambu Studio's texts), on the others somebody's
        if "bambu_model h2s" in self.objects:
            self.pause_errors = {**getattr(BambuPrinter, "pause_errors", {}),
                                 0x03008001: "file"}
        # Named when the model has two nozzles, or the printer reports a
        # second one (a model of this family not checked yet)
        if any(m in self.objects for m in TWO_NOZZLES) \
                or "extruder1" in self.objects:
            self.two_nozzles = True

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = BambuH2
