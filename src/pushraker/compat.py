# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What differs between Moonraker versions, detected by what the running
Moonraker has (never by its version number, which old builds don't know).

Current Moonraker (a `moonraker` package, 2023 on) has moonraker.common
with JobEvent and KlippyState, sends job_state:state_changed, and takes a
callback in klippy_apis.subscribe_objects. Older ones (a flat
moonraker.py + components/, as on the Creality Hi and K1) have none of
those: the job state comes as job_state:<state> events, status updates as
server:status_update, and the Klippy connection isn't a component.
"""

from __future__ import annotations
import asyncio
import importlib.util
import inspect
import sys
import logging
import os
import re
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, Optional

def _common() -> Any:
    # Only when `moonraker` is a package: on a flat Moonraker the name is
    # moonraker.py, the server's own script, not to be imported twice
    try:
        spec = importlib.util.find_spec("moonraker")
    except (ImportError, ValueError):
        spec = None
    if spec is not None and spec.submodule_search_locations:
        try:
            from moonraker import common
            # A 2023 package-layout Moonraker before JobEvent existed has
            # common.py without it: that one sends the old events too
            if hasattr(common, "JobEvent") and hasattr(common, "KlippyState"):
                return common
        except ImportError:
            pass
    try:
        # A flat Moonraker (moonraker.py + components/) that already has
        # common.py: it is on sys.path as a top-level module
        import common  # type: ignore[import-not-found]
        if hasattr(common, "JobEvent") and hasattr(common, "KlippyState"):
            return common
    except ImportError:
        pass
    return None


_mod = _common()
# Whether this Moonraker has JobEvent (and with it job_state:state_changed)
HAS_JOB_EVENT = _mod is not None
if _mod is not None:
    JobEvent = _mod.JobEvent
    KlippyState = _mod.KlippyState
else:

    class KlippyState(Enum):  # type: ignore[no-redef]
        """moonraker.common.KlippyState, for Moonraker without it."""
        DISCONNECTED = 1
        STARTUP = 2
        READY = 3
        ERROR = 4
        SHUTDOWN = 5

    class JobEvent(Enum):  # type: ignore[no-redef]
        """moonraker.common.JobEvent, for Moonraker without it."""
        STANDBY = 1
        STARTED = 2
        PAUSED = 3
        RESUMED = 4
        COMPLETE = 5
        CANCELLED = 6
        ERROR = 7

        def __str__(self) -> str:
            return self.name.lower()

        @property
        def finished(self) -> bool:
            return self.value >= 5

        @property
        def aborted(self) -> bool:
            return self.value >= 6

        @property
        def is_printing(self) -> bool:
            return self.value in (2, 4)

# The events older Moonraker sends instead of job_state:state_changed, each
# with (prev_stats, new_stats)
OLD_JOB_EVENTS: Dict[str, Any] = {
    f"job_state:{e.name.lower()}": e for e in JobEvent}


def register_job_events(server: Any, handler: Callable[..., Any]) -> None:
    """Call handler(JobEvent, prev_stats, new_stats) on every job state
    change, whichever way this Moonraker reports it. JobEvent and
    job_state:state_changed arrived together, so having JobEvent tells
    which one it is (listening to both could report a change twice)."""
    if HAS_JOB_EVENT:
        server.register_event_handler("job_state:state_changed", handler)
        return
    for name, event in OLD_JOB_EVENTS.items():
        def relay(prev: Dict[str, Any], new: Dict[str, Any],
                  _event: Any = event) -> Any:
            return handler(_event, prev, new)
        server.register_event_handler(name, relay)


def takes_status_callback(kapis: Any) -> bool:
    """Whether klippy_apis.subscribe_objects takes a callback (else status
    updates come as the server:status_update event)."""
    try:
        params = inspect.signature(kapis.subscribe_objects).parameters
    except (TypeError, ValueError, AttributeError):
        return True
    return "callback" in params or "cb" in params or len(
        [p for p in params.values()
         if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]) >= 3


def klippy_state(server: Any) -> str:
    """Klipper's state as Moonraker has it ("ready", "shutdown"...); ""
    where it can't be told."""
    conn = None
    try:
        conn = server.lookup_component("klippy_connection")
    except Exception:
        conn = getattr(server, "klippy_connection", None)
    state = getattr(conn, "state", None)
    if state is None:
        try:
            state = server.get_klippy_state()
        except Exception:
            return ""
    return (state.name if isinstance(state, Enum) else str(state)).lower()


def klippy_shutdown(server: Any) -> bool:
    """Whether Klipper is in its shutdown state."""
    return klippy_state(server) == "shutdown"


def klippy_starting(server: Any) -> bool:
    """Whether Klipper is starting: its values aren't the printer's yet."""
    return klippy_state(server) == "startup"


def klippy_ready(server: Any) -> bool:
    """Whether Klipper is ready for commands (where Moonraker can't say:
    yes, a command then fails)."""
    return klippy_state(server) in ("ready", "")


def config_dir(app_args: Dict[str, Any], data_path: str) -> str:
    """Where pushraker.conf goes: next to moonraker.conf when that is in
    the data path (printer_data/config on a standard install), else
    <data path>/config. Some printers keep moonraker.conf in the firmware
    (the Creality Hi: /usr/share/moonraker), which is no place for user
    settings."""
    conf = app_args.get("config_file") or ""
    here = os.path.dirname(conf)
    if here:
        try:
            inside = os.path.commonpath(
                [os.path.realpath(here), os.path.realpath(data_path)]) \
                == os.path.realpath(data_path)
        except ValueError:
            inside = False
        if inside:
            return here
    return os.path.join(data_path, "config")


def sender(schema: str, name: str) -> Callable[..., Any]:
    """Apprise's @notify for a sender of Pushraker's own. Apprise takes a
    schema once and keeps it for as long as the process runs, while a new
    version of Pushraker can be loaded within it (start.py): what is
    registered only hands over to the function that came last."""
    def keep(fn: Callable[..., Any]) -> Callable[..., Any]:
        import apprise
        ours: Dict[str, Any] = apprise.__dict__.setdefault(
            "_pushraker_senders", {})
        new = schema not in ours
        ours[schema] = fn
        if new:
            from apprise.decorators import notify

            @notify(on=schema, name=name)
            def hand_over(*args: Any, **kwargs: Any) -> Any:
                return ours[schema](*args, **kwargs)
        return fn
    return keep


def _endpoint_takes(server: Any) -> Any:
    """What this Moonraker's register_endpoint can be told. On a printer
    `server` stands in for Moonraker's own, which it keeps as its host, and
    takes anything: asked of that one."""
    real = getattr(server, "host", None)
    if not hasattr(real, "register_endpoint"):
        real = server
    try:
        return inspect.signature(real.register_endpoint).parameters
    except (TypeError, ValueError):
        return {}


def register_page(server: Any, path: str, callback: Callable[..., Any],
                  kind: str = "text/html; charset=UTF-8") -> None:
    """A GET endpoint that answers with a whole HTML page, not JSON: the
    settings page, served by Moonraker itself for printers where nginx
    can't be changed. Every Moonraker with a mutable router takes
    wrap_result=False and finishes with the string as text/html (tornado's
    default); current ones also take content_type, and auth_required=False
    (the page is static: its API calls still need authorization).
    kind: another content type, where Moonraker takes one."""
    kw: Dict[str, Any] = {"transports": ["http"], "wrap_result": False}
    params = _endpoint_takes(server)
    if "content_type" in params:
        kw["content_type"] = kind
    if "auth_required" in params:
        kw["auth_required"] = False
    server.register_endpoint(path, ["GET"], callback, **kw)


def register_open(server: Any, path: str, callback: Callable[..., Any]
                  ) -> None:
    """A POST endpoint that needs no Moonraker login (auth_required=False,
    on Moonraker releases that have it): the incoming webhooks, which
    check their own key. On older releases it falls back to Moonraker's
    normal authorization."""
    kw: Dict[str, Any] = {"transports": ["http"]}
    params = _endpoint_takes(server)
    if "auth_required" in params:
        kw["auth_required"] = False
    server.register_endpoint(path, ["POST"], callback, **kw)


def limit_body(server: Any, path: str, most: int, keyless: int,
               known: Callable[[str], Awaitable[bool]],
               refused: Callable[[str], None]) -> None:
    """An endpoint of register_open whose request is looked at before its
    body is read: Moonraker reads one of up to 50 MB into memory, whoever
    sends it, and only then calls the endpoint. A key in the address that
    isn't known(): 401, unread. More than `most` bytes (`keyless` without a
    key in the address): 413, unread, or once that much has come when it
    doesn't say its size; with a known key, refused(key) is called. All
    else (the login, the arguments, the answer)
    stays Moonraker's: this is its own handler of the endpoint, with the
    body handed to it a piece at a time.
    Raises when this Moonraker isn't made that way: the endpoint is then
    as register_open left it."""
    import tornado.httputil
    import tornado.web
    router = getattr(_application(server), "mutable_router", None)
    rules = getattr(router, "pattern_to_rule", None)
    # (behind Moonraker's route_prefix, when it has one)
    pattern = next((p for p in rules if str(p).endswith(path)), None) \
        if isinstance(rules, dict) else None
    rule = rules[pattern] if rules and pattern is not None else None
    base = getattr(rule, "target", None)
    if router is None or not (isinstance(base, type) and issubclass(
            base, tornado.web.RequestHandler)) or not hasattr(
            base, "post") or not hasattr(
            tornado.httputil.HTTPServerRequest, "_parse_body"):
        raise RuntimeError("this Moonraker reads a request before anything "
                           "can look at it")

    class Limited(base):                                # type: ignore
        async def prepare(self) -> None:
            await _awaited(super().prepare())
            self._came, self._room, self._key = bytearray(), keyless, ""
            if self._finished or self.request.method != "POST":
                return
            key = self.get_query_argument("key", "")
            if key and await known(key):
                self._room, self._key = most, key
            elif key:
                raise tornado.web.HTTPError(401, reason="unknown key")
            size = self.request.headers.get("Content-Length", "")
            try:
                announced = int(size)
            except ValueError:
                announced = None    # (not a plain number: read and count)
            if announced is not None and announced > self._room:
                raise self._large()

        def _large(self) -> Exception:
            room = self._room
            if self._key:
                refused(self._key)
            return tornado.web.HTTPError(413, reason="over " + (
                f"{room >> 20} MB" if room >> 20 else f"{room >> 10} KB"))

        def data_received(self, chunk: bytes) -> None:
            if self._finished:
                return
            if len(self._came) + len(chunk) > self._room:
                self._came = bytearray()
                # (answering now also ends the reading)
                e = self._large()
                self.send_error(413, reason=e.reason)   # type: ignore
                return
            self._came += chunk

        async def post(self, *args: Any, **kwargs: Any) -> None:
            if self._finished:
                return
            # (as Tornado does for a body it read itself)
            self.request.body = bytes(self._came)
            self._came = bytearray()
            self.request._parse_body()
            await _awaited(super().post(*args, **kwargs))
    router.add_handler(pattern, tornado.web.stream_request_body(Limited),
                       getattr(rule, "target_kwargs", None))


async def _awaited(x: Any) -> Any:
    """What a method gave, that a Moonraker has as async or not."""
    return await x if inspect.isawaitable(x) else x


def trusts_name(server: Any, name: str) -> bool:
    """Whether moonraker.conf names this host: its cors_domains (websites
    that may use this Moonraker) or allowed_hosts (names it may be opened
    by). Moonraker keeps both as patterns. One that fits any website says
    nothing of this one."""
    try:
        auth = server.lookup_component("authorization", None)
        # (without the port: it says nothing of whose the name is)
        rules = [re.sub(r":(?:\d+|\.\*)$", "", str(p))
                 for k in ("cors_domains", "allowed_hosts")
                 for p in getattr(auth, k, None) or []]
    except Exception:
        return False

    def fits(rule: str, host: str) -> bool:
        try:
            return any(re.fullmatch(rule, s + host)
                       for s in ("", "http://", "https://"))
        except re.error:
            return False
    return any(fits(p, name) and not fits(p, "any.website.example")
               for p in rules)


async def update_status(server: Any, refresh: bool) -> Optional[Dict[str, Any]]:
    """Moonraker's update manager's version_info (what
    /machine/update/status answers), over its API through the Moonraker
    connector: None when Moonraker has no [update_manager]. refresh: it
    looks for updates first (as Check for updates does)."""
    try:
        um = server.lookup_component("update_manager", None)
    except Exception:
        um = None
    if um is None or not hasattr(um, "status"):
        return None
    try:
        return await um.status(refresh)
    except Exception as e:
        logging.info("[pushraker] update status: %s", e)
        return None


def _application(server: Any) -> Any:
    """Moonraker's web application: a component of its own in current ones,
    the server's own before that; found by what it has. None: not found."""
    found = []
    try:
        found.append(server.lookup_component("application", None))
    except Exception:
        pass
    found.append(getattr(server, "moonraker_app", None))
    # (one that keeps no name for it still hands out its methods)
    for method in ("register_endpoint", "register_static_file_handler",
                   "register_upload_handler"):
        found.append(getattr(getattr(server, method, None), "__self__",
                             None))
    found += [v for v in list(getattr(server, "__dict__", {}).values())
              + list((getattr(server, "components", None) or {}).values())]
    return next((a for a in found
                 if hasattr(getattr(a, "mutable_router", None),
                            "add_handler")), None)


def register_stream(server: Any, path: str, opener: Any) -> None:
    """A GET endpoint on Moonraker answered as a stream that goes on for
    as long as it's read (the camera bridge's video): Moonraker's own
    endpoints answer with one whole value, so this is a handler of its
    web server's own kind, behind Moonraker's login as its endpoints are.
    opener(): awaited, gives (content type, an async iterator of bytes),
    or raises LookupError with the reason there's nothing to send (404).
    Raises when this Moonraker has no place for such a handler: the
    caller then has no stream, and says so."""
    app = _application(server)
    router = getattr(app, "mutable_router", None)
    # ...and its handler behind the login: in the application's own
    # module, or wherever this Moonraker keeps it
    mods = [sys.modules.get(type(app).__module__)] + [
        m for n, m in list(sys.modules.items())
        if n == "app" or n.startswith("moonraker")]
    base = next((getattr(m, "AuthorizedRequestHandler") for m in mods
                 if isinstance(getattr(m, "AuthorizedRequestHandler", None),
                               type)), None)
    if router is None or base is None:
        raise RuntimeError(
            "this Moonraker can't serve a stream (%s)" % (
                "no web application found; the server has "
                + ", ".join(sorted(k for k in getattr(server, "__dict__", {})
                                   if "app" in k.lower() or "rout" in k.lower()))
                if router is None
                else "no handler behind its login in "
                + type(app).__module__))

    class Stream(base):                                 # type: ignore
        async def get(self) -> None:
            # (what on_connection_close stops)
            self._watched = asyncio.current_task()
            try:
                await self._pass_on()
            except asyncio.CancelledError:
                if self._watched is not None:
                    raise           # (Moonraker's own doing)
            finally:
                self._watched = None

        async def _pass_on(self) -> None:
            try:
                kind, parts = await opener()
            except LookupError as e:
                self.set_status(404)
                self.set_header("Content-Type", "text/plain; charset=UTF-8")
                self.finish(str(e))
                return
            self._parts = parts
            self.set_header("Content-Type", kind)
            self.set_header("Cache-Control", "no-store")
            # (nginx in front of Moonraker passes it on as it comes)
            self.set_header("X-Accel-Buffering", "no")
            try:
                async for part in parts:
                    self.write(part)
                    await self.flush()
            except Exception:
                pass                # (whoever watched has left)
            finally:
                await self._end()

        async def _end(self) -> None:
            parts, self._parts = getattr(self, "_parts", None), None
            if parts is not None and hasattr(parts, "aclose"):
                try:
                    await parts.aclose()
                except Exception:
                    pass

        def on_connection_close(self) -> None:
            # The browser gone: its source is let go now, not when the
            # next piece comes (a camera that stalled sends none). The
            # source is waiting for that piece, so it can't be closed:
            # the task waiting for it is stopped, which closes it
            task, self._watched = getattr(self, "_watched", None), None
            if task is not None and not task.done():
                task.cancel()

        def write_error(self, status_code: int, **kwargs: Any) -> None:
            self.set_header("Content-Type", "text/plain; charset=UTF-8")
            self.finish(str(getattr(self, "_reason", "") or status_code))
    router.add_handler(path, Stream, None)

