# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Prusa's MK4, MK4S, MK3.9, MK3.9S, MK3.5 and MK3.5S, on the Prusa connector (harnesses/prusa/, whose
PrusaPrinter has what every one of its printers has).

Experimental: written from Prusa's source (harnesses/prusa/NOTICE.md), not
yet tried on a printer. One nozzle, no chamber."""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

_conn = extensions.module("prusa")
if _conn is None:
    raise ImportError("the Prusa connector isn't installed")
PrusaPrinter = importlib.import_module(
    _conn.__name__ + ".printer").PrusaPrinter

MODELS = ("prusa_model mk4",
          "prusa_model mk4s",
          "prusa_model mk3_9",
          "prusa_model mk3_9s",
          "prusa_model mk3_5",
          "prusa_model mk3_5s")


class Mk4(PrusaPrinter):
    name = "Prusa MK4 / MK3.9 / MK3.5"
    model_name = "Prusa MK4"

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = Mk4
