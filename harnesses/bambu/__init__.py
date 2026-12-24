# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Bambu Lab connector: how pushraker reaches a Bambu printer, over its
local network API, from another machine (nothing runs on a Bambu). Not a
printer harness: the Bambu harnesses (bambu_a1, ...) run on it.

  client.py     BambuClient: a Bambu printer with MoonrakerClient's
                interface (MQTT status, faults, the job's file, history)
  protocol.py   TLS, the camera (6000), the SD card (FTPS 990), a sliced
                3MF, models by serial number, HMS and error texts
  moonraker.py  the Moonraker connector, whose Shim runs on BambuClient
  printer.py    BambuPrinter: what every Bambu printer has (the Bambu
                harnesses' base class, and the printer for a model with
                no harness yet)
  words.py      its texts in Pushraker's language (locales/)

A printer is added with its address, serial number and LAN access code
(on the printer's screen, in its network settings; LAN Only mode isn't
needed).
"""

from .client import CLIENTS, BambuClient, MoonrakerClient, RpcError
from .moonraker import moonraker as _moonraker
# A Bambu model with no harness of its own still gets what every Bambu
# printer has (printers.detect)
from .printer import FALLBACK, BambuPrinter
from .words import T

Shim = _moonraker().Shim
Config = _moonraker().Config
ServerError = _moonraker().ServerError


def snapshot(host: str) -> bytes:
    """A JPEG from the camera of the printer at `host` (blocking). Raises
    with the reason."""
    c = CLIENTS.get(host)
    if c is None:
        raise RuntimeError(T("bambu.not_connected",
                             "not connected to that printer"))
    return c.snapshot()


def client(host: str) -> "BambuClient | None":
    return CLIENTS.get(host)


__all__ = ["BambuClient", "MoonrakerClient", "RpcError", "Shim", "Config",
           "ServerError", "CLIENTS", "snapshot", "client", "FALLBACK",
           "BambuPrinter"]
