# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab X1, X1 Carbon and X1E, on the Bambu connector
(harnesses/bambu/, whose BambuPrinter has what every Bambu printer has).

Experimental: not yet tested on one. One nozzle; the camera sends RTSP
only (the FFmpeg plugin reads it, with LAN Mode Liveview on); a real
chamber sensor, which these models report as chamber_temper (the
connector's chamber object).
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

MODELS = {"bambu_model x1": "Bambu Lab X1",
          "bambu_model x1c": "Bambu Lab X1 Carbon",
          "bambu_model x1e": "Bambu Lab X1E"}
EXPERIMENTAL = tuple(MODELS)


class BambuX1(BambuPrinter):
    name = "Bambu Lab X1 / X1 Carbon / X1E"
    model_name = "Bambu Lab X1 Carbon"
    ams_name = "AMS"
    # Its light for pictures: every model's in
    # github.com/greghesp/ha-bambulab (pybambu, Lights)
    light_nodes = ("chamber_light",)
    # Its chamber sensor (the connector's chamber object), shown in the
    # values
    chamber_sensor = _protocol.CHAMBER_OBJECT
    hidden_objects = tuple(o for o in BambuPrinter.hidden_objects
                           if o != _protocol.CHAMBER_OBJECT)
    # The maker's page about maintenance (Maintenance due's button)
    # The X1E: the X1 series' list of guides
    maintenance_url = (
        "https://wiki.bambulab.com/en/x1/maintenance/basic-maintenance")
    maintenance_urls = {
        "Bambu Lab X1E":
            "https://wiki.bambulab.com/en/x1/maintenance",
    }

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        for marker, label in MODELS.items():
            if marker in self.objects:
                self.model_name = self.name = label

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = BambuX1
