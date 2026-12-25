# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Anycubic Kobra S1 / S1 Max, on the Anycubic connector
(harnesses/anycubic/, whose AnycubicPrinter has what every Kobra has).
Experimental: made from public descriptions, not yet tried on one.
"""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

MODELS = {"anycubic_model kobra_s1": "Anycubic Kobra S1",
          "anycubic_model kobra_s1_max": "Anycubic Kobra S1 Max"}

_conn = extensions.module("anycubic")
if _conn is None:
    raise ImportError("the Anycubic connector isn't installed")
AnycubicPrinter = importlib.import_module(
    _conn.__name__ + ".printer").AnycubicPrinter


class KobraS1(AnycubicPrinter):
    name = "Anycubic Kobra S1 / S1 Max"
    model_name = "Anycubic Kobra S1"
    # The maker's pages about maintenance (Maintenance due's button)
    maintenance_url = (
        "https://wiki.anycubic.com/en/fdm-3d-printer/"
        "kobra-s1-combo/maintenance-recommendations")
    maintenance_urls = {
        "Anycubic Kobra S1 Max":
            "https://wiki.anycubic.com/en/fdm-3d-printer/"
            "kobra-s1-max-combo/maintenance-recommendations"}

    # The chamber's light (harnesses/anycubic/NOTICE.md: lan on an S1, local
    # on an S1 Max)
    light_type = 2

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        if "anycubic_model kobra_s1_max" in self.objects:
            # It heats its chamber and measures it; an S1 has no sensor
            # and says 0
            self.chamber_sensor = "anycubic_chamber"
            self.hidden_objects = tuple(
                o for o in self.hidden_objects if o != "anycubic_chamber")

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = KobraS1
