# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab X2D, on the Bambu connector (harnesses/bambu/, whose
BambuPrinter has what every Bambu printer has).

Experimental: built from an X2D's reports (Dec 2026), not yet tested with
notifications. Two nozzles on one toolhead: nozzle 0 is the right one,
nozzle 1 the left (checked on an X2D), named as Bambu names them. A
chamber sensor (the device report's ctc); the camera sends RTSP only (the
FFmpeg plugin reads it, with LAN Mode Liveview on). Its filament track
switch isn't read yet.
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

MODELS = {"bambu_model x2d": "Bambu Lab X2D"}
EXPERIMENTAL = tuple(MODELS)
# Two nozzles on one toolhead: nozzle 0 is the right one, nozzle 1 the
# left, named as Bambu names them
TWO_NOZZLES = {"bambu_model x2d"}
NOZZLE_LABELS = ("Right nozzle", "Left nozzle")


class BambuX2D(BambuPrinter):
    name = "Bambu Lab X2D"
    model_name = "Bambu Lab X2D"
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


PRINTER = BambuX2D
