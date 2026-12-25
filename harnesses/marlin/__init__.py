# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Marlin connector: how pushraker reaches a printer that runs Marlin,
from another machine (nothing runs on the printer). Not a printer harness:
the Marlin harnesses (marlin_generic) run on it.

  octoprint.py  through OctoPrint, which holds the printer's serial port
  base.py       a print job, and the printer made to look like a Moonraker
                to the Shim and the component
  lines.py      what Marlin writes on its serial port
  printer.py    MarlinPrinter: what every Marlin printer has
  diagnostics.py  Pushraker > About > Download diagnostics
  moonraker.py  the Moonraker connector, whose Shim runs on the client
  words.py      its texts in Pushraker's language (locales/)

It only reads: it never sends the printer anything.
"""

from .base import CLIENTS, RpcError
from .moonraker import moonraker as _moonraker
from .octoprint import OctoPrintClient
from .printer import FALLBACK, MarlinPrinter

Shim = _moonraker().Shim
Config = _moonraker().Config
ServerError = _moonraker().ServerError


# The client, by the name every connector has it
MoonrakerClient = OctoPrintClient

__all__ = ["OctoPrintClient", "MoonrakerClient", "RpcError", "Shim",
           "Config", "ServerError", "CLIENTS", "FALLBACK", "MarlinPrinter"]
