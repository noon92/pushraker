# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Anycubic Kobra 4 / Kobra X, on the Anycubic connector
(harnesses/anycubic/, whose AnycubicPrinter has what every Kobra has).
Experimental: made from public descriptions, not yet tried on one.
"""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

MODELS = {"anycubic_model kobra4": "Anycubic Kobra 4",
          "anycubic_model kobra_x": "Anycubic Kobra X"}

_conn = extensions.module("anycubic")
if _conn is None:
    raise ImportError("the Anycubic connector isn't installed")
AnycubicPrinter = importlib.import_module(
    _conn.__name__ + ".printer").AnycubicPrinter


class Kobra4(AnycubicPrinter):
    name = "Anycubic Kobra 4 / Kobra X"
    model_name = "Anycubic Kobra 4"
    # The maker's pages about maintenance (Maintenance due's button)
    maintenance_url = (
        "https://wiki.anycubic.com/en/fdm-3d-printer/"
        "kobra-4/maintenance-recommendations")
    maintenance_urls = {
        "Anycubic Kobra X":
            "https://wiki.anycubic.com/en/fdm-3d-printer/"
            "anycubic-kobra-x/maintenance-recommendations"}

    # The camera's light (harnesses/anycubic/NOTICE.md: link on a Kobra 4,
    # control on a Kobra X)
    light_type = 3

    def _name(self, u: Any, count: int) -> str:
        # The Kobra X's own changer, beside the ACEs it can have
        return "Kobra X" if u["id"] < 0 else super()._name(
            u, count if count < 2 else count - 1)

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = Kobra4
