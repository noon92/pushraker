# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab P2S, on the Bambu connector (harnesses/bambu/, whose
BambuPrinter has what every Bambu printer has).

Experimental: built from a P2S's reports (Dec 2026), not yet tested with
notifications. One nozzle; a chamber sensor (the device report's ctc);
the camera sends RTSP only (the FFmpeg plugin reads it, with LAN Mode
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

MODELS = {"bambu_model p2s": "Bambu Lab P2S"}
EXPERIMENTAL = tuple(MODELS)


class BambuP2S(BambuPrinter):
    name = "Bambu Lab P2S"
    model_name = "Bambu Lab P2S"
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
    maintenance_url = (
        "https://wiki.bambulab.com/en/p2s/maintenance/period-maintenance")

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        for marker, label in MODELS.items():
            if marker in self.objects:
                self.model_name = self.name = label

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = BambuP2S
