# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Elegoo connector: how pushraker reaches Elegoo's Centauri printers,
over their local network API, from another machine (nothing runs on the
printer). Not a printer harness: the Elegoo harnesses (elegoo_centauri,
elegoo_centauri2) run on it. An Elegoo printer with Klipper and Moonraker
(the Neptune 4, a Centauri Carbon with OpenCentauri's COSMOS) goes through
the Moonraker connector instead.

  sdcp.py       Centauri Carbon and Centauri: SDCP over a WebSocket
  cc2.py        Centauri Carbon 2 and Centauri 2: MQTT, the broker on the
                printer
  base.py       what both share: a print followed from look to look, and the
                printer made to look like a Moonraker
  codes.py      states, reasons and error codes in words
  camera.py     the camera (MJPEG)
  printer.py    ElegooPrinter: what every one of them has
  diagnostics.py  Pushraker > About > Download diagnostics
  moonraker.py  the Moonraker connector, whose Shim runs on the clients
  words.py      its texts in Pushraker's language (locales/)
  NOTICE.md     where each fact comes from, and what isn't known

It only reads, but for the light (Turn on light for pictures): each client's
READS and CHANGES are every request it can send.
"""

from typing import Any

from .base import CLIENTS, ElegooBase, RpcError
from .cc2 import Cc2Client
from .moonraker import moonraker as _moonraker
from .printer import FALLBACK, ElegooPrinter
from .sdcp import SdcpClient

Shim = _moonraker().Shim
Config = _moonraker().Config
ServerError = _moonraker().ServerError


def MoonrakerClient(url: str, *a: Any, **k: Any) -> ElegooBase:
    """The client for an address: elegoo2:// a Centauri Carbon 2's,
    elegoo:// a Centauri Carbon's."""
    way = Cc2Client if url.startswith(Cc2Client.SCHEME + ":") else SdcpClient
    return way(url, *a, **k)


__all__ = ["SdcpClient", "Cc2Client", "MoonrakerClient", "RpcError", "Shim",
           "Config", "ServerError", "CLIENTS", "FALLBACK", "ElegooPrinter"]
