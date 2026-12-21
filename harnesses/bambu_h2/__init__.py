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

from typing import Any

from pushraker import extensions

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
NOZZLE_LABELS = ("Right nozzle", "Left nozzle")


class BambuH2(BambuPrinter):
    name = "Bambu Lab H2D / H2S"
    model_name = "Bambu Lab H2D"
    ams_name = "AMS"
    # Its chamber sensor (the connector's chamber object), shown in the
    # values
    chamber_sensor = _protocol.CHAMBER_OBJECT
    hidden_objects = tuple(o for o in BambuPrinter.hidden_objects
                           if o != _protocol.CHAMBER_OBJECT)

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        for marker, label in MODELS.items():
            if marker in self.objects:
                self.model_name = self.name = label
        # Named when the model has two nozzles, or the printer reports a
        # second one (a model of this family not checked yet)
        if any(m in self.objects for m in TWO_NOZZLES) \
                or "extruder1" in self.objects:
            self.toolhead_labels = NOZZLE_LABELS

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = BambuH2
