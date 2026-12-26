# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Prusa's MINI and MINI+, on the Prusa connector (harnesses/prusa/, whose
PrusaPrinter has what every one of its printers has).

Experimental: written from Prusa's source (harnesses/prusa/NOTICE.md), not
yet tried on a printer. One nozzle, no chamber, no power panic: a print is
lost with the power."""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

_conn = extensions.module("prusa")
if _conn is None:
    raise ImportError("the Prusa connector isn't installed")
PrusaPrinter = importlib.import_module(
    _conn.__name__ + ".printer").PrusaPrinter

MODELS = ("prusa_model mini",)


class Mini(PrusaPrinter):
    name = "Prusa MINI"
    model_name = "Prusa MINI"

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = Mini
