# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Harnesses and plugins from before Pushraker had its own web client, which
import aiohttp: standalone came with it until 0.5.

After an update the connectors are downloaded again, each when its printer is
started. Without internet just then the ones that are here go on (Marlin
1.0.9, Elegoo 1.1.13, Prusa 1.0.7 and older), and a third party's harness or
plugin may never change. In a new Docker image there is no aiohttp for them:
what they import by its name (and yarl's, which came with it) is then
Pushraker's client, with the names they use. Where the real one is installed
(pip leaves it) they get that; Pushraker's sessions take its time limits and
its addresses as well.
"""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import sys
from types import ModuleType
from typing import Any

from .. import webclient


class _URL(str):
    def __new__(cls, address: Any = "", encoded: bool = False) -> "_URL":
        return super().__new__(cls, address)


class TraceConfig:
    """(Only for noticing redirects, which a websocket never follows.)"""

    def __init__(self, **_kw: Any) -> None:
        self.on_request_redirect: list = []


class ClientSession(webclient.ClientSession):
    def __init__(self, **_kw: Any) -> None:
        super().__init__()


NAMES = {
    "aiohttp": {
        "ClientSession": ClientSession, "TraceConfig": TraceConfig,
        **{n: getattr(webclient, n) for n in (
            "ClientTimeout", "ClientResponse", "ClientWebSocketResponse",
            "ClientError", "ClientConnectionError", "ClientConnectorError",
            "ServerTimeoutError", "WSServerHandshakeError", "WSMsgType",
            "FormData")}},
    "yarl": {"URL": _URL}}


class _StandIn(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The last to be asked for a module: only where there is no other."""

    stand_in = True         # (extensions.requirements_for)

    def find_spec(self, name: str, path: Any = None, target: Any = None
                  ) -> Any:
        return importlib.machinery.ModuleSpec(name, self) \
            if name in NAMES else None

    def exec_module(self, module: ModuleType) -> None:
        vars(module).update(NAMES[module.__name__])


def ready() -> None:
    if not any(isinstance(f, _StandIn) for f in sys.meta_path):
        sys.meta_path.append(_StandIn())
