# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab P1P and P1S, on the Bambu connector (harnesses/bambu/,
whose BambuPrinter has what every Bambu printer has).

Experimental: not yet tested on one. By ha-bambulab's and Bambuddy's
accounts they speak the A1's protocol, with the same port-6000 camera,
the full AMS (up to four units of four slots) and no chamber sensor (the
P1S's enclosure has none).
"""

from __future__ import annotations

from typing import Any

from pushraker import extensions

MODELS = {"bambu_model p1p": "Bambu Lab P1P",
          "bambu_model p1s": "Bambu Lab P1S"}
EXPERIMENTAL = tuple(MODELS)

_conn = extensions.module("bambu")
if _conn is None:
    raise ImportError("the Bambu connector isn't installed")
import importlib  # noqa: E402
BambuPrinter = importlib.import_module(_conn.__name__ + ".printer").BambuPrinter


class BambuP1(BambuPrinter):
    name = "Bambu Lab P1"
    model_name = "Bambu Lab P1S"
    ams_name = "AMS"
    # Its light for pictures: every model's in
    # github.com/greghesp/ha-bambulab (pybambu, Lights)
    light_nodes = ("chamber_light",)
    # The maker's page about maintenance (Maintenance due's button)
    # Bambu's one for the whole P1 series, named after the P1P
    maintenance_url = (
        "https://wiki.bambulab.com/en/p1/maintenance/p1p-maintenance")

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = BambuP1
