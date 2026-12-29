# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A Moonraker API client: its websocket JSON-RPC (requests, notifications,
remote methods) and plain HTTP (files), with reconnecting.

Moonraker's API: https://moonraker.readthedocs.io/en/latest/web_api/
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
import secrets
import socket
import urllib.parse
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

# Talking to Moonraker: Pushraker's one web client, on Tornado (Moonraker's
# own library, so on every printer; standalone installs it)
from pushraker import __version__, webclient as web_client

from .words import T, in_english

try:
    from pushraker.lowprio import run as _in_thread
except (ImportError, AttributeError):
    # (a Pushraker from before its low-priority threads)
    async def _in_thread(fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_event_loop().run_in_executor(
            None, fn, *args)

log = logging.getLogger(__name__)

Handler = Callable[..., Awaitable[None]]
# (Klipper's whole configuration is under 1 MB, a long history a few)
MESSAGE_MAX = 16 * 1024 * 1024
RECONNECT = (1, 2, 5, 10, 30)      # seconds between tries, the last repeats
REQUEST_TIMEOUT = 30.
# Asking what answers at the address who it is: no answer by then, and
# the connection goes on without
WHO_TIMEOUT = 3.
CONNECT_TIMEOUT = 20.
# What Moonraker sent that waits its turn (characters): with more, the
# connection is closed and made again, rather than memory filled
WAITING_MAX = 32 * 1024 * 1024


class RpcError(Exception):
    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class NotConnected(RpcError):
    """No answer of Moonraker's: the connection wasn't there, or went
    while the call waited."""


AGENT = "pushraker"
# Its name taken at Moonraker: tried again after these, then another name
AGENT_WAITS = (1., 2., 3.)


class NameTaken(Exception):
    """The saved name is another connection's just now."""


def why(e: BaseException) -> str:
    """A failed connection in words a user can act on (the same words
    standalone's scan uses)."""
    text = str(e)
    low = text.lower()
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)) or \
            "timeout" in low or "timed out" in low:
        return T("moonraker.why.timeout", "No answer: timed out")
    if isinstance(e, socket.gaierror) or isinstance(getattr(
            e, "os_error", None), socket.gaierror) or "name or service not known" in low \
            or "nodename nor servname" in low:
        return T("moonraker.why.name",
                 "Unknown name: use the IP address")
    if isinstance(e, ConnectionRefusedError) or "refused" in low:
        return T("moonraker.why.refused",
                 "No printer answered at this address.")
    code = getattr(e, "code", None)
    if code in (401, 403):
        return T("moonraker.why.login", "Moonraker wants a login (API key, "
                 "or user name and password)")
    if isinstance(e, (ConnectionError, OSError)) or \
            type(e).__name__ == "StreamClosedError":
        return T("moonraker.why.lost", "Connection lost")
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


