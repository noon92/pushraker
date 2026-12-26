# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Prusa connector: how pushraker reaches Prusa's printers with a network
connection of their own, from another machine (nothing runs on the printer).
Not a printer harness: the Prusa harnesses (prusa_mk4...) run on it.

Experimental: written from Prusa's own source (NOTICE.md), not yet tried on a
printer.

  protocol.py   PrusaLink, the web server in the printer: its login, its
                answers, the models
  client.py     asks it, follows the print, looks like a Moonraker to the
                Shim and the component
  printer.py    PrusaPrinter: what every one of these printers has
  diagnostics.py  Pushraker > About > Download diagnostics
  moonraker.py  the Moonraker connector, whose Shim runs on the client
  words.py      its texts in Pushraker's language (locales/)

It only reads (GET), and never sends the printer a command. Another way to the
same printers (Prusa Connect Local, a server the owner runs) would be a second
client beside client.py with the same status objects: printer.py and the
harnesses only know those.
"""

from .client import CLIENTS, PrusaClient, RpcError
from .moonraker import moonraker as _moonraker
from .printer import FALLBACK, PrusaPrinter

Shim = _moonraker().Shim
Config = _moonraker().Config
ServerError = _moonraker().ServerError

# The client, by the name every connector has it
MoonrakerClient = PrusaClient

__all__ = ["PrusaClient", "MoonrakerClient", "RpcError", "Shim", "Config",
           "ServerError", "CLIENTS", "FALLBACK", "PrusaPrinter"]
