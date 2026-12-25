# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Elegoo Centauri Carbon 2 and Centauri 2, with or without a Canvas, on the
Elegoo connector (harnesses/elegoo/, whose ElegooPrinter has what every one
of its printers has).

Experimental: written from public sources (harnesses/elegoo/NOTICE.md), not
yet tried on a printer. Its errors have codes, which its screen and Elegoo's
wiki show too. It has no web page of its own. The Centauri 2's chamber
reading isn't shown: whether it has a sensor isn't known."""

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
_codes = importlib.import_module(_conn.__name__ + ".codes")

MODELS = ("elegoo_model centauri_carbon_2", "elegoo_model centauri_2")


class Centauri2(ElegooPrinter):
    name = "Elegoo Centauri Carbon 2 / Centauri 2"
    model_name = "Elegoo Centauri Carbon 2"
    # Its light for pictures (harnesses/elegoo/NOTICE.md: method 1029, tried on
    # a Centauri Carbon 2; the Centauri 2: by its status, if it has one)
    picture_light = _base.LIGHT
    error_index_url = _codes.WIKI_CC2
    # Mute error codes: the number its screen shows
    fault_code_example = "1243"
    fault_code_pattern = r"[0-9]{3,4}"

    def __init__(self, objects: Any) -> None:
        super().__init__(objects)
        if MODELS[0] in self.objects:
            self.chamber_sensor = _base.CHAMBER
            self.hidden_objects = tuple(
                o for o in self.hidden_objects if o != _base.CHAMBER)

    @classmethod
    def matches(cls, objects: Any) -> bool:
        return any(o in objects for o in MODELS)

    def error_page(self, code: str) -> str:
        return str(_codes.error_page(code))

    def fault_there(self, fault: Any, status: Any) -> bool:
        return str(fault.get("code")) in [
            str(n) for n in (status.get("elegoo") or {}).get("codes") or []]


PRINTER = Centauri2
