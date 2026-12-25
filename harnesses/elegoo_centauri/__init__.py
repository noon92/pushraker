# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Elegoo Centauri Carbon and Centauri with Elegoo's own firmware, on the
Elegoo connector (harnesses/elegoo/, whose ElegooPrinter has what every one
of its printers has).

Experimental: written from public sources (harnesses/elegoo/NOTICE.md), not
yet tried on a printer. The Carbon has a closed chamber with a temperature
sensor; the Centauri is open, and whether what it reports there means
anything isn't known: not shown. Both have a web page of their own."""

from __future__ import annotations

import importlib
from typing import Any

from pushraker import extensions

_conn = extensions.module("elegoo")
if _conn is None:
    raise ImportError("the Elegoo connector isn't installed")
ElegooPrinter = importlib.import_module(
    _conn.__name__ + ".printer").ElegooPrinter
_base = importlib.import_module(_conn.__name__ + ".base")

MODELS = ("elegoo_model centauri_carbon", "elegoo_model centauri")


class Centauri(ElegooPrinter):
    name = "Elegoo Centauri Carbon / Centauri"
    model_name = "Elegoo Centauri Carbon"
    # Its light for pictures (harnesses/elegoo/NOTICE.md: Cmd 403, tried on a
    # Centauri Carbon by several; the Centauri: by its status, if it has one)
    picture_light = _base.LIGHT
    web_page = "http://{host}/"
    web_page_name = "Elegoo"

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        if MODELS[0] in self.objects:
            self.chamber_sensor = _base.CHAMBER
            self.hidden_objects = tuple(
                o for o in self.hidden_objects if o != _base.CHAMBER)

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)


PRINTER = Centauri
