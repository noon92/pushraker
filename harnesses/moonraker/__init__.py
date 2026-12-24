# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Moonraker connector: how pushraker reaches a Klipper printer, over
Moonraker's API, on the printer and off it. Not a printer harness (no
PRINTER): the printer harnesses run on it.

  client.py       Moonraker's API: websocket JSON-RPC and HTTP, logins,
                  reconnecting
  shim.py         Moonraker's server API for the component, over client.py
  words.py        its texts in Pushraker's language (locales/)
  pushraker.cfg   the print-end macros added to the printer's Klipper
  diagnostics.py  Pushraker › About › Download diagnostics
  api_check.py    which parts of Moonraker's API work here (also runs on
                  its own, over SSH)
"""

from .client import MoonrakerClient, RpcError
from .shim import Config, ServerError, Shim

__all__ = ["MoonrakerClient", "RpcError", "Config", "ServerError", "Shim"]
