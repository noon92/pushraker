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
Pushraker's client, with the names and arguments they use. One it doesn't
have is an error that says so, never passed over: a login or a time limit
that is dropped in silence is worse.

Where the real one is installed (pip leaves it) they get that. Pushraker's
sessions take its time limits and addresses as well, and what they raise is
one of its errors too.
"""

from __future__ import annotations

import base64
import importlib.abc
import importlib.machinery
import sys
import urllib.parse
from types import ModuleType
from typing import Any, Dict, List, Optional, Tuple

from .. import webclient


class _URL(str):
    def __new__(cls, address: Any = "", *, encoded: bool = False) -> "_URL":
        return super().__new__(cls, address)


class BasicAuth:
    def __init__(self, login: str, password: str = "",
                 encoding: str = "latin1") -> None:
        self.login, self.password, self.encoding = login, password, encoding

    def encode(self) -> str:
        return "Basic " + base64.b64encode(
            f"{self.login}:{self.password}".encode(self.encoding)).decode()


class TCPConnector:
    """(limit: a session has its own, webclient.PLACES.)"""

    def __init__(self, *, ssl: Any = True, limit: int = 0,
                 limit_per_host: int = 0) -> None:
        self.ssl = ssl

    async def close(self) -> None:
        pass


class TraceConfig:
    """Only for noticing redirects."""

    def __init__(self) -> None:
        self.on_request_redirect: List[Any] = []


class FormData(webclient.FormData):
    def __init__(self, fields: Any = ()) -> None:
        super().__init__()
        self.add_fields(*(fields.items() if isinstance(fields, dict)
                          else fields))

    def add_fields(self, *fields: Tuple[str, Any]) -> None:
        for name, value in fields:
            self.add_field(name, value)

    def add_field(self, name: str, value: Any,      # type: ignore
                  *, filename: Optional[str] = None,
                  content_type: Optional[str] = None) -> None:
        super().add_field(name, value, filename, content_type or (
            "text/plain" if filename is None else
            "application/octet-stream"))


class _Asked:
    """A request whose answer may have to be a good one, and whose redirects
    may have somebody who wants to know."""

    def __init__(self, session: "ClientSession", asked: Any,
                 good: bool) -> None:
        self._session, self._asked, self._good = session, asked, good

    def __await__(self) -> Any:
        return self.__aenter__().__await__()

    async def __aenter__(self) -> Any:
        r = await self._asked
        if self._session.redirected and 300 <= r.status < 400:
            r.close()
            for fn in self._session.redirected:
                await fn(self._session, None, None)
            raise webclient.also(webclient.ClientConnectionError(
                "sent on to another address"))
        if self._good:
            r.raise_for_status()
        return r

    async def __aexit__(self, *_a: Any) -> None:
        self._asked.leave()


class ClientSession(webclient.ClientSession):
    """What one is made with holds for each of its requests."""

    def __init__(self, *, headers: Any = None, timeout: Any = None,
                 auth: Optional[BasicAuth] = None, connector: Any = None,
                 connector_owner: bool = True, cookie_jar: None = None,
                 trace_configs: Any = (), raise_for_status: bool = False
                 ) -> None:
        super().__init__()
        if cookie_jar is not None:
            raise TypeError("Pushraker's ClientSession keeps no cookies")
        if connector is not None and not isinstance(connector, TCPConnector):
            raise TypeError("connector: only a TCPConnector")
        self.headers = dict(headers or {})
        self.timeout = timeout if timeout is not None else \
            webclient.ClientTimeout(total=300)
        self.auth = auth
        self.good = raise_for_status
        self.ssl = connector.ssl if connector is not None else None
        self.redirected = [f for t in trace_configs or ()
                           for f in t.on_request_redirect]

    def _more(self, headers: Any, auth: Optional[BasicAuth],
              ssl: Any) -> Dict[str, Any]:
        """Its own headers, login and certificates, with a request's."""
        out = {k: v for k, v in self.headers.items() if str(k).lower() not in
               {str(x).lower() for x in headers or ()}}
        out.update(headers or {})
        auth = auth or self.auth
        if auth is not None:
            if not isinstance(auth, BasicAuth):
                raise TypeError("auth: only a BasicAuth")
            out["Authorization"] = auth.encode()
        return {"headers": out, "ssl": self.ssl if ssl is None else ssl}

    def request(self, method: str, url: Any, *, headers: Any = None,
                auth: Optional[BasicAuth] = None, ssl: Any = None,
                timeout: Any = None, data: Any = None,
                allow_redirects: bool = True,
                raise_for_status: Optional[bool] = None,
                **kw: Any) -> Any:
        kw.update(self._more(headers, auth, ssl))
        if isinstance(data, (dict, list, tuple)):
            data = urllib.parse.urlencode(data)
            kw["headers"].setdefault(
                "Content-Type", "application/x-www-form-urlencoded")
        return _Asked(self, super().request(
            method, url, data=data, allow_redirects=allow_redirects
            and not self.redirected, timeout=self.timeout
            if timeout is None else timeout, **kw),
            self.good if raise_for_status is None else raise_for_status)

    def patch(self, url: Any, **kw: Any) -> Any:
        return self.request("PATCH", url, **kw)

    def head(self, url: Any, *, allow_redirects: bool = False,
             **kw: Any) -> Any:
        return self.request("HEAD", url, allow_redirects=allow_redirects,
                            **kw)

    async def ws_connect(self, url: Any, *,             # type: ignore
                         headers: Any = None,
                         auth: Optional[BasicAuth] = None, ssl: Any = None,
                         heartbeat: Optional[float] = None,
                         max_msg_size: int = 4 * 1024 * 1024,
                         autoping: bool = True, autoclose: bool = True
                         ) -> Any:
        if not autoclose:
            raise TypeError("autoclose: always on")
        t = self.timeout if isinstance(self.timeout, (int, float)) else \
            getattr(self.timeout, "total", None)
        return await super().ws_connect(
            url, heartbeat=heartbeat, max_msg_size=max_msg_size,
            autoping=autoping,
            timeout=min(t or 1e9, webclient.CONNECT_TIMEOUT),
            **self._more(headers, auth, ssl))