class MoonrakerClient:
    """One printer's Moonraker. `url`: its address (http://printer:7125,
    or http://printer with Moonraker behind nginx). `api_key`: when
    Moonraker asks for authorization (this machine isn't a trusted
    client)."""

    def __init__(self, url: str, api_key: str = "",
                 session: Optional[web_client.ClientSession] = None,
                 username: str = "", password: str = "",
                 agent: str = "") -> None:
        self.url = url.rstrip("/")
        self.api_key = api_key
        # Moonraker's own user accounts ([authorization] with users): a
        # login gives a token (/access/login), renewed when it runs out
        self.username = username
        self.password = password
        self._token = ""
        # The name Moonraker knows this connection by: "pushraker" on the
        # printer; standalone's own, saved once (standalone.json), so a
        # printer's own pushraker and any standalone ones never clash and
        # other programs (HelixScreen) can be pointed at one of them
        self.agent = agent or AGENT
        # The name this install is known by (kept by the host; the
        # HelixScreen plugin on a printer calls it, and what Pushraker
        # put on a printer is marked with it). `agent` is the one in use:
        # another only for as long as a connection needs it
        self.saved_agent = self.agent
        self._session = session
        self._own_session = self._session is None
        self._ws: Optional[web_client.ClientWebSocketResponse] = None
        self._ids = itertools.count(1)
        self._pending: Dict[int, asyncio.Future] = {}
        # notify_* method -> handler(*params); remote method -> handler(**)
        self.notify: Dict[str, Handler] = {}
        self.remote: Dict[str, Handler] = {}
        # Debug logging's recording (pushraker.debuglog): sees every
        # notification Moonraker sends, as it is (method, params)
        self.tap: Optional[Callable[[str, Any], None]] = None
        # Requests other programs send pushraker through Moonraker
        # (server.extensions.request, agent "pushraker"): method ->
        # handler(params) -> result
        self.requests: Dict[str, Callable[[Any], Awaitable[Any]]] = {}
        # Remote methods this Moonraker doesn't have at all (its API
        # predates them, e.g. the Creality Hi's): the macros then report
        # through a console line instead
        self.remote_missing: set = set()
        # Remote methods another connection holds (a pushraker installed
        # on the printer): this one gets the print hooks from the console
        self.remote_taken: set = set()
        # Called after each (re)connection, before notifications flow
        self.on_connect: Optional[Callable[[], Awaitable[None]]] = None
        self.on_disconnect: Optional[Callable[[], Awaitable[None]]] = None
        # Standalone: who answers at the address (pushraker.standalone.
        # identity's Identity; None: not asked)
        self.identity: Any = None
        self._who_again = False
        # Why it's refused: another printer answers there. Nothing is
        # asked of that one, and no key is sent to it
        self.refused = ""
        self.connected = asyncio.Event()
        self.last_error = ""
        self._task: Optional[asyncio.Task] = None
        self._queue: Any = None
        self._waiting = 0       # (characters in it)
        self._closing = False

    @property
    def host(self) -> str:
        return urllib.parse.urlsplit(self.url).hostname or "127.0.0.1"

    @property
    def session(self) -> web_client.ClientSession:
        if self._session is None or self._session.closed:
            self._session = web_client.ClientSession()
            self._own_session = True
        return self._session

    def headers(self) -> Dict[str, str]:
        if self.refused:
            raise NotConnected(self.refused)
        if self._token:
            return {"Authorization": f"Bearer {self._token}"}
        return {"X-Api-Key": self.api_key} if self.api_key else {}

    async def login(self) -> None:
        """A user account's token (Moonraker's /access/login)."""
        if not self.username:
            return
        try:
            await self._login({"source": "moonraker"})
        except RpcError as e:
            if e.code != 401:
                raise
            # (not one of Moonraker's own users: LDAP's, where its owner set
            # that. Not tried otherwise: Moonraker counts wrong logins)
            if await self._default_source() in ("", "moonraker"):
                raise
            await self._login({})

    async def _default_source(self) -> str:
        """Where Moonraker looks a user up when it isn't told ("": it
        doesn't say)."""
        try:
            async with self.session.get(
                    self.url + "/access/info", timeout=web_client
                    .ClientTimeout(total=REQUEST_TIMEOUT)) as r:
                data = await r.json(content_type=None)
            return str((data.get("result") or {}).get("default_source") or "")
        except Exception:
            return ""

    async def _login(self, source: Dict[str, str]) -> None:
        async with self.session.post(
                self.url + "/access/login",
                json=dict({"username": self.username,
                           "password": self.password}, **source),
                timeout=web_client.ClientTimeout(total=REQUEST_TIMEOUT)) as r:
            data = await r.json(content_type=None)
            if r.status in (400, 401, 403):
                # (Moonraker says 400 "Bad Request" of a wrong one)
                raise RpcError(T("moonraker.login_wrong",
                                 "the user name or password is wrong"), 401)
            if r.status >= 400:
                msg = ((data or {}).get("error") or {}).get("message") \
                    if isinstance(data, dict) else None
                raise RpcError(msg or T(
                    "moonraker.login_refused", "login refused (HTTP {code})",
                    code=r.status), r.status)
            self._token = str(((data or {}).get("result") or {})
                              .get("token") or "")

    # -- connection --

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def close(self) -> None:
        self._closing = True
        if self._task:
            self._task.cancel()
            try:
                while not self._task.done():
                    # (again: before Python 3.12 a cancel can get lost
                    # in asyncio.wait_for, and this waited for ever)
                    self._task.cancel()
                    await asyncio.wait({self._task}, timeout=5)
                await self._task
            except BaseException:
                pass
        if self._ws is not None:
            await self._ws.close()
        if self._own_session and self._session is not None:
            await self._session.close()

    async def _ws_url(self) -> str:
        p = urllib.parse.urlsplit(self.url)
        scheme = "wss" if p.scheme == "https" else "ws"
        url = urllib.parse.urlunsplit((scheme, p.netloc, p.path.rstrip("/")
                                       + "/websocket", "", ""))
        if self.username:
            await self.login()
        if self.api_key or self._token:
            token = await self.http_json("GET", "/access/oneshot_token")
            url += "?token=" + urllib.parse.quote(str(token))
        return url

    async def _who(self, ask: Callable[..., Awaitable[Any]]) -> None:
        """Raises when another printer answers at the address."""
        if self.identity is None:
            return
        asked = [asyncio.ensure_future(ask(m, p)) for m, p in (
            ("machine.system_info", {}),
            ("printer.objects.query", {"objects": {
                "toolhead": ["axis_minimum", "axis_maximum"]}}),
            ("printer.info", {}))]
        try:
            await asyncio.wait(asked, timeout=WHO_TIMEOUT)
            info, size, klippy = (
                t.result() if t.done() and not t.exception() else None
                for t in asked)
            size = (size or {}).get("status") or {}
            why = self.identity.check(info, size.get("toolhead"), str(
                (klippy or {}).get("hostname") or ""))
        except Exception:
            # (whatever it is, not a reason to stay without the printer)
            log.info("[pushraker] %s: who answers there", self.url,
                     exc_info=True)
            why = ""
        finally:
            for t in asked:
                t.cancel()
        self._who_again = why is None
        self.refused = why or ""
        if why:
            raise RpcError(why)

    async def _who_http(self, method: str, params: Dict[str, Any]) -> Any:
        """_who's questions without the API key or login: a Moonraker that
        trusts this machine answers them."""
        path = "/" + method.replace(".", "/")
        if params:
            path += "?toolhead=axis_minimum,axis_maximum"
        async with self.session.get(self.url + path, timeout=web_client
                                    .ClientTimeout(total=WHO_TIMEOUT)) as r:
            data = await r.json(content_type=None) if r.status == 200 \
                else None
            return data.get("result") if isinstance(data, dict) else None

    async def still_same(self) -> bool:
        """Klipper is ready: asked again where it couldn't be told before.
        False: another printer's, and the connection is closed."""
        if self.identity is None or not self._who_again:
            return True
        if not self.identity.known:
            # (added before this was kept, or just now: only learned, and
            # nothing waits for it)
            asyncio.ensure_future(self._who(self.call))
            return True
        try:
            await self._who(self.call)
        except RpcError:
            if self._ws is not None:
                await self._ws.close()
            return False
        self._who_again = False
        return True

    async def _run(self) -> None:
        delays = iter(RECONNECT)
        delay = 1
        # How often the saved name was taken, one connection after another
        taken = 0
        while not self._closing:
            wait: Optional[float] = None
            try:
                known = self.identity is not None and \
                    bool(self.identity.known)
                self._who_again = True
                if known and (self.api_key or self.username):
                    # (before the key goes out)
                    await self._who(self._who_http)
                # A printer switching off mid-connection can leave a
                # connect hanging: give up after CONNECT_TIMEOUT and try
                # again (a live connection's own check is the heartbeat)
                ws = await asyncio.wait_for(self.session.ws_connect(
                    await self._ws_url(), heartbeat=30,
                    max_msg_size=MESSAGE_MAX), CONNECT_TIMEOUT)
                async with ws:
                    self._ws = ws
                    self._queue, self._waiting = asyncio.Queue(), 0
                    worker = asyncio.ensure_future(self._work(self._queue))
                    reader = asyncio.ensure_future(self._read(ws))
                    try:
                        if known and self._who_again:
                            await self._who(self.call)
                        ident = {
                            "version": __version__, "type": "agent",
                            "url": "https://github.com/noon92/pushraker",
                            **({"api_key": self.api_key}
                               if self.api_key else {})}
                        # Each connection under the saved name: a
                        # name taken for want of it is never kept
                        self.agent = self.saved_agent
                        if taken >= len(AGENT_WAITS):
                            # Taken all the same (another pushraker with
                            # that name): one of its own for this
                            # connection
                            self.agent = AGENT + "-" + secrets.token_hex(3)
                            log.info("[pushraker] %s: another pushraker is "
                                     "connected; joining as %s", self.url,
                                     self.agent)
                        try:
                            await self.call("server.connection.identify",
                                            {"client_name": self.agent,
                                             **ident})
                        except RpcError as e:
                            if e.code == -32601:
                                # A Moonraker from before March 2022: its
                                # connections have no names. The rest is
                                # asked as always
                                log.info("[pushraker] %s: an older "
                                         "Moonraker, connected without a "
                                         "name", self.url)
                            # After a drop only this side noticed,
                            # Moonraker still holds the connection from
                            # before, under that name, for a moment: tried
                            # again, on a new connection (this one counts
                            # as identified, and can't be a second time)
                            elif "already registered" not in \
                                    str(e).lower() or \
                                    taken >= len(AGENT_WAITS):
                                raise
                            else:
                                wait = AGENT_WAITS[taken]
                                taken += 1
                                raise NameTaken()
                        taken = 0
                        for name in self.remote:
                            try:
                                await self.call(
                                    "connection.register_remote_method",
                                    {"method_name": name})
                            except RpcError as e:
                                if e.code == -32601 or "not found" in \
                                        str(e).lower():
                                    self.remote_missing.add(name)
                                    log.info("[pushraker] %s: no remote "
                                             "methods; the print hooks "
                                             "report in the console",
                                             self.url)
                                    continue
                                # Already taken (pushraker on the printer
                                # too): the print hooks come through
                                # their console line instead
                                self.remote_missing.add(name)
                                self.remote_taken.add(name)
                                log.info("[pushraker] %s: remote method "
                                         "%s is another pushraker's (%s); "
                                         "using the console line",
                                         self.url, name, e)
                        self.last_error = ""
                        self.connected.set()
                        delays = iter(RECONNECT)
                        if self.on_connect:
                            await self._begin(reader)
                        await reader
                        if self.refused:
                            raise RpcError(self.refused)
                        # (ended with no error: said, so a connection that
                        # keeps closing shows in the log)
                        if not self._closing:
                            log.info("[pushraker] %s: Moonraker's "
                                     "connection closed; connecting again",
                                     self.url)
                    finally:
                        reader.cancel()
                        worker.cancel()
            except asyncio.CancelledError:
                raise
            except NameTaken:
                pass
            except Exception as e:
                # In words: refused, no answer, a login needed
                self.last_error = str(e) if isinstance(e, RpcError) \
                    else why(e)
                log.info("[pushraker] %s: %s", self.url, in_english(
                    e if isinstance(e, RpcError) else why(e)))
            finally:
                self._ws = self._queue = None
                was = self.connected.is_set()
                self.connected.clear()
                for fut in self._pending.values():
                    if not fut.done():
                        fut.set_exception(NotConnected(T(
                            "moonraker.disconnected", "disconnected")))
                self._pending.clear()
                if was and self.on_disconnect:
                    try:
                        await self.on_disconnect()
                    except Exception:
                        log.exception("[pushraker] on_disconnect")
            if self._closing:
                break
            if wait is None:
                wait = delay = next(delays, delay)
            await asyncio.sleep(wait)

    async def _begin(self, reader: "asyncio.Task[None]") -> None:
        """What a new connection starts with, for as long as it is there: one
        that ends meanwhile (Moonraker restarted) ends it too. Its calls and
        tries again would else wait for a minute, with nothing connected."""
        assert self.on_connect is not None
        first = asyncio.ensure_future(self.on_connect())
        try:
            await asyncio.wait({first, reader},
                               return_when=asyncio.FIRST_COMPLETED)
            if first.done():
                first.result()
        finally:
            if not first.done():
                first.cancel()
                await asyncio.wait({first}, timeout=5)

    async def _read(self, ws: web_client.ClientWebSocketResponse) -> None:
        async for msg in ws:
            if msg.type != web_client.WSMsgType.TEXT:
                if msg.type in (web_client.WSMsgType.ERROR,
                                web_client.WSMsgType.CLOSED):
                    break
                continue
            try:
                data = msg.json()
            except ValueError:
                continue
            if "id" in data and ("result" in data or "error" in data):
                fut = self._pending.pop(data["id"], None)
                if fut is not None and not fut.done():
                    if "error" in data:
                        err = data["error"] or {}
                        fut.set_exception(RpcError(
                            str(err.get("message")), int(err.get("code")
                                                         or 0)))
                    else:
                        fut.set_result(data["result"])
                continue
            method = data.get("method")
            params = data.get("params")
            if method and self.tap is not None and "id" not in data:
                try:
                    self.tap(method, params)
                except Exception:
                    pass
            if "id" in data and method in self.requests:
                asyncio.ensure_future(self._answer(ws, data["id"],
                                                   self.requests[method],
                                                   params))
                continue
            if method in self.notify:
                # In order: a later status update must never overtake an
                # earlier one
                args = params if isinstance(params, list) else \
                    ([] if params is None else [params])
                if self._waiting > WAITING_MAX:
                    log.warning("[pushraker] %s: Moonraker sends more than "
                                "can be read; connecting again", self.url)
                    break
                size = len(msg.data)
                self._waiting += size
                self._queue.put_nowait((self.notify[method], args, size))
            elif method in self.remote:
                kw = params if isinstance(params, dict) else {}
                asyncio.ensure_future(self._dispatch(
                    self.remote[method], [], kw))

    async def _answer(self, ws: web_client.ClientWebSocketResponse, rid: Any,
                      fn: Callable[[Any], Awaitable[Any]],
                      params: Any) -> None:
        """A request relayed by Moonraker from another program: its answer
        (or the error) goes back with its id."""
        try:
            out: Dict[str, Any] = {"jsonrpc": "2.0", "id": rid,
                                   "result": await fn(params)}
        except Exception as e:
            out = {"jsonrpc": "2.0", "id": rid, "error": {
                "code": int(getattr(e, "status_code", 0) or -32000),
                "message": str(e)}}
        try:
            await ws.send_json(out)
        except Exception:
            log.warning("[pushraker] couldn't answer a relayed request")

    async def _work(self, queue: "asyncio.Queue") -> None:
        # (while it is this connection's: before Python 3.12 the cancel at
        # its end gets lost in the call the handler waits for)
        while queue is self._queue:
            fn, args, size = await queue.get()
            await self._dispatch(fn, args, {})
            if queue is self._queue:
                self._waiting -= size

    async def _dispatch(self, fn: Handler, args: list, kw: dict) -> None:
        try:
            await fn(*args, **kw)
        except Exception:
            log.exception("[pushraker] handling a notification")

    # -- requests --

    async def call(self, method: str, params: Optional[Dict[str, Any]] = None,
                   timeout: float = REQUEST_TIMEOUT) -> Any:
        ws = self._ws
        if ws is None or ws.closed:
            raise NotConnected(T("moonraker.not_connected",
                                 "not connected to Moonraker"))
        rid = next(self._ids)
        fut = asyncio.get_event_loop().create_future()
        self._pending[rid] = fut
        await ws.send_json({"jsonrpc": "2.0", "method": method,
                            "params": params or {}, "id": rid})
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(rid, None)

    async def http_json(self, method: str, path: str, **kw: Any) -> Any:
        try:
            return await self._http_json(method, path, **kw)
        except RpcError as e:
            if e.code != 401 or not self.username:
                raise
        # The login's token ran out: once more with a new one
        await self.login()
        return await self._http_json(method, path, **kw)

    async def _http_json(self, method: str, path: str, **kw: Any) -> Any:
        async with self.session.request(
                method, self.url + path, headers=self.headers(),
                timeout=web_client.ClientTimeout(total=REQUEST_TIMEOUT),
                **kw) as r:
            if 300 <= r.status < 400:
                raise RpcError(f"HTTP {r.status}", r.status)
            data = await r.json(content_type=None)
            if r.status >= 400:
                msg = ((data or {}).get("error") or {}).get("message") \
                    if isinstance(data, dict) else None
                raise RpcError(msg or f"HTTP {r.status}", r.status)
            return data.get("result") if isinstance(data, dict) else data

    async def _renew(self, status: int) -> bool:
        """A 401 with a user name and password: the login's token ran
        out (about an hour); a new one, True when there is."""
        if status != 401 or not self.username:
            return False
        try:
            await self.login()
            return True
        except Exception:
            return False

    async def download(self, path: str, dest: str,
                       max_bytes: int, tail: bool = False,
                       _again: bool = True) -> bool:
        """A file from Moonraker (/server/files/...) to `dest`, streamed;
        False when it's missing or bigger than max_bytes (nothing kept).
        tail: a bigger file's last max_bytes instead (a long log's newest
        part)."""
        if self.refused:
            return False
        tmp = dest + ".part"
        got = 0
        headers = self.headers()
        if tail:
            headers = dict(headers, Range=f"bytes=-{max_bytes}")
        try:
            async with self.session.get(
                    self.url + path, headers=headers,
                    timeout=web_client.ClientTimeout(total=None,
                                                  sock_read=30)) as r:
                if _again and await self._renew(r.status):
                    return await self.download(path, dest, max_bytes, tail,
                                               _again=False)
                if r.status not in ((200, 206) if tail else (200,)):
                    return False
                if int(r.headers.get("Content-Length") or 0) > max_bytes:
                    return False
                with open(tmp, "wb") as f:
                    # Written half a megabyte at a time, never on the
                    # event loop: a slow card holds a write up
                    held: List[bytes] = []
                    size = 0
                    async for chunk in r.content.iter_chunked(65536):
                        got += len(chunk)
                        if got > max_bytes:
                            raise ValueError("too big")
                        held.append(chunk)
                        size += len(chunk)
                        if size >= 512 * 1024:
                            await _in_thread(f.writelines, held)
                            held, size = [], 0
                    if held and got == size:
                        # (a small file, a configuration: as it always
                        # was, with no wait for a thread's turn)
                        f.writelines(held)
                    elif held:
                        await _in_thread(f.writelines, held)
            os.replace(tmp, dest)
            return True
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return False

    async def upload(self, root: str, name: str, data: bytes,
                     path: str = "") -> Any:
        """A file into one of Moonraker's roots (config: printer.cfg and
        the macro file), in folder `path` under it."""
        form = web_client.FormData()
        form.add_field("root", root)
        if path:
            form.add_field("path", path)
        form.add_field("file", data, filename=name,
                       content_type="application/octet-stream")
        return await self.http_json("POST", "/server/files/upload",
                                    data=form)

    async def fetch(self, path: str, _again: bool = True) -> Tuple[int, str]:
        """(HTTP status, text) of a GET on Moonraker; raises when it
        can't be reached (so a missing file, 404, is told apart)."""
        async with self.session.get(
                self.url + path, headers=self.headers(),
                timeout=web_client.ClientTimeout(total=REQUEST_TIMEOUT)) as r:
            if _again and await self._renew(r.status):
                return await self.fetch(path, _again=False)
            return r.status, (await r.text() if r.status == 200 else "")

    async def delete_file(self, path: str) -> Any:
        """DELETE /server/files/<root>/<path>."""
        return await self.http_json("DELETE", "/server/files/" + path)

    async def fetch_bytes(self, path: str,
                          _again: bool = True) -> Optional[bytes]:
        """A file as it is on the printer (one that is changed and written
        back: its bytes needn't be UTF-8)."""
        try:
            async with self.session.get(
                    self.url + path, headers=self.headers(),
                    timeout=web_client.ClientTimeout(total=REQUEST_TIMEOUT)
                    ) as r:
                if _again and await self._renew(r.status):
                    return await self.fetch_bytes(path, _again=False)
                return await r.read() if r.status == 200 else None
        except Exception:
            return None

    async def fetch_text(self, path: str,
                         _again: bool = True) -> Optional[str]:
        try:
            async with self.session.get(
                    self.url + path, headers=self.headers(),
                    timeout=web_client.ClientTimeout(total=REQUEST_TIMEOUT)
                    ) as r:
                if _again and await self._renew(r.status):
                    return await self.fetch_text(path, _again=False)
                if r.status != 200:
                    return None
                return await r.text()
        except Exception:
            return None
