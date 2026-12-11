# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Moonraker connection: how pushraker reaches a Klipper printer when
it runs on another machine (standalone). Not a printer harness (no
PRINTER): downloaded when the first Moonraker printer is added, removed
with the last. On the printer itself pushraker runs inside Moonraker and
doesn't need it.

  client.py  Moonraker's API: websocket JSON-RPC and HTTP, logins,
             reconnecting
  shim.py    Moonraker's server API for the component, done over client.py
"""

from .client import MoonrakerClient, RpcError
from .shim import Config, ServerError, Shim

__all__ = ["MoonrakerClient", "RpcError", "Config", "ServerError", "Shim"]