NAMES = {
    "aiohttp": {
        "ClientSession": ClientSession, "TraceConfig": TraceConfig,
        "BasicAuth": BasicAuth, "TCPConnector": TCPConnector,
        "FormData": FormData,
        "ClientOSError": webclient.ClientConnectionError,
        "ServerConnectionError": webclient.ClientConnectionError,
        "ServerDisconnectedError": webclient.ClientConnectionError,
        **{n: getattr(webclient, n) for n in (
            "ClientTimeout", "ClientResponse", "ClientWebSocketResponse",
            "ClientError", "ClientConnectionError", "ClientConnectorError",
            "ClientPayloadError", "ClientResponseError",
            "ServerTimeoutError", "WSServerHandshakeError", "WSMsgType")}},
    "yarl": {"URL": _URL}}

_both: Dict[type, type] = {}


def _theirs(e: BaseException) -> BaseException:
    """One of Pushraker's errors, which is aiohttp's of that name as well
    where the real one is in use: what still imports it catches it."""
    real = sys.modules.get("aiohttp")
    ours = type(e)
    name = ours.__name__
    their = next((getattr(real, c.__name__) for c in ours.__mro__
                  if c.__module__ == webclient.__name__
                  and hasattr(real, c.__name__)), None)
    if not isinstance(their, type) or issubclass(ours, their):
        return e
    if ours not in _both:
        try:
            _both[ours] = type(name, (ours, their), {
                "__str__": lambda self: str(self.args[0]) if self.args
                else name, "__repr__": lambda self: f"{name}({self})",
                # (theirs are read-only there)
                "os_error": None})
        except TypeError:           # (one that can't be both)
            _both[ours] = ours
    if _both[ours] is ours:
        return e
    both = _both[ours].__new__(_both[ours], str(e))
    both.args = (str(e),)
    both.__dict__.update(vars(e))
    return both


class _StandIn(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The last to be asked for a module: only where there is no other."""

    stand_in = True         # (extensions.requirements_for)

    def find_spec(self, name: str, path: Any = None, target: Any = None
                  ) -> Any:
        return importlib.machinery.ModuleSpec(name, self) \
            if name in NAMES else None

    def exec_module(self, module: ModuleType) -> None:
        name = module.__name__
        vars(module).update(NAMES[name])

        def missing(what: str) -> Any:
            raise AttributeError(
                f"{name}.{what}: Pushraker no longer comes with {name}, and "
                "its stand-in doesn't have this")
        vars(module)["__getattr__"] = missing


def ready() -> None:
    if not any(isinstance(f, _StandIn) for f in sys.meta_path):
        sys.meta_path.append(_StandIn())
    webclient.also = _theirs
