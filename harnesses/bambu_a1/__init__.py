# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab A1 and A1 mini, on the Bambu connector (harnesses/bambu/,
whose BambuPrinter has what every Bambu printer has).

Checked on an A1 mini: its AMS Lite (a BMCU reports itself as one), the
camera on port 6000 (about 1680x1080), no chamber sensor, and about 6
minutes of preparation before printing (heating, bed levelling, nozzle
cleaning, the flow calibration).
"""

from __future__ import annotations

from typing import Any

from pushraker import extensions

MODELS = {"bambu_model a1_mini": "Bambu Lab A1 mini",
          "bambu_model a1": "Bambu Lab A1",
          # Experimental: the same open bed-slinger, AMS Lite and port-6000
          # camera by Bambuddy's account; not yet tested on one
          "bambu_model a2l": "Bambu Lab A2L"}
EXPERIMENTAL = ("bambu_model a2l",)

_conn = extensions.module("bambu")
if _conn is None:
    raise ImportError("the Bambu connector isn't installed")
import importlib  # noqa: E402
BambuPrinter = importlib.import_module(_conn.__name__ + ".printer").BambuPrinter


class BambuA1(BambuPrinter):
    name = "Bambu Lab A1"
    model_name = "Bambu Lab A1"
    prep_minutes = 6
    ams_name = "AMS Lite"
    # Its light for pictures, on the toolhead: "chamber_light" in the A1
    # mini's own reports; every model's in github.com/greghesp/ha-bambulab
    light_nodes = ("chamber_light",)
    # The maker's page about maintenance (Maintenance due's button)
    maintenance_urls = {
        "Bambu Lab A1":
            "https://wiki.bambulab.com/en/a1/maintenance/basic-maintenance",
        "Bambu Lab A1 mini":
            "https://wiki.bambulab.com/en/a1-mini/maintenance/"
            "period-maintenance",
        "Bambu Lab A2L":
            "https://wiki.bambulab.com/en/a2l/maintenance/period-maintenance",
    }

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = BambuA1
