# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Any printer that runs Marlin, on the Marlin connector (harnesses/marlin/,
whose MarlinPrinter has what every Marlin printer has).

Experimental: tried on Marlin itself (2.1 and 2.0.9.7, compiled for a
computer with simulated heaters and motors), not yet on a printer. What only
one model has goes in a harness of that model, never here.
"""

from __future__ import annotations

import importlib

from pushraker import extensions

EXPERIMENTAL = ("Marlin (generic)",)

_conn = extensions.module("marlin")
if _conn is None:
    raise ImportError("the Marlin connector isn't installed")
MarlinPrinter = importlib.import_module(
    _conn.__name__ + ".printer").MarlinPrinter


class MarlinGeneric(MarlinPrinter):
    name = "Marlin (generic)"
    model_name = "Marlin (generic)"


PRINTER = MarlinGeneric
