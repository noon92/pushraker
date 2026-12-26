# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Prusa's CORE One printers, on the Prusa connector (harnesses/prusa/, whose
PrusaPrinter has what every one of its printers has).

Experimental: written from Prusa's source (harnesses/prusa/NOTICE.md), not
yet tried on a printer. These have a closed chamber,
but PrusaLink says nothing about its temperature, fans or light
(lib/WUI/nhttp/status_renderer.cpp): chamber_sensor stays empty. Of the
several toolheads of an INDX only the one in use is told of."""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

_conn = extensions.module("prusa")
if _conn is None:
    raise ImportError("the Prusa connector isn't installed")
PrusaPrinter = importlib.import_module(
    _conn.__name__ + ".printer").PrusaPrinter

MODELS = ("prusa_model core_one",
          "prusa_model core_one_l",
          "prusa_model core_one_indx",
          "prusa_model core_one_l_indx")


class CoreOne(PrusaPrinter):
    name = "Prusa CORE One"
    model_name = "Prusa CORE One"

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = CoreOne
