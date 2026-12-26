# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Prusa's XL, on the Prusa connector (harnesses/prusa/, whose
PrusaPrinter has what every one of its printers has).

Experimental: written from Prusa's source (harnesses/prusa/NOTICE.md), not
yet tried on a printer. Up to five toolheads, but PrusaLink only tells
of the one in use (status_renderer.cpp:66, active_hotend), and not which one
that is: the nozzle's temperature is that one's."""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

_conn = extensions.module("prusa")
if _conn is None:
    raise ImportError("the Prusa connector isn't installed")
PrusaPrinter = importlib.import_module(
    _conn.__name__ + ".printer").PrusaPrinter

MODELS = ("prusa_model xl",
          "prusa_model xl_plus")


class Xl(PrusaPrinter):
    name = "Prusa XL"
    model_name = "Prusa XL"

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = Xl
