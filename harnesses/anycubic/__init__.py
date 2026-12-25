# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Anycubic connector: how pushraker reaches a Kobra whose LAN mode is
on, over the home network, from another machine. Not a printer harness:
the Anycubic harnesses (anycubic_kobra3, ...) run on it. Made from public
descriptions, without a printer to try it on (NOTICE.md: which, and where
they differ).

  client.py     AnycubicClient: a Kobra with MoonrakerClient's interface
  protocol.py   the login, the topics, a print's states, the error codes
  aes.py        the decryption the login needs
  camera.py     one picture from the camera, through the FFmpeg plugin
  moonraker.py  the Moonraker connector, whose Shim runs on AnycubicClient
  printer.py    AnycubicPrinter: what every Kobra has
  words.py      its texts in Pushraker's language (locales/)

A Kobra with Rinkhals has Moonraker, and is added as any Klipper printer:
not through this. Turning LAN mode on takes the printer off its owner's
Anycubic account: Pushraker never does it, and says so first."""

from .client import CLIENTS, AnycubicClient, MoonrakerClient, RpcError
from .moonraker import moonraker as _moonraker
from .printer import FALLBACK, AnycubicPrinter

Shim = _moonraker().Shim
Config = _moonraker().Config
ServerError = _moonraker().ServerError


def client(host: str) -> "AnycubicClient | None":
    return CLIENTS.get(host)


__all__ = ["AnycubicClient", "MoonrakerClient", "RpcError", "Shim",
           "Config", "ServerError", "CLIENTS", "client", "FALLBACK",
           "AnycubicPrinter"]
