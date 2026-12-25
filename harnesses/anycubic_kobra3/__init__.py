# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Anycubic Kobra 3 / 3 V2 / 3 Max, on the Anycubic connector
(harnesses/anycubic/, whose AnycubicPrinter has what every Kobra has).
Experimental: made from public descriptions, not yet tried on one.
"""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

MODELS = {"anycubic_model kobra3": "Anycubic Kobra 3",
          "anycubic_model kobra3_v2": "Anycubic Kobra 3 V2",
          "anycubic_model kobra3_max": "Anycubic Kobra 3 Max"}

_conn = extensions.module("anycubic")
if _conn is None:
    raise ImportError("the Anycubic connector isn't installed")
AnycubicPrinter = importlib.import_module(
    _conn.__name__ + ".printer").AnycubicPrinter


class Kobra3(AnycubicPrinter):
    name = "Anycubic Kobra 3 / 3 V2 / 3 Max"
    model_name = "Anycubic Kobra 3"
    # The maker's page about maintenance (Maintenance due's button)
    maintenance_url = (
        "https://wiki.anycubic.com/en/fdm-3d-printer/"
        "kobra-3-combo/maintenance-recommendations")

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        if "anycubic_model kobra3" in self.objects:
            # The camera's light (harnesses/anycubic/NOTICE.md: rinkhals, on
            # a Kobra 3). Nobody has written down which light a 3 V2 or a
            # 3 Max has
            self.light_type = 3

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = Kobra3
